# Platform audit and multi-chain redesign (2026-10)

Status: **DRAFT COMPLETE** (all 17 docs + 19 ADRs + evidence index written
2026-10-29/30; awaiting Anand's review and the Part C product answers) ·
read-only investigation, no implementation, nothing in prod changed.

**Start with the executive summary at the top of
[`17-target-architecture-roadmap.md`](17-target-architecture-roadmap.md):**
five things to do this week, five decisions, five questions only Anand can
answer. The dated cliffs (Redis ≈10-31/11-01, ClickHouse disk ≈11-01,
Helius credits ≈11-06) are there too.

Entry point for the first-principles infrastructure audit of TrenchersAI
production and the multi-chain (Robinhood-first) target architecture. The
mission is in [`00-BRIEF.md`](00-BRIEF.md); the rules every document follows
are in [`CONVENTIONS.md`](CONVENTIONS.md).

This package extends, and where the facts moved supersedes,
`architect/data-platform/` (rev 2, 2026-09-14). It does not replace the
ClickHouse program (`architect/clickhouse-optimization/`) or the realtime
findings ledger (`architect/redesign/FINDINGS.md`); it cites them.

## How to read

1. `01-service-inventory.md` for what is actually deployed.
2. `02` → `04` for the indexer, in data order.
3. `05` for the measured workload; every later number traces back here.
4. `06` → `10` for each downstream system.
5. `11` for what "Robinhood" means and the multi-chain model.
6. `12`, `13` for failure modes and event accounting across the whole system.
7. `14` → `17` for the alternatives, the options, the capacity model and the recommendation.
8. `EVIDENCE.md` for the evidence index and every unresolved question.

## Documents

| # | File | Brief phase | Stream status |
|---|---|---|---|
| 00 | `00-README.md`, `00-BRIEF.md`, `CONVENTIONS.md` | – | written |
| 01 | `01-service-inventory.md` | 0 | DRAFT written 2026-10-29 (14 findings, 6×P1; 13-row SPOF table) |
| 02 | `02-ingestion-helius.md` | 1A | DRAFT written 2026-10-29 (12 findings, 5×P1) |
| 03 | `03-indexer-core.md` | 1B (registry, tasks, parse, fold, concurrency, memory, restart) | DRAFT written 2026-10-29 (21 findings, 7×P1; per-stage cost/bound/ordering table for doc 14) |
| 04 | `04-indexer-outputs.md` | 1B (candles, holders, counters, PnL, signals, rooms, CH writers, Redis publishers, background jobs) | DRAFT written 2026-10-29 (17 findings, 3×P1 incl. live holder-walk SQL bug PA-04-01) |
| 05 | `05-workload-baseline.md` | 1C, 2 | DRAFT written 2026-10-29 (20 findings; baseline table for 14–16; 72 h window 10-26 17:30Z → 10-29 17:30Z) |
| 06 | `06-redis-audit.md` | 3 | DRAFT written 2026-10-29 (17 findings, 4×P1; 3 live snapshots 17:59Z–18:11Z; 25% SCAN sample) |
| 07 | `07-clickhouse-postgres-audit.md` | 4A, 4B | DRAFT written 2026-10-29 (25 findings, 6×P1; Part C data-ownership table; all CH totals from in-pod client) |
| 08 | `08-ws-and-frontend.md` | 5 | DRAFT written 2026-10-29 (18 findings, 1×P1) |
| 09 | `09-bots-and-execution.md` | 1 (execution pipeline) | DRAFT written 2026-10-29 (17 findings, 7×P1; 12 invariants; 18 failure rows EX-01..18) |
| 10 | `10-api-and-serving.md` | 1 (st-api, mcpd, ai read paths) | DRAFT written 2026-10-29 (21 findings, 3×P1; all 348 routes in Appendix A; pool-timeout root cause PA-10-01) |
| 11 | `11-multichain-robinhood.md` | 6 | DRAFT written 2026-10-29 (18 findings; 15 product questions in Part C need Anand) |
| 12 | `12-failure-matrix.md` | 7 | DRAFT written 2026-10-30 (102 FM rows across 7 blocks; top-20 ranked; cascade map; cross-chain table; 7 new PA-12 findings; CSV in evidence/12-failures/) |
| 13 | `13-event-accounting.md` | 8 | DRAFT written 2026-10-30 (19 findings; 72 h ledger; resolves 5 of doc-05's 6 disagreements; observability contract in Part 7) |
| 14 | `14-indexer-alternatives.md` | 1B alternatives | DRAFT written 2026-10-29 (12 findings; 6 candidates ranked; all ceilings [Modelled]; experiments E1–E10) |
| 15 | `15-architecture-options.md` | 9 | DRAFT written 2026-10-30 (options A/B/C/D, 14 findings; recommends D → B, C gated on E9; scoring in evidence/15-options/) |
| 16 | `16-capacity-and-cost.md` | 10 | DRAFT written 2026-10-30 (8 scenarios; cliffs dated; recompute model in evidence/16-capacity/model.py) |
| 17 | `17-target-architecture-roadmap.md` | 11 | DRAFT written 2026-10-30 (15 findings; R-01..R-38; 19 ADRs in adr/) |
| – | `adr/ADR-018..036-*.md` | 11 | written 2026-10-30 (19 ADRs, numbered after data-platform rev 2's 001–017; each states what it supersedes/confirms/retires) |
| – | `EVIDENCE.md` + `evidence/findings-index.csv` | all | written 2026-10-30 for docs 01–14 (358 IDs: 238 PA, 18 EX, 102 FM; 31 same-mechanism groups; 18 cross-doc inconsistencies I-01..I-18 reconciled in doc 17 §Reconciliation); §11 filled for 15–17 + ADRs; CSV covers 01–14 only |
| – | `evidence/<NN>-*/` | all | raw outputs per stream |

## Pinned sources

See `CONVENTIONS.md` §2. Backend at `d0dc05d9a`, frontend at `96fd1238a`,
prod running `5a5c9f8a6` / `b02340a44` as of 2026-10-29 17:50Z.

## Context at the start of the audit (2026-10-29 17:50Z)

Recorded so measurement windows can be read correctly:

- 79 alerts firing, 11 critical. Active at 17:48Z: `StApiErrors` (Postgres
  pool timed out), `PersistTradeFailed` (62 occurrences), `ApiHighLatencyP99`.
  Later established: the 62 `PersistTradeFailed` lines were all PAPER trades
  (doc 09 PA-09-01; 0 live persist failures in the 24 h to 18:01Z), the
  incident began ≈17:10Z not 17:40Z (docs 05 PA-05-15, 10), and its root
  cause is the tracked-wallet position-card recompute holding the Postgres
  pool (doc 10 PA-10-01). Any telemetry window covering 2026-10-29 17:10Z
  onward is an incident window, not a baseline.
- Also firing: `RpcCreditBurnRateCeiling` (>3M/day), `RollupDriftFromMintDaily`
  (candles_1m and trader_pnl_daily vs mint_daily), `SettledDaysHoldDuplicateKeys`
  (13 settled days of `pulse.trades`), `IndexerCgroupUsageHigh` (>85%),
  `HeliusCreditsProjectedExhaustion` (7 days), `ClickHouseRawScanShareHigh`
  (36% of per-mint rollup reads from raw scans), `PulseLossForceRefreshStorm`.
- Prod cluster: 12 nodes, Azure cost run-rate ≈ $3.8k/mo (ops `ops_overview`).
- **ClickHouse local disk growing ≈150 GB/day (found 18:15Z while verifying
  doc 05):** `clickhouse-data-clickhouse-0` 445 GB at 10-28 18:10Z → 600 GB at
  10-29 18:10Z (kubelet PVC series; 470 GB seven days earlier). Attribution
  (in-pod `clickhouse-client`, `system.parts` + `system.query_log`, 24 h):
  database `wallet_tracker` = 211 GiB on the `default` (local) disk, 140 GiB of
  it modified in 24 h; user `wt_walker` inserted 631 GiB into
  `wallet_tracker.raw_tx`, 100 GiB into `wallet_tx`, 45 GiB into `legs` (the
  `wbf-import-*` Jobs on the `wbfimp` pool, doc 01 PA-01-07). `wallet_tracker`
  is not on the blob tier. `pulse` grew 57 GiB on local disk in the same 24 h.
  Free space 447 GB at 18:13Z → full in ≈3 days at this rate; a full disk is
  the known deadlock (memory `ch-full-disk-deadlock-and-old-parts-lever`).
  The MCP read-only CH user sees only `pulse.*`, so `ch_query` on
  `system.parts` under-reports total usage by the whole `wallet_tracker`
  database: stream 07 must use the in-pod client for totals. Reported to
  Anand 18:20Z; no action taken by the audit.
- **Redis at 85% of `maxmemory` (verified 18:19Z from the exporter):** 3.39 GB
  used of 3.98 GB, +0.21 GB/24 h, +0.92 GB/72 h → full in ≈2–3 days.
  `registry:ledger` 1.68 GB + `registry:snapshot` 1.09 GB = 81.5% of memory
  (doc 06 PA-06-01). Policy is `noeviction`; a full Redis turns `SET NX` into
  an error and `swap_idempotency::claim` fails OPEN on error (PA-06-02), so
  duplicate-swap protection switches off exactly when Redis is full; the pod
  has already served 9.12 M `-OOM` errors since its restart 32 days ago.
  Reported to Anand 18:22Z; no action taken by the audit.
- Deployed workloads (ns `trenchers`): st-indexerd 1, st-api 2, st-ws-server 2,
  st-botd 1, st-ai 1, st-mcpd 2, st-labd 1, st-wallet-tracker 1 + api 2 +
  walker 1, alt-fleetd 1, st-rt-canary 1, venue-idl-watch 1; StatefulSets
  clickhouse 1, clickhouse-lab 1, redis 1.
- Node pools: apparm ×2, botdf8, chpoole4, dataarm8, labdchpool, obsd4,
  stagingarm, stgdata, wbfimp ×3.
