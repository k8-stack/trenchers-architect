# INFRASTRUCTURE AUDIT

| Field | Value |
|---|---|
| Purpose | Every store, machine and boundary that Base touches, with size and owner. Phase 0 |
| Summary | Base has ONE asset: a partial, address-filtered raw archive (pass 1, 10.56 GB, blocks 19.0M to 48.31M) in the Robinhood Blob account. No `base*` database exists on the testing cluster. Production has no Base indexer and no Base data. The download VM is up but idle. Nothing was modified |
| Status | PHASE 0 DONE (read only). 3 items blocked or open, see Open questions |
| Owner session | main orchestrator, phase 0 discovery agent |
| Last updated | 2026-11-25 |
| Sources | `evidence/phase0/*` (command outputs), `PROMPT.md` sections 1, 2, 12, git `origin/Base`, `origin/feat/hood-v3` |
| Open questions | (1) Who owns storage account `wbf24259c712d` (container `epochs`)? Listing it was blocked (no data role, account-key fetch denied by the permission classifier). (2) Was the pass 1 stop at 08:46 on 11-25 intended (log says "stopping after current requests", then VM shut down 08:48)? (3) Is the Robinhood rebuild in `robinhood` on ft-1 running right now (tables empty, pod 23 min old)? |
| Next actions | Ask Anand about (1) and (2). Do not resume the download until the coverage design (pass 1 is filtered; see ARCHIVE_AND_REPLAY_AUDIT Part A) is decided. Create `base`, `base_raw`, `base_scratch` only after Anand OKs the test cluster is free |

## 1. Stores and machines

| Store | Where | Size (MEASURED) | Holds Base data? | Owner | Notes |
|---|---|---|---|---|---|
| Blob account `hoodbfd1f2b8`, container `hood-backfill` | RG `wbf-backfill-rg`, germanywestcentral, Standard_LRS | `base/` 10.56 GB, 1444 blobs; `bsc/` 13.32 GB; `v1/` 141.97 GB (19,374 blobs); `v1-tail/` 1.72 GB | YES, `base/v1/pass1/` only | Anand (Robinhood archive + BSC + Base share one container) | Read+list SAS in `~/.hood-read-sas`, expires 2026-12-08, `sp=rl`, container scope |
| Blob account `wbf24259c712d`, container `epochs` | RG `wbf-backfill-rg` | NOT MEASURED (access denied) | UNKNOWN | UNKNOWN | Not in any script I read. Needs Anand |
| VM `hood-bf-vm` | RG `wbf-backfill-rg`, Standard_D2s_v6, IP in evidence only | disk 495 GB, 159 GB used (33%) | Scripts and logs for Base pass 1 (`~/hood-backfill`, `~/base-pass1.log`) | Anand | Running since 13:16 UTC, no downloader process. 3 boots on 11-25 |
| Snapshot `wbf-base-snap` | RG `wbf-backfill-rg` | size field null | UNKNOWN (created 2026-10-30) | Anand | Not inspected |
| ClickHouse `clickhouse-evm-0` | AKS `staging`, RG `trenchers-testing`, ns `ft-1`, CH 25.3.8 | `robinhood_raw` 317 GiB (6.5 B rows), `pulse_evm` 1.10 GiB, `robinhood` 852 MiB, system 6.96 GiB. Disk 540 GB, 149 GB free | NO. No `base`, `base_raw`, `base_scratch`. `pulse_evm` holds only chain `robinhood` | Anand (shared with the Robinhood program) | See section 2 |
| Prod ClickHouse | `franktrench-production` | `pulse` 850 GiB (8,925 tables), `ops` 150 MiB, system 28 GiB | NO. No `pulse` table matches evm, base or hood | Anand | Read via ops MCP `ch_query` only |
| Prod k8s | `franktrench-production` | n/a | NO. Zero pods matching `evm` or `base` | Anand | `k8s_pods` read only |
| Git | `TrenchersAI/solana-terminal` | `Base` = `feat/base-v3` = 281b81d25a | Code only | Anand | 0 PRs into `Base` or `feat/base-v3` (all states) |

## 2. Testing cluster (ft-1) detail

MEASURED, 2026-11-25. Evidence: `evidence/phase0/testing_ch_*.txt`, `testing_cluster_workloads.txt`.

| Item | Value |
|---|---|
| Pods running | `clickhouse-evm-0` (age 23 min, restarted), `evm-api`, `evm-api-old`, `redis-0`, `st-ws-server` (0/1 ready) |
| Deployments scaled to 0 | `evm-indexer`, `evm-fold`, `evm-enrich`, `st-indexerd`, `st-api`, `st-botd`, `st-ai`, `grafana` |
| Jobs | none. One CronJob `clickhouse-workload-rollup`, suspended |
| Chain in cluster | Robinhood only. `ST_EVM_CHAIN=base` appears only as a comment in `k8s/testing/evm/evm-lane.yaml` |
| `pulse_evm` Base rows | 0. All 8.3 M trades, 194 k tokens, 1,066 pools are `chain='robinhood'` |
| `robinhood` database | 38 objects, `trades` has 0 rows, `balances` 31.4 M rows, 3 stage tables hold data. Looks MID-REBUILD by another session. Do not touch |
| Secrets (names) | `evm-secrets`, `evm-clickhouse`, `evm-fold-secrets`, `hood-blob-sas`, `trenchers-secrets` |
| Free disk | 149 GB of 540 GB. Loading Base raw into `base_raw` (ESTIMATE 15 to 30 GB compressed for pass 1 alone, Robinhood ratio) fits. A FULL Base archive may not |

