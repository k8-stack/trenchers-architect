# DOS: availability, denial of service, resource exhaustion (audit 2026-10-27)

Domain: Rust backend (solana-terminal @ 894447ef, deployed 8cd98cfd). All paths relative to `solana-terminal/`. Read-only audit.
Live reads made (Prometheus via trenchers-ops `prom_query`, read-only, no other live calls, no HTTP requests to origins):
`sum(ws_active_connections)` = 26 (prod, all pods); working sets: st-indexerd 11.9 GB (limit 20Gi), st-api 0.87/0.91 GB (limit 1792Mi), st-ws-server 31/33 MB, clickhouse-0 24.3 GB (limit 24Gi, includes page cache). `st_indexer_http_requests_total` does not exist (0 series).

Facts established from code (summary):
- No axum service has a request timeout, header-read timeout, connection cap, or keep-alive tuning. `grep TimeoutLayer|HandleError|LoadShed` over `crates/` = 0 hits. Only st-api/ws-server/st-mcp use `with_graceful_shutdown`; st-indexerd (`crates/st-indexer/src/http_server.rs:11350`), st-botd (`crates/st-botd/src/http.rs:154`), st-labd, st-wallet-tracker use bare `axum::serve`.
- ClickHouse is ONE single-replica instance (k8s/frankfurt/data/clickhouse.yaml) shared by indexer writer + all readers under the SAME user/profile (`<default>`, `max_concurrent_queries_for_user=56`, clickhouse.yaml:429). The `st_interactive`/`st_background` tiers (clickhouse.yaml:545, :779) are "additions only", not adopted by any client (documented at ~:1144-1153).

---

### DOS-001  Candle-page admission (#4049) converts OOM into a global, attacker-controllable 503 brownout; per-mint striping does not protect against multi-mint floods
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: st-indexerd `GET /terminal/{mint}/candles?limit=N` (count mode); `crates/st-indexer/src/http_server.rs:2157-2244` (`CANDLE_PAGE_PERMITS=24`, `CANDLE_PAGE_MINT_STRIPES=64`, `CANDLE_PAGE_PERMITS_PER_STRIPE=4`, `CANDLE_PAGE_WAIT=500ms`).
- Evidence: `admit_candle_page` takes stripe permit then global permit inside one `timeout(500ms)`; refusal = `503 + Retry-After: 2` (http_server.rs:2236-2243). `is_safe_mint` (http_server.rs:7081) accepts ANY base58 pubkey-shaped string, not only mints in the registry, so mint choice is free to the attacker. Stripe = FNV-1a(mint) % 64 (http_server.rs:2174-2180), so 6 mints on 6 stripes (4 each) occupy all 24 global permits. `to` is attacker-controlled (`resolve_candle_window` clamps only to now, http_server.rs:1263), and the CH coalescer key includes `from,to,statement,mint` (`terminal/candle_coalesce.rs:35-45`), so varying `to`/mint defeats single-flight.
- Missing property: fairness / availability for legitimate users under abuse. The semaphore bounds memory (good), but saturating it (24 permits x up to 5 s each, `DEFAULT_CANDLE_MAX_SECS=5`, terminal/candles.rs:~1865) denies EVERY legitimate chart-history page to everyone. The brief states the botnet is still running (1.44M fingerprint blocks/24h): the system is up but chart paging is likely partly 503 for real users whenever the CF rule misses.
- Attack scenario: unauthenticated botnet, 6+ distinct valid-looking base58 strings as `{mint}`, `limit=2000`, rotate `to`. Each request holds a permit for the CH query duration (ms to 5 s). Sustained ~5-50 rps per attacker mint keeps global permits full. No credentials needed.
- Impact: A (chart history unusable platform-wide); CH load up to 24 concurrent interactive reads on the shared CH.
- Exploitability conditions: bypass of CF rate-limit 40/10s/IP on `/candles` and fingerprint rule (distributed IPs, change `to`, change path casing is not needed). CF limit is per-IP so a 100-IP botnet = 400 req/s allowed.
- Validation: code-read only. Safe test: staging only, k6 with 8 mints x 30 rps, observe 503 ratio of a probe mint.
- Existing controls: global+stripe semaphores; CF 40/10s/IP; fingerprint rule `to=1793073114` (incident-specific); #4050 malloc_trim.
- Remediation (do not implement): per-client-IP/fingerprint fairness before admission (CF-Connecting-IP is not logged by indexer, see DOS-014); cache/coalesce pages by (mint,res,limit,to bucketed to bar boundary) with short TTL so rotating `to` within a bar shares one read; reject `to` not within the last N days / not aligned; require the mint to exist in registry (`registry.contains`) before taking a permit (unknown mints answer 404/empty from RAM); priority shedding (keep newest page ahead of deep pages).
- Regression test: staging flood with 8 mints x rotating `to`; assert probe-mint 503 rate < X and indexer RSS flat.
- References: CWE-770, CWE-400, OWASP API4:2023.
- Related: DOS-002, DOS-013, DOS-014.

