# Independent review of "Fixing old-token fetch"

Review date: 2026-11-22 (probes and queries between 17:08 and 17:25 UTC).
Reviewed: `architect/fixing_old_token_fetch/README.md` as of the same day.
Code read at solana-terminal `origin/main` = `dd372dd7fb` and trenchers_fe
`origin/main` = `03ffa3eec`. Nothing was changed anywhere. This file is the
only thing created.

How to read the tags:

- **[P]** verified on production (ClickHouse `pulse` or the public pulse API).
- **[C]** verified in code at the commits above.
- **[I]** inferred. The basis is stated next to it.

Method. Phase 1 was done without opening the README: I picked 22 test tokens
from `pulse.mint_daily` (4 active, 4 silent 1 to 7 days, 4 silent 8 to 29
days, 4 silent 30 to 59, 4 silent 60 to 89, 4 silent 90 or more), called
every route for each one, and froze my conclusions in working notes. Only
then did I read the README and re-check it claim by claim. The test tokens,
SQL and endpoints are in the appendix.

---

## 1. Verdict

The README's diagnosis is right: the data is stored, it reads fast, and the
page is blank because the read paths look back from "now". I reached the
same conclusion independently, and its 12 fixes point the right way.

The plan is not yet the best one, for one main reason: **the README sized
the problem from `mint_price_summary`, and that table is missing 1.88
million traded tokens.** The real numbers are 6,459,003 traded tokens and
4,754,538 silent for more than 30 days, not 4,575,976 and 3,039,047. The
missing tokens are exactly the oldest ones, and fix 1 (the anchor), the
tape fallback and `/first-candle` all read that table. As written, the plan
would leave roughly 1.8 million of the oldest tokens blank and the canary in
section 8 would not notice, because it would sample from the same table.

Fix the anchor source, ship the trust fix together with the anchor instead
of after it, and enlarge the card backfill from 597 thousand to 2.42
million, and the plan is sound.

## 2. Things that are wrong on production today (not design gaps)

These are live, user-visible or load-relevant, and independent of the larger
plan.

1. **The cold header serves a price of zero as if it were real.** [P]
   `GET /terminal/7CsPtjBwbAdZUtrsxNPeiR7Zx59L14VYZ6GryrPRpump/open` returns
   a cold card with `"price_usd": 0.0, "market_cap_usd": 0.0,
   "liquidity_usd": 0.0`. The token's stored last close is 2.03e-8 SOL
   (`candles_1m_last_close`, 2026-09-26). Its newest raw trade (2026-10-24)
   is inside the 30-day metrics window but is not a priceable trade, so the
   metrics row exists and carries zero. The frontend formats that as "$0".
   This breaks goal 3 in the worst way: it is a wrong value, not an empty
   one. Fix inside README fix 4: never emit a non-positive price.
2. **Opening one dead token costs more ClickHouse work than opening a live
   one.** [P] The first open of `DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump`
   (silent 99 days) ran about 12 `SELECT 1 FROM pulse.trades WHERE mint = ...`
   probes plus a 28-day metrics scan within 5 seconds. Individual probes
   read 1.3 to 6.6 million rows and 64 to 333 MB each, partly from Azure, to
   answer "nothing". [I] A crawler or a user walking old tokens would load
   the blob tier and the two-permit raw candle lane (`CANDLE_RAW_CONCURRENCY
   = 2`), which is what active tokens fall back to. `mint_daily` can answer
   "no trades in this window" in about 6 ms.
3. **The trust slack is real** (README 5.2 already says so; confirmed). [P]
   Verdicts land about 22 days after a day closes (27 Oct was judged on 18
   Nov, 31 Oct on 22 Nov, one per day). No November day has a verdict. The
   slack before unverdicted days leave the 28-day window is about 6 days.
   No alert exists. See 4.10 for a nuance on how long this risk lasts.
4. **Opening a cold token writes holder metadata from a partial in-memory
   book.** [P] After my probes, `holder_book_meta` held fresh rows for every
   probed token (`as_of` equal to the probe minute) with `complete = 0`,
   `covered_through_slot = 0` and `holders_est` equal to the partial count
   served (15, 5, 40, 8). Not harmful by itself, but it means README fix 8
   must not treat `holder_book_meta` or the newest `holder_state` versions as
   a trustworthy "as of" without checking what a page view wrote. See 5.5.

## 3. Confirmed

Re-verified independently; I agree with each of these.

| README claim | Evidence |
|---|---|
| Windows are anchored to now; an aimed window returns the bars | [P] WOTF `res=60` 20 to 27 Sep: 47 bars in 0.36 s. `res=60&from=0`: 0 bars, served from 2026-10-21. My own dead token: `res=1` window on 2026-07-28 returns 76 bars in 0.51 s; default window returns 0 |
| Four untrusted days, 27 to 30 Sep, from 1, 8, 1 and 3 short mints | [P] `candle_day_trust`: folded trades short by 17, 98, 6 and 29 out of 17.9 to 20.4 million per day. [C] `candle_trust.rs:1099` (`short_mints`), `:1268` (`trusted = day_is_complete && short == 0`) |
| Count mode asserts `exhausted: true` at 1 Oct | [P] 8 pages of 7 days, all empty, the last with `from = 2026-10-01 00:00, exhausted: true`, on three tokens whose bars are in July to September. [C] `terminal/candles/page.rs:230` |
| Clamped, refused and empty look the same | [P] every such answer is `200`, `count: 0`, no flag; only `from` moves |
| A judged day is not judged again | [C] `candle_trust.rs` `current_verdicts` and `next_day_to_verify` (around lines 1163 to 1250). Nuance in 4.10 |
| Verdict lag of about 22 days, 6 days of slack | [P] `judged_at` per day, see section 2 item 3 |
| Cold card money comes from a hard 30-day window on `trades` | [C] `search_ch.rs:1021` (`SEARCH_METRICS_WINDOW_DAYS = 30`), `:1194`, `:1346`. [P] every test token silent 30 to 89 days has a cold card with no `price_usd` or `market_cap_usd` key |
| `token_card` holds identity only | [P] column list; [C] no per-trade write trigger |
| 4.5 million cards, 44% with resolved supply, 255 thousand nameless | [P] 4,506,454 cards, 1,964,235 with `supply_resolved = 1` (43.6%), 255,691 with no name and no symbol |
| Tape: 72 h window, anchored fallback refused past 720 h, empty `200` | [C] `terminal/trades.rs:839` (`ANCHORED_HORIZON_HOURS = 720`), `:871`. [P] tokens silent 17 days return 50 trades with `window_hours: 479`; every token silent 30 days or more returns `{"count":0,"trades":[]}` |
| Holders served from a partial in-memory book | [P] WOTF serves 15, `holder_state` has 3,097 owners. Same shape on mine: 15 served vs 4,520 stored, 8 vs 2,991 |
| `trades` is slot-sorted; only about 8 days are local | [P] local parts hold partitions from 2026-11-14; 476.5 GiB is on blob |
| `candles_1m`: `(mint, ts)`, monthly partitions, 13 months | [P] `TTL ts + toIntervalMonth(13)`, partitions 202510 to 202611, 8.5 GiB |
| USD, quote and pool minute candles only exist from late September | [P] `usd_from` on the API is 2026-10-05/06 |
| `/marks` and `trades_marks` are 30-day | [P] TTL 30 days; partitions 20261023 onward |
| Frontend: cold card's `last_trade_ts` never reaches the chart | [C] `terminal-open-prefetch.ts:487` writes only the token view; chart density reads `card.last_trade_at` from the snapshot card (`terminal-trade-density.ts:95-105`), which is null for a cold token |
| Frontend floor probe is `res=60&from=0`, 14-day believability check, 5-minute memo | [C] `terminal-history-floor.ts:99`, `:125`, `:137` |
| `/top-traders` works for a dead token | [P] 341 traders for my 99-day-silent token |

