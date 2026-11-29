# The goal

Set by Anand. Read this before starting or proposing any work.

> One clean Robinhood database on the testing cluster, built by the new indexer from the
> history already in Blob plus new live data, with the reads proven correct and live
> updates sent with no added delay.

"We are just testing the ClickHouse indexer and whether all reads work correctly."
"We are not here to make the indexer perfect. Keep eyes on the goal."

## The path, and nothing else

| # | Step | Done when |
|---|---|---|
| 1 | Build green (ordinary build AND the real-ClickHouse job) | Master log shows GREEN on the branch tip |
| 2 | Reads proven on a real database | `review/Q01-statements-on-real-clickhouse.md` exists; failures fixed |
| 3 | Delete the stale new-schema databases. Never `pulse_evm` | Only after step 1 |
| 4 | Rebuild from the Blob archive with the corrected indexer. No new download | Counts reconcile: trades, state against a recount |
| 5 | Start live indexing from the hand-over block | No gap, no duplicate across the hand-over |
| 6 | API serving from the new database | Routes answer; compared with the old API where they overlap |
| 7 | Live updates with no added delay | Measured on the test cluster |

## Parked until Anand asks (do not start, do not raise)

| Item | Why parked |
|---|---|
| Export of new raw data to Blob (T04), rebuild-and-switch (T07b) | Production concern. Testing reads the existing archive |
| More launchpad decoders (T06c) | Nice to have |
| Unplaced curve trades investigation (T06e) | 0.16% of curve events. Later |
| Historic pool-name repair (F03) | Separate workstream. Rebuild accepts wrong labels on some old pool tokens for now |
| Acceptance suite, peak load test, retiring old code (T12a, T12b, T12c) | Production |
| Paid RPC, production ClickHouse server and version, archive account | Production |
| Lifetime traders, reason codes | Minor |
| Medium and low review findings that do not break steps 1 to 7 | Recorded in `PROGRESS.md` and the triage; not worked now |

Nothing parked is lost: it stays in `orchestration/plan.json`, `PROGRESS.md` and the triage.


## Update 2026-11-25 15:30
- Raw history now covers blocks 0 to 122,923,203 (`v1/` + `v1-tail/` in Blob).
- During testing all raw data is ALSO kept inside the testing ClickHouse (`robinhood_raw`) so the product database can be rebuilt quickly as often as needed (decision D9). It is dropped only when the decoding is proven reliable.
- The product database `robinhood` is being rebuilt from it with all fixes; live continues after block 122,923,203.
