# Phase 4k: product decisions

The nine product questions from `04b` section 6, answered one at a time. Each entry records the answer in the owner's words, what it means, and exactly what changed in the design.

| # | Question | State |
|---|---|---|
| P1 | Sniper, bundler and insider labels | **Answered 2026-11-23** |
| P2 | Wallet page, wallet tracker, portfolio | **Answered 2026-11-23** |
| P3 | Who is "the trader" on a routed trade | **Answered 2026-11-23** |
| P4 | Board counters: lifetime or last 7 days; how long a token stays | **Answered 2026-11-23** |
| P5 | Per-trader filter on the tape | **Answered 2026-11-23** |
| P6 | Sub-minute chart resolutions | **Answered 2026-11-23** |
| P7 | Dollar chart | **Answered 2026-11-23** (plus a new feature: early buyers tab) |
| P8 | Pools as a user feature | **Answered 2026-11-24**, reviewed and verified the same day (see the review section after decision 8) |
| P9 | Which tokens get a page | **Answered 2026-11-24** |

---

## Decision 1 (P1): keep sniper, bundler and insider labels for every launchpad

**Answer (Anand, 2026-11-23).**

> Keep all three labels for all launchpads. Our product requirement is to support sniper, bundler and insider data across every launchpad, not just Pons V2. Design the database to support these features independently of the current detection implementation. We may improve or replace the detection algorithms later, and that should not require a schema redesign. Do not make the schema dependent on Pons V2-specific logic. Support actual buyer wallet attribution, and allow classifications to remain unknown when the required information (such as creator identity) is unavailable. The goal is to build the correct data model for the intended product, even if some detection logic needs improvement later.

**What it requires, point by point.**

| Requirement | How the design meets it |
|---|---|
| All three labels, every launchpad | `cohort_members` is in version 1. Its key is `(token, cohort, wallet)`. Nothing in it names a launchpad |
| Independent of today's detection rules | A row stores the result (this wallet is in this cohort) plus `detector` and `detector_version` (which rule said so). The rules themselves (20-block window, 4 buys in one block, token received from the creator) are not in the schema |
| A detector can be improved or replaced without a redesign | A new rule writes rows with a higher `detector_version`; the highest version wins. `is_member = 0` lets a better rule withdraw a label. A new cohort kind is a new enum value |
| Real buyer wallet | Members are `trades.trader`, the wallet the venue names as the beneficiary, never the router. `trades.tx_from` is kept beside it, so the attribution rule itself can also change without re-decoding |
| "Unknown" when information is missing | `token_state` has `sniper_known`, `bundler_known`, `insider_known`. 0 means the cohort could not be judged for this token (for example no creator is named by Flap or Doppler launch events, so insiders cannot be judged). The API shows "unknown", never 0% |

**What changed in the design.**

| Item | Before | After |
|---|---|---|
| `cohort_members` | Designed, optional, flag columns per cohort | Version 1 table, one row per (token, cohort, wallet), with detector name and version |
| `token_state` (and `token_board`) | No cohort columns | Nine columns: for each cohort a `_known` flag, a member count and what the members hold now |
| Board statement B1 | No cohort figures | Returns the nine columns |
| New statement CM1 | | Members of one token, fetched once and matched in the API for tape, holders, top traders and chart marks |
| Chart marks M1 | Creator only | Creator plus cohort members |
| Tables | 22 | 23 |
| Statements | 29 | 30 |
| Use cases U5, U21 and job J13 in `04b` | Uncertain | Required, redesign |

All 23 table statements parse, and all 30 statements and 6 view bodies type-check and run on empty inputs after the change (`evidence/phase4/validation/`).

**Where cohort data lives, and why it is split.**

| Fact | Table | Changes when |
|---|---|---|
| Who is in a cohort | `cohort_members` | A detector decides, usually once near launch |
| How many members, and how much they hold now | `token_state` | Any member's balance changes |
| Whether the cohort could be judged at all | `token_state` (`_known` flags) | Launch facts become known |
| A member's trades | `trades` (no flag on the row) | Never; the label is matched at read time, so re-labelling never rewrites trades |

**What this decision does not settle (detection, not schema).**

| Open point | Note |
|---|---|
| The exact sniper rule per launchpad | Today: bought within 20 blocks of launch. Launchpads that start in a pool have a launch block too, so the same rule can apply. Tunable later |
| The bundler rule | Today: 4 or more distinct buy transactions for the token in one block. Blocks here are 0.1 s, so the threshold may need review |
| The insider rule | Today: received the token directly from the creator. Needs a known creator. Where the launch event names none, the cohort stays unknown until a way to identify the creator exists |
| Whether to re-run detectors over history when a rule changes | Possible from `trades` and the archive, one token at a time |