### DOS-002  Request lifecycle: abort propagation is partial; admission permits are released before ClickHouse work ends unless server-side cancel works
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Medium   Confidence: Medium
- Affected: candle read path; `crates/st-indexer/src/trade_backfill.rs:1582-1606,1736` (cancel flag), `terminal/candles.rs:3589-3615` (coalescer).
- Evidence / lifecycle story (exact):
  1. hyper accepts conn (no limits). axum routes to `handle_candles` -> `read_tag_scope` -> `handle_candles_tagged` (http_server.rs:1376-1400).
  2. BEFORE admission: base58 check, `interest::global().mark(mint)` (bounded 4096 entries, terminal/interest.rs:14-69, wakes backfill loop, `open_check::note_open` single-flight/QUEUE_CAP 1024/MAX_RUNNING 8), `open_viewed_room` (only for registry mints, rooms ceiling), `record_candle_request`.
  3. `serve_candle_page` takes stripe+global permits (<=500 ms wait), then `fetch_candle_page` (up to 2 steps: 1-day then 7-day lookback, page.rs:128-135) -> `run_candles_query_admitted` -> moka coalescer -> `candle_read_client.query(...)` (`candle_read_client_from_env`, candles.rs:2137: one shared `clickhouse::Client` so one hyper pool).
  4. Query carries `max_execution_time=5`, `max_rows_to_read=20M`, `max_bytes_to_read=1GiB`, `max_result_rows=2000`, `max_memory_usage=CH_QUERY_MEM_BYTES (2GB default)`, `priority=1` and `cancel_http_readonly_queries_on_client_close=1` (candles.rs:1980-1992; trade_backfill.rs:1706-1737). The cancel flag is NOT a server default (trade_backfill.rs:1584 documents prod default 0), it is sent per query.
  5. Response: <=2000 bars JSON (about 300 KB), gzip level 4 (`build_compression`, http_server.rs:11193).
  Client abort: hyper drops the handler future on connection close (permits drop). The clickhouse crate has no client-side timeout (0.13.3 `http_client.rs` only sets pool_idle_timeout), so the in-flight HTTP request is dropped and CH cancels the SELECT via the per-query flag. However: the TCP peer of the origin is Cloudflare, not the botnet; CF does not guarantee closing the origin connection when the visitor aborts, so the origin may run the full request. With the frontend aborting at 20 s and retrying (brief), each retry re-enters admission.
- Missing property: bounded in-flight work independent of client behaviour, and a client-side/server-side overall deadline on the whole handler (none; no TimeoutLayer).
- Attack scenario: see DOS-001; abort-after-send floods free permits immediately so CH-side concurrency can exceed 24 only if the cancel flag fails (e.g. query forwarded as POST>8192 bytes with readonly=1 is still cancelable; fine).
- Impact: A. Validation needed: staging test: send request, kill TCP, check `system.processes` and `system.query_log` ProfileEvents for cancelled queries.
- Remediation: wrap handler body in `tokio::time::timeout(~8s)`; add TimeoutLayer to indexer router; log CF-Connecting-IP.
- References: CWE-400. Related: DOS-001.

