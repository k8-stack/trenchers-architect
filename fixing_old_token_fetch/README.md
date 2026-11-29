# Fixing old-token fetch

Research date: 2026-11-22. Reviewed independently the same day (`REVIEW.md`).
Last updated: 2026-11-23 evening. Status: **old tokens now load on production: chart, last trades, dated price, fees and liquidity. Steps 1 to 7 and 9 are live; the header rendering change is in `dev` only; steps 8 and 10 to 15 are not started.**
Day-to-day log: `PROGRESS.md`.

> **Read this first.** Sections 0 and 6 are current. Sections 3 to 5 are the
> original research; where the review corrected a number or a claim, section 0
> wins. The agreed plan is the 15-step list in section 6.
Code read at solana-terminal `origin/main` = `dd372dd7fb` and trenchers_fe `origin/main` = `03ffa3eec`.
Production data read from ClickHouse `pulse` and the public pulse API.

---

## 0. Corrections after the independent review

| Original claim | Corrected |
|---|---|
| 4,575,976 traded tokens, 3,039,047 silent over 30 days | **6,459,003 traded, 4,754,538 silent over 30 days**, plus 1,175,079 silent 8 to 30 days whose chart is also empty. The first count came from `mint_price_summary`, which has no row for anything that last traded before August 2026 (1.88M tokens missing) |
| 597,000 dormant tokens have no card | **2,420,204** tokens have no `token_card` row and return 404 |
| Anchor on `mint_price_summary` (`first_ts`, `last_ts`) | **Never.** It misses 1.88M tokens and its `last_ts` is the last candle-eligible trade, not the last trade. Anchor on `candles_1m_last_close` (last bar and last price) and `mint_daily` (first and last trading day) |
| `candles_1m_last_close` covers 99.6% of dormant tokens | 97.5 to 98.9% over the true universe. The rest need a one-off bounded read of `trades` |
| The blob disk has no local cache | **Blob reads are cached** (45 GiB in `system.filesystem_cache`; a repeat read fell from 581 ms to 194 ms). Nothing to attach |
| Move 130 GiB of trades back to local | 218 GiB, and **rejected for now**: once reads are aimed, a cold read touches a few day-partitions |
| Fix 1 alone removes "No trades yet" | Not for the 200,062 tokens whose last trading day is 27 to 30 Sep, and not for any window that touches those days: the trusted days behind them are dropped too. The trust change must ship with the anchor |
| Untrusted verdicts are permanent | Two exits exist: a re-seed of the day after its verdict, or a moved `trades` watermark |
| Formula effective date is 2026-11-22 | `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX = 1_795_910_400` is **2026-11-29 00:00 UTC**. Days 1 to 28 Nov depend on the daily backfill for their verdict |
| No alert watches trust lag | An alert exists: `st_indexer_candle_trust_edge_lag_days` in `k8s/frankfurt/monitoring/monitoring-alerts.yaml:466`. It fires after reads have already lost depth for 6 h. What is missing is an early warning and an alert on any standing untrusted day |
| `/status` works for a dead token | It says `complete` for a blank page; it only describes trade-history coverage |
| `/liquidity` empty: not investigated | `liquidity_events` only starts 2026-11-19 |

New findings from the review, all in `REVIEW.md` section 5: a cold header
can show a price of **zero** as if real; opening one dead token runs about 12
heavy probes on raw `trades`; only 2% of tokens have a holder book marked
complete; tokens silent 8 to 30 days are also blank because the frontend
resolution ladder stops at 5 minutes; the June 2026 cohort (472,165 tokens)
loses its chart to the 13-month expiry in mid-2027.

Rejected, do not reintroduce: re-sorting `trades` by mint, a separate daily
candle table, moving trades back to local disk.

---

## 1. Motive

When a user opens a token that has not traded recently, Trenchers shows an
empty page: the chart says "No trades yet", the header has no price or market
cap, the trades tape is empty and the holders list is almost empty.

That is wrong. These tokens did trade, and we still store their history.
There are 4,754,538 such tokens (silent for more than 30 days) out of
6,459,003 traded tokens, so nearly three quarters of everything we have ever
indexed opens as a blank page.

The goal of this work:

1. A token with activity loads fast, as it does today.
2. A token with no recent activity still loads its real history: chart,
   last price, tape, holders. A little extra latency is acceptable. A blank
   page is not.
3. "Empty" must mean "this token has no data". It must never mean "we did
   not look", "we refused to look" or "the read failed".

## 2. The one-line finding

