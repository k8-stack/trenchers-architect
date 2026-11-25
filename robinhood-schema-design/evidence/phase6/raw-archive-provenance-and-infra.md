# Robinhood Chain raw archive: provenance, contents, infra (read-only investigation, 2026-11-24)

Labels: MEASURED = observed from data/metadata in this session; CODE/DOC = read in a file; INFERRED; UNKNOWN.
No cloud resource was created, changed or deleted. No SAS/key value is printed. About 15 MB was range-read from Blob (Parquet footers plus 6 small files, 3 small base/bsc footers, meta/manifest HEADs).
Method for Blob reads: Python `urllib` HTTP range requests with the read SAS from `~/.hood-read-sas` (never printed), pyarrow 26.0.1 installed in a throwaway `uv venv` under the scratchpad (not system-wide).

## 0. Headline findings

1. MEASURED: the archive is exactly as the handoff says in structure, and the Parquet schema matches the handoff table 1:1. It is HyperSync-shaped raw data: `transactions` has NO calldata (only the 4-byte `sighash`), NO `input`; `logs` is a selection; `blocks` has only 6 columns (no `l1_block_number`, no gas_limit, no miner, no extra_data/mix_hash).
2. DOC: producer is an external operator tool set (`selection.py`, `downloader.py`, `manifest.py`, `validate.py`, in a folder called `hood-backfill`, plus `README.md`, `SUMMARY.md`), downloading from Envio HyperSync. It is NOT in any repo or on this machine (see section 2). It is NOT the repo code.
3. MEASURED, NEW (not in the handoff): the same container `hood-backfill` now also holds `base/v1/pass1/` (chain_id 8453, meta created 2026-11-24T13:21:30Z) and `bsc/v1/pass1/` (chain_id 56, created 2026-11-24T13:54:06Z), written by the same tooling, being produced right now. The producer VM `hood-bf-vm` is `PowerState/running` (provisioned/started 2026-11-24 13:19:31Z), although the handoff says it is "deallocated... will be deleted once the load is confirmed". So the producer is alive and is being reused.
4. MEASURED: the resource group is `wbf-backfill-rg`, which is the name of the earlier wallet-backfill project's RG. `infra/wallet-backfill-2026-import.md:197` records `az group delete -n wbf-backfill-rg --yes` as the cleanup step of that project, and `infra/wallet-backfill-2024-2025-import.md:10` says "Do NOT delete wbf-backfill-rg". Deleting this RG would destroy the Hood archive (no soft delete, no versioning, no immutability, no lock checked/seen; see section 5). Risk to flag to a human.
5. MEASURED: chain head right now is block 122,281,498 (`eth_blockNumber` on the public RPC, `0x749de1a`, 2026-11-24 14:08 UTC). The archive ends at 120,626,215. Gap = 1,655,282 blocks, about 48 h at the 9.54 blocks/s measured from block timestamps; it grows about 824k blocks/day.

## 1. The handoff document (task 1)

Source: user message at line 5486 of `/home/anand/.claude/projects/-home-anand-TrenchersAI/cbefb5cb-e6bc-47dd-b784-366c9913b909.jsonl` ("read this here we have all data", `<pasted_content id="c482">`). The same text is on disk, byte-identical, at `/home/anand/Downloads/hood-blob-to-clickhouse-handoff.md` (mtime Nov 23 16:49) and `... (1).md` (Nov 24 12:27); verified with `diff` (no difference). The pasted text contained no SAS value, only the placeholder `<read SAS>` and a `generate-sas` command. Full verbatim text is in Appendix A.

Extracted facts (DOC unless noted; MEASURED where I re-verified, marked):

| Item | Value |
|---|---|
| Storage account | `hoodbfd1f2b8`, RG `wbf-backfill-rg`, Germany West Central, Standard LRS, Hot, private (MEASURED: all true, section 5) |
| Container / prefix | `hood-backfill` / `v1/` (MEASURED: container top level is `base/ bsc/ v1/`) |
| Layout | `v1/meta.json`, `v1/manifest.json`, `v1/state/<start>.json` (121 files), `v1/raw/{blocks,transactions,logs}/<start>-<end>/part-NNNNN.parquet` (MEASURED: listing matches) |
| Folder naming | 10-digit zero padded `<start>-<end>`, end-exclusive; last folder `0120000000-0120626216` (shorter) |
| File naming | `part-NNNNN.parquet` (5 digits, from 00001); parts are cut by block range, SAME block ranges across the 3 datasets (MEASURED: first part of each dataset is from 0 to 245,204) |
| Compression | zstd (MEASURED: ZSTD in every sampled row group) |
| Totals | 19,374 files = 19,251 Parquet parts + manifest + meta + 121 state (arithmetic checks); 141.97 GB; blocks 120,626,216 rows, transactions 1,228,551,712, logs 2,761,249,919 (MEASURED: `manifest.json` rows/bytes match) |
| Produced by | download from Envio HyperSync, "Done 100%, whole chain up to 2026-11-22"; scripts `selection.py`, `downloader.py`, `manifest.py`, `validate.py`; VM `hood-bf-vm` (West Europe) |
| Created | meta `created` = 2026-11-22T12:27:09Z (MEASURED); `v1/meta.json` Last-Modified 2026-11-22 12:32:29 GMT, manifest.json 13:49:15 GMT, last log part 12:53:41 GMT (MEASURED, blob HEAD). VM created 2026-11-22T12:05:51Z; storage account created 2026-11-22T11:59:07Z (MEASURED, az). So the entire download + upload took under about 2 hours, wall clock (INFERRED from timestamps; the VM was created 12:05 and the last chain block is 12:25:27 UTC, so the "end block" is the chain head at download start, and the download of 142 GB finished by 13:49).
| Validation | no gaps/overlaps, exactly one row per block, every file sha256 matches manifest; 20 of 20 random blocks identical to the public RPC (`https://rpc.mainnet.chain.robinhood.com`); `validate.py` does this. Manifest has per-part sha256 (MEASURED present for all 19,251 parts) |
| Stated limitations | no internal ETH transfers (HyperSync has no traces for the chain); no Approvals / other logs outside selection; no calldata; no token name/symbol/decimals; no balances |
| Its own decoding plan | Stage 1: copy raw Parquet into ClickHouse `hood_raw` (blocks/transactions/logs as `String` columns), via `azureBlobStorage(...)` (Option A) or azcopy (B), one 1M folder per INSERT. Stage 2: pure-SQL for `transfers` (ERC-20 `topic3 IS NULL`, `length(data)=32`, ver=1) and `block_ledger`; decoders for trades/pools/tokens/holders must be the indexer's Rust decoders via a "replay source" in `st-indexerd-evm` at a backfill writer epoch below live. MVs must be absent during load then rebuilt. |
| Gap rule | backfill = blocks 0..120,626,215; live indexer must have data from block 120,626,216 or earlier; else fetch with `downloader.py --from/--to` ("Envio's free tier is enough for a gap of a few hundred thousand blocks") |
| Cost | Blob storage "about $2.50 a month" (DOC; consistent with 142 GB hot LRS, INFERRED). Envio cost not stated. |

Discrepancies between handoff and reality (MEASURED): (a) "VM deallocated" is false now (running); (b) handoff schema/sample matches exactly; (c) handoff lists no mention of `base/` `bsc/`.

