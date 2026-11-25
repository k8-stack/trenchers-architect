# Final checklist: new schema migration and indexer testing

Written 2026-11-25. This is the whole remaining list for the goal in `GOAL.md`. Testing cluster only (`staging`, namespace `ft-1`). Nothing here touches production. `pulse_evm` is never deleted.

Status key: DONE, RUNNING, NEXT (ready, nothing blocks it), WAITING (needs an earlier item).

## A. Before the rebuild

| # | Item | Done when | Status |
|---|---|---|---|
| A1 | Build green on `feat/hood-v3`: ordinary build and the real-ClickHouse job on the same commit | Master log shows GREEN on the branch tip | RUNNING (one unit test, fix agent FIX2) |
| A2 | Every new query runs on a real database (session Q01) | Report exists; every failing query is fixed or listed | RUNNING |
| A3 | Fix whatever A2 finds | Queries pass | WAITING on A2 |
| A4 | Build the indexer and API images from the green commit, on GitHub | Image tags recorded | WAITING on A1 |

## B. Rebuild the database

| # | Item | Done when | Status |
|---|---|---|---|
| B1 | Add the 16 vCPU node for the load; raise ClickHouse limits | Node ready | WAITING on A1 |
| B2 | Delete the stale new-schema databases: `robinhood`, `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, `rh_trial`, `rh_par`, `rh_bench`, `rh_test`. Not `pulse_evm` | Only `pulse_evm` and system databases remain | WAITING on A1 |
| B3 | Create the schema: all migrations, in order, on an empty `robinhood` | Tables and views exist | WAITING on B2 |
| B4 | Seed quote assets | 58 rows | WAITING on B3 |
| B5 | Backfill from the Blob archive (blocks 0 to 120,626,215) with the corrected indexer. No new download | All phases finish, 0 failed workers | WAITING on B4 |
| B6 | Build token state and write the hand-over checkpoint with the real block hash | Checkpoint at block 120,626,215 | WAITING on B5 |
| B7 | Merge closed months to one part | Part counts as designed | WAITING on B6 |
| B8 | Remove the 16 vCPU node; restore ClickHouse limits | Back on the 4 vCPU node | WAITING on B7 |

## C. Check the rebuilt data

| # | Check | Pass when |
|---|---|---|
| C1 | Blocks | Every block present once |
| C2 | Trades | Rows stored equal rows decoded |
| C3 | Bars and trader totals | Trade count in each equals `trades` |
| C4 | Token state | Equals a recount from `trades` for every traded token |
| C5 | Holders | Holder count equals positive balances on a sample |
| C6 | Flap tokens | Registered as `flap` with a launch event (the bug the review found) |
| C7 | Trader | No known router appears as trader on a sample |
| C8 | Cohorts and liquidity | Populated where known; "unknown" where not, never zero |
| C9 | Unplaced or orphan events | Counted and recorded |

Known and accepted for now: some old pool tokens carry a wrong launchpad label (historic pool naming, parked).

## D. Start the new indexer live

| # | Item | Pass when |
|---|---|---|
| D1 | Start `evm-fold` from the hand-over checkpoint | First window commits; no halt |
| D2 | No gap and no duplicate across the hand-over | Blocks contiguous; no trade key twice |
| D3 | It follows the chain | Lag recorded over several hours. On the free public RPC the gap since 22 November will not close; that is expected in testing |
| D4 | Restart test | Kill the pod; it resumes from its checkpoint with no duplicate rows |
| D5 | Start the metadata worker | Active tokens get decimals, name, symbol; none marked unknown after a temporary error |

## E. Reads and API

| # | Item | Pass when |
|---|---|---|
| E1 | Re-run every query on the rebuilt database | All pass; time and rows read recorded for a median, busy and busiest token |
| E2 | Deploy the new API reading the new database | Routes answer |
| E3 | Check each screen's data: board, token header, tape, chart, holders, top traders, search, dev tokens | Values sane; "unknown" shown where data is missing |
| E4 | Compare with the old API on the overlap with `pulse_evm` | Differences are only the intended ones |
| E5 | Trading-path reads | Curve, pool and graduation facts correct for a sample of tokens |

## F. Live updates

| # | Item | Pass when |
|---|---|---|
| F1 | Live push merged (task T11a) | Code merged |
| F2 | Frontend handles a pending trader (task T11c) | Code merged |
| F3 | Run it on the test cluster with Redis and the WebSocket server | Frames arrive in a browser or test client |
| F4 | Measure: log received to published; published to client; trader-pending resolve time | p50, p95, p99 recorded |
| F5 | Reliability: QuickNode log stream against committed rows over 6 hours | Missed, duplicate, out-of-order counts recorded |
| F6 | Recovery: socket reconnect, indexer restart | No lost or doubled trade |

## G. Write up

| # | Item |
|---|---|
| G1 | Results document with every measured number and its conditions |
| G2 | What failed and what was fixed |
| G3 | What is still unproven |

## Needs Anand

| Item | For |
|---|---|
| Approval to run the live services on the test cluster | F3 to F6 |
| The QuickNode WebSocket URL is still valid | F3 |

## Parked (not on this list)

Blob export of new raw data, more launchpad decoders, historic pool-name repair, unplaced trades, acceptance suite, peak load test, retiring old code, paid RPC, production server. See `GOAL.md`.
