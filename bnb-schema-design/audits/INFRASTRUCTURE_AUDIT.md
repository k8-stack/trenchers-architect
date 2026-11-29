# BNB infrastructure audit (phase 0)

**Purpose:** Inventory every store and piece of infrastructure relevant to BNB (chain 56), with measured size and owner, so nothing is lost or duplicated.
**Summary:** BNB raw data exists in Blob but is a PARTIAL, SPARSE (launchpad-address-filtered) pass 1: blocks 39,000,000 to 95,699,507 (58.3% of the 135,473,316 target), 12.4 GiB, stopped on purpose at 08:47 UTC 2026-11-25. No BNB data exists in any ClickHouse. Branch `BNB` exists, no `feat/bnb-v3`, no PRs.
**Status:** Complete for phase 0 (read-only). Prod ClickHouse could not be queried (see INF-07).
**Owner session:** bnb-schema phase 0 infrastructure audit agent
**Last updated:** 2026-11-25
**Sources:** `az storage ...`, `az vm ...` and `az vm run-command` (read-only `ls/df/ps/tail`), `kubectl` with `~/.kube/hood-testing` (ns ft-1, SELECT only on `clickhouse-evm-0`), `git -C solana-terminal branch -r / diff`, `gh pr list`, ops MCP `k8s_pods`, `ch_query`.
**Open questions:** (1) Was the 08:47 stop intentional (log says "stopping after current requests...") and who owns resuming? (2) Which RPC providers does branch BNB use (not established, INF-08)? (3) Is the sparse selection acceptable, or is a dense pass needed (Anand decision)?
**Next actions:** Anand to decide resume vs dense re-download; phase 1 agents must treat `bsc/` in Blob as read-only; get a working prod ClickHouse read path.

## 1. Store and infrastructure table

| What | Where | Size | Owner | BNB relevance | Protection note |
|---|---|---|---|---|---|
| BNB raw pass 1 (Parquet) | Blob `hoodbfd1f2b8` / `hood-backfill` / `bsc/v1/pass1/` (rg `wbf-backfill-rg`, germanywestcentral, LRS) | 13,315,100,185 B = 12.40 GiB, 1,222 blobs (MEASURED) | Anand (backfill program) | The only BNB raw data | No soft delete, no versioning, LRS only, no manifest. Do not touch (ask Anand first) |
| Robinhood raw v1 | same container, `v1/` | 141,962,386,403 B per manifest (MEASURED), 19,251 parts | Anand | Layout reference only | Complete, manifest `complete: true`. Never touch |
| Robinhood raw tail | same, `v1-tail/` | 1,715,089,589 B per manifest | Anand | Reference | Complete |
| Base raw pass 1 | same, `base/v1/pass1/` | 10,555,131,787 B, 1,444 blobs (MEASURED) | Anand | Not BNB. Do not mix | Also stopped partway (log 08:47) |
| Solana epochs | Blob `wbf24259c712d` / `epochs` | not measured | Anand | None | Out of scope |
| Downloader VM | `hood-bf-vm`, westeurope, Standard_D2s_v6, 8 GB RAM, 495 GB disk (159 GB used) | disk 33% used (MEASURED) | Anand | Runs HyperSync downloads (scripts below) | Running (rebooted 13:16 UTC today). Holds Envio tokens (`~/.envio-tokens.env`) and Blob SAS (`~/.hood-sas`); never print |
| Local BNB copy on VM | `/data/evm/bnb/pass1` (per `run_pass.sh`), VM disk | not measured | Anand | Source of the Blob sync | Local disk only, single copy besides Blob |
| Test ClickHouse | AKS `staging` (rg `trenchers-testing`), ns `ft-1`, `clickhouse-evm-0`, node `aks-ft1evm32-...000000` (24 CPU limit, 110 Gi mem), PVC 512 Gi | 503.4 GiB total, 156.9 GiB free (MEASURED) | Anand / Robinhood program | Free capacity only; no BNB data | Shared with Robinhood: use only `bnb`, `bnb_raw`, `bnb_scratch` databases. Pod restarted 20 min before the audit |
| `robinhood_raw` DB | clickhouse-evm-0 | 299.71 GiB, 7 tables (MEASURED) | Robinhood program | Reference | Never touch |
| `robinhood` DB | clickhouse-evm-0 | 852 MiB, 38 tables | Robinhood program | Reference | Never touch |
| `pulse_evm` DB (old design) | clickhouse-evm-0 | 1.10 GiB, 15 tables | Robinhood program | Old schema BNB inherits | Never touch. Only `chain='robinhood'` rows (MEASURED, no chain 56) |
| Git branch | `origin/BNB` of `TrenchersAI/solana-terminal`, head `444597b2b8` (2026-11-24) | 61 commits ahead of `robinhood`, 100 files, +21,551/-677 | Sg (author) / Anand | The BNB code | No `feat/bnb-v3` yet |
| CI side branches | `origin/ci/bnb-approvals`, `ci/bnb-native-symbol`, `ci/bnb-sells-on` | n/a | unknown | Related CI work | Read only |
| Production | AKS `franktrench-production` | n/a | Anand | No BNB workloads found | Read only |