**The data is stored and it reads fast. Almost every failure is a read path
that looks back from "now" and never asks when the token last traded.**

Proof on production with the dead test token WOTF
(`2EmpacsA5czi6MKS9QKkbkoAAZdbyN5KQktcqzpEpump`, last trade 2026-09-28):

| Request | Result |
|---|---|
| Hourly candles, window anchored to now (what the page sends) | 0 bars |
| Hourly candles, window aimed at 20–27 Sep (its real trading week) | 47 bars in 0.42 s |

Same token, same table, same server. Only the window changed.

## 3. What was researched

Everything on the path of one token page, end to end:

| Area | What was read | How it was checked |
|---|---|---|
| Storage | Every per-token ClickHouse table: engine, sort key, partitions, TTL, storage policy, disks | Migrations plus live `system.parts`, `system.tables`, `system.part_log` |
| Write path | Trades writer, candle materialized views, backfills, summaries | Code and migrations. Writers for `token_card`, `holder_*`, `mint_daily` at schema level only |
| Registry and cards | In-memory registry, eviction, `token_card`, cold card build, search | Code plus coverage counts on production |
| Candle reads | Window and count paths, rung choice, trust system, floors, SQL shapes, guards | Code plus live probes and `candle_day_trust` |
| Tape, holders, traders, marks, liquidity, status | Every `/terminal/{mint}/*` route | Code plus a live probe of every route for WOTF |
| Frontend | Datafeed, history-floor probe, open prefetch, empty states | Code. Not traced in a browser |
| Query cost | Per-shape cost of what runs today | `system.query_log`, last 2 hours |

Test tokens used:

- Active: `J6pQQ3FAcJQeWPPGppWRb4nM8jU3wLyYbRrLh7feMfvd`, `PreweJYECqtQwBtpxHL171nL2K6umo692gTm7Q3rpgF`, `AtNfXEt9vSZtHovxVYKXrfFwATfddmeMvApugZzcdWiQ`
- Silent since September: WOTF (above), `54DkmLkJPqa57Bjo5amfBhGqFWwEviLySQjEQ8Qv4V1B` (DGAI), `FLCr9vGMTkbDcRCoirP5Hx8gB7TW1Azt3pkw3qp2HTsh` (EMBER)
- Silent since October: `rT8ayeY2tBH1rK1Qf8iRKdmY7JKsxoPTUkkML79pump`, `4LBzGyaRha2yLDVNevW6SYr2xHa4SWH8MZuMEFyr24CB` (CLAY), `3wfDfQwCihsXmqNaKnRJvVyAWjy98MwNPNFPYNz8pump`

## 4. How the data is stored (production, 2026-11-22)

### Disks and tiers

- Policy `hot_cold`: a local volume, then a `cold` volume on Azure blob (disk `blob`). The blob disk has **no local cache**. A cached disk `blob_cached` is defined but no table uses it.
- Local disk: 1.97 TiB, 766 GiB free.
- Blob reads over the last 6 hours: 145–226 queries per hour touch Azure, 4–9 GiB per hour, average 0.8–1.8 s, p99 10–18 s.

### Tables that matter for one token

| Table | Sort key | Kept for | Good for per-token reads? |
|---|---|---|---|
| `trades` | `slot, signature, event_index` (bloom filter on `mint`) | Forever; moves to blob | Poor. One token's rows are scattered across every day |
| `candles_1m` | `mint, ts`, monthly partitions | 13 months | Excellent. The right store for old charts |
| `candles_1s` | `mint, ts` | 30 days, then deleted | Good, but gone for old tokens |
| `candles_usd_1m`, `candles_q_1m`, `pool_candles_1m` | mint first | 365 days, but only exist from 2026-09-22, 09-26 and 10-20 | No history before those dates |
| `candles_1m_last_close` | `mint` | Forever | Excellent. Holds the last price per token |
| `mint_price_summary` | `mint` | Forever | Excellent. Holds first trade, last trade, all-time high |
| `mint_daily` | `mint, day` | Forever | Excellent |
| `token_card` | `chain, mint` | Forever | Excellent, but holds identity only, no price |
| `holder_state` | `mint, owner` | Forever | Excellent |
| `holder_book` | | 2 hours | A cache, not history |
| `trades_marks` | `mint, block_time, ...` | 30 days, then deleted | Good, but gone for old tokens |
| `candle_day_trust` | `rung, day` | Forever | Per day, not per token (see 5.2) |

### Two storage facts that are wrong today

