# EVIDENCE: evidence index, register of duplicated mechanisms, and unresolved questions

Status: DRAFT (waves 1-2 indexed; docs 15, 16, 17 and `adr/` pending) · Date: 2026-10-30 · Stream: wave-3 evidence index · Sources: documents `01`-`14` of this folder as written 2026-10-29/30; raw files under `evidence/`; machine-readable index `evidence/findings-index.csv`.

No new telemetry was collected for this file. Every row below is traceable to a document and finding ID; nothing here is a new finding. Where two documents disagree, both numbers are shown and the disagreement is listed in section 8 for doc 17 to reconcile.

## 0. How to use this file

- `evidence/findings-index.csv`: one row per ID (358 rows: 238 `PA-nn-nn`, 18 doc-09 `EX-nn`, 102 doc-12 `FM-xx-nn`). Columns: `id, doc, severity, status, summary (<=120 chars), primary_evidence, related_ids (other documents only), dup_groups (D-numbers from section 3), notes`.
- `EX-nn` rows have no severity in doc 09 (`NR`); `notes` carries the severity doc 12 gives the matching `FM-BX-nn` row.
- `FM` rows take their evidence from the `sources` column of `evidence/12-failures/failure-matrix.csv`.
- Cite the **canonical** ID from section 3 when the same mechanism appears in several documents.

## 1. Pinned sources and telemetry windows (a)

### 1.1 Pinned sources (CONVENTIONS section 2)

| Source | Path | SHA | Note |
|---|---|---|---|
| `solana-terminal` main | `/home/anand/TrenchersAI/st-wt-audit-main` | `d0dc05d9a` (2026-10-29) | backend crates, `k8s/frankfurt/`, `docs/architecture/` |
| `trenchers_fe` main | `/home/anand/TrenchersAI/fe-wt-audit-main` | `96fd1238a` (2026-10-27) | frontend |
| `trenchers-ops` | `/home/anand/TrenchersAI/trenchers-ops` (`origin/main`) | `c97869e` | read via `git show origin/main:<path>` |
| Deployed prod images (2026-10-29 17:50Z) | – | `5a5c9f8a6` (indexerd, api, botd, ws-server, ai, rt-canary); `b02340a44` (mcpd, labd, wallet-tracker*, alt-fleetd) | `5a5c9f8a6..d0dc05d9a` = 5 commits, all st-botd or k8s botd probes (docs 03, 08, 10 re-checked their own crates) |
| `origin/robinhood` (doc 11) | branch tip `a8e025622` (2026-09-14); trace SHA `379403d60` | – | 11,004 commits behind main, 317 ahead, merge base 2026-09-09 (PA-11-08) |
| Prior baselines used for deltas | `architect/data-platform/research/live-measurements-2026-09-14.md` ("D14"), `architect/clickhouse-optimization/TELEMETRY.md` ("CH30", 09-30), `architect/redesign/FINDINGS.md` (F-nnn) | `3f057dbae` (data-platform code traces), `e761296ac` (botd-scaling) | docs 05, 09, 14 |

Verified at index time (read-only `git status --porcelain`): `st-wt-audit-main` at `d0dc05d9a` with 0 modified paths, `fe-wt-audit-main` at `96fd1238a` with 0 modified paths, `trenchers-ops` with 0 modified paths.

### 1.2 Telemetry windows used by each document

Global facts: Prometheus (`franktrench-production`) scrape 30 s, retention 45 d with a 28 GiB size guard (`monitoring-values.yaml:25-28 @ d0dc05d9a`, doc 05); `venue-idl-watch` 60 s; redis-exporter v1.86.0 30 s; ClickHouse `query_log`/`part_log` retention 7 d (begin 2026-10-23); `ops.*` hourly tables are the only longer CH history (PA-07-25). Incident clock: the 10-29 incident window starts 17:40Z (00-README), with st-api symptoms in metrics from 17:05-17:25Z (PA-05-15, I-01).

| Doc | Window(s) | Length | Scrape / retention | Caveat |
|---|---|---|---|---|
| 01 | Live kubectl 2026-10-29 ~17:55-18:10Z; ops infra_storage and prom_query 18:05Z | point-in-time | 30 s (Prometheus) | INCIDENT window; every CPU/memory reading is an incident reading, not a baseline |
| 02 | Prometheus `increase(x[6d] offset 1d)` = ~10-22 18:00Z..10-28 18:00Z; Helius usage 18:01Z | 6 d | 30 s | Baseline ends before the 17:40Z incident; tool serves "last N minutes" so `offset` was used |
| 03 | 10-22 17:42Z..10-29 17:40Z (7 d); lane/CPU hour 10-29 16:04-17:04Z (pod 692q4); 24 handovers 10-23..10-29 (Loki); knob flip 10-28 11:11-11:21Z | 7 d / 1 h | 30 s | Incident window called out where it is the only sample |
| 04 | CH insert 24 h 10-28 12:00Z..10-29 12:00Z; steady select 12 h 10-29 00:00-12:00Z; Prom 7 d 10-22 ~17:30Z..10-29 ~17:30Z; Redis 24 h ~10-28 17:30Z..10-29 17:30Z; Loki 17:46-18:01Z | 24 h / 12 h / 7 d | 30 s; CH logs 7 d | Windows end before 17:40Z unless marked |
| 05 | W1 = 10-26 17:30Z..10-29 17:30Z (72 h = 259,200 s, `@ 1793295000`); W2 peak hour 10-27 19:41:14Z..20:41:14Z; W3a OOM flood 10-27 11:30-13:05Z (95 min); W3b pool incident from 10-29 17:40Z; W4 17 indexerd pod creations; W5 14 d daily trends (30/44 d PVC absent) | 72 h / 14 d | 30 s; retention 45 d / 28 GiB; query-tool horizon 20160 min | `namespace="trenchers"` filter mandatory (staging doubles series) |
| 06 | Snapshots s1 17:59:38Z, s2 18:06:17Z, s3 18:11:36Z (10-29); SCAN sample 18:01:45Z (25.4% of 439,296 keys, 111,712 keys); streams 18:03:34Z; Prom 18:03-18:10Z | 3 snapshots / 12 min | Redis exporter v1.86.0, 30 s | Snapshot rates are over 718 s; "week series" read from exporter |
| 07 | 17:55-18:20Z; Postgres counters since restart 2026-10-29 14:54:14Z (3 h 15 m = 11,700 s); CH query_log/part_log 24 h and 7 d | point / 24 h / 7 d | CH logs retained 7 d (begin 10-23) | Raw files carry the UTC time on line 1 |
| 08 | 7 d 10-22T18Z..10-29T18Z; instant values 17:55-18:08Z | 7 d | 30 s (6 h/12 h steps in evidence) | Incident is the last 25 min and does not move 7 d quantiles |
| 09 | 10-22 18:00Z..10-29 18:08Z (7 d); logs 10-29 | 7 d | 30 s | Loki 7 d regex timed out; excerpts only |
| 10 | 7 d ending ~18:02Z; pool logs 16:11-18:02Z; slow statements 17:20-18:02Z (2,520 s); CH shapes 10-23 00:00Z..10-29 18:06Z; pool gauge 17:02-18:02Z at 60 s | 7 d / 1 h | 30 s | Pool-timeout bursts 17:13, 17:19, 17:48Z |
| 11 | Repo state and web pages accessed 2026-10-29; ft-1 measurements are 2026-09-14 (45 d stale) | n/a | n/a | No Robinhood production telemetry exists |
| 12 | No new telemetry; inherits docs 01-11 windows | n/a | n/a | Doc 12 CSV is a synthesis |
| 13 | W1 (as doc 05), instant queries `@ 1793295000`; queries run 10-29 ~18:20-19:10Z | 72 h | 30 s; counter-reset error <= 0.19% | Collected through `trenchers-ops`; `trenchers-ops-ro` returned 401 |
| 14 | No queries run; all numbers copied from docs 02-05 or derived (label [Modelled]) | n/a | n/a | Experiments E1-E10 are proposals, none executed |

Named windows from doc 05 reused by doc 13 and referenced elsewhere: **W1** 72 h ordinary (10-26 17:30Z..10-29 17:30Z), **W2** peak hour (10-27 19:41:14Z..20:41:14Z), **W3a** OOM flood (10-27 11:30-13:05Z), **W3b** st-api pool incident (from 10-29 17:40Z), **W4** 17 deploy windows, **W5** 14 d trends.

Redis snapshot times (doc 06): `s1` 2026-10-29T17:59:38Z, `s2` 18:06:17Z, `s3` 18:11:36Z; SCAN 18:01:45Z; streams 18:03:34Z (`evidence/06-redis/*.time`).

## 2. Evidence sources: every raw file under `evidence/` (b)

Listing of directories `01`-`14` taken with `find evidence -type f` (289 files incl. `findings-index.csv`, of which 119 under `01-inventory/`). Data files were not opened beyond their first line. The cell "cited by" lists documents whose text names the file and finding IDs whose evidence cell names it (generated by text search; blank means the file is only referenced by directory).

