# Robinhood rebuild on the testing cluster: results (2026-11-25, overnight)

Database `robinhood` on ft-1, rebuilt from the Blob archive by the corrected indexer, then run live.
Every number below was measured unless marked "estimate". Raw files are in this folder.

## 1. Answer first

| Part | Result |
|---|---|
| Rebuild from Blob | **Done and verified.** 403,897,664 trades, 2,213,827 tokens, blocks 0 to 120,626,215 |
| Data checks | **All passed** (section 3) |
| Live indexing (durable path) | **Running, correct.** Starts at the hand-over block, 0 gaps, 0 duplicates, survives a hard kill |
| New API | **Deployed.** Every route answers on sample tokens, except candles (waiting on decimals) and funding (external API limit, same on the old API) |
| Old vs new | All 8,292,024 `pulse_evm` trades present; every difference explained by a design rule |
| Live push latency | **Measured for 50 minutes before QuickNode's daily limit cut it**: socket to Redis about 0.26 ms on average, 0 frames dropped |
| 6 hour live reliability | **Not done yet.** Waits for QuickNode's daily limit to reset. A watcher restarts it on its own |

## 2. Rebuild timings (wall clock, 16 vCPU node)

| Step | Time | Result |
|---|---|---|
| Balances by SQL from Blob, 4 folders at a time | 11 min | 121 of 121 folders, 0 problems |
| Registry, prices, trades, 6 workers | 1 h 22 min | 403,897,664 stored = 403,897,664 decoded |
| State inputs + 8 token-state jobs | 16 min | 2,213,827 tokens, one state row each |
| Hand-over checkpoint | seconds | block 120,626,215, real hash `a6beeedb...ae94` |
| Merge closed months | 12 min | |
| **Total** | **about 2 h 05 min** | Same method as the 11-24 run |

Image `b3391735b9f8` (feat/hood-v3 before the lint-only fix). Code commit `25aa73682c`.

## 3. Data checks (`checks.txt`)

| Check | Result |
|---|---|
| Token state vs recount from trades | 1,801,687 of 1,801,687 equal (trades, buys, USD volume, last block) |
| Bars and trader totals vs trades | 403,897,664 in `candles_1m`, `candles_1h`, `token_trader_stats` |
| Duplicate trade keys | 0 |
| Flap tokens | 398,470 registered as `flap`; 0 without a launch event |
| Known router as trader | 0 trades |
| Unknown never zero | No row with `liquidity_known = 0` carries a value; v4 main markets "not known" until next swap (designed); historic cohorts "not known" (designed) |
| Holders, 300 sampled | Every difference from raw positive balances is 1 or 2: the curve and pool contracts the design excludes |

## 4. Live indexing, durable path (`handover.txt`, `restart_test.txt`)

| Check | Result |
|---|---|
| Start | Block 120,626,216, parent hash accepted, no halt |
| Across the hand-over | 0 duplicate trade keys; blocks contiguous |
| Hard kill (force delete) | Resumed at the next window, handled the in-doubt window, 0 duplicates |
| Several hours | At 07:00 IST: 6,424 blocks, all unique and contiguous; 5,266 trades, 0 duplicates. Still running |
| Speed | About 20 blocks a minute. The public RPC throttles (HTTP 429). The chain head is about 2 million blocks ahead; closing that gap is not the goal |

## 5. RPC problems found and fixed overnight

| Problem | Fix |
|---|---|
| Public RPC answers 429 to most calls | FIX5 (merged): client rate limiter `ST_EVM_RPC_MAX_RPS`, batch size `ST_EVM_FOLD_RPC_BATCH`, "request limit reached" treated as throttling. Fold runs at 5 calls a second |
| QuickNode caps 15 calls a second; batches of 20 failed | Same fix (batch 10, cap 12) |
| QuickNode refuses a 20-block all-logs window (HTTP 413) | Fold HTTP stays on the public RPC; QuickNode used only for the live socket |
| QuickNode **daily** request limit reached at about 06:30 IST | Partly caused by my independent latency observer (a second subscription). Live path switched off so the fold does not restart in a loop; `live6h/qn_watch.sh` checks every 30 min and turns it back on |

## 6. Live push (`live6h/`)

Measured 06:00 to 06:50 IST with the live path on, Redis on the evm node, the old indexer off (one publisher):

| Measure | Value |
|---|---|
| Socket message to in-process queue, mean | 0.04 ms (2,319 frames) |
| Socket message to Redis acknowledgement, mean | 0.26 ms |
| Frames published / dropped | 5,176 / 0 in the first 10 minutes |
| Socket reconnects before the QuickNode limit | 0 |
| Trader lookups | 501 ok, 60 not found, 0 failed (first 3 min) |
| WebSocket server | Running and forwarding `robinhood:pulse:events` (not marked ready: its Postgres is off) |

Not measured yet: percentiles over an hour, latency chain to client against an independent observer (the observer needs a second QuickNode subscription; the plan cannot hold two), frames vs committed rows (the fold is 2 million blocks behind the head, so they do not overlap), Redis-outage and socket-drop recovery, 6 hours of reliability.

## 7. New API (`api/routes.tsv`, `bench_reads_rebuilt_small_node.tsv`, `compare_pulse_evm.txt`)

* 6 tokens (busiest, Flap, graduated Pons, Uniswap v3 pool token, a 7-trade token, a token also in `pulse_evm`) x 12 routes + pulse + search: all 200 except candles 503 ("decimals not known yet": the metadata worker had filled 2,064 tokens by 07:00, busiest first) and funding 502 (Alchemy 429, the same on the old API).
* Reads in ClickHouse on the small 4 vCPU node: 4 to 30 ms, except the busiest token's top traders 108 ms and K5 298 ms.
* Old vs new: all 8,292,024 `pulse_evm` trade keys present; side 100% equal; token amounts 100% equal; 3,859,558 Pons quote amounts differ and every one equals old + fee + tax (new stores the gross amount, by design); trader 87% equal (new trader rule, by design).

## 8. Changes made on the testing cluster (all in ft-1, nothing in production)

* Deleted: `robinhood` (old), `robinhood_seq`, `robinhood_live1`, `robinhood_run1`, `rh_trial`, `rh_par`, `rh_bench`, `rh_test`. `pulse_evm` untouched.
* Node pool `ft1evmxl` (16 vCPU) added for the load and deleted after. Quota and ClickHouse limits restored.
* Running: `clickhouse-evm`, `evm-fold` (live off until QuickNode resets), `evm-enrich` (image mirror off: its target is the production image store), `evm-api` (new routes on), `evm-api-old` (comparison), `redis` (moved to the evm node), `st-ws-server` (moved to the evm node).

## 9. Next round (2026-11-25 afternoon): raw data in ClickHouse

* Tail archive `v1-tail/` added (blocks 120,626,216 to 122,923,203). Raw coverage is now 0 to 122,923,203.
* Decision D9: all raw data is kept in the testing ClickHouse, database `robinhood_raw`, so `robinhood` can be rebuilt without Blob. Disk grown to 512 GiB.
* Code: FIX14 (several archive prefixes, any folder boundary), FIX15 (`HOOD_RAW_SOURCE=clickhouse`).
* Full rebuild from `robinhood_raw` follows; results in `evidence/raw-load-2026-11-25/` and a new section here.