1. **`trades` is meant to be local for 60 days. Only 8 days are.** The TTL
   says `block_time + 60 days TO VOLUME 'cold'`. Live parts show local data
   only from 2026-11-15. Everything older, 476 GiB and 2.7 billion rows, is
   on blob. The parts landed on blob on 12–14 Nov, just before the disk was
   expanded on 14 Nov, and nothing moves a part back. (Dates verified; the
   cause, disk pressure before the expansion, is inferred from the timing.)
2. **`trades` is sorted by slot.** The mint-first re-sort (migration 0092,
   `CH_TRADES_MINT_ORDERED`) is written but not applied; the flag is `0` in
   production. Any per-token read of `trades` scans every day in range.

## 5. What is broken, layer by layer

Each item says whether it was verified on production or inferred from code.

### 5.1 Frontend chart: "No trades yet" (verified in code, server side verified live)

1. The first probe asks for hourly bars with `from=0`
   (`terminal-history-floor.ts`, `HISTORY_FLOOR_PROBE_RES = "60"`).
2. The server caps any window at 32 days (`MAX_CANDLE_RETENTION_SPAN_SECS`)
   and returns an empty window that starts 32 days ago.
3. The frontend checks that the served span is at least 14 days and treats
   the empty answer as **proof** that no history exists (`floorProven`, then
   `noneBelow`). A 32-day span passes that check.
4. The only veto is a known last-trade time (`cardContradictsAbsence`). The
   cold card carries `last_trade_ts`, but `seedOpenColdCard`
   (`terminal-open-prefetch.ts:487`) never passes it to the chart, so the
   veto is always off for a cold token.
5. Result: `onResult([], { noData: true })`, the "No trades yet" label, and
   the verdict is cached for 5 minutes.

The comments in this file still describe a 28.00-day server floor measured on
2026-08-23. The server has changed since; the check has not.

For tokens silent 8–32 days the code falls to a retryable error path instead.
That part is inferred from code, not traced in a browser.

### 5.2 Candle server (code verified, key facts verified live)

- **Windows are anchored to now.** Nothing in the path looks up where the
  token's bars are. `/first-candle` returns the token's first trade time, but
  no route returns its last.
- **Trust is per day for all tokens.** A day is trusted only if *no* mint is
  short (`candle_trust.rs`, `verified_day_row`). Production has four
  untrusted days, 27–30 Sep 2026, caused by 1, 8, 1 and 3 short mints: 13
  mints out of roughly 350,000 mint-days. The trusted run walks back from
  today and stops at the first untrusted day, so for every token, history
  before 1 Oct is unreachable when paging back from now.
- **Untrusted verdicts are permanent.** The verifier skips any day that
  already has a current verdict, and a repair only restores a day that the
  repair itself withdrew. A day the verifier marked untrusted is never
  judged again, even when its repair queue is all `done`. The verifier
  already holds the per-mint short set when it writes the verdict; it just
  stores one bit per day.
- **End of history is asserted from a trust floor.** Count mode returns
  `exhausted: true` at 1 Oct for a token whose last bar is 28 Sep.
- **Clamped, refused and empty look the same.** A trust-clamped window
  returns `200`, zero bars, no flag. Only `from` moves.
- **Verdicts lag today by about 22 days.** The daily 1m backfill writes one
  verdict per day (31 Oct was written on 22 Nov). Days without a verdict are
  trusted only inside the 28-day window. That leaves about 6 days of slack:
  if the backfill stalls that long, history older than 28 days disappears
  for every token. (Inferred from `trusted_run_start` plus the ledger dates.
  No alert watches this.)
- **Coarse resolutions are capped at 32 days per window** even though a 1D
  chart could cover a year in 365 bars. Count mode pages 7 days at a time.
- 5m, 1h and 1D are rolled up from `candles_1m` at read time. That is fine;
  no extra table is needed.

### 5.3 Header and token card (verified live)

- `token_card` has no market columns. The cold card recomputes price and
  market cap from `trades` with a hard 30-day window. A token silent longer
  than that is classed "dormant" and gets empty money fields
  (`plan_metrics_routes`, `ColdMoney::default()`).
- The last price exists: `candles_1m_last_close` has a row for 3,028,123 of
  the 3,039,047 dormant tokens (99.6%). The terminal never reads it; only
  the wallet tracker does.
- 597,000 dormant tokens have **no `token_card` row**. They get no cold card
  and `/pulse/token/{mint}` returns 404. The card writer was off for three
  boots, and the identity backfill lane is off by default
  (`TOKEN_CARD_BACKFILL_CREDITS` = 0).