**Cost (ESTIMATE).** `cohort_members`: tens of millions of rows, under 2 GB. Nine more columns on `token_state`: about 20 bytes a row. No new view.

---

## Decision 2 (P2): no wallet page, wallet tracker or portfolio in version 1

**Answer (Anand, 2026-11-23).** Option A: not in version 1.

**What it means.**

| Point | Detail |
|---|---|
| No wallet-sorted tables are built | No copy of `trades`, `balances` or `token_trader_stats` sorted by wallet |
| No wallet ledger | No lot-matched profit per wallet, no wallet cards, no wallet history |
| What stays | The wallet balance chip (ETH and the dollar asset, read by RPC) and every token-scoped view of a wallet: the holders tab, top traders, the tape |

**What changed in the design.** Nothing. This confirms the assumption already in the design (`04j` decision D19).

**What is kept so the feature can be added later without re-reading the chain.**

| Later need | Built from | How |
|---|---|---|
| A wallet's trades across tokens | `trades` | A copy sorted `(trader, block_number, log_index)`, filled by a view and back-filled by one INSERT SELECT |
| A wallet's totals per token | `token_trader_stats` | A copy sorted `(trader, token)` |
| A wallet's token balances | `balances` | A copy sorted `(holder, token)` |
| Exact lot-matched profit | `trades` | A separate design. Read the Solana wallet tracker audit first (`wallet-tracker/`): that is where 646 GiB and 58% of Solana's reads come from |

**Saved by this decision (ESTIMATE).** About 35 to 85 GB now and the matching share of merges, compared with building the three copies at launch.

---

## Decision 3 (P3): the trader is the venue's named beneficiary, falling back to the transaction sender

**Answer (Anand, 2026-11-23).** Option A.

**The rule.**

| Venue | `trader` is |
|---|---|
| Pons V2 curve | The event's `recipient` field |
| Flap | The event's trader field. If that address is a known router, the transaction sender |
| Pools (Uniswap v4, later v3 and v2) | The transaction sender |
| Any venue added later | Its beneficiary field if it has one and it is not a known router; else the transaction sender |

One rule for everything the product shows: the tape, top traders, holder trade totals, chart marks and cohort labels.

**What changed in the design.**

| Item | Change |
|---|---|
| Schema | None. `trades` already stores `trader` and `tx_from` |
| `04d` section 4.1 | The rule is now stated as decided, with the router fallback for Flap |
| Decoder | Needs a list of known router and forwarder addresses. It is a versioned list in the code beside the launchpad table, so a replay gives the same answer |

**When the router list grows.** Earlier trades that named the newly listed address are corrected from columns already stored (`trader` becomes `tx_from` for those rows), and the totals of the affected tokens are rebuilt from `trades`. The chain is not read again.

**Known limit.** Where a bundler or relayer sends the transaction and the venue names no beneficiary (pool trades), `trader` is the sender, which may be the relayer. On pools there is no better on-chain answer without reading token transfers inside the transaction. Noted as a detection improvement, not a schema matter.

---

## Decision 4 (P4): lifetime counters plus a 24-hour volume; eligibility per board column

**Answer (Anand, 2026-11-23).**

> 4a: Option C. Maintain lifetime trades, buys, sells, volume and fees since token launch. Also provide 24-hour volume as a separate metric. Do not replace lifetime counters with rolling seven-day counters.
>
> 4b: Option C. New tokens: eligible for 24 hours after last activity. Graduating tokens: eligible for 7 days after last activity. Graduated tokens: eligible for 7 days after last activity.
>
> Keep board eligibility rules separate from the underlying token data. Expiring from a board must not mean deleting the token or its historical data.
>
> Ensure the 24-hour volume calculation is efficient at the expected board size. Validate its refresh cost rather than assuming summing hourly bars across every token is free.

### 4a. Counters

| Metric | Where | How it is kept |
|---|---|---|
| Trades, buys, sells, volume, fees since launch | `token_state` | Plain counters, raised by the fold on every trade. Exact. Already in the design |
| 24-hour dollar volume | `token_state.vol_usd_hourly` (24 hourly amounts) and `vol_hour` | The fold adds each trade to the current hour's element. The reader sums the elements still inside the last 24 hours |

No rolling 7-day counter exists anywhere.

### The 24-hour volume: three ways, and the one chosen

You asked for the cost to be checked, not assumed. Summing hourly bars per token is indeed not free.