## 4. Wrong or imprecise

### 4.1 The size of the problem is understated by 1.9 million tokens

README: "3,039,047 such tokens (silent for more than 30 days) out of
4,575,976 traded tokens."

[P] Those counts come from `mint_price_summary`. That table has no row for
any token that last traded before August 2026, and only 59% of those that
last traded in August:

| Last traded (month) | Tokens in `mint_daily` | In `mint_price_summary` | In `token_card` | In `candles_1m_last_close` |
|---|---|---|---|---|
| 2025-05 to 2026-05 | 3,725 | 0 | not counted | not counted |
| 2026-06 | 472,165 | 0 | 0 | 462,763 |
| 2026-07 | 829,306 | 0 | 1 | 809,035 |
| 2026-08 | 1,197,471 | 706,040 | 119,939 | 1,173,274 |
| 2026-09 | 1,130,787 | 1,124,559 | 1,126,934 | 1,118,308 |
| 2026-10 | 1,584,134 | 1,546,933 | 1,562,418 | 1,544,791 |
| 2026-11 | 1,241,216 | 1,199,598 | 1,225,586 | 1,199,681 |

Correct statement: `mint_daily` holds 6,459,003 traded tokens; 4,754,538
(73.6%) are silent for more than 30 days; 1,175,079 are silent 8 to 30
days. `mint_price_summary` is missing about 1.88 million of them. [C] The
summary is fed by a materialized view and its backfill is off
(`CH_MINT_PRICE_SUMMARY_BACKFILL=0` in the production manifest, reported by
my code-reading pass; I did not re-open the line).

These tokens are real and readable: my test token `DcRFwZ...EPump` (last
trade 2026-08-15) has 13,484 rows in `trades`, 80 rows in `candles_1m`, a
row in `candles_1m_last_close`, and no row in `mint_price_summary` or
`token_card`.

### 4.2 `/first-candle` and the anchor: "both are in `mint_price_summary`"

Not for 1.88 million tokens. [P] `GET /terminal/DcRFwZ...EPump/first-candle?res=1`
returns `{"floor_ts": ...}` with no `first_ts`. Fix 1 as written returns
neither `first_ts` nor `last_ts` for them, and the frontend falls back to
today's behaviour.

There is a second defect in the same table. [P] Where a row exists,
`last_ts` is the last candle-eligible trade, not the last trade, and
`first_ts` can be truncated: for `7CsPtj...pump`, summary says first
2026-08-22 and last 2026-09-26, while `candles_1m` starts 2026-08-04 and
`mint_daily` and `trades_marks` show a trade on 2026-10-24. The tape's
anchored fallback uses this `last_ts`, so this token (29.6 days silent,
inside the 720-hour horizon) returns an empty tape.

Correct source for the anchor: `candles_1m_last_close.last_ts` for the last
bar (97 to 98% of all tokens, every month, no TTL) and `mint_daily` for the
first and last trading day (complete).

### 4.3 "597,000 dormant tokens have no `token_card` row"

[P] 2,420,204 traded tokens have no card row (table in 4.1: all of June,
all but one of July, 1,077,532 of August, then 3,853, 21,716 and 15,633).
The 597 thousand figure is the August gap inside the summary universe. All
2.42 million get `404 unknown mint` from `/pulse/token/{mint}` and no
`cold_card` on `/open` [P, four test tokens]. `pulse.creates` has a row for
81% (June), 88% (July) and 90% (August) of them, so about 300 thousand need
metadata from somewhere else.

### 4.4 "`candles_1m_last_close` has a row for 99.6% of dormant tokens"

Over the true universe it is 97.5 to 98.9% depending on the month (table in
4.1). Section 8's target of "a price for at least 99% of dormant tokens" is
therefore not reachable from this table alone. The missing 2% need a
one-off bounded read of `trades`.

### 4.5 "The blob disk has no local cache"

[P] Blob reads are cached today. The same per-token query over 19 blob
day-partitions, run twice:

| Run | Time | From Azure | From cache | Written to cache |
|---|---|---|---|---|
| First | 581 ms | 53.2 MB | 58.2 MB | 55.7 MB |
| Second, 4 minutes later | 194 ms | 1.0 MB | 62.2 MB | 1.0 MB |

`system.filesystem_cache` holds 45 GiB in 20,679 segments under the name
`blob_cached`. The README's reading of `system.storage_policies` is correct
(the `cold` volume lists disk `blob`), so I cannot say by what path the
cache is reached; the profile events are unambiguous that it is. The second
half of fix 9 ("attach `blob_cached` to the cold volume") is therefore
already in effect or unnecessary. The useful question is the cache's size
limit, which I could not read.

### 4.6 Fix 9: "about 130 GiB"

[P] The last 60 days of `trades` on blob (partitions from 20260923) are
217.8 GiB in 338 parts, at 4 to 5 GiB per day. It still fits in the 765 GiB
free.

### 4.7 "The parts landed on blob on 12 to 14 Nov" (checked in `system.part_log`)

