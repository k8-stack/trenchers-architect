# P4b · Live scoreboard, app side: ClickHouse metrics in st-indexerd and st-api

**Opened:** 2026-10-02 · **Done:** 2026-10-03 · **Verdict:** DONE (merged #3003, live with main 200010ba4; §5 measured 2026-10-03 14:01 UTC). Original note: series appear on production with the first st-indexerd / st-api deploy after merge)
**Evidence folder:** post-deploy numbers go in `evidence/<deploy date>-P4b/`
**PR:** https://github.com/TrenchersAI/solana-terminal/pull/3003 (branch `feat/ch-app-metrics`), task CI: https://github.com/TrenchersAI/solana-terminal/actions/runs/36978802486 (green; full-workspace clippy green in run 36976306911)

## 1. What it is
A **control** (measurement), not a table or a query family: Prometheus series emitted by the two services that talk to ClickHouse, for the things only the caller can see. `system.query_log` (P4 baseline, P2 attribution) records a statement once the SERVER has it; it cannot see a read the HTTP client abandoned (reqwest's 150 s timeout in st-api, a dropped future in st-indexerd), the wall time a user actually waited, the rows handed back to the caller, the writer channel, which caches in front of ClickHouse saved a read, or what the writer lost at a stop.

- Who writes it: `crates/st-common/src/ch_metrics.rs` (vocabularies, families, `ChQueryTimer`), recorded from the central helpers P2 touched: st-indexer `ch_shape::Shaped` (now returns a `ShapedQuery` for a `Query` that times `fetch_all` / `fetch_one` / `fetch_optional` / `execute` / `fetch`), st-api `ChConfig::exec_as` (every raw-HTTP statement); `/terminal/{mint}/candles` (`http_server.rs`); the writer (`persistence/clickhouse.rs`); three caches.
- Who reads it: the Grafana / PromQL scoreboard (`docs/architecture/clickhouse-observability.md` §10.4), the per-shape alerts the P3 card deferred (`ClickHouseInteractiveP95` etc. can now be built on `st_indexer_ch_query_duration_seconds{lane="interactive"}`), every later unit's §5 "after" numbers for latency and rows returned per family.
- Decision: **build**. Labels only from fixed vocabularies (shape ids from P2, lanes, enums); never mint / wallet / user.

## 2. Current state (production, 2026-10-02, prod Prometheus via ops MCP `prom_discover` / `prom_query`)
Existing series that already answer part of the question (REUSED, not duplicated):

| Question | Existing series |
|---|---|
| user latency, indexer-served routes (chart, tape, token page, top traders, holders, search) | `st_indexer_terminal_http_seconds{route}` (11 routes) + `st_indexer_terminal_http_requests_total{route,status_class}` |
| user latency, st-api routes (wallet / ledger, portfolio, KOL, AI market) | `http_request_duration_seconds{method,path,status_class}` (middleware, matched route pattern) |
| candle store per read | `st_indexer_candle_reads_total{path,outcome,kind}`, `st_indexer_candle_read_seconds{path}` (incl. `ring_full` / `ring_partial`) |
| open-bar source | `st_indexer_candle_api_provisional_total{source=room|clickhouse}` |
| candle freshness | `st_indexer_candle_complete_to_lag_seconds` |
| ring cache | `st_indexer_candle_ring_{hits,misses,refused,cold,arm_misses}_total` |
| st-api identity cache | `st_api_token_identity_cache_total{result}` |
| rollup answers | `st_indexer_rollup_answer_total{read,state,reason}` (scoreboard metric 17) |
| writer outcomes | `st_indexer_ch_inserts_total`, `st_indexer_ch_rows_total`, `st_indexer_ch_flush_errors_total`, `st_indexer_ch_last_insert_timestamp_seconds` |

Absent before this unit (no series matched on prod): any client-side ClickHouse duration / outcome / rows by shape in either service (`st_api_*` had 15 families, none for ClickHouse statements except the identity cache), any per-request candles metric with resolution, any writer channel fill / rows-per-insert / flush-reason / ingest-freshness / abandoned-at-stop series, any cache counter for the search / chart-probe negative caches or the KOL day-chunk cache.

## 3. Best possible
Every ClickHouse statement timed from the caller's side by the same id the server logs, so `client p95 − server query_duration_ms p95` per shape is the queueing + transfer + decode cost, and `count(outcome=timeout|cancelled)` per shape is the part ClickHouse never logged. Done at the one choke point per service (P2's `Shaped` trait / `exec_as`), not per call site, so new reads are covered by construction. Cardinality bounded by construction: unknown shape ids fold into `other`, enums only.

Alternatives rejected: (a) a custom hyper connector / HTTP-layer sniffer in st-indexer (clickhouse-rs 0.13's `HttpClient` trait is sealed; a byte-sniffing IO wrapper would be fragile); (b) a new `st_api_route_duration_seconds` histogram (the existing middleware histogram already has the matched route and `status_class`; a second would duplicate it, so the route groups are documented as label matchers instead); (c) a mint label on anything (unbounded).

## 4. The change
PR https://github.com/TrenchersAI/solana-terminal/pull/3003 to `dev` (single commit on top of dev, which already contains P2 #2967).

New families (all in `ch_metrics.rs`):

| Family | Labels | Est. series / pod |
|---|---|---|
| `st_indexer_ch_query_duration_seconds` | `shape`, `lane`, `outcome` (ok, timeout, server_error, client_error, cancelled) | ~6 k worst realistic (130 shapes x ~1.5 lanes x ~2 outcomes x 16 buckets); cells exist only once observed |
| `st_indexer_ch_query_rows_returned` | `shape` | ~1.4 k |
| `st_indexer_ch_query_failures_total` | `shape`, `lane`, `kind` (client_timeout, server_timeout, memory_limit, too_many_queries, readonly, server_other, network, decode, client_other, cancelled) | tens |
| `st_api_ch_query_duration_seconds` / `_rows_returned` / `_failures_total` | same | ~550 + ~190 + tens (≈17 st-api shapes) |
| `st_indexer_ch_cache_requests_total` | `cache` (search_unknown_mint, chart_probe_negative), `result` (hit, miss, stale) | 6 |
| `st_api_ch_cache_requests_total` | `cache` (kol_day_chunk), `result` | 3 |
| `st_indexer_candles_request_duration_seconds` | `resolution` (14), `source` (ring, mv, raw, mixed, none, page, quote, error) | ~840 |
| `st_indexer_candles_rows_returned` | `resolution` | 154 |
| `st_indexer_ch_writer_channel_fill_ratio` | — | 1 |
| `st_indexer_ch_insert_rows` | `table` (~27 writer labels) | ~320 |
| `st_indexer_ch_flushes_total` | `table`, `reason` (rows, age, barrier, shutdown, old_partition) | ~80 |
| `st_indexer_ch_ingest_freshness_seconds` | `producer` (10 `WriteLane` labels) | 150 |
| `st_indexer_ch_writer_abandoned_events_total` | `kind` (trade, other) | 2 |

Total new: ~9-10 k series per indexer pod at worst, ~0.8 k per st-api pod.

Behaviour notes: st-indexer `outcome=timeout` = clickhouse-rs `TimedOut` or a socket `TimedOut`; a read inside an outer `tokio::time::timeout` that fires reads `cancelled` (the future is dropped). st-api: reqwest timeout → `timeout`/`client_timeout`; non-2xx → `server_error` with the `Code: N` kind; rows = non-empty body lines (exact for TSV / JSONEachRow; `ai_market_sql` is JSONCompact). The writer does NOT drain its channel at stop (behaviour unchanged); it now counts what it leaves (`count_abandoned_events`, bounded by the depth at stop) and logs a warning when non-zero.

Limits (documented in clickhouse-observability.md §10.5): reads on a client-level shape with no per-statement `.shape` are attributed in `query_log` but not timed; INSERTs are not in `ch_query_*` (the writer families cover them); flush reasons are labelled per call site (small-table event-arm `commit()` = rows, force flush = age, retained buffers = age incl. shutdown, only coverage / token_card stamp shutdown); freshness observes live-batch trades only.

Also in the PR: `clickhouse-observability.md` §9 restores the unit P2 attribution section (format, rules, 118-id vocabulary) that the #2967 merge into `dev` had dropped (dev's §8 became the P3 alerts section and P2's §8 disappeared); cross-references in st-common.md / st-indexerd.md re-pointed.

Tests (st-common `ch_metrics::tests`, st-indexer `ch_shape::tests`, st-api `clickhouse_trades::tests`): fixed vocabularies (outcome, kind, cache result, flush reason, candle source, abandoned kind); only a client timeout is `outcome=timeout` (Code 159 is `server_error`); server-code mapping; unknown shape folds to `other`; duration buckets span ≤ 1 ms to 60 s and every bucket set ascends; a dropped timer records `cancelled`; cache cells materialize; clickhouse-rs error mapping (TimedOut / socket TimedOut → client_timeout, refused → network, Code 159 → server_timeout, 241 → memory_limit, NotEnoughData → decode); st-api wiremock: a 50 ms client vs a 500 ms server increments `kind=client_timeout`, a 500 with `Code: 159` increments `kind=server_timeout`.

Rollback: revert the PR (metrics only; the one behavioural addition is the bounded drain-and-count of already-abandoned events at writer stop, which drops the same events the receiver drop would).

## 5. Measured after (production) — post-deploy checks
To run within 24 h of the first prod deploy of st-indexerd and st-api containing the PR; record numbers in `evidence/<date>-P4b/` and the table below.

| Check (PromQL, prod) | Expect | After |
|---|---|---|
| `count by (__name__) ({__name__=~"st_(indexer|api)_ch_query_.*|st_indexer_candles_.*|st_indexer_ch_(cache_requests|insert_rows|flushes|ingest_freshness|writer_.*)_.*|st_api_ch_cache_requests_total"})` | every family present | |
| `histogram_quantile(0.95, sum by (shape, le) (rate(st_indexer_ch_query_duration_seconds_bucket{lane="interactive"}[15m])))` | tape_page, chart_1s/1m/1h, top_traders, holder_book_read, search_mint_in, ... each with a p95 | |
| `sum by (shape, outcome) (increase(st_indexer_ch_query_duration_seconds_count{outcome=~"timeout|cancelled"}[1h]))` and the `st_api_` twin | the client-side losses query_log may not show; compare with `exception_code=159` per shape | |
| `sum(rate(st_indexer_ch_query_duration_seconds_count{shape=~"other|unattributed"}[1h]))` | ~0 | |
| `histogram_quantile(0.5, sum by (shape, le) (rate(st_indexer_ch_query_rows_returned_bucket[1h])))` | joins `query_log` read_rows per shape → rows read per row returned per family (scoreboard metric 2 by family) | |
| `histogram_quantile(0.95, sum by (resolution, source, le) (rate(st_indexer_candles_request_duration_seconds_bucket[15m])))` | ring ≪ mv ≪ raw | |
| `sum by (cache) (rate(st_indexer_ch_cache_requests_total{result="hit"}[1h])) / sum by (cache) (rate(st_indexer_ch_cache_requests_total[1h]))` (+ st-api) | non-zero hit ratio per cache | |
| `max(st_indexer_ch_writer_channel_fill_ratio)` | ≪ 1 | |
| `histogram_quantile(0.5, sum by (table, le) (rate(st_indexer_ch_insert_rows_bucket[1h])))` and `sum by (table, reason) (increase(st_indexer_ch_flushes_total[1h]))` | rows per part per table; trades mostly `rows`/`age` | |
| `histogram_quantile(0.95, sum by (le) (rate(st_indexer_ch_ingest_freshness_seconds_bucket{producer="live"}[15m])))` | a few seconds | |
| `increase(st_indexer_ch_writer_abandoned_events_total[1d])` after a rollout | the loss F-162 described, now counted | |

## 6. Verdict
Measured 2026-10-03 14:01 UTC (evidence `evidence/2026-10-02-post-deploy/``prometheus.txt`; jobs `st-indexerd-metrics` 4,723 series, `st-api-metrics` 557):
- **Families present:** 31 metric names ✓.
- **Interactive p95 (1 h):** search_mint_in 481 ms, tape_page 241 ms, trader_funders 238 ms, dev_tokens 237 ms, identity_lookup 231 ms, terminal_marks 100 ms, chart_1m 86 ms, mint_daily_counters 69 ms, chart_1s 49 ms ✓.
- **Client-side losses (24 h):** cancelled counters_rebuild 2,525, coverage_lookup 337, dev_tokens 36, trader_funders 10; st-api wt_token_identity 1. These are the losses query_log under-counts. counters_rebuild is Q-R1a's target; coverage_lookup is Q-C1's.
- **other/unattributed shapes:** none in the last hour ✓.
- **Candles p95 by source:** 1S mv 43 ms, raw 98 ms, page 190 ms; 60 mv 204 ms. The ring shows no traffic in the hour.
- **Cache hit ratio:** chart_probe_negative 74 %, st-api kol_day_chunk 97 %; search_unknown_mint 0 % (no repeats in the hour).
- **Writer channel fill:** max 0 ✓.
- **Median rows per insert:** trades 1,349, holder_state 377, trades_unpriced 82, transfers 73, holder_book_meta 54; coverage 4.6, creates 5.2, token_card 9.5, graduations 0.6, watermark 0.5. Tiny parts feed Stage W and the MOVE-OUT list.
- **trades flushes per hour:** age 1,440, barrier 327 ✓ (mostly age, as expected).
- **Live ingest freshness p95:** 8.6 s. That is above the "few seconds" expectation, so it is an observation for Stage W.
- **Abandoned writer events (1 d):** 0 ✓.

**DONE 2026-10-03.** Original criterion: moves to DONE when §5 is filled from production.

## 7. Final document update
None by this agent (`final-production-clickhouse.md` and LEDGER.md are the parent's). Suggested: §L/§O observability rows cite this card; TELEMETRY.md "## App side (P4b)" lists every family.