## 2. Raw archive coverage (BNB)

Location: `hoodbfd1f2b8/hood-backfill/bsc/v1/pass1/`. No `manifest.json` exists for BNB (Robinhood has one per prefix). Evidence comes from `meta.json` and 57 `state/*.json` files.

| Property | Value |
|---|---|
| Chain id | 56 (meta.json, MEASURED) |
| Target range | `from_block 39,000,000` to `end_block 135,473,316`, chunk 1,000,000 (meta.json) |
| Covered | chunks 0039000000 to 0095000000 (57 chunks, same ranges for blocks, transactions, logs, no gaps between them) |
| Last block downloaded | 95,699,507 (state/0095000000.json, `done: false`) |
| Incomplete chunks | 0094 (`next_block` 94,771,740, 228,260 blocks left) and 0095 (stopped at 95,699,507). Chunks 96 to 135 never started |
| Coverage | 56.7M of 96.47M target blocks = about 58.8% by range (log says 58.3%); about 40M blocks (~41%) missing, plus blocks 0 to 39M excluded by design |
| Selection | SPARSE (`dense: false`, `join_mode: Default`): 74 contract addresses (78 labelled), launchpads Four.meme, OpenFour, Flap, Flap AI, Flap Direct Launch, Cubepeg, Likwid Dex, Stoxes, Memecoin.fun V2, Printr, Cheesepad, Luna.fun, Genius.fun, Gang.fun, Brew, Urcoin, Clanker, o1, Pangea, Goplus Skill; plus per-address topic allow lists ("giants") for Flap, Four.meme, OpenFour. PancakeSwap and other DEX pools are NOT selected |
| Datasets | blocks 388 files / 1,772,955,324 B; transactions 388 / 3,779,968,976 B; logs 388 / 7,761,844,383 B (MEASURED) |
| Rows (sum of state files) | logs 93,888,474; transactions 80,275,613; blocks 24,462,218 (blocks only where a selected log or tx matched, not every block) |
| HyperSync requests | 16,985, 0 errors (log) |
| Format | Parquet, zstd (as Robinhood). `sha256` per part recorded in state files |
| Schema: blocks | `number`, `hash`, `parent_hash`, `timestamp` (no gas, miner, base fee) |
| Schema: transactions | `block_number`, `transaction_index`, `hash`, `from`, `to`, `value`, `nonce`, `type`, `status`, `gas_used`, `effective_gas_price`, `contract_address`, `sighash`. NO calldata, no gas limit |
| Schema: logs | `block_number`, `transaction_index`, `transaction_hash`, `log_index`, `address`, `topic0..topic3`, `data` |
| Receipts | not a separate dataset (status and gas_used inside transactions) |
| Calldata | not stored (only `sighash`) |
| Block 39M start | Four.meme era; earlier history not archived |

Comparison with Robinhood (`v1/`, chain id recorded 4663 in meta): Robinhood v1 is complete (121 chunks, 6,417 parts per dataset, `complete: true`, `problems: []`, 2.76 G logs, 1.23 G tx, 120.6 M blocks, sparse launchpad+pool selection), and `v1-tail` is `dense: true`. Robinhood has `manifest.json` per prefix; BNB has none. Per-chunk state files are the only completeness record for BNB. The VM `v1-tail` run used dense mode, so a dense BNB mode exists in the downloader (`dense` flag) but was not used for BNB pass 1.

## 3. Downloader VM `hood-bf-vm`

| Fact | Value (all MEASURED) |
|---|---|
| Power state | VM running, Standard_D2s_v6, public IP 20.86.103.68 |
| Boot history | Down 08:48 to 08:59, 09:36 to 13:16, up since 13:16 UTC 2026-11-25 (`last -x`) |
| Running downloads | None (ps shows only system services, no tmux/screen) |
| BNB pass 1 log | `/home/azureuser/bnb-pass1.log`, started 13:54:06 UTC 2026-11-24 (97 chunks), last line 08:47:02 "finished this run: 16985 requests, 13.31 GB written, 0 errors; chunks still pending: 42". Preceded by "stopping after current requests..." so it was a deliberate stop |
| Base pass 1 log | stopped 08:47:02 too, 68.3%, 15 chunks pending |
| Robinhood tail | finished 09:31 (`tail.log`), v1-tail complete |
| Scripts | `/home/azureuser/hood-backfill/`: `downloader.py`, `run_pass.sh` (syncs to Blob every 10 min), `manifest.py` (never ran for bsc), `validate.py`, `selection.py`, `evm/chains.py`, `evm/passes.py`, `evm/census.py`, `bnb/candidates.json`, `bnb/giants_census.json` |
| Pass 1 finished? | NO. 58% done, 42 chunks pending, manifest never written, hash verification never run |

## 4. Test cluster capacity

