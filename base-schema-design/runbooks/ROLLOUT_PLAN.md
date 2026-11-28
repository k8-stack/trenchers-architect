# Base production rollout plan

| Field | Value |
|---|---|
| Purpose | List everything production needs before the Base (chain 8453) platform can run there, who owns each step, and how to roll back. A checklist, not an action |
| Summary | Production needs a paid RPC at 5 to 10 requests a second, a read-only ClickHouse user, nodes and disk sized from a 24 h measured run, the other engineer's archive loaded and hand-over tested, alerts that do not exist yet, and Anand's approval. Nothing in this file has been done. No production system was read or changed by this program |
| Status | PLAN. Every box is unchecked |
| Owner session | closing documentation session (sub-session of the main orchestrator) |
| Last updated | 2026-11-26 |
| Sources | FINAL_REPORT.md, runbooks/TESTING_CLUSTER_RUNBOOK.md, DECISIONS.md (D0-4, D3-3, D3-5, D3-6, D4-4, D4-5, D6-1 to D6-6), benchmarks/BASE_CHAIN_WORKLOAD.md, design/REQUIREMENTS.md (R-07, R-09, R-21, R-23, R-27), open-items/OPEN_ITEMS.md, review/*.md, `k8s/testing/evm/*` on `origin/feat/base-v3` |
| Open questions | Which RPC provider and budget? Archive scope and location? Production ClickHouse host (shared or new)? Who owns the pager for Base? |
| Next actions | Close the four pending items in FINAL_REPORT.md section 8; run the 24 h paid-RPC test in section 3 first, because the sizing in sections 4 and 5 depends on it |

Owners: **Anand** (decisions, purchases, approvals). **Archive engineer** (the other engineer backfilling Base, D3-5). **Infra** (whoever runs the production cluster and ClickHouse). **Base program** (the next engineering session on `feat/base-v3`). **Frontend owner** (`trenchers_fe`). Numbers are labelled MEASURED or ESTIMATE.

Ground rules (PROMPT.md section 2): production is read-only for this program; nothing merges into `dev` or `main` without Anand; no secrets in files or logs; build only on GitHub; branch flow for `solana-terminal` is `feat/base-v3` into `dev` first, then `main`.

## 0. Gates before anything starts

| # | Gate | Owner | Done |
|---|---|---|---|
| 0.1 | FINAL_REPORT.md section 8 all closed: R09, R10, redeploy plus data checks green on a fresh span, reorg watch finished with the replaced-block count | Base program | [ ] |
| 0.2 | Section 7 of FINAL_REPORT.md signed: accepted limitations D5-1, D5-2, CR-09, B-P20-03 | Anand | [ ] |
| 0.3 | A second independent code read of `feat/base-v3` after the review fixes (not done yet) | Base program | [ ] |
| 0.4 | Written Anand approval to start rollout step 1 | Anand | [ ] |

## 1. Paid RPC (blocks everything live)

| # | Item | Detail | Owner | Done |
|---|---|---|---|---|
| 1.1 | Choose a provider or a node | Needs: JSON-RPC batches, archive `eth_getLogs` over at least 10,000 blocks, `eth_getBlockReceipts`, WebSocket `newHeads` and `logs`, `eth_getCode`. Free endpoints fail these (runbook section 3). Production is a purchase: Anand decides (D0-4, D3-3) | Anand | [ ] |
| 1.2 | Rate | Live needs 5 requests a second for receipts only, 10 with block bodies; batch items count each (ESTIMATE from MEASURED sizes: 450 to 631 KB a second, 39 to 55 GB a day of JSON). Catch-up and backfill need more; set `ST_EVM_RPC_MAX_RPS` to the provider limit minus 20 percent | Base program | [ ] |
| 1.3 | Secrets | Put the URL in a Secret in the production secret system (SOPS, see the Supabase note: SOPS must reach `main` before a production deploy). Keys: `ST_EVM_FOLD_HTTP_URL`, `ST_EVM_FOLD_WSS_URL`. Never in a manifest | Infra | [ ] |
| 1.4 | Second provider | A fallback URL so one outage does not stop the fold. Not built: the fold takes one URL today (UNVERIFIED) | Base program | [ ] |
| 1.5 | 24 h test on ft-1 or a staging node | Fold at head for 24 h on the paid RPC. Record: head lag (should be a few blocks), blocks a second, fold memory p99, CPU, 429 count, `base_code_failures`, live latency if `ST_EVM_FOLD_LIVE=1`. This closes BM-1 to BM-10 (design/PHYSICAL_SCHEMA_DESIGN.md section 10) and quality gates 10, 11, 14 | Base program | [ ] |

## 2. ClickHouse: user, version, databases

| # | Item | Detail | Owner | Done |
|---|---|---|---|---|
| 2.1 | Read-only reader | Create `base_ro` with `readonly = 2` (not 1: the API sends settings as URL parameters, B-P20-02) and `GRANT SELECT ON base.*`. Secret `base-api-clickhouse`. ft-1 uses the shared writer credentials instead (D6-2); do not copy that to production (B-DEP-01) | Infra | [ ] |
| 2.2 | Writer user | A separate user for the fold with INSERT and ALTER on `base.*` and `base_raw.*` only | Infra | [ ] |
| 2.3 | ClickHouse version | Tests run on 25.3 (CI and ft-1). Production is recorded as 24.8 (B-INH-09, to verify). Apply migrations 0001 to 0012 on a 24.8 scratch server and run the real-ClickHouse suite against it before production | Base program | [ ] |
| 2.4 | Databases | `base`, `base_raw`, `base_scratch`. Apply `migrations/clickhouse-base/*.sql` one file at a time (runbook section 2). Never use `migrate.sh`, it touches `pulse_evm` | Infra | [ ] |
| 2.5 | Postgres | Apply `20261123100001_evm_trading_chains.sql` and `20261123200001_evm_l1_fee.sql` (shared, chain-scoped trading tables, R-28). Check they are additive and that the constraint admits 8453 | Base program, Infra | [ ] |
| 2.6 | Month merge | Closed-month `OPTIMIZE` is a manual loop (B-INH-06, BR-13). Make it a job or a runbook line. Nightly open-month optimize only if BM-1 shows more than 25 parts touched (D4-3) | Base program | [ ] |

## 3. Nodes and disk, sized from the benchmarks

Do not size from the figures below alone. They are ESTIMATES until step 1.5 gives measurements.

| Item | Known | Rule for sizing | Owner | Done |
|---|---|---|---|---|
| Fold memory | Limit 1,536 Mi on ft-1 (reduced, D6-1). Robinhood's registry reached 6.7 GiB at 2.2 M tokens (B-INH-03); Base adds about 1.1 M pools and 0.7 M launch tokens a year (ESTIMATE). The active-set boot (R-23, P20) is built but its memory is not measured | Take fold memory p99 from the 24 h run, add 50 percent; set limit equal to request times 1.5 | Base program | [ ] |
| ClickHouse memory | ft-1 pod limit 8 Gi shared with two other lanes; node at 80 percent real memory (MEASURED) | Give Base its own ClickHouse server or at least a node that holds ClickHouse plus fold plus API with the stop rule at 90 percent | Infra | [ ] |
| Disk for raw tail | MEASURED 6.1 KB a block, 2.5 GiB a day with all logs and all transactions (`ST_EVM_FOLD_RAW_ALL_LOGS=1`); trades about 47 GB a year (ESTIMATE, Robinhood bytes a trade) | Keep a hot raw tail of 7 days (about 17 GiB) in ClickHouse and history in Blob (R-21). 90 days would be about 220 GiB. Set the tail length from the 24 h run | Base program, Infra | [ ] |
| Disk for derived tables | Trades 645 M a year (ESTIMATE), about 53 M rows a month; balances 0.2 to 0.7 B rows a year (ESTIMATE) | Re-estimate from step 1.5 data (BR-18); provision 2 times the estimate | Infra | [ ] |
| Disk for history | Full history 1.37 TB compressed (2.07 TB with calldata), plus or minus 25 percent (ESTIMATE, benchmarks section 11.4) | Blob capacity plus the load area in ClickHouse. ft-1 has 231 GiB free and is shared: not enough | Anand, Infra | [ ] |
| Node count | One fold, one API replica. The fold holds a lease: never two writers | API can scale to 2 replicas; each tab costs about 125 statements a minute (ESTIMATE, B-API-03), so measure with a frontend soak | Infra | [ ] |

## 4. Archive load, parallel backfill and hand-over to live

Parked by D3-5: the other engineer backfills all of Base. Nothing is downloaded by this program. Existing Blob data (`base/v1/pass1/`, 10.56 GB, launchpad-only, 28 of 43 folders complete) is not a replayable archive and is never overwritten (D0-6, B-ARC-05; the read SAS expires 2026-12-08).

| # | Item | Detail | Owner | Done |
|---|---|---|---|---|
| 4.1 | Archive complete | The archive engineer says it is complete and gives location, prefix, format and block range | Archive engineer | [ ] |
| 4.2 | Audit the archive | Coverage by block with no gaps, columns present (logs, transactions with `from`, `to`, `tx_type`, receipts with L1 fields, blocks), checksums, a manifest. The Robinhood scripts need a `manifest.json` per prefix (B-ARC-03). Timestamps stored as binary: verify decoding (B-ARC-04) | Base program | [ ] |
| 4.3 | Scope decision | Dense (every log) or topic-filtered. The ESTIMATES: dense 1.64 GB a day against 0.35 GB filtered (2.8 to 5 times), and the D3-2 rule allows dense only within 1.5 times. The archive being built is dense, so record the decision explicitly (FINAL_REPORT.md section 9, item 5) | Anand | [ ] |
| 4.4 | History cutoff | R-07: from a timestamp (target 2024-08-01 00:00 UTC, ESTIMATE), mapped to a block by measurement against the archive, not "block 19 M". Work units by time or log count, because blocks changed from 2 s to 0.2 s at 53,556,127 (D3-7) | Base program | [ ] |
| 4.5 | Load into `base_raw` | Use `scripts/hood/load_archive_folder.sh` and the Job template `base-fold-backfill-job.yaml` (needs Secret `base-blob`). Never tested on Base | Base program | [ ] |
| 4.6 | Parallel backfill | Phases in order: `registry`, `prices`, `backfill_trades` (shardable `k/n`), `build_state`. Fold scaled to 0 while it runs (writer lease). Measure total time and per-phase time; Robinhood rebuilt from Blob in 2 hours (reference only; Base is larger by ESTIMATE) | Base program | [ ] |
| 4.7 | Old pools and tokens | Full pool seed from the archive (B-P29-01); the 8 older Flaunch hooks and the older Virtuals contract (B-P13-01); targeted history for tokens older than the cutoff (R-08) | Base program | [ ] |
| 4.8 | Replay windows need transactions | Replay windows carry no transaction rows, so deposits are not excluded and `tx.to` is unknown (B-P18-01, B-R04-01). Add `raw_transactions` to replay windows before the archive is trusted | Base program | [ ] |
| 4.9 | Hand-over | Stop the backfill at block B, start the live fold at B+1 (`scripts/hood/gapfill_prepare.sh` is the Robinhood pattern). Then run the data checks of runbook section 7 across B: blocks contiguous and each once, 0 duplicates, state equals recount. Do a dry run on ft-1 first | Base program | [ ] |
| 4.10 | Compare with the chain | Recount 100 random blocks against `eth_getBlockReceipts`; replaces the "old versus new" check that cannot exist | Base program | [ ] |

## 5. Deploy

| # | Item | Detail | Owner | Done |
|---|---|---|---|---|
| 5.1 | Images | Built on GitHub from the green tip of `feat/base-v3`: `evm-indexer` and `evm-api`. Tag recorded in `orchestration/image_ready.json` | Base program | [ ] |
| 5.2 | Merge path | `feat/base-v3` into `dev` first, review gates, then `main`. Branch `Base` is not the target. Known gates to watch: paid-RPC policy check on `dev`, dependabot batches | Base program, Anand | [ ] |
| 5.3 | Manifests | Production versions of `base-lane.yaml` with production resources from section 3 and Secrets from sections 1 and 2; Ingress and hostname for `base-api` (ft-1 has none, port-forward only); Cloudflare record | Infra | [ ] |
| 5.4 | Live push | `ST_EVM_FOLD_LIVE=1`, Redis channel `base:pulse:events`, `st-ws-server` `WS_CHAINS` includes `base` (B-API-02). Measure latency, a 6 h run, a Redis outage, a socket drop, a deep reorg (B-INH-10) before showing users | Base program | [ ] |
| 5.5 | Enrichment | `base-enrich` (names, symbols, images, socials) at 1 replica only after the fold is at head; no image-store write keys on a test lane, production keys by Anand | Base program, Infra | [ ] |
| 5.6 | Frontend | `trenchers_fe` PRs #13615 and #13616 from `base-v3-fe`; env `VITE_BASE_API_BASE_URL`, no fallback to the Robinhood URL. Hide the Base tab until the data is live. Show "not tradable here" for tokens on v2, v3, Aerodrome, Slipstream (D5-1) | Frontend owner | [ ] |
| 5.7 | Trading | Base trading routes v4, curves; Flap refused until a Base fork test is in CI with `BASE_FORK_RPC_URL`, `BASE_FLAP_FORK_PROVEN = true` and `flap_listed_on` (B-P28-01). Confirm there is a kill switch for Base orders; this was not checked (UNVERIFIED). Fix or decide B-P09-01 (platform fee transfer never sent) | Base program, Anand | [ ] |

## 6. Monitoring and alerts (none exist yet)

The fold exposes `/livez`, `/readyz` and `/metrics` on 8794 with Prometheus annotations. No alert rule for Base is written. Write them from these signals:

| Alert | Signal | Starting threshold (ESTIMATE, tune after step 1.5) | Owner | Done |
|---|---|---|---|---|
| Fold behind head | head minus `max(base.blocks.number)` (head from the RPC) | above 300 blocks (60 s) for 10 min | Base program | [ ] |
| Fold halted | `/readyz` 503 together with no new `window committed` for 5 min | page | Base program | [ ] |
| Writer lease lost or held | log line "writer lease" | warn | Base program | [ ] |
| RPC errors | 429 rate and `base_code_failures` counter | above 1 percent of calls | Base program | [ ] |
| Reorg repair | any `repair_reorg` or fork epoch bump | warn, review the depth | Base program | [ ] |
| Disk | ClickHouse free space | below 30 percent warn, 15 percent page | Infra | [ ] |
| Memory | fold, API, ClickHouse, node | above 80 percent of limit | Infra | [ ] |
| ClickHouse restarts | pod restart count | any | Infra | [ ] |
| Data drift | nightly C1, C1b, C2, C3, C8 from runbook section 7 on the last 24 h | any non-zero | Base program | [ ] |
| Unknown-as-zero | C7 `bad` count | any non-zero | Base program | [ ] |
| API | route latency and 5xx on the 14 routes | p99 above 1 s, 5xx above 1 percent | Infra | [ ] |

Traps to avoid (from earlier incidents): a pager banner keyed by alert name collapses many instances; alerts on node metrics may not page. Test the page path with a fake alert before go-live. Log every fix that needs a later check in the Fixes tracker.

## 7. Security

| # | Item | Owner | Done |
|---|---|---|---|
| 7.1 | No key, SAS or RPC URL with a key in any file, log or PR; SOPS for production secrets | Infra | [ ] |
| 7.2 | Read-only reader user (2.1); API has no write path to ClickHouse | Infra | [ ] |
| 7.3 | `base-api` behind the same Cloudflare rules as other APIs; check the empty-User-Agent rule does not block clients | Infra | [ ] |
| 7.4 | Money path review: trading constants from the Base profile, L1 fee fails closed, Flap refused (REVIEW-2: no defect found). Re-read after the second code read (0.3) | Base program | [ ] |
| 7.5 | The read SAS for the old pass-1 archive expires 2026-12-08; renew only if that data is still needed | Anand | [ ] |

## 8. Staged go-live

| Stage | What | Exit test |
|---|---|---|
| A | ft-1 on paid RPC, 24 h at head | Section 1.5 numbers recorded; data checks green; fold lag under 300 blocks |
| B | Production ClickHouse and fold, no API exposure, from head | 48 h, alerts firing correctly on a drill, data checks green |
| C | Archive load, backfill, hand-over (section 4) | Hand-over checks green; chain recount of 100 blocks equal |
| D | Production `base-api` internal, frontend on a preview with the Base tab | Routes compared by hand on 20 tokens against basescan and a DEX screener |
| E | Base tab visible to a small flagged group | 7 days, no data incident |
| F | General availability | Anand approves |

## 9. Rollback

| Layer | How | Data effect |
|---|---|---|
| Frontend | Hide the Base tab (feature flag or revert the env var) | none |
| API | `kubectl scale deploy/base-api --replicas=0`, or remove the Ingress | none |
| Fold | `kubectl scale deploy/base-fold deploy/base-enrich --replicas=0` | data stays; resume later from the checkpoint |
| Bad data found | Use `evm-fold correct --from <block> --until <block> [--venue <v>]` (scale the fold to 0 first); for a wrong decoder rebuild from `base_raw` with the replay Job; for a wrong schema create a new database name and rebuild, never edit in place | Corrections are logged in `correction_log` |
| Reorg beyond depth | The fold repairs a reorg itself (undo then refold with epoch + 1); a deep one is reviewed by hand | recorded by the fold in its control tables |
| Postgres | The two migrations are additive; leave them in place | none |
| Trading | Disable Base trade routes at the platform flag (confirm it exists, 5.7). Orders already sent settle through the follower | real orders may exist |
| Whole lane | `kubectl delete deploy,job -l app.kubernetes.io/part-of=base-lane` removes workloads only. Databases are dropped only by hand, on purpose, by Infra with Anand's approval | irreversible only if dropped |

Rollback never starts with a data delete. Stop writers, keep data, decide after reading.