[P] `system.part_log` has no `MovePart`, `MergeParts` or `MutatePart` rows
for `pulse.trades` between 11 and 15 Nov, and no `MovePart` at all in the
last 20 days. What is visible is `modification_time` on the blob parts:
2026-11-13 23:01 to 23:02 for every partition from 25 Oct to 12 Nov, and
2026-11-14 05:08 and 06:42 for the 13th and 14th. A one-minute stamp across
hundreds of GiB looks like a metadata touch, not the move itself. The
outcome (8 days local) is verified; the date and cause are not. Also,
partition 20261114 is split (3.47 GiB local, 1.21 GiB blob), so local data
starts on the 14th, not the 15th.

### 4.8 Fix 1's stated effect: "Removes 'No trades yet' for every dormant token"

Not true without fix 3, for three groups:

- [P] **200,062 tokens whose last trading day is 27 to 30 Sep.** An anchored
  window ends on an untrusted day, so the trusted run is empty. WOTF itself
  shows it: `res=60&limit=300&to=<29 Sep>` returns `count: 0, exhausted:
  true`. Its bars of 27 and 28 Sep cannot be read by any request.
- [P] **Any window that spans the untrusted days loses the trusted days on
  the far side too.** WOTF `res=60` from 20 Sep to 1 Oct returns 0 bars
  (`from` clamped to 1 Oct); from 20 Sep to 27 Sep returns 47. An anchor
  that is off by a few days, or a user scrolling right from September into
  October, gets an empty chart again. [C] `candles.rs:1668`
  (`trusted_run_start` walks back from the window's newest day and stops at
  the first untrusted one).
- **The 1.88 million tokens with no summary row** (4.2).

Any future untrusted day reproduces the first two for the tokens that died
on it. Fix 3 has to ship with fix 1, not two places later.

### 4.9 "There is no SOL x price fallback" (5.6)

Imprecise. [C] The server has none, but the frontend does:
`pulse-candles.ts:53-66` draws any bucket older than `usd_from` as SOL times
the current rate. [P] `with_usd=1` on an old window returns the SOL bars
plus an empty `usd` body, which is the shape that fallback expects. So old
bars will draw in USD mode once they are fetched, re-priced at today's SOL
rate. See 5.7 for why a true historical rate is not available.

### 4.10 "Untrusted verdicts are permanent"

True while nothing touches the day, with two exits the README does not
mention. [C] A day is judged again if it was re-seeded after its verdict
(`next_day_to_verify`: "the verdict is older than the seed") or if the
day's `trades` insert watermark moved (`source_moved_since`). So a re-seed
of the four September days is a second route to recovery besides an
operator verdict.

On the 22-day lag: [C] `cascade_floor_unix` takes the later of the trust
boundary and `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX`, documented in the code
comment as 2026-11-22. [I] Days from 23 Nov onward should therefore be
judged by count shortly after they close, and the 6-day slack applies to
1 to 22 Nov only, ending around 20 Dec. I did not confirm the constant's
value or see a cascade verdict land. The alert in fix 11 is still right.

### 4.11 "`/status` ... answer[s] correctly" (5.7)

[P] For a token whose whole page is blank, `/status` returns `"status":
"complete", "complete": true, "reached_birth": true`, with facets
`holders: "walking"`, `birth: "unanchored"`, `ath: "partial"`, and a
`history.have_from_ts` that moves with the clock (about now minus 171
days). "Complete" here means trade-history coverage only. A client cannot
use it to tell a loaded page from a blank one, so it should not be listed
as working until it reports what the page can actually show.

### 4.12 Smaller points

- 5.4 "No reason field": [P] a non-empty anchored answer does carry
  `window_hours`; the empty answer carries nothing. Agreed in substance.
- Fix 5 "about 0.35 s per blob day": [P] I measured 44 ms for one cold
  day-partition (126 thousand rows read, 3 MB from Azure) and 581 ms for 19.
  The README's figure is safe. The important property is that cost follows
  the number of day-partitions scanned (about 0.3 million rows each through
  the bloom filter, 755 of 54,823 marks selected), not the token's size.
- `trader_pnl_daily`: not mentioned in the README. [P] It has no TTL on
  production and partitions back to 202408, although [C] the comment at
  `terminal/traders.rs:540` says `TTL day + INTERVAL 90 DAY DELETE`. The
  missing TTL is the reason lifetime top traders works for dead tokens.
  Nobody should "fix" that drift.

## 5. Missed

### 5.1 The oldest 1.8 million tokens are outside every summary the plan relies on

Evidence: 4.1 to 4.3. Impact: for a token that last traded before August
2026 there is no card (404), no `first_ts`, no tape anchor and no
`last_trade_ts`. After the README's fixes 1, 2, 4 and 5 these tokens would
still open blank. Affects 1,305,196 tokens that last traded up to July plus
491,431 from August.

What settles it: a one-off fill of `mint_price_summary` from `candles_1m`
(153 million rows, 8.5 GiB, local, mint-sorted) and a card backfill sized
for 2.42 million.

### 5.2 Zero served as a price

Evidence: section 2 item 1. Impact: wrong header for any token whose newest
trade in the last 30 days is unpriceable (dust, side pool). I found one in
four tokens sampled in the 8 to 29 day band; I did not count the population
because that needs a scan of `trades`. [I] The same code path serves search
results.

### 5.3 A window that crosses an untrusted day returns nothing at all

Evidence: 4.8. Impact: 200,062 tokens cannot show their final days under
any request, and 3,433,391 tokens (last trade before 27 Sep) lose their
chart whenever a window's right edge sits after 26 Sep. Trust was designed
to cap how far back a read goes; it also blanks the trusted days behind
the gap.

### 5.4 Dead-token opens are a read amplifier

Evidence: section 2 item 2, and the query log: the negative probe shape
`SELECT 1 FROM pulse.trades WHERE mint = ... AND block_time >= ...` is the
most frequent per-token shape on `trades`. Impact: load, not correctness.
It grows as the fixes make old tokens worth opening. Fix: ask `mint_daily`
first (p50 6 ms, 11 thousand rows) and skip the raw probe when the token
has no trading day in the window.

### 5.5 Holders: nothing certifies `holder_state`, and page views write to the metadata

Evidence: [P] `holder_book_meta` has 3,862,738 tokens, of which 80,352
(2%) are `complete = 1`. `holder_state` has about 3.75 million tokens. For
every test token the meta row was rewritten by my own page view (section 2
item 4). [C] `HOLDER_DURABLE_TRUST=off` and `HOLDER_HYDRATE=0` in the
production manifest.

