# Issue 11 · Trader analytics reads: re-aggregating what was already aggregated
**Linear:** [TRE-7416](https://linear.app/trenchersai/issue/TRE-7416) (related: TRE-7174 issue 9, TRE-6086 issue 3)

**Status:** REVISED 2026-10-20 ~13:30Z after reading how issues 1-5 were solved: **§14 (rollup first) supersedes §13's in-memory carries.** Phase 0 done (§13.1-13.4 still hold). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase. **Read §14 first.** Current image 8762a1ee6 (issue 7 flags only; no change to these reads).
**Owner:** Anand · **Opened:** 2026-10-20
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/11-traders/` (start at `00-INDEX.md`; code map in `30-code-references.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `a9494336b` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed:** every st-* deployment runs `a9494336b` (merged 10-20). The 10-18/10-19 numbers ran on earlier images. The 10-18 top-traders commits (TRE-7252) reached production only on 10-20 (code map), so phase 0 re-measures.

---

## 1. The problem in plain words

Four trader panels and jobs read **~1.9 TB a day (10-19; 3.2 TB on 10-18)**. Each one recomputes from raw data a result it computed minutes earlier and that has barely changed.

1. **Top Traders / Holders** (st-indexerd, `terminal/traders.rs`).
   - A cache miss runs a 7-day read.
   - A background "full refresh" then re-aggregates the token's **whole lifetime** from raw `pulse.trades` and overwrites the cache entry.
   - For the biggest tokens one refresh reads ~72 M rows (1.44 TB over 2 days, 16 tokens).
   - Every column is a sum, count, min or max, so the result could be carried forward by adding only the new trades.
2. **Trader funders.** Every `/top-traders` request reads the funders of the ~100 wallets on the page from `pulse.wallet_links`, with **no cache**: ~3,500 reads a day, 2.3 M rows each. A wallet's funder changes only when the insider graph re-walks that wallet.
3. **KOL day chunk** (st-api).
   - Every 10 minutes the KOL PnL sweep re-reads **today so far, from scratch**, for 109 KOL wallets: 144 identical statements a day, 9.4 M rows each.
   - `trader` is not in the sort key, so each pass reads today's whole partition.
   - Closed days are already sealed in Redis; only "today" is recomputed.
4. **Pro-trader list.** Every 6 hours, two scans:
   - a 28-day scan of raw trades (555 M rows), as a safety-net hydrate of a set that live trades already keep current;
   - a 28-day `trader_pnl_daily` classifier (127 M rows) that runs only as a hidden comparison.

---

## 2. Live metrics (MEASURED)

### 2.1 Trend, TB/day (`01-daily-trend.txt`)

| Shape | 10-14 | 10-15 | 10-16 | 10-17 | 10-18 | 10-19 |
|---|---:|---:|---:|---:|---:|---:|
| `top_traders` | 0.20 | 0.30 | 0.78 | 0.30 | **2.16** | 0.69 |
| `trader_funders` | 0.31 | 0.22 | 0.25 | 0.24 | 0.53 | 0.65 |
| `api_kol_day_chunk` | 0.29 | 0.27 | 0.29 | 0.27 | 0.26 | 0.31 |
| `pro_trader` | 0.22 | 0.32 | 0.46 | 0.22 | 0.28 | 0.28 |
| **Sum** | 1.02 | 1.11 | 1.78 | 1.03 | **3.23** | **1.93** |

Calls on 10-19: `top_traders` 1,711, `trader_funders` 3,692, `api_kol_day_chunk` 151 (+144 frontier probes), `pro_trader` 2,269. The rise since 10-17 follows traffic: `/holders` requests went 2,615 → 4,546 → 5,063 a day (code map, request counter). No code change on these paths reached production on 10-18.

### 2.2 Per statement, 10-18 + 10-19 (`02-cost-per-hash-1019.txt`)

| | Shape | Calls (2 d) | GB | Rows/call | Tokens / wallets | What |
|---|---|---:|---:|---:|---:|---|
| T1 | `top_traders` | 183 (173 on 10-18, 10 on 10-19) | 1,443 | 71.6 M | 16 tokens | lifetime refresh with NO floor (no create or rollup floor resolved) |
| T2 | `top_traders` | 2,203 | 737 | 1.7 M | 523 tokens | lifetime refresh, floored (`slot >= … AND block_time >= …`) |
| T3 | `top_traders` | 858 | 665 | 5.2 M | 558 tokens | 7-day serve on a cache miss |

(Corrected 2026-10-20 from the statement text, `evidence/11-traders/07-top-traders-hash-forms.txt`: T1 + T2 are both the background full refresh; T3 is the bounded serve.)
| F1 | `trader_funders` | 6,979 | 1,177 | 2.3 M | ~100 wallets/call | `wallet_links WHERE wallet IN (...)`, latest row per wallet |
| K1 | `api_kol_day_chunk` | 301 | 565 | 9.5 M | 109 KOL wallets | today's trades of the KOL wallets |
| P1 | `pro_trader` | 10 | 381 | 555 M | | `DISTINCT trader` over 28 days of trades with a router fee |
| P2 | `pro_trader` | 10 | 178 | 127 M | | 28-day `trader_pnl_daily` profitability classifier |

### 2.3 Identical repeats, 10-19 (`04-repeats.txt`, `05-kol-cadence.txt`)

- **K1:** 151 calls, only **2 distinct statements**.
  - Today's chunk (`block_time` in [10-19 00:00, 10-20 00:00)) ran 144 times, 00:00:38 → 23:56:10, 9.44 M rows each, 284 GB.
  - Yesterday's closing chunk ran 7 times between 00:00 and 01:00.
- **T2:** 1,196 calls, 316 distinct statements (3.8 per statement). **T3:** 1.44. **F1:** 1.08 (each request's wallet list differs).

### 2.4 Tables (`03-schemas.txt`)

| Table | Engine | Partition | Sort key | Rows | Size |
|---|---|---|---|---:|---:|
| `pulse.trades` | ReplacingMergeTree | `toYYYYMMDD(block_time)` | `slot, signature, event_index` (bloom filters on `mint`, `trader`) | 2.16 B | 366 GiB |
| `pulse.trader_pnl_daily` | AggregatingMergeTree | `toYYYYMM(day)` | `mint, trader, day` | 232 M | 16 GiB |
| `pulse.wallet_links` | ReplacingMergeTree | none | `wallet` | 4.6 M | 378 MiB |

---

## 3. How it works today (MEASURED; lines in `evidence/11-traders/30-code-references.md`)

- **Top traders** (`terminal/traders.rs`):
  - Two reads per mint. The 7-day read serves a cache miss (`TERMINAL_TRADER_AGG_WINDOW_DAYS` = 7, 8 s cap). The background `run_full_refresh` then re-aggregates the lifetime, floored at the lower of `creates_floor` and the `mint_daily` first trade (`CH_BOUND_RAW_READS=1`), with no upper bound.
  - Cache: per mint, 20 s TTL, single-flight. An expired full entry is served for up to 90 s while a refresh runs; at most 2 refreshes run at once.
  - Triggered by `/holders` and `/top-traders`, which share the cache. The frontend re-reads on every trade frame (≥ 5 s apart; a 30 s poll when the socket is down).
  - The rollup `pulse.trader_pnl_daily` is gated off for this read, because it has no token decimals. It also has a 90-day TTL, and `TRADER_PNL_BACKFILL=0`.
  - `trader_agg_serve_reads_total` counts only the serve reads (300-560 a day), not the full refreshes.
- **Trader funders:** runs on every `/top-traders` request, with no cache and a 5 s deadline. It reads `pulse.wallet_links` (ReplacingMergeTree(`first_seen`), `ORDER BY wallet`). About 100 scattered wallets touch ~one granule each per part, which explains the 2.3 M rows. Links change only when the insider graph re-walks a wallet; the indexer already warm-loads links in process.
- **KOL day chunk** (st-api):
  - The sweep runs every 600 s (default; not set in production) over 109 KOL wallets (`kol_wallets`) and a 30-day UTC window.
  - Closed days are sealed in Redis (`kols:pnl:v2:day:*`) once the day has ended plus 1 h and the ingest frontier has passed it: 8,232 hits, 296 stale, 2 misses in 24 h.
  - Today's chunk is re-scanned in full on every sweep, deduplicated with `LIMIT 1 BY slot, signature, event_index`.
- **Pro trader:**
  - P1 is the router-user hydrate, run at boot and every 6 h (hard-coded). It is a safety net: live trades already feed the set every 30 s, and the set is stored in `pulse.axiom_users`, which never expires.
  - P2 is the older profitable-wallet classifier (`PRO_TRADER_REFRESH_SECS=21600`). With the default rule `PRO_TRADER_ROUTER` on, it runs only as a hidden comparison.

---

## 4. What must stay exact (invariants)

1. A Top Traders row equals the aggregation over the token's stored canonical trades. That includes a trade stored late (gap heal, backfill) and the removal of a retracted trade (issue 3).
2. A KOL day total equals the day's stored trades of the KOL wallets.
3. A funder shown is the current `wallet_links` row for that wallet.
4. The pro-trader set keeps every wallet the rule admits.

---

## 5. Options, ranked

### 5.1 Phase 1: KOL "today" chunk added up incrementally (PROPOSED, st-api)

- Keep today's sums in the same Redis entry as the sealed days. Each sweep reads only the trades **ingested since the last sweep's frontier**, using the existing frontier probe, and adds them. Sums and counts are additive; the `LIMIT 1 BY` key prevents a trade being added twice.
- Keep one full recompute of today **every hour** (instead of every 10 min). It is the backstop for a trade removed after it was counted (retraction) and for a late trade whose ingest time fell before the frontier.
- **Exact** at each full pass. Between passes, a retraction can stay visible for up to an hour. Under issue 3's confirmed-only writes, a retraction of a stored trade is rare (U1).
- **Cost (ESTIMATE):** 144 × 9.4 M rows → 24 full passes + 120 small increments. **0.28 → ~0.05 TB/day.** Even "full recompute hourly, no increments" alone gives ~0.05 TB/day at 10-minute staleness → 60-minute freshness, which is a product question; the increment keeps 10-minute freshness.

### 5.2 Phase 2: cache funders per wallet, invalidated on write (PROPOSED, st-indexerd)

- Serve funders from a per-wallet cache. Invalidate an entry when the insider graph writes that wallet's `wallet_links` row (the writer is in the same process), or use the in-process links the indexer already warm-loads.
- **Exact** by invalidation (invariant 3).
- **Cost:** 3,500 reads/day → only cold wallets. **0.65 → ~0.05 TB/day** (ESTIMATE).

### 5.3 Phase 3: Top Traders carried forward instead of re-aggregated (PROPOSED, st-indexerd)

- Keep the lifetime result per mint with its ingest frontier. A refresh reads only the trades ingested after the frontier and merges them; every column is a sum, count, min or max.
- Keep a full lifetime refresh on a long interval (e.g. hourly per watched mint) as the backstop for retractions and late trades. Issue 3's retraction hook can invalidate a mint's entry directly.
- **Cost (ESTIMATE):** T1 + T2 + T3 ~1.4 TB/day on 10-18 traffic → ~0.2 TB/day.
- **Alternative (step 5 of the redesign):** give `pulse.trader_pnl_daily` token decimals and the missing columns. Closed days then come from the rollup and only today from raw. That needs a schema change and a backfill, so it is deferred.

### 5.4 Phase 4: pro-trader scans (PROPOSED)

- **P2:** stop it, or run it daily. It is a hidden comparison only (`PRO_TRADER_ROUTER` on), so nothing visible changes.
- **P1:** read only since the last hydrate's `block_time`. It is a safety net, and the set is durable in `pulse.axiom_users`.
- **Cost:** ~0.28 → ~0.05 TB/day (ESTIMATE).

### 5.5 Rejected

- **Lengthen the 20 s Top Traders TTL or the KOL sweep interval** without an increment: it changes freshness, which is a product choice, and the increment avoids it.
- **Drop the funders column:** user-facing.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Service | Depends on |
|---|---|---|---|
| 0 | Re-measure on `a9494336b` (TRE-7252 top-traders changes landed 10-20); count full refreshes (add a counter) | st-indexerd | nothing |
| 1 | KOL today chunk incremental + hourly full pass | st-api | U1 |
| 2 | Funders per-wallet cache, write-invalidated | st-indexerd | nothing |
| 3 | Top Traders carried forward + hourly full refresh + retraction invalidation | st-indexerd | phase 0, U1, U2 |
| 4 | P2 off or daily; P1 since-last-hydrate | st-indexerd | nothing |

---

## 7. Expected effect (ESTIMATE, 10-19 rates; 10-18 in brackets)

| | 10-19 (10-18) | After all phases |
|---|---:|---:|
| Top traders | 0.69 (2.16) | ~0.15 |
| Funders | 0.65 (0.53) | ~0.05 |
| KOL day chunk | 0.31 (0.26) | ~0.05 |
| Pro trader | 0.28 (0.28) | ~0.05 |
| **Total** | **1.93 (3.23) TB/day** | **~0.3 TB/day** |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **Q1.** The KOL sweep re-scans today's whole partition 144 times a day for an answer that only grows.
- **Q2.** Funders are read on every `/top-traders` request, with no cache.
- **Q3.** The Top Traders full refresh re-aggregates a token's whole lifetime each time. It is not counted by any metric.
- **Q4.** The P2 classifier scans 127 M rows every 6 h for a hidden comparison.
- **Q5.** (found 2026-10-20) A sealed KOL day never sees a trade stored after its seal (day end + 1 h): the code says so itself (`kol_leaderboard.rs:384-392`, "Residual"). MEASURED size: ~23 trade rows a day market-wide are stored more than 1 h late (§13.3); the KOL share is UNKNOWN and probably ~0. Fixed by §13.5's dirty-day marker.
- **Q6.** (found 2026-10-20) 375 of the 429 seven-day serves in 24 h were followed within 2 min by a lifetime read of the same size (179 GB/day read twice): for a token younger than the window, the serve and the refresh read the same rows (§13.2).
- **Q7.** (found 2026-10-20) `wallet_links` is 4.6 M rows in 11 parts; ~100 scattered wallets touch ~1 granule per part each, so one 100-wallet funder read reads half the table (2.3 M rows).

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | How often a stored trade is removed or changed after it was first counted (retraction, side-pool reclassification) | **SETTLED 2026-10-20 (§13.3): 0 in 7 days.** No delete or mutation on `pulse.trades`; 0 stored phantom rows; 0 duplicated or changed keys in samples. Late rows (additions) ~5-24 k a day |
| U2 | How often T1's lifetime refresh really runs per watched big token. The code map says the cycle is ~20 s; measured T1 calls were 173 on 10-18 but 10 on 10-19 | **SETTLED 2026-10-20 (§13.1): one per cache expiry while someone views the token**, p50 2 / p90 9 / max 60 per mint-hour (24 h); max 90 per mint-hour on 10-18. The count follows viewing, not a timer |
| U3 | Whether TRE-7252 (10-20) changed the Top Traders costs | **ANSWERED by code (§13.1): no.** TRE-7252 changed no SQL, TTL or refresh trigger. Live on `a9494336b` only since 09:28Z; re-check a full day on 10-21 |
| U4 | What the ~2,000 small `pro_trader` statements a day are (probably `axiom_users` reads and inserts) | **SETTLED 2026-10-20 (§13.4):** 2,249 `INSERT INTO pulse.axiom_users` a day (writer flush, ~3.7 rows each, 0.4 MB total). Not a cost |

---

## 10. Product decisions (genuine, for Anand)

None, if phases 1 and 3 keep today's freshness via increments. The only product question would come from choosing longer intervals instead of increments, and that is not recommended.

---

## 11. Rules for working on this issue

- Correctness first (C1). Increments are exact only with a full-pass backstop and retraction invalidation. Cached funders must be invalidated on write.
- Do not ask Anand to choose an implementation that code, metrics or production can answer.
- **Production is read-only:**
  - ClickHouse: `evidence/11-traders/chq.sh <file> < sql`, or `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`.
  - Every data-table read is bounded, with `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows.
  - Read `pulse.trades` only by `mint =` or a narrow `trader IN` plus a `block_time` range.
- Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to 19171, `evidence/11-traders/pq.sh`, filter `namespace="trenchers"`, stop the port-forward after.
- Redis is read-only too: count `kols:pnl:v2:day:*` keys, never print values with wallet balances.
- Never read or print secrets.
- Code: read-only at the deployed tag via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`, or `gh api …/contents?ref=` when the sha is not local. Never checkout, pull, fetch or modify that repo, and never `cd` into it inside a command that writes files. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-20 ~13:30Z: re-read issues 1-5; §14 rollup-first proposal supersedes §13.5-13.8 (evidence 23-26).

- 2026-10-20: research (read-only).
  - Per-statement costs and identical repeats measured; the KOL today chunk was found re-scanned 144 times a day.
  - The code map was written by a sub-agent (top traders, funders, KOL, pro trader). Its claims on the KOL cadence and the funders' missing cache match the measurements. Its claim of a ~20 s lifetime refresh does not match the measured T1 call counts and is left as U2.
- 2026-10-20 ~11:30Z: phase 0 (read-only) on `a9494336b`. Re-measured the last 24 h split by image; settled U1, U2, U4; T-labels corrected; probed the increment reads (~84-100 k rows each); exact phase designs written (§13). Q5-Q7 found. Nothing built.

---

## 13. Phase 0 re-measure, settled unknowns and exact phase designs (2026-10-20 ~11:30Z, read-only)

Images (MEASURED, `kubectl get rs`): st-indexerd and st-api ran `97913ebbf` from 10-19 10:15Z, `ff3b8dc23` from 10-20 06:04Z, `a9494336b` from 10-20 09:28Z. **So "the last full 24 h on the current image" does not exist yet: `a9494336b` had ~2 h.** The 24 h below (10-19 11:30Z → 10-20 11:30Z) is split by image. TRE-7252 (`95f09043b`, `fcb24aefd`, `0511eae44`) is in `a9494336b` only (`git merge-base --is-ancestor`).

### 13.1 Phase 0: the four shapes, last 24 h (MEASURED, `06-phase0-24h-by-image.txt`, `09-hourly-36h.txt`)

| Statement | Calls | GB | Rows/call | Distinct statements | Notes |
|---|---:|---:|---:|---:|---|
| T2 lifetime refresh, floored | 1,225 | 421 | 1.3-3.6 M | 268 | one per cache expiry while viewed |
| T1 lifetime refresh, no floor | 13 | 18 | 21-24 M | 12 | 172 calls / 1.43 TB on 10-18 |
| T3 7-day serve (cache miss) | 429 | 362 | 5.5-14.8 M | 292 | 375 of them duplicated by a same-size T2 (§13.2) |
| F1 funders | 3,919 | 697 | 2.4 M | 3,577 | 94.5 % of wallet lookups are repeats (`17-…`) |
| K1 KOL day chunk | 150 | 317 | 5.9-11.1 M | 4 | today's chunk re-read every 10 min |
| P1 router hydrate (28 d trades) | 5 | 191 | 555 M | 1 | boot + 6 h; 3 deploys in the window |
| P2 profitable classifier (shadow) | 5 | 92 | 131 M | 3 | |
| P axiom_users insert (U4) | 2,224 | ~0 | 4 | 1 | |
| **Total** | | **~2,100 GB** | | | 10-19: 1.93 TB, 10-18: 3.23 TB |

**What TRE-7252 moved: nothing in cost, by code.** The diff `ff3b8dc23..a9494336b` of `traders.rs` adds a stale fallback (`fetch_trader_aggregates_served`, l.1572), wire labels and the ranking; it changes no SQL, no TTL and no refresh trigger (MEASURED, `git diff`). The ~2 h on `a9494336b` start with the 09:28Z restart: the 09:00 hour read 119 GB of full refreshes from a cold cache (normal hours 0-35 GB), and P1 + P2 ran once each at boot. 10:00Z, the first warm hour, read 11 GB of full refreshes, inside the 10-19 range (INFERRED: no change). Re-check one full day on 10-21.

**U2 settled (`08-u2-full-refresh-per-mint-hour.txt`).** A watched token gets one lifetime refresh per 20 s cache expiry, but only when a request arrives after the expiry (`agg_cache_get_stale_full` l.750 → `maybe_spawn_full_refresh` l.804 → `spawn_full_refresh` l.1148). So the count follows viewing:

| Window | Refreshes | Mint-hours | Per mint-hour p50 / p90 / max |
|---|---:|---:|---|
| 24 h to 10-20 11:30Z (T1 + T2) | 1,238 | 321 | 2 / 9 / 60 |
| 10-18, T1 only | 172 | 8 | max 90 (one every 40 s) |

The 10-18 spike (1.43 TB) was 8 mint-hours of tokens with no floor being viewed continuously. One full pass per mint-hour would have read ~0.07 TB that day (ESTIMATE).

### 13.2 The 7-day serve duplicates the refresh (MEASURED, `19-…`, `20-…`)

- 375 of 429 seven-day serves were followed within 2 min by a lifetime read of at most 1.2× the rows: the token is younger than 7 days, so both read the same rows. 179 GB/day read twice.
- 123 serves (156 GB) came within 1 h of a previous read of the same token: a kept state could have answered them.
- Only 38 serves (120 GB) are a first open of an older token with no read in the last hour.

### 13.3 U1 settled: stored trades are not removed or changed after counting (MEASURED, `10-…`, `12-…`, `13-…`, `14-…`)

| Check | 24 h | 7 d |
|---|---:|---:|
| `DELETE` / `ALTER` / mutation on `pulse.trades` (query_log, `system.mutations` 30 d) | 0 | 0 |
| Stored rows in skipped slots (`phantom_skipped_slot_rows_total`; the audit ran 258 windows, 161 skipped slots) | 0 | 0 |
| Rows deleted by phantom repair (`phantom_repair_rows_deleted_total`) | 0 | 0 |
| Gate-dropped abandoned rows (`confirmed_gate_rows_total{outcome="dropped_abandoned"}`), never stored | 9,947 | |
| Live retraction (`live_retract_fills_total`), RAM only | 5,005 fills, 21 slots | 27,475 |
| Duplicate or changed keys, slot sample 10-19 12:00 (489,703 keys) and latest 36 min (202,404 keys), and two hot mints | 0 | |
| Rows stored > 30 s after block time (freshness histogram: gap heal 5,414, catch-up 14, live ~3,870) | ~9,300 | ~210,000 |
| Rows stored > 1 h late | ~23 | |

So the only way a counted total goes wrong is a **late addition**, and every late row carries a fresh `ingest_time` (column `ingest_time DateTime64(3) MATERIALIZED now64(3)`, `11-trades-columns.txt`). The writer drops a second copy of a key before insert ("duplicate trade replacement keys in a batch", `persistence/clickhouse.rs` ~l.21228), which is why no duplicates exist. Issue 3's live retraction never touches a ClickHouse-built total: the gate keeps the fill out of `pulse.trades`. `/top-traders` serves the ClickHouse aggregate only, with no RAM overlay (`http_server.rs:7342`; `ram_top_traders` serves `/snapshot` and `/open` only). For the KOL wallets and the watched mints this is the same answer: 0 removals; additions only.

Every trade insert in 3 days came from st-indexerd's `trades_insert` writer lane (MEASURED, `13-…`); the other INSERTs touching `pulse.trades` only read it. Trade inserts take p99 1.06 s, max 6.4 s (24 h).

### 13.4 U4 settled (MEASURED, `15-u4-pro-trader-small.txt`, `18-prom-pro-trader.txt`)

- The ~2,000 small statements are `INSERT INTO pulse.axiom_users(wallet, source)` from the router lane's flush (2,249 a day, 8,254 rows, 0.4 MB). Plus ~10 `axiom_users` reads a day (~130 MB each).
- P1 is not idle: its 28-day window read admitted 36 wallets in 7 days (2 in 24 h) that the live feed never saw. The live feed `note_axiom_trader` is called only on the live path (`bin/st-indexerd.rs:478`), so router trades written by gap heal or catch-up reach the set only through P1.
- Nothing outside the indexer reads `st_indexer_pro_compare_*` (repo grep: only `daemon_metrics.rs`, `pro_trader_reconciler.rs`, `docs/architecture/st-indexerd.md`). The router rule shipped 09-23 (`9a01a6106`); the profitable lane is "kept for one release" (l.1038).

### 13.5 The exact changes (PROPOSED, nothing built)

**One frontier for every increment: `ingest_time`, pruned by `slot`.**

- An increment reads rows with `ingest_time > F_prev AND ingest_time <= F_new`, where `F_new = now64(3) - 30 s` on the ClickHouse clock. Consecutive windows are disjoint, so each stored row is counted exactly once. 30 s is 4.7× the longest trade insert measured (6.4 s).
- A full pass reads `ingest_time <= F` and sets the frontier to that same `F`, so the first increment after it starts exactly where it ended.
- For pruning only, the increment also has `slot > S_prev - 600`, where `S_prev` is the newest slot counted. `slot` leads the sort key, so the read touches only the newest granules. **Measured cost of one increment:** a hot token 84,451 rows / 13.7 MB / 75 ms; the 109 KOL wallets 99,996 rows / 24 MB / 55 ms (`21-increment-cost-probe.txt`). Today's reads cost 0.35 GB (refresh) and ~2.1 GB (KOL) per call.
- **Late rows** (slot older than `S_prev - 600`, i.e. gap heal and catch-up) are caught by a hook, not by the slot range. In the trade writer's post-commit loop (`persistence/clickhouse.rs` ~l.21246, which already iterates the committed rows with their `r.lane`), every row whose lane is not Live/PoolPoll calls one function, `trade_late_commit::note(&rows)`. It fans out to the three consumers below. This is in-process, after the commit, so the row is visible when the consumer re-reads.
- **Duplicate guard.** Each increment also counts keys in its window that already have an older copy (`ingest_time <= F_prev`, same slots). Measured 0; if it ever happens (for example an issue 10 log replay of an already-committed batch), the consumer does a full pass instead of adding.
- **Retraction.** The only path that removes stored trades is `consistency_jobs/phantom_repair.rs::repair_window` (l.1589, `ST_PHANTOM_REPAIR` default on, 0 deletes in 7 d). After its delete it calls the same fan-out with the deleted rows' (mint, trader, day). Issue 3's hourly correction (I3-T01, not built) must call it too (recorded in §13.7).
- **Backstop.** A periodic full pass that also compares itself with the carried total and counts the outcome (`…_carry_check_total{result=equal|differ}`). A `differ` is a bug signal, and the full pass's answer replaces the carried one.

**Phase 1: KOL today chunk (st-api, `providers/kol_leaderboard.rs`).**
- `DayChunk` (~l.355) gains `frontier_ingest_ms`, `frontier_slot`, `full_at`. The rows stay the same four integer sums per (trader, mint), so adding is exact.
- `fetch_ingest_frontier` (l.661): the `system.parts` probe also returns `now64(3)`.
- `sweep` (l.742), for today and for yesterday while unsealed: if the cached chunk has a frontier, the same fingerprint, a full pass less than 1 h old and no dirty marker, it runs `build_day_chunk_increment_sql` and adds the rows. That is `build_day_chunk_sql` (l.314) plus the ingest and slot bounds and the duplicate count. Otherwise it runs the full chunk, now with `ingest_time <= F`.
- Seal (`may_seal`, l.396) always runs one final full pass, as today.
- Full-pass interval: 1 h for today. The sweep stays at 10 min (freshness unchanged).
- Late rows and retractions: the indexer fan-out sets Redis `kols:pnl:v2:dirty:{YYYYMMDD}` when a row's trader is in the KOL roster. The indexer already holds the roster: `holder_ledger.rs:3213`, refreshed every 300 s. The sweep `GETDEL`s the marker before deciding and does a full pass of that day, **including a sealed day**. This also closes Q5.
- Exact because: sums only, and a disjoint ingest window. A late or retracted row forces a full pass of its day within one sweep, and the hourly full pass catches anything not hooked.

**Phase 2: funders cache (st-indexerd, `terminal/traders.rs`).**
- New per-wallet cache `funder_cache: DashMap<wallet, Option<FunderRow>>`. A negative entry (no row, or `funder = ''`) is cached too. Same answer shape as `build_funders_sql` (l.1764): the latest row per wallet.
- `fetch_funders` (l.1819) serves hits and reads only the missing wallets with the same SQL, then fills the cache.
- Invalidation, both in-process because the only writer of `wallet_links` is this process (MEASURED, `16-…`: every insert in 7 d is `persist_insert`, one address):
  1. evict in `insider_graph.rs::maybe_persist_link` (l.1096) when the row is handed to the writer;
  2. evict again after the writer commits the `wallet_links` batch (`persistence/clickhouse.rs` ~l.24422). A read that slipped in between and cached the old row is then corrected.
  - A dropped write evicts too, so the cache always equals the table.
- Restart: the cache starts empty (the boot warm-load holds funders only, not the funding columns).
- Exact because: an entry exists only between two writes of that wallet, and every write evicts it after the commit. No TTL is needed for correctness. A size cap (e.g. 200 k wallets, LRU) bounds memory: 19,545 distinct wallets/day, a few MB.

**Phase 3: Top Traders carried forward (st-indexerd, `terminal/traders.rs`).**
- `CachedAgg` (l.698) gains a `Carry`: per trader integer sums of `buy/sell lamports` and of `buy/sell token_amount_raw` per effective decimals (the expression is row-local, `terminal/mod.rs:29`), buy/sell counts, min and max block time, plus `frontier_ingest_ms`, `frontier_slot`, `full_at`, `dirty`. `TraderAgg` rows are derived from it. Integer sums make the carried total and the full pass bit-equal, so the check in the backstop is exact. Today's float sums depend on summation order.
- `run_full_refresh` (l.1230) returns the state with `ingest_time <= F`. The existing floor logic stays as it is (no new bound).
- New `run_increment` reads the window (≤ 100 k rows measured) and merges: add the sums and counts, min/max the times. `spawn_full_refresh` (l.1148) chooses an increment when there is a carry, `full_at` is under 1 h old and `dirty` is unset; otherwise a full pass. **The trigger and the 20 s TTL do not change**, so freshness is unchanged.
- A miss with a carry under 1 h old does a synchronous increment instead of the 7-day serve (`fetch_trader_aggregates_scoped_with` ~l.1505). A cold token whose floor is within 7 days runs the floored lifetime read once as the serve, instead of 7-day then lifetime (Q6). Only a cold old token keeps the 7-day serve.
- Retention: a carry is kept up to 1 h after its last view, under the existing 512-mint cap.
- Late rows and retractions: the fan-out sets `dirty` on that mint's entry; the next serve does a full pass.
- Backstop: a full pass at most once an hour per viewed token, with the carry check.
- Also adds the missing counter: `trader_agg_refresh_total{kind=full|increment|dirty_full, outcome}` (closes the Q3 blind spot).
- Exact because: lifetime = full pass at `F` + disjoint ingest windows after it. Late rows force a full pass; the duplicate guard forces a full pass; any miss is caught within 1 h and counted.

**Phase 4: pro-trader (st-indexerd, `pro_trader_reconciler.rs`).**
- P2: spawn `spawn_profitable_lane` (l.970, called l.916) only when the active rule is `Profitable` (`PRO_TRADER_ROUTER=0`). Under the default, nothing shown changes; `st_indexer_pro_compare_*` stops (nothing reads it).
- P1: the fan-out calls `note_axiom_trader` for late rows with `router_fee_gross_lamports > 0`. Late router trades then enter the set within seconds instead of ≤ 6 h. The 28-day window read becomes the backstop: daily instead of every 6 h (`ROUTER_REHYDRATE` l.1187).
- Boot: the durable read as today, plus a window read from `max(axiom_users.first_seen) - 1 day`, not 28 days. That covers notes lost between the last flush and the crash. The table's `first_seen DEFAULT now()` marks the last flush.
- Exact because: every path that stores a router trade now notes it (live path at l.478, late path via the hook); membership never expires; the daily full window still re-admits anything missed.

### 13.6 Expected effect (ESTIMATE on the measured 24 h; increments from the probes)

| Phase | Now (24 h) | After | Saved/day | How |
|---|---:|---:|---:|---|
| 2 Funders | 0.70 TB | ~0.04-0.07 | ~0.65 | 5.5 % of lookups miss; plus restarts |
| 3 Top Traders | 0.80 | ~0.28 | ~0.52 | full ≤ 1/mint-hour 0.13; old cold 7-day serves 0.12; ~1,400 increments ~0.03 |
| 1 KOL | 0.32 | ~0.06 | ~0.26 | 24 hourly passes + seal ~0.05; 120 increments ~3 GB |
| 4 Pro trader | 0.28 | ~0.04 | ~0.24 | one 28-day pass/day 0.04; P2 0 |
| **Total** | **2.10** | **~0.42-0.45** | **~1.65** | |

A 10-18-like day (watched tokens with no floor): T1 drops from 1.43 TB to ~0.07 TB (§13.1).

### 13.7 Open risks, and what settles each

| # | Risk or unknown | Settled by |
|---|---|---|
| K1 | Memory in st-indexerd (carries kept 1 h, funders cache) | carry and cache byte gauges in the PR; `container_memory_working_set_bytes` for 24 h after deploy |
| K2 | A restart loses all in-process state: a cold burst after each deploy (119 GB in the 09:28Z hour) | unchanged from today; the hour-after-deploy GB in `09-hourly-36h` form; persisting carries is a later option |
| K3 | An issue 10 log replay re-inserts a committed batch with a new `ingest_time` | the duplicate guard forces a full pass; after-number: guard count (0 expected) and `carry_check{differ}` = 0 |
| K4 | A writer outside the hooked lanes (manual INSERT, a new job) | none in 3 days (MEASURED); the hourly pass catches it within 1 h and counts `differ` |
| K5 | Issue 3's hourly correction (I3-T01, not built) would delete rows without calling the fan-out | note in that issue's build; until then `phantom_repair` is the only delete path and is hooked |
| K6 | The KOL roster in the indexer lags st-api's by up to 300 s, so a dirty marker for a just-added wallet is missed | the registry fingerprint already forces a full pass of every day when the roster changes |
| K7 | Q6 single-read path: a token with a wrong floor | same floor function and fallbacks as today's refresh; after-number: `full_same_size` duplicates → 0 |

### 13.8 Recommendation and cost of delay

**Do phase 2 (funders) first.**
- It is the biggest single saving, ~0.65 TB/day: one-third of the issue.
- It is the smallest change: one module, one writer, two eviction points, no frontier.
- Its correctness argument needs no backstop.

Then:
1. Phase 3 (~0.52 TB/day; it also caps 10-18-type days), with the shared late-row fan-out.
2. Phase 1 (~0.26).
3. Phase 4 (~0.24). Its P2 half is a few lines and can ride with phase 2 if Anand prefers.

Each day without any phase costs ~1.65 TB of reads. Without phase 2 alone it is ~0.65 TB.

---

## 14. Revised proposal 2026-10-20: rollup first, the issue 1-5 way (PROPOSED, read-only)

Anand asked to re-read how issues 1-5 were solved and improve §13 with that approach.

### 14.1 What issues 1-5 did, and what §13 did differently

| Issue | Pattern |
|---|---|
| 1 | Durable per-(token, day) sums in `mint_daily`, folded by the view at insert. A once-a-day full-cell reconciliation (one pass per day partition, ~4.5 GiB) proves every cell. No lifetime re-checks |
| 2 | Missing values added as **new summed columns of the existing rollup**, backfilled once. No new table |
| 3 | Gate at insert, so every derived view is right by construction. One repair path rebuilds derived cells, `trader_pnl_daily` included |
| 4 | Anand's direction (13): "use the daily rollup the way issue 1 does, instead of building in-memory maps that need ClickHouse fallbacks anyway". Then fix the rollup's layout (R5: flat, granularity 1024, ~65x fewer rows per read) |
| 5 | Trust stored state; reuse existing tables and hooks; no new table |

§13 built in-process carries with frontiers, late-row hooks, Redis dirty markers and hourly backstops. That is the pattern issue 4 was told to drop. The rollup it should use **already exists**: `pulse.trader_pnl_daily` (mint, trader, day), folded by `trader_pnl_daily_mv` at insert (MEASURED, `23-rollup-first-schema.txt`).

### 14.2 New measurements (MEASURED)

- **Rollup read for one token, whole history** (`24-rollup-read-probes.txt`), five hottest Top Traders tokens: 127k-190k rows, **7-16 MiB, 15-125 ms**. The raw reads of the same tokens cost 2.6-34 M rows (up to 220 GB/day for one token). One token (CRWCz…) has 1,644 cells for the day but its raw read scans 21 M rows: the cost is the slot-first layout, not the data.
- **Rollup equals raw**: per trader, every summed column, day 10-19, for two tokens: 386 and 929 traders, **0 differ**, trades 1,478 = 1,478 and 2,746 = 2,746.
- **Repair paths exist**: `phantom_repair` rebuilds `trader_pnl_daily` cells on retraction (`consistency_jobs/phantom_repair.rs:42`); `fold_proof` reports unproven folds (`fold_proof.rs:704`); `bin/fold_settle` has a complete per-day, per-trader checker over every summed column (`bin/fold_settle.rs:87`) and a fenced rewrite. All rewrites take the deployed view body, so new columns follow (`quote_scale_repair::bounded_view_body`).
- **Why the rollup is gated off today, and the size of each gap:**
  - **Decimals** (`traders.rs:326-345`): the rollup sums raw tokens and divides by 1e6. In 6 h of 10-20, **0 of 24,857** tokens mix effective decimals and 12 rows are unknown; in 6 h of 08-20, **834 of 28,425** mix and 74 % of rows have unknown decimals (`25-decimals-mix.txt`). Max decimals 12. So the sum must be normalised per row at insert.
  - **History**: the view starts 2026-08-08, the backfill never ran (`TRADER_PNL_BACKFILL=0`), TTL 90 days. Raw before 08-08: 751 M rows, 120 GiB, 442 days from 2024-08-20. In 24 h only 5 tokens (8 reads, 0.01 TB) had trades before 08-08 (`26-rollup-history-coverage.txt`). Rule 11 still requires them.
  - **Layout**: month partitions, granularity 8192, 24 parts.
- **KOL**: the rollup is sorted by mint, so a `trader IN (109)` read would scan the month. It needs a trader-ordered copy.

### 14.3 The design (PROPOSED)

**R-A. Rebuild `pulse.trader_pnl_daily` once, the R5 way** (copy, verify, `EXCHANGE TABLES`, old kept as `_prev`):
- Flat, granularity 1024, **no TTL**, same `ORDER BY (mint, trader, day)`.
- Full history from 2024-08-20, built from raw with the canonical `LIMIT 1 BY signature, event_index`. This also clears the 10-16 damage (880 tokens short 10,928 trades).
- Two new summed columns in the view: `buy_tokens_e18` / `sell_tokens_e18` (UInt128, `token_amount_raw * 10^(18 - effective decimals)`, exact integers), and `router_trades` (count of rows with `router_fee_gross_lamports > 0`).
- A projection ordered by `(trader, day, mint)` for KOL reads, if the rehearsal passes (U-R1).
- One-time cost (ESTIMATE): one pass over `pulse.trades`'s needed columns, ~0.2-0.3 TB, spread day by day.

**R-B. A daily check that cannot miss a cell** (issue 1's model): schedule `fold_settle`'s per-day nominate SQL beside `counters_reconcile`, and send each mismatch to the existing fenced rewrite. Between checks, a fold that `fold_proof` cannot prove marks that token distrusted, and Top Traders reads raw for it until it is settled. This is the per-token distrust that issue 4 built for the zero guard.

**R-C. Top Traders reads the rollup.**
- `rollup_read_admissible` becomes true once R-A is verified. Lifetime per token is one rollup read; tokens are divided by `1e18`.
- The 7-day serve is dropped: a miss gets the lifetime answer at once. That fixes Q6.
- The trigger and the 20 s TTL stay. There is no carried state, no frontier and no late-row hook.

**R-D. KOL reads the rollup** (st-api): each sweep reads today's cells and every unsealed or recent day for the 109 wallets from the projection. A late trade on a sealed day is seen on the next sweep, which fixes Q5. If the projection fails rehearsal, KOL keeps §13.5 phase 1.

**R-E. Funders: fix the layout before adding a cache** (rule 11).
- `pulse.wallet_links` (378 MiB, 11 parts, granularity 8192) gets the R5 treatment: one merged part, granularity 256.
- 100 wallets then touch at most ~100 granules, about 25k rows instead of 2.4 M.
- Every read still hits the table, so invariant 3 needs no invalidation. The §13 cache stays optional and unneeded.

**R-F. Pro trader**: turn P2 off (shadow only). P1 reads `DISTINCT trader WHERE router_trades > 0` over 28 days of the rollup, daily, instead of 28 days of raw. No late-row hook is needed.

**Why each stays exact:** the view folds every insert from every lane (live, gap heal, backfill, issue 10 replay). Late rows are therefore counted by construction. A retraction is rebuilt by `phantom_repair`. A duplicate re-insert with the same block is a no-op (`non_replicated_deduplication_window = 1000`; issue 10 E3 proved this exactly once for this table). Anything else is caught by the daily full check, and by `fold_proof` with distrust in between.

### 14.4 Expected effect (ESTIMATE)

| Read | Now TB/day | §13 | §14 |
|---|---:|---:|---:|
| Top Traders | 0.80 | 0.28 | ~0.002-0.02 (1,700 reads x 1-10 MiB) |
| Daily check | 0 | 0 | ~0.01 |
| Funders | 0.70 | 0.04-0.07 | ~0.01 (3,919 x ~2 MB) |
| KOL | 0.32 | 0.06 | ~0 (projection); 0.06 without |
| Pro trader | 0.28 | 0.04 | ~0.01 |
| **Total** | **2.10** | **~0.45** | **~0.03-0.1** |

One-time: ~0.2-0.3 TB for the rebuild. Storage: rollup ~25 GiB with full history, plus ~25 GiB for the projection (ESTIMATE from 232 M cells = 16 GiB).

### 14.5 Risks and unknowns, and the read that settles each

| ID | Unknown | Settles it |
|---|---|---|
| U-R1 | A projection on an AggregatingMergeTree in 24.8.14 (`deduplicate_merge_projection_mode`, sums correct after merges) | rehearsal on a scratch 24.8 server with a copy of the table, as R5 was done |
| U-R2 | Rebuild and verify time for 14 months; disk free on prod | `system.disks` read + rehearsal timing |
| U-R3 | Every rewrite path (phantom_repair, fold_settle, quote repairs, backfill) keeps the new columns | they read the deployed view body (MEASURED); a test per path in the PR |
| U-R4 | Daily check cost on a full prod day | first scheduled run, `query_log` |
| U-R5 | wallet_links granularity 256 cost per call | rehearsal replay of 1,000 sampled funders statements, as R5 did |

§13's K1, K2, K4, K5 and K6 go away (no in-process state, no hooks). K3 is covered by the dedup window and the daily check.

### 14.6 Order (PROPOSED)

1. **R-E funders re-layout** and **P2 off**: small, independent, ~0.7 TB/day.
2. **R-A rebuild + R-B daily check**, rehearsed first. Then **R-C**, **R-F** and **R-D** read the rollup, each behind its own flag.

Cost of delay: ~2.0 TB/day once both steps ship; ~0.7 TB/day of that is step 1.

### 14.7 Build log (Anand 2026-10-20: "lets start building this very safely")

**Step 1 is split into two PRs**, one change each, default off, each built in its own clone:
- **1a, P2 off** (branch `feat/pro-trader-p2-off`, clone `st-wt-traders-p2off`): spawn the profitable lane only under its own rule. Today it always runs (`pro_trader_reconciler.rs:916` on dev), only to fill a shadow set nobody reads.
- **1b, `wallet_links` re-layout** (branch `feat/wallet-links-relayout`, clone `st-wt-traders-wlrelayout`): granularity 8192 → 256, the R5 method, flag `CH_WALLET_LINKS_RELAYOUT` = 0 in the manifests.

**Rehearsal for 1b** (MEASURED, local 24.8.14.39, prod copy, 1,000 sampled prod funders statements, `27-funders-relayout-rehearsal.txt`):
- Answers are identical on every layout: 1,000 queries, 73,015 rows, compared by hash.
- Prod-shaped parts at 8192 read 2.79 M rows / 200 MB per call. Prod itself reads 2.40 M / 180 MB, so the model reproduces prod.
- At 256 with prod-shaped parts: 186 k rows / 11.3 MB (15x less). In one part, right after the switch: 24.8 k / 2.1 MB (97x less).
- ESTIMATE: funders 0.60-0.70 → 0.01-0.04 TB/day. The insider graph's reads of this table (19,935/day, 64 GB) also drop.
- `wallet_links` has no dependent views. Its only writer is the indexer, and it is in issue 10's replay list (`ch_wal.rs:257`). The builder must order the switch against the replay.

**U-R1 settled: no projection** (MEASURED, `28-step2-rehearsal-and-disk.txt`):
- On an AggregatingMergeTree, 24.8 accepts a projection only with `deduplicate_merge_projection_mode = 'rebuild'`. Its sums then stay exact through merges.
- But a lightweight `DELETE` is refused on a table with projections ("DELETE query is not supported ... as it has projections"). `fold_settle` and `phantom_repair` repair this rollup with exactly that statement.
- So R-D falls back to §13.5 phase 1 (the KOL frontier increment), built as its own later phase.

**Disk** (MEASURED): prod `default` has 61.33 GiB free of 503.65 GiB (176.6 GiB on 10-12). The step 2 rebuild (~25 GiB new, with the old 16 GiB kept until verified) needs a hard free-space pre-check and an abort threshold.

**1a result** (MEASURED, PR st#3701 → dev, head `966c40ed3`, not merged):
- `profitable_lane_runs(rule, shadow_compare)`: P2 starts only under `PRO_TRADER_ROUTER=0` (it feeds the card there) or with opt-in `PRO_TRADER_SHADOW_COMPARE=1`. No manifest change; off is the intended state. Rollback is the flag.
- With P2 off, the comparison set stays empty. The compare code stores zeros, with no error metric. `st_indexer_pro_compare_*` and `st_indexer_pro_wallets{rule="profitable"}` read 0 from then on.
- Greptile 5/5, no inline findings. Task CI run 39447092233: fmt and clippy green, the new test passes. Two tests in files this PR does not touch fail (`counters_reconcile::...should_read_watermarks_records_and_cost_from_metadata`, `tracker_strict::...legacy_token_cards_with_labels`, "7.5" vs "7.50"). The same two also fail on an unrelated branch's run (39446963554), so they are INFERRED to already fail on dev.
- Post-merge: `scripts/ci/task-ci.sh clean traders-p2off`.

**1b result** (MEASURED, PR st#3710 → dev, head `058d8047c`, not merged):
- New module `wallet_links_relayout.rs` (27 tests), with the same nine steps as R5. R5's code had been removed from dev, so it was rebuilt rather than reused. Schema-pass hook plus `ClickHouseError::WalletLinksRelayoutUnfinished`. `CH_WALLET_LINKS_RELAYOUT: "0"` in both manifests. Prometheus and Loki rules, plus a runbook in `st-indexerd.md`.
- Order: the schema pass runs before `ch_wal::init` and `adopt_orphans_at_boot`, so a replayed row lands in whichever table is live after the switch (pinned by a test). The hook runs after the 0096 DDL. Verify forces Execute when there is work, so `CH_SCHEMA_FINGERPRINT_SKIP` cannot skip the switch (st#3254, pinned by a test).
- Rehearsal A-H on the prod copy (`28-wallet-links-relayout-rehearsal.txt`): switch under a 20 ms writer, crash at each step, revert, and the `mixed_part` / `late_mutation` refusals. All passed after one fix: the copy gets a dedup window of 1000, because a crash between the late copy and its done mark otherwise copied late rows twice.
- Read sizes match evidence 27. The builder's `rh_today` (781 k) is a freshly loaded, merged copy, not prod-shaped. Its 9-part copy at 256 reads 218 k rows / 13 MB (27 had 186 k / 11.3 MB). One part at 256 reads 24.8 k / 2.1 MB in both.
- Task CI run 39453867393: 20,572 / 20,574 pass. The same 2 tests also fail on origin/dev `dad0fb521`, fixed by open PR st#3709. promtool passes all 68 files.
- The hosted Greptile review was pending at 17:12Z (local re-review 5/5 after 2 P1 fixes). The `kubectl diff` gate is red on 14 drifted manifests, 12 of them outside this PR (the cluster is behind dev). INFERRED not caused by this PR, beyond the unapplied flag line.
- Open: prod copy time against the 300 s pass budget (INFERRED fine; 3-13 s locally for 4.58 M rows). The two-ClickHouse-restarts case was not rehearsed. `mixed_part` / `late_mutation` are settled by hand, per the runbook.

**2026-10-21, flag on** (Anand: "lets switch on both on production and staging", then "into current pr"): commit `b0fca0ed3` on st#3710 sets `CH_WALLET_LINKS_RELAYOUT: "1"` in both manifests, and the PR body is updated. Staging switches on the dev deploy after the merge, and prod on promotion to main. P2 off (st#3701) needs no flag. Both PR branches were updated with dev (after st#3709) to rerun CI. Neither PR is merged; prod image `3c7d1aff8` has neither change.

**2026-10-21 step 1 LIVE** (MEASURED, `31-step1-live-check.txt`):
- st#3701 and st#3710 merged to dev 10:02Z. Prod image `98d9c5dac` (main #3780, 14:08Z) and staging image `85f7b726c` contain both.
- Re-layout ran at 14:25:47Z in prod: 13 parts copied, 4,650,042 rows equal row for row, 3.9 s total. The old table is kept as `pulse.wallet_links_prev_g8192`. Staging ran at 12:32Z (865,205 rows, 0.6 s).
- P2 does not start in either environment (log line).
- Funders read: 2.26 M → 101 k rows and 166 → 6.9 MB per call (22x). Below the one-part ideal (25 k): new small parts have landed since the switch. ESTIMATE: funders ~0.55 TB/day → ~0.02 TB/day.

**2026-10-21 step 2 started** (Anand: "meanwhile can we complete other things of this issue"):
- 2a: R-A rebuild + R-B daily check. Branch `feat/trader-pnl-daily-rebuild`, clone `st-wt-traders-rollup`. Flag "1" staging, "0" prod; the prod flip is a later PR, after the staging run is verified.
- 2c: R-D KOL frontier increment with a full-pass backstop. Branch `feat/kol-day-increment`, clone `st-wt-traders-kol`. Flag on in staging, off in prod; shadow compare first.
- 2b: R-C Top Traders + R-F pro P1 read the rollup. Starts after 2a.
- Rehearsal moved from the scratch server to staging: the local machine has ~1 GB of memory free.
- Disk (MEASURED): prod `default` 56.26 GiB free, down from 61.33 on 10-20 (~5 GiB/day, not from this work). 2a gets a hard pre-check and pauses below its threshold.

**2026-10-22 step 2a PR st#3800 → dev** (R-A rebuild + R-B daily check; branch `feat/trader-pnl-daily-rebuild`, clone `st-wt-traders-rollup`, not merged):
- `trader_pnl_rebuild.rs` (`CH_TRADER_PNL_REBUILD`): exact boundary `B`, a day-by-day canonical backfill, per-(mint, day) fingerprint verification, then the switch under the PnL rewrite claim. The old table is kept as `trader_pnl_daily_prev`. Forward only.
- `trader_pnl_check.rs` (`CH_TRADER_PNL_CHECK`): every sealed day of the last 7, plus any day whose partition changed, is compared cell by cell and fenced-rewritten.
- Staging flags `"1"` (staging disk 179.9 GiB free); prod flags `"0"`. **Prod disk blocks the prod build:** estimate ~34 GiB + 25 GiB margin = 59 GiB, but only 56.6 GiB is free (MEASURED 10-21).
- Greptile local 5/5 on `35aeeebb5`. Task CI run 39654284165: fmt and clippy green, 21,053 / 21,060 pass. The 7 failures are in files the PR does not touch (st-api fixtures after `landing_tip_lamports`, st-sniper, and terminal marks/room_bars), INFERRED from dev.
- Not done: the local scratch rehearsal (the machine has 15 GB with ~1 GB available, and the server was reaped twice). Staging's run is the rehearsal.

**2c PR st#3803** (KOL day increment, `KOL_DAY_INCREMENT`: staging "1", prod "0"):
- Per sweep (MEASURED 10-21): 10.5 M rows / 1.98 GiB today → 220 k rows / 42 MiB increment, plus small newest-slot and part_log reads.
- ESTIMATE 294 → ~45-55 GiB/day with hourly full checks.
- Late and removed rows: st-indexerd marks late, unchecked and WAL-replayed days, and st-api marks days from system.part_log. A marked day is re-read in full, which fixes Q5.
- Hosted Greptile found 2 P1s (overlapping sweeps), fixed in `3f84013a8`. The push is pending: the builder's push was killed by low memory, and I am retrying.
- Unrelated test failures, INFERRED to come from dev: st-api bots/arena/MCP fixtures, st-sniper bot_engine, st-indexer marks/room_bars.

**2a hosted review round 1** (st#3800, head `479d42bdb`): hosted Greptile 3/5 → 5/5.
- Fixed: the stranded switch after ADD COLUMN (finish it, refuse abandon); every cell check and rewrite bounded by `settle::PNL_BOUNDED_OPTIONS` (2 GB, 2 threads, spill at 0.5 GB); a fourth new column `trade_time_sum`, so per-trader time errors fail the fingerprint (+40 % size).
- Gate blocked only by open threads, which Anand resolves.
- 7 task-CI failures outside the PR. INFERRED from dev: they fail identically on 3 unrelated branches.
