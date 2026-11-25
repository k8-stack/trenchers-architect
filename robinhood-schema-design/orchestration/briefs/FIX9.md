# FIX9: fix the 13 slow statements from Q01

`/home/anand/TrenchersAI/architect/robinhood-schema-design/review/Q01-statements-on-real-clickhouse.md` section 5 lists 13 statements over 100 ms warm or reading a whole large table (4 on a user path). Now the full chain is loaded in `robinhood` (403.9 M trades) on the small 4 vCPU node. Benchmark harness: `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/bench_reads_state_pick.py` and statements in `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/queries/queries.py`.

## Do
1. Re-measure the 13 on the rebuilt database (warm, read_rows, bytes, ms) from `system.query_log`.
2. For each: rewrite the statement (sort-key prefix, PREWHERE, avoid FINAL on big tables, read a smaller derived table), or propose a projection / skip index / summary table as a new migration file. Prove each rewrite returns the same rows as the old one on 3 tokens.
3. Apply statement rewrites in `crates/st-indexerd-evm/src/read_v3.rs` (and `queries.py` to match) on a branch from `feat/hood-v3`. New migrations go in `migrations/clickhouse-robinhood/0012_*.sql` but DO NOT apply them to `robinhood`; measure them in `rh_scratch` on a copy of the affected rows only if feasible under 2 GB.
4. Report `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX9-slow-queries.md`: before/after table for all 13.
5. cargo fmt; push; `scripts/ci/task-ci.sh push hood-fix9 origin/robinhood --crates "st-indexerd-evm"`, wait green, clean. PR into `feat/hood-v3`.

## Cluster access
You may run read queries on the TESTING ClickHouse only: `kubectl -n ft-1 exec clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" -q "..."'` (KUBECONFIG is set for you). Database `robinhood` is the rebuilt one and the live indexer writes to it: **never write, ALTER, OPTIMIZE or DELETE in `robinhood` or `pulse_evm`.** If you need a scratch table, use database `rh_scratch` (create it) and drop it before you finish. Keep each query under 2 GB memory (the node is small): filter by block range or token.