This answers the README's open question "why `holder_book_meta.complete`
stays 0 for a token whose `/status` says complete": status is about trade
history, and with hydrate and durable trust both off, only a finished walk
ever sets `complete`, which has happened for 2% of tokens.

Impact on fix 8: serving `holder_state` "flagged as partial" serves a book
the system has refused to vouch for on 98% of tokens. For a silent token
balances can still move by transfer. A cheap truth source exists: one
`getTokenLargestAccounts` RPC call returns the real top 20 holders for any
mint, and a dead token's answer can be cached for hours. Use that for the
top of the list and `holder_state` for the tail, with an "as of" stamp.

Also: tokens that never graduated and have few trades report holders
`"untracked"` and serve 0 holders [P, three test tokens:
`F7tvE1...`, `6pHyGp...`, `HcNUm2...`], while `holder_state` has 8, 1 and
13 owners for them.

### 5.6 `/liquidity` is empty because the table is three days old

This settles a README open question. [P] `pulse.liquidity_events` holds
26,333 rows for 16,390 tokens, from 2026-11-19 18:43 to now. Every token
that stopped trading before 19 Nov has no rows by construction. It is not a
read bug. It needs either a backfill or an honest "liquidity history starts
19 Nov 2026".

### 5.7 There is no historical SOL/USD series to price old bars

[P] `pulse.sol_usd_minute` holds 50,362 rows covering 2026-09-22 to
2026-10-29 and has not grown since. USD candles exist only from late
September. So an old token's chart in USD mode can only be SOL bars times
today's rate (4.9). That is acceptable if labelled, but the README's
suggestion of a server-side "SOL x price" fallback has no price history to
use for anything before 22 Sep, and none after 29 Oct from this table.
Whether anything should still be writing it is an open question (7).

### 5.8 Tokens silent 8 to 30 days (1,175,079 tokens)

Evidence from four test tokens in the band [P]:

- The card is already gone from memory (`found: false`). This starts much
  earlier than 8 days: a token silent 3 days (`BbTTSAA...`) was already
  cold. [C] `holder_reconciler.rs:70` (1 hour off-page), `registry/mod.rs:2678`.
- Header: correct from the 30-day metrics, apart from the zero bug (5.2).
- Tape: correct through the anchored fallback, unless the summary's
  `last_ts` is stale (4.2).
- Chart: the default `res=1` window (1,000 minutes) is empty; `res=60`
  returns 1 or 2 bars; count mode's first page (7 days) is empty and bars
  appear on page 3 to 5. [C] The frontend ladder stops at 5 minutes
  (`adaptive-terminal-resolution.ts:56`), a reach of 6.9 days at 2,000
  bars, so the bars the server would serve are never asked for. The README
  says this band "falls to a retryable error path" [I]. Neither team has
  traced it in a browser.

Consequence for the plan: the anchor must be used for every token that is
not in memory, not only for tokens silent more than 30 days.

### 5.9 Sub-minute resolutions on an old token return an empty window with no flag

[P] `res=1S` on the minute my dead token was most active returns `from`
equal to `to`, `count: 0`. `candles_1s` is deleted at 30 days. [C] The
frontend's default for a token with no density signal is `1S`
(`adaptive-terminal-resolution.ts`, reported by my frontend pass). The
anchor fix must also choose a resolution that fits the token's life (first
to last trade), and the ladder needs 15m, 1h, 4h and 1D for cold tokens.

### 5.10 The 13-month deletion has a date

The README leaves this as "worth deciding later". [P] Today only 1,049
tokens last traded before the oldest `candles_1m` partition (202510). But
the June 2026 cohort (472,165 tokens) loses its chart when partition 202606
drops in July or August 2027, and July's 829,306 a month after. The whole
13 months of `candles_1m` is 8.5 GiB. Removing the TTL costs a few GiB a
year and is the reason a daily candle table is not needed. Decide now.

### 5.11 Other launchpads and graduated tokens

[P] From the test set:

- `meteora_damm_v2_native` tokens (17 days silent): cold card has a price
  but `"creator": ""`. 127,016 cards have no creator.
- `meteora_dbc` (73 days silent): same as pump.fun, a card with no price.
- Non-pump tokens silent 90 days or more: 404, like pump.fun.
- Graduated tokens: the cold card carries `phase: migrated` and the main
  pool, but `/pulse/token/{mint}/pools` returned `{"pools":[]}` for a token
  graduated to pumpswap whose `/marks` shows the migration event.

No launchpad behaved better or worse than pump.fun on the core failure.

## 6. My independent design (Phase 1, before reading the README)

Three principles:

1. A token page is anchored on the token's last activity, never on now.
2. One durable row per token answers the header and gives every other read
   its anchor.
3. "Empty" is a proof. Every response says what range was looked at and why
   it stopped.

What I would have built, in order:

1. A durable per-token state row (first trade, last trade, last price, last
   liquidity, lifetime counts), fed from trades, backfilled for the tokens
   that predate it. Header for a cold token is last price times supply,
   labelled "last traded on ...". Never emit zero for unknown.
2. A card for every traded token; no 404 for a mint that has trades.
3. Chart: stop gating reads by day-level trust (serve stored bars with a
   quality flag, or distrust per token and day). Replace count mode's 7-day
   steps on the 1m rung with one `WHERE mint = ? AND ts < ? ORDER BY ts DESC
   LIMIT n`. Return the last bar time on an empty window. Keep `candles_1m`
   instead of deleting at 13 months.
4. Tape: use `mint_daily` as the index of which day-partitions hold the
   token's trades and read exactly those days from `trades`. No 30-day
   refusal.
5. A response contract on every route (state, range looked at, range that
   has data, reason). Failures are not empty `200`s.
6. `/open` returns card, anchored candles, tape and holders in one response
   for a cold token; the frontend picks a resolution that fits the token's
   life.
7. Holders "as of" with a refresh.
8. Skip raw probes for tokens `mint_daily` says are silent.

How it differs from the README:

- **Same core.** Anchor on the token, read the last close for the header,
  per-token trust, honest empties. The README's "token anchor point read"
  under section 7 is my item 1.
- **Anchor source.** I built on `mint_daily` and `candles_1m_last_close`
  because I had measured the summary table's gap before choosing. This is
  the one difference that changes the outcome.