| Directory | File(s) | What it holds | Cited by |
|---|---|---|---|
| `01-inventory/` | `<ns>/{configmaps-keys,cronjob,deploy,ds,hpa,ingress,job,networkpolicy,pdb,svc,sts,pvc}.json`, `<ns>/pods.txt` | Per-namespace object exports (managedFields stripped) for aks-command, chatwoot, ci-deployers, default, holmes, monitoring, staging, trenchers; ConfigMap entries are key names only | doc 01; PA-01-02, PA-01-03, PA-01-04, PA-01-05, PA-01-06, PA-01-14 |
| `01-inventory/` | `staging/env-redacted.tsv`, `trenchers/env-redacted.tsv` | First-container env per workload: literal values and secret references only; no secret values | doc 01 |
| `01-inventory/` | `trenchers/secret-trenchers-secrets-keynames.txt` | Names (not values) of the 89 keys in `trenchers-secrets` (PA-01-03) | doc 01; PA-01-03 |
| `01-inventory/` | `nodes.json`, `nodes.txt`, `nodes-alloc.tsv`, `describe-nodes-summary.txt`, `top-nodes.txt` | 12 nodes: placement, allocatable, requests/limits (memory limits 254-299% on apparm), live usage at >= 17:50Z | doc 01; PA-01-10 |
| `01-inventory/` | `top-pods-trenchers.txt`, `top-pods-staging.txt`, `top-pods-monitoring.txt`, `top-pods-chatwoot.txt`, `top-pods-holmes.txt` | `kubectl top pods` per namespace, incident window | doc 01; PA-01-10 |
| `01-inventory/` | `priorityclasses.txt`, `storage.txt` | Priority classes; storage classes and PVs | doc 01 |
| `02-ingestion/` | `live-indexerd-env.txt` | Live st-indexerd image and env at 18:00Z (ST_RESUME_FROM_SLOT=0, ST_RESUME_FROM_FRONTIER=1) | doc 02 (by directory) |
| `02-ingestion/` | `prom-queries-and-results.md` | Raw Prometheus/ClickHouse/Helius results for stream 02 (6 d offset window, helius_usage 18:01Z) | doc 02 (by directory) |
| `03-indexer-core/` | `ch-venue-24h.md` | `pulse.trades` rows per venue, 10-28 17:00Z..10-29 17:00Z | doc 03 |
| `03-indexer-core/` | `deploy-redacted.yaml`, `indexerd-env-redacted.txt`, `pods.txt` | Live st-indexerd Deployment/env (redacted) and pod list | doc 03 |
| `03-indexer-core/` | `prom-7d-summary.md`, `other-evidence.md` | Transcribed Prometheus/Loki results (lane load, back-pressure, memory, tasks, handovers) and other reads | doc 03 |
| `04-indexer-outputs/` | `ch-insert-queries-24h.txt`, `ch-select-by-shape-24h.txt`, `ch-select-by-shape-steady-12h.txt` | `system.query_log` insert/select by `log_comment` shape (24 h, steady 12 h) | doc 04; PA-04-05, PA-04-16 |
| `04-indexer-outputs/` | `holder-backfill-syntax-error.txt` | Loki: holder-backfill ClickHouse syntax error every 5 min, 17:46-18:01Z | doc 04; PA-04-01 |
| `04-indexer-outputs/` | `indexerd-live-env.txt`, `j9-alerts.txt` | Live indexerd env; J9 integrity alert instances (prod vs staging) at ~18:01Z | doc 04; PA-04-02, PA-04-03, PA-04-05, PA-04-11 |
| `04-indexer-outputs/` | `prom-ch-writer-7d.txt`, `prom-trades-rows-7d.txt`, `prom-redis-24h.txt`, `rt-events-dropped-7d.txt` | Writer/insert counters (7 d), trades row rate (6 h steps), Redis command rates (24 h), broadcast-lag drops by hop (7 d) | doc 04; PA-04-08, PA-04-10, PA-04-14, PA-04-17 |
| `05-workload/` | `README.md`, `queries.jsonl` | Evidence index and every PromQL/SQL with window and result (stream 05) | doc 05 |
| `05-workload/` | `hourly_frames_2026-10-26_to_10-29.csv`, `daily_trends_14d.csv`, `indexerd_pod_created.csv` | Hourly frames (W1), 14 d daily trends, 17 indexerd pod creation times | doc 05 (by directory) |
| `05-workload/` | `ch_part_log_newpart_72h.csv`, `ch_parts_by_table.csv`, `ch_query_log_72h.csv`, `ch_pvc_used_bytes.csv` | CH NewPart log 72 h, active parts by table, Select by user 72 h, PVC used bytes daily | doc 05 |
| `05-workload/` | `helius_azure.json` | helius_usage (plan, cycle 10-15..11-14, 130.0 M of 200 M) and azure_cost payloads | doc 05 (by directory) |
| `06-redis/` | `README.md`, `snap.sh`, `sumclients.py` | Evidence index; snapshot script (allowed verbs); client summariser | doc 06 |
| `06-redis/` | `s1.* s2.* s3.*: info, config, clients, clients.summary, cmdstats, memstats, dbsize, numpat, latency, channels, time` | Three read-only snapshots (17:59:38Z, 18:06:17Z, 18:11:36Z): INFO, CONFIG, CLIENT LIST, COMMANDSTATS, MEMORY STATS, DBSIZE, PUBSUB | doc 06; PA-06-01, PA-06-05, PA-06-12, PA-06-13, PA-06-17 |
| `06-redis/` | `s1.numsub.txt`, `s1.numsub_peruser_dist.txt`, `s1.streams.txt`, `s1.streams.time` | Pub/Sub subscriber counts; stream presence/length (botcmd, signals:frames, bots:facts absent) | doc 06 (by directory) |
| `06-redis/` | `keyfamilies.s1.txt`, `keyfamily_probe.s1.txt`, `memory_by_family.s1.txt`, `singles.s1.txt`, `botd_watching_sizes.s1.txt`, `scan.time` | 25.4% SCAN sample (111,712 keys, 58 families), per-family TYPE/TTL/MEMORY/ENCODING, scale-up, single big keys, botd:watching sizes | doc 06; PA-06-10 |
| `06-redis/` | `memusage_estimator_spread.txt`, `rates_s1_s3.txt`, `config_extra.txt` | MEMORY USAGE default vs SAMPLES 200 (4.4x), rates between s1 and s3 (718 s), extra CONFIG | doc 06; PA-06-01, PA-06-15 |
| `06-redis/` | `pod.txt`, `pvc.txt` | Redis pod and PVC usage (stale `temp-233998.rdb`) | doc 06; PA-06-12 |
| `07-stores/` | `ch-disks.txt`, `ch-disk-totals.txt`, `ch-df-data-volume.txt`, `ch-df-data-volume-2.txt`, `ch-volume-three-ways.txt`, `ch-parts-by-disk.txt`, `ch-parts-by-disk-table.txt`, `ch-tables-sizes.txt`, `ch-tables-defs-tsv.txt`, `ch-ops-tables.txt`, `ch-mvs.txt`, `ch-projections.txt`, `ch-dictionaries.txt` | ClickHouse capacity and schema: disks, df of the data volume, bytes by database/disk/table, table definitions, MVs, projections, dictionaries | doc 07; PA-07-01 |
| `07-stores/` | `ch-version-uptime.txt`, `ch-server-memory.txt`, `ch-cache-stats.txt`, `ch-metrics-now.txt`, `ch-replication.txt`, `ch-backups.txt`, `ch-log-comment-and-settings.txt`, `ch-profile-elements.txt`, `ch-user-profile-map.txt` | ClickHouse server state: version/uptime, memory cgroup, caches, replication/backups (none), profile and user map | doc 07; PA-07-01, PA-07-04, PA-07-12 |
| `07-stores/` | `ch-growth-newpart-bytes-per-day.txt`, `ch-wt-growth-24h-by-day.txt`, `ch-wt-modified-24h.txt`, `ch-wt-raw-tx-dups.txt`, `ch-trades-rows-24h.txt`, `ch-trades-rows-hourly.txt`, `ch-trades-frozen-partitions.txt`, `ch-trades-partition-summary.txt` | Growth and write evidence: new-part bytes per day, wallet_tracker burst, trades rows, frozen cold-tier partitions with duplicate keys | doc 07; PA-07-02, PA-07-07, PA-07-15 |
| `07-stores/` | `ch-partlog-24h.txt`, `ch-partlog-errors-24h.txt`, `ch-partlog-range.txt`, `ch-qlog-range.txt`, `ch-merge-write-amp-7d.txt`, `ch-merges-now.txt`, `ch-active-parts-per-partition.txt`, `ch-insert-profile-24h.txt`, `ch-insert-profile-7d.txt`, `ch-insert-failures-7d.txt`, `ch-events-delayed.txt` | Part-log, merge and insert profile: write amplification, active parts, insert failures, log retention range | doc 07; PA-07-13, PA-07-15, PA-07-24, PA-07-25 |
| `07-stores/` | `ch-mutations-now.txt`, `ch-mutations-summary.txt`, `ch-mutations-command-kinds.txt`, `ch-mutate-part-sources-24h.txt` | Mutations (ALTER UPDATE/DELETE) now and MutatePart sources, 24 h | doc 07; PA-07-14 |
| `07-stores/` | `ch-read-by-lane-24h.txt`, `ch-read-by-shape-24h.txt`, `ch-read-top-by-bytes-24h.txt`, `ch-read-top-by-bytes-7d.txt`, `ch-read-top-by-count-24h.txt`, `ch-read-total-7d-by-day.txt`, `ch-read-totals-by-user.txt`, `ch-azure-reads-24h.txt` | CH read volume by lane/shape/statement/user/day and blob-tier reads | doc 07; PA-07-09, PA-07-16 |
| `07-stores/` | `ch-concurrency-24h.txt`, `ch-toomany-by-hour-7d.txt`, `ch-select-errors-24h.txt`, `ch-constraint-violations-7d.txt`, `ch-syntax-err-max-threads-7d.txt` | Refusals and errors: concurrency, TOO_MANY_SIMULTANEOUS_QUERIES by hour, select errors, Code 452 source, holder-walk syntax errors | doc 07; PA-07-04, PA-07-10, PA-07-11, PA-07-15 |
| `07-stores/` | `ch-mcp-visibility-gap_2026-10-29T18-20Z.txt` | Proof that the MCP CH user cannot see wallet_tracker/wt/athprobe/scratch_* (PA-07-03) | doc 07; PA-07-03 |
| `07-stores/` | `pg-settings-version-ext_2026-10-29T18-08Z.txt`, `pg-activity-snapshot_2026-10-29T18-08Z.txt`, `pg-pool-metrics_2026-10-29T18-10Z.txt`, `pg-pgss-by-role_2026-10-29T18-09Z.txt` | Postgres settings/version/extensions, pg_stat_activity (own sessions only), pool gauges, pg_stat_statements by role since 14:54:14Z | doc 07; PA-07-05, PA-07-06, PA-07-22, PA-07-23 |
| `07-stores/` | `pg-table-sizes_2026-10-29T18-07Z.txt`, `pg-statio-hot-tables_2026-10-29T18-09Z.txt`, `pg-unused-indexes_2026-10-29T18-09Z.txt` | Postgres table sizes/bloat, hot tables by blocks read since restart, unused-index candidates (3 h window; not proof of disuse) | doc 07; PA-07-05, PA-07-17, PA-07-19, PA-07-20, PA-07-21 |
| `08-ws/` | `prom-2026-10-29.md` | Raw Prometheus results for the WS tier (7 d, instants 17:55-18:08Z) | doc 08 |
| `09-execution/` | `logs-excerpts.txt`, `prom-7d-2026-10-22_to_29.txt` | Redacted st-botd Loki excerpts (10-29) and 7 d Prometheus results | doc 09; PA-09-01 |
| `10-api/` | `st-api-route-inventory.csv` | All 348 st-api routes (group, method, path, handler, router.rs line, trait heuristic) | doc 10 |
| `10-api/` | `st-api-pool-timeout-log-extract-redacted.txt`, `st-api-pool-timeout-timeline.txt`, `st-api-slow-acquire-by-route.txt`, `st-api-slow-statements-1740Z.txt`, `pool-connection-seconds-by-statement.txt` | Pool-timeout incident: log extract, 10-min timeline, slow acquires by route, slow statements, connection-seconds by statement | doc 10; PA-10-01, PA-10-02 |
| `10-api/` | `prom-7d-route-cost.txt`, `prom-pool-and-misc.txt`, `ch-api-shapes-7d.txt` | 7 d route cost, pool gauge 60 s, helius lane and misc; CH shapes written by st-api | doc 10; PA-10-08, PA-10-09 |
| `10-api/` | `hpa.txt`, `pods.txt`, `svc-loadbalancers.txt`, `st-api-live-env.txt` | HPA, pods, LoadBalancer services, live st-api image/env | doc 10 |
| `11-multichain/` | `web-sources-2026-10-29.md` | Web evidence (extractor quotations) for Robinhood Chain facts, accessed 2026-10-29 | doc 11 |
| `12-failures/` | `failure-matrix.csv` | 102 FM rows with 22 columns (severity, likelihood, blast, detectability, score, rank, sources) | doc 12 |
| `13-accounting/` | `README.md`, `queries.md` | Index and every read-only query with value (W1) | doc 13 |
| `13-accounting/` | `ledger-trades.tsv`, `ledger-delivery.tsv`, `funnel-by-venue.tsv` | Trade-row ledger (frames -> CH), delivery ledger (publish -> ws -> browser, signals, facts), decode funnel per venue | doc 13; PA-13-03 |
| `14-alternatives/` | `model.md` | Working arithmetic for doc 14 (all [Modelled]) | doc 14 |

Also present: `evidence/findings-index.csv` (this stream). Raw 01-inventory exports hold names/references only; secret values were never written (doc 01 scope).

## 3. Deduplicated register: the same mechanism found by several streams (c)

"SAME" = one mechanism reported by two or more streams; cite the canonical ID. "RELATED" = shared cause, different layer or measure; do not merge. Severities are as each document states them (doc 12 `FM-*` rates by its own scale, see I-05).

