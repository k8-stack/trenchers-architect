# End to end audit

| Field | Value |
|---|---|
| Purpose | One-page verdict on the existing Base data platform, joining the six detailed audits |
| Summary | Base has no working data platform. The code is the old Robinhood indexer pointed at Base, writing into Robinhood's database; it was never deployed; no Base data exists anywhere except a partial launchpad-only Blob extract. Nothing needs migrating; Base can be built clean on evm-fold |
| Status | COMPLETE |
| Owner session | main orchestrator |
| Last updated | 2026-11-25 |
| Sources | the six audits in this folder; references/; evidence/phase0/; open-items/OPEN_ITEMS.md (84 items) |
| Open questions | Base workload cardinalities (phase 2); archive scope (phase 3) |
| Next actions | phase 2 chain workload measurement; P01 bring evm-fold onto feat/base-v3; phase 3 requirements |

## 1. The answer

| Question | Answer | Evidence |
|---|---|---|
| Does Base have its own indexer? | No. It is `evm-indexer` with `ST_EVM_CHAIN=base`; default chain is `robinhood` | `config.rs:160` on origin/Base (verified) |
| Its own database? | No. `pulse_evm` is hard-coded | `bin/evm_indexer.rs:302` (verified) |
| Its own reader? | No. `read.rs` is byte-identical to `robinhood` | md5 9cc83cf6... on both branches (verified) |
| Is it deployed anywhere? | No. Not in production, not on ft-1; `evm-lane.yaml` has Base only as a comment | INFRASTRUCTURE_AUDIT |
| Any Base data? | Zero rows in any ClickHouse. Blob `base/v1/pass1/`: 10.56 GB, blocks 19M to 49M partial, launchpad contracts only | INFRASTRUCTURE_AUDIT, ARCHIVE_AND_REPLAY_AUDIT A |
| Frontend? | No Base page, URL or chain constant | API_AND_FRONTEND_AUDIT |
| Trading? | Works per chain on `/evm/{chain}/trade`; L1 fee settled correctly; minor fee-bound defects | API_AND_FRONTEND_AUDIT B-TRD-* |
| Has evm-fold? | No. Base lacks all 181 `feat/hood-v3` commits; 15 files changed on both sides | git rev-list (verified) |

## 2. What this means

1. **No migration.** There is no Base data and no Base reader in use. The old `pulse_evm` path is abandoned for Base, not migrated. The "old vs new on the overlap" data check of PROMPT section 8 has nothing to compare; it is replaced by a check against the chain itself (RPC recount on sample blocks).
2. **The real work is three things:** (a) evm-fold made chain-generic and pointed at database `base`; (b) Base venues the fold does not know (Uniswap v2/v3/v4, Aerodrome, Base launchpads); (c) a raw archive that actually holds what the decoders need.
3. **Trading code is the one Base-specific asset worth keeping** (chain profile, Base v4 hook families, L1 fee). It must survive the evm-fold merge.

## 3. Defects by area (full list in OPEN_ITEMS.md)

| Area | Critical | High | Medium | Low | Main issue |
|---|---|---|---|---|---|
| Schema (B-SCH) | 2 | 5 | 5 | 0 | shared database; pool trades never reach derived tables |
| Indexer (B-IDX) | 5 | 9 | 6 | 1 | no dedup tokens, no reorgs, venues missing |
| Queries (B-QRY) | 0 | 4 | 6 | 2 | board 8.4M rows, day-partition read floor |
| API (B-API) | 0 | 1 | 3 | 1 | nothing wired for Base |
| Trading (B-TRD) | 0 | 0 | 2 | 4 | L1 fee in quote bound |
| Archive (B-ARC) | 1 | 2 | 2 | 0 | launchpad-only, incomplete |
| Infra (B-INF) | 0 | 1 | 2 | 2 | no Base RPC |
| Inherited from evm-fold (B-INH) | 1 | 6 | 4 | 2 | fold hard-wired to Robinhood; registry in RAM |
| Orchestration (B-ORC) | 0 | 1 | 2 | 0 | no Base ClickHouse CI job |

## 4. Facts that change the Robinhood playbook for Base

| Fact | Value | Label |
|---|---|---|
| Block time | 0.2 s, 432,000 blocks a day | MEASURED (evidence/phase0/block-time-2026-11-25.txt) |
| Chain head | 62,114,163 on 2026-11-25 | MEASURED |
| New v4 pools a day | about 3,890 | MEASURED by repo census, not by us |
| Robinhood window 20 blocks | 2 s there, 4 s on Base | derived |

## 5. Maps

The Writer -> Tables -> insert behaviour map is in INDEXER_CORRECTNESS_AUDIT.md. The Reader -> Query -> Tables -> Columns -> access pattern map is in QUERY_WORKLOAD_AUDIT.md. Both describe code that will be replaced; they serve as the requirement list for the new readers (every product read they show must have a statement in design/QUERY_DESIGN.md).
