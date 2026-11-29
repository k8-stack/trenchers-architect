# Review 3: final Robinhood v3 code (FIX11)

Branch `feat/hood-v3` at `824da1d18d` (2026-11-25). Read only. Scope: what changed since review 2 (X01 to X04, FIX4, FIX5, FIX6), diffed from `56da6276a6^1` to the tip, over `crates/st-indexerd-evm/src/foldv3/`, `http_rpc.rs`, `rpc.rs`, `migrations/clickhouse-robinhood/`, `k8s/testing/evm/`. Nothing was compiled or run (agent rule 3). Line numbers are at `824da1d18d`.

## Findings, ranked

### R3-1 (high): the F15 fix turns lost rows into duplicated rows when a half-written window is folded again with another end

Where: `foldv3/window.rs:37` (token now `<table>:<start>-<end>:<epoch>`), `foldv3/commit.rs:86`, `foldv3/run.rs:513-527` and `:549-581` (`balances_in_doubt`, `settle_window_in_doubt`).

`trades`, `token_events`, `blocks`, `raw_*` are plain `MergeTree`; `balances`, `candles_1m`, `candles_1h`, `token_trader_stats` are `AggregatingMergeTree` (migration 0001). Their only protection against a second copy is the insert token. The size-change guard in `balances_in_doubt` only fires when `ingest_log` already holds the window, that is, when the window was written IN FULL. The dangerous case is the other one.

Failure scenario:
1. The fold dies in the middle of `commit_window` for window 1000..1019: `blocks`, `trades`, `balances`, `candles_1m` are stored under tokens `...:1000-1019:0`, `ingest_log` is not.
2. It restarts with another end for the same start. Any of: `ST_EVM_FOLD_WINDOW` changed; a replay with a different `until` (`replay.rs:40-48` clips the end); or, once, **the deploy of the first FIX4+ image over a database written by the FIX3 image** (old tokens `trades:1000:0`, new `trades:1000-1019:0`, so every token differs even with the same size). The rebuild in `RESULTS.md` ran image `b3391735b9f8` at `25aa73682c`, before FIX4, so the live lane on ft-1 is exactly in this position.
3. `settle_window_in_doubt` finds no `ingest_log` row, returns `NotLogged`, writes balances with the new token, and the commit writes every table with new tokens. Nothing is dropped.

Result: the shared blocks' trades and token events are stored twice, candle and trader-stat sums are doubled, and balance deltas are added twice (wrong holders and balances forever, AggregatingMergeTree never collapses them). Before FIX4 the same scenario lost the extra blocks instead (F15). The harness kill tests use the same window size and the same binary, so they cannot see it.

Proposed fix (small): in `settle_window_in_doubt`, in the `NotLogged` branch, read `SELECT count(), max(number) FROM blocks WHERE number >= start AND number <= start + <largest window>` (blocks is the first insert of a commit). If any block of the window range is stored and the stored max is not `data.end`, bail with the same message as `balances_in_doubt`. For the token-format upgrade: either deploy FIX4 only after the old pod stopped on a committed checkpoint (graceful stop, check `ingest_log` has the checkpoint window), or have the first window after boot also try the old-format token. Add a harness test: `fail_inserts_after(Some(3))` with window 20, restart with window 40, assert trades unique and the boot refuses.

### R3-2 (medium): correction's in-doubt balance insert now depends on `raw_end` equal to the live window end

Where: `foldv3/correct.rs:538-547`.

`end = window_end(start, size).min(raw_end)` and the token now carries `end`. The live commit's token carried the full window end. When the last stored block is below the window end (blocks of a window not all stored, or a short first window computed differently from `window_start_of`), the correction's token does not match the live one, so the "in doubt" insert is stored a second time, and the following undo removes only one copy: the removed blocks' balance deltas stay counted once. Before FIX4 the token named the start only and matched. Probably rare because `blocks` is written for the whole window in one insert, but nothing asserts `raw_end == window_end` for a logged-but-partial window.

Proposed fix: compute the in-doubt token from the end the live fold would have used (`window_end(start, size)`), not from the clipped read end, and keep the clip only for the read.

### R3-3 (medium, ops): the FIX4 token change needs a deploy note

Same root as R3-1 but listed separately because it needs no code: until R3-1 is fixed, the switch from the FIX3 image to a FIX4+ image on ft-1 must happen after a graceful stop with the checkpoint caught up to `ingest_log`. Recommend stating this in `docs/architecture` for evm-fold and in the run book. A replay or correction must never be resumed across that image change either.