| | A. Sum hourly bars for each board token at read | B. One number in the row, rewritten by the fold when hours roll off | C. 24 hourly amounts in the row, summed at read (chosen) |
|---|---|---|---|
| Extra read per board refresh | One key lookup per token in `candles_1h`: about 300 tokens x 6 parts x 1,024 rows = about 1.8 million rows every 2 seconds (ESTIMATE). To rank or filter by it, every active token, not 300 | None | None: the amounts are in the row already being read |
| Extra writes | None | Every active token gets a new row each hour even if nothing happened, so the number can fall | None beyond the normal state write |
| Correct for a token that stopped trading | Yes | Only after the hourly rewrite | Yes, at every read, with no rewrite |
| Survives a restart | Yes | The fold must rebuild 24 hours per token from the bars | Yes: it is in the row |
| Row size | 0 | 8 bytes | 96 bytes before compression (24 x 4-byte floats; mostly zeros for quiet tokens) |

**Chosen: C.**

**Validation.**

| Check | Result | Label |
|---|---|---|
| The sum formula on hand-made rows (amounts 1 to 24, last element 0, 2, 23, 24 and 100 hours old) | 300, 297, 24, 0, 0: all as calculated by hand | MEASURED (`evidence/phase4/validation/board_24h_volume_handcheck.txt`) |
| Compute time of the whole board expression (stage, 24-hour sum, per-stage eligibility, ranking, top 100 per stage) on synthetic rows built in memory, on the production server, 4 threads | 20,000 rows: 10 to 19 ms. 100,000 rows: 25 to 41 ms. 500,000 rows: 85 to 98 ms | MEASURED (`board_24h_volume_microbench.txt`). Includes generating the rows, so it overstates |
| Disk read of the array column and the FINAL merge on the real table | Not measured: needs the scratch database | Test T6 in `04j` now includes this column |
| Extra bytes read per refresh | 96 bytes x 20,000 to 100,000 rows = 2 to 10 MB before decompression savings | ESTIMATE |

So the compute part is measured and small. The storage read part is still an estimate and is on the test list.

**Definition, stated so nobody is surprised.** "24-hour volume" is the current hour so far plus the 23 full hours before it: a window between 23 and 24 hours long. If product wants it tighter, 96 quarter-hour elements give a window within 15 minutes, at 4 times the bytes. The token page's 24-hour figures (query H2) are computed from 1-minute bars and are exact to the minute.

### 4b. Eligibility

| Board column | Eligible while |
|---|---|
| New | Last trade or launch within 24 hours |
| Graduating | Last trade or lifecycle event within 7 days |
| Graduated | Last trade or lifecycle event within 7 days |

**How eligibility is kept separate from token data.**

| Layer | What it holds | Does expiry delete anything? |
|---|---|---|
| The rule | One WHERE clause in the board statement (B1). Changing 24 hours to 12, or 7 days to 3, is an API change | No |
| `token_board` | A copy of the state rows of tokens active within 7 days (the longest window). Its TTL is a storage bound only | Only this copy |
| `token_state`, `trades`, bars, balances, events, cohorts | Everything about the token, for good | Never |

A token that leaves the board keeps its page, its chart, its history and its lifetime counters. If it trades again, the fold writes its state row again and it is back on the board.

"Activity" for eligibility means a trade or a lifecycle event (launch, graduation). A plain transfer does not keep a token on the board; otherwise an airdrop to one wallet would.

### What changed in the design

| Item | Change |
|---|---|
| `token_state`, `token_board` | Two columns added: `vol_hour`, `vol_usd_hourly`. `last_activity_time` now means last trade or lifecycle event |
| `as_of_block` | Now the last block of the window that wrote the row (so a row written for any reason is always newer). The "never apply an event twice" rule is unchanged |
| Board statement B1 | Returns `volume_usd_24h`; eligibility is per stage |
| `token_board` TTL | Unchanged at 7 days, now documented as the longest window and not the product rule |

All 23 table statements parse and all 30 statements type-check and run after the change.

---

## Decision 5 (P5): keep the per-trader filter on the tape, on the existing trades table

**Answer (Anand, 2026-11-23).**

> Option A: support per-trader filtering without creating an additional trades table. Keep the existing API capability to filter trades by token and trader. Use the primary token-sorted trades table. Do not create a separate token-plus-trader sorted copy in v1. Benchmark the filter against both normal and extremely high-volume tokens. If real usage later demonstrates that this query is expensive, we can evaluate a dedicated representation based on measured workload. Do not remove the API capability just because the frontend currently has no caller.

**What it means.**

| Point | Detail |
|---|---|
| The API keeps `token + trader` filtering on the tape | Statement TP3 in `04g` |
| It reads `trades` | Sorted `(token, block_number, log_index)`. `trader` is not in the key, so the read is the token's trades, filtered |
| No second copy of trades in version 1 | Saves an estimated 25 to 55 GB |
| The capability is not removed for lack of a caller | In scope in `04b` (use case U16 is now Required) |

**Expected cost (ESTIMATE, to be replaced by the benchmark).**

| Token | Trades | Rows read to find one wallet's trades |
|---|---|---|
| Typical launchpad token | hundreds to 50,000 | All of them: small |
| Busy token | 1 million | 1 million rows of two narrow columns (`trader`, then the matching rows): tens of MB |
| Extremely busy token | 20 million or more | 20 million rows: a read in the hundreds of MB, likely over a second |

