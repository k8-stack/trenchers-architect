# Phase 4b: use-case validation and scope

Every use case of the existing Robinhood code, challenged. For each one: is there a real requirement, and must it be met the way it is met today?

**Rule applied.** A use case is kept only when a user, the trading path or recovery needs it. "It exists" is not a reason. Where the purpose is unclear, the dependency is named and the question goes to product (section 6). Nothing unclear is assumed to stay.

**Classes.**

| Class | Meaning |
|---|---|
| Required | A user or the trading path needs it, and today's way of doing it is sound |
| Required, redesign | The need is real. Today's way of meeting it is the problem |
| Optional | Useful, cheap, not essential. Kept only if it costs nearly nothing |
| Redundant | The same answer is already produced somewhere else |
| Unnecessary | No user, no caller, no recovery need |
| Uncertain | I cannot tell whether the requirement is real. Needs a product answer |

Evidence for every row is in `04a` and its two source audits.

---

## 1. The answer in short

- **29 product-facing use cases** (28 found in the code, 1 added by product). 4 are required as they are, 20 are required with a redesign or are new, 3 are optional, 1 is redundant, 1 is unnecessary (counts after product decisions 1 to 7; none is uncertain any more). Four more routes or options have no caller at all.
- **Of 26 background jobs and internal mechanisms**, 6 are required as they are, 10 are required with redesign, 10 disappear. Most of the 10 exist only to rebuild state from history or to work around a missing table.
- **The redesign is the same in almost every case:** keep the running answer as state, written by the one process that sees every event, and stop computing it from history at read time.
- **Product decisions.** The sniper, bundler and insider labels were decided on 2026-11-23 (keep all three, every launchpad: `04k-product-decisions.md`). All nine product questions are answered; each answer and what it changed is in the same file.

---

## 2. Product use cases

