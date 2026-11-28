# ARCHIVE AND REPLAY AUDIT

| Field | Value |
|---|---|
| Purpose | What the raw Base archive holds, and (Part B) what the code can replay from it |
| Summary | Part A done. Blob has Base "pass 1": launchpad-contract logs only, 30 of 43 block folders, 19.0M to 48.31M, 10.56 GB. It is NOT a replayable full archive: no pool swap logs, no calldata, no receipts L1 fee fields, no manifest. Part B pending |
| Status | PART A DONE, PART B PENDING |
| Owner session | phase 0 discovery agent (Part A) |
| Last updated | 2026-11-25 |
| Sources | `evidence/phase0/base_pass1_*`, `base_parquet_schema.txt`, `base_sample_analysis.txt`, `vm_logs_tails.txt`, `vm_scripts.txt`, `blob_other_prefixes.txt` |
| Open questions | Is a second pass (pool and token logs, receipts) planned? Is the 19.0M start intended (Base block 19.0M is about 2024-02)? Do we need blocks before 19.0M? |
| Next actions | Phase 1 code audit fills Part B. Decide archive scope in DECISIONS.md before any more download |

## Part A: what the raw archive holds

### A1. Location and layout (MEASURED)

| Item | Value |
|---|---|
| Account / container | `hoodbfd1f2b8` / `hood-backfill` |
| Prefix | `base/v1/pass1/` (Robinhood equivalent is `v1/`; BSC is `bsc/v1/`) |
| Contents | `meta.json` (23.5 KB), `state/<start10>.json` (30 files), `raw/{blocks,logs,transactions}/<start10>-<end10>/part-NNNNN.parquet` |
| Blobs / bytes | 1,444 blobs, 10,555,131,787 B |
| By dataset | blocks 471 files 1.05 GB; logs 471 files 7.41 GB; transactions 471 files 2.10 GB |
| `manifest.json` | ABSENT. Robinhood scripts (`folder_list`, `fetch_manifest`) need it. `manifest.py --verify-hash` was never run because the run was stopped. Per-folder `state/*.json` hold part path, row count, bytes, sha256 and can substitute |
| Format | Parquet, zstd, one row group per part |
| Last write | 2026-11-25 08:48 GMT |

### A2. Coverage (MEASURED)

| Item | Value |
|---|---|
| Target (`meta.json`) | blocks 19,000,000 to 61,679,572, chunk 1,000,000 (43 folders), created 2026-11-24 13:21 |
| Present | 30 folders, 19M to 49M. Same folder set in all three datasets, no gaps or overlaps between folder names |
| Complete folders | 28 (19M to 46M) |
| Partial | 47M: next_block 47,960,913 of 48,000,000 (`done:false`). 48M: next_block 48,311,208 of 49,000,000. So a hole of 39,087 blocks at 47,960,913 to 47,999,999 and the tail 48,311,208 to 48,999,999 (689 k blocks) |
| Missing | 49M to 61,679,572 = 12.68 M blocks, about 30% of target. Log says 68.3% done, 15 chunks pending |
| Rows (sum of state files) | logs 100,590,655; transactions 39,830,561; blocks 14,129,538 |
| Growth | Rows per 1M blocks: under 1 M until 24M, 4 to 8 M logs from 33M, peak 15.3 M logs in 41M. Recent folders (47M) not yet seen at full density |
| Gaps inside folders | not checked per block. Blocks are SPARSE by design (`dense:false`): only blocks that contain a selected log |

### A3. What was selected (MEASURED, `meta.json` and sample)

| Item | Value |
|---|---|
| Selection | `pass: pass1`, `dense: false`, `join_mode: Default`, 194 plain addresses, no giants allow-list |
| Labels | Flaunch 29, Doppler 25, BaseStonk 22, Clanker 19, o1 19, Virtuals 14, Zora 10, Pangea 10, Base.meme 9, Embow 9, Pools CCA 7, Rwagmi 6, TheStonks 5, Flap 4, Bankr 3, Klik 2, Feel.cash 1 |
| Sample check (logs part 33M, 187,756 rows) | 100% of rows come from 26 addresses inside the 194. Zora 168,811, Clanker 13,487, Flaunch 3,847, Doppler 1,585, Virtuals 26 |
| Consequence | Logs of the launchpad CONTRACTS only. Swaps in Uniswap v2/v3/v4 pools, Aerodrome, Transfer logs of tokens, and pool creations outside the 194 addresses are NOT in the archive (ESTIMATE from address list; confirm in Phase 1 by checking whether `Swap` topic0 appears at all) |

### A4. Schema (MEASURED, read from one file per dataset, folder 33M part-00001)

| Dataset | Columns |
|---|---|
| blocks | number u64, hash, parent_hash, timestamp (binary) |
| logs | log_index, transaction_index, transaction_hash, block_number, address, data, topic0..topic3 |
| transactions | block_number, from, hash, nonce, to, transaction_index, value, effective_gas_price, gas_used, contract_address, type, status, sighash |

| Needed for Base | In archive? |
|---|---|
| Full calldata (`input`) | NO, only 4 byte `sighash` |
| Receipts | PARTIAL: status, gas_used, effective_gas_price, contract_address. No receipt `logsBloom`, no cumulative gas |
| L1 data fee fields (`l1_fee`, `l1_gas_used`, `l1_fee_scalar`, blob fee) | NO. Branch has migration `20261123200001_evm_l1_fee.sql` that needs them. Must come from RPC receipts or a second pass |
| Block gas used, base fee, miner, size | NO (blocks has 4 columns) |
| Traces / internal transfers | NO |
| Token transfer logs for non-launchpad tokens | NO |

Robinhood comparison: Robinhood `v1/` is 141.97 GB and was dense (all logs). Base pass 1 is a SPARSE launchpad extract, a different product.

### A5. Other Base-related things in the Blob account

`bsc/v1/` (13.32 GB, BSC pass 1, 42 chunks pending), `v1/` and `v1-tail/` (Robinhood). None hold Base. Nothing else under `base/`.

### A6. Replay readiness

| Check | Result |
|---|---|
| Can `scripts/hood/_common.sh` read it as is? | NO. It expects `v1/raw/...` and a `manifest.json`. Needs `HOOD_ARCHIVES` style prefix change (`base/v1/pass1`) and manifest generation |
| Can the trade engine rebuild swaps from it? | NO, see A3 and A4 (no swap logs, no calldata) |
| Can launch/token registry be rebuilt from it? | PARTLY: launchpad contract logs from the 194 addresses, folders 19M to 46.99M complete |
| Integrity | sha256 per part is in `state/*.json`; not verified in this audit (would need a full download) |

### A7. Defects and decisions needed

| # | Item |
|---|---|
| A-1 | Pass 1 is filtered and incomplete; a complete archive needs a second pass (all logs of pools and tokens, or full dense) plus receipts for L1 fee. Cost and HyperSync rate (15 to 22 req/min) must be MEASURED for a dense run |
| A-2 | 47M folder was left `done:false` at 47,960,913 while the 48M folder was started: a hole between them unless resumed |
| A-3 | No `manifest.json`; Robinhood tooling cannot enumerate it |
| A-4 | Block timestamps stored as binary (hex-like) not integers; check decode before use |
| A-5 | Archive is the only copy; no second copy or soft-delete info checked |

## Part B: code side (pending)
