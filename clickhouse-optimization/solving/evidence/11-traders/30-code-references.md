# 11-traders: code references (read-only, 2026-10-20)

Deployed sha (all st-* deployments): `a9494336b70c825ea7ddab8c2fea343bd7733806` (main merge #3660, 10-20 14:42 IST).
Caller IPs 10.224.0.106 / .170 / .112 no longer exist (pods replaced). Mapped by code instead:
- `top_traders`, `trader_funders`, `pro_trader` -> **st-indexerd** (`crates/st-indexer/...`; `start_pro_trader_reconciler` spawned only in `bin/st-indexerd.rs`).
- `api_kol_day_chunk`, `api_kol_frontier` -> **st-api** (`crates/st-api/src/providers/kol_leaderboard.rs`, spawned from `st-api/src/main.rs:883`).

## T1 top_traders — `crates/st-indexer/src/terminal/traders.rs`
- SQL: `build_trader_agg_sql_inner` (l.624): `SELECT trader, sumIf(...)... FROM (SELECT ... FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0 AND trader != ''{clause} LIMIT 1 BY signature, event_index) GROUP BY trader` + `trader_agg_guard()` (max_execution_time `TERMINAL_TRADER_AGG_MAX_SECS` default 8s).
- Two variants, same text except the clause:
  - Phase 1 bounded serve: `AND block_time >= now() - INTERVAL 7 DAY` (`TERMINAL_TRADER_AGG_WINDOW_DAYS`, default 7). Only on a cache miss with no usable Full entry.
  - Phase 2 full-lifetime refresh `run_full_refresh` (l.1230): whole lifetime, floored by `trader_agg_floor` = lower of `ch_bounds::creates_floor` and `mint_daily::earliest_floor_with_deadline` (applies because prod `CH_BOUND_RAW_READS=1`). This is the 71.6 M-rows/16-mint hash: huge tokens' lifetime re-scanned.
- Cache: per-mint DashMap, `AGG_CACHE_TTL` 20s, max 512 mints; per-mint single-flight lock; stale-while-revalidate of a Full entry up to `AGG_FULL_STALE_MAX` 90s, each expired serve spawns a new full refresh (`maybe_spawn_full_refresh`); per-mint refresh marker 60s; global full-refresh semaphore `TERMINAL_TRADER_AGG_FULL_CONCURRENCY` default 2 (5s permit wait, then skip); failure cooldown 300s doubling to 6h (both serve and refresh).
- Net effect: a mint someone is watching gets one full-lifetime scan per ~20s TTL expiry, indefinitely.
- Rollup path exists but is dormant: `build_trader_agg_rollup_sql[_full]` over `pulse.trader_pnl_daily`, gated by `rollup_read_admissible(requested, has_token_decimal_provenance=false)` -> hard false (rollup has no decimals). Also needs backfill ledger complete (prod `TRADER_PNL_BACKFILL=0`) and mint age <= 88d (0019 TTL 90d).
- Triggers: `GET /terminal/{mint}/top-traders` (`http_server.rs:7342`) AND `GET /terminal/{mint}/holders` (`http_server.rs:6968`) share the same cache.
- FE (`trenchers_fe src/hooks/use-top-traders.ts`, in prod since 10-12 commit 458d60d98): re-read on every `terminal_trade` WS frame, trailing edge, `TOP_TRADERS_MIN_GAP_MS` 5s, 30s poll when socket closed, staleTime 30s, limit 100. Each viewer of an active mint hits /top-traders up to every 5s.
- Metrics: `trader_agg_serve_reads_total{outcome=queried|cached|shed|not_configured}` (serve path only; full refresh is NOT counted), `trader_agg_serve_shed_total`, `terminal_top_traders_aggregate_unavailable_total{outcome}`, `st_indexer_terminal_http_requests_total{route="top_traders"|"holders"}`, `st_indexer_terminal_http_seconds`.
- Prom (daily increase, 10-17 / 10-18 / 10-19): top_traders requests 3,849 / 2,820 / 3,912; holders requests 2,615 / 4,546 / 5,063; serve queried 559 / 315 / 474; cached 5,804 / 7,033 / 8,529. So most of ~1,600 top_traders CH calls/day are uncounted full refreshes, driven by holders + top-traders views.

## F1 trader_funders — `traders.rs` `fetch_funders` (l.1819), `build_funders_sql` (l.1764)
- SQL: `SELECT wallet, funder, funded_lamports, funded_at FROM (SELECT ... FROM pulse.wallet_links WHERE wallet IN (<page wallets>) ORDER BY wallet, first_seen DESC LIMIT 1 BY wallet) WHERE funder != ''`; Interactive lane, 5s deadline (`FUNDERS_MAX_SECS`).
- Table: `pulse.wallet_links` ReplacingMergeTree(first_seen) ORDER BY wallet (~2.6-3.1 M rows). 100 scattered wallets touch ~100 granules per part -> ~2.3 M rows/call.
- Trigger: every `/top-traders` request, after sort+truncate (page <= 100), joined with RPC SOL balances and holder flows (`http_server.rs:7398`). NO cache. Not called by /holders, /snapshot, /open.
- So F1 calls ~= /top-traders requests (~3,500/day). Metrics: `st_indexer_terminal_funder_rows_total`, `record_terminal_funder_read_failure`.
- Links change only when the insider graph re-walks a wallet (writer `maybe_persist_link`; 50,000 newest links warm-loaded at boot).

## K1 api_kol_day_chunk / api_kol_frontier — `crates/st-api/src/providers/kol_leaderboard.rs`
- Sweep every `KOL_LEADERBOARD_REFRESH_SECS` (default 600, unset in prod) -> 144/day; leader singleton. `KOL_SOURCE` default `both`.
- Frontier: `build_ingest_frontier_parts_sql` (system.parts max_time) once per sweep, row-scan fallback.
- Day chunk `build_day_chunk_sql` (l.314): one UTC day, `PREWHERE trader IN (<109 KOL wallets>)` (prod `kol_wallets` count 109), `LIMIT 1 BY slot, signature, event_index`, `GROUP BY trader, mint`; 500 MB cap, max_threads 1, 120s.
- Window: 30 UTC days (daily=1, weekly=7, monthly=30). Closed days ARE cached in Redis `kols:pnl:v2:day:YYYYMMDD` (32-day TTL) once sealed (day end + 1h grace AND ingest frontier past it). Prom `st_api_ch_cache_requests_total{cache="kol_day_chunk"}` last 24h: hit 8,232, stale 296, miss 2. So the ~150 CH calls/day are TODAY's partial chunk (plus yesterday in grace), re-scanned in full every 10 min. 9.5 M rows/call = trader column of today's partition (trader is not in the sort key).
- Output: Redis `kols:leaderboard:{daily|weekly|monthly}` -> `GET /trackers/kols`, indexer `kol_reconciler`, FE KOLs tab.
- Last changes: 890935207 (10-09, dedup with version column), 643fb0f04 (10-09), c975d8e9f (10-07).

## P1/P2 pro_trader — `crates/st-indexer/src/pro_trader_reconciler.rs`
- P1 `router_users_sql` (l.1248): `SELECT DISTINCT trader FROM pulse.trades WHERE ohlc_side_pool = 0 AND block_time >= toDate(now)-28 AND router_fee_gross_lamports > 0 AND trader != '' LIMIT 2000000`, 300s deadline. Router lane HYDRATE: at boot + every `ROUTER_REHYDRATE` 6h (hard-coded). Safety net only: live trades already feed `note_axiom_trader` every 30s and the set is durable in `pulse.axiom_users` (never expires; `axiom_users_sql` read).
- P2 `classify_rollup_sql` (l.719) over `pulse.trader_pnl_daily WHERE day >= today-28` (128 M rows): legacy "profitable" rule, every `PRO_TRADER_REFRESH_SECS` (prod 21600 = 6h). Under default `PRO_TRADER_ROUTER` (on) it is a SHADOW only (`st_indexer_pro_compare_*`), never shown.
- Consumer: active rule's set -> registry `pro_traders_count`, `smart_trader_pct`, pro chips on tape / holders / top traders / marks.
- ~2,000/day smaller statements: likely `pulse.axiom_users` flush inserts (Writer lane, l.1831) and durable reads; not verified here.
- Metrics: `st_indexer_pro_router_hydrate_total{outcome}`, `st_indexer_pro_axiom_users_read_total`, `st_indexer_pro_wallets`, `st_indexer_pro_router_noted_total`, `st_indexer_pro_new_wallets_total`, `st_indexer_pro_lane_restarts_total`.

## Changes since 10-05
- traders.rs: c975d8e9f / 86d372f66 (10-07 TRE-6026); TRE-7252 95f09043b + fcb24aefd + 0511eae44 (10-18 commits) reached prod only on 10-20 (not ancestor of 10-18 a015b61d0 or 10-19 97913ebbf). No code change to these reads shipped on 10-18.
- 10-18 rise matches traffic: holders requests 2,615 -> 4,546 -> 5,063/day (each holders view also keeps the full-lifetime refresh loop alive) and top-traders requests ~2,800-3,900/day (one funder read each). 10-16 counts are low (947 top-traders) because of deploys/restarts that day.