**Benchmark added (test T11 in `04j`).** Run TP3 on the scratch database against (a) a token near the median trade count, (b) the busiest token in the loaded data, and (c) a synthetic token with 20 million trades, for a wallet with few trades and a wallet with many. Record rows read, bytes read and time.

**If it turns out to be expensive: options to evaluate then, cheapest first.**

| Option | Cost | Note |
|---|---|---|
| A bloom filter index on `trader` in `trades` | Index bytes only, no second copy | Lets a token-plus-trader read skip the granules of that token that do not contain the wallet. Worth measuring in T11 as a variant, since it costs nothing in table count |
| A copy sorted `(token, trader, block_number, log_index)` | Doubles `trades` | Only on measured need |
| Cap the scan and page | None | The API already caps this filter at 1,000 rows |

**What changed in the design.** No schema change. `04b` U16 moved from Uncertain to Required. `04j` gained test T11.

---

## Decision 6 (P6): keep all four sub-minute chart resolutions

**Answer (Anand, 2026-11-23).** Option A: keep 1, 5, 15 and 30 seconds.

**What it means.**

| Point | Detail |
|---|---|
| The chart list stays the same as Solana's | 14 resolutions, 1 second to 1 day. No frontend change |
| No stored table for bars finer than a minute | They are computed from the token's own trades for the window asked (statement C3 in `04g`) |
| 1 minute to 30 minutes | From `candles_1m` |
| 1 hour to 1 day | From `candles_1h` |

**Worst case (ESTIMATE).** 2,000 bars of 30 seconds is 16.7 hours of one token's trades. At 5 trades a second that is about 300,000 rows. At 1 trade a second, 60,000. The default chart load is 1,000 bars, half of that.

**Fact to keep in mind.** About 10 blocks share each timestamp on this chain (measured), so a 1-second bar holds about 10 blocks. Open and close inside the second are still exact, because bars are ordered by block and log position, not by time.

**What changed in the design.** Nothing. Test T4 in `04j` already measures this statement on a small and a large token. If a very busy token makes the 15 or 30-second chart slow, the option to add one stored rung for that case stays open (`04h`, workload W4), on measured need only.

---

## Decision 7 (P7): chart as on Axiom (dollars by default, quote toggle, market cap toggle), and add an Early Buyers tab

**Answer (Anand, 2026-11-23).** "Yes, same as Axiom, add early buyers tab too."

**Reference.** Axiom's Robinhood Chain token page (screenshot supplied by Anand, 2026-11-23): chart toolbar has `USD/ETH` with USD selected and `MarketCap/Price` with MarketCap selected; the chart was on the 1-second resolution; the tape shows market cap, amount and total in dollars per trade; tabs include Early Buyers.

### Chart

| View | Source | Extra storage |
|---|---|---|
| Dollars (default) | Dollar open, high, low, close already in `candles_1m` and `candles_1h`; statement C2U. Sub-minute: `trades.price_raw * usd_per_quote_raw` | None |
| Quote asset (toggle) | Quote open, high, low, close in the same tables; statements C1, C2, C3 | None |
| Market cap (default) or price (toggle) | The same bars. Market cap = price x supply, multiplied in the API from `token_state.supply_raw` | None |

Notes:

- The quote toggle shows the token's real quote asset. Axiom labels it ETH; here a token can be quoted in USDG or a tokenized stock, so the label comes from `quote_assets`.
- Market cap uses the token's current supply for every bar, as trading terminals do. If supply changed during the token's life (burns), old bars are scaled by today's supply. Stated, not hidden.
- A bar has no dollar value when its quote asset had no on-chain price at that time. The dollar view shows a gap there; the quote view still shows the bar.
- The trade tape's market cap per trade is the same arithmetic on each trade row.

### Early Buyers tab (new feature on this chain)

| Point | Detail |
|---|---|
| What it shows | The first 100 distinct wallets that bought the token, in chain order, each with its first buy, totals bought and sold, current holding, and cohort flags |
| Statement | EB1 (`04g`): the token's first 2,000 buys in chain order, first row per wallet |
| Why it needs no new table | `trades` is sorted by token, then chain order. "The first buys of a token" is the start of that token's range |
| Read (ESTIMATE) | A few granules of 512 rows per part that holds the token's early trades. Bounded whatever the token's size |
| Totals and holdings | HO2 (`token_trader_stats`) and the new EB2 (`balances` for a set of wallets) |
| Caching | Once a token has 100 distinct buyers the list never changes, so the API can keep it without expiry |
| Difference from the sniper cohort | Snipers are a judgement by a detector (`cohort_members`). Early buyers are simply the first N by order. A wallet can be both |

