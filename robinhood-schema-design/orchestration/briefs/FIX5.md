# FIX5: evm-fold must live within a 15 requests-a-second RPC limit (QuickNode)

## What happened (measured on ft-1, 2026-11-25 05:15 IST)

The rebuilt database is loaded and `evm-fold` live started correctly from the hand-over checkpoint
(block 120,626,216). It then stalled:

* On the public RPC (`rpc.mainnet.chain.robinhood.com`) almost every call returns HTTP 429.
* On QuickNode (HTTP endpoint in Secret `evm-fold-secrets`, key `ST_EVM_FOLD_QN_HTTP_URL`) every
  window fetch fails with `rpc error (Fatal): 15/second request limit reached`, retried every second
  forever, zero windows committed. QuickNode counts each call inside a JSON-RPC batch towards its
  15/s limit, and `foldv3/fetch.rs` sends `eth_getBlockByNumber` in batches of `BATCH = 25`
  (a 20-block window = one batch of 20 > 15). The error is also classified `Fatal`, not `RateLimited`.

## Goal

`evm-fold` (live and catch-up) makes steady progress against an endpoint limited to 15 requests a
second, without changing what it writes.

## What to do (branch from `feat/hood-v3`)

1. `crates/st-indexerd-evm/src/http_rpc.rs`: classify a JSON-RPC error whose message contains
   "request limit reached" (case-insensitive), also when it arrives inside a batch answer or as the
   single error object of a refused batch, as `RpcErrorKind::RateLimited`, so the existing throttle
   back-off applies. Add a unit test.
2. A client-side rate limiter in the HTTP client: at most `ST_EVM_RPC_MAX_RPS` requests per second
   (default 0 = unlimited, so nothing changes elsewhere), where a batch of N calls counts as N.
   A simple token bucket shared by every call on that client is enough. Unit test.
3. `foldv3/fetch.rs`: the batch size comes from config `ST_EVM_FOLD_RPC_BATCH` (default 25, the
   current value). With a max-RPS set, a batch is never larger than that max. Wire both through
   `foldv3/config.rs` (with config tests) and document them in `k8s/testing/evm/evm-lane.yaml`
   comments near the evm-fold env.
4. Also check the `eth_call` path used during folding (token metadata or reserves) goes through
   the same limiter.
5. `cargo fmt`. Push and run `scripts/ci/task-ci.sh push hood-fix5 origin/robinhood --crates "st-indexerd-evm"`,
   wait for green with `scripts/ci/task-ci.sh status hood-fix5`, then `scripts/ci/task-ci.sh clean hood-fix5`.
6. Open the PR into `feat/hood-v3`.

## Acceptance criteria

- Task CI green; URL in `ci_run`, `ci` = `green`.
- Defaults unchanged: with neither variable set, behaviour is byte-for-byte as before.
- Status file names the two env vars and the values you recommend for a 15/s endpoint
  (expected: `ST_EVM_RPC_MAX_RPS=12`, `ST_EVM_FOLD_RPC_BATCH=10`).
