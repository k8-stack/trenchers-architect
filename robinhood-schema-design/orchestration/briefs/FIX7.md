# FIX7: why about 1% of Pons curve trades have no dollar price, and fix it

On the rebuilt database 240,020 of 34,533,787 curve trades (and 53 of 4,395 live ones) have `usd_per_quote_raw = 0`; v2/v3/v4 are 99.9%+ priced. Results: `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/RESULTS.md`, `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/rebuild-2026-11-25/checks.txt`.

## Do
1. Find the cause with queries: group unpriced curve trades by `quote_token`, launchpad, block range, and check `quote_assets` and `quote_prices_1m` for those quotes and minutes.
2. Fix it in code on a branch from `feat/hood-v3` (e.g. a missing quote asset in migration seed or `verified_quotes.rs`, a rate-book gap, a carry-forward bug). Add a unit test. If the cause is data the chain does not give (a quote with no market), say so and change nothing.
3. Write the finding to `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX7-unpriced-curve-trades.md` (counts, cause, fix, what a re-run of phase A2/B1 for the affected folders would change).
4. cargo fmt; push; `scripts/ci/task-ci.sh push hood-fix7 origin/robinhood --crates "st-indexerd-evm"`, wait green, clean. PR into `feat/hood-v3`.

## Cluster access
You may run read queries on the TESTING ClickHouse only: `kubectl -n ft-1 exec clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" -q "..."'` (KUBECONFIG is set for you). Database `robinhood` is the rebuilt one and the live indexer writes to it: **never write, ALTER, OPTIMIZE or DELETE in `robinhood` or `pulse_evm`.** If you need a scratch table, use database `rh_scratch` (create it) and drop it before you finish. Keep each query under 2 GB memory (the node is small): filter by block range or token.