- **Tape.** The README widens the window blindly (1 h, 1 d, 7 d). Reading
  the exact days from `mint_daily` is cheaper and has no horizon.
- **Count mode.** The README raises the span cap (fix 12). I would also
  drop the stepping for the 1m rung, since the sort key already makes
  "newest n bars before t" a single short read.
- **Where I was wrong.** My Phase 1 notes said history before 1 Oct was
  unreachable by any request. The README is right that an aimed window
  works; what is unreachable is paging back from now, and any window that
  touches 27 to 30 Sep (4.8).
- **Re-sorting `trades`.** In Phase 1 I kept a mint-ordered cold tier as a
  second-stage option. After measuring (4.5, 4.12) I agree with the README:
  not now. See 7.3.

## 7. Recommended plan

One merged list. "R n" is the README's fix number.

| # | Fix | Source | Change from the README, and why |
|---|---|---|---|
| 1 | Operator verdict (or re-seed) for 27 to 30 Sep, after confirming the repairs are complete. Needs a go-ahead; it writes to production | R "quick relief" | Promoted to first. It is the only step that helps today and it removes the 200,062-token hole (4.8) before the anchor ships |
| 2 | Alert on newest trust verdict older than 25 days; alert on any untrusted day | R11 (half) | Moved up. It is cheap and the slack is live now |
| 3 | Token anchor: one point read returning first bar, last bar, last close and last trading day, built on `candles_1m_last_close` and `mint_daily`. Serve it on `/open` and `/first-candle` | R1 + R7 "do small" | Source changed from `mint_price_summary`, which is missing 1.88M tokens and has a stale `last_ts` (4.1, 4.2) |
| 4 | Frontend: aim the first window at the anchor for every token not in memory; choose resolution from the token's life; extend the ladder to 15m, 1h, 4h, 1D; never open a cold token at 1S; pass `last_trade_ts` to the chart | R1 + R2 | Adds resolution choice and the 8 to 30 day band (5.8, 5.9). Without it the anchored request can still be empty |
| 5 | Trust per day and token; re-judge when a repair finishes; a window that spans an untrusted day still serves the trusted days on both sides; `exhausted` only at the anchor's first bar | R3 | Ships with 3 and 4, not after. Adds the spanning-window rule (5.3) |
| 6 | Cold header from `candles_1m_last_close`; never emit a non-positive price; label the price with its date; market cap only when supply is resolved | R4 | Adds the zero guard (5.2) and the label. Today's SOL rate applied to a months-old price must be visible as such |
| 7 | Backfill: `token_card` for 2.42M tokens, `mint_price_summary` from `candles_1m`, supply. Until done, build a minimal card from `creates` and the anchor instead of returning 404 | R7 | Four times larger than stated (4.3) and moved up: without a card the frontend has no header and no chart veto, so fixes 3 to 6 are invisible for 2.4M tokens |
| 8 | Reason on every empty answer; 503 on failure; `/status` reports what the page can show | R6 | Adds `/status` (4.11) |
| 9 | Tape: read the token's newest trading days, taken from `mint_daily`, with no horizon; cache; limit concurrent blob reads | R5 | Exact days instead of blind widening; anchor not taken from the summary (4.2) |
| 10 | Before any raw `trades` probe, ask `mint_daily` whether the token traded in the window. Point the three slow raw scans at the summary tables | new + R10 | Removes the dead-token amplifier (5.4) before old tokens become popular |
| 11 | Canary on random old tokens, sampled from `mint_daily`, stratified (see section 8) | R11 (half) | Sampling source changed, or it cannot see the tokens most at risk |
| 12 | Holders: real top 20 from `getTokenLargestAccounts`, cached; `holder_state` for the tail, stamped "as of" | R8 | `holder_state` alone is unvouched for 98% of tokens (5.5) |
| 13 | Single-query count mode on the 1m rung; raise the span cap for 1h and 1D | R12 | Extended. 5 to 8 empty round trips become one |
| 14 | Remove the 13-month TTL on `candles_1m` | README "decide later" | Decided now: 8.5 GiB per 13 months, first large cliff mid-2027 (5.10) |
| 15 | Liquidity: backfill `liquidity_events` or state the start date in the response | new | 5.6 |
| 16 | Move recent `trades` back to local disk only if blob p99 is still a problem after 9 and 10 | R9 | Demoted and resized: 218 GiB, not 130; the cache already works (4.5, 4.6). After anchoring, a cold read touches a few day-partitions |

Nothing in the README's list should be dropped outright. The second half of
R9 ("attach `blob_cached`") should be replaced by "find and review the
cache size limit".

### 7.1 Would any fix cause a new problem?

- **Load on blob (R5, R8, tape and holders).** Bounded if reads are aimed
  by `mint_daily`: measured 44 ms per day-partition, 0.3 million rows. The
  risk is the blind widening in R5 and the existing negative probes (5.4).
  Put a small semaphore on cold reads and add step 10 first.
- **Cache staleness (R5 "cache the result").** Safe for a token with no
  trades since the cached answer; key the cache on the anchor's last-trade
  time so the first new trade invalidates it. A fixed TTL alone would show
  a stale tape on a token that wakes up.
- **Wrong prices (R4).** The last close is in SOL and may be months old.
  Multiplying by today's SOL rate gives a number that never existed. Show
  the date. Guard against non-positive values (5.2). Tokens priced in a
  quote other than SOL need the quote-aware path the cold card already has.
- **Thundering herd.** The canary (R11) and any backfill (R7) must be rate
  limited; both walk exactly the tokens whose reads hit blob.
- **Operator verdict.** Trusting a day that is in fact short would serve
  incomplete candles as final for the 13 short tokens. Check the repair
  queue for those tokens first, as the README says.

### 7.2 Is the order right?

Mostly. Two changes matter: R3 must move up beside R1 (4.8), and R7 must
move up because a 404 hides every other fix for 2.4 million tokens. R11's
alert should not wait behind ten other items.

### 7.3 Were they right to reject the re-sort and the daily candle table?

**Re-sort of `trades` by mint: yes, for now.** [P] The bloom filter selects
755 of 54,823 marks for one token over 19 blob days, and a repeat read is
served from cache in 194 ms. Page-sized reads (tape, a few days) do not
need a re-sort. The caveat: cost grows with days scanned, not with the
token's rows, so a lifetime read of a token active on 300 days still reads
on the order of 100 million rows. Those are the scans in README 5.8, and
R10 removes them by using rollups. If any user-facing route still needs a
lifetime raw read after R10, revisit: the cheaper form is a mint-ordered
cold tier written when parts leave local disk, not a rewrite of all 476 GiB.

