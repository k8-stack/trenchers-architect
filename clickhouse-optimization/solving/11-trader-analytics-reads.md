# Issue 11 · Trader analytics reads: re-aggregating what was already aggregated
**Linear:** [TRE-7416](https://linear.app/trenchersai/issue/TRE-7416) (related: TRE-7174 issue 9, TRE-6086 issue 3)

**Status:** RESEARCH DONE 2026-10-20 (read-only). Nothing built, nothing changed in production. Discussion mode: no code, PRs or infrastructure changes until Anand says go for a phase.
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
| T1 | `top_traders` | 183 (173 on 10-18, 10 on 10-19) | 1,443 | 71.6 M | 16 tokens | lifetime aggregation, biggest tokens |
| T2 | `top_traders` | 2,203 | 737 | 1.7 M | 523 tokens | lifetime / 7-day aggregation |
| T3 | `top_traders` | 858 | 665 | 5.2 M | 558 tokens | same, another form |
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

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | How often a stored trade is removed or changed after it was first counted (retraction, side-pool reclassification) | Issue 3's retraction counters (`live_retract_*`) and the phantom audit; per day, for the KOL wallets and the watched mints |
| U2 | How often T1's lifetime refresh really runs per watched big token. The code map says the cycle is ~20 s; measured T1 calls were 173 on 10-18 but 10 on 10-19 | A full-refresh counter, or `query_log` T1 calls per mint per hour on `a9494336b` |
| U3 | Whether TRE-7252 (10-20) changed the Top Traders costs | Phase 0 after-numbers |
| U4 | What the ~2,000 small `pro_trader` statements a day are (probably `axiom_users` reads and inserts) | `query_log` per hash for the shape |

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

- 2026-10-20: research (read-only).
  - Per-statement costs and identical repeats measured; the KOL today chunk was found re-scanned 144 times a day.
  - The code map was written by a sub-agent (top traders, funders, KOL, pro trader). Its claims on the KOL cadence and the funders' missing cache match the measurements. Its claim of a ~20 s lifetime refresh does not match the measured T1 call counts and is left as U2.