Limit: if the first 2,000 buys hold fewer than 100 distinct wallets (heavy repeat buying), the tab shows fewer than 100. The 2,000 is an API constant.

### What changed in the design

| Item | Change |
|---|---|
| Schema | None |
| Statements | 30 to 32: EB1 and EB2 added. Both type-check and run on empty inputs |
| `04b` | U19 (dollar chart) is now Required. New use case U29 (early buyers) |
| `04e` | Two access patterns added (A31, A32) |

---

## Decision 8 (P8): pools as on Axiom: no pool pages, liquidity shown for every token

**Answer (Anand, 2026-11-24).** "We have to keep as Axiom."

**How I read it.** In the Axiom screenshot Anand supplied, the token header shows `Liquidity $5.96K` and there is no pool page or pool tab. So: pools stay a backend matter (trade routing), and the header shows liquidity in dollars for every token, on a curve or in a pool. This is option A of the question. If Axiom has pool screens that the screenshot does not show and that are wanted, that is option C and can be added later from the archive.

**What it requires.**

| Requirement | How the design meets it |
|---|---|
| Liquidity for every token, not only Pons curves | `token_state` gains the main market and its two running reserves, kept by the fold from events it already reads |
| No live chain read on the header | Today liquidity is an RPC read of the curve on every header request, Pons only (code). It becomes part of the state row |
| "Unknown" is not zero | `liquidity_known = 0` when the running total cannot be trusted for that market |
| No pool pages | No pool state table, no liquidity event table |

**Where the reserves come from, per market type.**

| Market | Source of the running reserves | Confidence |
|---|---|---|
| Pons V2 curve | Net quote in and tokens out per curve trade; reset at graduation (liquidity moved event) | Good, once the curve's fee fields are verified (`04j` O8) |
| Flap portal | Same, from its trade events | Good |
| Uniswap v2 pair | The `Sync` event gives both reserves exactly after every change | Exact |
| Uniswap v4 pool | Swap amounts plus liquidity-change events of the pool manager. The liquidity-change decoder does not exist in the repo today; the events are in the archive | Needs that decoder. Until it exists, `liquidity_known = 0` for v4 pools |
| Uniswap v3 pool | Same as v4 | Same |

**Open point (definition, not schema).** "Liquidity in dollars" has two common meanings: the quote side only, or both sides (often quote side times two). The design stores both raw reserves so either can be shown. Which one matches Axiom should be settled by comparing a few tokens against Axiom before launch.

**What changed in the design.**

| Item | Change |
|---|---|
| `token_state`, `token_board` | Four columns: `liquidity_market`, `liquidity_quote_raw`, `liquidity_token_raw`, `liquidity_known` |
| Board statement B1 | Returns the liquidity columns |
| Header | No RPC read for liquidity |
| Decoder work (not schema) | A liquidity-change decoder for the v4 pool manager |
| Tables | Unchanged at 23 |

All 23 table statements parse and all 32 statements type-check and run after the change.

---

## Decision 8, review (2026-11-24): five points checked

Anand confirmed the direction and asked for five points to be verified, with this rule: "Do not claim all pool types are supported until their reserve calculations have been validated."

### Support status, stated plainly

| Market kind | Accounting rule | Status |
|---|---|---|
| Pons V2 curve | Written and **validated on one real curve** against the contract's own reserves (to within 1 wei) and against Axiom's displayed figures | Validated on 1 token. More tokens needed before launch (test T12) |
| Flap portal | Written, same shape as the curve | **Not validated** |
| Uniswap v2 pair | Written: the `Sync` event carries both reserves | **Not validated** |
| Uniswap v4 pool | **Not written.** Needs a liquidity-change decoder that does not exist | **Not supported.** `liquidity_known = 0` |
| Uniswap v3 pool | **Not written** | **Not supported.** `liquidity_known = 0` |

Until a rule is validated for a market kind, the fold writes `liquidity_known = 0` for it and the header shows "unknown".

**Update 2026-11-24 (task T06d), measured against the chain through the public RPC.** Scripts and outputs: `evidence/phase4/liquidity-check/pool_check.py`, `pool_check_v2.txt`, `pool_check_v3.txt`, `pool_check_v4.txt`. The tolerance in every comparison is zero.