| Group | Kind | Canonical | Members (severity) | Mechanism | Note |
|---|---|---|---|---|---|
| D01 | SAME | **PA-04-01** | PA-04-01 (P1), PA-07-11 (P2), FM-IX-14 (P1) | Holder-walk backfill candidate query is a SQL syntax error every 5 min (OFFSET 0SETTINGS) | Doc 04 P1, doc 07 P2, doc 12 P1: severity differs; doc 04 has the code lines @ d0dc05d9a and the Loki evidence. |
| D02 | SAME | **PA-04-02** | PA-04-02 (P1), PA-07-07 (P1), FM-PS-07 (P1) | 13 settled days of pulse.trades hold duplicate keys on frozen cold-tier partitions (SettledDaysHoldDuplicateKeys) | Same 13 days (07-31..08-13); doc 07 adds 65 of 464 frozen partitions with 2-14 parts. Repair is owner-run and not run. |
| D03 | SAME | **PA-06-02** | PA-06-02 (P1), FM-RM-02 (P0) | swap:idem claim fails open on any Redis error; noeviction makes SET NX an error at full | Doc 06 P1, doc 12 P0 (rank 8). |
| D04 | SAME | **PA-06-01** | PA-06-01 (P1), PA-05-05 (P2), FM-RM-01 (P0) | Redis approaching maxmemory (noeviction), registry mirror is 81.5% of memory | Growth and time-to-full differ between docs, see section 8 (I-02). |
| D05 | SAME | **PA-10-01** | PA-10-01 (P1), PA-07-06 (P1), PA-09-02 (P1), FM-PS-09 (P0), FM-PS-14 (P1), EX-13 (NR), FM-BX-13 (P1) | Postgres pool exhaustion: ~20 pooler server connections shared by auth, money routes, 577 bot tasks and the position-card recompute | Root trigger PA-10-01 (99,786-row reads), capacity arithmetic PA-07-06, botd side PA-09-02. Doc 07/09/10 P1, doc 12 FM-PS-09 P0. |
| D06 | SAME | **PA-07-02** | PA-07-02 (P1), PA-05-10 (P2), FM-PS-01 (P0), PA-01-07 (P2), FM-PS-13 (P1) | wallet_tracker backfill burst (wbf-import Jobs, wt_walker) grows the CH local disk ~150 GB/day | PA-01-07 is the ownership side (unmanaged pool/Jobs); PA-07-15 is the walker re-insert waste. |
| D07 | SAME | **PA-01-02** | PA-01-02 (P1), PA-07-12 (P2), FM-PS-06 (P1) | k8s/frankfurt/data/clickhouse.yaml on main (48 Gi/8 CPU/40e9) is not what runs (24 Gi/4 CPU/20e9); applying it strands CH | FM-PS-06 (CH OOM after deploy burst) cites PA-01-02 and PA-07-12. |
| D08 | SAME | **PA-07-01** | PA-07-01 (P1), PA-01-09 (P1), FM-PS-02 (P0), FM-RM-03 (P1) | No backup or replica for ClickHouse (and Redis, indexerd): single instances on single-node pools | PA-01-09 is the umbrella (CH, Redis, indexerd); PA-07-01 is the CH-specific evidence. |
| D09 | SAME | **PA-04-11** | PA-04-11 (P1), PA-07-08 (P1), FM-PS-08 (P1) | candles_1m disagrees with mint_daily on one closed day (RollupDriftFromMintDaily; 10-10, 0.7162 of mint_daily) | Doc 07 could not name the day (its Q8); doc 04 names 2026-10-10 (K1). Only prod instance; the other firing instances are staging. |
| D10 | SAME | **PA-03-04** | PA-03-04 (P1), PA-05-03 (P2), PA-04-17 (P3), FM-IX-01 (P0) | Indexer memory is the binding resource (14-20 GiB of 20 GiB, OOMKills) | Unit mix GB vs GiB, see I-07. |
| D11 | SAME | **PA-03-02** | PA-03-02 (P1), PA-02-09 (P2), FM-IX-06 (P1) | One receive task awaits a full lane queue and stalls every lane and the gRPC socket | Doc 14 PA-14-02 quantifies catch-up. |
| D12 | SAME | **PA-03-12** | PA-03-12 (P1), PA-03-11 (P1), FM-IX-12 (P1), FM-IX-11 (P1) | Deploy/knob-flip handover freeze: median 5.6 s, tail 19-269 s; CH_* schema knob forces aborted_schema (~4.5 min no writer) | PA-03-11 is the deploy tail, PA-03-12 the knob mechanism; PA-05-20 counts 17 pods in 72 h. |
| D13 | SAME | **PA-04-08** | PA-04-08 (P2), PA-13-06 (P2), FM-IX-13 (P2) | Pulse/room broadcast receivers lag (5.14 M events dropped in 7 d); each lag forces a global client resync | Doc 13 shows the drops are booked under event_type=other/room_stats without reducing produced. |
| D14 | SAME | **PA-08-02** | PA-08-02 (P1), PA-13-07 (P2), FM-WS-04 (P1) | Frame classes with no sequence/counter (bars, marks_patch, dev_tokens...): loss before the ws pod is undetectable | 35% of room frames are "unsequenced" (PA-05-13, PA-13-07). |
| D15 | SAME | **PA-09-12** | PA-09-12 (P2), PA-01-01 (P1), EX-18 (NR), FM-BX-18 (P1) | Manifest on main probes /startupz; running image 5a5c9f8a6 lacks it; live Deployment hand-patched; apply re-opens the 10-29 crash loop | PA-01-01 is the 103-commit/5-commit image-lag framing of the same skew. |
| D16 | SAME | **PA-09-04** | PA-09-04 (P1), EX-04 (NR), EX-08 (NR), FM-BX-04 (P1), FM-BX-08 (P0), PA-09-05 (P1) | Landed-but-unpersisted live trades: non-transactional record_buy/sell, no durable buy intent, no reconciler | PA-09-01 (alert text/counter mixes paper and live) is the detection half; doc 12 FM-BX-08 is P0 (rank 5). |
| D17 | SAME | **PA-09-03** | PA-09-03 (P1), EX-02 (NR), FM-BX-02 (P0), PA-09-15 (P2), EX-07 (NR) | Buy re-sign after blockhash expiry treats status-read errors as NotFound: possible double buy | Doc 09 P1, doc 12 P0 (rank 3). PA-09-15 is the same classifier on the exhausted-resign / rail-timeout branch. |
| D18 | SAME | **PA-09-10** | PA-09-10 (P2), PA-06-07 (P2), PA-13-10 (P1), EX-14 (NR), EX-01 (NR), FM-BX-14 (P2), FM-BX-01 (P2) | botcmd: ACK before trade completes, RAM seq fence, no age bound, best-effort publisher, no producer-side counter | Three streams, three halves: consumer (09), publisher/group start (06), accounting (13). |
| D19 | SAME | **PA-09-14** | PA-09-14 (P2), PA-06-06 (P2), EX-17 (NR), FM-BX-17 (P2) | bots:facts durable stream is built and off in prod; user side effects ride Pub/Sub only | Reported independently by docs 06 and 09. |
| D20 | SAME | **PA-13-02** | PA-13-02 (P1), PA-05-06 (P3) | Decode-funnel stage disagreement (-16%): writer_sent not counted for side-pool (6.03 M) and RPC pool-poll (3.91 M) rows | Doc 13 resolves doc 05 PA-05-06 as a metric bug, not a loss. |
| D21 | SAME | **PA-13-09** | PA-13-09 (P3), PA-05-14 (P3) | bot_events_publish_total is 2.02x botd_events_published_total (one event on two channels) | Resolved by doc 13. |
| D22 | SAME | **PA-03-18** | PA-03-18 (P3), PA-02-08 (P2), PA-13-15 (P2), FM-IN-05 (P2) | ingest_breaks stay open for 30-50 days (gap_queue, slot_missing_rows, phantom_finalized, expected_lost); heal does not close them | Doc 13 adds the structural +6.8% committed-over-expected offset. |
| D23 | SAME | **PA-08-11** | PA-08-11 (P2), PA-05-13 (P2), FM-WS-05 (P2) | WS egress ~60-115 KB/s per session, ~89-92% uncompressed pulse msgpack | Doc 05 says 78 KB/s over 21-35 connections. |
| D24 | SAME | **PA-02-05** | PA-02-05 (P1), PA-05-19 (P2), PA-10-07 (P2), FM-IN-09 (P1) | Helius RPC is 83% of cycle credits, ~7.9 days to exhaustion; st-api lane 5.89 M credits/7 d incl. 2.06 M getProgramAccounts | PA-12-03/04 add the cliff and recovery coupling. |
| D25 | SAME | **PA-06-09** | PA-06-09 (P2), PA-11-14 (P2), FM-RM-12 (P1) | Redis keys, channels and WS rooms carry no chain; EVM addresses alias across chains | Same finding from the Redis and the multichain stream. |
| D26 | SAME | **PA-08-13** | PA-08-13 (P2), PA-13-12 (P2), PA-08-14 (P3) | Browser leg unmeasured: p95 2.8 s browser tail, 4.8% sampled client_applied, canary covers 10 tokens | Doc 13 owns the accounting framing. |
| D27 | SAME | **PA-04-16** | PA-04-16 (P2), PA-07-16 (P2), FM-IX-15 (P2) | Interactive tape_page reads dominate CH read bytes (1.9 GiB/query avg in doc 04; 7.2 GB/call top statement in doc 07) | Different denominators, see I-06. |
| D28 | SAME | **PA-03-01** | PA-03-01 (P1), PA-14-01 (P1) | Lane 0 is a single-thread bottleneck (43% of updates, ceiling ~760/s) and nearly coincides with the CPU envelope | Units differ: updates/s (03) vs frames/s (14), see I-08. |
| D29 | SAME | **PA-03-15** | PA-03-15 (P2), PA-14-05 (P1), FM-IN-06 (P2) | Out-of-order live fills (1.2e-4; 3.8k on single-mint routes) and the multi-mint ordering constraint | Cause of single-mint misorder is Hypothesis. |
| D30 | SAME | **PA-07-03** | PA-07-03 (P2), FM-SO-11 (P2) | MCP ch_query user sees only pulse.*; wallet_tracker/wt/athprobe/scratch_* (23% of bytes) are invisible | Also stated in 00-README (18:15Z note). |
| D31 | SAME | **PA-07-25** | PA-07-25 (P3), PA-05-18 (P3) | No 30-day history: CH query/part logs keep 7 d; no PVC series beyond 14 d | Observability horizon limit, not a defect in the system. |
| D32 | RELATED | **PA-10-01** | PA-10-01 (P1), PA-07-17 (P2), PA-07-05 (P1), PA-10-18 (P3) | tracked_wallet_trades (14.5 GB, 19.8 M rows): runaway reads, unidentified 14 rows/s writer, cold-cache reads after restart, idle tracker-api | Do not collapse: one table, four different facts. |
| D33 | RELATED | **PA-07-13** | PA-04-13 (P2), PA-07-13 (P2), PA-05-08 (P2), PA-05-07 (P3), PA-07-24 (P3), PA-04-04 (P3) | trades write amplification and part counts: MV fan-out, merge/mutate volume, small-table part storms | Numbers differ by measure, see I-09. |
| D34 | RELATED | **PA-04-07** | PA-04-07 (P2), PA-07-04 (P2), PA-07-14 (P2), PA-10-09 (P2) | CH read/write lanes: background lane = 65% of read bytes; one user/profile; candle repair mutations 460-498 GB/day | Doc 17 background-jobs tail (memory: TRE-8437). |
| D35 | RELATED | **PA-04-03** | PA-04-03 (P2), PA-13-02 (P1), PA-07-09 (P2) | Side-pool trades: in mint_daily, not in candles_1m, bypass writer_sent; 35.2% of rollup reads fall back to raw scans | Explains why J9 floor of 90% can page a legitimate side-pool share. |
| D36 | RELATED | **PA-04-05** | PA-04-05 (P2), PA-13-04 (P2) | holder_state: 423 rows/s written for 1,865 reads/day (trust off); +7.5 M (+8.9%) more rows in CH than app counted | Cause of the +8.9% is the one unresolved wave-1 disagreement. |
| D37 | RELATED | **PA-03-19** | PA-03-19 (P3), PA-04-06 (P2), PA-08-07 (P2), PA-14-08 (P2) | Rooms: 2,000-room cap, 4,529 peak, 2,029 current, 14 resolutions each, 3.96 frames per fill, 430k evictions/7 d | Counts are different statistics (peak vs current). |
| D38 | RELATED | **PA-02-04** | PA-02-04 (P1), PA-03-14 (P2), FM-IN-04 (P1), FM-IX-10 (P2) | No insert-time or registry signature dedup on the live lane | Duplicates then surface in storage (D02). |
| D39 | RELATED | **PA-02-03** | PA-02-03 (P1), PA-12-06 (P2), FM-IN-12 (P1), FM-IN-14 (P1) | Processed-commitment phantoms reach cards/WS/bots; ClickHouse is gated by slot-status, whose stall behaviour is untraced | F-001 residual. |
| D40 | RELATED | **PA-02-01** | PA-02-01 (P1), PA-14-07 (P2), PA-04-09 (P2), FM-IN-01 (P1), FM-IN-11 (P1) | Restart/reconnect gaps repaired only by RPC healers into ClickHouse; registry/RAM state not repaid | ST_RESUME_FROM_SLOT=0 in prod. |
| D41 | RELATED | **PA-12-01** | PA-12-01 (P1), PA-06-02 (P1), PA-06-04 (P1), PA-06-07 (P2), PA-06-17 (P2), PA-10-05 (P2) | Guards that fail open when Redis errors (swap:idem, useq script, tombstone, botcmd, rate limiter) | Common cause: Redis full (D04). |
| D42 | RELATED | **PA-01-04** | PA-01-03 (P1), PA-01-04 (P1), PA-01-05 (P1), PA-06-13 (P3), PA-12-05 (P2), FM-RM-09 (P0), FM-SO-03 (P0), FM-SO-05 (P1), FM-SO-06 (P1) | Flat network, no NetworkPolicy, shared 89-key Secret, unauthenticated Redis, exposed admin LBs | Severity disagreement: PA-06-13 P3 vs FM-RM-09 P0. |
| D43 | RELATED | **PA-11-02** | PA-11-02 (P1), PA-11-03 (P1), PA-11-04 (P1), PA-06-09 (P2), PA-13-01 (P1), FM-RM-12 (P1) | No chain dimension in types, CH sort keys, PG schema, Redis, Prometheus labels | Layer-by-layer facts; one decision for doc 17. |
| D44 | RELATED | **PA-13-08** | PA-02-07 (P2), PA-03-20 (P3), PA-04-10 (P2), PA-13-01 (P1), PA-13-08 (P1), PA-13-17 (P3), PA-14-12 (P3) | Observability gaps: no per-channel counters, no per-mint metric, no identity across Redis, no provider-omission measure | Doc 13 Part 7 is the contract. |
| D45 | RELATED | **PA-01-12** | PA-01-12 (P3), PA-04-12 (P3), PA-06-16 (P3), PA-08-17 (P3), PA-10-19 (P3), PA-10-20 (P3), PA-11-17 (P3), PA-14-11 (P2) | Documentation drift (see section 7) | Theme group. |
| D46 | RELATED | **PA-09-01** | PA-09-01 (P2), PA-09-08 (P1), PA-10-15 (P3), PA-07-11 (P2), PA-12-02 (P1) | Alerts that are untruthful, noisy or missing on the money path | Detectability theme. |
| D47 | RELATED | **PA-05-02** | PA-03-05 (P1), PA-05-02 (P1), PA-03-16 (P2), FM-IX-02 (P1), FM-PS-03 (P1) | The 10-27 OOM flood: read-runtime task pile-up, 5,114 dropped trade rows, writer overflow = drop + frontier note | Window W3a. |
| D48 | RELATED | **PA-01-06** | PA-01-06 (P2), FM-SO-11 (P2) | Tempo OOM loop (4129 restarts / 43 d): OTLP exports go nowhere; doc 13 plans traces in Loki/CH |  |
| D49 | RELATED | **PA-06-10** | PA-04-10 (P2), PA-05-04 (P2), PA-06-10 (P2) | Redis input volume (1.7-2.5 TB/day, +40% on 10-26; HSET 3.3-5.2 k/s unattributed); botd:watching rewrite is ~53% of ingress | Doc 06 gives a candidate cause; doc 05 Q1 and doc 04 Q1 remain open. |
| D50 | RELATED | **PA-10-01** | PA-01-11 (P2), PA-05-15 (P1), PA-07-18 (P2), PA-10-02 (P1), PA-10-03 (P1), PA-10-04 (P2), PA-10-10 (P2), PA-10-14 (P3), PA-10-21 (P2) | Postgres pool: sizing, uncached auth reads, no handler timeout, tuner scan, per-row insert loops, health route, dropped analytics | Companions of D05. |
| D51 | RELATED | **PA-03-11** | PA-03-11 (P1), PA-05-12 (P3), PA-05-20 (P2), PA-09-06 (P1) | Pod restart/handover counts differ by stream and method (see I-11) | Counting method, not a defect. |

Counts: 31 SAME groups (one mechanism, several IDs) and 20 RELATED groups.

## 4. Severity roll-up (d)

P0 = money or data loss now; P1 = correctness or outage risk; P2 = capacity/latency; P3 = hygiene (CONVENTIONS section 5). Doc 09 `EX-nn` rows are unrated (NR). Rows below count each ID once, so a mechanism in a SAME group is counted once per ID (see section 3 for deduplication).

| Doc | Rows | P0 | P1 | P2 | P3 | NR | Note |
|---|---:|---:|---:|---:|---:|---:|---|
| 01 service inventory | 14 | 0 | 6 | 7 | 1 | 0 |  |
| 02 ingestion (Helius) | 12 | 0 | 5 | 5 | 2 | 0 |  |
| 03 indexer core | 21 | 0 | 7 | 9 | 5 | 0 | 00-README says 6 x P1, actual 7 |
| 04 indexer outputs | 17 | 0 | 3 | 9 | 5 | 0 |  |
| 05 workload baseline | 20 | 0 | 2 | 8 | 10 | 0 |  |
| 06 Redis | 17 | 0 | 4 | 8 | 5 | 0 |  |
| 07 ClickHouse + Postgres | 25 | 0 | 6 | 14 | 5 | 0 | 00-README says 5 x P1, actual 6 |
| 08 WS + frontend | 18 | 0 | 1 | 10 | 7 | 0 |  |
| 09 bots + execution | 35 | 0 | 7 | 9 | 1 | 18 | 17 PA + 18 EX (EX unrated) |
| 10 API + serving | 21 | 0 | 3 | 11 | 7 | 0 |  |
| 11 multichain / Robinhood | 18 | 0 | 8 | 8 | 2 | 0 |  |
| 12 failure matrix | 109 | 12 | 51 | 38 | 8 | 0 | 102 FM rows + 7 PA-12 rows |
| 13 event accounting | 19 | 0 | 5 | 9 | 5 | 0 |  |
| 14 indexer alternatives | 12 | 0 | 4 | 7 | 1 | 0 |  |
| **All** | **358** | **12** | **112** | **152** | **64** | **18** | PA-only: 238 rows: P0 0, P1 64, P2 117, P3 57 |

