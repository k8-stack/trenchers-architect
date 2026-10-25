# Issue 8 · 1-second chart reads: every USD chart request is a fresh 25-minute ClickHouse read
**Linear:** [TRE-7113](https://linear.app/trenchersai/issue/TRE-7113) (related: TRE-7079 issue 7, TRE-6086 issue 3)

**Status:** RESEARCH DONE 2026-10-16, RE-CHECKED 2026-10-17 (§13: live numbers, U1/U3/U4/U5 settled, two new defects H5 and H6, estimates corrected, order changed). Read-only. Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase. **Read §13 first; it supersedes §5-§7 where they differ.**
**Owner:** Anand · **Opened:** 2026-10-16
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/08-charts/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `ebd949373` with file:line (frontend: `trenchers_fe` `origin/main` `f9308dd92`).
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed:** st-indexerd `ebd949373` since 2026-10-16 16:24Z. Frontend: the `origin/main` code read here (`f9308dd92`); whether Vercel serves exactly that is not confirmed (U4).

---

## 1. The problem in plain words

A token chart at 1-second resolution shows the last 1,500 seconds (25 minutes). The browser loads that window from the indexer, and since 2026-10-12 it sends a second request for the same window in USD.
- The **SOL** request is mostly answered from the indexer's memory (the candle "ring"). Only the newest one or two minutes are read from ClickHouse.
- The **USD** request has no memory cache, no request merging and no edge cache. **Every one of them reads 25 minutes of `pulse.candles_usd_1s` from ClickHouse.** About 1,495 of those 1,500 seconds are unchanged since the previous request a few seconds earlier.

Visible chart rows on an open board refetch their whole window every 30 s, per browser tab. The USD request goes out even when the SOL answer came from the browser's own cache. So on 10-15 the indexer served 282,429 USD requests against 104,335 SOL ones, and **276,196 25-minute USD reads hit ClickHouse (1.98 TB)**. The busiest token was read 2,446 times in one hour, once every 1.5 s.

`chart_1s` overall was 0.34-0.86 TB/day until 10-14, then **2.79 TB on 10-15** and 2.29 TB on 10-16. The USD route reached main on 10-12. The jump on 10-15 from 05:00Z lines up with more chart requests (traffic), not with a code change (U1).

**Correction to the workload map (RC23):** the chart *rooms* are not this traffic.
- Rooms keep their candles in memory and fold new trades.
- They read ClickHouse only for the 1-3 minutes before they were created, SOL only, at most 3,600 s.
- They stop polling once those buckets are final.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend (`01-daily-trend.txt`)

| Day | `chart_1s` calls | TB | K rows/call | zero share | `chart_1m` TB |
|---|---:|---:|---:|---:|---:|
| 10-10 | 300,861 | 0.72 | 10.6 | 0.23 | 0.80 |
| 10-11 | 134,581 | 0.34 | 10.7 | 0.22 | 0.47 |
| 10-12 | 326,027 | 0.86 | 11.4 | 0.23 | 1.07 |
| 10-13 | 142,367 | 0.53 | 14.9 | 0.19 | 0.36 |
| 10-14 | 183,460 | 0.61 | 12.9 | 0.15 | 0.61 |
| 10-15 | 556,326 | **2.79** | 16.6 | 0.06 | 0.34 |
| 10-16 (to ~19:50Z) | 522,674 | 2.29 | 15.3 | 0.13 | 0.34 |

The workload map (10-04/05) had `chart_1s` at ~0.29 TB (room seeds ~0.19 TB, real windows ~0.10 TB).

### 2.2 Per statement, 10-15 (`02-cost-per-hash.txt`)

| | Table | Calls | TB | Rows/call | Rows returned | Tokens |
|---|---|---:|---:|---:|---:|---:|
| S1, USD window | `candles_usd_1s` | 276,196 | **1.98** | 23.2 K | 794 avg | 4,265 |
| S2, SOL tail | `candles_1s` | 278,614 | 0.80 | 9.8 K | 31.5 avg | 5,139 |
| others | `candles_1s` | ~1,500 | ~0.01 | | | |

### 2.3 Window shape and cadence, 10-15 14:00-15:00Z (`05-per-mint-cadence.txt`)

- **S1:** the window is always exactly **1,500 s, ending at the current second** (p10-p90 of `now − to` = 0-1 s). 29,098 calls across 271 tokens, 107 calls per token per hour. The busiest token, `9a98oQ…pump`, was read 2,446 times in the hour, with a fresh 1,500 s window every 1-8 s.
- **S2:** a 60-121 s window around now. 11,219 calls across 299 tokens.

### 2.4 Who calls (`03-callers.txt`, `04-hourly.txt`)

- Every call comes from the st-indexerd pod (`initial_address` changes at each indexer deploy), user `trenchers`, `log_comment` `shape=chart_1s lane=interactive`. It serves the browser's HTTP chart requests.
- Hourly calls rose from ~5-10 K/h (10-14) to **20-50 K/h from 10-15 05:00Z**, over only a few hundred tokens an hour.

### 2.5 Indexer counters, 1 day to 10-16 00:00Z (`06-prom.txt`)

| Counter | Value |
|---|---:|
| `st_http_candles_total{unit="usd"}` | **282,429** |
| `st_http_candles_total{unit="sol"}` | 104,335 |
| request count `resolution="1S", source="usd"` | **274,303**, all of them ClickHouse reads (= S1) |
| request count `1S, source="mixed"` (ring + ClickHouse tail) | 88,860 |
| request count `1S, source="mv"` / `raw` / `page` / `ring` | 8,111 / 206 / 197 / 54 |
| `candle_ring_hits` / `misses` / `cold` | 90,442 / 13,730 / 699 |
| `candle_coalesce_flights` / `joins` | 296,735 / **20** (merging of identical in-flight reads almost never fires) |

Hourly USD requests on 10-15: 00h 1,873 → 05h 1,021 → 06h 6,886 → 08h 13,357 → 10h 16,046. SOL rose at the same time (05h 240 → 10h 10,095). Both rose together, which points to traffic.

---

## 3. How it works today (MEASURED; lines in `evidence/08-charts/30-code-references.md`)

- **Frontend** (`trenchers_fe` `src/lib/tradingview/pulse-candles.ts`):
  - `CANON_HISTORY_BARS = 1500` (`:1198`): a 1S chart asks for 1,500 s up to now.
  - `startCandleFetch` (`:2134-2147`) sends a parallel `&unit=usd` companion with the same from/to for every SOL read except the 2-second live poll. That includes `warm=1` board and hover prefetches, `/open` seeds, and reads whose SOL answer came from the browser cache (`:573-604`, `:854-866`).
  - A visible 1S row on an open board refetches its whole window when its 30 s cache entry is stale and the window is not settled.
  - There is no cache shared across tabs.
- **Backend USD path:** `serve_usd_candles` → `fetch_usd_candles` (st-indexer `http_server.rs:1709`, `:1744`; SQL `candles.rs:594`). No ring, no coalescer, no edge cache, so every request is one S1 read.
- **Backend SOL path:**
  - Goes through the ring. A hit serves settled buckets from memory; S2 reads only the newest tail.
  - `warm=1` reads never fill the ring, because the token isn't being viewed (`candle_ring.rs:913`).
  - `/open` (`http_server.rs:5208`) skips the ring.
- **What changed:** backend `386be8fa0` (`?unit=usd` route, main 10-12 06:52Z) and FE `7955b51b8` plus follow-ups (USD companion, main 10-12 09:40Z). Nothing on the candle path deployed near 10-15 05:00Z (U1).
- **Tables:** `candles_usd_1s` is AggregatingMergeTree, `PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)`, 13 partitions, 110 parts, 7.4 GiB (`07-schemas.txt`). A 25-minute read touches 1-2 day partitions but every unmerged part in them: 23 K rows read for ~800 returned.

---

## 4. What must stay exact (invariants)

1. A chart bucket shown to a user is the stored bucket. A late fill, a correction or a retraction (issue 3) must reach the chart, so any cached bucket must be invalidated when its stored version changes.
2. A bucket that is not yet final (after `complete_to`) is always read fresh or folded live, never served stale.
3. USD values are the trade-time USD price (`candles_usd_1s`), never SOL × today's rate.

---

## 5. Options, ranked

### 5.1 Phase 1: give the USD path the same ring and coalescer as SOL (PROPOSED, backend only)

- Serve the settled part of a USD window (buckets ≤ `complete_to`) from memory.
- Read only the unsettled tail from ClickHouse, exactly as the SOL "mixed" path does.
- Merge identical in-flight requests.
- Use the SOL ring's invalidation (revisions, history writes, retractions) for the USD leg too, keyed by the same (mint, bucket).

**Exactness:** the same rules the SOL path already runs in production (invariants 1-2).

**Cost (ESTIMATE):** S1 becomes a tail read like S2 (~10 K rows instead of 23 K), and only on a miss. **1.98 → ~0.2 TB/day.**

### 5.2 Phase 2: the browser tops up instead of refetching (PROPOSED, frontend)

When a 1S row's cache entry goes stale, fetch only from the last settled bucket to now, instead of the whole 1,500 s. Do it for SOL and USD.
- **Exact:** settled buckets do not change without a revision, and the backend already marks revisions.
- Cuts the backend request size, and with phase 1 nearly all ClickHouse reads.

### 5.3 Phase 2b: do not send the USD companion on `warm=1` prefetches (PROPOSED, frontend)

- Only if USD is not what the board row draws (U3).
- If the row draws USD, keep the companion and rely on 5.1.
- Not a product change: nothing the user sees changes.

### 5.4 Rejected

- **Raise the browser cache TTL above 30 s:** shows stale unsettled bars (invariant 2).
- **Derive USD as SOL × the current rate:** wrong by definition (invariant 3).
- **Cap requests per token:** hides demand and drops real reads.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Depends on |
|---|---|---|
| 0 | Settle U1 (traffic vs code on 10-15) with PostHog sessions or request counts 04:00-07:00Z; add a label telling warm, open, companion and direct USD requests apart | nothing |
| 1 | USD through ring + coalescer, tail-only ClickHouse reads, shared invalidation. One PR to dev | nothing |
| 2 | FE top-up from the last settled bucket (SOL and USD) | phase 1 recommended first |
| 2b | FE: no USD companion on warm prefetch when the row draws SOL | U3 |

---

## 7. Expected effect (ESTIMATE from 10-15 rates)

| | 10-15 | After 1 | After 2 |
|---|---:|---:|---:|
| S1 (USD) | 1.98 | ~0.2 | ~0.05 |
| S2 (SOL tail) | 0.80 | 0.80 | ~0.3 |
| **`chart_1s`** | **2.79 TB/day** | **~1.0** | **~0.35** |

The cost scales with traffic: the more open tabs, the larger the saving.

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **H1.** The USD candle route has no ring, coalescer or edge cache; every request is a full-window ClickHouse read.
- **H2.** The FE sends the USD companion even when its SOL answer came from the browser cache, so USD requests run at 2.7× SOL.
- **H3.** The candle coalescer joins almost nothing (296,735 flights, 20 joins); identical reads are not merged.
- **H4.** No metric or `log_comment` separates warm reads from real opens, or the USD companion from a direct USD request.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | Why requests rose from 10-15 05:00Z (more tabs/users vs a change) | PostHog sessions and chart pageviews 04:00-07:00Z on 10-14 vs 10-15; `st_http_candles_total` per hour |
| U2 | How one token reaches 2,446 reads/hour (many tabs, or a tab polling USD faster than the 30 s TTL) | Indexer access logs or a per-request client label for one hot token over 10 minutes |
| U3 | Whether a board row draws USD (the companion is then needed) or SOL | FE: which leg the row component renders |
| U4 | Whether Vercel production serves `f9308dd92`'s chart code | Vercel deployment commit for production |
| U5 | What S2 is per request (one tail read per "mixed" request, or more): 278,614 S2 calls vs 88,860 mixed requests | Code map §SOL path plus a per-source counter |

---

## 10. Product decisions (genuine, for Anand)

None. Phases 1 and 2 keep what users see identical, and 2b depends only on U3. 

---

## 11. Rules for working on this issue

- Correctness first (C1). A cached bucket must be invalidated on any revision. Unsettled buckets are always fresh. USD stays trade-time.
- Do not ask Anand to choose an implementation that code, metrics or production can answer.
- **Production is read-only:**
  - ClickHouse: `evidence/08-charts/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/08-charts/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Code is read-only:
  - Backend at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`.
  - Frontend via `git -C /home/anand/TrenchersAI/trenchers_fe show/grep origin/main`.
  - Never checkout, pull, fetch or modify either repo. Never `cd` into one inside a command that writes files. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 13. Re-check 2026-10-17 (supersedes §5-§7 where they differ)

Deployed now: st-indexerd **`f16360f82`** since 2026-10-17 09:02Z. Candle path identical to `ebd949373`: the only change in `http_server.rs` is `handle_dev_tokens` (MEASURED, `git diff ebd949373 f16360f82`). FE production: see U4. Evidence: `40-recheck-2026-10-17.txt` (ClickHouse), `41-prom-2026-10-17.txt` (Prometheus), `31-phase1-backend-code.md`, `32-phase2-frontend-code.md` (code maps, sub-agents; key lines re-checked by hand).

### 13.1 Last full 24 h (10-16 00:00Z to 10-17 00:00Z) vs 10-15 (MEASURED)

| | 10-15 | 10-16 | 10-17 00-11Z |
|---|---:|---:|---:|
| S1 USD window: calls / TB / MB per call | 276,196 / 1.977 / 7.2 | 217,627 / 1.479 / 6.8 | 10,258 / 0.060 / 5.9 |
| S2 SOL `candles_1s`: calls / TB | 278,614 / 0.803 | 397,463 / 1.080 | 28,582 / 0.065 |
| S2 tokens / S1 tokens | 5,139 / 4,265 | 5,974 / 4,619 | |
| **`chart_1s` total** | **2.79 TB** | **2.58 TB** | 0.13 TB |
| `st_http_candles_total` usd / sol | 282,429 / 104,335 | 226,755 / 113,502 | |
| 1S requests by source: usd / mixed / mv / raw / page / ring / error | 274,303 / 88,860 / 8,111 / 206 / 197 / 54 / 8 | 215,276 / 89,499 / 13,540 / 294 / 405 / 12 / 411 | |
| ring hits / misses / cold | 90,442 / 13,730 / 699 | 91,196 / 21,964 / 694 | |
| coalescer flights / joins | 296,735 / 20 | 427,309 / 26 | |
| **room seed reads (ok)** | **179,713** | **289,681** | |

- Hourly: S1 ran 10-21 K/h until 10-16 15:00Z, then 2-6 K/h; from 22:00Z almost nothing (65, 16, 515 ... per hour). `query_log` is complete every hour (all initial queries 46-165 K/h), so the drop is real, not a logging gap. chart_1m fell at the same hours.
- S1 shape unchanged (10-17 08:00Z: 2,356 calls, 173 tokens, window 1,498-1,500 s ending at now, 2,352 distinct windows).
- S1 latency 10-16: p50 29 ms, p99 80 ms, p99.9 146 ms. 10-17: p99.9 645 ms.

### 13.2 New finding: two thirds of S2 are room seeds that poll for minutes (H5)

The S2 count equals HTTP SOL reads plus room seed reads (MEASURED):

| Day | S2 calls | HTTP 1S SOL (mixed+mv+raw+page) | room seed reads | sum |
|---|---:|---:|---:|---:|
| 10-15 | 278,614 | 97,374 | 179,713 | 277,087 |
| 10-16 | 397,463 | 103,738 | 289,681 | 393,419 |

Splitting S2 by window (`40-…`): windows read more than once with a minute-aligned start are the seeds (seed `lo` is a minute boundary and the window is fixed, `room_seed.rs:96-127`). 10-15: 179,148 calls over 5,034 windows (35.6 reads each), **0.432 TB**. 10-16: 290,442 calls over 7,086 windows (41 each), **0.705 TB**. One-off windows (the HTTP tails) 0.37 TB both days. In 10-16 21:00Z, 96 % of S2 calls were seeds: spans 180-540 s, 92-153 reads per window over 5-9 minutes.

Why (MEASURED, code `f16360f82`): a seed is exact only when `complete_to >= hi` (`room_seed.rs:125`). Until then it re-reads the WHOLE 1 s part every 1 s (until `hi+120`), then every 10 s (`poll_after`, `room_seed.rs:131-141`), and the old rows are replaced, not kept (`room_bars.rs:1516`, per `31-…`). `st_indexer_candle_complete_to_lag_seconds` (max over the single pod) over 10-16: **p10 12 s, p50 40 s, p90 46 s**, spikes to 600+ s and `-1` (unproven) around restarts (`41-…`). The `complete_to.rs` header expects 6-7 s at the median. So every viewed room costs about 40 seed reads before it settles. Seeds never read `candles_usd_1s`.

This corrects §1's "rooms are not this traffic": true for S1; false for S2 (0.43-0.71 TB/day). RC23's verdict (room seeds, MOVE TO MEMORY) stands, at 2-4× the workload map's size. Why `complete_to` sits at ~40 s is UNKNOWN (the confirmed-trade gate and 5 s batch are the INFERRED suspects; it is a separate question).

### 13.3 New finding: the FE re-asks the full USD window on every cache hit (H6)

MEASURED, FE `origin/main` `pulse-candles.ts`:
- `usdAskedFor` reuses an earlier ask only when `e.from <= from && e.to >= to` (`:739-741`).
- `enrichCachedUsd` (`:791-830`) does not check whether the cached bars already carry USD legs.
- Every covered cache hit calls `awaitCachedUsd` for `[from, to)` (`:3081-3083`).

At 1S `to` is the current second, so any hit more than 1 s after the last ask sends a new 1,500-bucket USD read, even when SOL is not refetched. This is why USD requests run at 2× SOL (226,755 vs 113,502 on 10-16). It is a bigger cause than the 30 s TTL in §1. These enrichment reads go without `warm=1` (`:812-816`, per `32-…`).

### 13.4 Unknowns settled

- **U1 (traffic or code on 10-15 05:00Z): neither more users nor a code change.**
  - PostHog, `$pageview`, project 487747. Sessions/hour 10-14 04-07Z: 7, 10, 11, 8. 10-15 04-07Z: 7, 11, 11, 11. Chart pageviews (`/terminal/`, `/token/`) 0-9/h both days. Sessions stay 5-45/h across 10-14 to 10-17.
  - The most persistent users through 10-15 05:00Z to 10-16 15:00Z sat on `/ai-agent` pages (11-24 active hours each).
  - The CH curve is spiky over few tokens (10-15 06:00Z: 9,145 calls over 41 tokens; 10-16 09:00Z: 11,106 S1 over 34 tokens).
  - INFERRED: a handful of long-open tabs drives the volume, multiplied by H6. No FE deploy lines up with 10-15 05:00Z, 10-16 15:00Z or 10-16 22:00Z (FE production deploys below).
  - U2 (which tabs) stays open: no request label (H4).
- **U3 (does a board row draw USD?): rows draw nothing.** (MEASURED, `32-…`)
  - Rows only schedule warms. `warmTerminalChartForMint` discards the answer (`preload-terminal-chart.ts:170-185`); the only drawing is an offscreen preview after hover.
  - The terminal chart opens in USD market cap by default (`pulse-candles.ts:396-399`). The USD/SOL choice is not persisted. SOL mode never reads USD legs (`:462-465`).
  - On open, `getBars` sends the companion and waits up to 1.5 s (`USD_COMPANION_WAIT_MS`, `:633`, `:844-850`), then paints SOL × current rate and repaints when the legs land (`:698-700`).
  - /ai-agent pages publish no board warm. Their reads come from hovers and clicks, the bot-timeline tooltip (one warm SOL+USD per open, `bot-timeline-hover-candles.tsx:56`, and it DRAWS USD), and position mini charts (`POST /candles/mini` every 60 s, no USD).
- **U4 (what Vercel production serves): settled from GitHub deployment records** (`gh api repos/TrenchersAI/trenchers_fe/deployments?environment=Production`).
  - Production deploys: `257172410` 10-15 03:46Z, `2d282af40` 10-15 06:35Z, `0aa4bf680` 10-16 08:19Z, **`f9308dd92` 10-16 18:45Z**, **`4bdab71a3` 10-17 10:42Z (live now)**.
  - `4bdab71a3` is 44 commits ahead of `f9308dd92`. `pulse-candles.ts` changes by 2 lines (`carryUsd` in `patchCachedTerminalCandles`). `trenchers-datafeed.ts` changes by +531/-68: in USD mode a visible `bar_patch` that changes a closed bar now becomes a reset read with USD (`usdPatches`, `usdNativeRequired`, per `32-…`). That is a new, small source of USD reads, live only since 10:42Z.
  - Any FE change must be built on the current FE `main`, not `f9308dd92`.
- **U5 (what S2 is per request): settled by §13.2.** One S2 per HTTP SOL 1S read (mixed tail or full mv read), plus one per room seed read. Seeds are ~65-73 % of calls.

### 13.5 Backend facts for phase 1 (MEASURED, `31-…`, f16360f82, paths under `crates/st-indexer/src/`)

- **Ring key and settle rule.** The ring key is `RingKey{mint, res_secs}`, with no unit (`terminal/candle_ring.rs:659`). An entry holds sparse `Vec<Candle>`, `covers_from`/`covers_to`, the history word, the arm and an LRU stamp (`:665-683`). Settle = `max(90 s, now - complete_to)` (`candle_ring.rs:636-651`), so cached bars never pass `min(now-90, complete_to)`.
- **Invalidation.** The F3 history-write fence is per mint and covers every resolution. It is armed by the live flush (`persistence/clickhouse.rs:20116`), the old-partition lane (`:4934`) and the candle repair (`candle_repair.rs:2676`), which rewrites the SOL and USD tables under one guard. `candle_revision`/`bar_reset` and live retraction do not touch the ring. With the confirmed-trade gate, a phantom never reaches `pulse.trades`, so a retraction never changes a stored bucket. The only process that writes `pulse.trades` and every `candles_*` table (`candles_usd_1s` included) is st-indexerd (10.224.0.104, 982 inserts/h each, `40-…`), so the in-process fence sees every write.
- **USD writers.** `candles_usd_1s_mv` is fed from `pulse.trades` with the row's own `sol_usd`, in the same inserts as the SOL view, so F3 covers it. **The one USD-only rewrite:** `candle_quote_backfill` drops and re-inserts whole days with no fence. It is refused for days at or after `owned_from` (`candle_quote_backfill.rs:313-324`).
- **USD route.** It does a coverage lookup (60 s cache), clamps the window, then `fetch_usd_candles` goes straight to the driver (`terminal/candles.rs:684-697`): no ring, no coalescer, no Cache-Control. `UsdCandlesResponse` carries `complete_to` and per-bar `provisional` (`http_server.rs:1765`, `:1786`).
- **Coalescer.** The key is (mint, SQL, arm, from, to, history word) (`terminal/candle_coalesce.rs:159-170`). It joins only during flight. 1S windows move every second, hence ~0 joins. No alignment fixes that without serving a stored answer (invariant 2).
- **Hot gate.** Ring fills need `is_viewing`. In practice `ring_cold` (fills refused as not hot) is 694/day against 91,196 hits. 86 % of 1S SOL HTTP reads were ring partial hits (89,499 / 103,750). INFERRED: the companion's mints are the same, so a USD ring hits at about that rate.

### 13.6 Cost per call is set by parts, not by window length (MEASURED → corrects §5.1 and §7)

- An HTTP SOL tail (90-130 buckets) reads 3.5 MB per call: 0.375 TB / 106,762, 9.8 K rows for ~30 returned.
- A seed (180-540 s) reads 2.4 MB per call.
- A 1,500 s USD window reads 6.8 MB per call.

So turning a full window into a tail saves about half the bytes per call, not 90 %. The remaining floor is granules per part (C3, a schema question for steps 4-5). **§7's "1.98 → ~0.2 TB" for phase 1 is wrong.** The lever that matters is the number of calls.

### 13.7 Revised plan and estimates (PROPOSED; ESTIMATE at 10-16 traffic, S1 1.48 TB)

| Phase | What | Repo | S1 after (TB/day) | Saves |
|---|---|---|---:|---:|
| **2a** | FE: in `enrichCachedUsd`/`usdAskedFor`, ask USD only for bars in `[from, to)` that lack legs (first missing settled bar to `to`); nothing when none is missing. Keep the companion on real SOL fetches. | trenchers_fe | ≤ 0.77 (USD calls ≤ SOL fetches, 113.5 K) | ≥ 0.7 |
| **1** | Backend: USD through the ring and coalescer (spec below) | solana-terminal | 2a+1: ≤ 0.45 | ≥ 0.3 more |
| **2b** | FE top-up: `refetchFrom = covered \|\| stale ? from : …` (`pulse-candles.ts:3057`) becomes `max(from, firstUnsettled)` when the segment holds the history start; the USD twin follows | trenchers_fe | ~0.4 | small, bytes only (§13.6) |
| 2c | FE: no companion on `warm=1` (rows draw nothing, U3). Hold until 2a is measured: it moves the USD read to the open, where the 1.5 s cap can paint SOL × rate (risk R3) | trenchers_fe | | unknown share (H4) |
| 3 | Room seeds (H5): stop re-reading final rows while `complete_to` lags; needs its own design | solana-terminal | S2 −0.4 to −0.7 | 0.4-0.7 |
| 0 | `warm` and `caller` labels on `st_http_candles_total` and `log_comment` (H4) | solana-terminal | | measurement |

**Phase 1 spec (PROPOSED, from `31-…`):**
1. `candle_ring.rs`: add `unit: Sol | Usd` to `RingKey`, through `get`/`fill`. Eviction, the 1 s sweep and F3 then cover USD unchanged (F3 is per mint, all keys).
2. `candles.rs`: a USD window read through `run_candles_query` (coalescer), same SQL builder (`build_usd_candles_sql`, `:594`), `keep_priced_usd_bars` after, `candle_read_path` labels `usd_1s`/`usd_1m`.
3. `http_server.rs`: `serve_usd_via_ring`, the same flow as `serve_candles_via_ring` (`:1920-2028`): full hit = memory; partial = read `[split, to)` only and extend; history word re-checked after the read (`:1972`). Window mode only; count mode stays direct.
4. USD-only fence: fill or serve a USD entry only for buckets at or after `owned_from` and at or after `usd_from`. Refuse a fill when `complete_to` is unproven.

**Why phase 1 keeps the three invariants:**
1. A cached USD bucket is invalidated by every writer that can change it. F3 covers live flushes, old-partition writes and repairs. Rule 4 excludes the only fence-less writer (the backfill, before `owned_from`). Retraction never changes stored rows.
2. Only buckets ≤ `min(now-90, complete_to)` are stored. The tail is always read fresh, exactly as SOL "mixed" does today.
3. The bars are the same `candles_usd_1s` rows, the same SQL and the same `keep_priced_usd_bars`. Nothing is derived from SOL.

### 13.8 Defects added (not filed in FINDINGS.md)

- **H5.** Room seeds re-read their whole 1 s part every 1-10 s until `complete_to >= hi`; with `complete_to` ~40 s behind, ~40 reads per room (0.43-0.71 TB/day).
- **H6.** The FE USD memo matches only `e.to >= to`, so every 1S cache hit re-sends a full-window USD read.
- **H7 (existing behaviour, invariant 3).** On open, if the USD companion takes over 1.5 s or fails, the chart paints SOL × current rate until the legs land (`pulse-candles.ts:633`, `:698-700`). S1 p99.9 was 146 ms on 10-16 and 645 ms on 10-17, so this is rare today; 2c would make it more frequent.

### 13.9 Open risks and what settles each

| # | Risk / unknown | Settled by |
|---|---|---|
| R1 | Phase 1 hit rate on USD lower than SOL's 86 % (warm-only mints are swept) | after-number: `source="usd_ring"`/`mixed` share of 1S USD requests, and S1 calls/day |
| R2 | 2a's saving: how many USD reads are re-asks vs paired with a SOL fetch | after-number: `st_http_candles_total{unit="usd"}` ÷ `{unit="sol"}` (2.0 today; target ≤ 1.0) |
| R3 | 2c raises SOL × rate paints (H7) | measure the open-time USD wait (a FE timing) before 2c |
| R4 | `4bdab71a3` adds reset reads with USD | `st_http_candles_total{unit="usd"}` per hour from 10-17 10:42Z vs before |
| R5 | Traffic: savings scale with a few heavy tabs; 10-17 is ~20× lower than 10-16 | U2 needs H4 labels |
| R6 | Why `complete_to` lags ~40 s (drives H5 and the ring settle edge) | `st_indexer_watermark_lag_slots` and the writer's committed frontier vs applied, per hour |
| R7 | USD backfill before `owned_from` changes a USD bucket with no fence | covered by rule 4; check `owned_from` in prod config before build |

### 13.10 Cost of delay (ESTIMATE)

- At 10-16 traffic, H6 plus no USD ring cost 1.48 TB/day; 2a alone saves ≥ 0.7 TB per day of delay, 2a+1 ≥ 1.0.
- At 10-17 traffic (0.06 TB of S1 in 11 h), the saving is ~0.1 TB/day.
- The cost follows a few open tabs and can return to 2 TB/day on any busy day.

## 14. Wider candle investigation 2026-10-19 (pointer)

The full candle investigation is `architect/candles/REPORT.md` (evidence `architect/candles/evidence/`). What changes for this issue:
- **H5 has a root cause (MEASURED timing, CODE mechanism).** `complete_to` lag was 2-6 s until 10-08 10:00Z and 40-48 s after `d40111e62` (commit `aa8b3df36`, `CH_CONFIRMED_GATE_ALL=1`: the candle frontier waits on every table's buffer). Fixing that (REPORT I3) cuts seed polling at the source; seeds were 89 % of S2 on 10-18.
- **More FE USD sources than H6 (CODE, `eb0431013`):** USD is sent in SOL mode, a 28-day res=60 USD floor probe, uncached count pages, and USD on every catch-up read. 2a should cover all of them (REPORT I5).
- **10-18 numbers (MEASURED):** S1 73,635 calls / 0.347 TB; S2 239,562 / 0.579 TB. Chart reads 1.44 TB of 12.57 TB on candle tables; ATH lanes 10.95 TB (issue 7).

## 12. History

- 2026-10-19: wider candle investigation (`architect/candles/REPORT.md`). H5 root cause found (`complete_to` regression from 10-08), more FE USD sources found, 10-18 numbers recorded in §14.

- 2026-10-17: re-check. Image `f16360f82` (candle path unchanged). `chart_1s` 2.58 TB on 10-16, falling ~20× from 10-16 22:00Z (real, `query_log` complete). New: H5 (room seeds = ~2/3 of S2, 0.71 TB, `complete_to` lag ~40 s), H6 (FE USD memo re-asks on every hit), H7. U1 (not users), U3 (rows draw nothing), U4 (prod FE `4bdab71a3` since 10:42Z), U5 (S2 = HTTP + seeds) settled. §7 estimate corrected (bytes per call are part-bound). Order changed: 2a first. Code maps `31-…`, `32-…` by sub-agents, key lines re-checked.

- 2026-10-16: research (read-only). The 10× growth was traced to the uncached USD companion route (main 10-12) plus whole-window refetches. The rooms were ruled out (corrects RC23). The code map was written by a sub-agent. The USD-request count was cross-checked: Prometheus 274,303 1S USD requests against 276,196 S1 reads.

## 15. Re-check 2026-10-25 (MEASURED, prod `system.query_log`, read-only)

Shipped since §13 as part of the candle program, not as an issue 8 phase: fe#9326 (narrowed 1S USD re-ask, partly H6/2a) and fe#9327 (live edge never waits on USD). `complete_to` lag now ~3 s (one sample), vs 40-48 s when H5 was measured.

| Day | 1S SOL calls | 1S SOL TB | 1S USD calls | 1S USD TB | USD/SOL calls |
|---|---:|---:|---:|---:|---:|
| 10-16 (§13) | 397,463 | 1.080 | 217,627 | 1.479 | 0.55 |
| 10-22 | 255,057 | 0.386 | 68,928 | 0.296 | 0.27 |
| 10-23 | 301,771 | 0.613 | 96,995 | 0.439 | 0.32 |
| 10-24 | 186,033 | 0.389 | 25,672 | 0.101 | 0.14 |

- The USD/SOL ratio steps from 0.22-0.52 to 0.08-0.14 at 10-23 ~15:00Z (3 h buckets). INFERRED: the FE deploy of fe#9326/9327.
- 1S USD bytes per SOL call: 3.7 MB (10-16) to 0.54 MB (10-24), ~7x lower at equal traffic.
- Still open: phase 1 (USD ring), 2b, phase 3 seeds (the SOL 1S hash is still ~0.4 TB/day), phase 0 labels.
- New on the list: two 1H-from-1m reads (`4314881246932619730` SOL 63 MB/call, `14198015302267284060` USD 34 MB/call), ~4 K calls/day each, 0.39 TB/day together on 10-24.