**Daily candle table: yes,** provided step 14 is taken. The only job a
daily table would do that `candles_1m` cannot is survive the 13-month
delete.

## 8. Does the definition of done prove the fix?

Not yet.

| README check | Problem | Better check |
|---|---|---|
| Canary of 100 random tokens silent more than 30 days gets bars on the first chart request, for tokens with rows in `candles_1m` | If sampled from `mint_price_summary` it never draws the 1.88M tokens most at risk. A server request that returns bars does not prove the page draws them: the frontend chooses the resolution and window, and no browser trace exists | Sample from `mint_daily`, stratified: silent 8 to 30 days, 30 to 90, over 90, last trade on a formerly untrusted day, no card row, non-pump, graduated. Run it through the real page in a headless browser and assert the chart has bars, in both SOL and USD mode |
| Cold header shows a price for at least 99% of dormant tokens | The source table covers 97.5 to 98.9% (4.4). A price of 0 would pass | At least 97% from the stored close, the rest from a bounded raw read; price is positive; the response carries the price's date. Add: market cap shown where supply is resolved, and a target for supply coverage (44% today) |
| `/trades` returns the last trades or an explicit reason | Fine | Add: the returned trades match `mint_daily`'s last trading day |
| No route returns `200` with an empty body for a refused or failed read | A canary cannot observe this | A metric counting empty answers by reason, with "unknown" alerting; a fault-injection test that times out ClickHouse and expects 503 |
| No untrusted day older than its finished repair | Fine | Add: no window returns fewer bars than the same range split into two requests (catches 5.3) |
| missing | | No 404 from `/pulse/token/{mint}` for any mint present in `mint_daily` |
| missing | | `exhausted: true` is never returned above the token's first bar |
| missing | | Opening 100 dead tokens causes no raw `trades` probe with zero result rows (5.4) |

## 9. Open questions

| Question | What would settle it |
|---|---|
| By what path are blob reads cached when the `cold` volume lists disk `blob`? What is the cache size limit? | The ClickHouse server config (`k8s/frankfurt/data/clickhouse.yaml`) and `system.filesystem_cache_settings` |
| Are the repairs for 27 to 30 Sep complete? The README says the queue is all `done`; I saw 1,125, 506, 1,674 and 267 queue rows but did not read their status | `SELECT day, status, count() FROM pulse.candle_repair_queue WHERE day BETWEEN 20260927 AND 20260930 GROUP BY day, status` |
| Is `holder_state` accurate for silent tokens? | Compare its top 20 with `getTokenLargestAccounts` for 50 dormant tokens |
| How many tokens get a zero price on the cold card? | Count cold cards served with `price_usd = 0` from logs, or add a counter |
| Is `mint_price_summary.last_ts` meant to exclude unpriceable trades? | The view definition (`SHOW CREATE pulse.mint_price_summary_mv`) |
| Does the frontend draw an old token once the server returns bars to an anchored request? | A browser trace. Neither team has one |
| Is `CANDLE_FORMULA_EFFECTIVE_SINCE_UNIX` really 2026-11-22, and do cascade days get verdicts from 23 Nov? | The constant in `candle_trust.rs`; a verdict for 23 Nov appearing on 24 Nov |
| What moved `trades` to blob, and when? | Azure blob creation times on the parts, or ClickHouse server logs for 11 to 14 Nov |
| Should `sol_usd_minute` still be written? It stopped on 2026-10-29 | The writer in code and whether anything reads the table |
| Are the candles for 18 to 23 Aug complete? Code comments record them as 5 to 12% folded in September; `candle_day_trust` shows them trusted now | Compare `candles_1m` trade counts with `mint_daily` for those days |
| The roughly 300 thousand cardless tokens with no `creates` row: where does their name and symbol come from? | Sample 20 and check on-chain metadata |

## Appendix: how to repeat each check

### Test tokens (chosen from `pulse.mint_daily`)

| Band | Mints |
|---|---|
| Active | `7CLBRXBp534WyZfgMDnR3E4VyedeHVPFQe3P1EHDpump`, `4jtGQtpb1PNZ1N97HSPegDhXQEXhztUs5gokKSZCPUMP`, `bvvCWHiMXukKT6KGEHoQvRVMHE77ANTZv9c9jtVpump` |
| Silent 1 to 7 days | `Gp1N813S2hKJxmNgYnByctir3DWYx9fveeAwb3JNhruE`, `BbTTSAA6arzGXt9jptoTKz2tCKDaiovv6MA5QG7Hpump`, `CNjPFk82Rd9c1w7KZhRRSmuy4Su94b9qAdhzxV8Fpump` |
| Silent 8 to 29 days | `C2aCQp3iJ7ZvGWPcnXYnoC4TcoZ45LVs7TvmFV8bf3n7`, `7CsPtjBwbAdZUtrsxNPeiR7Zx59L14VYZ6GryrPRpump`, `2cp6qTwkF7pbdLzW1jFjXnbe88HL2E98HH6FGmF5ocuU`, `HcNUm2CQxnNMqiyjP4excD2VWvYyXjLeMk31D2zYpump` |
| Silent 30 to 59 days | `4dtkNfX8DvBMV2JWkbULn8UusWj58NZbUsKoAEmBpump`, `58E8e4Ytwixf8jyn6Ye9dQUB5krFkN472mnaUa2spump`, `CCWvacbHWLfNuvNYjA3VsTtGNPqti6JBjLK9rYwSpump`, `F7tvE1ixid9U7UzzZeYkC3XKRGSVnaGXgwKU4z5epump` |
| Silent 60 to 89 days | `JXdKxjALxaPwYTH4uYmX8u8BFdvJDcHm8fF4G9gpump`, `8hXoioy2Yn8U6T1MFJoKg1T1VdxhE1AYP5dJrpvFpump`, `2itpybj2Ee2ceDChsyqk5PS3XpWU4SKGY4JkREzKSQMd`, `7UNpVjgVtGn15rRT7Lh42sSqNtg3Eq5Y7eBhqxBUpump` |
| Silent 90 days or more | `DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump`, `5xMtxogUHYbrQAErgGb83F5zY16d3Nbae9TTket69bkz`, `GvXX6cqYGaZMjQm89rtYoMiEaWQfqtk843RtpCh87Hnq`, `6pHyGpVhcqRj64i4cVjVsfebdsbJTzTXN7znBstMpump` |
| README's token | `2EmpacsA5czi6MKS9QKkbkoAAZdbyN5KQktcqzpEpump` (WOTF) |