| Item | Value (MEASURED 2026-11-25) |
|---|---|
| Nodes | 4: `apptest` (1 pod host), `ft1evm` (small), `ft1evm32` (40 min old, 34 GiB mem in use, 2.2 CPU), `ft1evmxl` (3h40m) |
| ClickHouse pod | on `ft1evm32`; limits 24 CPU, 110 Gi; PVC 512 Gi, 156.85 GiB free (31%) |
| Free vs BNB need | BNB raw so far is 12.4 GiB compressed Parquet; loaded into ClickHouse it would be well under 100 GiB for the partial set, but a full chain is unmeasured. Free space is shared with Robinhood loads |
| Databases | `pulse_evm`, `robinhood`, `robinhood_raw`, `system`. No `bnb`, `bnb_raw`, `bnb_scratch` |
| BNB rows | none: `pulse_evm.trades/pools/tokens/watermark/lane_cursors` hold only `chain='robinhood'`; no table or database name contains bnb or bsc |
| EVM workloads in ft-1 | `clickhouse-evm-0` (running), `evm-api`, `evm-api-old` (running), `redis-0`, `st-ws-server` (0/1 ready); scaled to 0: `evm-indexer`, `evm-fold`, `evm-enrich`. None are BNB specific |
| Other ft-1 | old `clickhouse`, `postgres`, `st-*` deployments at 0 replicas |

## 5. Git

| Item | Result (MEASURED) |
|---|---|
| `git branch -r \| grep -i -E 'bnb\|bsc'` | `origin/BNB`, `origin/ci/bnb-approvals`, `origin/ci/bnb-native-symbol`, `origin/ci/bnb-sells-on` |
| `feat/bnb-v3` | does not exist yet |
| Open or closed PRs matching BNB (`gh pr list --search BNB --state all`) | none |
| BNB vs robinhood | 61 commits ahead, merge base `d45e15413`, 100 files changed. Includes `migrations/clickhouse/0198_pulse_evm_v2_pairs.sql`, two Postgres migrations, venue decoders (`four_meme.rs`, `openfour.rs`, `flap.rs`), docs `evm-chains.md` |
| Archive vs code | Archive launchpads (Four.meme, OpenFour, Flap) match decoders in the branch; the other 17 labelled launchpads and PancakeSwap are not confirmed decoded (phase 1 to check) |

## 6. Production boundary

| Check | Result |
|---|---|
| Prod EVM or BNB pods (`k8s_pods`, cluster franktrench-production, search "evm") | none |
| Prod `st-indexerd` | 2 pods; Solana indexer; `trenchers/st-indexerd` healthy; `staging/st-indexerd` is OOMKilled (101 restarts), not BNB |
| Prod ClickHouse `pulse_evm` chain 56 rows | UNKNOWN: ops `ch_query` failed ("ClickHouse endpoint not found through the configured transport"). The ops-ro MCP server also returned HTTP 401. No evidence of BNB in prod, but not proven |
| Prod RPC for BNB | no prod BNB workload found |

## 7. RPC providers on branch BNB

Not established. A name grep on `origin/BNB` code and `k8s/testing` found only incidental hits (`drpc`/`alchemy` strings) and no BNB RPC env variable; no key or URL was printed. HyperSync (Envio) is the archive source (comments cite "HyperSync, 2026-11-23" in `st-evm-exec/src/routes/pcs_v2.rs:63`). Phase 1 config audit must settle the live-path provider.

## 8. Defects

| ID | Item | Severity (high/med/low) | Evidence |
|---|---|---|---|
| INF-01 | BNB pass 1 is incomplete: stopped at block 95,699,507 of 135,473,316, 42 chunks pending, chunk 0094 not done | high | `state/0095000000.json` `done:false`; `bnb-pass1.log` last line 08:47:02 |
| INF-02 | Archive is sparse (74 addresses), so it cannot answer whole-chain questions (PancakeSwap, any unlisted pool, full workload sizing) | high | `meta.json` `dense:false`, `plain_addresses` 74 |
| INF-03 | No `manifest.json`, no hash verification run for `bsc/v1/pass1` (Robinhood has both) | med | blob list of `bsc/v1/pass1/`; `manifest.py` not run |
| INF-04 | Blob account has no soft delete, no versioning, LRS only; the only BNB raw copy besides the VM disk | med | `az storage account blob-service-properties show` (`soft.enabled false`, versioning null), sku Standard_LRS |
| INF-05 | Transactions carry no calldata or gas limit; blocks carry no gas, miner or base fee. Decoders needing input data cannot be fed from this archive | med | Parquet footer column names |
| INF-06 | VM stop/start history shows downloads depend on manual run-command; no supervisor or auto-resume, and secrets sit in home dir files (0600) | low | `last -x`, no processes after boot, `ls -la ~` |
| INF-07 | Prod ClickHouse could not be read, so "no chain 56 in prod" is unproven | med | `ch_query` error; ops-ro 401 |
| INF-08 | BNB RPC provider configuration not identifiable from code | low | grep found no BNB RPC env name |
| INF-09 | Test ClickHouse restarted 20 min before audit, 156.9 GiB free shared with Robinhood work; BNB loads need a space budget agreed with that program | low | `kubectl get pods`, `system.disks` |
| INF-10 | Data starts at block 39,000,000; history before it is not archived, so token creations or trades before then (if any) are missing | low | `meta.json from_block` |