- `supply_resolved = 1` on only 1,963,349 of 4,504,953 cards (44%), so
  market cap cannot be computed for the rest even with a price.
- 255,715 cards have neither name nor symbol.
- A failed metrics read (5 s deadline) is indistinguishable from "no data".
- The registry keeps 600,000 cards in memory, un-pages at 7 days and holds a
  cold card for 1 hour. That design is fine. Eviction writes identity only,
  which is why the last price is lost from the card.

### 5.4 Trades tape (verified live)

- The window is 72 hours. If empty, a fallback anchors to the last trade,
  but only if that trade is within 720 hours (30 days). Beyond that no SQL
  runs and the route returns `200 {count: 0}`.
- A timeout or failure on the unfiltered tape also returns `200 count: 0`.
- No reason field, no concurrency limit, no cache. A dead token's tape never
  changes, so it could be cached for a long time.

### 5.5 Holders (verified live)

WOTF returns 15 holders with `book_source: ram_partial`. `holder_state` holds
3,113 rows for it. The durable book is refused because `holder_book_meta`
says `complete: 0` (`covered_through_slot: 0`), so the route falls to a
2-hour cache and then to whatever is in memory. Only 9.5% of dormant tokens
have a `holder_snapshots` row.

### 5.6 Bubbles, liquidity, USD and pool charts

- `trades_marks` is deleted at 30 days and `/marks` looks back 672 hours
  from now, so old tokens show no bubbles (WOTF: 0 marks, 3 lifecycle events).
- USD, quote and pool minute candles only exist from late September or
  October. For older periods the server returns empty and expects the client
  to keep the SOL chart. There is no SOL × price fallback.
- `/liquidity` returned 0 rows for WOTF. Not investigated further.

### 5.7 What works for a dead token

`/top-traders` (1,566 traders, lifetime), `/status`, `/dev-tokens` and
`/first-candle` all answer correctly in under 0.8 s.

### 5.8 Expensive queries running today (query log, 2 hours)

| Shape | Cost per call |
|---|---|
| Max-price scan over raw `trades` for one mint | avg 7.0 s, p95 16.8 s, 1.24 GiB |
| `min(slot), max(slot), count()` on `trades` for one mint | avg 2.85 s, 1.35 GiB |
| `SELECT DISTINCT signature FROM trades WHERE mint IN (...)` | avg 3.1 s, 3.68 GiB |
| Trader aggregate | avg 378 ms, 555 MiB |
| All-time-high join of `candles_usd_1m` and `candles_1m` | avg 109 ms, 50.8 MiB, 3,902 calls |

The first three are slow because they hit slot-sorted `trades` on uncached
blob. Each has a cheaper source already stored (`mint_price_summary`,
`mint_daily`, `candles_1m_day_high`).

## 6. The plan: 15 steps, in agreed order

Status key: **pending** (not started), **in review** (PR open, not merged),
**live** (on production), **done** (on production and verified there).

