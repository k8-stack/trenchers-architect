# Issue 8 · 1-second chart reads: every USD chart request is a fresh 25-minute ClickHouse read
**Linear:** [TRE-7113](https://linear.app/trenchersai/issue/TRE-7113) (related: TRE-7079 issue 7, TRE-6086 issue 3)

**Status:** RESEARCH DONE 2026-10-16 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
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

## 12. History

- 2026-10-16: research (read-only). The 10× growth was traced to the uncached USD companion route (main 10-12) plus whole-window refetches. The rooms were ruled out (corrects RC23). The code map was written by a sub-agent. The USD-request count was cross-checked: Prometheus 274,303 1S USD requests against 276,196 S1 reads.
