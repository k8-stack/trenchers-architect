# Issue 3 (phantom / forked trades) — evidence index, 2026-10-06

Deployed code: solana-terminal `af9b3b44b` (st-indexerd, st-api, st-ws-server, st-botd image tags, checked 10:38Z). Part A branch: `origin/feat/counters-exact` @ `837d0822e`.
Prod ClickHouse 24.8.14, `--readonly 1`. Prometheus port-forward 19151 (stopped). Lab ClickHouse `clickhouse-lab-0` (lab_ro). Platform DB via trenchers-ops-ro `db_query`. Public RPC `https://api.mainnet-beta.solana.com`.
Window: finalized slots 452,079,458..453,879,458 = 2026-09-30 20:21:21Z .. 2026-10-06 10:09:36Z (5.575 d).

## Helpers
| File | Use |
|---|---|
| chq.sh | one prod SELECT, appends SQL + output |
| chqf.sh | prod SQL file with `{SKIPPED}` replaced by the slot list of 30-*.json (piped on stdin) |
| labf.sh / lab.sh | lab ClickHouse (password read from secret at run time) |
| pq.sh | PromQL via localhost:19151 |
| rpc.py, skipped.py, sigsample.py | public RPC helpers: skipped-slot fetch (20k-slot getBlocks chunks), signature-status sample (seed 7) |

## Files
| File | Content |
|---|---|
| 11-ch-mvs-on-trades.txt | MVs on pulse.trades and their targets; all pulse MVs and sources; table sizes |
| 12-ch-trades-columns.txt | pulse.trades columns, partition and sort key |
| 13-ch-projections-summary.txt | trades has no projection, engine (TTL to cold after 60 d); mint_price_summary (ath_high max) and trader_pnl_daily schemas; 484 pulse mutations in 30 d |
| 14-ch-other-tables.txt | sort keys of creates/transfers/...; transfers in abandoned slots on 10-05 (174 rows); creates (8) |
| 20-prom-rates.txt | T7 phantom rows/skipped/audited slots, fork reinclusions, door lane pairs, J7 phantom rows, heal inserted rows, late frames, resubscribes (24 h, 7 d) |
| 21-commitment-lag-public-rpc.txt | processed/confirmed/finalized getSlot x20; slot time 268 ms |
| 22-prom-stream-cost.txt | helius_stream_bytes_total by stream (A 492 GB/24 h), credits used vs limit |
| 30-skipped-slots-public-rpc.json | 1,361 finalized-skipped slots in the window (getBlocks finalized) |
| 30b-skipped-slots-older-day.json | 496 skipped slots, 445,500,000..445,823,999 (2026-09-09 02:43Z..09-10 07:12Z) |
| 31-ch-phantom-rows-skipped-slots.txt | EXPLAIN + per-day phantom rows, slots, sigs, mints, volume, fees, ingest lag; older-day sample |
| 32-phantom-rows.tsv | every stored row in an abandoned slot (5,122) |
| 33-twins-of-phantoms.sql.txt / .tsv | stored copies of phantom signatures at other slots within [s-20, s+200] (1,919 rows) |
| 34-phantom-twin-analysis.txt | twin gaps and delays, door-ledger cross-check, chain-status classes, per-day rates, venues |
| 35-phantom-sig-statuses-public-rpc.json | raw getSignatureStatuses answers for looked-up phantom signatures |
| 37-ch-phantom-ath.txt | tokens whose stored ATH equals a phantom price (18) |
| 38-ch-phantom-candles.txt | 1 s candles touched (2,266) and created only by phantoms (1,684) |
| 39-ch-ingest-breaks.txt, 39b-phantom-finalized-rows.tsv | ingest_breaks census; J7 phantom_finalized all in produced slots; 20/20 sampled signatures finalized in the flagged slot |
| 40-ch-trade-key-breaks.txt | trade_key_breaks schema and per-day counts |
| 41-fork-pairs-kept1.tsv, 42-fork-pair-canonical-full.txt, 42-kept-phantom-pairs.json | every fork pair in the window classified against the finalized chain (door kept phantom 46 % by signature) |
| 50-lab-signals-frames.txt | bot signal frames in abandoned slots (4,474) |
| 51-pg-bot-trades-phantom-trigger.txt | bot_trades with trigger_slot in an abandoned slot (6 paper sells, 0 live) |
| 52-lab-and-chain-notes.txt | slot-time arithmetic |
| 60-part-a-b-gap-review.txt | review of parts A and B: staging flags off, OutOfWindow passthrough, best-effort broadcast, B keeps the lower-slot copy (phantom in 1,640 of 1,831 twins) |
| 70-latency-today-prom.txt | trade row block -> commit freshness (p50 ~3 s), flush reasons (age every 5 s), who waits on durable trades |
| 71-confirm-delay-public-rpc.txt, conflag.py | per-slot block -> confirmed delay, public RPC slotsUpdatesSubscribe (17 min, 3,403 slots, p50 151 ms from block complete) |

## Code references (read-only)
- `af9b3b44b`: laser.rs:1016-1020 (Processed default), :1954-2010 (request, no slots filter); st-indexerd.rs:24133-24148 (signals:trades bridge), :27342/:27473 (streams B/T commitment); gap_heal.rs:5077 (replay Processed); persistence/clickhouse.rs:16249/:16260 (door window 15 min / 400k), :16634-16637, :16860-16867 (fork reinclusion keeps first copy), :16820-16823 (promised getSignatureStatuses repair, not implemented), :14598-14747 (TradeRow, no finality column), :19256-19272 (live flush); consistency_jobs.rs:1118-1280 (T7); recount.rs:14-47, :395-441 (J7); slot_ledger.rs:2421-2427 (J1 verdict); candle_repair.rs:124-131, :2916-2920; registry/mod.rs:15768-15781 (raise-only counters); chain_catchup.rs:1597-1603 (until anchor).
- Earlier line-level survey of the same commit: `../../../evidence/2026-10-05-R1R2/counters/BD-stream-forks-gaps.md`.
- `837d0822e` (part A): confirmed_gate.rs (module doc :1-80, flags and outcomes), slot_status.rs:113 (WINDOW_SLOTS 8192), :720 (subscribe_abandoned); docs/architecture/st-indexerd.md "Confirmation gate"; k8s/staging/apps/st-indexerd.yaml (ST_SLOT_STATUS=1, CH_CONFIRMED_GATE=0). Staging deploy image 3f155be75 has neither flag (kubectl, 11:12Z).
- Frontend `trenchers_fe` origin/main `ea733b0d5`: no public-trade retraction handling (grep retract|trade_removed|commitment).
- SDK: helius-laserstream-0.4.1/src/client.rs:102-113, 195-216 (internal processed slot sub, hidden).

## External sources
- Triton Yellowstone slot statuses, not every slot gets a finalized notification, mark ancestors: https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions
- Helius slot monitoring (filterByCommitment:false, parentSlot): https://www.helius.dev/docs/grpc/slot-and-block-monitoring ; billing: https://www.helius.dev/docs/billing/plans
- ClickHouse lightweight DELETE (mask, projections): https://clickhouse.com/docs/en/sql-reference/statements/delete ; MVs are insert triggers: https://clickhouse.com/docs/en/materialized-view
- Alpenglow not activated 2026-09-28: https://cryptoticker.io/en/solana-alpenglow-mainnet-date-missed/ ; https://solana.com/upgrades/alpenglow
- Prior decisions: architect/data-platform/adr/ADR-009-reorg-handling.md; architect/redesign/FINDINGS.md F-001..F-008, F-160.