| # | Step | Where | Depends on | Status |
|---|---|---|---|---|
| 1 | September trust recovery (27 to 30 Sep): one operator verdict per day. No repair, no re-seed. Procedure: `RESTORE-SEP-TRUST.md` | 4 rows appended to `pulse.candle_day_trust` | Explicit approval | **done, verified on production** 2026-11-22 20:00 UTC: four operator verdicts written; 0 untrusted days in the last 365; WOTF 20 Sep to 1 Oct window returns 48 bars (was 0). Durable once st#4825 is deployed |
| 1b | Verifier counts a fork-duplicated trade once, like the repair (root cause of step 1) | `candle_trust.rs` (`raw_day_counts_sql`, `later_copies_sql`) | none | **done, verified on production** 2026-11-23 (st#4825): 26 verdicts with the new query, all trusted; re-judged 30 Sep correctly after a late insert |
| 2 | Trust monitoring: early warning before the edge alert, plus an alert on any standing untrusted day | `k8s/frankfurt/monitoring/monitoring-alerts.yaml`, `candle_trust.rs` gauges | none | **live on production** 2026-11-23 (st#4824): gauges and rules verified; pager call not yet exercised |
| 3 | Backfill the 2.42M missing token cards; until done, build a minimal card instead of 404 | `registry/token_card_backfill.rs`, `registry/search_ch.rs`, `pulse.creates` | Impact study first (write volume, metadata source for about 300k with no `creates` row) | **live on production, verified** 2026-11-23 (st#4840): minimal card served instead of 404. Backfill lane off and not run; running it needs approval |
| 4 | Token anchor: one point read (first bar, last bar, last close, last trading day) from `candles_1m_last_close` and `mint_daily`; served on `/open` and `/first-candle` | `terminal/first_candle.rs`, `http_server.rs` | none | **done, verified on production** 2026-11-23 (st#4821): anchor served in 0.35 to 0.71 s; no frontend reads it yet |
| 5 | Trust per token and day; a window spanning an untrusted day still serves trusted days on both sides; `exhausted` only at the anchor's first bar | `candle_trust.rs`, `terminal/candles.rs`, `terminal/candles/page.rs`, new migration | 4 | **live on production** 2026-11-23 (st#4841): migration 0198 applied, reads unchanged, new paths not yet exercised; per-mint flag OFF |
| 6 | Frontend chart: aim the first window at the anchor for every token not in memory; choose resolution from the token's life; add 15m, 1h, 4h, 1D; pass `last_trade_ts` to the chart | `terminal-history-floor.ts`, `trenchers-datafeed.ts`, `adaptive-terminal-resolution.ts`, `terminal-open-prefetch.ts` | 4; ships with 5 | **done, confirmed by the user on trenchers.ai** 2026-11-23 (fe#13228, #13242, #13241, #13250). Old bars before 2026-10-06 are drawn in SOL |
| 7 | Cold header from stored last close; never a non-positive price; price carries its date | `registry/search_ch.rs` (cold card), frontend header | 4 | **done, verified on production** 2026-11-23 (st#4839 price; st#4855 ATH, fees, liquidity). Header rendering fe#13259 (dash not `$0`, price date) is in `dev`, not on `main` |
| 8 | Reason on every empty answer; 503 on failure; `/status` reports what the page can show | `http_server.rs`, `terminal/*.rs`, frontend empty states | none | pending |
| 9 | Tape: read the token's last trading days from `mint_daily`, no 30-day horizon; cache keyed on last trade; limit concurrent cold reads | `terminal/trades.rs` | 4 | **done, verified on production** 2026-11-23 (st#4856, TRE-10869): old tokens return their last 50 trades with a cursor; failed reads are 503 |
| 10 | Ask `mint_daily` before any raw `trades` probe; point the three slow raw scans at summaries | `terminal/candles.rs` (probe), `registry/search_ch.rs` | none | pending |
| 11 | Holders: real top 20 from `getTokenLargestAccounts`, cached; `holder_state` for the tail, stamped "as of" | `holder_state_reader.rs`, `http_server.rs` | RPC provider and credit check | pending, **lower priority**: our holder count matched a competitor's on WOTF |
| 12 | Browser canary on old tokens, sampled from `mint_daily`, stratified | new job + alert | 4 to 7 live | pending |
| 13 | Remove the 13-month expiry on `candles_1m` | migration + `candles_1m_relayout.rs` | Approval (schema change on production) | pending |
| 14 | Single-query count mode on the 1m rung; raise the span cap for 1h and 1D | `terminal/candles/page.rs`, `http_server.rs` | 5 | pending |
| 15 | Liquidity: backfill `liquidity_events` or state its start date in the response | `terminal/liquidity`, migration 0194 | Impact study | pending |

Linear: parent TRE-10797. Step 1b = TRE-10801, 2 = TRE-10799, 3 = TRE-10853,
4 = TRE-10798, 5 = TRE-10851, 6 = TRE-10850, 7 = TRE-10852.

Work is kept in three separate lanes: read-only investigation (evidence in
`evidence/`), code changes (PRs into `dev`, listed in the table), and
production operations (each needs explicit approval). One production
operation has been done: the four trust verdicts of step 1.

What a user sees today: an old token opens with its chart, its last trades,
a dated last price, fees and liquidity. The header still prints `$0` for a
few unknown values until fe#13259 is promoted.

All backend PRs listed in the table are merged and deployed. The only open
item in flight is fe#13259, merged into `dev` and not yet on `main`.

### 6.0 Step 4 decisions (token anchor, st#4821)

- One read, four scalar subqueries, each by the leading `mint` key:
  first and last priced bar from `candles_1m` (`high > 0`, key order,
  `LIMIT 1`), last close from `candles_1m_last_close`, first trade time and
  first/last trading day from `mint_daily`.
- Wire: `anchor: { first_bar_ts, last_bar_ts, last_close_sol, last_close_ts,
  first_trade_ts, first_trade_day, last_trade_day, trade_days }`, each field
  absent when unknown. A non-positive close is never served.
- On `/first-candle` always; on `/open` only when the registry does not hold
  the mint (no extra query on a warm open), independent of the cold card.
- A failed anchor read never fails the route: `anchor_unavailable: true`.
- Kill switch `TERMINAL_TOKEN_ANCHOR=0`.
- `first_ts` on `/first-candle` is left on its old source for now, so nothing
  existing changes. Moving the First Candle jump to the anchor belongs to
  step 6.
- Measured on production (read-only): 31 to 80 ms, including a token with no
  `mint_price_summary` row.

### 6.0b Verifier fix decisions (st#4825)

- One trade = `(signature, event_index)` at its lowest slot, searched over
  the day and its two neighbour days with the repair's slot bound. Same rule
  as `candle_repair::dedup_rows_sql`.
- Implemented as "remove the later copies" (about 130 keys a day) instead of
  grouping the whole day by key: 28 s and 1.3 GiB peak, against 22 s and
  190 MiB before, inside the verifier's existing 4 GB / 600 s guard.
- Checked on synthetic rows against the repair's own SQL: same-day pair,
  pair across midnight in both directions, three copies, first copy wash
  dust, distinct trades. All agree.
- It does not re-judge the four September days by itself. That is step 1.
- Side effect worth knowing: days the seed folded with both copies now read
  slightly over-folded (largest seen 0.002% of a day). The 102% day bound
  absorbs it. The candles for those mints carry the duplicate trade in their
  volume; cleaning that is not planned.

Acceptance for 1 and 1b together: the Fixes-tracker query "untrusted 1m days
in the last 365" returns 0, and WOTF's 20 Sep to 1 Oct hourly window returns
bars.

### 6.1 Step 1: the September days are complete; the verifier miscounts (audit of 2026-11-23)

- The repair queue for 27 to 30 Sep is all `done` (2,072 rows), but those
  rows are older repair reasons (`fork_reinclusion`, `formula_0122`,
  `formula_0127`, `phantom_finalized`).
- The verifier judged the four days **after** those repairs, on 2026-11-17,
  and still found them short: 17, 98, 6 and 29 folded trades missing, across
  1, 8, 1 and 3 mints.
- So the days are really incomplete for 13 mints. An operator "trusted"
  verdict today would be a false claim (runbook 5.2: granting trust is a
  claim that the day is complete).

**Read-only audit, done 2026-11-23.** The verifier's exact two queries were
run from a read-only client inside the cluster, one day at a time (21 to 27 s
each). Results match the stored verdicts exactly. Full list:
`evidence/sep27-30-short-mints.tsv`; the script: `evidence/short-mint-read.sh`.

| Day | Mints with fewer folded than raw trades | Trades missing | Of those, under the 99% threshold (what blocks trust) |
|---|---|---|---|
| 27 Sep | 13 | 17 | 1 |
| 28 Sep | 35 | 98 | 8 |
| 29 Sep | 6 | 6 | 1 |
| 30 Sep | 23 | 29 | 3 |
| Total | 77 | 150 | 13 |

No mint is over-folded. Most are missing a single trade. One stands out:
`wxrnwqBDqcUTHZ3VHTxmrZuxjTdD5MTc5YUaqa5s43B` on 28 Sep is missing 57 of
5,069.

**Root cause, found 2026-11-23 (read-only, verified on production).** No
trades are missing from the candles. All 150 "missing" trades are second
copies of the same `(signature, event_index)` stored at a later slot (a fork
re-inclusion that the writer's 15-minute dedup window forgot; since fixed by a
72 h pin). For every one of the 77 keys, `count()` over `trades FINAL` equals
the verifier's raw number and `uniqExact(signature, event_index)` equals the
folded number (spot-checked: `wxrnwq...` 5,069 rows, 5,012 distinct keys).

The two sides count differently:

- The verifier (and the backfill seed) count `trades FINAL`, which keeps both
  copies.
- The repair worker rebuilds with one copy per key. It rebuilt these keys on
  2026-11-12, which is what made the days look short when the verifier judged
  them on 2026-11-17.

**So queuing a repair is the wrong step: do not do it.** It would rewrite the
identical rows, change no count, and leave the days untrusted. A re-seed is
also wrong: it would fold the duplicates back in.

What was done for step 1:

1. **Operator verdicts, done 2026-11-22 20:00 UTC on explicit approval:**
   one per day, `trusted = 1`, formula 192, the day's current watermark.
   Details and verification in `RESTORE-SEP-TRUST.md`.
2. **Verifier fix, done (st#4825, live 2026-11-23):** the verifier counts
   distinct `(signature, event_index)`, like the repair. A late insert into
   30 Sep then voided that day's operator verdict, and the fixed verifier
   judged it trusted again, which is the case the fix was written for.

Step 5 then makes this class of problem self-healing.

### 6.2 Decisions in steps 3, 5, 6 and 7 (all merged)

**Step 6, chart (fe#13228).** The anchor from `/open` is kept per mint for
10 minutes. The first window ends one bucket past the anchor's last bar. The
opening resolution is the finest of 1m, 5m, 15m, 1h, 4h, 1D whose single
window holds the token's life. A cold token still starts at 1S before `/open`
answers and is switched afterwards; that switch is the riskiest part and has
no test with a real chart widget. Missing or failed anchor: today's behaviour.

**Step 7, header price (st#4839).** A cold card with no price is filled from
the stored last close times the current SOL price, with `price_source`,
`price_as_of_ms` and `price_status` (`priced` or `stale_price`). A price that
is not positive and finite is never sent, and that guard is not behind the
kill switch (`TERMINAL_COLD_LAST_CLOSE`). `/open` adds no read; `/pulse/token`
adds one (6 to 12 ms); search adds one batched read (17 to 59 ms for 50).
The price is an old close at today's SOL rate, so the frontend must show its
date.

**Step 3, missing cards (st#4840).** 2,423,623 traded mints have no card row;
2,092,795 can be named from `pulse.creates`; 330,825 cannot and are mostly
dust. Cause: the old backfill lane planned from day partitions of `creates`,
which has been a single partition since migration 0028, so it never ran. The
PR serves a card marked `minimal: true` instead of 404
(`TERMINAL_MINIMAL_COLD_CARD`) and adds a backfill lane that is off unless
`TOKEN_CARD_BACKFILL_MISSING=1`: about 2.09M rows, 0.6 GiB, 40 to 60 minutes,
and a leader restart to enable it. Not run anywhere.

**Step 5, trust per token (st#4841).** The short-mint list is stored in the
verdict row (migration 0198, `short_mints` array). A day with 1 to 100 short
mints is stored untrusted plus the list, so an old binary still refuses the
whole day. Per-mint reading is behind `TERMINAL_CANDLE_TRUST_PER_MINT`
(default OFF). A window touching an untrusted day is read as up to 4 trusted
runs and reports the withheld range as `trust_cut`
(`TERMINAL_CANDLE_TRUST_SPAN`, default ON). Count mode skips a hole instead
of saying `exhausted`. Gaps: mini charts and last-price readers are not
mint-aware yet; a day with exceptions is counted as trusted by the
untrusted-days gauge; the frontend does not read `trust_cut`.

### 6.3 Decisions in the last round (trades table, card fields, header)

**Trades table (st#4856).** Order of reads: memory, then the live 72-hour
read, and only if that is empty the token's trading days from `mint_daily`
and then `trades` for exactly those days. Up to 8 trading days per request.
Each statement is bounded by mint, day and the day's slot range, because a
busy day read whole costs seconds (18M rows for one 82k-trade day). Two
concurrent cold reads per pod, a 10-minute cache that a new trade
invalidates, kill switch `TERMINAL_DORMANT_TAPE`. A failed unfiltered read
is now a 503, for live tokens too. Old rows carry no per-row market cap
when the supply is unknown.

**Card fields (st#4855).** Fills the same fields a live card uses. ATH from
per-day highs (`candles_1m_day_high` while the `mint_daily.high` fold gate
is closed). Fees from `mint_daily.gfee_lamports` with a coverage marker;
absent for tokens that only traded before 2026-09-18. Liquidity from the
main pool's last stored reserve. A day is skipped for ATH when its implied
fully-diluted value exceeds 1e9 SOL or 100 times the SOL traded that day;
that second rule is why WOTF's ATH reads about $1.35k, and it is an open
product decision. Kill switch `TERMINAL_COLD_HEADER_FILL`.

**Header rendering (fe#13259, in `dev`).** On a cold or minimal card an
unsent figure is a dash and a sent zero stays zero. A stale price shows
"Price · as of <date>" and a dimmed market cap. The minimal card's price
showed `$0` because `/open` sends it and `/pulse/token` does not, so the
30-second poll wiped it; the frontend now keeps the first price.

## 7. Restructuring: what to do and what not to do

**Do (small):**

- Add last price and last trade time to the card, written at eviction, so a
  cold header never needs a second lookup.
- Store trust per (day, mint) exceptions instead of one bit per day.
- One "token anchor" point read (`first_ts`, `last_ts`, last price, supply)
  that every route uses to aim its window.

**Do not:**

- Do not re-sort `trades` by mint (migration 0092). One token on one blob
  day reads in about 0.35 s and WOTF's full life counts in about 1.0 s.
  Once reads are anchored, the 476 GiB rewrite buys little.
- Do not add a daily or hourly candle table. `candles_1m` rolls up at read
  time cheaply; a dead token has few rows.
- Do not put a tight per-IP limit on `/candles` (it caused the 10-27
  incident).

**Worth deciding later:** `candles_1m` deletes at 13 months, so a token dead
for longer has a last price but no chart. Either keep it longer or accept
"chart unavailable, last price shown" with an honest label.

## 8. What "done" looks like

Checks, with where each stands. The first table is from the review, which
tightened our original list.

| Check | State on 2026-11-23 |
|---|---|
| No untrusted 1m day in the last 365 | **Met**: 0 (saved query in the Fixes tracker) |
| A window across a formerly untrusted day returns its bars | **Met**: WOTF 20 Sep to 1 Oct returns 48 bars |
| The anchor answers for old tokens, including those missing from `mint_price_summary` | **Met**: 0.35 to 0.71 s on production |
| A dormant token shows bars on first paint in the real page | **Met** in SOL (confirmed by the user). USD for bars before 2026-10-06 is not available |
| The cold header shows a positive, dated price for at least 97% of dormant tokens | Backend **met** for the tokens checked; the date is shown only once fe#13259 is promoted; coverage across all dormant tokens not measured |
| No 404 from `/pulse/token/{mint}` for any mint in `mint_daily` | **Met** for the tokens checked (minimal card); not measured across all mints |
| `/trades` returns the token's last trades or an explicit reason | **Met**: 50 trades for three old tokens; an unknown mint returns a reason |
| No route returns `200` empty for a refused or failed read | Not met: step 8 |
| `exhausted: true` is never returned above the token's first bar | Deployed (st#4841); not re-tested since |
| Opening 100 dead tokens causes no raw `trades` probe with zero rows | Not met: step 10 |
| A canary on random old tokens, sampled from `mint_daily`, passes in a real browser | Not met: step 12 |

## 9. Not covered, or covered thinly

- Writers and refresh logic for `token_card`, `holder_*`, `pools`,
  `mint_daily` (schema level only).
- `candle_repair.rs` queue transitions, `day_prune.rs`, `marks.rs` internals.
- Quote and pool candle fallbacks in full.
- Frontend files `candle-page.ts`, first-candle jump and
  `history-pagination.ts` were not read in full.
- No browser trace was taken. The frontend path is from code. This is now
  the blocker for step 6: fe#13228 has not been seen in a browser.
- The pager call of the trust-slack alert has never fired, so the phone
  route is unproven beyond the route test.
- The alert-rules validation does not run on PRs into `dev`; two local
  rule-test failures seen before the alerts PR were not traced.
- Settled by the review: `/liquidity` is empty because the table starts
  2026-11-19; `holder_book_meta.complete` stays 0 because hydrate and durable
  trust are off and only 2% of tokens ever finished a walk.

## 10. Fixes tracker

Every fix is logged at https://ops.trenchers.ai/fixes-tracker as soon as its
PR is open. State on 2026-11-23 evening:

| Fix | PR | State | Check date |
|---|---|---|---|
| Token anchor | st#4821 | Confirmed working | closed |
| Verifier counts a duplicated trade once | st#4825 | Confirmed working | closed |
| Header price | st#4839 | Confirmed working | closed |
| Minimal card instead of 404 | st#4840 | Confirmed working | closed |
| Cold card ATH, fees, liquidity | st#4855 | Confirmed working | closed |
| Trades table for old tokens | st#4856 | Confirmed working | closed |
| Chart opens on the token's history | fe#13228 and follow-ups | Open, second attempt; user reports it works | 2026-11-28 |
| Header rendering | fe#13259 | Waiting, not on production | 2026-11-28 |
| Trust alerts | st#4824 | Open: pager call unproven | 2026-11-30 |
| Trust per token and day | st#4841 | Open: new paths unexercised | 2026-11-30 |

The September restoration has no entry of its own: it was confirmed on
production in the same session, and the verifier entry's saved query (0
untrusted days) guards it.
