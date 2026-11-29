# Progress log: fixing old-token fetch

What has been done so far, newest state first. Updated whenever something
changes. For the reasoning see `README.md`; for the independent review see
`REVIEW.md`.

Last updated: 2026-11-23.

## Where we are right now

Checked 2026-11-23 evening. Production `st-indexerd` runs image
`efe8bfe60a` (deployed 13:23 UTC), pod ready, 0 restarts.

**What a user sees today.** An old token now opens with its chart, its last
trades, a dated last price, fees and liquidity. Confirmed by the user on
trenchers.ai ("we are getting all the token's chart and trade"). This
morning the same page was blank.

| Step | What | State |
|---|---|---|
| Research and independent review | | Done |
| 1 | September trust restoration | **Done, verified on production** |
| 1b | Verifier counts a duplicated trade once (st#4825) | **Done, verified on production** |
| 2 | Trust alerts; the slack alert phones on-call (st#4824) | **Live**; pager call not yet exercised |
| 3 | Minimal card instead of 404 (st#4840) | **Done, verified**. Card backfill coded, switched off, not run |
| 4 | Token anchor (st#4821) | **Done, verified on production** |
| 5 | Trust per token and day (st#4841) | **Live**, harmless so far; per-mint flag off; new paths never exercised |
| 6 | Chart opens on the token's own history (fe#13228, #13242, #13241, #13250) | **Done, confirmed by the user on trenchers.ai** |
| 7 | Header price from the stored last close, never zero (st#4839) | **Done, verified on production** |
| 7b | Cold card: ATH, fees, liquidity (st#4855) | **Done, verified on production** |
| 7c | Header rendering: dash not `$0`, minimal-card price, "as of" date (fe#13259) | **Done, confirmed by the owner on trenchers.ai** |
| 7d | Minimal-card price on `/pulse/token` (st#4864) | **Done, verified on production** |
| 9b | Trades table paging, empty and error states, search dash (fe#13301) | **Live on production**; needs a logged-in look |
| 9 | Trades table for old tokens (st#4856) | **Done, verified on production** |
| 8, 10 to 15 | Honest empties everywhere, cheaper dead-token opens, holders, canary, candle expiry, paging, liquidity history | Not started |

Nothing is running in the background. The four backend PRs of the 2026-11-24 round are live on production (image `715d18e1a3`); fe#13415 is still open.

## Waiting on a person

1. **Promote fe#13259 to `main`.** It removes the last `$0` values in the
   header and adds the price date. `dev`'s test run is red from two
   bot-card tests unrelated to this work; they may block the promotion.
2. ATH decision: taken 2026-11-24, ATH matches the chart (TRE-11009 in
   progress).
3. **Approval needed: reopen the ATH gate** (`ATH-GATE-CLOSED.md`): drop
   a view and a column, restart the indexer, then a day-long automatic
   refold. It stops 4 to 8 TiB of raw scans a day.
4. **Approval, later:** the card backfill (about 2.09M rows, 40 to 60
   minutes, a leader restart; staging first) and removing the 13-month
   candle expiry.
5. **Decide** whether the standing-untrusted-day alert should also phone.
6. **Reassign** Linear issue TRE-10797 if needed.

## Pull requests

| PR | Linear | Step | Merged to `main` | On production |
|---|---|---|---|---|
| [st#4821](https://github.com/TrenchersAI/solana-terminal/pull/4821) | TRE-10798 | 4, token anchor | Yes | Yes, verified |
| [st#4825](https://github.com/TrenchersAI/solana-terminal/pull/4825) | TRE-10801 | 1b, verifier fix | Yes | Yes, verified |
| [st#4824](https://github.com/TrenchersAI/solana-terminal/pull/4824) | TRE-10799 | 2, trust alerts | Yes | Yes |
| [st#4839](https://github.com/TrenchersAI/solana-terminal/pull/4839) | TRE-10852 | 7, header price | Yes | Yes, verified |
| [st#4840](https://github.com/TrenchersAI/solana-terminal/pull/4840) | TRE-10853 | 3, minimal card + backfill lane | Yes | Yes, verified |
| [st#4841](https://github.com/TrenchersAI/solana-terminal/pull/4841) | TRE-10851 | 5, trust per token | Yes | Yes |
| [st#4855](https://github.com/TrenchersAI/solana-terminal/pull/4855) | TRE-10870 | 7b, ATH, fees, liquidity | Yes | Yes, verified |
| [st#4856](https://github.com/TrenchersAI/solana-terminal/pull/4856) | TRE-10869 | 9, trades table | Yes | Yes, verified |
| [fe#13228](https://github.com/TrenchersAI/trenchers_fe/pull/13228), [#13242](https://github.com/TrenchersAI/trenchers_fe/pull/13242), [#13241](https://github.com/TrenchersAI/trenchers_fe/pull/13241), [#13250](https://github.com/TrenchersAI/trenchers_fe/pull/13250) | TRE-10850 | 6, chart | Yes | Yes, confirmed by the user |
| [fe#13259](https://github.com/TrenchersAI/trenchers_fe/pull/13259) | TRE-10871 | 7c, header rendering | **No, `dev` only** | No |

All worktrees belong to merged PRs and can be removed:
`wt-token-anchor`, `wt-verifier-dedup`, `wt-trust-alerts`, `wt-cold-price`,
`wt-missing-cards`, `wt-trust-per-mint`, `wt-old-tape`, `wt-cold-header`,
`wt-fe-chart-anchor` (all under `/home/anand/TrenchersAI/`).

## Fixes tracker entries

| Fix | State | Check date | Card |
|---|---|---|---|
| Token anchor (st#4821) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmws82cw90y1jqo24wxdwvmd3) |
| Verifier fix (st#4825) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmws958kq0zv3qo24dc6wvlca) |
| Header price (st#4839) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwsw2yt522beqo2475az1ryp) |
| Minimal card (st#4840) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwsvdfak215jqo24uzsto10a) |
| Cold card ATH, fees, liquidity (st#4855) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwt7fufn2kmkqo242f6y5ayr) |
| Trades table (st#4856) | Confirmed working | closed | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwt96ql4017gno230ij09w8c) |
| Chart (fe#13228 and follow-ups) | Open, second attempt; user reports it works; close after one more look at USOH and an active token | 2026-11-28 | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwsxfjy224jeqo24jtf9ipp0) |
| Header rendering (fe#13259) | Waiting, not on production | 2026-11-28 | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwt7r8tr2l1vqo243b0j2isw) |
| Trust alerts (st#4824) | Open: gauges verified, pager call unproven | 2026-11-30 | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmws958xt0zv6qo24lnxd8skl) |
| Trust per token (st#4841) | Open: deployed and harmless, new paths unexercised | 2026-11-30 | [card](https://ops.trenchers.ai/fixes-tracker?fix=cmwsxcjyu24ezqo24wu2ygb26) |

## Timeline

### 2026-11-22: research

- Picked test tokens: active, silent since September, silent since October.
- Traced one token page end to end: storage and tiers, write path, registry
  and cards, every read route, frontend.
- Found the core cause: the data is stored and fast, but every read looks
  back from "now" and never asks when the token last traded. Proof: the same
  dead token returns 0 bars for a window anchored to now and 47 bars in
  0.42 s for a window aimed at its trading week.
- Wrote `README.md` with the findings and a first list of 12 fixes.

### 2026-11-22: independent review

- Wrote `REVIEW_PROMPT.md` and ran a second agent that researched the
  problem on its own before reading ours.
- It confirmed the diagnosis and corrected the plan (`REVIEW.md`):
  - 6.46M traded tokens and 4.75M silent over 30 days, not 4.58M and 3.04M.
  - `mint_price_summary` is missing 1.88M of the oldest tokens, so it cannot
    be the anchor source.
  - 2.42M tokens have no card row, not 597k.
  - Blob reads are already cached.
  - New finds: a cold header can show a price of zero; opening a dead token
    runs about 12 heavy probes; holders are unvouched for 98% of tokens;
    tokens silent 8 to 30 days are blank too.
- Merged both into one 15-step plan (`README.md` section 6).

### 2026-11-23: audit, then implementation

**Read-only audit of the four untrusted September days**

- Ran the verifier's exact two queries from a read-only client inside the
  cluster, one day at a time (21 to 27 s each).
- Result matched the stored verdicts exactly: 77 day/mint keys, 150 trades,
  13 mints under the 99% threshold. List: `evidence/sep27-30-short-mints.tsv`.

**Root cause of the September problem**

- No trade is missing from the candles. All 150 are second stored copies of
  the same trade at a later slot, left by a chain fork re-delivery.
- The verifier counted both copies. The repair worker folds one. So every
  key the repair had rebuilt looked short.
- Consequence: the planned repair was dropped. It would have rewritten
  identical rows and changed nothing. A re-seed was also ruled out.
- The repair worker itself is sound: no special handling of operator jobs,
  and no assumption of daily partitions.

**Step 4, token anchor (st#4821)**

- New module `terminal/token_anchor.rs`. Reads `candles_1m`,
  `candles_1m_last_close` and `mint_daily`; a test forbids
  `mint_price_summary`.
- Additive on `/first-candle` and on a cold `/open`. A failed anchor read
  sets `anchor_unavailable` and never fails the route. Kill switch
  `TERMINAL_TOKEN_ANCHOR=0`.
- Measured on production, read-only: 31 to 80 ms, including a token that
  `mint_price_summary` does not have.
- CI green.

**Step 1b, verifier fix (st#4825)**

- `raw_day_counts_sql` now counts one row per `(signature, event_index)`,
  the lowest-slot copy, searched over the day and its neighbour days with
  the repair's slot bound.
- Checked on production, read-only, against the current candles:

| Day | Short mints before | Short mints after |
|---|---|---|
| 27 Sep | 1 | 0 |
| 28 Sep | 8 | 0 |
| 29 Sep | 1 | 0 |
| 30 Sep | 3 | 0 |
| 2 Oct (trusted control) | 0 | 0 |

- Checked on synthetic rows against the repair's own query: eight cases, all
  agree (same-day pair, pair across midnight both ways, three copies, first
  copy wash dust, distinct trades, unpriced, side pool).
- Cost for one day: 22 s and 190 MiB before; 28 s and 1.3 GiB peak after.
- Runbook example with the stale formula version 101 corrected.

**Step 2, trust alerts (st#4824)**

- Two gauges: slack days before history is lost, and count of untrusted days.
- Slack alert (3 days or less for 6 h): **phones on-call** (`severity:
  critical`, `pager: call`), added on request 2026-11-23. It cannot ring in
  steady state (slack is 5 or 6).
- Standing untrusted-day alert (any for 24 h): warning, no pager. It will
  fire once after deploy until the September days are restored.
- promtool tests pass locally. Open point: a full local alert-rules run
  showed 2 of 97 files failing and it is not yet confirmed they are
  unrelated; the PR's check settles it.

**Step 1, September restoration (prepared only)**

- `RESTORE-SEP-TRUST.md`: pre-flight queries, the four statements, the
  verification, and why it is repeatable, reversible and auditable.
- Pre-flight read on 2026-11-23: all four days untrusted under formula 192,
  watermarks unchanged, no repair or mutation pending.
- Not run.

**Housekeeping**

- Linear: TRE-10797 (parent), TRE-10798, TRE-10799, TRE-10801.
- README updated with corrections, status table, design decisions and
  acceptance criteria.

### 2026-11-22 20:00 UTC (2026-11-23 01:30 IST): September trust restored

- Approved with "go run the four restoration statements".
- Pre-flight passed, then four operator verdicts were appended to
  `pulse.candle_day_trust` (formula 192, each day's current watermark).
  Statements: `evidence/restore-sep-trust-executed-2026-11-22T2000Z.sql`.
- Verified: all four days trusted; untrusted 1m days in the last 365 went
  from 4 to 0.
- User-visible effect, dead test token WOTF: the hourly window 20 Sep to
  1 Oct returns 48 bars (was 0), and count mode ending 30 Sep returns the
  28 Sep bar instead of "end of history".
- Still blank: a window anchored to now. That is the anchor plus the
  frontend change (steps 4 and 6), as expected.
- This holds with today's build. It becomes durable against a later insert
  or a formula change once st#4825 is deployed.

### 2026-11-23 02:34 UTC: all three PRs live on production

- st#4821, st#4824 and st#4825 were merged into `dev`, promoted to `main`
  and deployed (image `55aad8e83b`).
- **Anchor verified:** `/first-candle` for WOTF returns its anchor in 0.71 s
  (`last_trade_day` 2026-09-28); the token missing from
  `mint_price_summary` returns its anchor in 0.35 s; an unknown mint returns
  `anchor: {}`; a cold `/open` carries the same anchor.
- **Verifier fix verified:** since the deploy the verifier wrote 26 verdicts
  with the new query, all trusted, each 5 to 31 s and at most 1.28 GiB.
  Untrusted 1m days in the last 365: 0.
- **The fix was tested by a real event.** A late trade was inserted into
  30 Sep (watermark 22661422 to 23433948), which voided our operator verdict
  for that day. The new verifier judged it again at 04:45 UTC: trusted,
  `short_mints=0`. With the old verifier it would have gone untrusted again.
  27 to 29 Sep still rest on the operator verdicts.
- **Alerts:** slack gauge reads 7, untrusted-days gauge 0, both rules loaded,
  neither firing. The phone call has never fired, so it is unproven beyond
  the route test.
- Fixes tracker: anchor and verifier marked working; alerts snoozed to
  2026-11-30 to watch the gauges for a week.

### 2026-11-23 05:55 UTC: four steps started in parallel

- Linear sub-issues filed: TRE-10850 (step 6), TRE-10851 (step 5),
  TRE-10852 (step 7), TRE-10853 (step 3).
- One background agent per step, each in its own worktree off the latest
  base branch, each delivering a PR that is not merged.
- Rules given to all four: no production writes, no local cargo builds
  (CI compiles), read-only production queries only.
- Steps 7 and 3 both touch `search_ch.rs`; each was told which part it owns
  (existing card's money fields vs. the no-card path) to keep the PRs
  mergeable.

### 2026-11-23: step 6 result (chart uses the anchor)

- fe#13228 into `dev`. The anchor from `/open` is kept per mint for 10
  minutes; the first chart window ends one bucket past the anchor's last
  bar; the opening resolution is chosen from the token's life (1 hour or
  1 day opens at 1m, 8 days at 15m, 4 months at 4h, over a year at 1D).
- An empty capped window is no longer proof of "no history" when a last
  trade is known; an anchored window that is still empty becomes a
  retryable error.
- 27 new unit tests pass, including one that reproduces the old bug
  through the real datafeed. TypeScript compiles. One existing test failed
  in the full local run and passed alone (judged flaky, not confirmed).
- Against the production API, windows aimed at the anchor returned bars in
  about 0.45 s for four dormant tokens.
- **Not checked in a browser** (the terminal needs a login). The riskiest
  part, switching a cold token from 1S to the anchored resolution after
  `/open` answers, has no test with a real chart widget.
- The agent's "active token" check used a mistyped mint, so it proves
  nothing; a live token gets no anchor on `/open` anyway.

### 2026-11-23: step 3 result (missing token cards)

- 2,423,623 traded mints have no card row; 2,092,795 of them have a
  `creates` row and can be backfilled with name, symbol and creator;
  330,825 have none and are mostly dust (median 2 trades).
- Root cause of the gap: the existing card backfill lane planned its work
  from day partitions of `pulse.creates`, but that table has been a single
  partition since migration 0028, so the lane has done nothing. Confirmed:
  `creates` has exactly one partition on production.
- st#4840: a mint with trades but no card row gets a minimal card
  (`minimal: true`) instead of 404; a never-seen mint still 404s. Kill
  switch `TERMINAL_MINIMAL_COLD_CARD`.
- The backfill is in the same PR as a new lane, off unless
  `TOKEN_CARD_BACKFILL_MISSING=1`. About 2.09M rows, 0.6 GiB, 40 to 60
  minutes, and enabling it means restarting the leader indexer (a 4 to 5
  minute handover gap). Not run anywhere, staging included.
- Correction to the agent's report: it said the venue of about 300k mints
  cannot be found because `trades` expires at 30 days. `trades` is never
  deleted (partitions back to 2024-08 on production), so the venue can be
  read from it, bounded by mint and day.

### 2026-11-23: step 7 result (cold header price)

- st#4839: when a cold card has no price, it is filled from the stored last
  close times the current SOL price, with three new fields:
  `price_source` (`last_trade`), `price_as_of_ms`, and `price_status`
  (`priced` or `stale_price`).
- A price that is not positive and finite is never sent; market cap goes
  with it. This guard is not behind the kill switch.
- `/open` adds no read (it reuses the anchor's close); `/pulse/token` adds
  one point read (6 to 12 ms); search adds one batched read (17 to 59 ms
  for 50 tokens).
- Kill switch `TERMINAL_COLD_LAST_CLOSE`.
- The "$0" case from the review no longer reproduces live (its last trade
  aged out of the 30-day window), so that guard is proven by unit tests only.
- Checked: st#4839 and st#4840 merge cleanly with each other.
- Frontend follow-up needed: show "as of <date>" for a stale price, and
  never print a missing price as "$0".

### 2026-11-23: step 5 result (trust per token and day)

- st#4841. Design: the list of short mints lives in the verdict row itself
  (migration 0198 adds a `short_mints` array column to
  `pulse.candle_day_trust`). A day with 1 to 100 short mints is stored as
  untrusted plus the list, so an old binary or a rollback still refuses the
  whole day, as today.
- Per-mint trust is behind `TERMINAL_CANDLE_TRUST_PER_MINT`, default OFF.
- Spanning windows are behind `TERMINAL_CANDLE_TRUST_SPAN`, default ON: a
  window that touches an untrusted day is read as up to 4 trusted runs and
  the withheld range is reported as `trust_cut`. Count mode skips a hole
  instead of saying `exhausted`.
- With no untrusted day (production today) nothing changes; this is argued
  from the code and loop tests, not from a full-handler equivalence test.
- Two existing tests that pinned the old clamp rule now run with the span
  flag off; their expectations are unchanged.
- Gaps the agent named: point readers (mini chart, last close) still refuse
  an excepted day for every mint; a day with exceptions is counted as
  trusted by the untrusted-days gauge, so the standing-day alert will not
  see it; the frontend does not know `trust_cut` yet.
- Checked: st#4841 merges cleanly with st#4839 and st#4840. Migration
  numbers 0196 and 0197 are on other open branches; re-check for a
  collision at merge time.

### 2026-11-23 07:45 UTC: browser check of the merged frontend change: it does not work

- fe#13228 was merged into `dev` (961d1b4bd). `dev.trenchers.ai` needs a
  login, so the check was done with a local build of the merged code in a
  headless browser (login gate skipped locally, never committed), first
  against the dev backend, then against production data.
- Result for WOTF: still "No trades yet", chart stuck at 1S.
- Cause 1: on a cold page load `/open` answers before the chart widget
  exists, so the switch to a coarser resolution has no widget and is never
  retried.
- Cause 2: with that patched locally the chart does move to 15m and fetches
  the right window (183 bars, 12 to 28 Sep), but the bars are not drawn and
  the "No trades yet" label stays. The label is set during the early 1S
  phase, before the anchor has arrived, and is latched per mint.
- Cause 3 (environment): `dev.trenchers.ai` uses the staging backend, whose
  trust verdicts start at 2026-09-27, so a token last traded before that
  cannot show bars there whatever the frontend does. Old tokens can only be
  checked against production data.
- Also seen: the header prints `$0` for price and ATH on a cold token (the
  frontend formats a missing price as zero). Part of the frontend follow-up.
- The Fixes-tracker entry for fe#13228 is marked not working. A follow-up
  agent is fixing it with the browser harness and must see candles in a
  screenshot before opening its PR.
- Lesson: unit tests passed and the preview built; neither showed this.

### 2026-11-23 10:12 UTC: backend steps 3, 5 and 7 live on production

- st#4839, st#4840 and st#4841 were merged to `main` and deployed (image
  `7541a10fc9`). They did not go through staging first.
- Header price verified: `/pulse/token` for WOTF returns a price with
  `price_source: last_trade`, `price_as_of_ms` of 28 Sep and
  `price_status: stale_price`; same for a token silent 30 to 59 days.
- Minimal card verified: DcRF returns 200 with name USOH and
  `minimal: true` (was 404); an unknown mint still 404s.
- Trust per token: migration 0198 applied; chart reads unchanged (WOTF
  20 Sep to 1 Oct still 48 bars, no `trust_cut`); nothing has exercised the
  new paths because no day is untrusted.
- Manual review of the user's production screenshots (taken before this
  deploy): WOTF chart stuck on "Loading full chart", DcRF "No trades yet"
  with no name, header `$0` on both; the active token STONKS fine.

### 2026-11-23: frontend fix that works in a browser (fe#13241)

- Root causes fixed there: the empty label was set before the anchor
  arrived and stayed latched; the fetched bars were not drawn; the
  resolution switch had no widget on a cold page load.
- A parallel fix, fe#13242, landed on `dev` first and touched the same
  import; the conflict was resolved keeping both.
- Browser re-check of the merged branch against production data: WOTF shows
  candles at 15m with real OHLC; an active token opens as before.
- 83 unit tests in the touched files pass; type-check clean. CI on the PR
  was still running at the time of writing.

### 2026-11-23: new finding, re-seeded days go untrusted for a while

- While re-checking, DcRF's chart was empty: the server refused its last
  trading day (15 Aug) and count mode said `exhausted: true`.
- Cause: 14 and 15 Aug had been re-seeded by the 1m backfill at 09:51 and
  09:56 UTC, and a re-seeded day reads untrusted for every token until the
  verifier judges it again. The verdicts came at 10:07 and 10:08, so the
  gap was about 16 minutes. After that DcRF's window returned 6 bars.
- A re-seed is triggered when a new trade lands in an old day's partition.
  Days touched today match the trading days of old tokens that were opened
  during testing, which suggests opening an old token (its history walk)
  causes it. Not confirmed.
- If so, every open of an old token can briefly hide that token's days for
  everyone. The spanning-window change in st#4841 limits the damage to the
  re-seeded day itself; whether it did so here was not captured.
- To do: confirm the trigger, and decide whether a re-seeded day should
  keep serving its previous candles until the new verdict lands.

### 2026-11-23: fe#13241 merged with a red bundle check; size fix fe#13250

- fe#13241 was merged into `dev` while `bundle` and `build` were failing:
  the terminal-chart chunk was 280,160 bytes against a 280,000 ceiling.
  The agent's size fix was pushed after the merge and never reached `dev`.
- fe#13250 carries that one commit (the USD-history note moves out of the
  chart chunk). CI on it is green: build, bundle, lint and test all pass.
- Final agent report for fe#13241: six causes fixed, all seen in a real
  browser. The main one: USD candle history starts 2026-10-06, so in USD
  mode every older bar was fetched and then dropped. Such tokens are now
  drawn in SOL with the USD toggle disabled and a tooltip.
- Browser matrix on production data: dormant, sparse dormant, 17-day
  silent, active, token switching and unknown mint all pass; scroll-back
  partial (not tested on a token with more than 32 days of history).
- Fixes-tracker entry for the chart reopened as a second attempt, check
  2026-11-28.

### 2026-11-23 11:05 UTC: frontend chart fix live on production

- fe#13250 merged; `dev` promoted to `main` (fe#13253); Vercel production
  deployment Ready and aliased to trenchers.ai.
- Confirmed the live bundle contains the fix (a constant that only exists
  in the new code is served from trenchers.ai).
- Backend is on the head of `main` (`7541a10fc9`), pod ready, 0 restarts.
- Live API for the two test tokens: anchors present, WOTF's 15m window
  returns 183 bars, DcRF's 1h window returns 6, WOTF's card carries a dated
  price, DcRF's card is the minimal card.
- Not done: nobody has looked at trenchers.ai logged in since the deploy.

### 2026-11-23 11:20 UTC: three user-visible gaps started in parallel

After the chart fix went live, a side-by-side with a competitor on WOTF
showed what users still see as broken. Three background agents started,
one per item, each delivering a PR into `dev` that is not merged:

| Item | Linear | Repo | Worktree |
|---|---|---|---|
| Trades table for old tokens (step 9): read the token's real last trading days, no 30-day cutoff, honest empty/failed answers | TRE-10869 | solana-terminal | `wt-old-tape` |
| Cold card: fill ATH, global fees and last liquidity from stored data, into the same fields a live card uses | TRE-10870 | solana-terminal | `wt-cold-header` |
| Header rendering: dash instead of `$0` for unknown values, read the minimal card's price, "as of <date>" on a stale price | TRE-10871 | trenchers_fe | `wt-fe-chart-anchor` |

Rule added for this round: the frontend change must be seen working in a
real browser against production data, with CI (including the bundle size
guard) green, before it is reported as ready.

Also noted from the comparison: our holders count (15) matches the
competitor's, so the holders step is lower priority than first thought.
The competitor shows the old chart in USD; ours draws it in SOL because
our USD candle history starts 2026-10-06.

### 2026-11-23: cold card ATH, fees, liquidity (st#4855)

- PR open into `dev`, CI green, not merged.
- Fills the same fields a live card uses, so no frontend change is needed:
  ATH from per-day highs, Global Fees Paid from `mint_daily.gfee_lamports`
  with its coverage marker, liquidity from the main pool's last stored
  reserve. Unknown values stay absent. Kill switch
  `TERMINAL_COLD_HEADER_FILL`. No extra round trip; 17 to 32 ms measured.
- Side finding, confirmed on production: `st_indexer_ath_daily_high_complete`
  is 0, so no cold card has been getting an ATH at all. The PR works around
  it with the other per-day-high table; the cause of the closed gate is not
  investigated.
- Open product question: a new cold-only rule skips a day whose implied
  fully-diluted value is more than 100 times the SOL traded that day. For
  WOTF it refuses the three peak days, so ATH would read about $1.3k while
  our own chart shows the market cap climbing to about 3.3M SOL over those
  days. Decide before merging whether ATH should match the chart.
- Expected after deploy: WOTF fees about 0.917 SOL, liquidity about $18;
  a token silent 31 days gets ATH about $43k; a minimal card with no supply
  gets none of the three.
- Fixes tracker entry logged, check 2026-11-28.

### 2026-11-23: header rendering for old tokens (fe#13259)

- PR open into `dev`, not merged. `lint` and `bundle` pass; `test` fails on
  two files unrelated to this change (`bot-unit-card.sleeping` and
  `bot-unit-card.stopped`), which also fail on `dev` itself (dev's own CI
  run is red).
- Seen in a headless browser on production data: USOH header shows a dash
  for market cap, "Price · as of Aug 15, 2026" with the real price, dashes
  for fees and ATH; WOTF shows "Price · as of Sep 28, 2026"; an active token
  is unchanged; switching tokens leaks nothing; when the backend adds ATH,
  fees and liquidity they render with no further change.
- Cause of the minimal card's `$0`: `/open` sends the price but
  `/pulse/token/{mint}` for the same minimal card does not, so the header's
  30-second poll replaced the price with nothing, which printed as `$0`.
  The frontend now keeps the seeded price. Backend follow-up: make
  `/pulse/token` send the same price keys for a minimal card.
- Not audited: search results, watchlist and list rows that render the same
  card may still print `$0` for a missing price.
- Fixes tracker entry logged, check 2026-11-28.

### 2026-11-23: trades table for old tokens (st#4856)

- PR open into `dev`, CI green, not merged. 1,972 lines, new module
  `terminal/dormant_tape.rs`.
- Order of reads: memory, then the live 72 h read (both unchanged), and
  only if that is empty the token's trading days from `mint_daily`, then
  `trades` for exactly those days. An active token never takes the new
  path. No 30-day horizon, no `mint_price_summary`.
- Bounds: 8 trading days per request, each statement limited by mint, day
  and the day's slot range; 2 concurrent cold reads per pod; 10-minute
  cache that a new trade invalidates. Kill switch `TERMINAL_DORMANT_TAPE`.
- Measured on production, read-only: WOTF 372 ms; DcRF 2.09 s first read,
  441 ms repeat; a token silent 30 to 59 days 1.96 s first, 468 ms repeat.
  Each returned a full page of 50 trades.
- Behaviour change to review: a failed or shed unfiltered tape read is now
  a 503 instead of an empty 200, for live tokens too. The frontend treats a
  503 as a query error.
- Frontend follow-ups: render a missing per-row market cap as a dash, page
  older trades with `before=<next_cursor>`, and show the empty reason.
- Fixes tracker entry logged, check 2026-11-28.

### 2026-11-23 13:23 UTC: trades table and cold-card fields live on production

- st#4855 and st#4856 merged to `main` and deployed (image `efe8bfe60a`),
  pod ready, 0 restarts.
- Trades table verified on the live API: WOTF, DcRF and a token silent
  30 to 59 days each return 50 trades with a cursor for older pages
  (1.2 to 3.1 s first read); the active token is unchanged; an unknown mint
  returns an empty page with `empty_reason: no_trades_recorded`.
- Cold card verified: WOTF returns fees 0.917 SOL (lower bound), liquidity
  about $19, ATH about $1.35k; the 31-day-silent token returns ATH about
  $44.6k, fees 0.52 SOL, liquidity about $84.
- Not on production: fe#13259 (header rendering) is merged into `dev` only.
- Still open: WOTF's ATH ($1.35k) is far below what its chart shows; old
  trade rows carry no per-row market cap, which the trades table has not
  been checked for; `/pulse/token` for a minimal card still sends no price.
- Fixes tracker: tape and cold-card entries marked working.

### 2026-11-23 evening: user confirms old tokens load

- After the trades-table and card-field deploy, the user checked old tokens
  on trenchers.ai and reported charts and trades loading.
- Side-by-side with a competitor on WOTF earlier in the day: market cap,
  price and holders match; they still lead on USD charts for old bars and
  on 1-second candle history.
- Remaining work is listed under "Next, in order".

### 2026-11-23 15:10 UTC: small follow-ups started in parallel

| Item | Linear | Kind | Output |
|---|---|---|---|
| `/pulse/token` sends the price for a minimal card | TRE-10896 | backend PR into `dev` | worktree `wt-minimal-price` |
| Trades table: dash for a missing market cap, load older pages, honest empty and error states; `$0` in lists | TRE-10897 | frontend PR into `dev`, browser-verified | worktree `wt-fe-chart-anchor` |
| Why a re-seeded day goes blank and what triggers it | TRE-10898 | read-only investigation | `RESEED-BLANK-WINDOW.md` |
| Why the daily-rollup ATH gate is closed | TRE-10899 | read-only investigation | `RESEED-BLANK-WINDOW.md` | Why 25 old days went blank on 23 Nov (a new venue's backfill), and the recommended fix |
| `ATH-GATE-CLOSED.md` |

No production writes in any of them; nothing is merged by the agents.

### 2026-11-23: finding, the daily-rollup ATH gate has been closed since 17 Nov

Full write-up: `ATH-GATE-CLOSED.md`. Read-only; nothing changed.

- Cause: the gate needs the stored "activation" record to carry the hash of
  the running build's ATH view rule. The candle formula change of 17 Nov
  (formula 192, TRE-10020) changed that rule, so the hash no longer
  matches. The migration rewrote the candle views but not
  `pulse.mint_daily_high_mv`, and that view is only ever created with
  `IF NOT EXISTS`, so a boot never replaces it.
- Since: the gauge was 1 until 2026-11-17 20:53 UTC and 0 from 21:08 UTC,
  the first deploy containing that change. It will not reopen by itself.
- Confirmed on production by the coordinator: both
  `st_indexer_ath_daily_high_complete` and `..._activation` read 0, and the
  ATH seed counters over 24 h show about 5,600 `budget_skipped`, 4,700
  `deferred`, 6,000 `over_cap` and 5,150 `uncovered`.
- Cost (agent's figures from the query log, not re-measured): live-token
  ATH seeding falls back to a raw scan of `pulse.trades`, about 7,000 to
  8,300 calls and 4 to 7.8 TiB read per day, 2.7 to 10.8 s each, 120 to 590
  failures a day. This is the "raw-trades max-price scan" seen on day one.
- User impact: many live token cards have no historical ATH; quote repairs
  are blocked while the gate is closed. Cold cards are fine since st#4855.
- Reopening needs approval: drop the view and the `high` column, restart
  the indexer (which recreates both under the new rule), then an automatic
  refold of all 550 trade partitions, about a day. Off-peak.
- The same trap recurs at the next candle formula change. No alert covers
  either high-fold gate; three alert rules are proposed in the write-up.

### 2026-11-23: finding, the re-seed blank window was not caused by opening old tokens

Full write-up: `RESEED-BLANK-WINDOW.md`. Read-only; nothing changed.

- The hypothesis was wrong. The on-demand history walk inserted no trades
  on any day from 17 to 23 Nov, although tokens were opened about 450 times
  on 23 Nov.
- The real trigger: on the 02:34 UTC deploy, the seven-day backfill walked
  a newly added venue (`wavebreak`) back to its first trade and wrote 393
  genuinely new trades into 25 old day partitions. Confirmed by the
  coordinator: the new parts in the 15 Aug and 30 Sep partitions hold only
  `wavebreak` rows, ingested at 04:37 to 04:38 UTC.
- Each touched day was unservable twice: about 9 to 27 minutes after the
  insert until the verifier re-judged it, and again about 17 to 22 minutes
  after the 6-hourly backfill dropped and rebuilt the whole day. The
  rebuild changed nothing (counts identical on 19 of 20 days): the live
  views had already folded the new trades.
- Size: a one-off. No old partition moved on any other day of the week.
  It can repeat each time a new venue is onboarded. Old-token traffic adds
  nothing measurable.
- Recommended fix (not built): skip the rebuild when the day's newest
  verdict is trusted, current, and made at the day's current watermark;
  and shorten the verifier's 15-minute pause after a failed pass. About
  100 lines in total.
- With st#4841 a window spanning such a day serves the days around it; a
  window that lies entirely on that day still gets nothing.

### 2026-11-23: minimal-card price on `/pulse/token` (st#4864)

- PR open into `dev`, 72 lines, not merged. Cause: the minimal-card branch
  returned before the last-close fill that the normal card path runs.
- CI: lint, build and all Rust tests pass. The `python` job fails on two
  tuner tests; the PR touches no Python, and another unrelated branch
  (`fix/candle-coverage-false-page`) shows the same job failing, so it
  looks like an existing problem on `dev`. Not confirmed on `dev` itself.
- Fixes tracker entry logged, check 2026-11-28.

### 2026-11-23: trades table follow-ups (fe#13301)

- PR open into `dev`, not merged. `lint` and `bundle` pass; `test` fails
  only on the two known bot-card files that are red on `dev`.
- The market cap column was not a bug: production already printed a dash
  for old rows. A test now pins it.
- New: scrolling the table to the end loads older trades (50 at a time,
  up to 1,000 older rows); the empty text follows the backend's reason; a
  failed read shows a retry state and never hides rows already shown; the
  search overlay prints a dash for an unknown market cap.
- Seen in a headless browser on production data: three old tokens load
  and page, an active token is unchanged against `dev`, an unknown mint
  shows "No trades yet.", simulated 503 and end-of-history behave.
- Not exercised: live rows arriving over the WebSocket together with older
  pages (unit tests only).
- Follow-ups it found: old trade rows have no market cap because `/trades`
  does not use the card's supply, while `/open`'s embedded trades still use
  a 1B fallback; Discover rows, the navbar strips and Trenches cells still
  print `$0` for a missing market cap through a shared formatter whose
  behaviour is a documented project rule; the app's bottom bar covers the
  last 32 px of the table, where the paging footer sits.
- Fixes tracker entry logged, check 2026-11-28.

### 2026-11-23: all four small follow-ups reported

| Item | Result |
|---|---|
| Minimal-card price | st#4864 open, Rust checks green |
| Trades table and search | fe#13301 open, browser-verified |
| ATH gate | Cause found; reopening needs approval |
| Re-seed blank window | Cause found (a one-off); small fix recommended, not built |

Both repos have unrelated red tests on `dev`: two bot-card test files in
the frontend, two tuner tests in the backend's Python job.

### 2026-11-23 19:04 UTC: backend fully on production; two frontend changes are not

- Backend: every PR of this work is in `main` and in the running image
  `2ea9a8fedd` (deployed 18:43 UTC), pod ready, 0 restarts. That includes
  st#4864.
- st#4864 verified live: `/pulse/token/DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump`
  returns `price_usd` 1.31e-6, `price_source: last_trade`,
  `price_as_of_ms` 1786753020000, `price_status: stale_price`, no market
  cap. Fixes tracker entry marked working.
- Sanity: WOTF `/open` 200 in 2.2 s with 50 trades; the active token
  `/open` 200 in 1.0 s with 50 trades.
- Frontend: `main` is unchanged since 2026-11-23 10:58 UTC. fe#13259
  (header rendering) is in `dev` only; fe#13301 (trades paging, search
  dash) is still an open PR.

### 2026-11-23 19:35 UTC: everything from this work is on production

- Frontend `main` is at `1cbe00456`; fe#13259 (header rendering) and
  fe#13301 (trades paging, search dash) are both in it, and the Vercel
  production deployment is Ready.
- Backend unchanged: image `2ea9a8fedd`.
- Not yet looked at on trenchers.ai by a logged-in person: the header
  dashes and price date, and scrolling the trades table for older trades.
  Three Fixes-tracker entries stay open until that look: chart, header
  rendering, trades paging.

### 2026-11-23 20:22 UTC: owner's screenshots confirm the header and chart on trenchers.ai

- USOH: market cap, liquidity, fees and ATH show a dash; "Price · as of
  Aug 15, 2026" with the real price; chart draws its candles; old trades
  listed with a dash in the MC column.
- WOTF: `$1.30k`, "Price · as of Sep 28, 2026", liquidity `$18.53` with a
  low-liquidity warning, fees `0.917`, ATH `$1.31k`; chart draws; old
  trades listed with a market cap per row.
- Fixes tracker: chart and header-rendering entries marked working.
  Trades-table paging stays open (scrolling was not shown).
- Visible oddities left:
  - WOTF's ATH reads `$1.31k` and the chart's "ATH Market Cap" line sits at
    the bottom, while the candles peak near 3.3M SOL. This is the open ATH
    decision, now visible on the page.
  - USOH shows Supply `1B` but a dash for market cap. The supply is a
    display default, not a known value.
  - Old tokens' charts are in SOL with the USD option disabled.

### 2026-11-24 09:10 UTC: ATH decision taken; six items started in parallel

Owner's decision: ATH matches the chart (drop the 100x volume rule).

| Item | Linear | Repo | Worktree |
|---|---|---|---|
| ATH matches the chart | TRE-11009 | solana-terminal | `wt-ath-chart` |
| Market cap on old trade rows; no 1B fallback | TRE-11010 | solana-terminal | `wt-tape-mc` |
| Skip the needless day rebuild; shorter verifier pause | TRE-11011 | solana-terminal | `wt-reseed-skip` |
| Alerts on the ATH gates, and a guard against silent closure | TRE-11012 | solana-terminal | `wt-ath-alerts` |
| Red tuner tests in the Python job on `dev` | TRE-11013 | solana-terminal | `wt-python-red` |
| Red bot-card tests on `dev`; Supply dash on a minimal card | TRE-11013, TRE-11014 | trenchers_fe | `wt-fe-chart-anchor` |

Each opens a PR into `dev`; nothing is merged by the agents; no production
writes. The ATH-gate alerts will fire on ship because the gate is closed
today; reopening it is still waiting for approval.

### 2026-11-24: results of the parallel round (five of six)

| Item | PR | CI | Notes |
|---|---|---|---|
| ATH matches the chart (TRE-11009) | [st#4909](https://github.com/TrenchersAI/solana-terminal/pull/4909) | Green | Volume rule removed. WOTF's ATH goes from about $1.26k to its 22 Sep peak, 0.00334 SOL, about $235M at today's SOL rate. Stored day highs agree exactly with the minute candles |
| Market cap on old trade rows (TRE-11010) | [st#4913](https://github.com/TrenchersAI/solana-terminal/pull/4913) | Green | `/trades` uses the stored supply (one 8 ms read, memoised); both trade routes share one function. Unknown supply stays absent |
| ATH-gate alerts and guard (TRE-11012) | [st#4912](https://github.com/TrenchersAI/solana-terminal/pull/4912) | Green | Four alerts; two warnings will fire on ship because the gate is closed. A test pins the rule hash. promtool run locally; route test not run |
| Supply dash on a minimal card (TRE-11014) | [fe#13415](https://github.com/TrenchersAI/trenchers_fe/pull/13415) | Green | Browser-verified. The 1B was a frontend default |
| Red tests on `dev` (TRE-11013) | none | n/a | Already fixed on `dev` in both repos: backend by three pin-update commits, frontend by fe#13296 |
| Re-seed fix (TRE-11011) | [st#4910](https://github.com/TrenchersAI/solana-terminal/pull/4910) | Green | A moved day is not rebuilt when its newest verdict is trusted, current and at the current watermark; the ledger advances by one second so the verdict is not aged. Verifier retries a failed pass from 30 s and ends its idle pause early when a seeded day waits. Two kill switches |

Nothing is merged. Fixes-tracker entries logged for st#4909, st#4913,
st#4912, fe#13415 (checks 28 and 29 Nov) and st#4910 (check 4 Dec; it can
only be proven when something next moves an old day). The four backend PRs
merge cleanly with each other (checked pairwise).

Corrections from this round: the "1B fallback" on `/open`'s embedded trades
was wrong for WOTF (its stored supply is 999.98M, a real value); a pump.fun
supply cannot be assumed to be 1B (tokens burn below it). `4dtkNfX8…`
traded again on 24 Nov and is no longer a dormant test token.

### 2026-11-24 11:50 UTC: the round's four backend PRs live on production

- st#4909, st#4910, st#4912 and st#4913 merged to `main` and deployed
  (image `715d18e1a3`), pod ready, 0 restarts.
- ATH verified: WOTF's card returns `ath_price_sol` 0.00334 and
  `ath_market_cap_usd` about $236M (was about $1.26k).
- Market cap on old rows verified: WOTF's `/trades` carries it on 50 of 50
  rows, matching `/open`'s rows; USOH (no supply) on none; an active token
  unchanged.
- Alerts verified: the two ATH-gate warnings are firing, as intended while
  the gate is closed; the candle-gate alert and the combined pager alert
  are silent.
- Re-seed fix: deployed; nothing has moved an old day since, so the skip
  counter has no series yet. Tracker entry stays open until 4 Dec.
- Frontend: fe#13415 (supply dash) is still an open PR, not merged.
- Not yet seen by a logged-in person: the header ATH and the chart's ATH
  line for WOTF.

## Corrections we made to our own work

| What we first said | What is true |
|---|---|
| Trades stay local for 60 days | Only about 8 days are local |
| The four untrusted days cause the "No trades yet" label | The label comes from the frontend misreading the 32-day cap; the days block scroll-back |
| 3.04M dormant tokens | 4.75M |
| Anchor on `mint_price_summary` | It misses 1.88M tokens; use `candles_1m_last_close` and `mint_daily` |
| Blob has no cache | It is cached |
| Formula effective date 2026-11-22 | 2026-11-29 |
| No alert on trust lag | One exists, but it fires only after depth is lost |
| Queue a repair for the 77 keys | Wrong: the candles are complete, the verifier miscounted |
| The verifier's old untrusted rows stay in `candle_day_trust` as an audit trail | Wrong: the table keeps only the newest verdict per day once parts merge. The record of what we wrote is the evidence file |
| (Agent) the venue of 300k cardless mints is lost because `trades` expires at 30 days | Wrong: `trades` is never deleted (partitions back to 2024-08); the venue can be read from it |
| Opening an old token triggers the re-seed that blanks a day | Wrong. A newly onboarded venue's backfill wrote new trades into 25 old days on the 23 Nov deploy. A one-off, not driven by old-token traffic |
| Reading a token's trades costs by the number of days, not the token's size | Only for quiet days. A busy day (82k trades) read whole cost 18M rows and 3.9 s; it has to be bounded by the day's slot range too |
| The trades table may mis-render a missing per-row market cap | It already printed a dash |
| Holders are wrong for old tokens (15 shown, 3,113 stored) | The count matches a competitor's for WOTF; the stored rows include past holders. Lower priority |
| The "$0" header case reproduces on production | Not any more: that token's last trade aged out of the 30-day window, so the zero guard is proven by unit tests only |

## Files in this folder

| File | What it is |
|---|---|
| `README.md` | Research, corrections, the 15-step plan with status, design decisions, "done" checks |
| `PROGRESS.md` | This log |
| `REVIEW.md` | The independent review |
| `REVIEW_PROMPT.md` | The prompt used for that review |
| `RESTORE-SEP-TRUST.md` | The September trust procedure and its result |
| `CARD-BACKFILL-STUDY.md` | The missing-cards study, with SQL and the backfill runbook (section 9) |
| `RESEED-BLANK-WINDOW.md` | Why 25 old days went blank on 23 Nov (a new venue's backfill), and the recommended fix |
| `ATH-GATE-CLOSED.md` | Why the daily-rollup ATH gate closed on 17 Nov, its cost, and how to reopen it |
| `evidence/sep27-30-short-mints.tsv` | The 77 day/mint keys with raw and folded counts |
| `evidence/short-mint-read.sh` | The read-only script that produced it |
| `evidence/restore-sep-trust-executed-2026-11-22T2000Z.sql` | The four statements exactly as run |

## Next, in order

**Merge and promote what is open**
1. st#4864 (minimal-card price) and fe#13301 (trades table paging, search
   dash): review and merge into `dev`.
2. Promote the frontend `dev` to `main`; it carries fe#13259 (header: dash
   not `$0`, price date) and fe#13301. Fix or skip the two red bot-card
   tests first if they block it. The backend's two red tuner tests need
   the same.

**Decisions waiting on the owner**
3. Reopen the ATH gate (`ATH-GATE-CLOSED.md`): destructive schema change,
   indexer restart, day-long refold. It ends 4 to 8 TiB of raw scans a day
   and restores historical ATH on live cards.
4. What ATH shows for a thin-liquidity spike (WOTF reads about $1.35k under
   a chart that peaks far higher).

**Small code items identified, not built**
5. Skip the needless day rebuild after a watermark move, and shorten the
   verifier's 15-minute pause (`RESEED-BLANK-WINDOW.md`).
6. Alerts on the two high-fold gates, and a guard so a candle formula
   change cannot silently close the ATH gate again.
7. `/trades` should use the card's supply so old rows get a market cap;
   `/open`'s embedded trades should stop using the 1B fallback.
8. Frontend: treat a `trust_cut` range as a gap; decide the project-wide
   rule for a missing market cap in Discover, navbar and Trenches rows;
   the bottom bar covering the table's last rows.

**Planned steps not started**
9. Honest empty answers on the remaining routes, and `/status` that says
   what the page can show (step 8).
10. Check `mint_daily` before probing raw trades (step 10).
11. Browser canary on random old tokens (step 12).
12. Faster paging for old charts (step 14).

**Needs approval (changes production data)**
13. Card backfill for about 2.09M tokens, staging first.
14. Remove the 13-month candle expiry (step 13).
15. Liquidity history backfill, or state its start date (step 15).

**Bigger product gaps against the competitor**
16. USD charts for bars before 2026-10-06 (needs a historical SOL price
    series).
17. Keep 1-second candles longer than 30 days.

**Housekeeping**
18. Prove the pager call rings; trace the two alert-rule test failures.
19. Fixes tracker checks on 28 and 30 Nov.
20. Remove the merged worktrees (eleven now, plus `wt-minimal-price`
    once st#4864 merges).
21. Staging was skipped for both backend deploys, and it cannot serve
    tokens older than 27 Sep.