### Endpoints

Base `https://franktrench-pulse.trenchers.ai`, header `User-Agent:
audit-probe/1.0`. First responses were recorded; half the tokens were opened
through `/open` first and half through the individual routes first.

```
/terminal/{mint}/open
/terminal/{mint}/candles?res=1
/terminal/{mint}/candles?res=1&limit=300            (then follow next_before)
/terminal/{mint}/candles?res=1&limit=300&unit=usd
/terminal/{mint}/candles?res=1D&limit=300
/terminal/{mint}/candles?res=60
/terminal/{mint}/candles?res=1S&limit=300
/terminal/{mint}/candles?res=60&from={unix}&to={unix}   (aimed windows, 4.8)
/terminal/{mint}/candles?res=1&with_usd=1&from=..&to=..
/terminal/{mint}/trades?limit=50
/terminal/{mint}/holders
/terminal/{mint}/top-traders
/terminal/{mint}/snapshot
/terminal/{mint}/status
/terminal/{mint}/first-candle?res=1
/terminal/{mint}/marks
/terminal/{mint}/liquidity
/terminal/{mint}/dev-tokens
/pulse/token/{mint}
/pulse/token/{mint}/pools
```

Result summary per band [P]:

| Band | `/open` card | Default chart | Count mode page 1 | Tape | `/pulse/token` |
|---|---|---|---|---|---|
| Active | live card with price | bars | bars | 10 to 50 | 200 |
| 1 to 7 days | live or cold with price | 0 to few | bars | 43 to 50 | 200 |
| 8 to 29 days | cold with price (one with price 0) | 0 | 0 | 50 (one 0) | 200 |
| 30 to 59 days | cold, no price | 0 | 0 | 0 | 200, no price |
| 60 to 89 days | cold, no price | 0 | 0, exhausted at 1 Oct | 0 | 200, no price |
| 90 days or more | no card | 0 | 0, exhausted at 1 Oct | 0 | 404 |

All responses took 0.28 to 0.66 s. Nothing is slow; the page is blank
because of bounded windows and missing rows.

### SQL (ClickHouse `pulse`, read-only)

Universe and coverage (4.1, 4.3, 4.4). Run one `IN` set at a time; all
three together exceed the memory limit:

```sql
SELECT toYYYYMM(last_day) AS last_month, count() AS mints,
       countIf(mint IN (SELECT mint FROM pulse.mint_price_summary)) AS in_summary
FROM (SELECT mint, max(day) AS last_day FROM pulse.mint_daily GROUP BY mint)
GROUP BY last_month ORDER BY last_month;
-- repeat with pulse.token_card WHERE chain='solana',
-- pulse.candles_1m_last_close, pulse.creates
```

Silence bands and the untrusted-day population (4.8, 5.3, 5.8, 5.10):

```sql
SELECT countIf(last_day BETWEEN '2026-09-27' AND '2026-09-30') AS last_on_untrusted_days,
       countIf(last_day < '2026-09-27')                        AS last_before_0927,
       countIf(last_day >= today() - 30 AND last_day < today() - 7) AS silent_8_30d,
       countIf(last_day < today() - 30)                        AS silent_gt30d,
       countIf(last_day < '2025-10-01')                        AS older_than_candles_1m,
       count()                                                 AS all_mints
FROM (SELECT mint, max(day) AS last_day FROM pulse.mint_daily GROUP BY mint);
-- 200062 | 3433391 | 1175079 | 4754538 | 1049 | 6459003
```

Trust verdicts (section 2 item 3, section 3):

```sql
SELECT day, trusted, source, detail, toDateTime(intDiv(version,1000)) AS judged_at
FROM pulse.candle_day_trust WHERE day BETWEEN 20260924 AND 20261003 ORDER BY day, version;
SELECT * FROM pulse.candle_day_trust ORDER BY version DESC LIMIT 12;
```

One token across the summary tables (4.2, 5.2):

```sql
SELECT 'summary', toString(max(last_ts)), toString(min(first_ts)) FROM pulse.mint_price_summary WHERE mint = '{mint}'
UNION ALL SELECT 'last_close', toString(max(last_ts)), toString(argMaxMerge(last_close)) FROM pulse.candles_1m_last_close WHERE mint = '{mint}'
UNION ALL SELECT 'mint_daily', toString(max(day)), toString(min(day)) FROM pulse.mint_daily WHERE mint = '{mint}'
UNION ALL SELECT 'trades_marks', toString(max(block_time)), toString(min(block_time)) FROM pulse.trades_marks WHERE mint = '{mint}'
UNION ALL SELECT 'candles_1m', toString(max(ts)), toString(min(ts)) FROM pulse.candles_1m WHERE mint = '{mint}';
```

Cost of a cold per-token read and proof of the cache (4.5, 4.12). Run the
first statement twice, then read its two rows from the log:

```sql
SELECT toDate(block_time) AS d, count() AS n, max(block_time) AS b
FROM pulse.trades
WHERE mint = 'DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump'
  AND block_time >= toDateTime('2026-07-28 00:00:00')
  AND block_time <  toDateTime('2026-08-16 00:00:00')
GROUP BY d ORDER BY d;

SELECT event_time, query_duration_ms, read_rows,
       ProfileEvents['SelectedMarks'] AS marks, ProfileEvents['SelectedMarksTotal'] AS marks_total,
       ProfileEvents['ReadBufferFromAzureBytes'] AS azure_bytes,
       ProfileEvents['CachedReadBufferReadFromCacheBytes'] AS cache_bytes,
       ProfileEvents['CachedReadBufferCacheWriteBytes'] AS cache_write_bytes
FROM system.query_log
WHERE event_date = today() AND type = 'QueryFinish'
  AND query LIKE '%DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump%' AND query LIKE '%2026-08-16%'
  AND query NOT LIKE '%query_log%'
ORDER BY event_time;

SELECT cache_name, count(), round(sum(size)/1073741824,2) AS gib FROM system.filesystem_cache GROUP BY cache_name;
```

What one dead-token open runs (section 2 item 2):

