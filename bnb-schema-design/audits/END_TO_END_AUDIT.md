# BNB end-to-end audit (phase 1 synthesis)

- Purpose: one page that ties the six phase 0/1 audits into a single picture of the BNB data path.
- Summary: origin/BNB runs the old Robinhood evm-indexer in the shared `pulse_evm` database with none of the v3 safeguards; every stage from raw data to the frontend has a blocking defect. Decision D2 replaces it with evm-fold.
- Status: COMPLETE
- Owner session: main (2026-11-25)
- Last updated: 2026-11-25
- Sources: INFRASTRUCTURE_AUDIT.md, CURRENT_SCHEMA_AUDIT.md, QUERY_WORKLOAD_AUDIT.md, API_AND_FRONTEND_AUDIT.md, INDEXER_CORRECTNESS_AUDIT.md, ARCHIVE_AND_REPLAY_AUDIT.md, references/, code at origin/BNB 444597b2b8
- Open questions: BNB block rate, reorg depth, swap venue shares (phase 2 census)
- Next actions: census, then decoders, schema redesign, raw pass 2 shape

## 1. The path today, stage by stage

| Stage | What exists on origin/BNB | Worst defect | IDs |
|---|---|---|---|
| Raw data | Sparse HyperSync pass 1 in Blob `bsc/v1/pass1/`: 74 launchpad addresses, blocks 39.0M to 95.7M (about 58% of target, MEASURED), no calldata, no manifest. No raw capture in the indexer | Any decoder fix needs a new chain download; PancakeSwap absent | INF-*, ARC-01 |
| Ingest | evm-indexer: socket plus `eth_getLogs` walk 1M blocks deep, launchpad curves (Flap, Four.meme, OpenFour), Pancake v2 graduated pairs, a v4 lane | Pancake v3/Infinity and every non-launchpad token missing; no RPC limiter | IDX-04, IDX-07, ARC-03 |
| Correctness | In-memory dedup set, no insert tokens, empty block hash in checkpoints, removed logs dropped | Retry doubles candle and trader sums; reorgs never repaired | IDX-01, IDX-02, IDX-03 |
| Attribution and price | Three trader rules, no router list; `value_usd_e6` 0 on every row; WBNB has no USD | Routers shown as traders; no dollars; unknown stored as 0 | IDX-05, IDX-06, SCH-04 |
| Storage | Shared `pulse_evm` with Robinhood; chain is only the first sort column; day partitions; MVs need a manual pass, hold 0 rows on ft-1 (MEASURED) | One chain's maintenance truncates the other's derived tables | SCH-01, SCH-03, SCH-05 |
| Reads | `/pulse` scans 7 days of trades with FINAL plus whole-chain token and holder tables every 2 s; `/tokens/{t}` hashes the whole chain per token | Breaks the 3 GB memory cap at about 50 trades/s (ESTIMATE) | QRY-01, QRY-02, QRY-03 |
| API and FE | No BNB frontend (FE hardwired to robinhood); adapters turn null into 0; ws relay robinhood only; trading path caps at newest 5,000 graduates | Product cannot show BNB at all | API-01, API-03, API-05..08 |
| CI | Real ClickHouse tests `#[ignore]`d; CI job runs migrations only and never for feat/bnb-v3 | Green build proves nothing | IDX-12 |

## 2. Writer to tables (summary)

| Writer | Tables | Insert behaviour |
|---|---|---|
| evm-indexer launchpad lane | `pulse_evm.trades`, `tokens`, `token_holders`, `lane_cursors` | Batched, no insert token, block hash "" in cursor |
| v2 lane | `trades`, `v2_pairs` | `*_known` flags all 0 (`v2_lane.rs:337`) |
| pool (v4) lane | `trades`, `pools` | Trader = `tx.from` |
| MVs | `candles_*`, `trader_daily` | No dedup window; folds retries twice |

Full map: INDEXER_CORRECTNESS_AUDIT.md section 2. Reader map: QUERY_WORKLOAD_AUDIT.md.

## 3. What the Robinhood v3 code already solves (reason for D2)

| Defect class | evm-fold mechanism (feat/hood-v3) |
|---|---|
| Duplicate writes | Per-table insert token `<table>:<start>-<end>:<epoch>` plus dedup window; R3-1 half-window guard (run.rs:530-598) with harness test |
| Checkpoints and reorgs | Real block hash, hash ring, scoped delete, epoch bump |
| Raw archive | `raw_*` tables, Blob export, parallel backfill by folder |
| Trader and price | One trader rule with router list; quote assets with one-hop USD |
| Reads | read_v3 statements designed from measured queries (Q01, FIX9) |
| CI | `hood-fold-clickhouse.yml` real ClickHouse gate |

What must be re-derived for BNB, not copied: see references/TRANSFERABILITY_MATRIX.md (venues, quote seed, router list, timing constants, partition size, registry memory).

## Defects

Every defect of the six audits is in open-items/OPEN_ITEMS.md (85 rows plus REF-01..08). None new here.