## 3. VM `hood-bf-vm`

| Item | Value (MEASURED) |
|---|---|
| Power | VM running (boot 13:16 UTC 11-25) |
| Reboot history | down 08:48 to 08:59, up to 09:36, down 09:36 to 13:16 (`last -x`) |
| Download running | NO. Last Base log line 08:47:02: "finished this run: 17501 requests, 10.55 GB written, 0 errors; chunks still pending: 15". The stop was graceful ("stopping after current requests" at 08:46:24). BSC pass 1 was stopped the same minute (42 chunks pending). Robinhood tail finished 09:31 |
| Scripts | `~/hood-backfill/{downloader.py, run_pass.sh, selection.py, manifest.py, validate.py, evm/chains.py, evm/passes.py, base/candidates.json, launchpad_topics.json}` |
| Config | HyperSync `https://base.hypersync.xyz`, tokens in `~/.envio-tokens.env` (names only seen, not read), Blob sync every 10 min with azcopy |
| Rate | 15 to 22 requests/min, 0.2 MB/s (MEASURED, log) |

## 4. RPC for Base

| Item | Finding |
|---|---|
| Providers configured for Base | NONE. No Base RPC secret or ConfigMap exists in ft-1. `evm-secrets` holds `ST_EVM_WSS_URL` and `ST_EVM_HTTP_URL`, currently the Robinhood endpoints (example file shows an Alchemy Robinhood URL) |
| Env contract | `ST_EVM_CHAIN=base`, `ST_EVM_CHAIN_ID` must be 8453 or boot refuses. Rate limit env is `ST_EVM_RPC_MAX_RPS` (lesson L15); no Base limit documented |
| Fork tests | Need `BASE_FORK_RPC_URL` (archive RPC), not provided anywhere I could see |
| Ground truth | `docs/architecture/evm-chains.md` says verification used `cast` against public endpoints (URLs not recorded here) |
| Raw history source | Envio HyperSync (separate token, 15 to 22 req/min observed) |

## 5. Protection: what must NOT be touched

| Asset | Rule |
|---|---|
| `hoodbfd1f2b8/hood-backfill/{v1,v1-tail,bsc}/` | Never write, delete or overwrite. Robinhood and BSC archives |
| `hoodbfd1f2b8/hood-backfill/base/v1/pass1/` | Only Anand may change. Treat as the only copy of 10.56 GB of paid-for HyperSync data. No re-upload over it, no `azcopy sync --delete-destination` |
| `wbf24259c712d`, `wbf-base-snap` | Unknown purpose. Do not touch, do not delete |
| VM `hood-bf-vm` | Do not start a download, do not delete, do not read `.envio-tokens.env` or `.hood-sas`. Note the VM costs money while running; ask Anand whether to deallocate |
| `~/.hood-read-sas` | Read+list only. Never print. Pass on stdin |
| ft-1 `robinhood`, `robinhood_raw`, `pulse_evm` | Never touch (hard rule). `robinhood` looks mid-rebuild |
| ft-1 shared pods, `evm-api`, `evm-api-old`, `st-ws-server` | Do not restart or scale |
| Production (`franktrench-production`, `pulse`, `ops`, k8s, secrets) | Read only. Nothing Base exists there, so nothing to migrate |
| `~/TrenchersAI/solana-terminal` | No checkout, pull, stash. `git fetch` was run (refs only) |
| Branches `robinhood`, `dev`, `main` | No merges. Work in `feat/base-v3` |

## 6. Defects, risks, items found

| # | Item | Severity |
|---|---|---|
| I1 | Pass 1 is address-filtered, not full history (see ARCHIVE audit) | High |
| I2 | Pass 1 is incomplete: folders 47M and 48M are partial, 15 chunks pending, no `manifest.json` written | High |
| I3 | `docs/architecture/evm-chains.md` says Base block time is 0.2 s and sets safe depth 8; PROMPT says about 2 s. The 0.2 s is the Flashblocks preconfirmation, not the block. Must be MEASURED | Medium |
| I4 | VM running with no job: cost with no use | Low |
| I5 | Storage account `wbf24259c712d` unknown and unreadable | Medium |
| I6 | `robinhood` db on ft-1 empty/mid-rebuild and CH pod restarted 23 min ago: shared-cluster contention risk | Medium |
| I7 | No Base RPC provider or limits configured anywhere | Medium |
| I8 | Read SAS expires 2026-12-08 | Low |