| Market kind | What was compared | Result | Status now |
|---|---|---|---|
| Uniswap v2 pair | Reserves of the last `Sync` against the pair's `getReserves()` at the same block. 6 pairs of the canonical factory, 33 sampled blocks, blocks with mints and burns included | 33 of 33 equal | **Validated. `liquidity_known = 1`** from the pair's first Sync on |
| Uniswap v3 pool | In-range liquidity, price and tick as the fold tracks them (from `Swap`, `Mint`, `Burn`) against the pool's `liquidity()` and `slot0()`. 6 pools of the canonical factory, 29 sampled blocks, 24 of them after an in-range Mint or Burn | 29 of 29 equal | Tracking validated. **Not claimed: `liquidity_known = 0`** |
| Uniswap v4 pool | The same three figures (from the PoolManager's `Swap` and `ModifyLiquidity`) against the PoolManager's own storage for the pool. 6 pools, 30 sampled blocks, 21 of them after an in-range liquidity change | 30 of 30 equal | Tracking validated. **Not claimed: `liquidity_known = 0`** |
| Pons V2 curve | Unchanged: validated on 1 token | | `liquidity_known = 1` |
| Flap portal | Not checked in this task | | **Not validated**, no reserves written |

Why v3 and v4 stay unknown although the tracking validates. A concentrated-liquidity pool has no two pooled reserves. The rule implemented stores the pool's VIRTUAL reserves at the current price: reserve of currency0 = floor(L x 2^96 / sqrtPriceX96), reserve of currency1 = floor(L x sqrtPriceX96 / 2^96). They are the reserves of the v2-style pool that would trade the same at this price, so "2 x quote reserve" keeps one meaning across market kinds (price impact). But they are not the tokens the pool holds: on the 6 v3 pools sampled, virtual reserves were between 0.0003 and 191 times the pool's token balances (`pool_check_v3.txt`, the "at head" lines). Showing them as dollars of liquidity is a product decision, and no Axiom reading of a v3 or v4 token exists to compare with (T14). Until the owner decides, the header shows "unknown" for these pools. Turning it on is one constant in the fold (`CL_LIQUIDITY_CLAIMED`).

Limits of these checks. The public node keeps contract state for about 5,000 blocks (roughly 8 minutes), so every sample is from one evening (blocks 122,364,214 to 122,368,686). No sample crosses a graduation. For v3 and v4 the tracking starts at the first swap the fold sees after the pool became the token's main market: before that swap the pool's liquidity is not tracked at all.

### Point 1: the main market's identity is stored

| Column (in `token_state`) | Holds |
|---|---|
| `liquidity_market` | The curve or portal address, or the pool id or pair address (32 bytes) |
| `liquidity_market_kind` | curve, portal, v2, v3, v4, or none (added in this review) |
| `liquidity_as_of_block` | Block of the last event that changed the reserves (added in this review) |

So any reserve figure can be traced to one market and to the event that last changed it. The market's own facts (currencies, fee, hooks, creation block) are in `pools` by the same id, or in `tokens.curve`.

### Point 2: what the reserve accounting handles

| Case | Rule | Where it is recorded |
|---|---|---|
| Swap or curve trade | Curve: quote reserve changes by quote in, minus fee, minus tax; token reserve by the token amount. v2: take both reserves from the `Sync` that follows | `trades` (amounts, fee, tax) |
| Liquidity added or removed | v2: the next `Sync` is authoritative, so no arithmetic is needed. Curves have none. v3 and v4: not written yet | `token_events` kinds `liquidity_added`, `liquidity_removed` (added in this review) |
| Graduation: the market changes | On the graduation event the fold switches `liquidity_market` and its kind to the new pool and starts that market's reserves from the pool's own events. The curve's figures are not carried over. If the new market's kind is not validated, `liquidity_known` becomes 0 | `token_events` kinds `graduated`, `liquidity_moved`; `token_state.graduation_market` |
| Replay after a crash | Reserves are part of the state row, which carries the position it is valid for. An event at or before that position is not applied again (`04c` 5.2) | `token_state.as_of_block` |
| Reorganisation | The token's state is restored from its last row before the fork block, or recounted from stored rows if that row was merged away. Reserves can be recounted because every input is stored: trade amounts in `trades`, liquidity changes and market switches in `token_events` | `04c` section 6, step 8 |
| History load | Same code, in block order | `04c` section 8 |

The reason liquidity events were added to `token_events`: without them a pool's reserves could only be rebuilt from the raw archive. With them, a recount of one token reads only that token's rows.

### Point 3: the known flag stays

`liquidity_known = 1` requires three things: the rule for this market kind is implemented, it has been validated, and every event since the market began was folded. Otherwise 0. The API must show "unknown" for 0 and must never print 0 or $0.

### Point 4: Uniswap v3 and v4 are a separate requirement

| Item | Detail |
|---|---|
| v2 accounting is NOT applied to v3 or v4 | In a concentrated-liquidity pool there are no two pooled reserves. Liquidity sits in price ranges, fees accrue outside it, and the amount available at the current price depends on which ranges are active. A v2-style "reserve times two" would be wrong |
| What is needed | A decoder for the pool manager's liquidity-change events (they are in the archive, all pool manager events were kept), a rule for what "liquidity" means for such a pool, and a validation of that rule against the chain |
| Tracked as | Requirement R-V4LIQ in `04j`, and test T13 |
| Effect until then | Tokens that graduated into a v4 pool (graduated Pons V2 tokens, Doppler, Long.xyz, direct pool launches) show liquidity as unknown |

### Point 5: what Axiom displays, measured on a real token

Token `0xc5dd4a5d2cecee0ea3dc3ce3c0a40f5e451c5247` (CAE, Pons V2, native ETH quote), the token in Anand's Axiom screenshot. Read from the public chain RPC while the token was in the same state as the screenshot (2 buys, no sells).

| Figure | Axiom showed | Computed from the chain at ETH = $1,743 | Match |
|---|---|---|---|
| Market cap | $3.03K | price x supply = $3,029.53 | Yes |
| Liquidity | $5.96K | See the candidates below | |
| Bonding curve | 0.686% | (quote reserve 1.708809 - virtual 1.68) / threshold 4.2 ETH = 0.686% | Yes |
| Tax | 3% | fee 1% + fourth event field 2% of the quote amount = 3% | Yes |

| Candidate definition of liquidity | Value | Matches $5.96K? |
|---|---|---|
| Real ETH held by the curve | $51.77 | No |
| Quote reserve including the virtual reserve, one side | $2,978.45 | No |
| **Two-sided: 2 x quote reserve including the virtual reserve** | **$5,956.91** | **Yes** |
| Token side only | $2,978.45 | No |

**Result (1 token):** Axiom shows the total two-sided value, and for a bonding curve it includes the curve's virtual reserve. It is not the real money in the curve, which was $51.77.

**Consequence for the design:** displayed liquidity on a curve = 2 x (virtual quote reserve + running quote reserve) x dollar rate. The virtual reserve is a fixed fact of the curve, read once from the contract and kept in `token_meta` (`curve_virtual_quote_raw`, `curve_initial_token_raw`, added in this review). The running part is in `token_state`.

**The accounting itself was checked on the same curve** (`evidence/phase4/liquidity-check/cae_accounting.txt`). The token had 2 buys and later 2 sells:

| Check | Result |
|---|---|
| Sum over buys of (quote in - fee - fourth field) | 0.028809 ETH: exactly the contract's quote reserve minus 1.68 after the two buys |
| After the two sells | Contract quote reserve 1.680000000000000001 ETH; events give 1.68 + 1 wei. Token reserve back to exactly 1,000,000,000 |
| A sell's quote amount in the event | It is the NET paid to the seller. Net + fee + fourth field equals the buy-side reserve change within 1 wei |

Two further facts this settles:

| Fact | Before | Now |
|---|---|---|
| The fourth data field of the Pons curve events | Disputed between code ("unknown") and docs ("creator tax") (`04j` O8) | It is a deduction from the quote amount that does not enter the reserve, 2% on this token, on top of the 1% fee. A comment in the existing code says "quoteIn - fee == quote-reserve delta, exact"; on this curve that is off by exactly the fourth field. MEASURED on 1 curve, 4 trades |
| Pons sells are stored net, buys gross | INFERRED in the audit | MEASURED on this curve |

**Limits of this check.** One token, one launchpad, one quote asset (ETH), four trades, before graduation. It says nothing about graduated tokens, Flap, v2 pairs, or tokens quoted in USDG or a stock. Anand asked for several tokens: I need more Axiom readings to compare against (test T14). The script is `evidence/phase4/liquidity-check/check.py`; it takes a token address and an ETH price.

### What changed in the design in this review

| Item | Change |
|---|---|
| `token_state` | `liquidity_market_kind`, `liquidity_as_of_block` added. `liquidity_quote_raw` and `liquidity_token_raw` defined precisely per market kind |
| `token_meta` | `curve_virtual_quote_raw`, `curve_initial_token_raw`, `curve_reserves_known` added |
| `token_events` | Kinds `liquidity_added`, `liquidity_removed` added |
| `04j` | Requirement R-V4LIQ; tests T12 (reserve accounting against the chain per market kind), T13 (v3 and v4 rule), T14 (Axiom comparison on several tokens); question O8 mostly answered |

---

## Decision 9 (P9): which tokens get a page

**Answer (Anand, 2026-11-24).**

> Option A: any token with a recognized launch event or a pool against a verified quote asset gets a token page. Requirements: 1. Include tokens launched through supported launchpads. 2. Include tokens that were never launched through a launchpad but have a qualifying pool against WETH, USDG or another verified quote asset. 3. Do not create pages for every ERC-20 contract without a qualifying launch or market. 4. Make qualifying tokens discoverable through search and eligible for the appropriate board and chart functionality. 5. Keep verified quote assets themselves separate from memecoin-style token pages. Additionally, tokenized stocks should be discoverable because they are meaningful assets on Robinhood Chain. Treat them as a distinct asset type with an appropriate page rather than automatically treating them as memecoins. Keep token eligibility rules separate from token storage. A token disappearing from a board must not mean its token page or historical data is deleted. Ensure the registry can scale to the estimated 300,000 to 1 million qualifying tokens.

### Who gets a row in `tokens`

| Kind (`tokens.asset_kind`) | Qualifies by | Page |
|---|---|---|
| `launchpad_token` | A recognised launch event of a supported launchpad | Full token page: board, chart, tape, holders, top traders, early buyers, cohorts, progress |
| `pool_token` | No launch event, but a pool against a verified quote asset | Same page, without bonding progress. Cohorts may be unknown where no launch block or creator exists |
| `tokenized_stock` | It is on the verified asset list as a tokenized equity | Its own page type. Never on the memecoin board, never given cohort labels or a bonding curve |
| (no row) | Any other ERC-20 contract | No page. Its transfers are still folded into `balances`, so it gets a complete page from its first block if it qualifies later |

`tokens.launch_kind` records how the row came to exist: curve, pool, first_pool, or listed (from the verified list).

### Requirement by requirement

| # | Requirement | How it is met |
|---|---|---|
| 1 | Launchpad tokens | Row written by the fold from the launch event |
| 2 | Pool-only tokens | Row written when the first pool pairing the token with a verified quote is created |
| 3 | Not every ERC-20 | No row without a launch or a qualifying pool |
| 4 | Discoverable, with board and chart | Every row gets a `token_meta` row (search reads it), a `token_state` row (board and header) and bars from its trades |
| 5 | Verified quote assets kept apart from memecoin pages | ETH, WETH, USDG, cbBTC and TAO have no row in `tokens`. They stay in `quote_assets` |
| + | Tokenized stocks discoverable, as their own type | 53 tokenized equities get rows with `asset_kind = 'tokenized_stock'`. `quote_assets.asset_class` marks them. Search returns them with their kind so the frontend opens the right page |
| + | Eligibility separate from storage | A row in `tokens`, `token_meta`, `token_state`, `trades`, bars or `balances` is never deleted by any eligibility rule. Board eligibility is a WHERE clause (decision 4). Page type is a column. If an asset is later removed from the verified list, existing rows stay |
| + | Scale to 0.3 to 1 million tokens | See below |

### How a tokenized stock gets trades and a chart

A stock is itself a verified quote asset (memecoins are launched against stocks). So a pool of a stock against USDG has two verified sides, and the earlier rule "one side is the quote" does not decide which is which.

New rule: `quote_assets.quote_priority`. When both sides of a pool are verified assets, the side with the higher priority is the quote and the other is the token. Stable first, then native, then crypto, then tokenized stocks. A stock traded against USDG or ETH therefore produces `trades` rows, bars and a state row for the stock, through the same tables as any token. A memecoin launched against a stock still has the stock as its quote.

Two limits, stated:

| Limit | Detail |
|---|---|
| Stocks trade mostly in Uniswap v3-style pools | The repo has no v3 trade decoder (v3 swaps are read only for prices). Until one exists, a stock's page has price (from `quote_prices_1m`), holders and search, but no tape and no trade-based chart. Tracked as requirement R-V3TRADE in `04j` |
| Holder figures for stocks | Stocks have very many holders. Their balances are stored like any token's. Their holder count is refreshed by a periodic count, not held in the fold's memory |

### Scale

| Item | At 1 million tokens | Label |
|---|---|---|
| `tokens`, `token_meta`, `token_state` | About 1 million rows each; under 1 GB together | ESTIMATE |
| Point read of one token | One 256-row granule per part, whatever the table size | Design |
| Primary index | 20 bytes per 256 rows: about 80 KB per million tokens per table | ESTIMATE |
| Fold memory for the registry | About 100 MB per million tokens | ESTIMATE |
| Board | Not affected: it reads only active tokens | Design |
| Search by prefix: compute over synthetic tokens, production server, 4 threads | 0.3 million: 13 ms. 1 million: 33 to 35 ms. 5 million: 158 to 199 ms | MEASURED (`evidence/phase4/validation/search_scan_microbench.txt`). Compute only; disk read not included |

So the registry holds at 1 million and at 5 million. Search is the one read that grows with the token count; it stays within tens of milliseconds of compute at 1 million. The exit above about 5 million is a copy sorted by lower-case symbol (`04h` W8).

### What changed in the design

| Item | Change |
|---|---|
| `tokens` | `asset_kind` added; `launch_kind` gains `listed` |
| `quote_assets` | `asset_class` and `quote_priority` added |
| Trade rule (`04d`) | With two verified sides, the lower-priority side is the token |
| `04j` | Requirement R-V3TRADE |
| Tables | Unchanged at 23. All 23 parse; all 32 statements type-check and run |