### DOS-003  Only candle pages (and a few batch routes) are admission-controlled; trades, holders, snapshot, search, discover, top-traders, dev-tokens, marks, tape, open have no concurrency bound and build a new ClickHouse client per request
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: st-indexerd routes in `build_router` (http_server.rs:10916-11011).
- Evidence: Semaphores exist only for candles page (above), raw candle scans (`CANDLE_RAW_CONCURRENCY=2`, candles.rs:~1960), `/pulse/tokens` batch + per-IP slot (token_batch.rs:1679,1744), `/terminal/candles/mini` (mini.rs:702,827), marks scan (marks.rs:2129-2154) and wallet marks per-IP (marks.rs:3455), traders full refresh (traders.rs:1149), image upstream permits 16 (http_server.rs:129), open_check 8. NOT covered: `/terminal/{mint}/trades` (http_server.rs:3972, `fetch_recent_trades` terminal/trades.rs:783 does `Client::default()` per call), `/holders` (7780), `/top-traders` (8238), `/snapshot` (9420), `/dev-tokens` (7542), `/open` (6330), `/status`, `/first-candle`, `/search` (10824; falls to `search_cold_tokens` CH with LIKE + metrics scan over pulse.trades for up to 50 mints, search_ch.rs:732-745,1095-1152), `/discover/*`, `/pulse/*` snapshot. 35+ `Client::default()` sites in handlers/readers (`grep -c`: terminal/trades.rs 5, traders.rs 4, pools.rs 6, marks.rs 3, dev_tokens 3, search_ch 3, holder_state_reader 3). `clickhouse` 0.13.3 `Client::default()` builds a fresh hyper client + connector (http_client.rs:75), so a flood opens one new TCP connection per request with no pool bound.
- Missing property: bounded concurrency on every expensive read; connection reuse.
- Attack scenario: same botnet switches path from `/candles` to `/terminal/{any-mint}/trades?trader=...&limit=200` or `/search?q=<random>` (cold CH search). Per-query guards cap each query (20M rows/1GiB/5-60 s; `DEFAULT_CH_QUERY_MAX_SECS=60`, trade_backfill.rs:1422) but not the count. CH `max_concurrent_queries_for_user=56` is shared with the trade-INSERT writer (clickhouse.yaml:418-429; history: 2026-08-25 incident "all 40 slots with 5s read timeouts rejected trade INSERTs (Code 202)", clickhouse.yaml:~423).
- Impact: A (CH slot exhaustion -> writer INSERT rejected Code 202; the durable chlog (ch_wal) mitigates data loss but not freshness), memory of indexer (each in-flight handler + rows).
- Exploitability: CF 600/10s/IP on pulse host and no per-path limit except candles; whole indexer surface is public via LB 4.182.101.29 (CF-locked).
- Remediation: one generic admission layer (global + per-IP + per-route-class semaphores with try_acquire, 503+Retry-After) in front of all CH-backed routes; reuse a shared `Client`; move interactive readers to a dedicated CH user using the already-written `st_interactive` profile (limit 24 concurrent, 30 s) so writers keep their own slots; single-flight+short TTL cache for trades/holders/search per (mint, params).
- Regression test: staging load test per route; assert writer insert error rate zero and CH `max_concurrent_queries` headroom.
- References: CWE-770, CWE-400. Related: DOS-004, DOS-011.

### DOS-004  Shared ClickHouse is a single point of contention: writer and every reader share one user, one profile, one replica
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: clickhouse-0 (StatefulSet, 1 replica, E4ps_v6 24Gi limit, clickhouse.yaml:1517-1525); PDB exists (clickhouse.yaml:~1858).
- Evidence: `<default>` profile: `max_execution_time=600` (ceiling 1800), `max_concurrent_queries_for_user=56`, `max_memory_usage=4e9` per query, `max_memory_usage_for_user=12e9`, `max_server_memory_usage=2e10` (clickhouse.yaml:28,416-450). The `<default>` constraints carry no `<min>` so a client can send `max_execution_time=0` (documented item 5, clickhouse.yaml:1144-1153). `st_ai_ro` user networks `::/0` (clickhouse.yaml:1352; AI SQL tool, readonly profile). Live: clickhouse working set 24.3 GB at 24Gi limit (page cache counted).
- Missing property: bulkheads between ingest, interactive reads, AI SQL, and ops.
- Impact: any flood that reaches CH (DOS-003) or a heavy AI/analytics query degrades ingest; no standby replica; no backups (per memory) so an OOM-kill + restart is the recovery.
- Remediation: adopt `st_interactive`/`st_background` users (code already emits lanes via `priority`; add user switch), add `<min>1</min>` to constraints, separate user for writer with reserved slots.
- References: CWE-770. Related: DOS-003, DOS-009.

### DOS-005  st-api has no request timeout; tower ConcurrencyLimit QUEUES instead of shedding; unauthenticated requests consume the "protected" slots; shared 20-slot group for ~170 routes
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: `crates/st-api/src/router.rs:112-306,222`. 
- Evidence: Comment at router.rs:228-236: "tower's limit is a semaphore, not a shedder ... with no timeout anywhere in this file". `protected` = `.layer(require_auth).layer(ConcurrencyLimitLayer::new(PROTECTED_CONCURRENCY))`: the limiter is OUTERMOST so requests with garbage tokens also wait in the queue; queue depth is unbounded (each waiting request = open conn + task). `TraceLayer`, body limit 1 MiB (`request_body_limit`, router.rs:772-799) are the only other layers. Slow routes noted in-source hold slots for long walks (`/bots/stats` batch walks 50 bots sequentially, rate_limit.rs:64-70; `/portfolio/history`, `/tax/trades`, `/trackers/{id}/scan` CH-backed; `portfolio.rs:206` mentions a stalled CH connection pinning a slot).
- Missing property: load shedding, per-request deadline, fair queuing.
- Attack scenario: a single signed-up user (Privy login is free) or even unauthenticated clients to `/portfolio/...` with garbage JWT: sustained N concurrent slow reads (e.g. `/tax/trades`, `/portfolio/history`) fill 20 slots; every other logged-in user's read hangs (queue), mobile/web retries multiply. Money path has its own 10 slots (router.rs:263-266) which is good (negative control). 
- Impact: A for all non-money authenticated API (bots list, settings, portfolio).
- Exploitability: per-user Redis limits (Read 60/min, rate_limit.rs) bound ONE user to ~1 req/s; many accounts or garbage-token floods are not bounded except CF 600/10s/IP.
- Remediation: put `LoadShed`/`TimeoutLayer` (10-15 s) + `buffer`-free `ConcurrencyLimit` behind a cheap pre-auth per-IP limiter; move limiter inside auth; give CH-heavy routes a separate small group.
- Regression: staging k6 mixed load; assert health/liveness (separate, router.rs:100) and money routes unaffected.
- References: CWE-400, CWE-770. Related: DOS-006, DOS-012.

