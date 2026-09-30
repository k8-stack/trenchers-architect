# Prior-docs digest: production ClickHouse (compiled 2026-09-30, read-only)

Scope: everything already documented about the PROD ClickHouse (`clickhouse-0`, ns `trenchers`, AKS `franktrench-production`, Frankfurt) so a fresh audit does not re-derive it. Sources are cited per claim. Environment words: **prod** = Frankfurt; **staging** = ns `staging`; **ft-1** = tenant on the testing cluster (ClickHouse 25.3, NOT prod). Numbers are prod unless labelled.

Source keys (absolute paths):
- `REM` = `/home/anand/TrenchersAI/st-wt-chaudit2/docs/architecture/clickhouse-remediation-log-2026-09.md`
- `CHK` = `.../docs/architecture/clickhouse-promotion-checklist.md` (status line 09-20; §4.3 "WHERE PROD ACTUALLY IS" 2026-09-25 10:45 UTC)
- `AUD` = `.../docs/architecture/clickhouse-workload-audit-2026-09-16.md`
- `CAT` = `.../docs/architecture/clickhouse-query-catalogue.md` (7 d to 2026-09-19; edits to 09-26)
- `RSR` = `.../docs/architecture/clickhouse-trades-resort-runbook.md`
- `TIER` = `.../docs/architecture/clickhouse-tiering.md`
- `RUN` = `.../docs/architecture/clickhouse-runbook.md`; `BKP` = `clickhouse-backup-restore.md` (09-20); `OBS` = `clickhouse-observability.md`; `RDY` = `clickhouse-production-readiness.md` (07-26); `PRJ` = `clickhouse-projection-runbook.md` (08-24); `BURN` = `clickhouse-burn-ledger.md` (09-23); `LAB` = `clickhouse-lab.md`; `CTX` = `clickhouse-workstream-context.md`
- `CDL` = `candle-data-model-and-repair.md` (to 09-29); `C1M` = `candles-1m-repair-runbook.md`; `IDX` = `st-indexerd.md` (4 MB, to 09-30)
- `TGT` = `/home/anand/TrenchersAI/architect/clickhouse-target-architecture-2026-09-18.md`; `SFR` = `architect/clickhouse-storage-architecture-final-review.md` (09-16); `SFA` = `architect/clickhouse-storage-architecture-final.md` (09-05); `DP` = `architect/data-platform/*` (09-14/15)
- `FND` = `/home/anand/TrenchersAI/architect/redesign/FINDINGS.md`; `TEL` = `architect/redesign/TELEMETRY.md`; `PLAN` = `architect/redesign/00-plan.md`; `S4` = `architect/redesign/04-storage.md` (09-30); `S4B` = `04-storage-BRIEF.md`
- `MAN` = `/home/anand/TrenchersAI/st-wt-chaudit2/k8s/frankfurt/data/clickhouse.yaml` (1898 lines); `IMAN` = `k8s/frankfurt/apps/st-indexerd.yaml`; `ALR` = `k8s/frankfurt/monitoring/clickhouse-program-alerts.yaml`; `RUL` = `monitoring/clickhouse-workload-rules.yaml`; `MAL` = `monitoring/monitoring-alerts.yaml`; `BAL` = `monitoring/monitoring-alerts-backup.yaml`; `ROL` = `data/clickhouse-workload-rollup.yaml`; `SPV` = `data/clickhouse-static-pv.yaml`
- Git facts are from the worktree at `origin/main` = `99a7270df` (2026-09-30 18:10 +0530, "Merge pull request #2923 from TrenchersAI/dev").

Ground rule from `TGT` header: "Where any earlier document disagrees with production, production wins." Where two docs disagree below, the newer one is named.

---

## A. Timeline and what is LIVE ON PROD today (main as of 2026-09-30)

### A.1 Timeline (dates UTC)

| date | event | prod? | cite |
|---|---|---|---|
| 2026-06-22 | PVC 32 → 128 Gi (P10) online | prod | `MAN` volumeClaimTemplates comment |
| 2026-07-11 | outage: wallet-PnL shape piled to 156 concurrent queries, oldest 54 min; no limits existed | prod | `MAN` users-limits header; `RUN` |
| 2026-07-13 | `system.text_log` at trace filled disk to 100% (~44 GiB) → logs.xml TTLs | prod | `MAN` logs.xml comment |
| 2026-07-17/18 | tiering Phase 1: Blob Hot tier, `prefer_not_to_merge`; Blob transactions/day 872,801 → 4,454; cost/day $8-10 → $0.22 | prod | `TIER` §10 |
| 2026-07-23..26 | parts bomb: partition 20260623 hit 3000 parts (Code 252), ingest down 34 h; collapse 3000 → 1 in 38 s | prod | `TIER` §12; `RDY`; `IDX` |
| 2026-07-27 | `clickhouse-backup` sidecar + PDB + backup alerts added to `MAN` — **never deployed** | manifest only | `REM` §11e; `BKP` status |
| 2026-07-31 | blob cache 60Gi → 45Gi | prod | `MAN` storage.xml comment |
| 2026-08-02 | `st_interactive`/`st_background` profiles added (adoption deferred, nothing selects them); `CH_COLD_COMPACT=1` pinned on prod indexer | prod (profiles inert) | `MAN` users-limits; `IMAN` :518; `TIER` §13.5 |
| 2026-08-06 | SLRU 0.7 scan-proof cache; migration 0022 `mint_daily` rollup enabled; tiny cold parts compacted 12,576 → 1,049 | prod | `MAN` storage.xml; `TIER` §12.5, §"Scan-proof" |
| 2026-08-07/08 | `mint_daily` MV cutover 2026-08-07 (MV created 08-08 06:10); `trader_pnl_daily` MV cutover 2026-08-08 | prod | `REM` §14; `IDX` §0022; `CHK` §4.3 D4 |
| 2026-08-10 | ServiceMonitor rejected for 7+ days (missing `ch-backup-api-auth`) → split into two ServiceMonitors | prod | `MAN` ServiceMonitor comments |
| 2026-08-19 | migration 0028 (`PARTITION BY tuple()` on `creates`/`graduations`) applied by hand; 0037 `p_by_creator` projection applied | prod | `TIER` §"0028 APPLIED"; `CHK` §4.3 D6; `REM` §11c |
| 2026-08-20 | node chpoolarm (D2ps_v6 2 vCPU/8 GB) → chpoole4 (E4ps_v6 4 vCPU/32 GB); server cap 5.5 → 20 GB; `TERMINAL_CANDLE_1M_READ=1`; `mint_price_summary` MV created 21:16 | prod | `MAN` header + memory.xml; `IDX` §"candle ladder"; `IMAN` :1160-1180 |
| 2026-08-25/26 | per-query mem 2 → 4 GB, per-user 8 → 12 GB, concurrency 40 → 56; PVC 128 → 512 Gi (P20) online | prod | `MAN` users-limits comments; git `1ad7e36aa`, `ddb57fe56`, `1d45ac1a5` |
| 2026-08-26 07:02 | current `clickhouse-0` pod start (0 restarts through 09-30) | prod | `AUD` §2.1; `S4` header |
| 2026-09-05 / 09-16 / 09-18 | storage architecture "final" (`SFA`) → review REQUIRES REDESIGN (`SFR`) → target architecture READY WITH CONDITIONS (`TGT`) | docs | see §F |
| 2026-09-10 19:01 → 09-19 | `candles_1m` year backfill dead: day-insert deadline 3600 s > server constraint 1800 s → Code 452 on every attempt (3,678/3,678 in query_log 09-13..19) | prod | `IDX` §"A year of 1m"; `CAT` §8 G1; `REM` §1 |
| 2026-09-16 | prod workload baseline measured (`AUD`); `ops.*` rollup CronJob + GRANT applied | prod | `AUD`; `OBS` §2 |
| 2026-09-19..20 | Phases 1, 2, 3a, 3b, 5, 5b built and soaked on **ft-1**; 0092 re-sort rehearsed on ft-1 (cutover 09-19 23:29:30) | ft-1 only | `REM` §2-§9, §11b |
| 2026-09-20 | #2527 pins backup sidecar 2.8.0 by digest; ft-1 mechanics drill; #2514 checklist refreshed | manifest/ft-1 | `REM` §11e, §11c |
| 2026-09-21 11:25-13:05 | program on **staging** via #2543 (slot-first table; `CH_TRADES_MINT_ORDERED`/`_RECENT` OFF) | staging | `REM` §13 |
| **2026-09-21 22:49** | **PRODUCTION deploy of the program** via dev→main #2546 (`a4e60fab`): rollups, batching, bounded reads, correctness doors ON; re-sort, ZERO, trades_recent, ATH-summary OFF | **prod** | `REM` §14 |
| 2026-09-21 22:50 → 09-22 00:33 | `candles_1m` year seed ran on prod: 331 day-inserts, 103 min wall, 392 GiB read (without `FINAL`, found 09-23) | prod | `IDX` §"A year of 1m"; `C1M` |
| 2026-09-23 | burn ledger (`ops.query_burn_hourly`, migrations 0106-0108) merged (`ff3b952ef`); `TERMINAL_ATH_SUMMARY_READ` documented ON for prod (`e6d220aa4`) | code | git log; `BURN` |
| 2026-09-25 | first prod results read: parts/h −62 %, Blob GETs −66 %, timeouts no gain (`REM` §18); `CHK` §4.3 "WHERE PROD ACTUALLY IS"; `CANDLE_1M_BACKFILL` defaults ON (`5dc5f1a59`) | prod | `REM` §18; `CHK` §4.3; git |
| 2026-09-26 10:37:52 | dev→main promotion `d7ed6bd4b` carried #2683 (ATH summary-first), #2698..#2768 (heal/dedup fixes) | prod | `TEL` promotion note; git `6cad19738` |
| 2026-09-29 | production **lab** ClickHouse (`clickhouse-lab`, separate StatefulSet, 25.3.8 Altinity) deployed in `trenchers` — NOT the prod `pulse` server | prod (lab) | `LAB` §10; git `172472de8` |
| 2026-09-29..30 | candle migrations 0121-0128 (pre/post price, tx order, main pool, `trades_ohlc` views) on main; fix-01 2c planned cutover ON in prod (`f670def0b`) | main | git log; `CDL` |
| 2026-09-30 | redesign Phase 4 (storage) started on prod pod `0450a8009`; storage map written | docs | `PLAN` progress; `S4` |