```sql
SELECT event_time, query_duration_ms, read_rows, round(read_bytes/1048576,1) AS mb,
       ProfileEvents['ReadBufferFromAzureBytes'] AS azure_bytes, substring(query, 80, 150) AS q
FROM system.query_log
WHERE event_date = today() AND type != 'QueryStart' AND has(tables, 'pulse.trades')
  AND query LIKE '%{mint}%' AND event_time BETWEEN '{open time}' AND '{open time + 1 min}'
ORDER BY event_time;
```

Per-shape cost today (compare with README 5.8):

```sql
SELECT substring(replaceRegexpAll(query, '\\s+', ' '), 1, 150) AS q, count() AS n,
       round(quantile(0.5)(query_duration_ms)) AS p50_ms, round(quantile(0.99)(query_duration_ms)) AS p99_ms,
       round(avg(read_rows)) AS avg_rows, round(avg(read_bytes)/1048576) AS avg_mb,
       countIf(exception_code != 0) AS errs
FROM system.query_log
WHERE event_date = today() AND event_time >= now() - INTERVAL 6 HOUR
  AND type IN ('QueryFinish','ExceptionWhileProcessing') AND query_kind = 'Select'
  AND has(tables, 'pulse.trades') AND (query LIKE '%mint = %' OR query LIKE '%mint IN%')
GROUP BY normalized_query_hash, q ORDER BY n DESC LIMIT 25;
```

Measured in that window: mint-sorted point reads (`candles_1m`,
`candles_1s`, `mint_daily`, `mint_price_summary`, `coverage`) p50 4 to 20 ms;
tape reads on `trades` p50 70 to 180 ms, p99 0.9 to 5 s with 5 s timeouts;
max-price scan p50 4.7 s, p99 21.6 s, 23.8 million rows on average.

Storage (4.6, 4.7, 5.5, 5.6, 5.7):

```sql
SELECT disk_name, round(sumIf(bytes_on_disk, partition >= '20260923')/1073741824,1) AS gib_last_60d,
       round(sum(bytes_on_disk)/1073741824,1) AS gib_all, min(partition), max(partition)
FROM system.parts WHERE database='pulse' AND table='trades' AND active GROUP BY disk_name;

SELECT partition, disk_name, count(), round(sum(bytes_on_disk)/1073741824,2) AS gib, max(modification_time)
FROM system.parts WHERE database='pulse' AND table='trades' AND active AND partition >= '20261025'
GROUP BY partition, disk_name ORDER BY partition, disk_name;

SELECT count(), uniqExact(mint), min(block_time), max(block_time) FROM pulse.liquidity_events;
SELECT min(minute), max(minute), count() FROM pulse.sol_usd_minute;
SELECT count() AS mints, countIf(c = 1) AS complete
FROM (SELECT mint, argMax(complete, ver) AS c FROM pulse.holder_book_meta GROUP BY mint);
SELECT mint, argMax(complete, ver), argMax(holders_est, ver), argMax(as_of, ver), argMax(covered_through_slot, ver)
FROM pulse.holder_book_meta WHERE mint IN ({mints}) GROUP BY mint;
```

Cards (section 3):

```sql
SELECT count() AS cards, countIf(sr = 1) AS supply_resolved,
       countIf(nm = '' AND sy = '') AS no_name_symbol, countIf(cr = '') AS no_creator
FROM (SELECT mint, argMax(supply_resolved, ver) AS sr, argMax(name, ver) AS nm,
             argMax(symbol, ver) AS sy, argMax(creator, ver) AS cr
      FROM pulse.token_card WHERE chain = 'solana' GROUP BY mint);
-- 4506454 | 1964235 | 255691 | 127016
```

### Code references

Backend, `crates/st-indexer/src/` at `dd372dd7fb`:

- `http_server.rs:924` (`DEFAULT_CANDLE_BARS = 1000`), `:929`
  (`MAX_CANDLE_RETENTION_SPAN_SECS = 32 days`), routes at `:12131-12177`.
- `terminal/candles.rs:91` (`MAX_CANDLE_BARS = 2000`), `:1224`
  (`DEFAULT_MV_FLOOR_DAYS = 28`), `:1289` (`DEFAULT_MV_MAX_FLOOR_DAYS_1M =
  365`), `:1605` (`plan_candle_route`), `:1668` (`trusted_run_start`).
- `terminal/candles/page.rs:97`, `:101` (1-day and 7-day steps), `:166`
  (`served_floor`), `:230` (`page_is_exhausted`).
- `terminal/first_candle.rs:100` (`served_floor_for`).
- `candle_trust.rs:1099` (`short_mints`), `:1226` (`next_day_to_verify`),
  `:1268` (verdict rule).
- `terminal/trades.rs:839`, `:871` (720-hour anchored horizon).
- `search_ch.rs:1021`, `:1194`, `:1346` (30-day metrics, dormant plan).
- `terminal/traders.rs:540` (comment about a 90-day TTL that production
  does not have).
- `holder_reconciler.rs:70`, `registry/mod.rs:2678` (card eviction).
- `k8s/frankfurt/apps/st-indexerd.yaml`: `HOLDER_HYDRATE=0` (`:495`),
  `HOLDER_DURABLE_TRUST=off` (`:569`), `CH_TRADES_MINT_ORDERED=0` (`:891`),
  `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX=1787011200` (`:1550`),
  `TERMINAL_CANDLE_1M_READ=1` (`:1710`); no `TERMINAL_CANDLE_MV_FLOOR_DAYS*`,
  `TERMINAL_TRADES_*` or `CARD_*` pins.

Frontend, `src/lib/` at `03ffa3eec`:

- `terminal-open-prefetch.ts:487` (`seedOpenColdCard`).
- `tradingview/terminal-trade-density.ts:95-105` (density from the snapshot
  card's `last_trade_at`).
- `tradingview/terminal-history-floor.ts:99`, `:125`, `:137`, `:397-420`.
- `tradingview/adaptive-terminal-resolution.ts:56` (ladder `1S, 15S, 1, 5`),
  `:115`.
- `tradingview/pulse-candles.ts:53-66` (SOL x rate below `usd_from`),
  `:1624` (2,000-bucket cap).
- `tradingview/trenchers-datafeed.ts:2118-2189` (absence proof and the
  `cardContradictsAbsence` veto).

Not re-verified by me (taken from my code-reading passes, tagged where
used): the frontend's "No trades yet" render path end to end, the registry
eviction details, the write triggers of `token_card`, and the manifest pin
`CH_MINT_PRICE_SUMMARY_BACKFILL=0`.