### DOS-006  Redis ConnectionManager without response timeout in st-api / ws-server / botd: a stalled Redis hangs all request paths (rate limiter "fails open" only on error, not on hang)
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: High   Confidence: Medium
- Affected: `crates/st-api/src/main.rs:324`, `st-ws-server/src/main.rs:226`, `st-botd/src/main.rs:118`; limiter `crates/st-api/src/rate_limit.rs:347-375`.
- Evidence: redis 0.27.6 `ConnectionManagerConfig::DEFAULT_RESPONSE_TIMEOUT = None` (registry src connection_manager.rs:73); `ConnectionManager::new` used with defaults in these three binaries; only st-wallet-tracker (run.rs:873) and st-mcp (limits.rs:REDIS_OP_TIMEOUT 500ms) set timeouts. `check_rate_limit_subject` awaits Redis with no timeout; on Err it fails open (non chat groups), on hang it blocks the handler while holding a ConcurrencyLimit permit (DOS-005).
- Missing property: bounded dependency latency (bulkhead + timeout).
- Attack/trigger: Redis stall (BGSAVE fork, maxmemory with `--appendonly`/RDB, node pressure; redis shares dataarm8 node with the indexer whose RSS reaches 20Gi limit, DOS-009; history: 2026-08-11 Redis OOM, 2026-10-12 full). Attacker can accelerate by pub/sub growth (ws `/ws` publishes room-interest per subscribe, DOS-008).
- Impact: A (whole st-api request path stalls; ws-server's revocation lookup in `ws_handler` (ws_route.rs:406, awaits Redis per authed connect) and `read_user_seq_baseline` stall WS upgrades).
- Remediation: `ConnectionManagerConfig::set_response_timeout(500ms)`/connection timeout like st-mcp; wrap limiter in tokio timeout.
- Validation: staging `redis-cli DEBUG SLEEP 30` (authorized test), measure st-api latency.
- References: CWE-400, CWE-703. Related: DOS-005.

### DOS-007  WebSocket `/ws` (st-ws-server): no connection cap, no per-IP cap, default 64 MiB message size, unbounded price/wallet/token_data subscription sets
- Class: CONFIRMED-MISCONFIG   Severity: High   Confidence: High
- Affected: `crates/st-ws-server/src/ws_route.rs:357-480,1642-1700`, `crates/st-ws/src/manager.rs:5492-5540`.
- Evidence: `ws_handler` accepts guests (`user_id = nil`) with no token (ws_route.rs:362-421). No max sessions on `/ws`: only the `/pulse` relay has `max_sessions` (`WS_PULSE_MAX_SESSIONS`, main.rs:624-640; sized ~2,040/pod on 1Gi per its own comment). `grep max_message_size|max_frame_size` in st-ws-server/st-ws/st-api = 0 hits, so axum/tungstenite defaults apply (64 MiB message, 16 MiB frame). Inbound `Message::Text` is `serde_json::from_str`'d (ws_route.rs:1677). `SubscribePrice`, `SubscribeWallet`, `SubscribeTokenData` insert unvalidated strings into `HashSet`s with NO cap (manager.rs:5492-5540); `SubscribeTokenData` also does `tokio::spawn` + Redis PUBLISH per fresh mint (main.rs:56-77) (no consumer exists in this snapshot: `BirdeyeTokenSubManager` has no definition; grep). Caps that DO exist: rooms/session 5 (manager.rs:29, max 32), exec_ctx 4, pulse mints 256, discover boards 32; per-session outbound mpsc 256 with slow-client kick 4008 (manager.rs:130-300); 10 s write timeout (WS_WRITE_TIMEOUT, ws_route.rs:818) and TCP keepalive under `WS_FROZEN_PEER_GUARD=1` (st-ws-server.yaml:396); dead-client reap ~90 s without pong; lane rate-limit 20/s and 4 in-flight per socket (search_lane.rs:81-94), resync 5/s burst 10 + pod cap 64 inflight (resync.rs:85,138,DEFAULT_POD_INFLIGHT).
- Missing property: admission control for connections and inbound frame size/rate on the main socket.
- Attack scenario: unauthenticated; open thousands of sockets (answer pongs to avoid reap) and/or send 60 MiB JSON frames and unique-string subscriptions. Pod memory limit 1280Mi (st-ws-server.yaml:480), HPA max 3 (hpa.yaml), PDB maxUnavailable 1. WS is not rate-limited at Cloudflare (brief) and the LB sends no per-IP limit.
- Impact: A (OOM-kill of ws pods; reconnect storm; also publishes Redis PUBLISH amplification).
- Exploitability: low effort; current baseline 26 connections platform-wide (prom) so any abuse is visible but nothing stops it.
- Validation: staging only: open 3k idle guest sockets; send one 40 MiB frame.
- Remediation: `WebSocketUpgrade::max_message_size(64KiB)/max_frame_size`; per-IP and global session cap with 503; cap `subscribed_mints|wallets|token_data` (e.g. 256), validate base58 length; per-socket inbound frame rate limit for non-lane messages (only the lane has a limiter); require JWT for firehose frames.
- References: CWE-770, CWE-400, OWASP API4. Related: DOS-008, DOS-014.

### DOS-008  Anonymous WS -> in-cluster amplification (resync lane) and Redis room-interest publishes
- Class: DEFENSE-IN-DEPTH   Severity: Medium   Confidence: Medium
- Affected: `crates/st-ws-server/src/resync.rs`, manager.rs:5593-5660.
- Evidence: A guest may `subscribe_room` (5/session, mint string unvalidated, published to Redis `room:interest` per fresh subscribe) then issue `request` frames that become in-cluster `GET http://st-indexerd/terminal/{mint}/candles` bypassing Cloudflare entirely (resync.rs:60-66). Caps: 4/socket, 5 rps/socket, 64 pod-wide (so about 128-192 concurrent across 2-3 pods, ~24 ms query => theoretical thousands of rps/pod). Subscription check requires the socket to be in the room, but mint need not exist. In-cluster calls are not on the CF rate-limit and share the indexer's 24 candle permits (DOS-001) and CH.
- Impact: A on indexer/CH via a channel the CF rules do not see. Requires many sockets (DOS-007) to reach pod cap.
- Remediation: validate mint exists/base58 before room subscribe and before resync; per-IP socket cap; reserve separate candle-page permits for the WS lane so it cannot starve HTTP users and vice versa.
- Related: DOS-001, DOS-007.

### DOS-009  Single-replica SPOFs and memory blast radius: indexerd 20Gi, node shared with Redis; no PDB for indexer/botd; surge pod may not fit
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: k8s/frankfurt/apps/st-indexerd.yaml:19,1700-1766; data/redis.yaml:80-81,204-246; apps/st-botd.yaml:15; apps/st-ai.yaml:34; st-labd; st-wallet-tracker.
- Evidence: st-indexerd replicas 1, RollingUpdate surge; requests 3 cpu/13824Mi, limits 7 cpu/20Gi (Burstable); dataarm8 allocatable ~30.5Gi (manifest comments) hosts indexer + redis-0 (request 2Gi->limit 5632Mi per comments) and tainted for them only. Two indexer pods at request 13.8Gi each = 27.6Gi + redis exceeds 30.5Gi allocatable, so the surge pod may be unschedulable (rollout stalls; documented intent maxUnavailable 0). No PDB for indexerd/botd/redis (pdb.yaml covers st-api, ws-server, mcpd; CH has its own). st-botd 1 replica, limit 8Gi; priority `prod-critical` only for indexer, redis and prod-default for others; staging `staging-lowest` priority (priorityclasses.yaml) good. cgroup limits make a node-level OOM unlikely (sum of limits 20+5.5+daemonsets < 30.5Gi) so OOM kills are confined to the offending container, but each indexer OOM = ingest outage + hydrate (fix-01 resume mitigates). HPA st-api/ws 2-3, mcp 2-4, CPU 65% only (no memory/RPS metric; connection floods that do not burn CPU do not scale).
- Impact: A on indexer restart loops (as 11:31-13:03Z incident).
- Remediation: autoscale on in-flight/RPS; document capacity for surge; add liveness-independent memory watchdog (soft limit shedding at 85% RSS: admission control reads RSS and sheds); PDBs.
- Related: DOS-001, DOS-010.

### DOS-010  Memory: glibc retention mitigated by malloc_trim loop; jemalloc not default; large buffered responses
- Class: DEFENSE-IN-DEPTH   Severity: Low   Confidence: High
- Evidence: `crates/st-indexer/src/alloc.rs:163-210` (`INDEXER_MALLOC_TRIM_SECS` default 30, 0 disables), jemalloc feature default-off (st-indexer/Cargo.toml:11-27), `GLIBC_TUNABLES arena_max=8, mmap_threshold=1MiB, trim_threshold=512Ki` (st-indexerd.yaml). Responses are buffered `Json(...)` (<=2000 bars about 300 KB; trades <=200 rows; /search <=50), gzip level 4 on indexer and st-api (`router.rs:1647`, http_server.rs:11193) is CPU not memory-heavy; known-size predicate avoids compressing streams. Live: indexerd working set 11.9 GB vs 20Gi limit (about 8 GB headroom; post-fix steady 8.5GB per memory notes). No memory-based load shedding exists; protection is only permits.
- Remediation: RSS-aware shedding; finish jemalloc soak.

### DOS-011  Client-controlled work parameters: bounds are mostly enforced server-side (good), `to`, `mint` and search text are not
- Class: DEFENSE-IN-DEPTH   Severity: Medium   Confidence: High
- Evidence (max work per request, see table): candles window span clamped to 32 days and 2000 bars (`MAX_CANDLE_BARS=2000` candles.rs:87; `MAX_CANDLE_RETENTION_SPAN_SECS` http_server.rs:820; `resolve_candle_page_limit` min(n,2000) :1190-1200; page lookback <=7 days, page.rs:128-135); `unit=quote` raw arm <=2 days (http_server.rs:1307); trades limit clamp 50 default/200 max (trades.rs:29-31, trader-filtered higher `MAX_TRADER_TRADES_LIMIT`); search limit clamp 50 (http_server.rs:10830), but `q` unbounded length (only URL length limit) and `registry.search` is in-RAM ranked index (cheap), cold CH path unbounded concurrency (DOS-003); `/pulse/tokens` and candles mini are POST with body limits and 25 ranges / ~100 mints (batch_route.rs, mini.rs `BODY_LIMIT_BYTES`); marks wallets limit `WALLET_MARKS_BODY_LIMIT` plus per-IP slot; `to` attacker-chosen cache-bust. st-api: 1 MiB body, `/solana/rpc` JSON passes `getMultipleAccounts` with whatever size fits 1 MiB (see DOS-012); `/bots/stats` ids<=50; per-user Redis limits (Read 60/min, Trade 30/min, TradeQuote 30/min).
- Remediation: bound `q` length (64), normalise `to` to bar boundary, forbid `to` in the future/older than retention.

### DOS-012  `/solana/rpc` proxy: authenticated, no per-user rate limit, no per-request timeout, holds protected slot
- Class: CONFIRMED-MISCONFIG   Severity: Medium   Confidence: Medium
- Affected: `crates/st-api/src/routes/solana.rs:164-230`.
- Evidence: method allow-list (16 methods incl. `simulateTransaction`, `getMultipleAccounts`, `sendTransaction`), only metering `record_helius_call` (solana.rs:209), no `check_rate_limit` call anywhere in the file (grep 0), `http_client()` = `st_common::http::client()` = `reqwest::Client::new()` (st-common/src/http.rs:31) with no timeout; JSON `Value` body up to 1 MiB forwarded verbatim to the keyed Helius RPC URL; shares the 20-slot `protected` group.
- Impact: any logged-in user can burn Helius credits (billing DoS / provider 429 for the whole fleet since the key is shared) and pin protected slots if the upstream stalls.
- Remediation: per-user budget (like TradeQuote), request timeout 5 s, body cap 64 KiB, strip batch arrays, cap `getMultipleAccounts` length.
- Related: DOS-005, DOS-013.

### DOS-013  Retry amplification: browser retries at 20 s; origin has no idempotent-GET dedupe; 503 Retry-After honoured only if client implements it
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Medium   Confidence: Medium
- Evidence: brief (FE aborts pages at 20 s and re-requests); indexer returns `Retry-After: 2` (http_server.rs:2240) and `1` for batches (token_batch.rs); resync lane replies error codes so FE falls back to HTTP poll (resync.rs doc "Silence is the one answer it never gives") => degraded WS converts into 2 s HTTP polling per chart; backend-internal retries: CH writer retry/escalating backoff documented (trade_backfill.rs ~1389), gap-heal rebuild budgets, `st_solana` outbound semaphore (`SOLANA_OUTBOUND_CONCURRENCY`, client.rs:927,1061) bound RPC fan-out; reqwest middleware has no retry (st-common/src/http.rs only metrics). A ClickHouse blip causes 5 s timeouts -> 500s -> FE retries; CH read timeouts hold slots (clickhouse.yaml:~423 incident).
- Remediation: FE exponential backoff with jitter honouring Retry-After; server-side negative cache for 503'd keys; circuit breaker around CH reads (none exists: grep "circuit" finds none in request paths).
- Related: DOS-001, DOS-003.

### DOS-014  Observability gaps hamper abuse response: indexer logs lack client IP/UA; WS/HTTP per-IP views missing
- Class: CONFIRMED-MISCONFIG   Severity: Low   Confidence: High
- Evidence: brief; `observe_terminal_request` middleware (http_server.rs:10982) logs latency, not IP; st-mcp uses `into_make_service_with_connect_info` (http.rs:485) but indexer, ws and st-api use plain `axum::serve(listener, app)` (no ConnectInfo) so per-IP limiter keys in indexer (`token_batch.rs:1744`, marks.rs:3455) rely on forwarded headers set by CF (client-supplied if origin reachable; LB is CF-CIDR locked but staging LBs open per brief).
- Remediation: log `CF-Connecting-IP`, UA hash, ASN; verify header only from CF CIDRs.
- Related: DOS-001, DOS-007.

### DOS-015  Postgres: pool bounded (18 conns, acquire 5 s) but no per-statement timeout in the client; Redis pub/sub and streams not trimmed by code reviewed
- Class: PLAUSIBLE-NEEDS-VALIDATION   Severity: Low   Confidence: Low
- Evidence: `st-db/src/pool.rs:54-60` `max_connections` (st-api 18, st-api.yaml:341), `acquire_timeout 5 s`; `grep statement_timeout` in code/manifests finds only a mention of a server-side 120 s role setting (pool.rs:122) and `lock_timeout` for money paths; transaction-mode PgBouncer. Queries from request paths are therefore bounded by that role setting only. botd shares the same Supabase DB; pool exhaustion by st-api reads would not stall botd's own pool (separate process pools) but share Supabase backend limits.
- Not verified: Redis stream MAXLEN for `facts_stream`/bots events (not inspected deeply).
- Open question: confirm role `statement_timeout` in Supabase.

---

## (b) Endpoint risk table

| Endpoint | Service | Auth | Edge limit | Origin limit | Timeout | Max work / request | Risk |
|---|---|---|---|---|---|---|---|
| GET /terminal/{mint}/candles?limit= | indexerd | none | CF 40/10s/IP + to= fingerprint | 24 global/4 per stripe, 503 @500ms (http_server.rs:2162) | CH 5 s; no HTTP timeout | 2000 bars, up to 8 d lookback, <=20M rows/1GiB | High (DOS-001) |
| GET /terminal/{mint}/candles (window) | indexerd | none | same | raw arm 2 permits, ring/coalescer | CH 5 s | 2000 bars / 32 d; quote raw 2 d | Medium |
| GET /terminal/{mint}/trades | indexerd | none | CF 600/10s/IP | none; new CH client per request | CH guard 60 s default | 200 rows (trader filter higher), anchored read 720 h | High (DOS-003) |
| GET /terminal/{mint}/holders, /top-traders, /snapshot, /open, /dev-tokens | indexerd | none | CF 600/10s | none (traders full refresh sem) | CH 60 s guard | holders/trader aggregates over mint history | High |
| GET /search | indexerd | none | CF 600/10s | none; warm RAM then CH cold | CH guard | limit<=50, q unbounded | Medium |
| GET /discover/*, /pulse/* | indexerd | none | CF 600/10s | board served from RAM (ST_BOARD_PAGES) | n/a | <=60-200 rows | Low |
| POST /pulse/tokens, /terminal/candles/mini | indexerd | none | CF | permits + per-IP slot + body limit | CH guard | 100 mints / 25 ranges | Low-Medium |
| GET /img/{mint} | indexerd | none | CF | upstream 16 permits, decode 4, disk cap 1 GiB | 3 s fetch, 5 MiB cap | registry mints only | Low (REJECTED hypothesis below) |
| /admin/*, /debug/* | indexerd | token (404 if unset) | CF | n/a | none | admin backfills | Low |
| /ws | ws-server | none (guest) | none (WS not limited) | rooms 5, slow-kick, no conn cap, 64 MiB msg | write 10 s | unbounded subs, 64 MiB frames | High (DOS-007) |
| /pulse (WS) | ws-server | optional | none | max_sessions 4096/pod default | write timeout | board frames | Medium |
| /protected/* (170 routes) | st-api | JWT | CF 600/10s | ConcurrencyLimit 20 queued, Redis 60/min/user | none | CH/PG reads, walks of 50 bots | High (DOS-005) |
| POST /trade/swap etc | st-api | JWT | CF | own 10 slots, 30/min/user | none | on-chain | Low (negative control) |
| POST /solana/rpc | st-api | JWT | CF | none beyond group 20 | none (reqwest default) | 1 MiB JSON to Helius | Medium (DOS-012) |
| /ai/*/stream | st-api | JWT | CF | group + per-user limits (not inspected in depth) | stream | LLM spend | Medium (open) |
| /auth/privy, /auth/refresh | st-api | none | CF | 10 slots, 20/min/IP | none | Privy call | Low |
| /mcp | st-mcpd | OAuth | CF | per-grant/user windows, per-IP unauth 120/min, 256 KiB body, 500 ms Redis timeout | drain | tool calls | Low |
| wallet-tracker-api, botd ops, labd, ai | internal | ClusterIP | n/a | semaphores in wallet-tracker | n/a | internal | Low |

## (c) Layered-defense gap analysis
- Edge filtering: only two Pro rate-limit rules (per-IP) plus incident-specific fingerprint; no managed WAF/bot management; WS unprotected; per-IP limits do not stop a distributed botnet. Edge caching of candle pages is deliberately off (`no-store`, http_server.rs:2252-2258) so CF cannot absorb repeated identical pages.
- Admission control: strong on 1 route class (candle page), absent for all other indexer routes and st-api (queue, not shed); none on WS connects/frames.
- Bounded concurrency: tower ConcurrencyLimit in st-api (queueing); semaphores scattered per feature; no global in-flight/RSS-aware limiter; no HTTP timeouts anywhere.
- Per-tenant fairness: per-user Redis windows in st-api (fail-open on error, hang on stall); none per-IP/per-user on indexer except batch/marks lanes.
- DB limits: CH per-query guards are good (rows/bytes/memory/time/cancel flag) but one shared user and 56 slots; Postgres pool bounded, no client statement timeout; Redis no response timeouts in 3 services.
- Observability: good metrics, missing client IP/ASN attribution; Tempo down (memory).
- Recovery: cgroup-confined OOM, resume-from-frontier, ch_wal; single replica indexer/CH/Redis/botd; no autoscale for indexer; HPA on CPU only.

## (a) Verified-secure / rejected hypotheses
- `/img/{mint}` disk/network exhaustion: REJECTED. Variants allow-listed widths (image_cache.rs snap_to_allowed_width), 5 MiB cache cap / 25 MiB hard, 3 s fetch timeout, 16 upstream permits, decode concurrency 4, 1 GiB cache with eviction (image_cache.rs:602-607), single-flight; unknown mints 404 (`snapshot_state`).
- Per-query ClickHouse runaway from the indexer: REJECTED for candles/guarded readers (guards + cancel-on-close). Residual: `max_execution_time=0` bypass exists on `<default>` profile but no caller sends 0.
- Interest-table memory growth: bounded (MAX_TRACKED 4096, interest.rs:14-69); open_check queue 1024 / cache 50k bounded. (Pollution can displace real mints for 600 s: Low.)
- WS slow-client buffer growth: REJECTED; bounded 256-frame channels, keep-latest conflation, kick 4008, 10 s write timeout, dead reaping; room cap 5.
- Money path starvation by reads: REJECTED; own 10-slot group (router.rs:263-266).
- st-mcp: rate windows, body cap 256 KiB, Redis op timeout 500 ms, fail-open reads / fail-closed writes, drain: good.
- st-wallet-tracker-api, st-botd, st-labd, st-ai: ClusterIP only (services.yaml:182-270); bare `axum::serve` but not internet-reachable.
- Compression CPU: gzip level 4, min 1 KiB, known-size only, SSE excluded.

## Coverage
Inspected: indexer http_server.rs (router, candles, page admission, trades, img, search, handler start), terminal/{candles,page,candle_coalesce,interest,open_check,trades}.rs, st-common ch_shapes/http, trade_backfill guards, search_ch, st-api router.rs/rate_limit.rs/solana.rs/main.rs serve, st-ws-server main/ws_route/resync, st-ws manager (subscribe handlers), st-mcp http/limits, st-db pool, clickhouse crate and redis crate sources, k8s manifests (indexerd, api, ws, mcpd, redis, clickhouse, hpa, pdb, priorityclasses, services). Not inspected in depth: st-ai SSE streaming and spend caps, st-api analytics/cohort/trader handlers beyond route list, Redis stream trimming, st-botd internals, per-route Redis charge coverage (which routes skip `check_rate_limit`), moka coalescer capacity, exact `to`/`res` handling in all window arms. Tools: grep/sed/find, cargo registry source read, 3 Prometheus instant queries. Requests to origins: none.

## Open questions needing access or authorized tests
1. Staging: does a dropped client connection cancel CH queries (system.processes) behind Cloudflare flexible SSL? 2. Real 503 ratio on `/candles` for legitimate users in the last 24 h (`st_http_candles_total`, CF analytics). 3. Supabase role `statement_timeout`. 4. Redis `maxclients`/client-output-buffer-limit and stream MAXLEN. 5. Whether dataarm8 can schedule the surge indexer pod (kubectl describe node). 6. CF-Connecting-IP trust for indexer per-IP limiters. 7. Which st-api routes skip `check_rate_limit` (the `/bots/{id}/stats` note says "UNLIMITED").