Doc 12 states P0 12, P1 48, P2 35, P3 7 for its 102 rows; recount of the CSV: P0 12, P1 48, P2 35, P3 7 (matches). No `PA-nn-nn` row in docs 01-14 is rated P0; the 12 P0 rows exist only in doc 12.

### 4.1 Every P0 (doc 12 `FM` rows; rank = doc 12 overall rank of 102, top-20 are ranks 1-20)

| ID | Rank | One line | Source findings |
|---|---:|---|---|
| FM-BX-02 | 3 | Buy double-execution after blockhash expiry (EX-02) | EX-02, PA-09-03, PA-09-15 |
| FM-BX-08 | 5 | Persist-after-land failure (EX-08) | EX-08, PA-09-01, PA-09-02, PA-09-04 |
| FM-BX-15 | 22 | Second replica double-runs every bot (EX-15) | EX-15, PA-09-07 |
| FM-IX-01 | 43 | Indexerd OOMKill (memory is the binding resource) | PA-03-04, PA-05-03, PA-04-17, memory: indexerd-oom-flood-2026-10-27, st-indexerd-memory-two-layer-fix |
| FM-PS-01 | 6 | ClickHouse disk full (wallet_tracker burst, 3 days to full) | PA-07-02, PA-01-07, PA-05-10, memory: ch-full-disk-deadlock-and-old-parts-lever, clickhouse-p20-disk-expand |
| FM-PS-02 | 30 | ClickHouse has no backup and no replica (node/disk loss) | PA-07-01, PA-01-09, PA-01-02, security-audit VND-004 |
| FM-PS-09 | 7 | Postgres pool exhaustion (176-254 client conns over 20 server conns) | PA-07-06, PA-10-01, PA-10-02, PA-10-03, PA-09-02, PA-05-15 |
| FM-RM-01 | 13 | Redis memory exhaustion (noeviction) with mirror as the only growth | PA-06-01, PA-06-03, memory: redis-registry-snapshot-full-deadlock, PA-05-05 |
| FM-RM-02 | 8 | swap:idem fails open on Redis error -> duplicate swap | PA-06-02, EX-01, I1 |
| FM-RM-09 | 2 | Redis unauthenticated in a flat network | PA-06-13, PA-01-04, security-audit 01 §8 items 1-2 |
| FM-SO-01 | 1 | Abusive request pattern at the edge (candles flood) and over-tight mitigation | memory: indexerd-oom-flood-2026-10-27, security-audit 17 CF-014/CF-015, PA-10-19 |
| FM-SO-03 | 4 | Secret leakage through a shared 89-key Secret and env inlining | PA-01-03, security-audit 01 §8 items 1,3,4, 17 AGT-001/002 |

### 4.2 Every P1 in documents 01-11, 13, 14 (`PA` rows)

