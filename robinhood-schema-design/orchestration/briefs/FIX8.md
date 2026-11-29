# FIX8: classify the unknown relay contracts on curve trades

The live indexer logs "a curve trade names the transaction's `to` as its beneficiary and that contract is not on the router list; it is recorded as the trader". Those trades show a contract as the trader.

## Do
1. Collect every such contract: `kubectl -n ft-1 logs deploy/evm-fold --since=24h | grep "not on the router list"` and, for history, query `robinhood.trades` (curve market) for traders that are contracts: traders that appear in many unrelated tokens' trades with very high counts, and that equal `raw_transactions.to` of their trade. Use `raw_transactions` (calldata) where present.
2. For each candidate decide: relay/router (aggregator, bot router, Pons/Flap helper) vs a real wallet-like contract (smart wallet). Evidence per address: trade count, distinct tokens, distinct tx senders, sample tx. No RPC calls.
3. Add the relays to `KNOWN_ROUTERS` in `crates/st-indexerd-evm/src/foldv3/meaning.rs`, bump `ROUTER_LIST_VERSION`, update tests. Branch from `feat/hood-v3`.
4. Write `/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX8-relay-contracts.md`: the table of addresses and verdicts, how many historic trades each affects, and how the correction path (`correct.rs`) would rewrite them (do not run it).
5. cargo fmt; push; `scripts/ci/task-ci.sh push hood-fix8 origin/robinhood --crates "st-indexerd-evm"`, wait green, clean. PR into `feat/hood-v3`.

## Cluster access
You may run read queries on the TESTING ClickHouse only: `kubectl -n ft-1 exec clickhouse-evm-0 -- sh -c 'clickhouse-client --user "$CLICKHOUSE_USER" --password "$CLICKHOUSE_PASSWORD" -q "..."'` (KUBECONFIG is set for you). Database `robinhood` is the rebuilt one and the live indexer writes to it: **never write, ALTER, OPTIMIZE or DELETE in `robinhood` or `pulse_evm`.** If you need a scratch table, use database `rh_scratch` (create it) and drop it before you finish. Keep each query under 2 GB memory (the node is small): filter by block range or token.