### A.2 Item-by-item: LIVE ON PROD or not (main @ 2026-09-30)

The authoritative "what is on" is `IMAN` on main (values verified by grep at lines cited) plus `REM` §14 and `CHK` §4.3.

| item | prod status | evidence |
|---|---|---|
| **Mint-first `pulse.trades` re-sort (migration record 0092, `EXCHANGE TABLES`)** | **NOT on prod.** `pulse.trades` still `ORDER BY (slot, signature, event_index)`; `CH_TRADES_MINT_ORDERED="0"`. 0092 is a hand-run record, "DO NOT WIRE IT INTO ensure_schema". Blockers: no backups, Phases 1-3 not 7 d green, timeouts 1,538/24 h vs <300/day, `EXCHANGE TABLES` MV-preservation proven only on 25.3 not 24.8. Live on ft-1 since 09-19 23:29:30 only. | `IMAN` :592-593 + comment; `migrations/clickhouse/0092_trades_mint_ordered.sql` header; `REM` §14 "State the scope honestly"; `CHK` §4.3 D7 + WHERE PROD IS (09-25); `S4` §1.2 (09-30: slot-first) |
| `pulse.trades_v2` | Does NOT exist on prod (only ever existed on ft-1, kept there until 09-26). | `S4` §1.3 (09-30) "trades_v2 gone"; `REM` §0, §12 |
| **`pulse.trades_recent` (0093, Phase 5b)** | **NOT on prod.** Table absent; `CH_TRADES_RECENT="0"`, `CH_TRADES_RECENT_READ="0"`, `CH_TRADES_RECENT_SEED="0"`. Correctly gated after D7 (on a slot-first table it only adds write amplification + ~10 GiB). Boot-provisioned when flag=1. | `IMAN` :599-608, :733; `0093_trades_recent.sql` header; `CHK` §4.3 D8a-c |
| **`mint_daily` rollup READ (History tier, counters WITHOUT fees)** | **LIVE** (reader is st-indexerd `rebuild_counters`, not st-api). `CH_MINT_DAILY_MV=1`, `CH_MINT_DAILY_READ=1`, `CH_MINT_DAILY_CUTOVER=2026-08-07`, `CH_MINT_DAILY_WRITE_FOLD=1`, `CH_LIVE_LANE_DEDUP=1`. `fee_model_current=0` by construction (cutover < FEE_MODEL_MIN_CUTOVER 2026-08-14) so fees still come from raw. Gate open 09-20; 09-30: `mint_daily` 129,530 SELECTs/24 h. | `IMAN` :835-838, :952, :562-570; `REM` §14; `CHK` status + §6; `IDX` §0022 "counters() has a fee-free sibling (2026-09-16)"; `S4` §1.5 |
| **ATH summary (`pulse.mint_price_summary`, 0038)** | Table on prod since 2026-08-20 21:16. **Read flag `TERMINAL_ATH_SUMMARY_READ="1"` on main** (flipped by #2683 `fix/ath-seed-summary-first`, merged to main 09-26 `6cad19738`; the summary is trusted only when "covered", raw fallback capped by `TERMINAL_ATH_RAW_BUDGET_PER_DAY` 8,000). One-shot backfill `CH_MINT_PRICE_SUMMARY_BACKFILL` **NOT run** on prod (2,172,322 rows, no `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX` stamp; commented out). Contradiction: `REM` §14 (09-21) and `CHK` §9 list it OFF; `IMAN` on main + `CHK` §4 row 10 + `CAT` §2 are newer. | `IMAN` :1160-1180 comment, :775-782; `CHK` §4.3 D5a/D5b (09-25); `CAT` §2 A9/A10 (09-22/23) |
| **Candle rungs** | Only two rungs exist: `candles_1s` (30 d) and `candles_1m` (365 d, 0053). No 5m/1h/1d tables; coarser resolutions computed at read from `candles_1m`. `TERMINAL_CANDLE_1M_READ="1"` on prod since 2026-08-20; `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX=1787011200` (2026-08-18); `TERMINAL_CANDLE_RING_MB=64`. Per-day trust (0104) + per-key repair (0105) "shipped"; formulas 0122/0127 carry future effective dates (2026-11-01 / 11-08). | `IMAN` :1039, :1054, :1158; `IDX` §"candle ladder"; `CDL` §1-§3 |
| **`candles_1m` backfill** | Was dead 09-10 → 09-19 (Code 452); fixed by #2468 in the 09-21 deploy; year seed ran 09-21 22:50 → 09-22 00:33; `CANDLE_1M_BACKFILL` defaults ON (09-25). **Alive on 09-30** (ledger days 20260819-26 `done` 09-29; 17 `INSERT INTO candles_1m_backfill_null` in the hour to 06:42Z). Reseed of 331 seed_version-0 days: completion not recorded. | `IDX` §"A year of 1m"; git `5dc5f1a59`; `S4` §1.3 (refutes memory "dead since 09-13") |
| **Writer batching 5 s** | **LIVE**: `CH_WRITER_MAX_BATCH_AGE_MS="5000"` (code default 1000). Measured on prod: parts/h ~43,000 → ~16,200 (−62 %). | `IMAN` :550-551; `REM` §14, §18 |
| **Small-table batching** | **LIVE**: `CH_SMALL_TABLE_BATCHING="1"`, `CH_SMALL_TABLE_MAX_BATCH_AGE_MS="5000"`, `CH_SHED_LEDGER_HEARTBEAT_MS="20000"`. Side effect F-083: `txs_undecodable` got no INSERT 09-21 22:49 → 09-26 (force-flush omission), fixed st#2768 in prod 09-26. | `IMAN` :556-557, :684-689; `FND` F-083 |
| **Bounded raw reads** | **LIVE**: `CH_BOUND_RAW_READS="1"` + `CH_BOUND_REBUILD/PROBES/ATH/COVERAGE/ZERO_CONFIRM="1"`. Gain NOT realised on timeouts (1,538/24 h on 09-25; ~390/6 h) because old mints keep the 2-8 M-row bloom floor until 0092. | `IMAN` :578-579, :653-667; `REM` §18; `CHK` §4.3 D2 |
| **Authoritative ZERO** | **OFF**: `CH_ZERO_AUTHORITATIVE="0"`; needs 14-day shadow proof, earliest 2026-10-05 22:49 UTC. `CH_ZERO_TRIP_PER_DAY=3`, `CH_SHADOW_SAMPLE_PERMILLE=10`, `CH_SHADOW_MAX_PER_DAY=200`, `CH_SHADOW_VERIFY_POST_WRITE=1` on. | `IMAN` :585-586 comment, :668-680; `CHK` §4.3 D3 |
| **Query lanes / dedup doors** | LIVE: `CH_QUERY_LANES=1`, `CH_OLD_LANE_DEDUP=1`, `CH_LIVE_LANE_DEDUP=1`; `CH_QUERY_MEM_BYTES=4000000000`; `CH_TRADES_RETENTION_FLOOR_DAYS=0`; `CH_ROLLUP_ERROR_NO_RAW=0`; `CH_MINT_DAILY_REPAIR_PER_HOUR=60`; `TERMINAL_SEARCH_METRICS_MAX_SECS=5`. | `IMAN` :530, :649-652, :699-726 |
| **Backups sidecar (`clickhouse-backup`)** | **NOT DEPLOYED. Prod has NO backups, RPO infinite.** Sidecar/PDB/alerts in `MAN` since 07-27 but `MAN` is applied by no workflow and is in the drift-gate `EXCLUDE_BASENAMES`; running pod has one container; `trenchers-secrets` lacks `CH_BACKUP_API_*`; `trenchchcold` has only `ch-cold` (no `ch-backups`), soft delete OFF, versioning OFF (az read-only 09-20). No later doc records deployment; `S4B` §6 (09-30) still lists "no backups" as unverified memory. | `REM` §11e, §12; `BKP` status, §4; `AUD` §2.1, §16; `.github/workflows/k8s-drift-check.yml` :95; `MAN` ServiceMonitor comment |
| **Cache size** | 45Gi `blob_cached`, SLRU 0.7, `max_elements` 1M, `cache_on_write_operations` 1, `enable_filesystem_query_cache_limit` 0 (disabled 08-20, Code 49 bug). Phase 6 (resize/mode/24.12) deliberately not done. Measured full (44.96 GiB) on 09-16. | `MAN` storage.xml; `AUD` §2.2; `CHK` §9 |
| **Tiering** | LIVE: policy `hot_cold`, `move_factor 0.10`, cold `prefer_not_to_merge=true`, `perform_ttl_move_on_insert=false`; `trades` TTL 60 d TO VOLUME 'cold' (0006 widened by MANUAL 0040), `transfers` 30 d; 0021 cold-retention for other tables `CH_COLD_RETENTION` OFF; `CH_COLD_COMPACT=1` (6 h convergent OPTIMIZE) on since 08-02. Blob account Hot LRS, no lifecycle rule. | `MAN` storage.xml; `IMAN` :518-519; `TIER` §5, §12.7; `AUD` §2.3; `S4` §1.2 |
| **Projections / partitioning** | 0028 (`creates`/`graduations` single partition) and 0037 (`p_by_creator`) APPLIED on prod (08-19; verified 09-20). 0036 (`trades` mint/slot projection) NEVER applied, superseded by 0092. | `CHK` §4.3 D6; `TIER` §"0036 retired"; `PRJ` |
| **`trader_pnl_daily` rollup** | `TRADER_PNL_MV=1`, cutover 2026-08-08; ledger provisioned at boot since 09-21 (Code 60 = 0 on 09-25); no backfill boot needed; `TRADER_PNL_ROLLUP_READ` held back (no decimal provenance); C1 top-traders rollup route is dead code. | `IMAN` :994-997; `REM` §10, §11c; `CHK` §4.3 D4; `CAT` §4.1 C1 |
| **Workload rollup CronJob (`ops.ch_query_shapes_hourly`)** | Hand-applied, hourly at :20, "already running on prod"; 400-day TTL. | `ROL`; `OBS` §2; `BURN` rollout |
| **Burn ledger (`ops.query_burn_hourly`, 0106-0108)** | Code on main since 09-23; prod manifest carries `ST_CH_BURN_LEDGER_PROM_URL` (`IMAN` :832-833) so it is configured; alerts in `ALR` group `trenchers.clickhouse.burn`. `BURN` doc does not record the first prod run. | `IMAN` :832; `ALR`; `BURN` "Rollout" |
| **Cancel-on-close (`cancel_http_readonly_queries_on_client_close=1`)** | Every indexer SELECT carries it since the 09-16 lane change (ft-1: 100 %); `CAT` §1.1 (09-19) says "no reader emits it" on prod main at that time; it shipped with the 09-21 deploy. Newer = `REM` §2 / `IDX` §"Both lanes cancel on client close (2026-09-16)". | `REM` §2; `IDX`; `CAT` §1.1 |
| **Dev-ratio sweep 30 s → 300 s (#2498)** | On dev 09-21, "prod still at 30 s" measured 09-21 before the 22:49 deploy; not re-verified after. | `CAT` §1.4 |
| **Profile adoption (`st_interactive`/`st_background`/two users)** | NOT done: one user `trenchers` on `<default>`; profiles inert. `st_ai_ro` user (profile `st_ai_sql`, readonly=2) exists; `ai` lane 0 calls in 7 d. | `MAN` users-limits ADOPTION block; `TIER` §13.5; `CAT` header |
| **ClickHouse version** | prod `clickhouse/clickhouse-server:24.8.14.39` pinned. (`REM` §0 "ClickHouse 25.3" is ft-1; lab is Altinity 25.3.8.) | `MAN` :1397; `AUD` §2.1; `LAB` §5 |
| **Phase 4 `transfers` cold compaction; Phase 6; Phase 7** | Not run on prod. | `REM` §12; `CHK` §7, §9 |
| **Migrations 0100-0128 (candle ledger seed_version, trust, repair queue, ops db, ohlc views, main pool)** | On main; boot-provisioned candle/ops DDL (0115 explicitly "ensure_schema"); deployed with routine st-indexerd deploys (last prod deploys 09-26 10:37, 09-29 17:58/20:42). Docs assert 0104/0105 shipped; 0126-0128 dated 09-29. | `ls migrations/clickhouse`; `CDL`; `TEL` Results |

---

## B. Every measured PROD number (with date; "may be stale since <date>")

### B.1 Server / node / disk / cache

| measure | value | date | cite |
|---|---|---|---|
| version, uptime | 24.8.14.39; pod since 2026-08-26 07:02 UTC, 0 restarts | 09-16 (still true 09-30) | `AUD` §2.1; `S4` header |
| node | E4ps_v6 ARM 4 vCPU / 32 GB, taint `workload=clickhouse`, pool chpoole4 | 08-20 → | `MAN`; `AUD` §2.1 |
| CPU | 7 d avg 1.36 cores, max(5m) 3.37; iowait ~6 %/core | 09-16 | `AUD` §2.1 |
| memory | working set 21.9 GiB; CH RSS 4.43 GiB; page cache 23.66 GiB; MemoryTracking 4.9 GB of 24 Gi | 09-16 | `AUD` §2.1; `SFR` §B |
| caches | mark cache 2 GiB (1.41 used); index mark 5 GiB (348 MiB used); uncompressed 8 GiB unused; `background_pool_size` 16×2 | 09-16 | `AUD` §2.1 |
| data disk | P20 512 GiB (503.65 usable), 2,300 IOPS / 150 MB/s; **197.40 GiB used (39.2 %)**, 306 free | 09-16 | `AUD` §2.2 |
| disk (later) | 296 GiB free (09-19); 301 GiB free, −4.3 GiB/day (09-18/20); **277.86 GiB free, 44.8 % used** (09-25); 212.6 GB used, +4.0 GiB/day (09-16 `SFR`) | 09-25 | `RSR` header; `CHK` §7, §4.3; `SFR` §B |
| disk IOPS | read avg 1,961 / p95 3,780 vs cap 2,300; 145 MiB/s; **63 % busy**; peaks 2-6.2 k IOPS, 150-400 MB/s | 09-16 | `AUD` §4.5; `SFR` §B |
| blob cache | 45Gi full: 44.96 GiB, 10,798 segments, 4,792 keys; `signature.bin` 32.8 GiB of it; admission = eviction 13.3 GB/day | 09-16 | `AUD` §2.2; `SFR` §B |
| cache hit | byte hit 72.4 % (24 h), 70.7 % (7 d), 81 % (21 d); request hit 98 % | 09-16 | `AUD` §4.4 |
| Blob | `trenchchcold`/`ch-cold`, Hot LRS: 160.5 GiB, 2,511 parts / 54,984 objects; soft delete OFF, versioning OFF | 09-16 / 09-20 | `AUD` §2.2; `SFR` §B; `BKP` §4.3 |
| system logs on disk | ~10.7 GiB (query_log 5.1, part_log 1.7, processors_profile_log 3.0, trace_log 0.6) | 09-16 | `AUD` §2.2 |
| PartsActive / Outdated | 5,218 / 8,347 | 09-16 | `AUD` §4.3 |
| MaxPartCountForPartition | 293 (partition 20260731) | 09-05..09-18 | `SFA` App A; `TGT` §3.4 |

### B.2 Tables (rows / bytes / parts)

| table | value | date | cite |
|---|---|---|---|
| `trades` | 1,501 M rows / 237.8 GiB on disk (413 GiB raw, 1.74×) / 1,620 parts (1,142 <10 MiB) / 482 partitions; cold 1,365 parts / 138.4 GiB | 09-16 | `AUD` §2.3 |
| `trades` | 1.56 B rows / 248 GiB: hot 691 M / 109 GiB / 45 partitions / 266 parts; cold 870 M / 138 GiB / 451 partitions / 1,365 parts | 09-19 | `RSR` header |
| `trades` | **1.753 B rows / 282 GiB**: local 305 parts / 883 M / 143.8 GiB (20260806→); Blob 1,365 parts / 870 M / 138.4 GiB (→20260816); `signature` 142.3 GiB, `trader` 54.2 GiB; 44 columns | **09-30** | `S4` §1.1, §2.1 |
| `trades` growth | ~2.8 GiB/day, 18-21 M rows/day; Sept 44.5 GiB / 16 d; 12 M-17.9 M trades/day (dedup) | 09-16..09-26 | `AUD` §5.1; `TGT` §3.4; `FND` F-001, F-085 |
| stranded partitions 20260718-20260816 (should be local under 60 d TTL) | 821 parts, 77.1 GiB on Blob | 09-16 | `SFR` §B, §E |
| `transfers` | 299 M / 30.1 GiB / 1,172 parts (1,146 cold, 22.1 GiB) (09-16); **386 M / 38.6 GiB, local 94 parts / 1.2 GiB, Blob 1,930 parts / 37.4 GiB** (09-30) | 09-30 | `AUD` §2.3; `S4` §1.1 |
| `candles_1s` | 198 M / 12.8 GiB / 146 parts (09-16); 194 M / 13 GiB (09-30) | 09-30 | `AUD`; `S4` |
| `candles_1m` | 26 M / 1.8 GiB / 112 parts (09-16); **69 M / 4.7 GiB** (09-30, after year seed) | 09-30 | `AUD`; `S4` |
| `trader_pnl_daily` | 99 M / 7.0 GiB (09-16); 109,695,297 rows (09-20); 146 M / 10.2 GiB (09-30) | 09-30 | `AUD`; `CHK`; `S4` |
| `mint_daily` | 5.3 M / 1.3 GiB / 35 parts (09-16); 6.6 M / 1.7 GiB (09-30); no TTL, no storage policy | 09-30 | `AUD`; `S4` |
| `mint_price_summary` | 2,172,322 rows (09-25); 2.4 M / 132 MiB (09-30) | 09-30 | `CHK` §4.3; `S4` |
| `holder_state` | 48 M / 2.6 GiB (09-16); 159 M / 8.6 GiB (09-30) | 09-30 | `AUD`; `S4` |
| `creates` | 3.66 M rows / 1.02 GiB / 13 parts, `p_by_creator` 216 MiB (09-19); 3,886,032 mints (09-25); 4.2 M / 1.2 GiB (09-30) | 09-30 | `CAT` §6.2; `CHK`; `S4` |
| `trades_unpriced` | 8.6 M / 835 MiB (09-16); 29.4 M / 2.8 GiB (09-30) | 09-30 | `AUD`; `S4` |
| control tables | `ingest_breaks` 237 k; `slot_expected` 6.2 M; `shed_ranges` 31.8 k (heartbeats only); `trade_key_breaks` 28.5 k; `candle_repair_queue` 14 k; `candle_day_trust` 337; `txs_undecodable` 11.7 k; `watermark` 2 rows | 09-30 | `S4` §1.1 |
| object count | 66 objects = 58 tables + 7 MVs + 1 view; only `trades`/`transfers` on `hot_cold` | 09-30 | `S4` §1.1 |

### B.3 Reads

| measure | value | date | cite |
|---|---|---|---|
| total reads | **93 TiB/day physical for 1.74 M queries**; 81 TiB background vs 12 TiB user-facing | 09-16 | `AUD` §1, §4.1 |
| unbounded `WHERE mint=?` on trades | 78,239 calls / 81.11 TiB / 1,424 B rows / 4.38 TiB Blob / 60.7 wall-h; bounded 35,809 / 4.75 TiB | 09-16 | `AUD` §4.2 |
| single-mint shapes | 113,986 calls/day, 90.9 TiB, 13.8 M avg rows, 161 avg parts, 2,873 failed, p95 5.0 s | 09-10..09-18 | `TGT` §3.1 |
| 7-day totals | 7,855,554 SELECTs / 661.45 TiB / 24,870 failed / 30.3 TiB Blob; `trades` unbounded 551,948 calls / 19,642 failed / 567.1 TiB | 7 d to 09-19 | `CAT` §0 |
| top shape 7 d | B1 bundle scan 90,304 calls / 8,433 failed / 190.3 TiB / 26.4 TiB Blob (87 % of Blob bytes) — bounded from 09-19 09:00 | 09-19 | `CAT` §0 #1 |
| lanes 24 h | unlaned 724,854 (4.86 TiB); interactive 328,834 (7.20 TiB); background 192,324 (64.35 TiB, 1.21 TiB Blob); failed 3,252 (16.84 TiB, 3.20 TiB Blob) | 09-16 | `AUD` §4.1 |
| **post-deploy** `selected_rows_per_select` | ~1.27 M → ~0.71 M (−44 %) | 09-22..25 | `REM` §18 |
| `trades` reads 24 h | **181,160 SELECTs / 70.86 TiB / p50 19 ms / max 81 s / 2,693 errors**; 99.6 % of bytes from st-indexerd | **09-30** | `S4` §1.5 |
| other tables 24 h | `creates` 172,248 / 2.15 TiB; `mint_daily` 129,530 / 1.04 TiB; `holder_state` 5,720 / 682 GiB; `token_card` 166,206 / 670 GiB; `trader_pnl_daily` 7 queries / 72.6 GiB / p50 120 s | 09-30 | `S4` §1.5 |
| gap-heal verification lane | 805 finished / 531 failed (512 Code 159 at 15 s, 19 Code 241); Blob-touching 74 % of reads fail 78 %; ~1.1 TiB/day failed reads; 405 mints never rebuilt/24 h | 09-24 | `FND` F-048, F-071 |
| history rebuild outcomes | done 102,261 · deadline 3,375 · failed 6,428 since boot | 09-29 | `FND` F-122 (T30) |
| KOL frontier (st-api) | 40.5 M rows / 451 ms → 145 rows / 2 ms (#2506) — staging figure; prod not measured | 09-21 (staging) | `REM` §13 |
| tape | 1,627 calls / 3.62 TB / 98 Code 159; one mint 1.7 GB every 15 s | 09-26 | `CAT` §4.1 C4; `IDX` |
| pro-trader classifier | 45 runs / 16 failed (36 %) / 140 s avg / 592 s p95 (`CAT` §5); 10 of 10 failed (`SFR` §D) | 09-16/19 | `CAT`; `SFR` |

### B.4 Writes / parts / merges / insert latency

| measure | value | date | cite |
|---|---|---|---|
| baseline | ~450 k INSERT/day; **931,341 NewPart/day (10.8/s)**; 13.5 GiB new; 556 GiB/day merge writes = 41× amplification; 527 k merges/day; 43,225 parts/h; failed inserts 2/day (Code 252); DelayedInserts 0 | 09-16 / 09-20 | `AUD` §4.3, §3; `CHK` status |
| per table | `trades`(+3 MVs) 86,313 inserts/day, 216 rows avg; `trades_unpriced` 97,688 (222×); `token_card` 66,813 (420×); `shed_ranges` 34,665 (3,100×); `creates` 31,844 (600×); `mint_price_summary` rewritten ~900×/day | 09-16 | `AUD` §4.3 |
| **post-deploy** parts | `clickhouse:parts_created:rate15m×3600` ~43,000/h → **~16,200/h (−62 %)**, band 15.7-17.3 k/h sustained 3.5 d | 09-22..25 | `REM` §18 |
| **post-deploy** merged rows | ~307 k/h → ~217 k/h (−29 %) | 09-22..25 | `REM` §18 |
| INSERTs into `trades` 7 d | live 301,205 inserts / 312.4 M rows (incl. MV rows); gap_heal 666; **0 errors**, all with dedup token; 0 unmerged duplicate keys in 20260928-30 | 09-30 | `S4` §2.1 |
| insert latency | **no prod insert p95 in any doc**; live writer inserts 107 ms p99 / 173 ms max in one measured hour | 09-23 | `IDX` §"A year of 1m" (only figure); `AUD` explicitly none |
| old-partition lane | old-lane inserts into >7-day partitions 330-690 k rows/day (2-4 %) | 09-18 | `IDX` §"Duplicate-proof history writers" |
| writer channel | 5,942,014 sent · 5,941,404 stored · 0 send_failed in ~8 h | 09-30 | `TEL` T25 |

### B.5 Blob operations and cost

| measure | value | date | cite |
|---|---|---|---|
| GETs | **3.31 M/day** (24 h), 2.82 M/day (7 d), 38.8 M since restart; 4.36 TiB/day from Azure; 73 % of Blob reads are for failed queries | 09-16 | `AUD` §4.4, §1 |
| GETs | 4.81 TB / 3.40 M GETs per 24 h; 4.0-6.4 TB/day since 09-08 14:00 | 09-16 | `SFR` §A.1 |
| **post-deploy** | `clickhouse:blob_get_object:rate1h` ~26.9/s → **~9.1/s (−66 %)** | 09-22..25 | `REM` §18 |
| per-GET | 25.3 ms connection init + 4.7 ms read; 1.27 MiB/GET | 09-18 | `TGT` §3.6 |
| TTL moves | 3/day (1.35 GiB) | 09-16 | `AUD` §3 |
| cost | Blob storage $3/mo; GETs ≈ $44/mo ($1.50/day); Azure "Storage" $248.90 MTD (~$480/mo, mostly managed disks); total CH ≈ $215/mo (node $95, P20 $73) | 09-16/18 | `AUD` §5.6; `SFR` §C #41; `TGT` §16 |
| cost history | $250-680/mo Jul; INR 35,195/30 d (26 % of bill) Aug-06 → <INR 50/day after lifecycle rule deleted | 07/08 | `TIER` §10, §12.7 |

### B.6 Timeouts / errors

| measure | value | date | cite |
|---|---|---|---|
| timeouts | **3,105/day die at 60 s (Code 159)**, 16.7 TiB + 3.19 TiB Blob; Code 307 77/day; Code 241 70/day; ~32/15 min steady (alert >50 never fired) | 09-16 | `AUD` §4.1, §6.5 |
| timeouts | 2,708 Code 159 / 24 h (73 % of Blob bytes) | 09-16 | `SFR` §B |
| timeouts | 346 per 6 h (09-20); ~270/6 h (09-20/21); **~390/6 h after deploy = no gain**; 1,538/24 h (09-25) | 09-25 | `CHK` status; `REM` §18; `CHK` §4.3 |
| Code 452 | 5,584 since server start; 3,680/3,680 candle day-inserts 09-13..19 | 09-20 | `CHK` status; `CAT` §8 |
| failed `trades` SELECTs | 2,693 / 24 h (nature = open unknown U4-2) | 09-30 | `S4` §1.5, §9 |
| SOCKET_TIMEOUT | one old-pod flush of `txs_undecodable` at 30 s | 09-22 | `FND` F-055 |

### B.7 Rollup / data-quality counts (prod)

| measure | value | date | cite |
|---|---|---|---|
| `mint_daily` rollup vs raw shadow | 7,422 agree / 105 disagree (1.4 %) / 114 error in 24 h | 09-25 | `FND` F-072 (T31) |
| `rollup_answer_total{reason="ok"}` | 257,762 over 3 days | 09-22..25 | `REM` §18 |
| raw counter rebuild scans (pre-deploy) | 28,866 runs/day, 21 TiB, 705 timeouts; coverage probe 54,677 runs / 40.75 TiB (09-19) | 09-16/19 | `IDX` §0022 |
| phantom (fork) trades stored | 370/day (19 slots, 163 mints) | 09-23/24 | `FND` F-001 |
| USDC/USDT-as-token rows | 835,859 + 1,711 in 30 d; 0 since 09-27 16:48 | 09-28 | `FND` F-029 |
| `token_decimals=0` rows | 2,149,025 of 125,202,966 (1.7 %) / 7 d; now <0.01 % | 09-26 / 09-30 | `FND` F-085 |
| misdated heal rows (`block_time=now()`) | ~362 k 09-17..23; residue 7,501 (20260924) + 1,634 (20260925) | 09-30 | `FND` F-067 |
| late dust rows since 08-07 | 26.4 M (cleanup prepared, not run) | 09-2x | `FND` F-046 |
| event_index band collisions (real trades dropped) | ~37/h (244 in 6.65 h); ~13 k legs/day per code comment; cutover slot 452,000,000 pinned 09-29 | 09-30 | `FND` F-153 |
| log-truncated pump.fun/PumpSwap trades never stored | ≈70 k/day | 09-30 | `FND` F-099 |
| restart replay skips empty-`creator` rows | 13,679 of 19,958 | 09-29 | `FND` F-151 |
| open `ingest_breaks` | 126,555 + 2,893 + 545 + 32 + 13 + 1, all `open` | 09-25 | `FND` F-008 |
| `candles_1m` hole | days 20260818-23 hold 123-174 k rows vs ~0.9-1.1 M neighbours (fold 4.7-12.4 %) | 09-23 | `IDX`; `CDL` §2 |
| day 20260810 dup | 28,032,386 physical vs 19,067,655 FINAL (32 % dup); rung 146.8 % | 09-23 | `IDX` |

### B.8 Deploy-time ClickHouse costs (indexer side)

`schema_ensure` 1,870 → 2,900 → 2,874 → 1,158 → 1,483 → **74 ms (skipped_fingerprint, 09-29 20:44)**; `takeover_delta` (CH replay) 23-2,169 ms; heap: indexer pod 11,904 MiB of 26 GiB at 9.5 h (09-22), memory 0.905 of 20 GiB (09-29, F-100). `TEL` Results; `REM` §14; `FND` F-100.

---

## C. Known defects and open items (status as documented)

### C.1 Program-level open items

| item | status | cite |
|---|---|---|
| 0092 mint-first re-sort on prod | OPEN, change window, blocked on backups + 7 d green + timeout gate + `EXCHANGE TABLES` proof on 24.8 | `REM` §12; `CHK` §4.3 D7 |
| 0093 `trades_recent` three boots | OPEN, after D7 | `CHK` §4.3 D8 |
| ZERO authoritative flip | OPEN, earliest 2026-10-05 22:49 | `CHK` §4.3 D3 |
| Timeouts ~390/6 h vs D2 gate <100/day: unexplained | OPEN ("needs investigating, not filing under waiting on D7") | `REM` §18, §12 |
| Measure the program's read-cost gains ON PROD (only §18 exists) | OPEN | `REM` §12 |
| Fee-gate repair (`fee_model_current=0`): re-cut MV to 2026-08-14, reseed 08-07..13 + 15 pre-epoch days | OPEN, ~2 h window, needs a backup <1 h old | `CHK` §6; `IDX` §0022; `TGT` §8.2 |
| ATH summary one-shot backfill (D5a) + stamp (D5b) | OPEN (read flag already ON via #2683; backfill optional now) | `CHK` §4.3 D5; `IMAN` :775-782 |
| Phase 0b backups (container, secrets, soft delete, orphan-recreate, drill) | OPEN, P0 | `BKP` §4-5, §7; `REM` §12 |
| Phase 4 `transfers` cold compaction (1,172 → ~860 parts); Phase 6 cache/24.12; Phase 7 scale replay | OPEN, prod-only | `REM` §12; `TGT` §17 |
| Profile adoption (2 users, repoint, lower `<default>` to 6e9, `<min>1</min>` on default) | OPEN | `MAN` ADOPTION; `TIER` §13.5 |
| `<default>` profile zero-bypass (`SETTINGS max_execution_time=0` accepted) | OPEN by design until adoption PR | `MAN` users-limits item 5 |
| Cold-part fragmentation (1,365 cold trades parts, 1,142 <10 MiB; partition 20260731 293 parts) | OPEN (Phase 5 compaction) | `AUD` §5.5 |
| Stranded 77 GiB (20260718-20260816) on Blob under a 60 d policy; re-heat window closed 10-15 | OPEN/expired | `SFR` §E, §M6 |
| `transfers` TTL still 30 d (0040 second ALTER unapplied) vs intended 60 d | OPEN (contradiction: `S4` §1.2 says 30 d, `SFR` §H says unapplied) | `SFR`; `S4` |
| `wallet_transfers` `MATERIALIZE TTL` for pre-0044 parts | OPEN, change window | `TIER` §5.2 |
| 0021 cold retention (`CH_COLD_RETENTION`) | OFF, inert | `TIER` §5.1 |
| Grafana ClickHouse datasource on prod (`grafana_ro` SOPS secret); SQL-derived alerts; `system.parts` exporter "owed since July" | OPEN | `OBS` §6; `TIER` §11.2 |
| Burn-ledger first prod run confirmation | not recorded | `BURN` |
| Bound `committed_keys_sql` (unbounded by construction, not hot) | OPEN, code | `REM` §16, §12 |
| `quarantine_replay.rs` NoSink loop (150-500 req/s on staging) | OPEN, code | `REM` §16 |
| `CH_MINT_DAILY_REBUILD_DAYS` must refuse a day still being written; gate should name the day | OPEN, code | `REM` §11f, §12 |
| `split_preexisting` door not dropping walk/heal rows after restart (permanent double-fold into `mint_daily`) | OPEN, code; measured 357 rows / 22.8 M on ft-1 | `REM` §11f, §12 |
| Dev-ratio 30 s cadence on prod (#2498) | unverified after 09-21 | `CAT` §1.4 |
| Remaining unbounded readers: A1 coverage probe (floor not passed), A3 rebuild_counters, **A4 rebuild_exec_fees (new 09-19, ~9 TiB/day)**, A5 cohort `min(slot)`, C1 top traders (rollup route dead code), C3 search 60 s, C10, C24, F3, F8, F9, B5, E6 | OPEN | `CAT` §12 (see agent digest §7) |
| C5 candles-from-raw 23 % timeouts; D1 pro-trader 36 % failure → `trader_daily` rollup-of-rollup | OPEN | `CAT` §4.2, §5 |
| KOL frontier via `system.parts` (#2506) | merged; prod not measured | `REM` §11c |
| Put ~3.9 M unlaned st-indexer reads on a lane | OPEN | `CAT` §1.3 |
| `idx_trader` bloom backfit without MATERIALIZE (Blob parts unprunable) | OPEN, costed decision | `IDX` tape para |
| Chunked (slot-paged) rebuild for giant mints | OPEN | `IDX` §"Memory guards"; `FND` F-147 |
| `TRADER_PNL_ROLLUP_READ` blocked (no decimal provenance); 0019 `staging_ddl` IF NOT EXISTS | OPEN | `IDX`; `CHK` §9 |
| PDB `minAvailable: 1` blocks drains/node-image upgrades (Defender upgrade blocked; cluster `provisioningState=Failed` 09-08/11) | OPEN by design | `MAN` PDB comment; `LAB` §14; `BKP` §3.1 |
| `clickhouse-static-pv.yaml` stale (32Gi; placeholder disk ID) | doc drift | `SPV` |
| `candles_1s` source hole 2026-07-23 10:00 → 07-24 12:02 | OPEN, never replayed | `C1M` |
| `candles_1m` reseed of 331 seed_version-0 days; formula 0122/0127 reseeds (effective 2026-11-01/08) | in progress / scheduled | `IDX`; `CDL` §5.5 |
| `key_collision` rows name trades missing from `pulse.trades`; no rebuild can restore | OPEN | `CDL` §3 |
| PR links from suspended `anand91735` account 404 (use commit hashes) | accepted | `REM` header |

### C.2 Redesign ledger F-IDs touching ClickHouse (`FND`; next free ID F-157)

| F-ID | title | sev | status |
|---|---|---|---|
| F-001 | ~370 phantom (forked-slot) trades/day stored permanently | S1 | open |
| F-002 | phantoms reach candles/mint_daily/trader_pnl via MVs | S1 | open |
| F-006/F-007/F-008 | J7 recount blind to skipped slots; J1 audit reads forks backwards; nothing closes `ingest_breaks` (126 k open) | S3 | open / partly (restart_gap, gap_queue have close paths) |
| F-009 | recount_delta 6.81 M expected vs 4.54 M landed / 7 d | S2 | largely = F-046 + F-045 |
| F-019 | `trades.venue` = brand not program | S3 | open |
| F-027 | `ingest_time` = batch-insert time (5 s flush) | S3 | open |
| F-029 | USDC/USDT stored as token (837 k rows) | S2 | fixed 09-27 (#2804); rows remain |
| F-039/F-040/F-042 | registry no sig dedup; ~1,000 dup keys/h (explained by F-153); band literals in 5 write paths | S2-S4 | open |
| F-041 | 15-min in-memory dedup window → post-restart double-fold of additive MVs (ft-1 148 %) | S3 | open (mechanism real; prod filters held 09-30: unjudged 0) |
| F-043/F-053 | deploy hole 256 slots (~13 k trades) never healed; ~130 k trades/week lost | S2 | FIXED for deploys 09-25 (0 slots lost since) |
| F-044 | `watermark.last_slot` frozen 7.68 M behind | S2 | fixed #2724 (96 behind 09-25) |
| F-045 | live loses ~2.2 % → policy; true loss ~0.04 % | S2 | confirmed |
| F-046 | live vs heal dust rules → MV discontinuity; 26.4 M late dust rows | S2 | fix #2718 in prod 09-26; cleanup not run |
| F-048 | gap-heal rebuild breaker flapping: 512 Code 159 at 15 s; Blob reads fail 78 % | S3 | fix #2716→#2724 in prod 09-26 |
| F-055 | `txs_undecodable` flush SOCKET_TIMEOUT 30 s at drain | — | observed |
| F-057 | boot band refused CPMM card edges | S3 | fixed (#2712) |
| F-067 | replay healer stamps `block_time=now()` → wrong partition | S2 | code fixed; 9,135 rows not re-dated |
| F-071 | old mints' full-history reads cannot finish on slot-sorted table (~1.1 TiB/day failed) | S3 | open → 0092 |
| F-072 | rollup disagrees with raw for 1.4 % of mints; which side wrong unsettled | S3 | open |
| F-078/F-079/F-080/F-088/F-089/F-090 | heal-lane logic (cached dust refusal; 30 s live replay; walk chunks never confirm; walk starved 617 k slots) | S3 | fixed in prod 09-26 (#2755/#2779/#2782/#2784) |
| F-083 | `txs_undecodable` no INSERT 09-21 → 09-26 (small-inserter force-flush omission) | S3 | in prod 09-26 (st#2768); relabel after 24 h pending |
| F-085/F-086 | 1.7 % rows `token_decimals=0`; LaunchLab foreign-quote derived amounts | S3/S4 | open (<0.01 % now) / auditability fixed |
| F-099 | log-truncated trades never stored (~70 k/day) | S2 | open, no fix |
| F-100 | st-indexerd memory 0.905 of 20 GiB, cause unmeasured | S? | open (T47) |
| F-110/F-113/F-115 | fix-01 2c: no pending-CH-migration check; standby without slot pins; holder-book version regression | — | fixes in #2892/#2894 (prod-pending) |
| F-122/F-127/F-132/F-147/F-151/F-155 | cards vs ClickHouse disagree (history rebuild zero; no counter/ATH compare; evicted card no data; rebuild gives up on 15 mints; restart replay skips empty-creator rows; rolling windows short) | S2-S4 | open |
| F-139/F-091 | `graduations.target_dex`/venue wrong | S3/S4 | open (brand part on dev #2831) |
| F-153/F-154 | shared `event_index` bands drop real trades (~37/h); T9 mislabels | S2/S3 | fix waits on slot 452,000,000; rows before it lost |
| F-156 | create/graduation/7-day rows dropped silently on full writer channel (28 `try_send` sites, no depth gauge) | S3 | open; T52 proposed |
| Open unknowns `S4` §9 | U4-1 partitions 20260806-16 local beside Blob parts (TTL lag or late inserts?); U4-2 what the 2,693 failed `trades` SELECTs/24 h are | — | open |
| Assumptions `S4` §10 | S-1 trade reaches INSERT once (broken by heal/restart); S-2 channel never fills; S-3 key unique (F-153); S-4 both copies land same day partition (F-067) | — | to test |

`PLAN`: Phase 4 (storage) STARTED 2026-09-30 on prod `0450a8009`; `S4` §3-§8 (MVs/derived, retention/tiering/backups, read path, config table, trace, failure modes) all `_Pending._`.

---

## D. Prod ClickHouse manifest facts (`MAN`, main @ 09-30; NOTE: this file is hand-applied, excluded from drift-check, so live state may differ — the sidecar section is known NOT live)

- **StatefulSet `clickhouse`**, 1 replica, `serviceName: clickhouse`; annotation `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`; `terminationGracePeriodSeconds: 300`; preStop `sleep 10`; `nodeSelector: workload: clickhouse` + toleration `workload=clickhouse:NoSchedule` (pool chpoole4, Standard_E4ps_v6 ARM 4 vCPU / 32 GB, migrated 2026-08-20 from chpoolarm D2ps_v6).
- **Image** `clickhouse/clickhouse-server:24.8.14.39` (pinned; "no backup and no downgrade path"). Ports 8123/9000/9363. Env: `CLICKHOUSE_DB=pulse`, `CLICKHOUSE_USER=trenchers`, password from `trenchers-secrets`, `CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT=1`, `ST_AI_CH_RO_PASSWORD` (required), `AZURE_BLOB_ACCOUNT`/`AZURE_BLOB_KEY` (optional refs). Caps `IPC_LOCK`, `NET_ADMIN`.
- **Resources**: requests cpu 2 / memory 24Gi; limits cpu 4 / memory 24Gi (Guaranteed memory, Burstable CPU).
- **Probes**: startupProbe `/ping` 10 s × 60 (10-min boot budget, "loads ~90 GiB"); readiness `/?query=SELECT%201` 15 s delay / 10 s / 6; liveness `/ping` 30 s / 15 s / 5.
- **PVC** `clickhouse-data` (volumeClaimTemplate) `managed-premium`, `512Gi` (P20, expanded 32→128 Gi 06-22, 128→512 Gi 08-26 online). `SPV` static PV `clickhouse-data-restored-pv` 32Gi/Retain with placeholder disk ID is a stale migration aid; `docs/COST.md` names live disk `clickhouse-data-restored` (128 GB per that doc).
- **config.d/memory.xml**: `max_server_memory_usage 20000000000`; `mark_cache_size 2147483648` (2 GiB); `shutdown_wait_unfinished 10`; `merge_tree.max_suspicious_broken_parts 2000`. Deliberately NOT set: `merges_mutations_memory_usage_soft_limit`, `max_bytes_to_merge_at_max_space_in_pool`, `keep_free_space_bytes`. (`background_pool_size` etc. are image defaults: 16 per `AUD` §2.1.)
- **config.d/prometheus.xml**: built-in exporter `/metrics` :9363 (metrics, events, asynchronous_metrics, errors).
- **config.d/logs.xml**: logger level information, console warning; TTLs: text_log/trace_log/processors_profile_log/metric_log/asynchronous_metric_log/query_views_log 3 DAY; query_log/part_log 7 DAY.
- **config.d/storage.xml**: disk `blob` = `azure_blob_storage`, `https://trenchchcold.blob.core.windows.net`, container `ch-cold`, metadata `/var/lib/clickhouse/disks/blob/`; disk `blob_cached` = `cache` over `blob`, path `/var/lib/clickhouse/blob_cache/`, `max_size 45Gi`, `cache_on_write_operations 1`, `cache_policy SLRU`, `slru_size_ratio 0.7`, `max_elements 1000000`, `load_metadata_threads 8`, `enable_filesystem_query_cache_limit 0`. Policy `hot_cold`: volumes `default` (disk default) → `cold` (disk blob_cached, `perform_ttl_move_on_insert false`, `prefer_not_to_merge true`); `move_factor 0.10` (evicts below ~51 GiB free on P20).
- **users.d/limits.xml (`users-limits.xml`)**:
  - `<default>`: `max_execution_time 600`; `max_concurrent_queries_for_user 56`; `max_memory_usage 4000000000`; `max_memory_usage_for_user 12000000000`; `max_bytes_before_external_group_by/sort 2000000000`; `max_temporary_data_on_disk_size_for_query 8589934592`, `_for_user 17179869184`; `log_query_threads 0`; constraints: `max_memory_usage max 4500000000`, `max_concurrent_queries_for_user min 1 max 56`, `max_execution_time max 1800` (no min → 0 bypass remains).
  - `st_interactive` (unused): `priority 1`, `max_execution_time 30`, `max_rows_to_read 40000000`, `max_bytes_to_read 2147483648`, `read_overflow_mode throw` (const), `max_memory_usage 1500000000`, `_for_user 6000000000`, `max_concurrent_queries_for_user 24`, spill 750000000, temp 8/16 GiB, all constrained with `min 1`.
  - `st_background` (unused): `priority 10`, `max_execution_time 300`, `max_rows_to_read 120000000`, `max_bytes_to_read 8589934592`, `max_threads 1`, `max_memory_usage 400000000`, `_for_user 1500000000`, `max_concurrent_queries_for_user 4`, spill 200000000, passive cache (`read_from_filesystem_cache_if_exists_otherwise_bypass_cache`), all constrained.
  - Memory budget note: live aggregate = default 12e9 + st_ai_ro 3e9 + 2.85e9 reserve = 17.85e9 of 20e9.
- **users.d/st-ai.xml**: profile `st_ai_sql` (`readonly 2`, `max_execution_time 30`, `max_rows_to_read 40000000`, `max_bytes_to_read 2147483648`, throw modes const, `max_memory_usage 1500000000`, `_for_user 3000000000`, `max_concurrent_queries_for_user 4`, `max_result_rows 1000`, `max_threads 2`, all constrained min 1); user `st_ai_ro` with allowlist grants: `SELECT ON pulse.creates`, `pulse.graduations`, 17 identity/timing columns of `pulse.trades`, `system.tables`, `system.columns`.
- **Sidecar `clickhouse-backup`** (NOT live): `altinity/clickhouse-backup:2.8.0@sha256:d830170d…`, `server --watch`, root; env `REMOTE_STORAGE azblob`, `AZBLOB_CONTAINER ch-backups`, `AZBLOB_PATH backup`, `AZBLOB_OBJECT_DISK_PATH object_disks`, `UPLOAD_MAX_BYTES_PER_SECOND 20971520`, `BACKUPS_TO_KEEP_LOCAL 1`, `BACKUPS_TO_KEEP_REMOTE 180` (~7.5 d), `WATCH_INTERVAL 1h`, `FULL_INTERVAL 24h`, skip `system.*` etc.; API :7171 basic-auth `CH_BACKUP_API_USER/PASSWORD`; requests 50m/128Mi, limits 500m/512Mi (comment still sized for the old 2 vCPU/8 GiB node — stale).
- **PDB `clickhouse`** `minAvailable: 1` (deliberately breaks `apps/pdb.yaml` rule; blocks drains).
- **Service `clickhouse`** headless: http 8123, native 9000, metrics 9363, backup-metrics 7171. **ServiceMonitor `clickhouse`** (ns monitoring, port metrics, 30 s); **ServiceMonitor `clickhouse-backup`** (port backup-metrics, 60 s, basicAuth secret `ch-backup-api-auth`; known-inert until secret exists).
- **CronJob `clickhouse-workload-rollup`** (`ROL`): `20 * * * *`, image `clickhouse/clickhouse-server:24.8.14.39` (clickhouse-client), Forbid, `activeDeadlineSeconds 600`, `ROLLUP_WINDOW_HOURS 26`, nodeSelector `agentpool: apparm`, non-root; creates db `ops` + `ch_query_shapes_hourly`, `ch_query_shapes`, `ch_parts_hourly`, `ch_partition_age_reads_hourly`, `ch_storage_snapshot`, `ch_server_snapshot` (TTL 400 DAY) + 7 `v_ch_*` views; reads only `system.*`.
- **Alerts** (name | expr | threshold | for | sev) — full list:
  - `ALR` group `trenchers.clickhouse.program`: ClickHouseRollupGateShut (`st_indexer_mint_daily_gate_open==0` and gate_closed refusals >0/30m; 30m; warning); ClickHouseRollupDistrustAll (`rollup_distrust_all==1`; 10m); ClickHouseDedupProbeFailing (live lane failures >0/15m; 15m); ClickHouseRollupShadowDisagreeing (>5 % of ≥10/1h; 0s); ClickHouseReadGuardTripped (==1; 10m); ClickHouseRawScanShareHigh (>30 % unavailable share, >0.01/s; 0s); ClickHouseExistenceProbeFailing (non-live lanes >0/15m; 15m); ClickHouseAthSeedErroring (>0/15m; 15m); ClickHouseAthRawReadFailing (>50 % of ≥20/1h); ClickHouseAthLedgerFailing (>10/15m); ClickHouseTradesRecentSchemaFailed (`ch_schema_ok{migration="trades_recent"}==0`; 10m); ClickHouseTradesRecentFallbackHigh (>20 % of ≥10/30m); ClickHouseWriterStalled (no trades insert >120 s); **ClickHousePartsPerHourHigh** (`clickhouse:parts_created:rate15m*3600 > 20000`; 30m); **ClickHouseTimeoutsHigh** (`clickhouse:timeouts:increase6h > 300`; 0s); ClickHouseSettingConstraintViolations (Code 452 >0/1h). All warning.
  - `ALR` group `trenchers.clickhouse.burn`: ClickHouseQueryBurnRegression (shape 1h read_bytes >3× 7d p95 and >50 GiB); ClickHouseBurnLedgerStale (>4h); ClickHouseBurnLedgerFailing (≥5 failed/30m, 0 written/2h); ClickHouseBurnLedgerBacklogStuck (missing_hours never 0 for 6h); ClickHouseBurnLedgerEmpty. All 0s, warning.
  - `ALR` Loki: ClickHouseCandlesBackfillFailing (failed day lines and no seeded day in 1h).
  - `MAL` `trenchers.datastores`: ClickHouseDown (`kube_statefulset_status_replicas_ready<1`; 2m; critical, pager call). `trenchers.capacity`: PersistentVolumeCriticallyFull (clickhouse-data-* <8 % free; 5m; critical); DatastoreVolumeCriticallyFull excludes clickhouse PVCs.
  - `MAL` `trenchers.clickhouse`: ClickHouseMaxPartsRatchet (`min_over_time(MaxPartCountForPartition[2h])>500`; warning); ClickHouseMaxPartsPerPartitionCritical (>1500; 5m; critical push); ClickHouseDelayedInserts (>0/5m; push); ClickHouseRejectedInserts (>5/2m; critical call); ClickHouseFailedInsertQueries (>5/10m; 5m; critical); ClickHouseMemoryNearCap (MemoryTracking/20e9 >0.9; 5m); ClickHouseDiskFull24h (predict_linear <0 and <32 GiB free; 30m); ClickHouseOldPartitionRowsShed (shed_historical >0/15m); ClickHouseLowInsertBatchRows (<1000 rows/INSERT; 15m); ClickHouseMemoryLimitExceeded (>50 Code 241/15m) / …Storm (>500; critical); ClickHouseNotEnoughSpace (>0/15m) / …Storm (>500; critical); ClickHouseQueryTimeouts (>50 Code 159/15m) / …Storm (>500; critical); ClickHouseMetricsTargetDown (up==0; 5m); ClickHouseMetricsScrapeAbsent (absent; 10m).
  - `MAL` `trenchers.clickhouse.freshness` (tier app): ClickHouseTableStaleTrades (>300 s; critical); …Creates (>1h); …Graduations (>6h); …HolderSnapshots (>2h); …HolderState (>2h); ClickHouseTableHolderStateNeverWritten (absent 30m); …Cohorts (>24h); …Coverage (>24h); …Transfers (>6h while a producer lane on); ClickHouseDataFrontierFallingBehind (deriv >1.2 h/day and age >1h; 2h); ClickHouseDataFrontierMissing (absent 1h); …Watermark (>15m while gap_heal on); …WalletTransfers (>6h).
  - `MAL` `trenchers.clickhouse.node`: ClickHouseIoPressureHigh (IO-PSI >0.4; 15m); ClickHouseCpuPressureHigh (>0.6; 15m); ClickHouseCpuThrottled (>25 %; 10m); ClickHouseMemoryPressureHigh (>0.15; 10m) / …Critical (>0.4; 5m; critical); ClickHouseContainerNotReady (2m; critical call); ClickHouseRestarted (>0/15m); NodeDiskLatencyHigh / NodeDiskSaturated.
  - `MAL` others: IndexerChFlushErrors (`st_indexer_ch_flush_errors_total` >0/15m); ContainerMemoryNearLimit explicitly EXCLUDES the clickhouse container.
  - `BAL` `trenchers.clickhouse.backup` (blind today): ClickHouseBackupStale (no remote finish >2h; 15m); ClickHouseBackupNeverSucceeded (scrapeable 3h, finish 0; critical); ClickHouseBackupFailed (>0/3h); ClickHouseBackupDeleteFailed (>0/6h); ClickHouseBackupMetricsTargetDown (10m); ClickHouseBackupTargetAbsent (15m; "expected until Phase 0b").
  - Other files: IngestLedgerRowsDropped (consistency-alerts), TraderAggregatesUnconfigured (pricing-telemetry), LabdFenceRefused (st-labd, lab CH).
- **Recording rules** (`RUL`, group `trenchers.clickhouse.workload`, 1m): `clickhouse:blob_read_bytes:rate1h/rate5m`, `blob_get_object:rate1h`, `blob_upload:rate1h`, `cache_read_bytes:rate1h`, `cache_byte_hit_ratio:1h`, `cache_evicted_bytes:rate1h`, `selected_rows:rate5m`, `read_compressed_bytes:rate5m`, `select_queries:rate5m`, `failed_select_queries:rate5m`, `selected_rows_per_select:5m`, `timeouts:rate1h`, `timeouts:increase6h`, `memory_limit_exceeded:increase6h`, `parts_created:rate15m` (InsertedCompactParts+InsertedWideParts), `inserted_rows_per_insert:5m`, `inserted_rows:rate5m`, `merged_uncompressed_bytes:rate1h`, `merged_rows:rate1h`, `merge_row_amplification:1h`, `data_disk_busy:ratio10m`, `data_disk_read_iops:rate5m`, `data_disk_write_iops:rate5m`, `data_disk_throughput_bytes:rate5m`, `disk_free_slope_bytes_per_day:7d`, `disk_days_to_full:7d`; group `trenchers.clickhouse.datafreshness`: `clickhouse:data_age_seconds`, `insert_age_seconds`, `data_behind_insert_seconds`, `data_slots_behind_frontier`; group `trenchers.resource.pressure` (5m): 11 `psi:pressure_ratio:rate5m{scope,resource,kind}` rules.
- **Grafana** "ClickHouse — Workload" (uid `clickhouse-workload`, 43 panels, 7 rows incl. burn history); node dashboard chpoole4; services dashboard "ClickHouse up".
- **Prod indexer CH-related pins** (`IMAN` main): see §A.2 table; plus `ST_RESUME_FROM_SLOT=0` (kill switch; no R12 replay filter armed on prod, `REM` §11f), `ST_RESUME_FROM_FRONTIER=1`, `PRO_TRADER_REFRESH_SECS=21600`, `TRADE_BACKFILL_MAX_INFLIGHT=1` / `TX_BUDGET=60` / `MAX_SIG_PAGES=30`, `CH_MINT_DAILY_BACKFILL=0`, `TRADER_PNL_BACKFILL=0`, `CH_MINT_PRICE_SUMMARY_BACKFILL=0`.

---

## E. Hand-run / human-only steps still pending on prod

1. **Phase 0b backups** (`BKP` §4-5, §7; `REM` §12; `TGT` §13): `az storage container create ch-backups` on `trenchchcold`; SOPS secrets `CH_BACKUP_API_USER/PASSWORD` in `trenchers-secrets` and `ch-backup-api-auth` in `monitoring-secrets.enc.yaml`; change window: `az … --enable-delete-retention 14d --enable-container-delete-retention 14d --enable-versioning`; `kubectl delete statefulset clickhouse --cascade=orphan` + `kubectl apply -f k8s/frankfurt/data/clickhouse.yaml` + roll pod (2/2); verify both `backup/` and `object_disks/` prefixes exist; first prod-backup restore drill into staging; nightly PVC snapshot. Until then `RUN` says take an `az snapshot create` before any CH restart.
2. **0092 re-sort window** (`RSR`; `CHK` §4.3 D7; `TGT` §14): prereqs = backups + drill, Phases 1-3 ≥7 d green (disk busy <35 %, timeouts <300/day), ≥150 GiB free (met: 277.86 GiB), book 8 h; prove `EXCHANGE TABLES` keeps MVs on 24.8 with scratch tables; decide the 171 two-mint keys; `SYSTEM STOP MOVES`; copy per partition oldest-first with `OPTIMIZE … FINAL` then `MOVE PARTITION … TO VOLUME 'cold'`; writer pause (scale st-indexerd to 0) → delta → `EXCHANGE` → `kubectl set env CH_TRADES_MINT_ORDERED=1` inside the pause → same-day manifest PR; keep `trades_v2` 7 clean days then `DROP` (raise `max_table_size_to_drop`). Phase 4 `transfers` compaction rehearsal first.
3. **0093 trades_recent three boots** after D7: manifest `CH_TRADES_RECENT=1` → `kubectl set env CH_TRADES_RECENT_SEED=1` one boot → manifest `CH_TRADES_RECENT_READ=1` (`CHK` §4.3 D8; `IMAN` comments).
4. **Fee-gate repair** (`CHK` §6; `IDX` §0022; `TGT` §8.2), ~2 h off-peak, backup <1 h old: PR A `CH_MINT_DAILY_READ=0`; hand `ALTER TABLE pulse.mint_daily_mv MODIFY QUERY … >= '2026-08-14'`; PR B `CH_MINT_DAILY_CUTOVER=2026-08-14`, `CH_MINT_DAILY_BACKFILL=1`, `CH_MINT_DAILY_REBUILD_DAYS=<22 days: 15 pre-epoch + 08-07..08-13>`; PR C re-open read.
5. **ATH summary D5a/D5b**: `kubectl set env CH_MINT_PRICE_SUMMARY_BACKFILL=1` one boot off-peak; copy `completed_at_unix` into `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX` by manifest PR (now optional since #2683) (`CHK` §4.3; `IMAN` :775-782).
6. **ZERO flip**: one-line PR `CH_ZERO_AUTHORITATIVE=1` after 2026-10-05 22:49 UTC with `zero_vs_raw` `agree` moving and `disagree` flat (`CHK` §4.3 D3).
7. **Confirm `candles_1m` backfill/reseed completion** via the three queries in `IDX` (not recorded); owner requeue scripts `scripts/candle-0122-requeue-recent.sh`, `scripts/candle-main-pool-requeue-recent.sh` (`CDL`).
8. **Profile adoption PR**: two CH users bound to `st_interactive`/`st_background`, repoint callers, lower `<default>` `max_memory_usage_for_user` 12e9 → 6e9 in the same change, add `<min>1</min>` to `<default>` constraints, mirror to staging (`MAN` ADOPTION; `TIER` §13.5).
9. **Phase 4** `transfers` cold compaction under `STOP MOVES`; **Phase 6** cache mode/size rule + 24.12 LTS upgrade (full backup first per `BKP` §9); **Phase 7** 2×/5× replay on staging (`REM` §12; `TGT` §17).
10. **Observability**: prod Grafana ClickHouse datasource (`grafana_ro` SOPS secret); `system.parts` SQL exporter; add `SelectedParts` to `ops.ch_query_shapes_hourly` (`OBS` §6; `TGT` §19).
11. `wallet_transfers` `MATERIALIZE TTL` for pre-0044 parts (`TIER` §5.2); decide 0021 provision-or-delete (`SFA` §20).
12. Re-check `st_heap_live_bytes` plateau on prod (`REM` §12) — superseded by F-100 (memory 0.905 of 20 GiB, cause unmeasured).
13. Drop the obsolete `SPV` static-PV manifest or update it (32Gi vs 512Gi) — doc drift only.
14. Revisit `move_factor 0.10` now that the P20 trigger is ~51 GiB (`MAN` storage.xml SCALING NOTE).

---

## F. Target architecture (09-18) and the reviewer's objections (≈20 lines)

**`TGT` (2026-09-18, READY WITH CONDITIONS; supersedes `AUD` recommendations and the 0048 draft):**
1. Root cause: `pulse.trades` is laid out for the 3/day slot catch-up, not the 114 k/day `WHERE mint=?` reads; every layer above was built to survive that layout (§1).
2. Re-sort alone is insufficient: `transfers` (already mint-first) proves one granule per part → parts touched 210 → 1,600, Blob GETs up; layout pays only with bounded reads + cold compaction to one part per partition (§1.1, §6.3, §22).
3. Target DDL: `ORDER BY (mint, slot, signature, event_index)`, daily partitions, ReplacingMergeTree(block_time), drop `idx_mint`, keep `idx_trader`, add `idx_slot minmax`, `signature` ZSTD(1) if ≥1.15×, TTL 60 d to cold, dedup window 1000 (§10.1). No `trades_recent` in `TGT` (0093 came from the ft-1 rehearsal regressions, `RSR` §5.3).
4. Rollups (`mint_daily`, candles, `trader_pnl_daily`, `mint_price_summary`) are the authoritative fast path; "the defect was trust, not absence"; explicit answer states NONZERO/ZERO/UNKNOWN/INCOMPLETE/ERROR with age window `max(2×flush, 30 s)`, 1 % shadow, auto-disable >3/day (§8, §21).
5. Bounding contract `mint = ? AND slot >= create_slot [AND slot <= mint_daily.max_slot for dormant]` + `block_time >= created_at − 10 min`; durable coverage probe stays unfloored; ops/AI lane unbounded (§9).
6. Writer: 5 s firehose / 30 s status flush → parts 931 k → ~140 k/day, merges 556 → ~85 GiB/day; no async_insert/Kafka (§11).
7. Storage levers in order: bytes never read → cheaper cold reads → residency; keep 45 GiB cache now, later `3 × daily cold touched set + 5 GiB` (20-60 GiB); keep Hot LRS, 60 d boundary, P20, ≥110 GiB free; fix 25 ms per-GET init after 24.12 (§12).
8. Backups first: sidecar hourly/daily to `ch-backups`, soft delete 14 d + versioning, nightly PVC snapshot, quarterly drill; a hard gate before any rewrite (§13, §24).
9. Phases: 0a obs (done) → 0b safety → 1 quick wins (cancel-on-close, fee-free counters) → 2 ZERO + bounds (14 d shadow) → 3a ingestion → 3b fee gate + ATH → 4 transfers compaction → 5 re-sort (0048→0092) → 6 cache/24.12/bucket-partition rollups → 7 scale replay (§17).
10. Expected: Phase 2 unbounded calls 114 k → <5 k/day, timeouts <100/day; Phase 3a parts <2.5/s, amplification <10×; Phase 5 rows-read/row-out <1,000, Blob GETs <2/s, disk busy <0.25; cost ~$215 → ~$190/mo, "the Blob bill was never the problem" (§16-18).
11. Rejected: bigger SSD/cache, 90 d+ hot window, disabling TTL, re-sort without bounding, 0036 projection, bloom retune, replicas/distributed, Kafka, raising `max_execution_time`, monthly partitions, deleting history (§22). Scale: 2× → P30/45 d; 5× → E8; 10× → E16/second node; shard not before 10× (§15).

**`SFR` (2026-09-16) reviewing `SFA` (09-05): REQUIRES REDESIGN** — "its central causal claim is not true of the workload running today, its objective is mis-specified, and two recommendations would make the system worse":
12. Baseline stale 7×: Blob 648 GB/day in `SFA` vs 4.81 TB / 3.40 M GETs measured; step on 09-08 from the bundler rule (§A.1).
13. Attribution wrong: bundle-block scan = **79.5 %** of Blob bytes, `rebuild_counters` 8.5 %, coverage probe 0.1 %; young-mint scans cost SSD/latency (~5.8 TiB/day, 19 query-h) not Blob; Blob bytes come from **old mints** (55 % ≥60 d, 44 % 41-60 d stranded) (§A.2-A.3).
14. Objective mis-specified: Hot tier GETs ≈ $1.50/day; real costs are 2,708 timeouts/day (24 query-h wasted, 73 % of Blob bytes), unsettled cohorts, a 100 %-failing classifier, a saturated SSD, 86 k parts/day per MV table (§A.4).
15. **150 GiB cache UNSUPPORTED/UNSAFE**: background lane bypasses cache (98.6 % of Blob bytes), interactive admitted 68 MiB; capacity model omitted `transfers` (~90 GiB) → would cross the `move_factor` line; ceiling ≈ 95-98 GiB; keep 45 (§A.5, §E).
16. Harmful recommendations: "stop the heal loop" would stop the only `transfers` writer (live ingestion dead since 08-21); rejecting re-heat of stranded 77 GiB dismissed the cheapest lever (§A.6).
17. New findings: **retry storm** — ~50 mints with ≥7 runs/day = 1.7 TB/day (40 % of Blob), worst mint 125 failed runs / 568 GB, no failure backoff; legacy cohort re-derivation wave (3.08 M rows); lane-blind heavy readers; write path ignored (1 s flush) (§D, §G).
18. Rollup-zero `on` unsafe as specified (commit-visibility window, MV failure, pre-cutover mints) → needs re-probe + age-bucketed shadow; floors are an SSD lever, not Blob (§H.1-H.2).
19. The sort key rejection in `SFA` §23 is "the missing structural fix": cost of `WHERE mint=?` ∝ parts × bloom FP × granularity, not mint size; projection 0036 superseded (§J, §M8, §H.4).
20. **No backups = P0** ("RPO infinite, RTO undefined"; losing the PVC loses cold addressability) (§I). Corrected lever order: backoff + size gate → fee-free counters → writer batching → rollup-zero/floors → re-sort (§M1). Verdict: it "optimises a quantity whose cost is about $45/month while the workload's actual costs go unaddressed" (§Q).

`DP` (09-14/15) end-state (multi-chain, `trades_v2 ORDER BY (chain, mint, block_time, event_id)`, 1 shard × 2 replicas + Keeper, chproxy, per-workload users, native `BACKUP TO AzureBlobStorage` into a separate account, 30 d hot → 180 d warm → Parquet) is not reconciled with `TGT` on hot window, partition scheme or sort key; both agree on mint-first, rollups first, backups first, 5 s batching, no sharding (`DP-CH` §3, §5; ADR-005/010/014).

---

## G. Contradictions / doc drift to be aware of (newer named)

1. ClickHouse version: `REM` §0 "25.3, 2 CPU/8 GiB, PVC 128 Gi" is **ft-1**; prod is 24.8.14.39 / 4 vCPU / 24Gi / 512Gi (`MAN`, `AUD`). Lab in `trenchers` is Altinity 25.3.8 (`LAB`).
2. `TERMINAL_ATH_SUMMARY_READ`: `REM` §14 and `CHK` §9 say OFF on prod (09-21); `IMAN` on main pins `1` (#2683 merged 09-26). **Manifest is newer.**
3. `candles_1m` backfill "dead since 09-13": true 09-10/13 → 09-19; alive by 09-21/22 seed and confirmed alive 09-30 (`S4` §1.3). **`S4` newest.**
4. `trades_v2` on prod: never existed; "drop after 09-26" was ft-1 (`REM` §12; `S4` §1.3).
5. `trades` hot TTL: `TIER` 30 d (July) vs `AUD`/`CAT`/`S4` 60 d (0040 manual). **Sept docs newer.** `transfers`: `S4` says 30 d; `SFR` says the 60 d ALTER is unapplied — consistent (still 30 d).
6. Backups "fixed by #951" (`CTX` 07-26) / "real backups exist" (`TIER` §7) vs never deployed (`BKP` 09-20, `AUD`, `REM` §11e). **Sept docs newer.** Retention 28 vs 180 remote: 180 (`MAN`, `BKP` §2); `BKP` §11 stale.
7. Re-sort migration number: `AUD` §11 says 0048; renumbered 0092 (`RSR`, `0092_*.sql`, `REM`). Key `(mint, block_time, …)` in `RDY`/`CTX` vs `(mint, slot, …)` in `TGT`/0092. **0092 newest.**
8. Timeout gates: `CHK` uses <25/6 h (§4.2), <100/day (§4.3 D2), <300/day (§7), alert >300/6 h (§10) — four bars in one doc.
9. Rollup gate: `CHK` §4.4 "shut today on 37 drift days" (undated) vs status line 09-20 open. **Status line newer.**
10. Cold set size: `RDY` 74.8 GiB; `RUN`/`BKP` ~55 GiB; `AUD`/`S4` 138.4 GiB trades + 22-37 GiB transfers (160.5 GiB objects). **`S4` newest.**
11. Unlaned lane = "st-api point lookups" (`AUD`) vs mostly st-indexer reads without SETTINGS (`CAT` §1.3). **`CAT` newer.** `S4` §1.5: 99.6 % of `trades` bytes are st-indexerd.
12. `IDX` env table still says `TERMINAL_CANDLE_1M_READ` default off / trust var unset, and its `pulse.trades` DDL block shows a 30 DAY DELETE TTL — stale vs `IDX` ladder section, `CDL`, `IMAN`.
13. `C1M` says the 1m read flag is absent on prod (08-14) — stale vs `IDX` (on since 08-20).
14. Memory index note "Blob = bundle scan 79.5 %, retry storm, 150 GiB cache" is `SFR` (09-16); `AUD` (09-16) attributes the Blob peak to the same shape (1,001 GiB/day + 2,900 on timeouts); `CAT` (09-19) says bounded since 09-19 09:00.
15. `SPV` (32Gi static PV) and `docs/COST.md` (128 GB disk) vs `MAN` 512Gi P20. **`MAN` newer.**
16. Sidecar resource comment in `MAN` still sized for a 2 vCPU/8 GiB node (stale after 08-20).
17. `LAB` header vs §10/§14 disagree on whether the test-lab DDL was applied (production lab applied 09-29; test lab outstanding).

Files that do not exist: `architect/clickhouse-production-architecture-2026-09-16.md` (referenced by `TGT` header and `architect/README.md`; the content is `AUD`).