## 2. The producer (task 2)

- NOT in any repo. Searched: `git grep -il -e hypersync -e envio -e hoodbfd1f2b8 -e hood-backfill` on `origin/robinhood`, `origin/dev`, `origin/main` of solana-terminal: zero hits. `git grep parquet` hits only the unrelated ClickHouse cold export (`crates/st-indexer/src/cold_export.rs`, S3 API). No repo contains `downloader.py`/`selection.py`/`manifest.py`/`validate.py`; `find / -maxdepth 4` for `downloader.py`, `selection.py`, `hood-backfill` found nothing; no `/home/anand/hood-backfill`.
- References to the archive exist only in the worktree `/home/anand/TrenchersAI/st-wt-hood-fold` (consumer code, section 7) and in `/home/anand/TrenchersAI/architect/robinhood-schema-design/...` (docs/evidence: `evidence/phase4/robinhood-chain-facts.md:274`, `04g-query-design-and-mapping.md`, `evidence/phase4/queries/build_04g.py`, `evidence/phase4/full-load/replay.log`).
- Memory file `/home/anand/TrenchersAI/trenchers-context/memory/project_hood_history_sources.md` (Nov 6 probes) documents free sources then: public RPC (1M-block factory-filtered eth_getLogs answered in 2.1 s but refuses wide queries: "logs matched by query exceeds limit of 10000"), Alchemy free (10-block getLogs limit), Envio `4663.hypersync.xyz/height` answers at head, HyperRPC needs a token and has no eth_call, Blockscout 403. Walk speed via RPC on ft-1: 14.5 blocks/s measured then.
- Operator identity: UNKNOWN. The az login here is `harsh@trenchers.ai` (MEASURED `az account show`); RG role assignment: one Contributor service principal (6622d497-...). Activity log in the last 7 days shows `Microsoft.Compute/virtualMachines/write` + a NSG rule write by principal b7f9a969-... (UNKNOWN which human/SP). The handoff says "Ask the operator for a copy" of the scripts folder.
- Can the same tool EXTEND the archive? Evidence says yes: (1) the handoff states `downloader.py --from/--to` for a gap; (2) MEASURED: the same producer is currently writing base and bsc under the same container, including per-chain `meta.json` with `from_block/end_block/chunk/selection/pass/dense/join_mode`. The tool is parametrised by chain and selection. Constraint: the Hood layout has a single `v1/manifest.json` with `complete:true` and `end_block` exclusive 120626216; extending needs either a new prefix (the base/bsc convention is `<chain>/v1/pass1/...`) or a manifest update. UNKNOWN how `downloader.py` treats appending.
- Data source / provider: Envio HyperSync (DOC). Provider token/plan and cost: UNKNOWN (HyperSync API tokens are normally required now; the handoff says only "free tier").
- Parquet writer: `parquet-cpp-arrow version 26.0.1` (MEASURED footer), i.e. Arrow C++/pyarrow 26.0.1 (INFERRED python `pyarrow`; files carry HyperSync's Arrow schema unchanged, as the handoff says).

## 3. Local evidence folder (task 3): `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/archive/`

Files: `meta.json` (5,562 B), `manifest.json` (5,041,953 B), `manifest_summary.txt`, `topic_counts.tsv` (83 data rows), `transfer_counts.tsv`. Local `meta.json` and `manifest.json` are copies of `v1/meta.json` and `v1/manifest.json` (sizes equal the Blob sizes: 5562 and 5041953; MEASURED).

meta.json: `chain_id 4663, from_block 0, end_block 120626216 (exclusive), chunk 1000000, created 2026-11-22T12:27:09Z`.

Manifest: keys `meta, chunks(121), rows{logs,transactions,blocks}, bytes(141,962,386,403), complete(true), problems([]), parts[19251]`. Each part: `dataset, path (raw/<ds>/<folder>/part-NNNNN.parquet), from, to, rows, bytes, sha256`. MEASURED: `problems` is empty, `complete` is true.

Selection (meta.selection), logs kept if ANY of:
- `launchpad_addresses`: 49 contract addresses (all events). Handoff: 42 from `st-evm-core/src/launchpads.rs`, plus Pons V2 registry contracts, Doppler Airlock + initializer, Long.xyz factory. Full list is in the local `meta.json`.
- `launchpad_topics`: 29 topic0 values from ANY address. Hashes (names UNKNOWN for most; handoff says "covers Pons curves and Flap-style tokens"): 01bf263a, 03a4693e, 0a44ef75, 115c78ad, 1546924f, 2de6d6d1, 37502bf2, 3bc39a55, 3ceb902d, 46cc246a, 4c35e20d, 504e7f36, 68ff1cfc, 6e4f4763, 6f10bbe1, 71a10912, 8113d738, 8d4aad49, a0a18f5b, a69e8258, a800a203, adc6f1f7, ba22b069, c532c43b, cdb72f15, cf2372b9, e2cd2f31, ec36bf57, f8d37a90 (first 8 hex chars; full 32-byte values in meta.json).
- `pool_manager` 0x8366a39cc670b4001a1121b8f6a443a643e40951 (Uniswap v4 PoolManager): all events.
- `v3_topics` (4): c42079f9 (Swap), 7a53080b (Mint), 0c396cd9 (Burn), 783cca1c (PoolCreated) (names INFERRED from well-known Uniswap v3 signatures), from any address.
- `v2_topics` (5): d78ad95f (Swap), 4c209b5f (Mint), dccd412f (Burn), 1c411e9a (Sync), 0d3648bd (PairCreated) (INFERRED names), from any address.
- `transfer`: ddf252ad... ERC-20/ERC-721 Transfer from any address.

topic_counts.tsv (MEASURED by a prior phase via ClickHouse): Transfer topic0 = 2,055,724,306 logs from 2,590,170 emitters; of these 1,965,319,051 have `topic3 IS NULL` (ERC-20) so about 90.4M are ERC-721. `transfer_counts.tsv`: 2,526,458 distinct ERC-20 tokens, 179,949,457 (token,holder) pairs (approx), 21,350,946 wallets, 1 odd-data transfer. Next largest topic0: v3 Swap 248.7M, v4 Swap (40e9cecb, emitter = PoolManager only) 225.9M, c532c43b 47.7M (60 emitters), f208f491 32.3M (ModifyLiquidity-like, PoolManager only).

File distribution (MEASURED from manifest.json, `/tmp` script):
| dataset | files | bytes min / median / max | rows per file min / median / max |
|---|---|---|---|
| logs | 6,417 | 73,009 / 11,167,530 / 20,563,128 | 1,769 / 440,514 / 540,095 |
| transactions | 6,417 | 93,412 / 9,336,110 / 32,963,024 | 1,459 / 187,034 / 770,678 |
| blocks | 6,417 | 20,570 / 1,245,060 / 24,744,716 | 242 / 16,000 / 347,427 |

Files per 1M-block folder: min 5, max 177 (121 folders; identical part count per dataset since ranges are shared); last folder has 13 parts. Rows per folder (manifest_summary.txt): logs min 695,714, median 20.4M, p90 44.2M, max 86.0M (folder 0054000000-0055000000); last 10 folders 9-12.5M logs and 7-10.5M txs. Bytes per row: logs 25.8, transactions 49.8, blocks 77.6.

## 4. Actual Parquet schema (task 4) MEASURED

Files read (smallest part in the first and last folder, per dataset): `v1/raw/{blocks,transactions,logs}/0000000000-0001000000/part-00005.parquet` and `.../0120000000-0120626216/part-00013.parquet`. Every file: 1 row group, codec ZSTD, no `sorting_columns` metadata, writer parquet-cpp-arrow 26.0.1, `ARROW:schema` metadata embedded. Physical order observed in sample: blocks and transactions by `(block_number, transaction_index)`; logs by `(block_number, log_index)` (verified sorted on the 39,556-row file; contiguous `transaction_index` 0..n-1 in all 2,710 blocks of the 76,430-row tx file).

blocks (6 columns):
```
number: uint64 not null        (parquet INT64 unsigned)
hash: binary not null          (32 B)
parent_hash: binary not null   (32 B)
gas_used: binary not null      (minimal big-endian)
timestamp: binary not null     (minimal big-endian unix seconds)
base_fee_per_gas: binary       (nullable; minimal BE)
```
transactions (14 columns, order as in file):
```
block_number: uint64 not null
from: binary            (20 B, nullable)
gas: binary not null    (gas limit, minimal BE)
hash: binary not null   (32 B)
nonce: binary not null
to: binary              (null = contract creation)
transaction_index: uint64 not null
value: binary not null  (wei, minimal BE)
effective_gas_price: binary not null
gas_used: binary not null
contract_address: binary (nullable)
type: uint8   (parquet INT32 + Int(8,unsigned))
status: uint8
sighash: binary (4 B, nullable)
```
logs (10 columns):
```
log_index: uint64 not null
transaction_index: uint64 not null
transaction_hash: binary not null
block_number: uint64 not null
address: binary not null (20 B)
data: binary not null
topic0..topic3: binary (nullable, 32 B)
```
Note: column ORDER in the real files differs from the handoff tables, names and types are identical. Handoff-derived loaders select by name so order is harmless.

Answers to the key questions:
- `input` (calldata): NO. Only `sighash` (4 B; 340 of 76,430 rows null in the last-folder sample, i.e. no-calldata txs/creations). Handoff confirms "Full calldata was not downloaded".
- `value`: YES (4,799 of 76,430 non-zero in the sample). `gas` (limit), `gas_used`, `effective_gas_price`, `status`, `contract_address`: YES (receipt fields present). 11 rows with `to` null and 11 with `contract_address` set in the sample.
- tx type 106 (0x6a, ArbitrumInternal): YES, exactly one per block (2,710 type-106 rows in 2,710 blocks), `from`=`to`=0x...0a4b05, sighash 6bf6a42d (startBlock). Other types seen: 2 (70,572), 0 (3,123), 4 (14), 1 (11). So ALL txs of every block are archived, not just those emitting selected logs (also 1,228,551,712 / 120,626,216 = 10.2 tx per block).
- `status`: 53,426 of 76,430 rows (70%) are status 0 in that last-folder sample file (MEASURED). INFERRED to be failed MEV/bot txs, but worth a sanity check against the RPC before relying on it (UNKNOWN whether HyperSync status semantics differ).
- Logs: `transaction_hash`, `transaction_index`, `log_index`, all four topics, `data`: YES. `removed`: NO (not needed; finalized chain data). No `block_hash` on logs/txs (join blocks on `block_number`), no `tx.from` on logs (join transactions).
- Blocks: `hash`, `parent_hash`, `timestamp`, `base_fee_per_gas`, `gas_used`: YES. `l1_block_number`: NO. Also absent: gas_limit, miner, extra_data, mix_hash, size, sendRoot, state_root, logs_bloom (and no tx `input`, `gas_price`, `max_fee_per_gas`, `max_priority_fee_per_gas`, `cumulative_gas_used`, access_list, chain_id, signature, `y_parity`). Existing loader hard-codes `l1_block_number = 0` ("the archive does not carry it", `load_archive_folder.sh` header).
- Block 0 has timestamp 0 (genesis, MEASURED). Folder 0 sample first block in that file is 992,741 (file part 5, not block 0).
- Chain rate: 2,710 blocks in 284 s = 9.54 blocks/s (MEASURED from timestamps); last archived block 120,626,215 has timestamp 1795350327 = 2026-11-22 12:25:27 UTC (last row of the last blocks part).

Sample rows (3 per dataset, hex; first/last folder part). Examples:
- blocks (last folder): `{number 120623506, hash 63250d8b..0ca4, parent_hash 08011c3a..b3482, gas_used 09aed1, timestamp 6b02de1b, base_fee_per_gas 0134c6e0}` and the next two (120623507, 120623508).
- transactions (last folder): `{block_number 120623506, from 00..0a4b05, to 00..0a4b05, tx_index 0, type 106, status 1, sighash 6bf6a42d, value 00, gas 00, gas_used 00}`; `{tx_index 1, from b5b68014.., to 33675123.., type 0, status 1, gas 07a120, gas_used 029bcd, sighash 7169b574}`; `{tx_index 2, from e93fc02b.., to 46fd5df2.., type 2, gas_used 03e8b4, sighash 00000001}`.
- logs (last folder): `{log_index 1, tx_index 1, address 9546289a.., topic0 ddf252ad.. (Transfer), topic1/2 padded addresses, topic3 null, data 32 B amount}`; `{log_index 2, address 8366a39c.. (v4 PoolManager), topic0 40e9cecb.., topic1 9d0125ae.., topic2 padded addr, data 7x32 B}`; `{log_index 3 Transfer to PoolManager}`.

Container top-level listing (MEASURED, delimiter `/`): `base/`, `bsc/`, `v1/`. Under `v1/`: `manifest.json` (5,041,953 B, Last-Modified 2026-11-22 13:49:15 GMT), `meta.json` (5,562 B), `raw/{blocks,logs,transactions}/`, `state/` (0000000000.json ... 0120000000.json; the last has `next_block 120626216` and per-part sha256). Blob type BlockBlob, tier Hot, no `x-ms-meta-*` metadata, Content-Type application/octet-stream for parquet.
base/bsc (MEASURED): `base/v1/pass1/meta.json` {chain_id 8453, from_block 19,000,000, end_block 61,679,572, `dense:false`, `join_mode Default`, `pass:pass1`, 194 plain addresses + labels e.g. Clanker/Zora}, `bsc/v1/pass1/meta.json` {chain_id 56, from 39,000,000, end 135,473,316, 74 plain addresses + labels Four.meme, Flap, ...}. Their Parquet schemas: blocks has only 4 columns (`number, hash, parent_hash, timestamp`; no gas_used/base_fee), transactions has the same columns as Hood minus `gas` (13 columns), logs identical to Hood. So the producer tool already varies the column set per run (Hood blocks include gas_used/base fee, tx includes `gas`; base/bsc do not): INFERRED that the field selection is a producer parameter.

## 5. Storage account facts (task 5) MEASURED (`az storage account show`, `blob-service-properties show`, `management-policy show`, `container-rm list`, `role assignment list`)

| Property | `hoodbfd1f2b8` |
|---|---|
| RG / region | `wbf-backfill-rg` / germanywestcentral |
| Kind / SKU | StorageV2 / Standard_LRS (no zone or geo redundancy) |
| Access tier default | Hot |
| Hierarchical namespace | OFF (`isHnsEnabled` null), so NOT ADLS Gen2: flat blob namespace, no atomic rename/directory ops |
| Created | 2026-11-22T11:59:07Z |
| Blob soft delete | disabled (`deleteRetentionPolicy.enabled=false`) |
| Container soft delete | not enabled (`containerDeleteRetentionPolicy` null) |
| Versioning / change feed / PITR / last-access tracking | all null/disabled |
| Immutability / legal hold | container `hood-backfill`: `hasImmutabilityPolicy false`, `hasLegalHold false`, version-level immutability disabled |
| Lifecycle management policy | none (`ManagementPolicyNotFound`) |
| Network rules | defaultAction Allow, no IP/VNet rules, bypass None; `allowBlobPublicAccess false` (container public access None); min TLS 1.2; shared-key access not disabled (null = default allowed) |
| Tags | none |
| RBAC | RG has one Contributor assignment (SP 6622d497-...); per handoff it cannot create role assignments, so access is SAS/account key |
| Container size | 141.97 GB for `v1/` (from manifest); `base/` and `bsc/` are growing and not counted |
| Resource lock | not queried (UNKNOWN) |

Also in RG `wbf-backfill-rg` (MEASURED `az resource list`): second storage account `wbf24259c712d` (tag `purpose=wallet-backfill-2024-2025`, created 2026-10-30), `wbf-vnet`, `wbf-nsg`, snapshot `wbf-base-snap`, and the Hood producer VM `hood-bf-vm` (Standard_D2s_v6, westeurope, 512 GB OS disk, admin user azureuser, running, public IP 20.86.103.68 attached). The SAS in `~/.hood-read-sas` is 111 chars; its expiry was not verified (not printed), the task states 2026-12-08 (UNKNOWN independently).

Access paths: SAS (read+list) used by all current loaders; `az storage container generate-sas` documented in the handoff. The ClickHouse hosts' managed identity would need Storage Blob Data Reader (not granted; UNKNOWN).

## 6. Existing precedents in the codebase for writing to object storage (task 6)

Searched `origin/robinhood`, `origin/dev`, `origin/main` of solana-terminal. There is NO Rust object-store crate (no `azure_storage`, `object_store`, `opendal`, `BlobClient`, `put_block`, `aws-sdk-s3`, `rust-s3` in any Cargo.toml; only `reqwest` 0.12 workspace dep, rustls). Patterns:

1. Hand-rolled Azure Blob PUT with a container SAS over reqwest: `crates/st-common/src/image_push.rs` (CODE). Env `ST_IMAGE_STORE_PUT_BASE` (container URL, e.g. `https://trenchersimg.blob.core.windows.net/token-images`) + `ST_IMAGE_STORE_SAS` (cw-only SAS, `Debug` redacts it). Pattern: `PUT {base}/{key}?{sas}` with `x-ms-blob-cache-control`; bounded queue (QUEUE_CAP 512), byte budget 64 MiB (`QUEUE_BYTE_BUDGET`), single uploader task, `PUT_TIMEOUT` 3 s, per-job hard ceiling incl. retry ladder, fire-and-forget `enqueue` plus `enqueue_with_ack` returning a `PushVerdict` (Landed/Abandoned). Single PUT, NOT multipart/block upload (payloads are tens of KB), no `put_block`.
2. `crates/st-indexerd-evm/src/image_mirror.rs` (the image mirror): uses image_push via ack; idempotent naming = lowercase `0x` token address (`blob_key`); a landed PUT is recorded in ClickHouse `pulse_evm.image_mirror` (migrations 0066, 0072) so a restart does not re-PUT; retry backoff 30 s doubling to 8 min (`RETRY_BASE`, `backoff_after`), `ACK_TIMEOUT` 60 s, concurrency constant, permanent-failure classes. Auth = SAS from env, not managed identity.
3. ClickHouse native Blob tiering (config, not Rust): `k8s/frankfurt/data/clickhouse.yaml` storage.xml disks `blob` (`azure_blob_storage`, `storage_account_url https://trenchchcold.blob.core.windows.net`, container `ch-cold`, `account_name`/`account_key` from env `AZURE_BLOB_ACCOUNT`/`AZURE_BLOB_KEY` in `trenchers-secrets`) and `blob_cached` (LRU cache disk), policy `hot_cold`; tables opt in with `TTL ... TO VOLUME 'cold'` (migrations `0006_tiered_storage.sql`, `0021`, `0044`). Auth = account key from Secret. `docs/architecture/clickhouse-tiering.md` referenced.
4. `crates/st-indexer/src/cold_export.rs`: ClickHouse `INSERT INTO FUNCTION s3(url,key,secret,'Parquet')` export + `SELECT count() FROM s3(...)` verify; written for S3-API, never switched on (`docs/design/tuner-v1-feature-store-placement.md:63`), superseded by native tiering. Idempotent via "file already exists" handling (`cold_export.rs:324`). Design docs (`docs/design/tuner-v1-impl-order.md:152`, `tuner-v1-lab-infra-brief.md`) plan an ARCHIVE of sealed days to Parquet on Blob `lab-archive` (Hot) via `azureBlobStorage()`, and `ch-backups` container (Cool) used by the production backup sidecar.
5. `azureBlobStorage(` table function (read side): used only in the worktree scripts and `foldv3/backfill.rs` (section 7), SAS embedded in the connection string, queries run with `log_queries=0`. No script or Rust code WRITES Parquet to Blob via `azureBlobStorage` INSERT (UNKNOWN whether the CH server version supports it; handoff says 24.x+ needed for SAS connection strings).
6. Other: `k8s/frankfurt/chatwoot/chatwoot-backup.yaml` uses `AZURE_STORAGE_ACCESS_KEY`. No managed-identity precedent for Blob in Rust.

Design implication: any live-indexer-to-Blob raw writer can reuse the SAS + reqwest PUT approach (needs block-blob staging `Put Block` + `Put Block List` or a `Content-Length`-bounded single PUT, up to about 5000 MiB per single PUT in recent API versions, but image_push has no multipart code), or let ClickHouse write Parquet via `INSERT INTO FUNCTION azureBlobStorage(...)`.

## 7. How the existing backfill reads the archive (task 7), de-facto contract

All in `/home/anand/TrenchersAI/st-wt-hood-fold` (branch feat/hood-fold, HEAD 86252d654c), read-only.

`scripts/hood/_common.sh`: endpoint default `https://hoodbfd1f2b8.blob.core.windows.net`, container `hood-backfill`; SAS from `HOOD_BLOB_SAS` or file `~/.hood-read-sas`, sent to ClickHouse over stdin, queries with `log_queries=0`, output filtered for `sig=`; DB `robinhood`; kubectl ctx `trenchers-testing`, pod `clickhouse-evm-0`. The table function is built as
`azureBlobStorage('<endpoint>/?<SAS>', 'hood-backfill', 'v1/raw/<dataset>/<10-digit start>-*/*.parquet', 'Parquet')` (glob on the folder END because the last folder is shorter). `fetch_manifest` curls `v1/manifest.json`; `expected_rows` sums manifest rows per dataset/folder.

`scripts/hood/load_archive_folder.sh <ns> <folder-start>` loads one folder into the v3 tables `blocks`, `raw_transactions`, `raw_logs` (SQL only, no decoding; the fold decodes in replay mode). Columns read and conversions:
- transactions -> `raw_transactions(block_number, tx_index, tx_hash, from_addr, to_addr, value_wei, nonce, gas_limit, gas_used, effective_gas_price, status, tx_type, sighash, contract_address)`: raw bytes -> `FixedString(N)` (hash 32, addr 20, sighash 4); `value` -> `reinterpretAsUInt256(reverse(value))`; `nonce, gas, gas_used, effective_gas_price` -> `reinterpretAsUInt64(reverse(x))`; null `to` -> 20 zero bytes; null sighash -> 4 zero bytes; null contract_address -> 20 zero bytes.
- logs -> `raw_logs(block_number, log_index, tx_index, tx_hash, address, n_topics, topic0..3, data)`: absent topicN -> 32 zero bytes, `n_topics` = count of non-null topics; `data` stays binary.
- blocks -> `blocks(number, block_time, hash, tx_count, log_count, gas_used, base_fee_wei, l1_block_number)`: `block_time = toDateTime(toUInt32(reinterpretAsUInt64(reverse(timestamp))))` (seconds); `tx_count`, `log_count` counted per block from the folder's own files (log_count counts ARCHIVED logs only); `l1_block_number` = 0; `parent_hash` is NOT stored ("The new `blocks` table has no parent hashes", `replay.rs:85`).
- Idempotency: `insert_deduplication_token = '<table>:archive:<folder-start>'`; the script verifies row counts equal the manifest and refuses a partly loaded folder (`drop_archive_folder.sh`).
- `scripts/hood/backfill_balances.sh`: reads logs only; ERC-20 Transfer rule `topic0 = ddf252ad.. AND topic3 IS NULL AND topic1/topic2 NOT NULL AND length(data)=32`, holder = `substring(topic, 13, 20)`, value = `reinterpretAsUInt256(reverse(data))`; per-folder aggregate with checkpoint lane `bf_balances`, `HOOD_ARCHIVE_END` default 120626216.
- `crates/st-indexerd-evm/src/foldv3/backfill.rs` (`Blob::az`, `logs_sql`): for window [a,b] selects logs with filter, LEFT JOINs `transactions` on `(block_number, transaction_index)` for `from`, and `blocks` for `timestamp`, ORDER BY `(block, log_index)`, RowBinary in `raw_logs` column order plus `from` and `time`. Folders are 1,000,000 blocks (`FOLDER`).
- `foldv3/replay.rs`: replay mode reads only the loaded tables (`SELECT number, toUInt32(block_time) FROM blocks`, `SELECT block_number, tx_index, from_addr FROM raw_transactions`, `FROM raw_logs ... ORDER BY block_number, log_index`), windows of 1,000 blocks; `not_ready` demands blocks, raw_logs and raw_transactions parts present for a window.
- Doc `docs/architecture/robinhood-v3/07-archive-replay.md`: whole history folded through the live code; live fold resumes at 120,626,216; `08-parallel-backfill.md` describes the parallel version.
De-facto contract: the fold needs only `(block_number, tx_index, log_index, tx_hash, address, topic0..3, data)` plus per-block `timestamp, hash, gas_used, base_fee` plus per-tx `from, to, value, nonce, gas, gas_used, effective_gas_price, status, type, sighash, contract_address`. It never touches calldata.

## 8. Summary

### (a) What the archive is sufficient for
- Re-deriving anything that is a pure function of: ALL blocks (hash/parent/time/gas/base fee), ALL transactions (from/to/value/status/gas/type/sighash/created contract), and the SELECTED logs (49 launchpad contracts' every event, 29 launchpad topics anywhere, v4 PoolManager every event, v2/v3 Swap/Mint/Burn/Sync/Create anywhere, all ERC-20/721 Transfer anywhere). That covers: token transfers/balances/holders, Uniswap v2/v3/v4 swaps and liquidity, pool creation, Pons/launchpad events in the selection, wallet activity, tx-level success/fees, block times (sufficient for the candles/trades/balances replay already built in `foldv3`).
- Verifiable: per-part sha256 and row counts in `manifest.json`; the producer validated sequence integrity and 20 random blocks against the public RPC.

### (b) What it lacks for "raw tx -> replay with a NEW decoder version"
- Any log outside the selection (e.g. Approval, ERC-4626/other venue events, events of a venue added later, NFT marketplace events, any new launchpad/pool address or topic): not recoverable from this archive; needs a re-download with a wider selection (selection frozen in `meta.json`). Per-block `log_count` is selection-only.
- Calldata (`input`): only the 4-byte `sighash`. Decoders that read swap router calldata, multicall args, permit data, or `tx.input` based attribution cannot run.
- Receipt-complete data: no `cumulative_gas_used`, logs bloom, no `l1` gas/fee fields (`gasUsedForL1`), no Arbitrum retryable/deposit fields, `l1_block_number` (hard-coded 0), mix_hash/send_root/extra_data, block gas_limit, miner.
- tx pricing fields beyond `effective_gas_price`: no `max_fee`, `max_priority_fee`, access list, signature.
- Internal ETH transfers / traces (no HyperSync traces), state diffs, balances, `eth_call` results (token name/symbol/decimals, pool reserves/slot0, factory getters) which the decoder needs; must be fetched from RPC at replay time or captured live.
- Chain reorg/finality info: none (archive is of finalized data up to a head snapshot at 2026-11-22 12:25 UTC; INFERRED no reorg handling needed).
- Not queryable efficiently as stored: raw Parquet with no sort metadata, no min/max pruning on topic0/address (files sorted by block), and no row-group splitting (1 row group of up to 540k rows); it is a replay/bulk-scan source, not an index.

### (c) Gap between archive end and chain head
- Archive ends at block 120,626,215 (timestamp 2026-11-22 12:25:27 UTC). Head at 2026-11-24 14:08 UTC is 122,281,498 (public RPC `eth_blockNumber`). Gap 1,655,282 blocks (about 48 h) and growing about 824k blocks/day at 9.54 blocks/s.
- Sources to fill it: (1) the same producer / Envio HyperSync with `downloader.py --from 120626216 --to <head>` (the handoff says this is the intended gap-filler; handoff claims a free tier is enough for "a few hundred thousand" blocks, a 1.66M-block gap and growing is above that example, and the token/plan is UNKNOWN); the producer VM is up now and doing base/bsc. (2) The live indexer's own data: `pulse_evm.watermark` / `min(block_number) FROM pulse_evm.trades WHERE chain='robinhood'` (queries from handoff section 6, not run here) and the v3 fold, which resumes at 120,626,216 (`07-archive-replay.md`); the live indexer has been running since at least Nov 6 (ft-1 walk 14.5 blocks/s), so it may already have decoded rows but NOT raw rows in this raw schema (UNKNOWN). (3) Public RPC `https://rpc.mainnet.chain.robinhood.com` (eth_getLogs, eth_getBlockByNumber with txs): works but filtered ranges only (limit 10,000 logs per query, per the Nov 6 probe), a 14.5 blocks/s walk was measured on ft-1 on Nov 6, which is above the 9.54 blocks/s head rate, so it can only close the gap slowly (about 5 blocks/s net, roughly 4 days for 1.66M blocks, INFERRED); it lacks the receipts-level status unless `eth_getBlockReceipts` is used (UNKNOWN support). (4) A new raw archiver in the live indexer writing to Blob going forward (the design task), plus a one-off HyperSync/RPC fill to splice at 120,626,216 so that `v2` layout continues without a hole.

### (d) Open questions for a human
1. Who is the operator of `hood-bf-vm` and the `hood-backfill` scripts folder, and can we get `selection.py`, `downloader.py`, `manifest.py`, `validate.py`, `README.md`, `SUMMARY.md` committed to a repo (they are the only definition of the selection and of how to extend the archive)?
2. Is `hood-bf-vm` (running, base/bsc passes in progress) going to be deleted? Will `wbf-backfill-rg` be deleted (precedent: the 2026 wallet-backfill cleanup used `az group delete -n wbf-backfill-rg`)? Should the Hood archive move to a durable, locked account (soft delete, versioning or immutability policy, lock, GRS/ZRS, lifecycle to Cool)? Currently LRS with no soft delete.
3. Envio HyperSync: which API token/plan, rate limits and cost for the gap and for continuing; does it cover chain head in near-real-time (INFERRED latency of a few blocks)?
4. Is the 2-day gap (1.66M blocks) to be filled by HyperSync, RPC, or by the live indexer's raw writer, and what is the live indexer's first block in `robinhood` (`pulse_evm.watermark`, `trades` min block)? The handoff queries were not run.
5. Should the new archive extend `v1/` (same meta/manifest, new `end_block`) or follow the `<chain>/v1/pass1/` convention used by base/bsc? What does `pass1` vs later passes mean for the producer (e.g., a pass2 with calldata or a wider selection)?
6. Selection policy going forward: keep the frozen selection (so decoders added later for new venues cannot replay history), or archive ALL logs (about 4x+ rows: the selection already carries 2.76B logs mostly Transfers; total unfiltered unknown) and calldata? The current archive cannot serve "new decoder versions" for venues outside the selection.
7. Is `status` semantics right (70% zero in one sample)? Spot-check some failed tx hashes against RPC before relying on it for `tx_status`-gated logic.
8. Auth for the writer: SAS per service (as image mirror/CH loaders) versus managed identity (needs role assignment rights the CLI SP lacks). Is the 2026-12-08 SAS expiry going to block continuing reads?
9. 1M-block folder and about 11 MB median file: is that the right unit for live writes (a folder is about 1.2 days at 9.54 blocks/s, so the live path would need smaller objects and a compaction step into the archive layout)?

## Appendix A. Handoff document, verbatim (redacted: it contained no secret; only the placeholder `<read SAS>`)

~~~markdown
# Robinhood Chain history: loading it from Azure Blob into ClickHouse

This is for whoever loads the Robinhood Chain (chain id 4663) history into ClickHouse.
It covers where the data is, how to read it, how to load it, and how to check the load.

## Has the history been downloaded? Yes. Has it been loaded into ClickHouse? No.

| Step | Status |
|---|---|
| Download from Envio HyperSync | **Done, 100%.** Blocks 0 to 120,626,215, the whole chain up to 2026-11-22. |
| Checks on the download | **Passed.** No gaps or overlaps, exactly one row per block, and every file matches its recorded sha256. 20 of 20 random blocks are identical to the public RPC. |
| Upload to Azure Blob | **Done.** 19,374 files, 141.97 GB, 0 failed transfers. |
| Load into ClickHouse | **Not started. This is the next step, and what this document is for.** |

| Dataset | Rows |
|---|---|
| Blocks | 120,626,216 |
| Transactions | 1,228,551,712 |
| Logs | 2,761,249,919 |

**Where the history ends:** the backfill covers up to block 120,626,216 (exclusive). The
live indexer has to cover everything from that block onward, or there will be a hole. See
section 6.

---

## 1. Where the data is

| | |
|---|---|
| Storage account | `hoodbfd1f2b8` (resource group `wbf-backfill-rg`, Germany West Central, Standard LRS, hot, private) |
| Container | `hood-backfill` |
| Prefix | `v1/` |
| URL | `https://hoodbfd1f2b8.blob.core.windows.net/hood-backfill/v1/` |

```
v1/
  meta.json                                    chain_id, from_block 0, end_block 120626216 (exclusive), chunk size, the exact selection used
  manifest.json                                every part: dataset, block range, row count, bytes, sha256. "complete": true
  state/<start>.json                           per-chunk progress files (all done; the loader can ignore them)
  raw/blocks/<start>-<end>/part-NNNNN.parquet
  raw/transactions/<start>-<end>/part-NNNNN.parquet
  raw/logs/<start>-<end>/part-NNNNN.parquet
```

- Each folder `<start>-<end>` covers a range of blocks, 10-digit zero-padded and end-exclusive,
  for example `0055000000-0056000000`.
- The Parquet files are zstd-compressed.
- **Treat `manifest.json` as the authoritative list of files.** After the load, compare
  ClickHouse row counts with it (section 5).

### Access

The CLI service principal has Contributor on `wbf-backfill-rg` only and can't create role
assignments, so access is by SAS token or account key.

- **Upload SAS:** the SAS used for the upload is write-oriented (`racwl`), expires
  **2026-11-29**, and is stored only on the VM. Don't reuse it.
- **For the loader:** generate a **read and list only** SAS, and keep it out of git, chat and
  shell history:

```bash
az storage container generate-sas \
  --account-name hoodbfd1f2b8 -n hood-backfill \
  --permissions rl --https-only \
  --expiry $(date -u -d '+14 days' +%Y-%m-%dT%H:%MZ) -o tsv \
  > ~/.hood-read-sas && chmod 600 ~/.hood-read-sas
# On macOS use: date -u -v+14d +%Y-%m-%dT%H:%MZ
```

Alternatively, someone with Owner can give the ClickHouse host's managed identity
**Storage Blob Data Reader** on the account, which avoids SAS tokens entirely.

### Look at it first

```bash
SAS=$(cat ~/.hood-read-sas)
azcopy list "https://hoodbfd1f2b8.blob.core.windows.net/hood-backfill/v1/raw/logs/0055000000-0056000000?$SAS"
azcopy copy "https://hoodbfd1f2b8.blob.core.windows.net/hood-backfill/v1/manifest.json?$SAS" ./manifest.json
jq '.complete, .rows, .chunks, .meta.end_block' manifest.json   # true, {...}, 121, 120626216
```

---

## 2. Column types (read this before writing any SQL)

The columns are HyperSync's raw Arrow types, stored without any change. All hashes,
addresses and numeric quantities are **raw big-endian bytes (`binary`)**, not hex strings.

- Fixed-width values have their full width: hashes and topics are 32 bytes, addresses are 20
  bytes.
- Numeric quantities (`timestamp`, `value`, gas fields, `nonce`) use the **minimal number of
  bytes**, which can be fewer than 8. For example, timestamp `0x6a9bdf36` is 4 bytes.

This is the actual schema, read from a part file:

**blocks**

| Column | Parquet | Example |
|---|---|---|
| `number` | uint64 | 55010000 |
| `hash`, `parent_hash` | binary(32) | `af84e6b5…903d` |
| `timestamp` | binary (minimal BE) | `6a9bdf36` (Unix seconds) |
| `gas_used`, `base_fee_per_gas` | binary (minimal BE) | `198d50` |

**transactions**

| Column | Parquet | Notes |
|---|---|---|
| `block_number`, `transaction_index` | uint64 | |
| `hash` | binary(32) | |
| `from`, `to` | binary(20) | `to` is null for contract creation |
| `value` | binary (minimal BE) | wei, up to uint256 |
| `nonce`, `gas`, `gas_used`, `effective_gas_price` | binary (minimal BE) | |
| `contract_address` | binary(20), nullable | set when the transaction created a contract |
| `sighash` | binary(4), nullable | 4-byte function selector. **Full calldata was not downloaded.** |
| `type` | uint8 | Includes Arbitrum system types, for example `106` = 0x6a (ArbitrumInternal) |
| `status` | uint8 | 1 = success |

**logs**

| Column | Parquet | Notes |
|---|---|---|
| `block_number`, `transaction_index`, `log_index` | uint64 | |
| `transaction_hash` | binary(32) | |
| `address` | binary(20) | the contract that emitted the log |
| `topic0`, `topic1`, `topic2`, `topic3` | binary(32), nullable | |
| `data` | binary | ABI-encoded non-indexed arguments |

Blocks have no `block_hash` on the log or transaction rows. Join on `block_number` to
`blocks` when you need the hash or timestamp.

### Converting in ClickHouse

```sql
-- 20/32-byte binary  ->  '0x…' lowercase hex (the format pulse_evm uses; check against existing rows)
concat('0x', lower(hex(address)))

-- minimal big-endian quantity  ->  integer
reinterpretAsUInt64(reverse(timestamp))           -- seconds; then toDateTime64(…, 3, 'UTC')
reinterpretAsUInt256(reverse(value))              -- wei
reinterpretAsUInt128(reverse(data))               -- ERC-20 Transfer amount fits UInt128 in practice; see note

-- indexed address inside a 32-byte topic: take the last 20 bytes
concat('0x', lower(hex(substring(topic1, 13, 20))))
```

`reverse` followed by `reinterpretAs*` works for byte strings shorter than the target type,
because ClickHouse pads with zeros. For ERC-20 amounts, `data` is a full 32-byte word. A
`UInt128` target matches the `pulse_evm.transfers.amount_raw` type. Values above 2^128 are
garbage tokens. Clamp them or skip them, and count how many there are.

---

## 3. What is in the logs, and what is not

**Included (`selection.py`, frozen in `v1/meta.json` under `selection`):**

- Every log from 49 launchpad contracts:
  - the 42 entries in `st-evm-core/src/launchpads.rs`;
  - the Pons V2 registry contracts;
  - Doppler Airlock and its initializer;
  - the Long.xyz factory.
- The 29 launchpad event topics, from any address. This covers Pons curves and Flap-style
  tokens.
- Uniswap v4 PoolManager `0x8366a39cc670b4001a1121b8f6a443a643e40951`, all events.
- Uniswap v3-style events from any address: Swap, Mint, Burn, PoolCreated.
- Uniswap v2-style events from any address: Swap, Mint, Burn, Sync, PairCreated.
- ERC-20 and ERC-721 `Transfer` from any address. topic0 is
  `0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef`.
  - **ERC-721** puts the tokenId in `topic3` and has empty `data`.
  - **ERC-20** has a null `topic3` and the amount in `data`.
  - Split them on `topic3 IS NULL`.

**Not included:**
- Internal ETH transfers (HyperSync has no traces for this chain).
- Approvals and every other log outside the list above.
- Transaction calldata.
- Token name, symbol and decimals (these need `eth_call` / multicall).
- Current balances (derive them from transfers).

---

## 4. Loading: recommended plan

The `pulse_evm` tables (`trades`, `transfers`, `pools`, `tokens`, `block_ledger` …) hold
**decoded** rows. This dataset is **raw** logs, transactions and blocks. So the load has two
stages.

### Stage 1: copy the raw Parquet into a staging database (no decoding)

Keep the raw data in its own database, `hood_raw`, not in `pulse_evm`. It is the source for
every later decode or re-decode, and it never touches the live tables.

```sql
CREATE DATABASE IF NOT EXISTS hood_raw;

CREATE TABLE hood_raw.blocks
(
    number           UInt64,
    hash             String,
    parent_hash      String,
    timestamp        String,
    gas_used         String,
    base_fee_per_gas String
)
ENGINE = MergeTree
PARTITION BY intDiv(number, 10000000)
ORDER BY number;

CREATE TABLE hood_raw.transactions
(
    block_number        UInt64,
    transaction_index   UInt64,
    hash                String,
    `from`              String,
    `to`                Nullable(String),
    value               String,
    nonce               String,
    gas                 String,
    gas_used            String,
    effective_gas_price String,
    contract_address    Nullable(String),
    sighash             Nullable(String),
    type                UInt8,
    status              UInt8
)
ENGINE = MergeTree
PARTITION BY intDiv(block_number, 10000000)
ORDER BY (block_number, transaction_index);

CREATE TABLE hood_raw.logs
(
    block_number      UInt64,
    transaction_index UInt64,
    log_index         UInt64,
    transaction_hash  String,
    address           String,
    topic0            Nullable(String),
    topic1            Nullable(String),
    topic2            Nullable(String),
    topic3            Nullable(String),
    data              String
)
ENGINE = MergeTree
PARTITION BY intDiv(block_number, 10000000)
ORDER BY (topic0, address, block_number, log_index);   -- most reads filter by event type and contract
```

**Option A: read directly from Blob.** This uses the `azureBlobStorage` table function.
Check the server version first with `SELECT version()`. A connection string that carries a
SAS needs a reasonably recent ClickHouse (24.x or later). Test it on one folder before
loading everything.

```sql
-- Use a settings profile or named collection for the connection string, so the SAS is not
-- stored in query_log. The example below is inline only for clarity.
INSERT INTO hood_raw.logs
SELECT *
FROM azureBlobStorage(
    'BlobEndpoint=https://hoodbfd1f2b8.blob.core.windows.net/;SharedAccessSignature=<read SAS>',
    'hood-backfill',
    'v1/raw/logs/0055000000-0056000000/*.parquet',   -- one 1M-block folder at a time
    'Parquet')
SETTINGS max_insert_threads = 8, input_format_parquet_use_native_reader = 1;
```

Load **one 1M-block folder per INSERT** (121 folders per dataset), driven by
`manifest.json`, so a failure re-runs one folder rather than everything. Before retrying a
folder, `DELETE` or drop that block range. `MergeTree` does not deduplicate.

**Option B: copy to local disk, then insert.** Use this if `azureBlobStorage` with a SAS is
not available, or it is too slow. It needs about 150 GB of free disk on the loader host.

```bash
SAS=$(cat ~/.hood-read-sas)
azcopy copy "https://hoodbfd1f2b8.blob.core.windows.net/hood-backfill/v1?$SAS" /data/ --recursive
# Verify the copy matches the manifest (needs python3 + the manifest.py from the hood-backfill folder)
python3 manifest.py --out /data/v1 --verify-hash    # must print "complete": true

for d in /data/v1/raw/logs/*/; do
  clickhouse-client --query "INSERT INTO hood_raw.logs SELECT * FROM file('$d*.parquet', Parquet)"
done
# The same loop for blocks and transactions. With a remote server: cat file | clickhouse-client --query "INSERT … FORMAT Parquet"
```

### Stage 2: decode into `pulse_evm`

**Easy and direct (pure SQL):**

- **`pulse_evm.transfers`**, from `hood_raw.logs` where `topic0` = Transfer and
  `topic3 IS NULL` (ERC-20):

```sql
INSERT INTO pulse_evm.transfers
    (chain, token, block_number, tx_hash, log_index, block_hash, block_time,
     from_addr, to_addr, amount_raw, ver, is_deleted, writer_epoch)
SELECT
    'robinhood',
    concat('0x', lower(hex(l.address))),
    l.block_number,
    concat('0x', lower(hex(l.transaction_hash))),
    toUInt32(l.log_index),
    concat('0x', lower(hex(b.hash))),
    toDateTime64(reinterpretAsUInt64(reverse(b.timestamp)), 3, 'UTC'),
    concat('0x', lower(hex(substring(assumeNotNull(l.topic1), 13, 20)))),
    concat('0x', lower(hex(substring(assumeNotNull(l.topic2), 13, 20)))),
    reinterpretAsUInt128(reverse(l.data)),
    1,            -- ver: lowest possible, so any live-indexer row for the same key wins
    0,
    0
FROM hood_raw.logs AS l
INNER JOIN hood_raw.blocks AS b ON b.number = l.block_number
WHERE l.topic0 = unhex('ddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef')
  AND l.topic3 IS NULL
  AND length(l.data) = 32
  AND l.block_number >= {from:UInt64} AND l.block_number < {to:UInt64};   -- run in block ranges
```

  - `transfers` is partitioned by month, so insert in **block ranges of a few million**. A
    single huge insert creates parts in every month at once and can hit
    `parts_to_throw_insert`.
  - The join to `blocks` is large. Put a small range of `blocks` in a temporary table or
    dictionary for each batch.
  - **Decide first** whether `transfers` should hold every token's transfers (about 2B
    rows) or only launchpad tokens. Today the live indexer writes transfers for **tracked
    tokens** only. Loading everything changes the size and query cost of that table.

- **`pulse_evm.block_ledger`**: one row per block, from `hood_raw.blocks`, with
  `proof = 'filtered'` and `state = 'stored'`. Check the expected `proof` and `state` with
  the indexer owner first.

**Needs the indexer's decoders (do not rewrite them in SQL):**

- `trades` and `trades_secondary`: Pons V2 curve trades and v4/v3/v2 swaps. These need the
  venue, quote asset, decimals, fee and the side/sign rules.
- `tokens`, `pools`, `protocol_events`, `holders` and the cohort tables.

That logic is in `crates/st-indexerd-evm` (`venues/pons.rs`, `pool_lane.rs`) on the
`robinhood` branch. A second copy in SQL would drift from it. The approach we recommend:

1. Add a **replay source** to `st-indexerd-evm` that reads `hood_raw.logs` and `hood_raw.blocks`
   in block order and sends them through the **same** decode and write path the live lanes
   use. It should present the rows in the same shape as `eth_getLogs` and the full-block
   fetch, which `hood_raw` can reproduce: the topics, data, address and tx hash, plus
   `tx.from` from `hood_raw.transactions`.
2. Use a **backfill writer epoch below the live epoch**, so live rows always win in the
   `ReplacingMergeTree(ver)` tables. `ver = bitShiftLeft(writer_epoch, 40) + seq`, and `ver`
   must be non-zero.
3. Run it from block 0 up to 120,626,216 with the cursor in `lane_cursors` or
   `watermark.backfill_floor`, so it can resume after a stop.

### Materialized views

The `pulse_evm` MVs (candles 1s/1m, trader_daily …) count an insert **again** if it is
re-inserted.

1. Load the decoded tables **with the MVs absent**.
2. Rebuild the MVs in one pass:

```bash
EVM_MV_REPOPULATE=1 EVM_MV_PASS=1 ./k8s/testing/evm/migrate.sh <namespace>
```

`k8s/testing/evm/migrate.sh` is the only place `pulse_evm` migrations are applied. They are
MANUAL: `ensure_schema` never applies them.

---

## 5. Checking the load

Compare against the manifest after Stage 1:

```sql
SELECT count() FROM hood_raw.blocks;          -- 120,626,216
SELECT count() FROM hood_raw.transactions;    -- 1,228,551,712
SELECT count() FROM hood_raw.logs;            -- 2,761,249,919

-- no missing or duplicate blocks
SELECT min(number), max(number), count(), uniqExact(number) FROM hood_raw.blocks;
-- expect 0, 120626215, 120626216, 120626216

-- per-folder counts against manifest.json, to find a folder that failed part-way
SELECT intDiv(block_number, 1000000) AS m, count() FROM hood_raw.logs GROUP BY m ORDER BY m;
```

Spot-check against the chain by picking a few blocks and comparing with
`eth_getBlockByNumber` and `eth_getLogs` on `https://rpc.mainnet.chain.robinhood.com`.
`validate.py` does this for the Parquet files, and the same idea applies to the tables.

---

## 6. Where the backfill meets the live indexer

- Backfill: blocks **0 to 120,626,215**.
- Live indexer: must have data **from block 120,626,216 or earlier**. Check with:

```sql
SELECT * FROM pulse_evm.watermark FINAL WHERE chain = 'robinhood';
SELECT min(block_number) FROM pulse_evm.trades WHERE chain = 'robinhood';
```

If the live data starts after 120,626,216, the blocks in between have to be fetched. Envio's
free tier is enough for a gap of a few hundred thousand blocks: `downloader.py` with a
`--from` / `--to` range, then the same load.

Overlap is harmless. Rows with the same `(chain, token, block_number, tx_hash, log_index)`
collapse in the `ReplacingMergeTree`, and the live row wins because its `ver` is higher.

---

## 7. Sizing

- **Raw staging (`hood_raw`):** about 150–200 GB on disk, similar to the zstd Parquet.
- **Decoded `pulse_evm`:** about 350–500 GB in total, estimated. Most of that is
  `transfers` if every token is loaded.
- **The Hood ClickHouse in testing today has a 64 GiB disk. That is not enough.** Plan for
  a dedicated instance with about 1 TB, or 512 GB with cold parts tiered to Blob (see
  `docs/architecture/clickhouse-tiering.md`).
- `hood_raw` can be dropped after Stage 2 is verified. The Parquet stays in Blob (about
  $2.50 a month) and can be loaded again.

## 8. Known schema gaps to settle before or during the load

- `quote_usd_e6` is always 0 today. Trades have no USD value yet.
- Holders and cohorts are computed only for the newest 500 tokens and viewed tokens, not
  every token.
- There is no holder history table.
- ClickHouse migrations 0193 and 0194 on `robinhood` collide with numbers on `dev`. Renumber
  them before the branches merge.

## 9. Files and contacts

- Scripts and runbook: the `hood-backfill` folder:
  - `selection.py`, `downloader.py`, `manifest.py` and `validate.py`;
  - `README.md` (how to run them);
  - `SUMMARY.md` (the full story of the download).

  Ask the operator for a copy. It holds no secrets.
- `pulse_evm` schema of record: `docs/architecture/pulse-evm-schema.md` and
  `migrations/clickhouse/0051…0197_pulse_evm_*.sql` on the `robinhood` branch.
- Indexer: `crates/st-indexerd-evm`, documented in `docs/architecture/st-indexerd-evm.md`.
- The download VM `hood-bf-vm` (West Europe) is **deallocated** and is not needed for the
  load. It will be deleted once the load is confirmed.
~~~