| ID | Status | One line | Group |
|---|---|---|---|
| PA-01-01 | Open | Prod core runs 5a5c9f8a6, guarded services run b02340a44 (103 commits behind main)... | D15 |
| PA-01-02 | Open | data/clickhouse.yaml on main requests 48 Gi / 8 CPU / 40e9; live is 24 Gi / 4 CPU / 20e9 on E4ps_v6... | D07 |
| PA-01-03 | Open | One 89-key Secret (trenchers-secrets) envFrom-ed by st-ws-server, st-ai, alt-fleetd etc.; contains treasury seed... | D42 |
| PA-01-04 | Open | Zero NetworkPolicies and zero Ingress objects in all namespaces; staging, prod and obs share one flat network | D42 |
| PA-01-05 | Open | Grafana, GlitchTip, Chatwoot web, st-support-public are LoadBalancers with no loadBalancerSourceRanges... | D42 |
| PA-01-09 | Open | CH (593 GB), Redis (no AOF, no replica) and indexerd are single-instance with no backup/standby in the cluster... | D08 |
| PA-02-01 | Open | In prod ST_RESUME_FROM_SLOT=0; mid-life reconnects replay from_slot only if the boot got a handover/frontier anchor... | D40 |
| PA-02-02 | Open | Live and fallback provider are the same vendor and key; no second vendor; failover never exercised in prod... | – |
| PA-02-03 | Open | F-001 fixed for ClickHouse via gate; processed-commitment phantoms still reach cards, WS fan-out, bot signals... | D39 |
| PA-02-04 | Open | No insert-time dedup on live lane; registry has none; duplicates exist in storage... | D38 |
| PA-02-05 | Open | RPC is 83% of cycle credits; the estimated lane counter explains only ~60% of invoiced RPC... | D24 |
| PA-03-01 | Open | Lane 0 is a single-thread bottleneck: 43% of updates, 1.31 ms/update, ceiling ~760/s, 7-day peak 0.96 core... | D28 |
| PA-03-02 | Open | One receive task + send().await on a full lane stalls every lane and the socket... | D11 |
| PA-03-03 | Open (design) | A hot mint is pinned to one lane by hash; lane ceiling 0.8-1.3 ms/update; no per-mint isolation; neighbours... | – |
| PA-03-04 | Open | Memory is the binding resource: 14.6-19.9 GiB of 20 GiB, 5 OOMKills in 7d, live heap 9.1 GB vs 16.1 GB resident (1.77x) | D10 |
| PA-03-05 | Mitigated | Read runtime (1 worker) accumulated 46k-102k tasks on four pods before OOMKill... | D47 |
| PA-03-11 | Open | Planned-deploy freeze median 5.6 s but tail 19-269 s (6/24) and 7/24 with 78-163 slot gaps... | D12 D51 |
| PA-03-12 | Open | Any CH_* schema knob flip forces aborted_schema and a ~4.5 min no-writer window; ~30 such knobs live in the manifest | D12 |
| PA-04-01 | Verified, live | holder-backfill candidate query is syntactically invalid (OFFSET {offset}{} with a guard that starts SETTINGS... | D01 |
| PA-04-02 | Verified | SettledDaysHoldDuplicateKeys: 13 pulse.trades days (07-31..08-13), 58.5 % worst excess... | D02 |
| PA-04-11 | Verified, prior finding | Candles K1 still open: 10-10 candles_1m has 13,275,646 trades vs 18,537,460 in mint_daily (5.26 M missing... | D09 |
| PA-05-02 | Open | 5,114 trade rows dropped (counted) in the 10-27 OOM flood; restart-gap loss not measured here | D47 |
| PA-05-15 | Open | st-api latency/5xx started 17:10Z, before the stated 17:40Z; pool wait time not measurable | D50 |
| PA-06-01 | Open | Redis 85% of maxmemory, +0.34 GB/day, no sawtooth since 10-26, ~1.7 days to full; third full event in 18 days... | D04 |
| PA-06-02 | Open | swap:idem fails open on any Redis error, and noeviction turns SET NX into an error at full... | D03 D41 |
| PA-06-03 | Open | One instance mixes durable-money, security, coordination, bus... | – |
| PA-06-04 | Open | auth:revoked:{user} (session tombstone read by ws-server) lives only in volatile Redis with a 15-min RDB horizon and... | D41 |
| PA-07-01 | Open (since 09-05) | ClickHouse has no backup and no replica; 902 GiB incl. whole wallet_tracker, candles, rollups on one disk... | D08 |
| PA-07-02 | Open, new | wallet_tracker backfill burst: ~163 GB new parts on 10-29 vs ~2 GB/day before; PVC 445→600 GB in 24 h... | D06 |
| PA-07-05 | Open | Postgres restarted 2026-10-29 14:54:14Z; cold cache: 653 GiB read from storage in 3 h; tracked_wallet_trades... | D32 |
| PA-07-06 | Open | Pool arithmetic: 176 (254 at HPA max) client connections over 20 pooler server connections; acquire_timeout 5 s... | D05 |
| PA-07-07 | Open | 13 settled days of pulse.trades hold duplicate keys; 65 of 464 frozen partitions have 2–14 parts on Blob... | D02 |
| PA-07-08 | Open | candles_1m disagrees with mint_daily on 1 closed day (day unknown); trader_pnl_daily flickered to 0 | D09 |
| PA-08-02 | Open | Frame classes with no counter (marks_patch, dev_tokens, callout, terminal_trade... | D14 |
| PA-09-02 | Confirmed | One 20-connection Postgres pool serves 577 bot tasks (567 paper), dormancy sweep, resyncs and the live money path... | D05 |
| PA-09-03 | Confirmed (frequency Unknown) | Buy re-sign after blockhash expiry treats HTTP/429/parse error as NotFound and signs a new tx: possible double buy | D17 |
| PA-09-04 | Confirmed | record_buy/record_sell are non-transactional; landed-but-unpersisted live trades are RAM-only, not rehydrated... | D16 |
| PA-09-05 | Confirmed | No durable buy intent; bot_tx_attempts insert is spawned and unawaited, so a crash after submit leaves no record | D16 |
| PA-09-06 | Confirmed mechanism | Drain budget 35 s vs 30 s uninterruptible confirm window + fill read + persist; about 21 restarts per week | D51 |
| PA-09-07 | Confirmed | Single replica enforced only by the manifest: REPLICA_COUNT unset, ledger in_memory, heartbeat check warns | – |
| PA-09-08 | Confirmed | Manual trade DB-insert failure logs WARN only; PersistTradeFailed regex does not match; no counter | D46 |
| PA-10-01 | Verified (cause), open | Position-card recompute list_trades_by_user_mint returns up to 99,786 rows per (user, mint) on the shared pool... | D05 D32 |
| PA-10-02 | Verified | Every authenticated request makes two uncached PG reads (users, login_whitelist) before the handler... | D50 |
| PA-10-03 | Verified | No handler timeout; server statement_timeout 120 s, idle_in_transaction_session_timeout 0... | D50 |
| PA-11-01 | Open | "Robinhood integration" scope is undefined (chain vs brokerage tokens; read vs trade); build plan cannot be sized | – |
| PA-11-02 | Open | Main has no chain type: TokenMint(Pubkey)/WalletAddress(Pubkey) on the bus | D43 |
| PA-11-03 | Open | Rollups sort by mint without chain; on a second EVM chain candles_1m/mint_daily/holder_state would merge chains for... | D43 |
| PA-11-04 | Open | No Postgres table has a chain column; mint TEXT in 33 declarations; bot idempotency keyed on slot | D43 |
| PA-11-05 | Open | ft-1 idempotency key (block_number, log_index) omits tx_hash; canonical trade can be lost after a reorg | – |
| PA-11-06 | Open | ft-1 never retracts orphaned rows; removed:true ignored, block_hash dropped | – |
| PA-11-07 | Open | No EVM signer, tx builder, nonce manager or router integration exists; Privy EVM support unverified | – |
| PA-11-08 | Open | origin/robinhood is 11,004 commits behind main (317 ahead), merge base 2026-09-09... | – |
| PA-12-01 | Open | Redis-full is a single common cause of at least four independent guard failures (swap:idem fail-open... | D41 |
| PA-12-02 | Open | Detectability is lowest where consequences are highest: 9 of the top 20 rows have detectability <= 0.3... | D46 |
| PA-12-03 | Open | Four capacity cliffs fall inside one fortnight: Redis full in about 1.7 days, ClickHouse disk in about 3 days... | – |
| PA-13-01 | Open | No event identity crosses the Redis boundary (no slot, signature or chain in pulse/room frames or in any Prometheus... | D43 D44 |
| PA-13-02 | Open | 15.3% of pulse.trades (9.42 M of 61.5 M rows in W1) bypasses writer_sent: side-pool early return... | D20 D35 |
| PA-13-08 | Open | No per-channel publish counter and no subscriber count from PUBLISH replies; Pub/Sub has no replay... | D44 |
| PA-13-10 | Open | No producer-side counter for botcmd commands; issued vs applied (6,205 applied in W1) cannot be computed... | D18 |
| PA-13-19 | Proposed | Adopt the contract in Part 7 (5 counters per stage, closed reasons, chain/adapter/lane labels, (chain, stream... | – |
| PA-14-01 | Open [Modelled] | Lane 0 bound (1,556 frames/s) and process CPU envelope (1,217-1,750 frames/s) nearly coincide... | D28 |
| PA-14-02 | Open [Modelled] | Catch-up after a 269 s freeze is 105 s lane-bound, 40 s balanced, 90-150 s CPU-bound; the freeze itself... | – |
| PA-14-03 | Open [Modelled] | A 3x burst of the peak hour overloads lane 0 (133%) and the CPU (8.3-11.9 cores); a 3x burst of the mean does not... | – |
| PA-14-05 | Open | Multi-mint ordering: only decomposition keeps per-mint order, and it requires a parse stage independent of registry... | D29 |

### 4.3 Every P1 in doc 12 (`FM` rows; the 3 P1 rows `PA-12-01..03` are listed in 4.2)

| ID | One line | Source findings |
|---|---|---|
| FM-BX-04 | Restart with RAM state and in-flight trade (EX-04) | EX-04, PA-09-05, PA-09-06 |
| FM-BX-07 | Timeout / ambiguous outcome (EX-07) | EX-07, PA-09-15 |
| FM-BX-10 | Insufficient fee funds on sell | EX-10, PA-09-11 |
| FM-BX-11 | RPC/provider outage during execution (EX-11) | EX-11 |
| FM-BX-12 | Privy signer outage (EX-12) | EX-12 |
| FM-BX-13 | Pool starvation by paper load (EX-13) | EX-13, PA-09-02 |
| FM-BX-16 | Manual trade persist loss (EX-16) | EX-16, PA-09-08 |
| FM-BX-18 | Probe/manifest skew -> botd crash loop (EX-18) | EX-18, PA-09-12, memory: botd-startup-probe-crashloop |
| FM-BX-20 | Cross-chain transaction state mismatch | PA-11-04, PA-11-07 |
| FM-IN-01 | Mid-life stream reconnect rejoins at live edge (no replay) | PA-02-01, F-012, F-043, F-053, F-061 |
| FM-IN-02 | Silent stall | PA-02-12, F-061, F-062, F-065 |
| FM-IN-04 | Duplicate events (replay overlap, healer + live double delivery) | PA-02-04, PA-02-06, PA-04-02, PA-07-07, PA-03-14, F-039 |
| FM-IN-08 | Venue program upgrade / IDL or schema change | F-018, F-022, F-066, memory: venue-upgrade-early-signals, pump-idl-rss-feed |
| FM-IN-09 | Provider rate limit / credit exhaustion | PA-02-05, PA-05-19, PA-10-07, EX-11 |
| FM-IN-10 | Partial provider failure | PA-02-02, F-010 |
| FM-IN-11 | Gap during failover / region switch | PA-02-01, PA-02-02, PA-02-06 |
| FM-IN-12 | Processed-commitment phantoms reach live consumers | PA-02-03, F-001, F-002, F-003, F-006 |
| FM-IN-13 | EVM reorg / finality change loses or duplicates logs | PA-11-05, PA-11-06, PA-11-11, PA-11-10 |
| FM-IN-14 | Slot-status feed loss stalls or mis-gates ClickHouse rows | PA-02-03, PA-02-02, F-001 |
| FM-IX-02 | Read-runtime task accumulation (46k-102k tasks before OOM) | PA-03-05, memory: indexerd-oom-flood-2026-10-27 |
| FM-IX-04 | Lane 0 CPU starvation (single-thread ceiling) | PA-03-01, F-021, F-022 |
| FM-IX-06 | Hot-token burst / HOL blocking stalls the gRPC read | PA-03-02, PA-03-03, PA-02-09, F-025 |
| FM-IX-08 | Poison event repeatedly crashes processing | PA-03 §2 (laser.rs:5120-5140), PA-02 §3 |
| FM-IX-09 | Partial state update / inconsistent derived data | PA-03-16, PA-04-03, PA-04-09, PA-04-11, PA-07-08 |
| FM-IX-11 | Shutdown during in-flight work (deploy discard) | PA-03-11, PA-03-13, F-011, F-043, F-055 |
| FM-IX-12 | CH_* schema knob flip forces a 4-5 min no-writer window | PA-03-12, memory: indexerd-knob-flip-handover-gap |
| FM-IX-14 | Holder-walk backfill silently never runs (SQL syntax error) | PA-04-01, PA-07-11 |
| FM-PS-03 | Writer stall / delayed writes / restart recovery | PA-04-09, PA-04-10, PA-05-02 |
| FM-PS-06 | ClickHouse OOM after deploy burst | PA-07-12, PA-01-02, memory: ch-oom-deploy-burst-2026-10-16 |
| FM-PS-07 | Duplicate keys on frozen cold-tier partitions; inflated additive MVs | PA-04-02, PA-07-07 |
| FM-PS-08 | Rollup/aggregate drift (candles_1m vs mint_daily; counters) | PA-04-03, PA-04-11, PA-07-08, PA-07-09, memory: counters-exact-build |
| FM-PS-10 | Postgres restart with cold cache | PA-07-05, PA-07-21, PA-07-17 |
| FM-PS-13 | Unmanaged tenant jobs write into prod stores (wbf-import, wt_walker) | PA-01-07, PA-07-15, PA-07-02 |
| FM-PS-14 | st-api position-card recompute and tuner scan saturate the pool | PA-10-01, PA-10-04 |
| FM-PS-15 | No handler timeout; 120 s statement_timeout; 276 permits vs 18 conns | PA-10-03, security-audit DOS-005/DOS-015 |
| FM-RM-03 | Redis pod restart | PA-06-03, PA-06-12, PA-01-09 |
| FM-RM-04 | Revoked-session tombstone lives only in volatile Redis | PA-06-04, PA-08 §1.1 |
| FM-RM-05 | Pub/Sub message loss for non-sequenced consumers | PA-06-06, PA-06-07, PA-08-02, PA-09-14 |
| FM-RM-07 | Slow consumer / output-buffer blow-up / unbounded pubsub backlog | PA-06-08, PA-06-14, memory: st-api-oom-redis-pubsub-leak, st-ws-server-oom-pubsub-backlog |
| FM-RM-12 | Cross-chain namespace collision in Redis keys, channels and hashes | PA-06-09, PA-11-14, PA-11-02 |
| FM-SO-04 | Over-privileged identities (CI cluster-admin, operator agents) | PA-01-13, security-audit 01 §8 items 3, 17 AGT-001/002/004 |
| FM-SO-05 | Publicly exposed admin surfaces without source ranges | PA-01-05, security-audit 01 §8 item 5 |
| FM-SO-06 | No network isolation (no NetworkPolicies, staging beside prod) | PA-01-04, F-013, F-014 |
| FM-SO-08 | Deployment-induced downtime across services | PA-03-11, PA-09-12, PA-01-01, PA-01-02 |
| FM-SO-09 | Alert gaps and misleading alerts | PA-09-01, PA-09-08, PA-07-11, PA-10-15, PA-08-05, PA-01-06, PA-07-23 |
| FM-SO-12 | Vendor and business-continuity cliff (Azure credit, single region/vendor) | security-audit 17 VND-001/VND-004/VND-008, memory: azure-startup-credits-balance |
| FM-SO-14 | Supabase Data API / anon exposure unknown | security-audit 01 §8 item 7, memory: supabase-rls-anon-exposure |
| FM-WS-04 | Lost frames on classes with no counter; useq gap accepted | PA-08-02 |

Doc 09 `EX-01..18` carry no severity; their `FM-BX-nn` twins in doc 12 are P0: FM-BX-02, FM-BX-08, FM-BX-15; P1: FM-BX-04, FM-BX-07, FM-BX-10, FM-BX-11, FM-BX-12, FM-BX-13, FM-BX-16, FM-BX-18, FM-BX-20 (listed in 4.1 / 4.3); the remaining twins are P2/P3.

## 5. Measurements not available: consolidated (e)

Merged from the "Measurements not available" section of docs 01, 02, 03, 04, 06, 07, 08, 09, 10, 11, 12, 13, 14 (doc 05 has none; its gaps are inside findings PA-05-16..18 and Unresolved questions). `MA-nn` IDs are new index handles, not findings.

| ID | Quantity | Why unavailable | Safe collection method | Docs that want it |
|---|---|---|---|---|
| MA-01 | Redis per-channel publish rate/bytes, subscriber counts, HSET source, HLEN, CLIENT LIST (bounded), XINFO of botcmd/signals:frames/bots:facts | No per-channel counters; `kubectl exec redis-cli` refused by the permission classifier for streams 01/04/09/10 (stream 06 ran allowed verbs); HLEN/SUBSCRIBE not in allow-list | Operator-run allowed verbs (INFO, CLIENT LIST, XINFO, MEMORY USAGE ... SAMPLES); allow HLEN; add per-channel counter; `CLIENT SETNAME` per service | 01 04 06 09 10 13 |
| MA-02 | Redis memory per key family and bytes/card | Default MEMORY USAGE under-reports 4.4x (PA-06-15) | `MEMORY USAGE key SAMPLES 200` or 1000; card-count gauge from Prometheus | 06 (PA-06-15) |
| MA-03 | Redis RDB load time at restart; stall distribution < 10 ms; latency monitor off | Restart not allowed; `CONFIG SET` is a write | Staging redis-0 restart timing as proxy; `redis_commands_latencies_usec_bucket` percentiles from Prometheus | 06 |
| MA-04 | Origin of the 27.3 MB pub/sub output buffer and the 3,275-5,200 HSET/s | Exporter keeps only the max; no keyspace attribution | Correlate 30 s samples with the 10-28 deploy; short-lived subscriber pod with approval | 04 05 06 |
| MA-05 | PgBouncer SHOW POOLS/STATS (waiting clients, max wait, server pool size) | Not exposed to audit role | Owner reads Supabase dashboard / pooler-admin role at next burst | 07 |
| MA-06 | Per-session and per-statement state for role `postgres`; idle-in-transaction holders | `ops_mcp_readonly` not in `pg_read_all_stats` (PA-07-23) | Grant `pg_read_all_stats` (owner action) or Supabase `query_logs` filtered on duration | 07 10 12 |
| MA-07 | Cause of Postgres restart 2026-10-29 14:54:14Z; Supabase CPU/IO during 17:10-17:50Z | Outside allowed tools; Supabase metrics not scraped | Supabase project logs/events; `get_advisors`/metrics export | 07 10 12 |
| MA-08 | Per-route PG pool wait; statement start time; which (user, mint) pairs read ~100 k rows | sqlx exposes gauges only; bounded GROUP BY on `tracked_wallet_trades` timed out at 30 s | Acquire-time histogram with route label; `started_at` span attribute; per-user-filtered query on the user_mint index; interim: count `sqlx::pool::acquire` WARNs by `http.route` | 09 10 |
| MA-09 | Pool idle==0 duration per pod; `st_db_pool_connections` 17:40-17:55Z | Not pulled (range tool limits) | Prom `min_over_time` at 1-minute steps (repeat in 1 h calls) | 07 12 |
| MA-10 | Provider-side received vs decoded vs dropped; provider omissions; provider buffer/slow-consumer cutoff | No truth source in the system; no safe load test in prod | RPC `getBlock` on a 1-in-20,000 slot sample vs `slot_expected.expected_txs` (needs RPC budget approval); ask Helius / staging load test | 02 13 |
| MA-11 | Streams B/T filters and bytes; wallet-tracker and labd feed paths; `blockmeta_frames_total` 4.67/s vs ~2.5 slots/s; transfer event identity | Not traced; doc 13 explains the frame/update arithmetic [Inferred] | Read `holder_stream.rs`, `transfers_live.rs`, `observe_blockmeta_at_socket` (`laser.rs:2980`); per-venue bytes metric | 02 13 |
| MA-12 | RPC credits by caller/route; ~40% of invoiced RPC not in the estimated counter | Counters have {method, lane} only | Route/request-class label via task-local in `MeteredHttpSender`; interim Tempo filtered by `rpc.method` (Tempo is down, PA-01-06) | 02 10 |
| MA-13 | Per-mint event rate; hot-token event; per-lane hot-key metric | No metric; no event in window | CH `GROUP BY mint, slot-bucket` on `pulse.trades` (E3); 5-minute Loki sample of `ingest health`; per-mint counter in a staging build | 03 12 14 |
| MA-14 | Handler-only allocation split; bytes per card/ring/room; marginal CPU per frame above 872 frames/s; per-fill CPU of rooms and derived structures | `st_heap_*` and CPU are process-wide; prod never exceeded 872 frames/s | Heap profile on staging under the 25% tee (E4/E5); ft-1 replay (E1); `pipeline_bench.rs` with approved window | 03 04 14 |
| MA-15 | Boot decomposition (227 s), standby shadow state before 10-29 12:00Z cutover, event-loop lag, malloc_trim duration, per-lane saturation at 1-min | Not logged / log search drowned / 6 h steps | Loki filter `shadow standby/cutover: offered/schema pending` on pod 692q4 11:56-12:00Z; `took_ms` lines `st_indexer::alloc`; rerun lag series at 60 s over 10-27 11:00-14:00Z; add skew gauge (code change, doc 17) | 03 14 |
| MA-16 | Writer behaviour with ClickHouse stalled or the channel near full | Never occurred (fill <= 3.8%) | Staging or `pipeline_bench`, separately approved | 04 |
| MA-17 | Card dedup effectiveness (F-039); fold determinism (E9); tee sample on ft-1 sink | Prior unmeasured; never tested | CH compare per mint vs card counters; E9 replay; check ft-1 sink sampling | 03 14 |
| MA-18 | Which day candles_1m drifts and the sign; per-day side-pool share; whether the 07-31..08-13 duplicate days were partly repaired | Gauge only; one hour sampled | J9 per-day log at next pass; bounded per-day `countIf(ohlc_side_pool=1)`; per-day `count()` vs `uniqExact` (one hour each). Doc 04 names day 2026-10-10 for the prod instance (D09) | 04 07 |
| MA-19 | Live-only `PersistTradeFailed` over 7 d; landed-but-unpersisted trades; NotFound causes; rail error class | Loki 7 d regex timed out; no reconciler; no cause metric | Per-6 h Loki windows with `!~ "paper-"`; read-only join `bot_tx_attempts` vs `bot_trades` by day (aggregates only); count `signature_status_searched ... treating as NotFound` warns | 04 09 12 |
| MA-20 | Bot metrics (`bot_events_publish_total`, `botd_events_dropped_total`, `botd_fee_gate_total`, `wallet_ledger_resync_drift_lamports`); whether `RedisWalletLedger` is active | Prom reads refused late in doc 09 session; backend choice not traced | `prom_query sum by (channel,outcome)(increase(...[7d]))`; read `bot_engine.rs:5037` | 06 09 |
| MA-21 | ClickHouse totals for all databases; `parts_to_delay_insert`/`parts_to_throw_insert`; refused-query kinds; walker backlog and end of growth | MCP role blind to 23% of bytes; refusals have empty `tables`; not queried | In-pod `clickhouse-client` SELECT on `system.parts`; `system.merge_tree_settings`; `wallet_tracker.watermarks` + walker logs (owner) | 07 12 |
| MA-22 | Disk IOPS/throughput and NIC saturation for chpoole4 and dataarm8; node-level 30-day trends | Only busy-time available; no PVC series at -30/-44 d; CH logs retained 7 d | Azure Monitor via `infra_storage`; `ops.*` hourly tables | 05 07 12 |
| MA-23 | Postgres bloat (`pgstattuple`), CPU/IO under burst | Extension not installed; install forbidden | Standard `pg_stats` bloat estimate or owner installs `pgstattuple_approx` | 07 |
| MA-24 | Why PumpSwap loses ~18.7 M fills; 21% parsed->registry drop content; `holder_state` +7.5 M rows; pulse-frame identity | No reason labels; no committed counter by lane; `produced` has no fill identity | Sample 1-in-10,000 parses in a future build; `chain_catchup`/RPC replay of 50 known slots; `part_log` per hour vs `insert_rows_sum` around leader changes; read `redis_bridge.rs` produce sites | 05 13 |
| MA-25 | Browser-side latency split, applied count, render count, `VITE_WS_*` prod values, cause of `server_reaped`, who fired `PulseLossForceRefreshStorm` | Sampled 4.8%; not collected; env not readable | Split `rt_client_latency_seconds` by delivery class/network; `vercel env ls` by owner; `ws_pong_age_seconds`, Loki "reaped dead WS client"; `alerts_get` history | 08 13 |
| MA-26 | Reconnect-storm shape at scale; poison-event behaviour; lock contention; provider failover timing | Prod has ~26 `/ws` sessions; no incident; failover never fired | Staging load test / fault-proxy drill / tokio-console on staging (lab cluster, not shared staging, PA-12-05) | 08 12 |
| MA-27 | Cloudflare edge rules, WAF events, rate limits | Not in repo; zone token not used | GET-only Cloudflare rulesets/GraphQL by the owner token | 10 12 |
| MA-28 | Timing of the 4 st-api OOMKills; per-conversation AI claim failures; `MIGRATION_DATABASE_URL` set in prod | `last_terminated_timestamp` not exported; `logs_query` client error; secret value not read | Prom `kube_pod_container_status_restarts_total` per pod in 1 h steps; `kubectl logs deploy/st-ai --since=24h / grep`; `secrets_list` names only | 10 |
| MA-29 | Robinhood chain: prod rows with chain != solana, current block/tx/log rates and venue mix, reorg/parent-hash breaks, provider limits (getLogs range, CU, WSS), Privy EVM support and latency, sequencer feed content | No Robinhood production data; provider docs 404 | `SELECT chain, count() FROM pulse.token_card GROUP BY chain`; public-RPC 200-block sample; `newHeads` 7 d capture; owner dashboards; Privy sandbox | 11 |
| MA-30 | Backups that exist (CH/Redis/PG, PITR), autoscaler state per pool, Vercel vs CF Pages serving, post-incident baseline CPU/memory | Owner-held consoles; all `top` is >= 17:50Z | Azure Backup/blob/Supabase dashboard; `az aks nodepool show`; re-measure after incident | 01 12 |
| MA-31 | Alert-to-human acknowledgement time; Azure cost by node pool; Slot-status gate release rule when feed stalls | No history; cost API has no pool breakdown and cached 00:18Z; `confirmed_gate.rs` not traced | `alerts_get` history; reconcile run-rate ($4.4k vs $3.8k); source read + staging block test | 05 12 |
| MA-32 | Experiments E1-E10 inputs for doc 14 (marginal CPU, per-mint rate, bytes/card, active set by horizon, boot decomposition, room cost, determinism) | Never run; doc 14 ran nothing | See doc 14 section 10; E3/E6 are CH SELECTs, the rest need staging | 14 |

Open measurement handles: 32.

## 6. Unresolved questions: consolidated (f)

### 6.1 Technical questions, with the evidence that would settle each (f.i)

`UQ-nn` merges the per-document lists (docs 01-14); duplicates across documents are folded. `MA-nn` refers to section 5.

| ID | Doc | Question | Evidence that settles it |
|---|---|---|---|
| UQ-01 | 01 | Is the 103-commit lag of mcpd/labd/tracker/alt-fleetd deliberate (inputs unchanged) or a skipped step? (PA-01-01) | Compare per-image build inputs; CI run history for guarded services |
| UQ-02 | 01 | Does anything outside Cloudflare verify origin identity (Authenticated Origin Pulls / secret header)? Is `venue-idl-watch` applied by CI or by hand? | Cloudflare ruleset read (GET); CI workflow trace |
| UQ-03 | 02 | Does a mid-life reconnect after a non-anchored boot happen in prod and what did it lose? (PA-02-01) | Join `resume_subscribes` (10-23, 10-28) with `restart_gap`/`gap_queue` rows for those slots |
| UQ-04 | 02 | Is the vendor replay horizon 24 h or 48 h on our plan? (PA-02-06) | Helius account/plan statement; staging probe |
| UQ-05 | 02 | Extent of `live_retract.rs` for cards/signals on abandoned slots (PA-02-03); is `WT_LIVE_FILLS` set anywhere? | Code trace; live env list (no `WT_` entry seen) |
| UQ-06 | 03 | Why did the 10-29 12:00Z deploy have no shadowing standby although `ST_STANDBY_SHADOW=1`? (PA-03-11) | Loki filter on pod 692q4 11:56-12:00Z (MA-15) |
| UQ-07 | 03 | What produces the ~70% of slow handler calls that overlap no known sweep? (PA-03-07; also doc 14 Q6) | Stall probe with per-callsite timing; allocator vs DashMap contention test on staging |
| UQ-08 | 03 | Why are single-mint out-of-order fills non-zero (3.8k/7 d)? (PA-03-15) | Per-lane ordering trace on a tee replay |
| UQ-09 | 03 | Other `ST_*`/`CARD_*`/`REGISTRY_*` overrides inside `trenchers-secrets`; cards on a pinned column; non-curve cards missing snapshot window (F-151) | `secrets_list` key names; column-size log line; replay test |
| UQ-10 | 04 | Who writes hashes at 3.3-5.2 k/s on Redis (snapshot dirty cards, ledger, botd:watching)? (PA-04-10, PA-05 Q6, PA-06-10) | Per-key traffic counter or short botd pause on staging (MA-04) |
| UQ-11 | 04 | Is the candles_1m/mint_daily gap exactly side-pool trades, and is `candle_backfill` finite? Was `cohort_rederive` completed or aborted? (PA-04-03, PA-04-07) | Per-day pool counts; progress marker; job log |
| UQ-12 | 04 | Do the five small tables bypass TRE-4218 batching? Which broadcast receiver lags and what is its slack? (PA-04-04, PA-04-08) | `clickhouse.rs:1011-1044` read; queue-depth telemetry |
| UQ-13 | 04 | What reads `holder_state` under `HOLDER_DURABLE_TRUST=off`? Why does `holder_state` hold +7.5 M (+8.9%) more rows than the app counted from 10-27 00:00Z? (PA-04-05, PA-13-04) | `query_log` by lane; `part_log` hourly vs `insert_rows_sum` around leader changes |
| UQ-14 | 05 | Why did Redis input rise ~40% on 10-26? Which of 87-91% of ws events are avoidable? Why did st-api (14) and wallet-tracker (12) restart more than indexerd? (PA-05-04, PA-08-10, PA-05-12) | `kube_pod_created` + main commits since 10-25; per-job rt_events hop counts at daily steps |
| UQ-15 | 05 | How much of the +144 GB/24 h is temporary (`*_relayout_next`, `*_prev*`)? (PA-05-10) | Sum `system.parts` bytes for those tables |
| UQ-16 | 06 | Is the swap that gets `Verdict::Execute` on a Redis error protected by a Postgres intent uniqueness constraint? Has `claim` ever failed open in prod? (PA-06-02) | Constraint read; counter on the claim error branch; Loki "swap idempotency: claim failed" 10-29 11:13-11:21Z |
| UQ-17 | 06 | Does registry-mirror growth continue past ~4.6 KB/card? Who publishes `grpc:new_tokens`? Does any st-api consumer drain a hot channel through a slow DB call? | `SAMPLES 1000` + card-count gauge; code search; consumer loop read |
| UQ-18 | 07 | Is the `wallet_tracker` burst bounded? Why does the walker discard ~4x what it writes (473.7 vs 122.7 GB)? (PA-07-02, PA-07-15) | Walker progress (owner); `raw_tx` ReplacingMergeTree vs re-insertion of overlapping ranges |
| UQ-19 | 07 | Which process writes 14 rows/s to `tracked_wallet_trades` with `TRACKED_TRADE_DB_WRITES=0`? (PA-07-17) | `pg_stat_activity` from a privileged role; statement logs |
| UQ-20 | 07 | Was the 14:54Z Postgres restart planned (compute change)? Is pooler server pool size 20 tier-fixed or tunable? Does `st-botd` have a ClickHouse client? What pool does `st-ai` (asyncpg) set? | Supabase events/dashboard; dependency tree; st-ai config |
| UQ-21 | 08 | Was the 17:50Z `PulseLossForceRefreshStorm` the production rule, the staging copy or a cleared window? What are the 6,087 reaped sessions/week? Does the prod bundle enable the close-code reconnect policy? (PA-08-04/06/08) | `ALERTS{alertname}` with namespace 17:40-18:10Z; `ws_pong_age_seconds`; built-bundle env |
| UQ-22 | 08 | Do `/snapshot`, `/candles`, `/holders` return room `seq`/`bar_seq`/`holder_seq` high-water marks and does the FE use them? How many of 10,558 structural evictions came from one wedged client? CPU profile of the room task at 10x sessions? | Route handler read; per-session eviction labels; staging load test |
| UQ-23 | 09 | How many live trades in 30 d landed without a `bot_trades` row? (PA-09-04) | Read-only join `bot_tx_attempts` vs `bot_trades` (MA-19) |
| UQ-24 | 09 | Is `ST_TRADE_SUBMIT_BOUNDARY`/`ST_CLIENT_SIGNING` on in prod? Which pods publish `swap:idem` without a key; does the FE always send one? | st-api env read; call-site trace |
| UQ-25 | 09 | Does `948eb4369` reach the live Deployment on next deploy, with `failureThreshold` 120? Does TRE-8173 clear committed-pending reservations? What does Helius exhaustion do to the confirm-read path? Is paper persist failure feeding the 10-24 dormancy/points anomalies? (PA-09-12/17) | Dry-run manifest diff; ledger resync trace; mock-RPC sim; trace of botd-scaling 03c formula |
| UQ-26 | 10 | Why does one (user, mint) pair hold ~100 k tracked trades and is the table retained forever? Were the 17:13/17:19/17:48 bursts a viral mint or a periodic job? Did Supabase compute saturate? (PA-10-01) | `wallets:*` event volume per minute; Supabase metrics; retention policy |
| UQ-27 | 10 | Why do `getProgramAccounts` lookups reach 206 k/week from the API lane when swaps are ~1,000/week? Why does the `wt_token_identity` RowBinary body truncate for 21% of INSERTs? Is `st_ai_ro` missing or password-rotated? (PA-10-07/08/06) | Per-caller Tempo/credit labels; CH `AUTHENTICATION_FAILED` source; writer body-size trace |
| UQ-28 | 10 | What does `MCP_LIVE_APPROVALS=off` do to per-action approval for fund/withdraw? Are sniper/copytrade safe at N replicas? (PA-10-11/17) | MCP approval code trace; spend-limit locality trace |
| UQ-29 | 11 | Does the Robinhood sequencer re-order after publishing to the feed? Do Alchemy/public RPC expose `safe`/`finalized` correctly? Does the feed carry logs/receipts? Are `getLogs` caps tighter than the batch size? How are stock tokens represented? Is Pons still dominant? | Provider docs/owner dashboards, 7 d `newHeads` capture, public-RPC sample (MA-29) |
| UQ-30 | 12 | Which detectability scores are too generous (lowering FM-IX-01 from 0.8 to 0.5 enters the top 10)? Is the CH writer ever backpressured into the receive path?  | Alert owners; code trace of writer overflow (PA-03-16); security-audit status |
| UQ-31 | 13 | Is the 3.9 M "committed over expected" all pool-poll? Does anything consume `signals:frames` for completeness besides labd? What does the relay do when `bar_seq` skips? Which counters do st-api/st-ws-server expose at what interval? | L6 split; consumer grep; ServiceMonitor read |
| UQ-32 | 14 | Is marginal CPU per frame near 1.2 ms or 5.75 ms? How many cards are read vs merely pinned by the 7-day column? Which parse-arm registry reads can move behind an interface? Is the fold replay-deterministic? What dominates the 227 s boot? | E1, E6, code trace (doc 14 5.1), E9, E10 |

### 6.2 Product and ownership questions only Anand or product can answer (f.ii)

Doc 11 Part C is reproduced in full (15 questions); others come from the "Unresolved questions" of docs 01, 07, 10, 12.

| ID | Source | Question | Who / related finding |
|---|---|---|---|
| PQ-01 | 11 C1 | Scope of "Robinhood": Robinhood Chain (id 4663) only, or also stock tokens, brokerage, Robinhood Wallet? Trade stock tokens or only display? | Anand/product (PA-11-01) |
| PQ-02 | 11 C2 | Read-only (Pulse, token pages, holders, wallet tracking) or trading from our wallets on day one? Custodial Privy server wallets, autonomous bots, or user-signed? | Anand/product (PA-11-07) |
| PQ-03 | 11 C3 | Venues in scope: Pons only, + Uniswap v3/v4, or all launchpads (Noxa, Bags, Flap, Clanker, Doppler, Trench, Bow)? Onboarded by config at what service level? | Anand/product (PA-11-13) |
| PQ-04 | 11 C4 | Quote assets (ETH/USDG only, or WETH and other stables)? What prices USD? Any non-ERC-20 asset in scope? | Anand/product |
| PQ-05 | 11 C5 | Parity target at launch (boards, candles, holders, insider/cohort, bots, signals, copy-trade, wallet tracking, alerts); which Solana features are explicitly out? | Anand/product |
| PQ-06 | 11 C6 | Latency promise: single-digit-ms hop budget (ADR-017) or ~1-3 s (ft-1 block->CH p50 2.4 s)? Show sequencer soft-finality? | Anand/product (PA-11-10) |
| PQ-07 | 11 C7 | Reorg stance: show soft-finality with correction frames or only depth-N; accept a retracted trade visible for < 1 s? | Anand/product (PA-11-05/06/11) |
| PQ-08 | 11 C8 | Counters tier: provisional with `corrected` frames, or confirmed only (ADR-009 section 5 open item)? | Anand/product |
| PQ-09 | 11 C9 | History: backfill from chain genesis (2026-07-01) or go-live; pre-launch testnet data; retention (class C 30 d hot / 90 d warm)? | Anand/product |
| PQ-10 | 11 C10 | Accounts: one user = one EVM address across EVM chains? Robinhood positions on a Solana-only account? KYC/jurisdiction gating? | Anand/product (PA-11-04) |
| PQ-11 | 11 C11 | Platform fee on EVM trades: token and mapping to the Solana fee ledger? | Anand/product |
| PQ-12 | 11 C12 | Chain #3 and #4 (Base, BSC, Ethereum)? Is a non-EVM, non-SVM family in the next two? | Anand/product |
| PQ-13 | 11 C13 | Does "environment" mean Robinhood testnet (46630) or a production chain? Testnet support for bots? | Anand/product |
| PQ-14 | 11 C14 | Which RPC vendors may we pay for; monthly budget; is a self-hosted Nitro node acceptable? | Anand/product (PA-11-12) |
| PQ-15 | 11 C15 | Who owns the Robinhood lane after merge: ft-1 author (Prakhar per memory) or platform team? (PA-11-08) | Anand |
| PQ-16 | 01 Q2/Q3/Q4 | Who owns the `wbf-import` pool and image `b4109070e`, and when does it end? Is `arena-gateway` (staging) in scope? What runs in the East US `trenchers-staging` context? | Anand/owner (PA-01-07) |
| PQ-17 | 07 Q1 | Is the `wallet_tracker` burst a one-off backfill or the new steady state? If steady, a single disk is not a plan. | Owner (PA-07-02) |
| PQ-18 | 10 Q1 | Retention or row cap for `tracked_wallet_trades` (14 GB, 19.8 M rows) and for the position-card recompute? | Product/owner (PA-10-01) |
| PQ-19 | 10 Q5 | Intended semantics of `MCP_LIVE_SCOPE_ENABLED=true` with `MCP_LIVE_APPROVALS=off` given the earlier "one approved live action first" verdict? | Anand (PA-10-17) |
| PQ-20 | 12 Q5 | Which of the top-20 security rows (FM-RM-09, FM-SO-03/04/06/14) are already being closed under the security-audit P0 programme, and in what order relative to the data-plane rows? | Anand/security owner (PA-12-02, PA-12-05) |

Counts: 32 technical questions (each folds 1-5 per-document questions), 20 product/ownership questions.

## 7. Documentation drift register (g)

Places where `architect/`, `docs/architecture/`, a manifest, a comment, or this package's own README disagree with deployed reality or with a later measurement.

| ID | Document / file | It says | Reality | Finding |
|---|---|---|---|---|
| DR-01 | `architect/apparm.md`, `botdf.md`, `dataarm4.md`, `obsd4.md` | Node pool sizes, pod placement, Phoenix/Tempo healthy | Pools replaced/renamed/grown (apparm 2x D4pls_v6; botdf8 F8als_v6; dataarm8 D8ps_v6; Phoenix absent; Tempo crash loop; glitchtip-pg 92%) | 01 section 9; PA-01-12 |
| DR-02 | `k8s/frankfurt/cluster/NODEPOOL-MIGRATION.md:47` | Expected pools app x2, chpoolarm, obsarm, stagingarm | Live: apparm, dataarm8, botdf8, chpoole4, labdchpool, obsd4, stagingarm, stgdata, wbfimp; `wbfimp` documented nowhere | 01 section 9; PA-01-12 |
| DR-03 | `k8s/frankfurt/docs/cloudflare-dns.md` | 3 `*-staging` hostnames and old IPs | Prod LB IPs differ; no `mcp.trenchers.ai`, `trenchers.ai`, ops, grafana rows; edge rules not in repo at all | 01; PA-10-19 |
| DR-04 | `k8s/frankfurt/data/clickhouse.yaml` @ d0dc05d9a (lines 1-28) | 48 Gi / 8 CPU, `max_server_memory_usage 40e9`, E8ps_v6 "O2/O4" step | Live 24 Gi / 4 CPU / `20e9` on E4ps_v6; no E8 pool; file excluded from drift gate; applying it makes CH unschedulable | PA-01-02, PA-07-12, FM-PS-06 |
| DR-05 | `k8s/frankfurt/apps/st-botd.yaml` (main) vs image `5a5c9f8a6` | Probes `/startupz`, healthz-before-rehydrate (#4106/#4107, `948eb4369`) | Running image lacks `/startupz`; live Deployment hand-patched; apply or rollback re-opens the 10-29 crash loop | PA-09-12, PA-01-01, EX-18 |
| DR-06 | `.github/workflows/deploy-frankfurt.yml:65, 90-96` comments | botd alone on F2als_v6; prod on `dataarm` E2ps_v6 + `servearm` D2ps_v6 | botdf8 F8als_v6; dataarm8 D8 + apparm | 01 section 9 |
| DR-07 | `docs/architecture/realtime-delivery.md:100-125` (dated 2026-08-28) | No worker; Phase 1 and 3 pending; lifecycle ring | `pulse-worker.ts` exists; docs stale | PA-08-17 |
| DR-08 | Sell-path doc (db-pool-timeout-sell-path-diagnosis) | st-ai pool fixed at 10; st-api 3 replicas | st-ai 2-10; st-api 2 replicas (HPA max 3) | PA-10-20 |
| DR-09 | `crates/st-indexer/src/persistence/mod.rs:1-9` comment | Dual write pf_trades/pf_holders to Postgres | No hot-path Postgres write; `pf_oracle` upsert (`oracle.rs:1157`) has no call site | PA-04-12 |
| DR-10 | `adr/ADR-002-redis-role.md` (data-platform) | `botcmd` ~41 entries | 2,270/day (10,002 retained, 58,721 lifetime) | PA-06-16 |
| DR-11 | `architect/data-platform` ADR-011 context | 857,558 cards, ~16 KB/card; resume disabled, every deploy an outage | 600,158 cards, 15.2 KB upper bound; `ST_RESUME_FROM_FRONTIER=1` and shadow-standby cutover exist (planned freeze median 5.6 s) | PA-14-11; 14 section 8 |
| DR-12 | `ingestion-architecture.md` section 5.2 Q3 (lane 0 for multi-token txs "as today") | Proposed as acceptable | REFUTED: lane 0 is the measured bottleneck (43% of updates) | PA-14-11, PA-03-01 |
| DR-13 | `ingestion-architecture.md` "VenueDecoder plugins - pure" | Pure decoders | REFUTED for today: parse arms read registry maps (03 section 5.2) | PA-14-11, PA-14-05 |
| DR-14 | `ingestion-architecture.md` section 5.2 Q1, section 5.3, section 1 | Byte-bounded ring with drop-oldest; hot-key salting; ingest p99 <= 50 ms | Ring: supported only as spill (drop-oldest diverges cards, PA-14-07); salting not needed for state; ingest p99 not measured (PA-03-20) | 14 section 8 |
| DR-15 | `architect/README.md:45` lists `multi-chain-data-platform-final-architecture.md` | Doc of record for multi-chain | File absent from the architect root (only in agent worktrees); verified `ls` returns no such file at EVIDENCE time | PA-11-17 |
| DR-16 | `origin/robinhood` branch and ADR-015 | ft-1 lane merged-in design; migration 0051 | 11,004 commits behind main (317 ahead, merge base 2026-09-09); migration number 0051 differs between trees | PA-11-08 |
| DR-17 | `architect/clickhouse-optimization/workload-map.md` section 1 | CH reads 68.7 TB/day, 83% "FIX UPSTREAM" | 16.1 TiB in 24 h to 10-29 12:00Z (windows differ); ATH lanes 10.95 TB/day now outside top 16 after issue-7 step 1 | 04 section 11 |
| DR-18 | `00-README.md` context block (this package) | `RollupDriftFromMintDaily` for candles_1m AND trader_pnl_daily; `PersistTradeFailed` 62 = "trade landed, not persisted" | Doc 04: prod = candles_1m only, other instances staging; Doc 09: all 62 lines are paper trades, text/counter mix paper and live. Doc 07 reads trader_pnl_daily = 1 then 0 on the prod gauge | PA-04-11, PA-09-01, PA-07-08 |
| DR-19 | `architect/redesign/FINDINGS.md` F-001 "fixed" | Phantom trades fixed | Fixed for ClickHouse via confirmed-slot gate only; cards, WS and bot signals still see processed-commitment data | PA-02-03 |
| DR-20 | Doc 02 PA-02-07 (`blockmeta_frames_total` unexplained) | Open | Doc 13 resolves the frame/update arithmetic [Inferred] (130.5 M = 113.6 M tx + 4x1.21 M blockmeta + ~12 M account); status in doc 02 not updated | PA-02-07, PA-13 section 5.5 |
| DR-21 | Docs 05 PA-05-01/05-06/05-07/05-14 statuses (Open) | Open disagreements | Explained by doc 13 (PA-13-02, PA-13-09, venue bytes 1.28x by design, query_log MV 25.6x); only `holder_state` +8.9% stays open | 13 section 5.5; D20, D21 |
| DR-22 | `00-README.md` document table finding counts | 03 = 6xP1, 07 = 5xP1, 08 = 15, 10 = "11+", 11 = 18 | Actual: 03 = 7 P1, 07 = 6 P1, 08 = 18 rows, 10 = 21 rows, 11 = 8 P1 | this index, section 4 |

Also reported as consistent (no drift): `hpa.yaml` st-api max 3 x pool 18; `redis.yaml` on main equals live 6.5 Gi / 3800mb after st#4104 (doc 01 section 9).

## 8. Inconsistencies between documents that doc 17 must reconcile

| ID | Quantity | What the documents say | Suggested resolution |
|---|---|---|---|
| I-01 | Start of the pool/latency incident | 00-README: 17:40Z (alerts); PA-05-15: st-api latency/5xx from 17:10Z (first metric symptoms 17:05-17:25Z); doc 10: timeout bursts 17:13, 17:19, 17:48Z; doc 07/09: 17:48-17:52Z | State "pool saturation from ~17:05-17:25Z, paging from 17:40Z"; every window ending 17:30Z (W1) has a 0.5 h incident tail |
| I-02 | Redis headroom and slope | 00-README: 3.39 of 3.98 GB = 85%, +0.21 GB/24 h, +0.92 GB/72 h, full in 2-3 d. PA-06-01: 85%, +0.34 GB/day, ~1.7 d, third full event in 18 d. PA-05-05: 2.3 -> 3.4 GB in 14 d (0.08 GB/day), "89% of 3,800 mb". PA-12-03: ~1.7 d | Pick one: used/maxmemory in bytes at one timestamp; 89% treats 3,800 mb (MiB) as 3.8 GB (3,800 MiB = 3.98 GB). Slope by window: 24 h 0.21, 72 h 0.31, doc 06 0.34, 14 d 0.08 GB/day |
| I-03 | ClickHouse local-disk used/free | 00-README: 445 -> 600 GB (kubelet), 447 GB free 18:13Z; PA-07-02: 445 GB free, ~163 GB new parts; PA-05-10: +144.5 GB/24 h, 490.6 GB free of 1,082; PA-01-09: 593 GB; evidence df: 556 G / 564 G used of 1,008 G (453 / 445 G free); `system.parts` total 902 GiB incl. blob tier | Different instants and definitions (kubelet bytes vs df vs parts). Doc 16 should quote kubelet `used` and df at one timestamp and keep parts for per-database splits |
| I-04 | Which `RollupDriftFromMintDaily` instances are prod | 00-README: candles_1m and trader_pnl_daily firing. Doc 04: prod = candles_1m only, trader_pnl_daily and the second candles_1m are staging (`j9-alerts.txt`). Doc 07: the trader_pnl_daily drift gauge read 1 in the 17:50Z alert listing and 0 at 18:05Z | Reconcile namespace label on the 17:50Z alert listing vs the 18:05Z gauge before doc 17 states the count |
| I-05 | Severity of the same mechanism differs between docs | D01: PA-04-01 P1 vs PA-07-11 P2 vs FM-IX-14 P1. D03: PA-06-02 P1 vs FM-RM-02 P0. D05: PA-07-06/09-02/10-01 P1 vs FM-PS-09 P0. D16/D17: PA-09-03/04 P1 vs FM-BX-02/08 P0. D08: PA-07-01 P1 vs FM-PS-02 P0. D42: PA-06-13 P3 vs PA-01-04 P1 vs FM-RM-09 P0. D04: PA-06-01 P1 vs FM-RM-01 P0. D06: PA-07-02 P1 vs FM-PS-01 P0 | Doc 12 rates by severity x likelihood x blast x (1 - detectability) and is the only doc with P0 (12); PA-level docs have 0 P0. Doc 17 should state which scale it uses; section 4 gives both |
| I-06 | Bytes per `tape_page` query | PA-04-16: 1.9 GiB/query (1,751 queries, 12 h steady); PA-07-16: 7.2 GB/call (top statement, 878 calls) and doc 07 table 2,741 calls = 6.66 TB (avg ~2.4 GB) | Averages agree (~2 GB); 7.2 GB is one statement. Cite the average with its window |
| I-07 | Indexer memory units | PA-03-04: 14.6-19.9 GiB of 20 GiB; PA-05-03: 20.39 GB of 21.47 GB (= 20 GiB); PA-04-17: working set max 17.35 GB of "20 Gi" = 86.8% (17.35 GB would be 80.8% of 20 GiB) | Normalise to GiB against the 20 GiB limit in docs 14-16 |
| I-08 | Lane-0 ceiling units | PA-03-01: ceiling ~760 updates/s (1.31 ms/update), 602 updates/s system rate; PA-14-01: lane-0 bound 1,556 frames/s, CPU envelope 1,217-1,750 frames/s, mean 437 frames/s; doc 13: 130.5 M handler updates = 113.6 M tx + blockmeta + account | "update" (tx+account+blockmeta per lane) and "frame" (stream tx frame) are different units; keep an explicit conversion in doc 16 (602 updates/s over 437.4 frames/s = 1.38 in W1) |
| I-09 | CH write amplification and part rate | PA-04-13: ~4.8 MV rows/trade, 17 parts/flush, 13.3 k parts/h from trades; PA-04-04: ~22.8 k parts/h total, ~9.5 k small tables; PA-07-24: 11 parts/s (~39.6 k/h) from small tables, 11,033 active parts; PA-07-13: 5.9x fan-out over 14 MVs; PA-05-08: trades_marks 15.3 rows per trade; PA-05-07: query_log 25.6x | Different measures and windows (part_log hour vs 24 h vs active parts); doc 16 should carry one table with the measure named |
| I-10 | CH read volume | PA-04-07: 16.1 TiB/24 h (pulse, 10-28 12:00Z..10-29 12:00Z), 65% background; PA-05-09: 24.8 TB/day (all users, W1 mean); PA-07-16: tape_page 6.66 TB/day = 33% of reads (=> ~20 TB/day); PA-04-16: tape 6.5 TiB/day-equivalent | TiB vs TB, user scope and window differ; 16.1 TiB = 17.7 TB. Pick W1 all-users 24.8 TB/day for capacity, quote others as shares |
| I-11 | Restart / handover counts | PA-05-12: indexerd `increase` 8.1 in 72 h (raw diff 0); PA-05-20: 17 indexerd pods in 72 h; PA-03-11: 24 handovers 10-23..10-29; PA-03-04: 5 OOMKills in 7 d; PA-09-06: ~21 botd restarts/week vs doc 05: st-botd restarts 2.0 in 72 h | Counting methods differ; botd 21/week vs 2/72 h is not reconcilable from the docs |
| I-12 | Rooms | PA-03-19: 4,529 reached (cap 2,000 + 256 headroom); PA-08-07: 2,029 of 2,000, 430 k evictions/7 d; PA-04-06: 2,000 pre-warm + 29 viewed; doc 14: 2,029 tasks | Peak vs current; state both with window |
| I-13 | Helius exhaustion | 00-README alert: 7 days; PA-02-05: 7.9 days; PA-05-19: 264 M projected vs 200 M limit (cycle 10-15..11-14, 130.0 M used at 18:04Z) | Same order; use PA-05-19 arithmetic |
| I-14 | PersistTradeFailed meaning | 00-README: 62 occurrences "trade landed, not persisted"; PA-09-01: all 62 are paper=true, counter mixes paper and live; doc 13 ledger: 265 persist-failed bot fills in W1 (198 buy, 67 sell), extrapolated; EX-08: live 0 in 24 h | Do not treat 62 or 265 as money lost until paper/live is split (MA-19) |
| I-15 | Finding counts vs 00-README rows | README: 03 = 6xP1, 07 = 5xP1, 08 = 15 findings, 10 = "11+", 11 = 18 findings (8xP1 not stated), 06 = 17 | Actual from the docs: 03 7xP1 (incl. PA-03-05 Mitigated), 07 6xP1, 08 18 rows, 10 21 rows. README needs updating (DR-22) |
| I-16 | Doc 06 numbering | PA-06-17 appears before PA-06-16 in the findings table | Cosmetic; 17 IDs present |
| I-17 | Doc 03 PA-03-21 status | "Closed (scope)": paired-route leftovers belong to st-engine bot-wallet archive (doc 09), not the registry | Counted as P3 in the roll-up; drop it from open counts when ranking |
| I-18 | Time-to-full cliffs | PA-12-03: Redis ~1.7 d, CH ~3 d, Helius ~7.9 d, Azure credit ~December; README: Redis 2-3 d | All four are dated at 10-29; by 10-30 they have moved. Re-derive when doc 16 is written |

## 9. Tooling limits hit during the audit (h)

So the next audit does not rediscover them.

| ID | Limit | Where recorded |
|---|---|---|
| TL-01 | MCP `ch_query` user (`ops_mcp_ro`) sees only `pulse.*` (and system); `wallet_tracker`, `wt`, `athprobe`, `scratch_*` are invisible (23% of bytes). Totals need the in-pod `clickhouse-client`. MCP transport errors on batches are proxy flakes: run at most 2-3 concurrent calls, retry singly. | PA-07-03; 00-README 18:15Z note; CONVENTIONS section 1 |
| TL-02 | `prom_query_range` horizon is reported differently: max 20,160 min (14 d) ending now (doc 05 probe 17:59Z); "last N minutes" only (doc 02); clamped to 1 h per call (doc 10); 6 h steps used for compactness (docs 03, 08). Use instant queries with `@ <ts>` and `offset` for fixed historical windows. | 05 Scope; 02 Measurements; 10 Measurements |
| TL-03 | `kubectl exec` (redis-cli, curl /metrics) was refused by the session permission classifier for streams 01, 03, 04, 09, 10; stream 06 completed allowed-verb snapshots; the 10-29 botd patch was also classifier-blocked (FM-SO-10). | 01, 03, 04, 09, 10 Measurements; 06 Scope; PA-12 FM-SO-10 |
| TL-04 | `trenchers-ops-ro` MCP returned HTTP 401 (invalid, revoked or expired token); streams 06 and 13 used `trenchers-ops` instead. It also failed to connect at the start of this EVIDENCE stream. | 06 Q7; 13 header |
| TL-05 | `MEMORY USAGE <key>` with default sampling under-reports a large hash 4.4x (registry:ledger 0.38 GB vs 1.68 GB with `SAMPLES 200`). Any runbook/dashboard using the default undercounts. | PA-06-15; evidence/06-redis/memusage_estimator_spread.txt |
| TL-06 | Loki: a 7-day regex over `PersistTradeFailed` timed out; `logs_query` returned a client error for AI claim failures. Use per-6 h or 1 h windows. | 09, 10, 12 Measurements |
| TL-07 | `db_query` (read-only transaction, 30 s cap): bounded GROUP BY on `tracked_wallet_trades` timed out; `ops_mcp_readonly` is not in `pg_read_all_stats`, so `pg_stat_activity`/`pg_stat_statements` are blind for role `postgres`; `pgstattuple` not installed. | PA-07-23; 10 Measurements |
| TL-08 | ClickHouse `query_log`/`part_log` keep 7 days (begin 2026-10-23); `query_log.written_rows` per table is MV-inflated (25.6x for trades): use `part_log`. No PVC series at -30/-44 d. | 05 Scope; PA-05-07; PA-07-25; PA-05-18 |
| TL-09 | Prometheus: filter `namespace="trenchers"` (staging doubles series); `http_requests_total` has no namespace filter in doc 10 queries (trenchers+staging merged); `increase()` extrapolates (restart counts 8.1 vs raw diff 0); 30 s scrape bounds sub-scrape gauges (counter +58,853 vs gauge max 4,096). | 05 Scope; PA-05-12; PA-13-16; evidence/10-api/prom-7d-route-cost.txt |
| TL-10 | Helius `helius_usage` lane counter explains only ~60% of invoiced RPC; `azure_cost` is cached (00:18Z), has no node-pool breakdown and shows $4.4k vs README $3.8k. | PA-02-05; PA-05-17 |
| TL-11 | WebFetch returns a model summary, not raw page text; vendor and Robinhood quotes are the extractor's quotations, and Alchemy method/CU pages returned 404. | 11 evidence/11-multichain/web-sources-2026-10-29.md; PA-11-12 |
| TL-12 | Tempo is in an OOM crash loop (4129 restarts / 43 d) and Phoenix has no pod: no trace data is available to any stream. | PA-01-06; 13 Measurements |
| TL-13 | Shared staging is unsafe as a fault-injection target (shared control plane, network, Prometheus, prod tee, secrets); use the lab cluster for drills. | PA-12-05 |

## 10. Definition-of-done checklist (i)

Criteria are the 11 in `00-BRIEF.md` "Definition of done". Status as of this index: **Met** (documents written), **Partial** (documents written, with named gaps), **Open** (depends on pending docs).

| # | Criterion | Status | Satisfied by | Gap / what is open |
|---|---|---|---|---|
| 1 | Complete current-state data path traced through code and configuration | Partial | Docs 01 (control plane), 02 (provider), 03 (core), 04 (outputs), 06 (Redis), 07 (CH + PG), 08 (WS + FE), 09 (execution), 10 (API); doc 13 (accounting) | Streams B/T filters, wallet-tracker and labd feed paths not traced (doc 02); transfers_live identity (doc 13); sniper/copytrade locality (PA-10-11) |
| 2 | Major workload figures grounded in real telemetry or marked unavailable | Met | Doc 05 (W1 baseline), 06, 07, 13; unavailable items in section 5 | No 30 d trend (MA-22); doc 05 has no own "not available" section |
| 3 | Indexer alternatives evaluated quantitatively where possible | Partial | Doc 14 (6 candidates, all ceilings [Modelled]) | E1-E10 not run (MA-32); doc 15/16 add options and capacity |
| 4 | Redis, ClickHouse, PostgreSQL, WebSockets and bot consumers assessed as one system | Partial | Doc 12 (cascade map, 4 common-mode causes, PA-12-01..07), doc 13 (cross-plane ledger), docs 06-10 | Synthesis in doc 17 pending |
| 5 | Known data-loss paths, correctness risks, bottlenecks and observability gaps documented | Met | Findings tables of all docs; doc 12 (102 rows), doc 13 Part 7 (observability contract); section 3 here | Unassessed items listed in doc 12 section 6 (18 rows) |
| 6 | Multi-chain design accounts for chain-specific behaviour and failure isolation | Open | Inputs: doc 11 (chain-neutral model, PA-11-01..18), doc 12 section 5 (32 of 102 rows widen), doc 13 Part 7 (chain labels) | The design itself is in docs 15/17 and ADRs; 15 product questions (PQ-01..15) gate it |
| 7 | At least three materially different architectural options compared | Open | Doc 14 compares 6 indexer processing models only | Doc 15 pending (pending section below) |
| 8 | Recommended design with trade-offs, assumptions, acceptance criteria | Open | Doc 14 section 9 gives carry-forward inputs | Docs 16, 17 and `adr/` pending |
| 9 | Roadmap incremental, reversible, evidence-driven | Open | Partial inputs: doc 09 section 20 fix order, doc 06 section 9 sequence, doc 14 ranking | Doc 17 pending |
| 10 | All artifacts organised under `architect/` | Met | This folder `architect/platform-audit-2026-10/` (docs 00-14, EVIDENCE.md, evidence/) | `architect/README.md:45` links a file absent from the root (DR-15, PA-11-17); README doc table counts stale (DR-22) |
| 11 | No source code, production configuration or runtime state modified | Met (by method, spot-checked) | CONVENTIONS section 1 read-only rule; docs 12, 13, 14 state no run/write; index-time check: pinned worktrees clean (section 1.1) | Each stream self-reports; no independent audit of MCP call logs was done (use `audit_log` if required) |

## 11. Docs 15, 16, 17 and adr/ (filled by stream 17, 2026-10-30)

Row-level additions to `evidence/findings-index.csv`, section 1.2 windows, section 2 raw files, sections 5-6 and the section 10 DoD rows are **not** done by this pass; the IDs, reconciliations and ADR list below are what later passes need. Raw files: `evidence/15-options/` (cost-model.md, capacity-multiples.md, scoring.csv) and `evidence/16-capacity/` (inputs, assumptions, scenarios, costs, recovery, spike_shared, cliffs CSVs, prom-queries.md, model.py).

| Doc | Brief phase | Finding IDs | Notes |
|---|---|---|---|
| 15 `15-architecture-options.md` | 9 | PA-15-01..PA-15-14 (P1: 01, 02, 04, 08; P2: 03, 05, 06, 07, 09, 10, 11, 13; P3: 12, 14) | options A/B/C/D; recommendation D then B, C trigger-gated; 20 shared-store rows after process isolation |
| 16 `16-capacity-and-cost.md` | 10 | PA-16-01..PA-16-13 (P1: 01, 02, 03, 04; P2: 05..10; P3: 11, 12, 13) | four dated cliffs; ClickHouse CPU first traffic-driven limit; cost baseline $2.9k infra-only |
| 17 `17-target-architecture-roadmap.md` | 11 | PA-17-01..PA-17-15 (P0: 01; P1: 02, 03, 04, 05, 06, 09; P2: 07, 08, 10, 11, 12, 13; P3: 14, 15) | roadmap R-01..R-38; experiments E1-E10 plus X1-X5; triggers T-* plus T-chcpu, T-disk, T-redis, T-credits |

**Reconciliations resolved in doc 17 ("Reconciliation" section):** I-01 (pool saturation from about 17:05-17:25Z, paging from 17:40Z); I-02 (Redis 3.393 of 3.985 GB = 85.1% at 10-29 18:00Z, headroom 0.59 GB, full 10-31 12:20Z to 11-01 14:15Z); I-03 (CH kubelet used 597.2 of 1,081.9 GB, free 484.7 GB, 163 GB/day, full 11-01 17:50Z); I-04 (prod = candles_1m only); I-05 (one severity per mechanism = the higher of PA and FM where doc 12 weighed likelihood/blast/detectability: holder-walk P1, swap:idem P0, Redis auth P0, pool P0); I-06..I-10 unit and window normalisation; I-11 (botd 21 pod replacements/7 d vs 2.0 in-place restarts/72 h count different things, to be confirmed with the two queries in doc 17); I-12..I-13; I-14 (PersistTradeFailed 62 lines = paper); I-15..I-18 bookkeeping. Doc 15 vs 16: ranking unchanged, sequencing changed (ClickHouse CPU headroom before indexer fixes 2a-2e), T-chcpu added; cost denominator $2.9k (the $2.8k is the same series scaled to 30 days, $3.8k and $4.4k not reproduced).

**ADRs written (`adr/`, numbered after rev 2's 001-017; status Proposed):** ADR-018 processing model (D now, B destination); ADR-019 no broker until trigger; ADR-020 chain seam, isolation I1; ADR-021 money/security authority in Postgres; ADR-022 Redis split (bus vs mirror); ADR-023 overload policy; ADR-024 multi-mint ordering; ADR-025 card tiering/parking (gated); ADR-026 EVM finality and reorg; ADR-027 ClickHouse placement and backup; ADR-028 read-plane isolation; ADR-029 EVM execution seam; ADR-030 observability contract and chain label; ADR-031 raw spool/log (gated); ADR-032 WS envelope and frame classes; ADR-033 ClickHouse workload budget; ADR-034 Postgres pool budgets and single writer; ADR-035 security isolation; ADR-036 provider credit budget. Doc 15's provisional A01-A14 map to ADR-018..031 in order; ADR-032..036 are additions required by docs 08, 13, 16, 07/10, 01/06 and 02/12.

| Doc | Index status | Section(s) still to update |
|---|---|---|
| 15 | IDs listed above; rows not yet in the CSV | 3, 4, 6, 10 (criteria 6, 7) |
| 16 | IDs listed above; rows not yet in the CSV | 1.2, 5, 10 (criterion 4) |
| 17 and `adr/` | IDs and ADR list above; rows not yet in the CSV | 4, 6, 10 (criteria 8, 9) |
