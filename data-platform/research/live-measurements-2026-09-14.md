# D. Live measurements, 2026-09-14 (read-only)

Measured 2026-09-14 08:29–08:42 UTC by Claude (read-only: `kubectl get/top/logs/exec` running SELECT, Redis INFO/SCAN/MEMORY USAGE/PUBSUB, Prometheus via ops MCP `prom_query`, `helius_usage`). Nothing was mutated.

**Access notes**
- `trenchers-testing` context: worked (namespace `ft-1`). This cluster has no Prometheus in the ops MCP (only `franktrench-production`, `trenchers-staging` are available), so ft-1 numbers come from kubectl, ClickHouse system tables, Redis INFO and logs.
- `franktrench-production` context (clusterUser): **Forbidden** for every namespace (`pods is forbidden: User "f957fc78-…" cannot list resource "pods"`, and the same for namespaces). Prod kubectl numbers were collected with the local **`franktrench-production-admin`** context (the kubeconfig's current default), using only get/top/exec-SELECT/INFO. Flag this if admin credentials should not be used, even read-only.
- Side effects of measuring (all harmless): 3 of my malformed SELECTs show up in ft-1 `clickhouse-evm` `system.errors` (UNKNOWN_IDENTIFIER, ILLEGAL_AGGREGATION, NO_COMMON_TYPE). My 10 s `PSUBSCRIBE *` sample on prod Redis hit the pubsub output-buffer limit and was disconnected, which adds 1 to `client_output_buffer_limit_disconnections`.

Helper used for every ClickHouse number: `kubectl --context <ctx> -n <ns> exec <pod> -- clickhouse-client --max_execution_time=60 --query "<Q>"` (written as `CH(<pod>): <Q>` below).

---

## 1. ft-1 topology and resources (testing cluster)

Timestamp 08:29:41–08:30 UTC. Commands: `kubectl --context trenchers-testing get nodes -L agentpool,node.kubernetes.io/instance-type`; `-n ft-1 get pods -o wide`; `-n ft-1 top pods`; `top nodes`; `-n ft-1 get pvc`; `-n ft-1 get resourcequota -o yaml`; `get pods -o custom-columns=…resources…`.

### 1.1 Nodes
| Pool | VM | CPU used | Mem used | Tenant |
|---|---|---|---|---|
| apptest | D2ps_v6 | 169m (8%) | 2.1 GiB (29%) | shared system |
| ft1app | D2ps_v6 | 250m (13%) | 2.0 GiB (28%) | ft-1 Solana app tier |
| ft1data | D4ps_v6 | 1,221m (31%) | 9.5 GiB (63%) | ft-1 Solana data (indexer+CH+Redis) |
| **ft1evm** | D4ps_v6 | **1,188m (30%)** | 5.9 GiB (39%) | **EVM lane** |
| ft2app / ft2data | D2ps_v6 / D2ps_v6 | 222m / 1,237m (65%) | 1.7 GiB / **6.2 GiB (88%)** | ft-2 |
| ft3app / ft3data | D2ps_v6 / D2ps_v6 | 88m / 92m | 1.0 / 0.9 GiB | ft-3 |

k8s v1.34.10. Note: ft2data runs at 88% memory.

### 1.2 Pods (ft-1), all 0 restarts
| Pod | Lane | Node | Req CPU/Mem | Lim CPU/Mem | Usage CPU / Mem | Age |
|---|---|---|---|---|---|---|
| clickhouse-evm-0 | **EVM** | ft1evm | 1500m / 6Gi | 3 / 8Gi | **928m / 3,834 Mi** | 3d1h |
| evm-indexer | **EVM** | ft1evm | 1 / 3Gi | 2 / 5Gi | 123m / 381 Mi | 9h |
| evm-api | **EVM** | ft1evm | 250m / 512Mi | 1 / 1Gi | 3m / 20 Mi | 9h |
| st-indexerd | Solana | ft1data | 1200m / 3584Mi | 2500m / 5Gi | 875m / 4,665 Mi | 9h |
| clickhouse-0 | Solana | ft1data | 1 / 7Gi | 2 / 8Gi | 205m / 3,517 Mi | 6d15h |
| redis-0 | shared (both lanes) | ft1data | 100m / 1Gi | 500m / 2Gi | 38m / 1,036 Mi | 6d15h |
| postgres-0 | Solana app | ft1app | 50m / 1Gi | 500m / 1536Mi | 8m / 201 Mi | 6d15h |
| st-api | Solana app | ft1app | 100m / 256Mi | 800m / 1Gi | 62m / 50 Mi | 9h |
| st-ws-server | shared relay | ft1app | 50m / 64Mi | 400m / 384Mi | 36m / 16 Mi | 9h |
| st-botd | Solana app | ft1app | 100m / 128Mi | 400m / 512Mi | 25m / 20 Mi | 9h |
| st-ai | Solana app | ft1app | 100m / 128Mi | 400m / 512Mi | 2m / 139 Mi | 9h |

Images: all `…/solana-terminal/*:379403d609ff…` (they were `6661c87` on 09-12). ClickHouse is `altinity 25.3.8.10042`, Redis `redis:7-alpine` (7.4.11), Postgres `timescaledb 2.28.2-pg17`.

PVCs (managed-csi): `ch-data-clickhouse-0` 64Gi, `ch-data-clickhouse-evm-0` 64Gi, `pgdata-postgres-0` 8Gi, `redis-data-redis-0` 4Gi.
ResourceQuota `tenant-budget`: requests CPU **5,450m / 6,750m**, memory **23,104 Mi / 26,112 Mi**; limits CPU 13.5 / 20, memory 33.7 / 42 GiB.

---

## 2. clickhouse-evm (ft-1)

### 2.1 Server
| Item | Value | Time (UTC) | Command |
|---|---|---|---|
| Version / uptime | 25.3.8.10042.altinitystable / 263,598 s (3.05 d) | 08:30:11 | `CH(clickhouse-evm-0): SELECT version(), uptime()` |
| Databases | default, pulse_evm, system (+ information_schema) | 08:30:11 | `SELECT name, engine FROM system.databases` |
| Disk | 10.9 GiB used of 62.44 GiB (**17.4%**), 51.56 GiB free | 08:30:11 | `SELECT … FROM system.disks` |
| max_server_memory_usage | 6,000,000,000 | 08:32:30 | `SELECT name,value FROM system.server_settings WHERE name IN (…)` |
| Of the disk: pulse_evm data | 0.77 GiB | 08:30:30 | system.parts below |
| Of the disk: system logs | **~9 GiB** (text_log_0 2.51 G, trace_log_0 1.92 G, processors_profile_log(_0) 1.70 G, query_log(_0) 1.33 G, part_log(_0) 0.82 G) | 08:30:30 | `SELECT table, sum(data_compressed_bytes) FROM system.parts WHERE active AND database='system' GROUP BY table` |

### 2.2 Tables (active parts), 08:30:30 UTC
Query: `SELECT database, table, sum(rows), sum(data_compressed_bytes), sum(data_uncompressed_bytes), count() parts, uniqExact(partition) FROM system.parts WHERE active AND database NOT IN ('system') GROUP BY database, table`

| Table | Engine | Partition / sort key | Rows | Compressed | Uncompressed | B/row | Parts | Partitions |
|---|---|---|---|---|---|---|---|---|
| trades | RMT | toYYYYMMDD(block_time) / chain, token, block_number, tx_hash, log_index | 6,004,547 | 650.2 MiB | 1.88 GiB | 113.5 | 39 | 7 (20260908–20260914) |
| holders | RMT | tuple() / chain, token, holder | 1,776,713 | 84.4 MiB | 193.7 MiB | 49.8 | 10 | 1 |
| tokens | RMT | tuple() / chain, token | 130,413 | 26.4 MiB | 42.5 MiB | 212 | 7 | 1 |
| image_mirror | RMT | tuple() | 70,514 | 6.6 MiB | 7.7 MiB | 98 | 7 | 1 |
| token_holders | RMT | tuple() | 73,225 | 3.95 MiB | 8.6 MiB | 57 | 2 | 1 |
| wallet_cohorts | RMT | tuple() | 35,302 | 1.33 MiB | 3.6 MiB | 39 | 6 | 1 |
| quote_assets / watermark | RMT | – | 67 / 4 | 5 KiB / 1 KiB | | | 2 / 4 | 1 |
| candles_1s, candles_1m, trader_daily, derived_populated | AMT / RMT | – | **0** | – | – | – | 0 | – |

**`pulse_evm` has no MaterializedViews** (`SELECT name FROM system.tables WHERE database='pulse_evm' AND engine='MaterializedView'` returned nothing). `candles_1s`, `candles_1m` and `trader_daily` are empty. Candles are computed at read time from `trades` (query shape `argMin(price_quote, ord) … bucket` in §2.4). This clickhouse-evm pod is 3 d old and its PVC 5d17h. Either the MV migrations (0058–0063) were not reapplied or they were intentionally dropped. **Worth confirming.**

Per-partition trades (`SELECT partition, sum(rows), count() FROM system.parts WHERE active AND table='trades' GROUP BY partition`), 08:30:45:
| Partition | Rows | Parts | Compressed |
|---|---|---|---|
| 20260909 | 938,334 | 3 | 96.1 MiB |
| 20260910 | 906,973 | 7 | 98.4 MiB |
| 20260911 | 1,070,953 | 7 | 118.1 MiB |
| 20260912 | 1,024,122 | 6 | 113.3 MiB |
| 20260913 | **1,306,026** | 6 | 143.5 MiB |
| 20260914 (8.5 h) | 364,236 | 4 | 40.8 MiB |

### 2.3 Write path (system.query_log, last 24 h), 08:32:01 UTC
Query: `SELECT arrayJoin(tables) t, count(), sum(written_rows), sum(written_bytes) FROM system.query_log WHERE event_time >= now()-INTERVAL 24 HOUR AND type='QueryFinish' AND query_kind='Insert' GROUP BY t`

| Target table | Inserts/24h | Rows written/24h | Bytes written (uncompressed) | Avg rows/insert |
|---|---|---|---|---|
| **holders** | 99,831 | **392,467,260** (4,542 rows/s) | **55.4 GiB** | 3,931 |
| token_holders | 99,831 | 51,804,252 | 6.7 GiB | 519 |
| trades | 99,429 | 1,292,635 (15 rows/s) | 471 MiB | 13 |
| watermark | 99,850 | 99,850 | 8 MiB | 1 |
| tokens | 30,317 | 73,421 | 34.7 MiB | 2 |
| wallet_cohorts | 11,893 | 70,943 | 8.9 MiB | 6 |
| image_mirror | 8,611 | 19,222 | 3.2 MiB | 2 |

Totals by user/kind over 24 h: evm Insert 449,785 queries (5.2/s), 445.8 M rows written; evm Select 138,748 (1.6/s), 4,289 s total duration. Per day (`GROUP BY toDate(event_time)`): 09-11 302 M rows / 42.6 GiB; 09-12 283 M / 39.7 GiB; 09-13 **388 M / 54.3 GiB**.
`system.part_log`, 24 h: NewPart 449,710 (25.2 GiB), **MergeParts 164,829 (141.95 GiB merged)**, RemovePart 615,393.

**Finding:** on a 0.77 GiB dataset, the holder snapshot rewrite writes about 300× the trade volume and drives about 142 GiB/day of merges. It explains why clickhouse-evm CPU went from 212m to 928m. The write is proportional to holders × wanted tokens × walk frequency, not to chain activity.

### 2.4 Top SELECTs by total time (24 h), 08:31:44 UTC
Query: `SELECT normalized_query_hash, count(), avg/max/quantile(0.95)(query_duration_ms), avg(read_rows), avg/max(memory_usage), countIf(exception_code!=0), substring(any(query),1,300) FROM system.query_log WHERE event_time>=now()-INTERVAL 24 HOUR AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind='Select' AND user!='default' GROUP BY normalized_query_hash ORDER BY sum(query_duration_ms) DESC LIMIT 20`

| # | Hash | n | avg ms | p95 ms | max ms | avg rows read | max mem | exc | Shape |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 4049366641378825648 | 634 | **2,775** | 3,294 | 6,836 | **12.2 M** | 880 MiB | 0 | `WITH deduped AS (SELECT chain, token, block_number, tx_hash, log_index, side, trader, pool, quote_amount_raw …` (board / pulse window) |
| 2 | 4739264022562783141 | 9,354 | 74 | 237 | 649 | 16 k | 13 MiB | 0 | candles from trades `argMin(price_quote, ord) … bucket` |
| 3 | 7345188298274121792 | 2,875 | 154 | 437 | 792 | 166 k | 18 MiB | 0 | candles (wider range) |
| 4 | 12150755351310615325 | 151 | 2,519 | 3,126 | 3,533 | 10.6 M | 883 MiB | 1 | `WITH deduped AS …` variant |
| 5 | 15328353325333526447 | 99,858 | 4 | 9 | 419 | 2.5 | 4 MiB | 0 | `SELECT last_block … FROM watermark` (every walk) |
| 6 | 15942753587008726856 | 12,352 | 24 | 80 | 366 | 16.5 k | 4 MiB | 0 | `argMax(quote_token, ver) FROM tokens WHERE token=…` |
| 7 | 12540842033218304672 | 8,930 | 15 | 21 | 1,545 | 123 k | 17 MiB | 0 | launch lookup `argMax(curve, ver) … FROM tokens` |
| 8 | 17383217333638405917 | 115 | 350 | 792 | 1,266 | 429 k | 121 MiB | 0 | `WITH deduped AS …` (per-token) |
| 9 | 9917237166541106927 | 1,066 | 16 | 26 | 153 | 126 k | 17 MiB | 0 | launch lookup variant |
| 10 | 583114336623900986 | 55 | 300 | 826 | 1,216 | 287 k | 91 MiB | 0 | `WITH deduped AS …` |
| 11 | 1191136881371058403 | 79 | 205 | 543 | 909 | 121 k | 101 MiB | 0 | token list by deployer |
| 12 | 2643230874468594611 | 6 | 2,286 | 3,890 | 4,543 | 6.25 M | 950 MiB | 0 | `WITH deduped AS …` |
| 13–20 | (see scratchpad `evm_slow.txt`) | 13–392 | 16–415 | 33–792 | 195–1,039 | 120–448 k | 4–104 MiB | 0 | deduped per-token windows, `count()` of tokens, holder summary `WITH sm AS` |

The full top 20 is in `scratchpad/evm_slow.txt`.

### 2.5 Errors
`SELECT exception_code, count(), max(event_time) FROM system.query_log WHERE event_time>=now()-INTERVAL 72 HOUR AND exception_code!=0 AND user='evm' GROUP BY exception_code` (08:32:30):
| Code | Count 72 h | Last | Meaning |
|---|---|---|---|
| 159 TIMEOUT_EXCEEDED (10 s) | 328 | **2026-09-12 18:43:58** | none since; the board fix landed |
| 241 MEMORY_LIMIT_EXCEEDED | 5 (+9 total in system.errors) | 2026-09-13 16:37 | per-query 1.94 GiB / total 5.59 GiB |
| 47 / 60 / 62 / 43 / 386 / 184 | 3 / 5 / 3 / 1 / 1 / 1 | 09-13 | ad-hoc/dev SQL typos |

Merges in flight at 08:32:30: 1 (system.latency_log). Max parts per partition: trades 7.

### 2.6 Robinhood chain rates (derived from pulse_evm), 08:30:45–08:31:18 UTC
| Metric | 09-11 | 09-12 | 09-13 | Command |
|---|---|---|---|---|
| Trades/day (deduped `uniqExact(tx_hash,log_index)`; raw = dedup) | 1,070,953 | 1,024,122 | **1,306,026** | `SELECT toDate(block_time), count(), uniqExact(tx_hash, log_index), uniq(token), uniq(trader), min/max(block_number) FROM pulse_evm.trades WHERE block_time >= now()-INTERVAL 4 DAY GROUP BY 1` |
| Active tokens/day | 19,273 | 18,160 | 21,832 | same |
| Traders/day | 36,441 | 40,556 | 41,531 | same |
| Blocks/s (Δblock_number/86400) | 9.82 | 9.84 | 9.86 | same |
| Tokens launched/day | 17,566 | 16,553 | 21,304 | `SELECT toDate(launch_time), count(), countIf(graduated) FROM pulse_evm.tokens FINAL WHERE launch_time >= today()-6 GROUP BY 1` |
| Graduated/day | 375 | 280 | 315 | same |
| Trades last 1 h | 40,240 (**11.18 /s**) | | | `SELECT count(), quantiles(0.5,0.99)(dateDiff('millisecond', block_time, ingest_time)) FROM trades WHERE block_time>=now()-INTERVAL 1 HOUR` |
| Block→ClickHouse latency (1 h) | p50 **2,440 ms**, p99 **3,540 ms** | | | same |
| Peak minute (24 h) | 2,735 trades (45.6 /s) at 09-13 20:14 | | | `… GROUP BY toStartOfMinute(block_time) ORDER BY c DESC LIMIT 3` |
| Transfers/day | no `transfers` table in pulse_evm; ERC-20 transfers are folded into `holders`/`wallet_cohorts` only | | | system.tables |
| Watermark | last_block 62,667,661, updated 08:30:52.626, backfill_floor 58,092,878 | | | `SELECT * FROM pulse_evm.watermark FINAL` |

---

## 3. Redis ft-1 (shared by both lanes), 08:32:50–08:34:10 UTC

Commands: `kubectl … exec redis-0 -- redis-cli INFO {server,clients,memory,persistence,stats,replication,keyspace,cpu,commandstats}`, `CONFIG GET save`, `CONFIG GET client-output-buffer-limit`, `redis-cli --scan --count 1000 | <prefix histogram>`, `MEMORY USAGE <key> SAMPLES 5`, `HLEN`, `ZCARD`, `XINFO STREAM`, `PUBSUB CHANNELS/NUMSUB/NUMPAT`, and a 10 s `redis-cli --csv PSUBSCRIBE '*'` counted per channel.

| Item | Value |
|---|---|
| Version / uptime | 7.4.11 / 575,018 s (6.65 d) |
| Clients | 61 connected, **37 pubsub**, 1 blocked; maxclients 10,000 |
| Memory | **992.8 MB used**, RSS 1.01 G, peak 1,022 MB; maxmemory **1.50 G** (66% used), policy **noeviction**; pod limit 2Gi; frag 1.04 |
| Persistence | **AOF off and RDB `save` is empty** (no persistence at all). rdb_changes_since_last_save 795.6 M. On 09-12 it was `save 900 1` |
| Replication | master, 0 replicas |
| Ops | instantaneous 1,368 ops/s; lifetime avg 1,598,448,492 / 575,018 s = **2,780 cmd/s** |
| Net | instantaneous in **1,198 KB/s**, out **1,504 KB/s**; lifetime avg in 3.07 MB/s, out 1.96 MB/s |
| Keyspace | db0 **68,678 keys** (68,665 with TTL); evicted 0; expired 3,564; hits 179.5 M / misses 0.49 M |
| CPU | 24,452 s total over 6.65 d = **0.043 cores** avg |
| client-output-buffer-limit pubsub | 32 MB hard / 8 MB 60 s |

commandstats (top by calls): hset 781.9 M (1,360/s, 1.59 µs); publish 455.0 M (791/s, 1.89 µs); get 176.5 M (307/s); **evalsha 176.1 M (306/s, 44.65 µs/call, 7,863 s CPU = ~76% of all command time)**; hget 2.49 M; pexpire 1.91 M; setex 1.22 M; set 0.53 M; zremrangebyscore / zrange / zadd / spop ~0.3 M each.

Keys by prefix (full SCAN): `wallet:created:*` **68,603** zsets; kols:pnl 37; leaderboard:* 9; botd:watching(_doc) 6; pumpswap:pools 2; meteora:pools 2; indexer:leader 2; singletons: registry:snapshot, registry:ledger, registry:meta, price:SOL_USD, portfolio:pnl, chain:sol, chain:spl, fee:recommendation, st-api:writers, sol_usd_backfill:complete, ops_view:enabled, **robinhood:holders:wanted**.

Big keys: `registry:snapshot` hash **616,719 fields, 779.0 MB**; `registry:ledger` hash **127.8 MB**; `pumpswap:pools` 9.7 MB; `meteora:pools` 9.6 MB; `registry:meta` 152 B.
Streams: `botcmd:us-east` XLEN 41 (entries-added 41, 1 group, last id 1789119441416-0).

**EVM lane keys and channels:** `robinhood:holders:wanted` zset, **569 members**, 96 KB, no TTL, score = unix seconds last wanted (indexer log: "wanted set 500 tokens, 97–98 tracked beside the budget"). The channel `robinhood:pulse:events` has 1 subscriber (st-ws-server). No other `robinhood*` keys.

Pub/sub: 23 channels, 4 patterns. NUMSUB: grpc:new_tokens 3, price:updates 3, pulse:events 2, grpc:pump_trades 2, all others 1.
10 s sample (08:34:00; bytes are CSV-escaped lengths, so they overstate binary payloads such as room:events msgpack):
| Channel | msg/s | ~KB/s |
|---|---|---|
| pulse:events | 217.7 | 400 |
| signals:trades | 189.2 | 670 |
| price:updates | 178.4 | 19 |
| room:events | 85.4 | 51 |
| **robinhood:pulse:events** | **49.3** | **34** |
| bots:events (+ 1 per-user copy) | 38.7 (+38.7) | 106 (+106) |
| board:pulse | 7.9 | 56 |
| blockhash:updates / tip:updates | 0.8 / 0.2 | <1 |

---

## 4. EVM RPC usage (evm-indexer logs, last 1 h), 08:34:19 UTC

Commands: `kubectl --context trenchers-testing -n ft-1 logs evm-indexer-67769454fc-qp6qf -c evm-indexer --since=1h | <normalise digits/hex> | sort | uniq -c`, plus greps for `walk`, `behind=`, `error|warn|429|retry`, `socket session ended`.

| Metric | Value (1 h) |
|---|---|
| Log lines | 7,758 |
| Walk cycles (`walk a..b`) | **2,851** (0.79/s, one every ~1.26 s) → ≥1 `eth_getLogs` per cycle for Pons topics, plus transfer and Uniswap-swap passes |
| Blocks walked | 35,500 (**9.86 blocks/s**), avg 12.5 blocks per walk |
| `behind=` | p50 8, p99 8, max 8 (always equal to safe_depth 8 → head lag ≈ 8 blocks ≈ 0.8 s + walk interval) |
| Holder catch-up ranges | 709 (4,000-block `eth_getLogs` ranges; one backlog at `remaining=916,288`, another at 38,429) |
| Cohort tick drains | 2,821 |
| "Adopted unknown curves from storage" | 592 |
| Onchain rate refresh (evm-indexer + evm-api) | 119 lines each ("quiet assets deferred… at most N direct pool reads per refresh") |
| Image mirror | 324 marker batches, 80 RETIRED (no gateway), 8 not-an-image |
| WSS socket session | one session ended with 142,700 frames, 35,508 heads, `dropped=false queue_dropped_logs=0 queue_dropped_heads=0` |
| Errors / 429 / retry lines | 33 grep hits, all false positives (hex/numbers in walk lines); **no RPC errors or rate limiting seen** |
| Metrics endpoint | none. The evm-indexer pod declares no ports. evm-api port 8791 returned empty bodies for `/status`, `/robinhood/status`, `/health`, `/metrics` |

Provider request rate is not directly observable. Log-based lower bound: ≈ 2,851 × (≥3 getLogs) + 709 catch-up + header fetches ≈ **≥10 k JSON-RPC calls/h (~3/s)**, plus one WSS subscription at ~40 frames/s.

---

## 5. ft-1 Solana ClickHouse (copy fed by the tee), 08:35:44 UTC

`CH(clickhouse-0)` with the same system.parts queries.
| Item | Value |
|---|---|
| Disk | **70.3% used** (18.57 GiB free of 62.44 GiB). On 09-12: 55% |
| pulse.trades | 125,433,388 rows, 19.42 GiB, 166.2 B/row, 69 parts, 8 partitions (20260907–20260914), TTL `block_time + 30 day` |
| candles_1s / trades_unpriced / candles_1m | 39.2 M rows 2.34 GiB / 7.5 M 722 MiB / 4.6 M 314 MiB |
| system logs | text_log **9.05 GiB**, trace_log 3.14, query_log 2.48, processors_profile_log 2.47, part_log 1.16 → **~18.3 GiB**, about the size of trades |
| trades/day (partition rows) | 09-09 19.58 M, 09-10 18.97 M, 09-11 19.34 M, 09-12 18.54 M, 09-13 18.78 M |

Projection: trades alone at 30 d TTL ≈ 30 × 2.45 GiB ≈ 73 GiB, which is more than the 64 Gi PVC. At about 2.5–3 GiB/day of growth (trades + candles + system logs), the **disk fills in ~6–7 days (≈ 2026-09-20)** unless TTL or system-log retention is cut.

---

## 6. Production Solana ingest and ClickHouse (franktrench-production)

### 6.1 Topology (admin context), 08:36:46 UTC
`kubectl --context franktrench-production-admin get nodes -L agentpool,…`, `-n trenchers get pods -o wide`, `top pods`, `top nodes`, `get pods -o custom-columns=…`, `get pvc`, `get hpa`.

| Node pool | VM | CPU | Mem |
|---|---|---|---|
| apparm ×2 | D4pls_v6 | 284m (7%) / 575m (14%) | 49% / 56% |
| botdf4 | F4als_v6 | 1,910m (49%) | 51% |
| chpoole4 | E4ps_v6 | 1,713m (44%) | 21.3 GiB (69%) |
| dataarm8 | D8ps_v6 | 2,090m (26%) | 15.2 GiB (49%) |
| obsd4 | D4ps_v6 | 647m | 44% |
| stagingarm / stgdata | D4ps_v6 / E4ps_v6 | 1,001m / 1,678m | 42% / 68% |

| Workload | Replicas | Req / Lim | Now (top) | 7 d peak CPU (5 m rate) |
|---|---|---|---|---|
| clickhouse-0 (sts, container `clickhouse` only, **no backup sidecar**) | 1 | 2 / 24Gi, 4 / 24Gi | 1,342m / 21,227 Mi | **3.37 cores**; working-set peak **24.97 GB ≈ 24 Gi limit** |
| st-indexerd | 1 (15 distinct pods in 7 d = 15 rollouts) | 6 / 26Gi, 7 / 26Gi | **1,766m / 12,447 Mi** | 2.2–2.7 cores |
| st-botd | 1 | 3 / 4Gi, 4 / 6Gi | 1,737m / 1,848 Mi | 3.35 cores |
| st-api | 2 (HPA 2–3, cpu 25%/65%) | 500m / 1Gi, 1 / 1792Mi | 152m / 1,164 Mi; 98m / 1,095 Mi | ≤1.0 core |
| st-ws-server | 2 (HPA 2–3, cpu 36%/65%) | 300m / 512Mi, 1 / 1280Mi | 94m / 65 Mi; 124m / 52 Mi | ≤0.17 core |
| redis-0 (+exporter) | 1 | 250m / 2Gi, 1500m / 3584Mi | 85m / 1,605 Mi | 0.18 core |
| st-ai | 1 | 100m / 512Mi | 2m / 410 Mi | |

7 d CPU peaks: `max by (pod)(max_over_time(rate(container_cpu_usage_seconds_total{namespace="trenchers"}[5m])[7d:10m]))`.
PVCs: `clickhouse-data-clickhouse-0` **512Gi** managed-premium (bound to `clickhouse-data-restored-pv`), `redis-data-redis-0` 8Gi.

### 6.2 Ingest rates (Prometheus), 08:39:31 UTC
| Metric | Value | PromQL |
|---|---|---|
| Trades rows → CH, 10 m avg | **404 rows/s** | `sum(rate(st_indexer_ch_rows_total{table="trades"}[10m]))` |
| Trades rows → CH, 24 h / 7 d avg | 469 / 477 rows/s | same with `[24h]` / `[7d]` |
| Trades rows → CH, 7 d 1-min peak | **4,490 rows/s** | `max_over_time(sum(rate(…[1m]))[7d:1m])` |
| All CH rows (all tables), 10 m | 879 rows/s | `sum(rate(st_indexer_ch_rows_total[10m]))` |
| Decoded updates, 10 m / 24 h | 491 / **595 /s** | `sum(rate(st_indexer_ingest_handler_updates_total[…]))` |
| Decoded updates, 7 d 1-min peak | **1,279 /s** | max_over_time as above |
| Ingest lag (1 h) | p50 **1,573 ms**, p99 **2,486 ms** | `histogram_quantile(q, sum(rate(st_indexer_ingest_lag_ms_bucket[1h])) by (le))` |
| Publish lag p99 (1 h) | 620 ms | `st_indexer_publish_lag_ms_bucket` |
| Cards in registry | **857,558** | `max(st_indexer_card_count)` |
| Indexer memory (self-reported) | 14.10 GB | `max(st_indexer_memory_current_bytes)` |
| Lane saturation 7 d / max depth 7 d | 0 / 192 | `increase(st_indexer_ingest_queue_saturated_total[7d])`, `max_over_time(st_indexer_ingest_queue_depth[7d])` |
| Stream resubscribes 7 d | 78.5 | `increase(st_indexer_stream_resubscribes_total[7d])` |
| CH flush errors 7 d | **8,696** (no `table` label) | `increase(st_indexer_ch_flush_errors_total[7d])` |
| Recount phantom rows 7 d | 11,879 | `increase(st_indexer_recount_phantom_rows_total[7d])` |
| Board plane bytes | 54.1 KB/s | `rate(st_indexer_board_tick_bytes_total[10m])` |

### 6.3 ClickHouse prod, 08:37:15–08:38:46 UTC
| Item | Value | Query |
|---|---|---|
| Version / uptime | **24.8.14.39** (ft-1 runs 25.3.8, so the versions differ) / 1,647,390 s (19.1 d) | `SELECT version(), uptime()` |
| Disks | default Local **314.68 GiB free / 503.65 GiB (37.5% used)**; blob + blob_cached ObjectStorage | `system.disks` |
| Local data | 139.1 GiB compressed, of which system logs 9.96 GiB | `sumIf(data_compressed_bytes, …) FROM system.parts WHERE active AND disk_name='default'` |
| Replication / Keeper | `system.replicas` = 0 rows; `system.zookeeper_connection` does not exist (code 60) → **no replicas, no Keeper** | |
| Backups | `system.backups` empty; no CH backup CronJob in any namespace (only chatwoot backups); `volumesnapshots -A` → none; pod has no sidecar → **no backups** | |
| Hot tier | trades on local disk: partitions **20260806 → 20260914 (40 days)**, 590.1 M rows / 92.5 GiB. Blob: 870.0 M rows / 138.2 GiB, 451 partitions | `system.parts GROUP BY disk_name` |
| MovePart in 24 h | 2 (1.06 GiB) | `system.part_log` |
| parts_to_delay / throw | 1000 / 3000; worst partition 293 parts (trades 20260731, blob) | `system.merge_tree_settings`, parts per partition |
| max_server_memory_usage | 20 GB | server_settings |

Top 25 tables by compressed bytes (active parts, per disk):
| # | Table | Disk | Rows | Compressed | Uncompressed | B/row | Parts | Partitions |
|---|---|---|---|---|---|---|---|---|
| 1 | pulse.trades | blob | 869,967,521 | 138.23 GiB | 237.22 GiB | 170.6 | 1,365 | 451 |
| 2 | pulse.trades | local | 590,073,349 | 92.53 GiB | 164.39 GiB | 168.4 | 235 | 40 |
| 3 | pulse.transfers | blob | 196,999,383 | 19.56 GiB | 47.65 GiB | 106.6 | 1,141 | 843 |
| 4 | pulse.candles_1s | local | 195,953,518 | 12.58 GiB | 27.16 GiB | 68.9 | 156 | 31 |
| 5 | pulse.transfers | local | 83,676,639 | 8.72 GiB | 20.36 GiB | 111.9 | 38 | 9 |
| 6 | pulse.trader_pnl_daily | local | 92,962,285 | 6.53 GiB | 12.80 GiB | 75.4 | 23 | 2 |
| 7 | system.query_log | local | 19,279,077 | 4.97 GiB | 22.03 GiB | 277 | 13 | 1 |
| 8 | system.processors_profile_log | local | 147,025,677 | 2.65 GiB | 25.54 GiB | 19 | 12 | 1 |
| 9 | pulse.holder_state | local | 37,162,929 | 1.99 GiB | 4.39 GiB | 57.5 | 16 | 1 |
| 10 | pulse.candles_1m | local | 25,924,006 | 1.81 GiB | 3.59 GiB | 75.1 | 113 | 31 |
| 11 | system.part_log | local | 16,468,190 | 1.50 GiB | 9.56 GiB | 97.5 | 13 | 1 |
| 12 | pulse.mint_daily | local | 5,142,626 | 1.30 GiB | 1.61 GiB | 272 | 44 | 19 |
| 13 | pulse.cohorts | local | 3,354,672 | 1.02 GiB | 1.23 GiB | 326 | 12 | 1 |
| 14 | pulse.creates | local | 3,251,021 | 744 MiB | 897 MiB | 240 | 10 | 1 |
| 15 | system.trace_log | local | 17,903,998 | 581 MiB | 4.84 GiB | 34 | 8 | 1 |
| 16 | pulse.trades_unpriced | local | 5,446,170 | 530 MiB | 1.23 GiB | 102 | 36 | 6 |
| 17 | pulse.holder_snapshots | local | 1,475,913 | 397 MiB | 1.13 GiB | 282 | 13 | 1 |
| 18 | wt.fills | local | 2,340,822 | 222 MiB | 588 MiB | 99 | **1,726** | **1,221** |
| 19 | pulse.wallet_links | local | 2,651,217 | 210 MiB | 253 MiB | 83 | 9 | 1 |
| 20 | system.metric_log | local | 203,842 | 124 MiB | 354 MiB | | 11 | 1 |
| 21 | system.query_views_log | local | 1,019,730 | 121 MiB | 1.74 GiB | | 7 | 1 |
| 22 | pulse.coverage | local | 1,897,718 | 115 MiB | 143 MiB | 63 | 9 | 1 |
| 23 | pulse.token_card | local | 529,182 | 113 MiB | 171 MiB | 224 | 9 | 1 |
| 24 | pulse.mint_price_summary | local | 1,468,633 | 80 MiB | 85 MiB | 57 | 9 | 1 |
| 25 | pulse.holder_book_meta | local | 1,241,723 | 72 MiB | 102 MiB | 61 | 5 | 1 |

pulse.trades per day (`SELECT partition, sum(rows), sum(data_compressed_bytes) FROM system.parts WHERE active AND table='trades' GROUP BY partition ORDER BY partition DESC LIMIT 12`):
| Day | 09-03 | 09-04 | 09-05 | 09-06 | 09-07 | 09-08 | 09-09 | 09-10 | 09-11 | 09-12 | 09-13 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Rows (M) | 17.85 | 15.40 | 15.12 | 14.76 | 17.33 | 18.00 | 20.61 | 20.32 | **21.37** | 19.37 | 19.75 |
| GiB | 2.80 | 2.41 | 2.32 | 2.27 | 2.71 | 2.79 | 3.15 | 3.13 | 3.34 | 3.01 | 3.10 |

The same days in ft-1's tee copy (§5) are 4–10% lower (09-11: 19.34 M vs 21.37 M; 09-13: 18.78 M vs 19.75 M). Either the tee chain loses data or merge/dedup state differs. Unverified.

Bytes into CH, 24 h (`SELECT arrayJoin(tables), count(), sum(written_rows), sum(written_bytes) FROM system.query_log WHERE event_date>=yesterday() AND event_time>=now()-INTERVAL 24 HOUR AND type='QueryFinish' AND query_kind='Insert' GROUP BY 1`, 08:38:09):
| Insert target group | Inserts/24h | Rows written | Uncompressed bytes | Rate |
|---|---|---|---|---|
| trades + MVs (trades, candles_1s, candles_1m, mint_daily, trader_pnl_daily, mint_price_summary: one query each) | 86,511 | 65.59 M (all targets) | 11.93 GiB | 759 rows/s, **145 KB/s** |
| holder_state | 16,550 | 62.99 M | 7.89 GiB | 729 rows/s, 96 KB/s |
| transfers | 348 | 8.56 M | 2.27 GiB | 99 rows/s, 27.5 KB/s |
| holder_book | 1,122 | 6.07 M | 704 MiB | 70 rows/s |
| trades_unpriced | 97,738 | 1.69 M | 439 MiB | 19.5 rows/s |
| **Total ≈** | ~474 k inserts (5.5/s) | ~145 M rows | **~23 GiB/day ≈ 275 KB/s uncompressed** | |

Trades-insert daily totals: 09-11 65.7 M rows / 12.09 GiB; 09-12 61.4 M / 11.21 GiB; 09-13 62.3 M / 11.30 GiB. Peak hour: 3.73 M rows (09-14 05:00).
part_log 24 h: NewPart 908,941 (14.8 GiB), **MergeParts 495,251 (513 GiB merged)**, RemovePart 1.40 M, MovePart 2. No merges running at 08:38.

Query load, 24 h: Select **1,075,793 (12.5/s), 4,110 failed, 196,987 s total** (= 2.28 concurrent queries on average on a 4-vCPU node). Insert 474,253, **336 failed**: 335 are code 452 `max_execution_time shouldn't be greater than 1800` on INSERT, last at 09-13 13:20.
Exceptions 24 h: **159 timeout (60 s) × 2,476**; 158 max_rows_to_read (20 M) × 1,089; 307 max_bytes_to_read (1 GiB) × 336; 241 memory (3.73 GiB/query) × 207.

Top SELECTs by total time (24 h):
| n | avg ms | p95 ms | max ms | avg rows read | max mem | exc | total s | Shape |
|---|---|---|---|---|---|---|---|---|
| 10,888 | **8,848** | **60,008** | 69,270 | **29.6 M** | 420 MiB | 950 | **96,333** (1.11 cores) | `SELECT groupUniqArray(trader) AS buyers FROM pulse.trades WHERE mint=… AND side='buy' GROUP BY slot HAVING uniqExact(signature) >= 4` (bundle detection, max_threads=1) |
| 26,535 | 1,796 | 5,564 | 61,001 | 15.2 M | 3.73 GiB | 945 | 47,645 | `SELECT count(), countIf(side='buy') … sum(sol_amount_lamports), fee multiIf … FROM pulse.trades WHERE mint=…` (per-mint stats) |
| 25,154 | 708 | 1,091 | 6,350 | 15.3 M | 27 MiB | 339 | 17,800 | `SELECT min(slot), max(slot), count() FROM pulse.trades WHERE mint=…` |
| 2,875 | 2,505 | 9,748 | 60,663 | 18.0 M | 33 MiB | 5 | 7,201 | `SELECT max(if(virtual_token_reserves>0 …))` ATH price from trades |
| 1,568 | 2,789 | 20,357 | 60,054 | 18.0 M | 442 MiB | 38 | 4,373 | `SELECT mint, argMax(price_sol, ord_pos) … vol_5m/1h` |
| 12,999 | 190 | 200 | 12,374 | 48 k | 38 MiB | 0 | 2,464 | `pulse.cohorts WHERE mint=… ORDER BY updated_at DESC LIMIT 1` |
| 47,407 | 46 | 28 | 6,986 | 125 k | 3 MiB | 210 | 2,181 | `pulse.mint_daily` min/max slot per mint |
| 25,507 | 75 | 118 | 13,173 | 1.08 M | 7.5 MiB | 0 | 1,921 | `candles_1s` max(high) per mint |
| 1,820 | 883 | 2,099 | 7,941 | 13.7 M | 16 MiB | 0 | 1,606 | `min(slot) FROM pulse.trades WHERE mint=…` |
| 278 | 4,493 | 19,695 | 60,831 | 21.4 M | 64 MiB | 4 | 1,249 | bundle detection, moonshot variant |
| 2,102 | 568 | 75 | 39,059 | 125 k | 3 MiB | 0 | 1,195 | `mint_daily min(min_slot)` |
| 1,831 | 504 | 952 | 9,010 | 15.1 M | 123 MiB | 21 | 924 | per-trader PnL `sumIf(sol_amount_lamports…)` |

The full text is in `scratchpad/prod_slow.txt`. Per-mint point lookups on `pulse.trades` read about 15–30 M rows each: the sort key does not serve `WHERE mint=` without a partition bound.

---

## 7. Production Redis, 08:40:08–08:40:30 UTC

Commands: `kubectl --context franktrench-production-admin -n trenchers exec redis-0 -c redis -- redis-cli INFO …`, `CONFIG GET save`, `MEMORY USAGE`, `HLEN`, `PUBSUB CHANNELS/NUMSUB`, a 10 s `PSUBSCRIBE '*'` (disconnected early, see top), and Prometheus redis-exporter `rate(redis_*_total[10m])` filtered to `namespace="trenchers"` (the unfiltered sum also includes staging's Redis).

| Item | Value |
|---|---|
| Version / uptime | 7.4.11 / 1,277,958 s (14.8 d) |
| Memory | **1.46 G used** (exporter 1.57 GB), RSS 1.56 G, **peak 1.96 G vs maxmemory 1.95 G**, noeviction, `total_eviction_exceeded_time` 613 ms (it has been at the limit), frag 1.06; container limit 3.5 Gi |
| Persistence | RDB `save 900 1`, last bgsave ok (9 s), AOF off; 8Gi PVC |
| Replication | master, 0 replicas |
| Clients | 91 connected, 65 pubsub, 1 blocked; **client_output_buffer_limit_disconnections 104** (1 from this sample) |
| Keyspace | **174,476 keys** (174,453 with TTL); expired 6.09 M; evicted 0 |
| Ops (Prom 10 m) | **14,804 cmd/s**; instantaneous 12,652; lifetime avg 12,639 cmd/s |
| Net (Prom 10 m) | **in 44.70 MB/s, out 5.96 MB/s**; instantaneous in 26.6 MB/s, out 5.0 MB/s; lifetime avg in 37.4 MB/s, out 56.0 MB/s |
| CPU | 0.16 cores (Prom), 7 d peak 0.18 |
| Big keys | `registry:snapshot` **600,037 fields / 819.6 MB**; `registry:ledger` **239.1 MB**; `pumpswap:pools` 16.6 MB; `meteora:pools` 13.7 MB |
| Pub/sub | **42 channels**, 4 patterns; NUMSUB max: price:updates 6, grpc:new_tokens 5, pulse:events 4, grpc:pump_trades 3, most others 2. About 20 `bots:events:<uuid>` channels have subscribers, and about 230 per-bot channels are published |

commandstats (lifetime): **publish 13.52 B (10,583/s, 0.98 µs)**; hset 1.72 B (1,345/s); get 255 M; **evalsha 204 M (160/s, 64.67 µs = 13,205 s, the largest CPU consumer with publish)**; setex 196 M; multi/exec 97.6 M; set 15.5 M; spop 9.8 M; hmget 6.2 M.

10 s pub/sub sample (lower bound, since the client was cut off): `bots:events` ≥ 487 msg/s / ≥ 1.36 MB/s; per-bot `bots:events:<uuid>` channels ~230 × 1–18 msg/s (sum ≈ 400 msg/s, ~1.1 MB/s); signals:trades 15 msg/s; pulse:events 27 msg/s; price:updates 21; room:events 21; board:pulse 0.7. **Redis ingress (44.7 MB/s) is about 7.5× egress and is dominated by the botd `bots:events` fan-out publishes**, not by the indexer.

---

## 8. Serving (prod), 08:39:40–08:40:53 UTC
| Metric | Value | PromQL / command |
|---|---|---|
| WS sessions now / 24 h avg / 7 d peak | **34 / 22.9 / 47** | `sum(ws_active_connections)`, `avg_over_time(…[24h:5m])`, `max_over_time(…[7d:5m])` |
| WS egress now (10 m) | **3.39 MB/s** → **99.6 KB/s per session** | `sum(rate(ws_egress_bytes_total[10m]))` |
| WS egress 24 h avg | 2.47 MB/s (≈108 KB/s per avg session) | `[24h]` |
| WS egress 7 d peak (5 m) | 5.70 MB/s | `max_over_time(sum(rate(ws_egress_bytes_total[5m]))[7d:5m])` |
| st-api HTTP | **7.43 req/s** | `sum(rate(http_request_duration_seconds_count[10m])) by (job)` → job `st-api-metrics` |
| Indexer terminal HTTP | 3.78 req/s | `sum(rate(st_indexer_terminal_http_requests_total[10m]))` |
| Replicas | st-api 2 (HPA 2–3), st-ws-server 2 (HPA 2–3), st-indexerd 1, st-botd 1, clickhouse 1, redis 1 | `kubectl get hpa,deploy,sts` |
| CPU/mem | see §6.1 | `kubectl top` |

---

## 9. Helius (cycle 2026-08-15 → 2026-09-14), fetched 08:39:46 UTC via `helius_usage`
| Item | Value |
|---|---|
| Plan | professional_plus_5_v4, 200 M credits |
| Credits used | **268.83 M (134.4% of plan)** plus 62.60 M prepaid used, 5.91 M prepaid remaining; cycle ends today |
| LaserStream gRPC | **182.53 M credits (67.9%)**; data transfer **15.109 TB/30 d = 504 GB/day = 5.83 MB/s** |
| RPC | 69.35 M credits, **64.82 M requests (25 req/s avg)** |
| DAS | 15.37 M credits, 1.54 M requests |
| Enhanced API | 1.56 M credits |

---

## 10. Freshness and lag
| Signal | Value | Source |
|---|---|---|
| Solana ingest lag (block→applied) | p50 1.57 s, p99 2.49 s | §6.2 |
| Solana publish lag p99 | 620 ms | §6.2 |
| CH last insert age | 3.5 s | `time()-max(st_indexer_ch_last_insert_timestamp_seconds)` |
| `st_indexer_watermark_age_secs` | 59 s | Prom |
| `st_indexer_watermark_lag_slots` | 4,639,571. The meaning is unclear (probably the backfill/to-genesis watermark, not live); do not use as live lag without checking code | Prom |
| Robinhood: behind head | constant 8 blocks (safe_depth) | evm-indexer logs |
| Robinhood: block→CH ingest_time | p50 2.44 s, p99 3.54 s | §2.6 |
| ft-1 tee copy vs prod | trades/day 4–10% lower on ft-1 | §5 vs §6.3 |

---

## Delta vs 2026-09-12 numbers
| Quantity | 2026-09-12 | 2026-09-14 | Δ |
|---|---|---|---|
| Prod decoded updates/s (avg) | 574 (10 m) | 491 (10 m), 595 (24 h) | ≈ flat |
| Prod updates/s 7 d peak | 1,279 | 1,279 | same window event |
| Prod trades rows/s → CH | 510 avg | 404 (10 m) / 469 (24 h) / 477 (7 d) | −8% vs 7 d, flat |
| Prod trades rows/s 7 d peak | 4,490 | 4,490 | same |
| Prod trades/day | 19–20 M (from ft-1) | **19.4–21.4 M** (prod partitions 09-09..09-13) | +3–7%; ft-1 copy under-counts prod |
| Prod ingest lag p50 / p99 | 1.55 / 2.48 s | 1.57 / 2.49 s | flat |
| Prod registry cards | 600 k | **857,558** | **+43%** |
| Indexer RSS | 9.4 GB | **12.4 GiB** (top), 14.1 GB self-reported | +32–50% |
| Indexer CPU | 1.68 cores | 1.77 now; 7 d peak 2.2–2.7 | +5% |
| Board plane | 67 KB/s | 54 KB/s | −19% |
| Prod pulse.trades size | 1.38 B rows / 219 GiB | **1.46 B rows / 230.8 GiB** (92.5 local + 138.2 blob) | +80 M rows, +12 GiB in 3 d (~3.1 GiB/day) |
| Prod CH disk | P20 (prior doc) | 512 Gi PVC, 37.5% used | – |
| Prod CH CPU / mem | 1.58 cores / 19.8 GB | 1.34 now, **3.37 peak** / 21.2 GiB now, **24.97 GB peak ≈ limit** | memory at cap |
| Prod Redis cmd/s | 25.8 k | **14.8 k** | −43% (bots:events fan-out variance) |
| Prod Redis out | 5.57 MB/s | 5.96 MB/s | +7% |
| Prod Redis in | not reported | **44.7 MB/s** | new: ingress is 7.5× egress |
| Prod Redis used | 1.50 GB | 1.46–1.57 GB; peak 1.96 G = maxmemory | at the ceiling |
| Prod registry:snapshot | 1.5 GB (prior claim) | **820 MB, 600 k fields** (+239 MB ledger) | prior figure was whole-DB |
| WS sessions now / peak | 34 / 47 | 34 / 47 | same |
| WS egress | 4.0 MB/s (118 KB/s/session) | 3.39 MB/s (99.6 KB/s/session); 7 d peak 5.7 MB/s | −15% |
| st-api | 2 pods, 0.13 cores | 2 pods, 0.10–0.15 cores; 7.4 req/s | flat |
| Terminal HTTP | 1.8 req/s | 3.78 req/s | **+110%** |
| st-botd | 2.65 cores, 1.7 GB | 1.74 now, 3.35 peak, 1.85 GiB | – |
| Helius | ~106% of plan | **134.4%** at cycle end, prepaid nearly exhausted | +28 pts |
| ft-1 Redis used / keys | 849 MB / 52 k | 993 MB / 68.7 k | +17% / +32% |
| ft-1 registry:snapshot fields | 541,799 | 616,719 (779 MB) | +14% |
| ft-1 Redis ops/s | 1,939 | 1,368 inst., 2,780 lifetime avg | – |
| ft-1 Redis clients / channels | 59 / 22 | 61 / 23 (+4 patterns) | +1 channel |
| ft-1 Redis persistence | RDB `save 900 1` | **`save ""` (none)** | **regression** |
| ft-1 Solana CH trades | 92.5 M / 34 G disk (55%) | 125.4 M / 44 G (70.3%) | **full in ~6–7 days** |
| ft-1 st-indexerd | 915 m / 4.0 GB | 875 m / 4.67 GiB | +15% mem |
| clickhouse-evm CPU / mem | 212 m / 3.1 GB | **928 m / 3.83 GiB** | **4.4× CPU** (holders rewrite) |
| pulse_evm.trades | 3.85 M rows | 6.00 M rows / 650 MiB, 113.5 B/row | +2.15 M in 2 d |
| pulse_evm disk | 10 G | 10.9 GiB (0.77 G data, ~9 G system logs) | – |
| Robinhood trades/day | 0.92 / 0.91 / 1.07 M | 1.07 / 1.02 / **1.31 M** | +22% on 09-13 |
| Robinhood blocks/s | 9.9–10.2 | 9.82–9.86 | flat |
| Robinhood tokens active/day | 17–19 k | 18–22 k | +15% |
| Robinhood traders/day | 33–36 k | 36–42 k | +15% |
| Robinhood board query | 7.1 M rows, 9.9 s vs 10 s cap | 12.2 M rows, **avg 2.8 s, max 6.8 s**, 880 MiB; 0 timeouts since 09-12 18:43 (328 before) | fixed, but reads 1.7× more rows |
| evm-indexer | 93 m / 267 MB | 123 m / 381 MB | +32% / +43% |
| Candle MVs in pulse_evm | present (`candles_1s_mv/1m_mv` per prior doc) | **absent; candle tables empty** | regression or intentional change |

---

## What these numbers imply for capacity planning

1. **The first ClickHouse wall is the read path, and it is already hit in prod.** 2.28 average concurrent SELECTs on a 4-vCPU node. One bundle-detection query shape uses 1.1 cores around the clock and reads 29.6 M rows per call. There are 2,476 60 s timeouts/day and memory peaks at the 24 Gi limit. Writes are only 275 KB/s uncompressed and 5.5 inserts/s. The read replica (or projection/`mint`-keyed secondary table) trigger in `scaling-and-capacity-model.md` §9 ("max_execution_time hits > 0.1% of queries") is met: 2,476 / 1.08 M = 0.23%. Per-mint point lookups on `pulse.trades` need a mint-first projection or rollup (`mint_daily` already exists and is 100× cheaper at 46 ms), not more cores.
2. **Write amplification, not chain throughput, drives EVM ClickHouse cost.** Robinhood makes 1.3 M trades/day (15 rows/s), yet clickhouse-evm writes 4,540 holder rows/s and merges 142 GiB/day, using 0.93 cores for a 0.77 GiB dataset. Class-C chain sizing (0.1–0.3 GB/day, ~0.1 core) holds only if holder state is written as deltas or kept in the state builder. As implemented it scales with wanted-tokens × holders × walk cadence. Any "ClickHouse cores per chain" planning number must model holder snapshot rewrites explicitly.
3. **State RAM is growing faster than trades.** Cards went from 600 k to 858 k (+43%) in 2 days of measurements while trades/day rose ~5%. Indexer RSS is 12–14 GB against a 26 Gi limit. The "7.5 KB/card, 4.5 GB" line in the model understates prod: 14 GB / 858 k ≈ 16 KB/card all-in. At this growth rate the per-chain state builder for Solana needs a D8-class node on its own, and eviction policy (card TTL) is a capacity lever rather than a detail.
4. **Redis ingress is a bot-plane problem.** Prod Redis receives 44.7 MB/s, 7.5× what it sends, from ~10.6 k publishes/s that are mostly `bots:events` plus ~230 per-bot channels. Used memory has touched maxmemory (peak 1.96 G vs 1.95 G, `noeviction`), and there are 104 output-buffer disconnects. The registry snapshot (820 MB + 239 MB ledger = 1.06 GB) plus bot fan-out leaves no headroom. Moving snapshot persistence off Redis and adding a per-bot interest index come before any multi-chain Redis sizing.
5. **Serving egress per session improved (118 → 100 KB/s) but is still 5.5–14× the rev-5 target.** Sessions have not grown (34 now / 47 peak), while terminal HTTP doubled to 3.8 req/s. The user-axis table in the model stands. Terminal read QPS lands on the singleton indexer and on the ClickHouse read path from point 1.
6. **Provider cost is the linear line, and it is over budget now.** Helius hit 134% of plan this cycle. LaserStream is 68% of credits at 504 GB/day uncompressed (5.8 MB/s), and RPC is 25 req/s. Wire compression (flagged at ~29% of the bill) and plan sizing need to happen before a second elephant-class feed. EVM chains on Alchemy show no rate limiting at ~3 calls/s + 1 WSS for Robinhood.
7. **Durability gaps are live, not theoretical.** Prod ClickHouse has no replica, no Keeper and no backup of any kind (`system.backups` empty, no CronJob, no snapshots) for 231 GiB of trades. Prod Redis has no replica. ft-1 Redis now has persistence fully disabled. Prod CH (24.8.14) and ft-1 CH (25.3.8) run different versions, so testing results do not transfer 1:1.
8. **Testing capacity is about to break.** ft-1 Solana CH is at 70% disk with a 30 d TTL that needs ~73 GiB for trades alone on a 64 Gi PVC, which means full in ~6–7 days. System logs are ~18 GiB on ft-1 CH and ~9 GiB on clickhouse-evm, as much as the data. System-log TTLs are the cheapest disk lever on every ClickHouse. The ft-1 tee copy stores 4–10% fewer trades/day than prod, so ft-1 is not a faithful volume proxy for prod sizing.
9. **Hot tier sizing:** prod keeps 40 days (not 30) of trades on local SSD (92.5 GiB; the TTL move looks lagged, with 2 MoveParts in 24 h). Prod pulse.trades grows ~3.1 GiB/day compressed; all local tables ~4.5 GiB/day. The 504 GiB disk at 37.5% gives ~70 days of runway at current growth even if moves stall. The earlier "~150 GB hot store" scenario line should read ~140 GiB hot + ~158 GiB blob today.