| # | Use case | Who needs it | Today | Class | Decision |
|---|---|---|---|---|---|
| U1 | Board: three stages, about 100 tokens each, refreshed every 4 s | Every user | One statement over 7 days of all trades, all tokens, all holder rows | Required, redesign | Read stored state of active tokens (`token_board`) |
| U2 | Board card numbers: trades, buys, sells, volume, fees, last price, market cap, all-time high | Every user | Recomputed from trades on each board read; counts cover 7 days only | Required, redesign | Lifetime counters in `token_state`. See question P4 on the 7-day window |
| U3 | Board card: "traders" (distinct traders over 7 days) | Shown as a stand-in for holders when the holder ledger is incomplete | `uniqExact(trader)` over 7 days of trades | Redundant | Holders become available for every token (U9), so the stand-in is not needed. Distinct traders per time window stays on the token page (U7) |
| U4 | Board card: holders, top-10 share, creator share | Every user | Only for about 1,000 tracked tokens; null elsewhere | Required, redesign | Figures in `token_state`, for every token, from `balances` |
| U5 | Board card: sniper, insider, bundler share and counts | Shown on the card for Pons V2 tokens only | Memory sets, Pons only, wrong for router trades | Required, redesign (DECIDED 2026-11-23, P1) | All three labels, every launchpad. `cohort_members` plus nine columns in `token_state`. 'Unknown' is a stored value, not a zero |
| U6 | Board: bonding progress and stage | Every user | Approximated at read time from 7 days of buys minus sells | Required, redesign | `progress_bps` in state, from the venue's own progress event or the running net quote |
| U7 | Token header: 1 m to 24 h windows (trades, buys, sells, volume, net flow, price change, distinct traders) | Token page | One pass over 8 days of the token's trades with FINAL, every 4 s per tab | Required, redesign | Sums over at most 1,440 one-minute bars |
| U8 | Token header: price, market cap, supply, fees, graduation, liquidity | Token page | The board statement narrowed to one token, over its whole history | Required, redesign | One point read of `token_state`, liquidity included (product decision 8: running reserves of the token's main market, every token, no RPC read) |
| U9 | Holders tab: top 100 holders with balance and share | Token page | Stored top 100 for tracked tokens only | Required, redesign | `balances`, every token |
| U10 | Holders tab: each holder's buys, sells, average cost, unrealized profit | Token page | Aggregate over the token's entire trade history per request | Required, redesign | Key lookups in `token_trader_stats` |
| U11 | Holders tab and top traders: each wallet's ETH balance | Token page | RPC batch, 30 s cache | Required | Unchanged. Not a database fact (internal ETH transfers are invisible in logs) |
| U12 | Top traders tab: ranked by realized profit | Token page | Daily rollup with a 90-day limit, or raw trades, plus 6 to 8 helper statements | Required, redesign | One statement on `token_trader_stats`, lifetime |
| U13 | Top traders: "who funded this wallet" for the first 10 traders | Token page | Provider-specific RPC per wallet | Optional | Unchanged, stays RPC. Not designed into the schema. It depends on one provider's private method |
| U14 | Trade tape: newest 100 trades, live updates | Token page | `trades FINAL` plus a join | Required, redesign | Token-sorted `trades`, no FINAL |
| U15 | Trade tape: older pages (cursor) | Nobody yet (no frontend caller found) | Supported by the route | Optional | Kept: the cursor is a prefix of the sort key, so it is free |
| U16 | Trade tape: filter by one trader | Nobody yet (no frontend caller found) | Supported by the route | Required (DECIDED 2026-11-23, P5) | Kept on the token-sorted `trades` table, no extra copy. Cost is a read of the token's trades; to be benchmarked on normal and very busy tokens |
| U17 | Chart: 1-minute to 1-day bars | Token page | Stored 1 s and 1 m bars with a 30-day life, fallback to raw trades | Required, redesign | `candles_1m` and `candles_1h`, no expiry, one path |
| U18 | Chart: 1, 5, 15, 30-second bars | Offered in the resolution list; use unknown | A 1-second table fed on every insert | Required, redesign | Computed from `trades` for the window asked. No stored 1-second table |
| U19 | Chart in dollars and as market cap | Not available today (frontend toggle disabled for this chain) | Missing | Required, new (DECIDED 2026-11-23, P7) | Dollars and market cap by default, toggles to quote asset and to price, as on Axiom. No extra storage: the bars hold dollar prices and market cap is price times supply |
| U20 | Chart marks: creator's trades | Token page | `trades FINAL` plus join | Required, redesign | Filter of the token's trades in the chart window |
| U21 | Chart marks: sniper, bundler and insider trades | Token page, Pons only | Same statement | Required, redesign (DECIDED, P1) | Members from `cohort_members`, their trades from `trades` |
| U22 | Chart "is the history loaded" status | Chart | Two reads and a pushed frame | Unnecessary | It exists because history is partial and backfill is off. With the whole chain loaded once from the archive, every token is complete. One global "indexed up to block N" replaces it |
| U23 | Dev tokens panel | Token page | Three aggregates over every token, then the board statement for up to 100 tokens | Required, redesign | `tokens_by_creator`, then point reads of state |
| U24 | Creator funding trail | Token page | Provider-specific RPC | Optional | Same as U13 |
| U25 | Search by name, symbol, address | Every user | Aggregate every token then filter | Required, redesign | Narrow scan of two columns, or a point read by address |
| U26 | Trading: route choice (curve, pool, Flap) and pool keys | Trade panel | Point reads; one of them scans all pools; "graduated" test never true | Required, redesign | `tokens`, `token_state`, `pools`, `pools_by_token` |
| U27 | Wallet balance chip | Trade panel | RPC | Required | Unchanged, not a database fact |
| U28 | Token image on the CDN | Every user | Mirror job and a marker table | Required | Kept. The marker becomes two columns of `token_meta` |
| U29 | Early Buyers tab: first 100 distinct buyers of a token | Token page | Does not exist | Required, new (DECIDED 2026-11-23, P7) | The start of the token's range in `trades`. No new table |

Routes with no caller, removed from scope:

| Route or option | Evidence | Class |
|---|---|---|
| `GET /{chain}/tokens/{t}/trades` | No frontend caller | Unnecessary |
| `?launchpad=` filter on the board | Pills filter in the browser | Unnecessary |
| `GET /{chain}/board` (flat list) | One diagnostic page | Redundant: the same data is a filter of `token_board` |
| The `/open` bundle | Used once per token open | Required as an API convenience; it is a composition of the reads above and needs no table of its own |

---

## 3. Background jobs and internal mechanisms

| # | Job or mechanism | Why it exists today | Class | Decision |
|---|---|---|---|---|
| J1 | Read the chain in block order and decode | The system | Required, redesign | One ordered pass per block window that decodes ALL selected logs (trades, launches, pools, transfers), so order between a launch and its trades is never in doubt |
| J2 | Websocket speed path | Lower latency than the walk | Required | Kept as a latency source for the push only. It writes nothing to the database (see 04c) |
| J3 | Pool lane as a separate loop with its own cursor and its own version scheme | Added later beside the curve walk | Required, redesign | Same pass as J1. One cursor |
| J4 | Insert-once memory set, re-seeded from storage at boot | Views count every insert | Required, redesign | Fixed block windows with insert tokens (04c section 5) |
| J5 | Token row rewrite with a full media read-back gate | The token row mixes chain facts and RPC facts under one writer | Required, redesign | Split by owner: `tokens` (chain) and `token_meta` (RPC). No read-back |
| J6 | Metadata and media resolvers | Decimals, names, images are not in logs | Required | Kept, as a separate worker with its own table |
| J7 | Image mirror | CDN | Required | Kept |
| J8 | Holder ledger in memory for a tracked set | No durable balances | Required, redesign | Durable `balances` for every token; memory holds only tokens that are active right now |
| J9 | Holder catch-up replay from launch | The ledger is lost on restart | Unnecessary | A restart loads a token's balances with one read |
| J10 | Holder snapshot of every tracked token on any change | Stores the top 100 because balances are not stored | Unnecessary | The holders tab reads `balances` |
| J11 | Wanted-set loop through Redis | The ledger cannot cover every token | Unnecessary | Every token is covered |
| J12 | Tombstones for holders that left the top 100 | Side effect of J10 | Unnecessary | No snapshot |
| J13 | Cohort membership read-back at boot (chain-wide aggregate) | Memory sets | Required, redesign (DECIDED, P1) | Membership is durable in `cohort_members`; a token's members are read when the token becomes active, not chain-wide at boot |
| J14 | Quote dollar refresher, in both binaries, with an outside price feed for ETH | Dollars are not stored | Required, redesign | One pricing step inside the fold, written to `quote_prices_1m`. The API reads the table |
| J15 | Vitals (5-minute strip, live bar) and board cards for the push | Live screen updates | Required | Kept, memory only, push only. The database is not involved |
| J16 | Publisher to Redis | Live updates | Required | Kept |
| J17 | Candle views at 1 second and 1 minute | Chart | Required, redesign | 1 minute and 1 hour only |
| J18 | `trader_daily` view with 90-day expiry | Top traders | Required, redesign | Lifetime totals per (token, trader) |
| J19 | `derived_populated` marker and the manual "view pass" | Views are created by hand with the indexer stopped | Unnecessary | Views are created with the schema, before any data |
| J20 | Backward backfill walk | Fill history over RPC | Unnecessary | History is loaded once from the Parquet archive (04c section 8) |
| J21 | `heal_from`, `heal_to` | Planned, never built | Unnecessary | Removed |
| J22 | `trades_secondary` | Swaps against a second quote | Unnecessary | No reader. Trades against any verified quote go to `trades` with their quote; swaps with no verified quote stay in the raw archive |
| J23 | Quote "pinning" per token in memory | Pick one quote per token | Unnecessary | The primary quote is a fixed fact in `tokens`. Bars are keyed by quote |
| J24 | Unknown-curve lookups against storage and the 3-cycle hold | Trades can arrive before the launch is known | Unnecessary | Whole blocks are decoded in order |
| J25 | Boot seed of the newest 5,000 launches | Memory registry | Required, redesign | Active tokens are loaded from `token_board`; any other token on first touch |
| J26 | Extending the Parquet archive past block 120,626,215 | Recovery and re-decoding | Required (new) | Hot raw tail in ClickHouse, exported per 1,000,000-block folder |

---

## 4. Solana ideas that were copied: do they hold on this chain?

| Idea | On this chain | Verdict |
|---|---|---|
| Bonding curve progress | Real for Pons and Flap. Launchpads that launch straight into a pool have none | Keep, with "no progress" as a stated value |
| Graduated ("migrated") | Real | Keep, and store the block and pool |
| Sniper = bought in the first 5 slots | Re-expressed as 20 blocks (about 2 seconds). The buyer is often a router | Uncertain (P1) |
| Bundler = 4 or more buy transactions in one block | Blocks are 0.1 s here against 0.4 s on Solana, so the same rule means something different. One router buying four times is flagged | Uncertain (P1) |
| Insider = shares a funder with the creator | Cannot be computed: native transfers emit no log. Replaced by "received the token from the creator" | Uncertain (P1). It is a different feature under the same name |
| Dev share, top-10 share | Real | Keep |
| 1-second candles | Blocks share a timestamp in groups of about 10, so "1 second" holds about 10 blocks | Keep the resolution, not the table |
| One quote currency (SOL) | False here: 57 quote assets, 44% of Pons trades in native ETH (DOC) | Design for many quotes: quote is in the bar key, dollars on every trade |
| Field names `mint`, `sol_amount`, `sol_usd` in responses | Leftovers | API matter. The schema uses `token`, `quote` |
| "Dex paid", "mayhem", cashback, KOL, callouts | Not present | Nothing to design |

---

## 5. Result

### 5.1 Retain

| Capability | Tables that serve it |
|---|---|
| Token identity and listing | `tokens`, `token_meta` |
| Pools and trade routing | `pools`, `pools_by_token`, `token_state` |
| Trade history per token (tape, paging, sub-minute bars, creator marks) | `trades` |
| Bars | `candles_1m`, `candles_1h` |
| Lifecycle events | `token_events` |
| Holder balances | `balances` |
| Per-trader totals | `token_trader_stats` |
| Board and header state | `token_state`, `token_board` |
| Dollar rates | `quote_prices_1m`, `quote_assets` |
| Creator's launches | `tokens_by_creator` |
| Recovery, replay, audit | `blocks`, `raw_logs`, `raw_transactions`, the Parquet archive, `checkpoints`, `ingest_log`, `reorg_log`, `archive_exports` |
| Live push (memory and Redis) | none |
| Image mirror | `token_meta` |

### 5.2 Redesign

U1, U2, U4, U6, U7, U8, U9, U10, U12, U14, U17, U18, U20, U23, U25, U26 and jobs J1, J3, J4, J5, J8, J14, J17, J18, J25. Each is described in 04e (how it is read) and 04g (the statement).

### 5.3 Remove

| Removed | Why it is safe |
|---|---|
| The 7-day trades scan behind the board | Replaced by state |
| Holder catch-up, holder snapshots, tombstones, the wanted-set loop (J9 to J12) | Replaced by `balances` |
| `trades_secondary` and quote pinning (J22, J23) | No reader; the primary quote is a fixed fact |
| 1-second candle table | Served from `trades` |
| `trader_daily` with its 90-day fallback | Replaced by lifetime totals |
| `derived_populated` and the manual view pass (J19) | Views exist from the start |
| Backward backfill, heal fields (J20, J21) | History comes from the archive |
| Chart status route (U22) | History is complete |
| `/tokens/{t}/trades`, `?launchpad=`, the flat board | No caller |
| Sniper and insider counts | Served, never displayed |
| `is_deleted`, `ver`, `writer_epoch` on event rows; four version schemes | Events are immutable |
| The whole unapplied "Hood v2" table set | Never written, never read |

### 5.4 Needs product confirmation

See section 6. Until answered, none of these has a table in version 1. Answered questions are logged in `04k-product-decisions.md`.

---

## 6. Questions for product

| # | Question | Why it matters to the design | What I assumed meanwhile |
|---|---|---|---|
| P1 | Are the sniper, bundler and insider labels wanted on Robinhood Chain? If yes, for which launchpads, and with what definitions? | Today they work for one launchpad, mislabel routers, and "insider" is a different thing from Solana's. They need a member table, extra state columns and chart marks | **ANSWERED 2026-11-23: yes, all three, every launchpad.** The schema must not depend on today's detection rules or on Pons V2; labels attach to the real buyer wallet; a cohort may be 'unknown'. See `04k-product-decisions.md` |
| P2 | Is a wallet page, wallet tracker or portfolio planned for this chain? When? | It needs trades and balances sorted by wallet. That doubles two tables. On Solana the wallet tracker is 646 GiB | **ANSWERED 2026-11-23: not in version 1.** Everything needed to build it later is retained (04j section 3, `04k` decision 2) |
| P3 | Who is "the trader" on a routed trade: the transaction sender, or the address the venue names as recipient? | Decides which column the tape, top traders and holders totals use | **ANSWERED 2026-11-23: the venue's named beneficiary, falling back to the transaction sender** (`04k` decision 3). Both addresses are stored |
| P4 | Should board counters be lifetime, or "last 7 days" as today? And how long should an inactive token stay eligible for the board? | The 7-day window was added as a performance fix, not as a product rule. Lifetime counters are exact and cheap; a rolling 7-day count is neither | **ANSWERED 2026-11-23:** lifetime counters plus a separate 24-hour volume; new tokens eligible 24 hours, graduating and graduated 7 days; leaving the board deletes nothing (`04k` decision 4) |
| P5 | Is a per-trader filter on the tape wanted? | Free for small tokens. For a very active token it reads all of that token's trades | **ANSWERED 2026-11-23: yes, on the existing table, no extra copy; benchmark it** (`04k` decision 5) |
| P6 | Which chart resolutions are really needed below one minute? | They decide nothing in storage (no table), only the worst-case read | **ANSWERED 2026-11-23: keep all four (1, 5, 15, 30 seconds)** (`04k` decision 6) |
| P7 | Should the chart offer dollars? | Already possible from the stored bars | **ANSWERED 2026-11-23: same as Axiom (dollars and market cap by default, with toggles), and add an Early Buyers tab** (`04k` decision 7) |
| P8 | Should pools appear as a user feature (pool page, liquidity history)? | Would need liquidity events decoded and stored. Today nothing reads them | **ANSWERED 2026-11-24: as on Axiom.** No pool pages; liquidity in the header for every token, kept in `token_state` (`04k` decision 8) |
| P9 | Which tokens get a token page: only launchpad tokens, or any ERC-20 with a pool against a verified quote? | Sets how many rows `tokens` and `token_state` hold | **ANSWERED 2026-11-24:** any token with a recognised launch or a pool against a verified quote; tokenized stocks as their own page type; no page for other ERC-20s; nothing is deleted by eligibility rules (`04k` decision 9) |