### R3-4 (low): the rate limiter is per client, not per process or per node key

Where: `http_rpc.rs:124-180` (`RateWindow`), `foldv3/config.rs:187-190`, callers `run.rs:1614`, `replay.rs:382`, `correct.rs:1002`.

The `Arc<Mutex<RateWindow>>` is created in `with_limits` and shared only by clones of that one `HttpRpc`. Today each mode builds one client, so the cap holds per pod. But the cap does not cover the enrich pod (own `ST_EVM_ENRICH_RPS`, `evm-lane.yaml:571`) or the old indexer when both use the same node: the public RPC currently sees 5 + 2 calls a second from the two pods. QuickNode's 15/s limit is per key, so a shared key would exceed it if the two caps are summed past it. Fix: document that the caps add up per key; no code change needed for the goal.

### R3-5 (low): limiter details

- `wait_limit` treats a poisoned mutex as "no limit" (`http_rpc.rs`, `Err(_) => None`). Fine, but a panic elsewhere silently removes the cap. Acceptable.
- A batch of N is counted N on every retry attempt, which is right for QuickNode.
- `take` clamps `n` to `rps`: a batch larger than the cap is counted as `rps`, so the node actually sees more than `rps` that second. `config.rs` caps the batch at `rpc_max_rps`, so this cannot happen from the fold. OK.

### R3-6 (low): `token_meta` insert token uses a clock-based `ver`

Where: `enrich.rs:1450-1460`, `:1836-1843`. The token is `token_meta:<ver>:<token>:<count>`, `ver` from `now_ms`. A write the worker re-sends after a timeout keeps its rows (same `ver`) only if the caller retries the same row batch; if it rebuilds rows, `ver` moves and migration 0011's dedup window does nothing. Harmless: the table is `ReplacingMergeTree(ver)` and readers use `FINAL`. No fix needed for the goal.

## Verified correct

- F26: the fault hook (`Ch::fail_inserts_after*`, `Faults`) is behind `#[cfg(any(test, feature = "fault-injection"))]` on every item (`ch.rs`), and the feature is turned on only by the crate's own dev-dependency; a test pins it.
- Window arithmetic (`window.rs:7-24`): live windows are fixed and aligned, so the end does not depend on the head; a retry of the same window gets the same token. The token cannot collide by running digits together (`-` separator, tested).
- `balances_in_doubt` correctly refuses a size change when the earlier attempt was fully logged.
- Migration 0011: idempotent (`MODIFY TTL` then `REMOVE TTL`), no edit of an applied file, numbering continues from 0010. `ingest_log` keeping rows is needed by `correct.rs` `versions_before`.
- `migrate.sh` 0007 skip: falls back to "apply" when the check cannot run; `HOOD_REAPPLY_0007=1` forces it.
- Lease (`lease.rs`): lane now a parameter; every read, write and the `ALTER ... DELETE` filter by that lane, so two lanes cannot read each other's rows.
- RPC: a JSON "request limit reached" on one batch item is now retried with the throttle back-off and trips the shared gate (`batch_calls_once`); other item errors still fail at once. Batch answers are placed by id; a missing id is `Malformed`, not a silent gap.
- `eth_call` / `eth_getCode` at a block number (F05): `block_tag` sends a hex number, `None` stays `latest`; mock test checks the wire.
- Config: `ST_EVM_FOLD_RPC_BATCH=0` is refused; batch is capped at the RPS cap; defaults unchanged (unlimited, 25).
- Secrets: no token, key, SAS or RPC URL with a key in the diff. `evm-lane.yaml` reads credentials only through `secretKeyRef` (QuickNode URL and SAS optional keys); the fold's HTTP URL is the public keyless RPC.
- Production: every manifest change is under `k8s/testing/evm/`; no production namespace, workflow or secret is named.
- Backfill vs live: backfill, replay and live all go through `commit_window` and the same `Fold`; the metrics added in backfill/replay are side effects only.

## Not reviewed

`read_v3.rs` and the 1,500 new lines of `tests/fold_clickhouse.rs` line by line; `enrich.rs` beyond its write path and RPC classification; `quotes.rs`, `rows.rs`, `metrics.rs` internals; X04's `robinhood_sql.rs` statements (they run in the harness). No runtime check was made: findings R3-1 and R3-2 are from code reading, not reproduced.

Fixes tracker: this review changed no code, so nothing was logged.
