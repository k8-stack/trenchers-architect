# E (part 1). READ PATH → PRODUCT trigger map, items 1-9

Source of truth: `origin/main` = `99a7270df` (read-only extract). Every `file:line` below is repo-relative and was re-read at that commit. Prior evidence (`architect/evidence/clickhouse-2026-09-30/audit-readpath.md`, `docs/architecture/clickhouse-query-catalogue.md`) was used only as a map; each reused claim is tagged **verified** or **differs**. Prod flag values come from `k8s/frankfurt/apps/st-indexerd.yaml` (the only manifest in the extract; no `k8s/staging/` tree at this commit). Frontend triggers come from `/home/anand/TrenchersAI/trenchers_fe/src` (its HEAD, not pinned).

## E.0 Shared facts every item below depends on

**Table layout.** Prod `pulse.trades` is slot-first: `CH_TRADES_MINT_ORDERED=0`, `CH_TRADES_RECENT=0`, `CH_TRADES_RECENT_READ=0` (`k8s/frankfurt/apps/st-indexerd.yaml:592-608`). So every `WHERE mint = ?` in items 1, 2, 4, 5, 7, 8, 9 is a bloom-skip scan, not a key range (`terminal/trades.rs:406-410` states it; `trade_backfill.rs:5759-5763` "Production's `pulse.trades` is still slot-first (0092's exchange is not applied there, `system.tables`, 2026-09-29)"). **verified** vs prior doc §0.

**The one SETTINGS builder (st-indexer).** `crates/st-indexer/src/trade_backfill.rs:1658-1700`:
```
guard_settings_lane(bytes, max_secs, lane) ->
  max_threads = <4 for Interactive (CH_INTERACTIVE_THREADS, clamp 1..8) | 1 for Background>   (:1498-1520)
  max_bytes_before_external_group_by = bytes/3, max_bytes_before_external_sort = bytes/3       (:1418-1420)
  max_memory_usage = bytes                                  (CH_QUERY_MEM_BYTES, prod 4e9, manifest :530)
  [Interactive: priority = 1] [Background: priority = 10, read_from_filesystem_cache_if_exists_otherwise_bypass_cache = 1]  (:1672-1686, only when CH_QUERY_LANES on; prod =1 manifest :649)
  cancel_http_readonly_queries_on_client_close = 1          (always, both lanes, :1554-1558, :1688)
  max_execution_time = max_secs                             (CH_QUERY_MAX_SECS default 60, clamp 5..600, :1402-1406)
```
Helpers: `ch_mem_guard()` = Background/60 s (`:1315`); `mem_guard_with_deadline(s)` = **Interactive** (`:1598`); `mem_guard_with_deadline_bg(s)` = Background (`:1616`); `ch_mem_guard_interactive()` (`:1620`); `capped_guard_bg(s, rows, bytes)` adds `max_rows_to_read`, `max_bytes_to_read`, `read_overflow_mode='throw'` (`:1729-1747`); `guarded_query(ch, sql, lane, s)` = same pairs as URL options for statements that may exceed the 8 KiB GET limit (`:1705-1757`; the `clickhouse` crate POSTs with `readonly=1` past `MAX_QUERY_LEN_TO_USE_GET`, under which an in-statement SETTINGS is Code 164 — `:1636-1647`). `readonly` is never set by app code (`:16053-16065` test pins it). **`log_comment` is set on NO read anywhere in st-indexer** — grep hits are only the writer's INSERT options (`persistence/clickhouse.rs:7424-7437`, `:3053-3056`, `:17232-17235`) — **verified** vs prior doc §6. Each reader builds its own `Client::default().with_url/user/password/database` (`trade_backfill.rs:1820-1830 read_client`; `terminal/trades.rs:559-563`; `terminal/traders.rs:1270-1274`, `:1085-1089`) — no shared pool. **verified**.

**st-api client** (`crates/st-api/src/clickhouse_trades.rs`): no `clickhouse` crate; `reqwest` POST of SQL text to `CLICKHOUSE_URL` with `X-ClickHouse-User/-Key` headers, settings only as URL params (`:205-226`), one pooled client, `CH_HTTP_TIMEOUT = 150 s` (`:133`); `query_raw` (`:264-266`) = caller owns all bounds; no lane, no `cancel_http_readonly_queries_on_client_close`, no `log_comment` except the st-ai free-form endpoint. **verified**.

**Rollup gate (`mint_daily`, 0022).** Read enabled only if `CH_MINT_DAILY_READ` AND `CH_MINT_DAILY_MV` are both truthy (`persistence/clickhouse.rs:7721-7733`; prod both `1`, manifest `:835`, `:952`). Choke point `mint_daily.rs:2754-2803 fetch_one`: `enabled()` → cached `rollup_verdict(ch).admits(tier)` → per-mint `rollup_repair::trust_token(mint)` → `ch.query(sql).bind(mint)` → `still_trusted`. Verdict cache `COMPLETENESS_TTL = 300 s` (`:393`); observer `GATE_OBSERVER_INTERVAL = 270 s` (`:2207`). Two tiers (`:533-566`): `Tier::History` (needs `history_complete`) and `Tier::CountersAndFees` (needs `history_complete && fees_current`).
