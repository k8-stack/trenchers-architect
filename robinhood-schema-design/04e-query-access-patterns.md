# Phase 4e: query access patterns

Every read the product and the system make, described by its shape: what it filters on, in what order it wants rows, how many it returns, how often, and how fresh it must be. The physical design in 04f is derived from this table, not the other way round.

**How often.** There are no production metrics for this chain (the lane's cluster is stopped). Frequencies are what the frontend code asks for (CODE). They are the right input for a design, and the wrong input for a capacity promise.

---

## 1. The answer in short

- **Every user-facing read falls into one of four shapes.** One token by key. One token's rows in chain order. A list over the active tokens. A key lookup by something other than token (creator, pool).
- **Four fifths of the read patterns filter on token first.** That alone decides the sort key of the large tables.
- **No user-facing read needs a whole-history scan.** Where today's code does one, the requirement was for a running total, not for the history.
- **Only one pattern is a list over many tokens** (the board), and it concerns active tokens only.

---

## 2. Patterns

Columns: **Filter** (leading equality first), **Order**, **Returns**, **Asked** (per open screen unless stated), **Fresh** (how old the answer may be), **Query** (id in 04g), **Served by**.

### 2.1 One token, by key

| # | Read | Filter | Returns | Asked | Fresh | Query | Served by |
|---|---|---|---|---|---|---|---|
| A1 | Token identity | token | 1 row | Once per token open, then cached | Immutable | T1 | `tokens` |
| A2 | Token metadata | token, or a set of tokens | 1 row each | On cache miss | Minutes | B2, S2 | `token_meta` |
| A3 | Token state (header) | token | 1 row | Every 4 s per tab | 2 to 4 s | T2 | `token_state` |
| A4 | Listing facts for trading | token | 1 row | Per quote and swap; every 15 s per shown token | Seconds; must know how old | P3 | `token_state` |
| A5 | State of a set of tokens | up to 100 tokens | 1 row each | Every 60 s (dev tokens) | Seconds | D2 | `token_state` |

### 2.2 One token's rows, in order

| # | Read | Filter | Order | Returns | Asked | Fresh | Query | Served by |
|---|---|---|---|---|---|---|---|---|
| A6 | Newest trades | token | chain order, newest first | 100 | Every 4 s per tab | 2 to 4 s | TP1 | `trades` |
| A7 | Older trades | token, position below a cursor | same | 100 | On scroll (no caller yet) | n/a | TP2 | `trades` |
| A8 | Trades of one wallet in a token | token, trader | same | up to 200 | No caller yet | n/a | TP3 | `trades` |
| A9 | Bars, 1 m to 30 m | token, quote, time range | time | up to 2,000 | Chart load, scroll, resolution change | Seconds (the live bar is pushed) | C1 | `candles_1m` |
| A10 | Bars, 1 h to 1 d | token, quote, time range | time | up to 2,000 | same | same | C2 | `candles_1h` |
| A11 | Bars below 1 m | token, quote, time range | time | up to 2,000 | same | same | C3 | `trades` |
| A12 | Rolling windows (1 m to 24 h) | token, quote, last 24 h | none (one row) | 1 row | Every 4 s per tab | Up to a minute at the window edge | H2 | `candles_1m` |
| A13 | Creator's trades for chart marks | token, trader, time range | time | tens | With the chart | Seconds | M1 | `trades` |
| A14 | Top holders | token | balance, largest first | 100 | Every 15 s per tab | 15 s | HO1 | `balances` |
| A15 | Trade totals of given holders | token, quote, up to 100 traders | none | up to 100 | Every 15 s per tab | 15 s | HO2 | `token_trader_stats` |
| A16 | Top traders by realized profit | token, quote | profit, largest first | 50 | Every 15 s per tab | 15 s | TT1 | `token_trader_stats` |
| A17 | Lifecycle events of a token | token | chain order | few | With the chart (marks' events list, empty today) | n/a | (as TP1 on `token_events`) | `token_events` |
| A31 | Early buyers: first 100 distinct buyers | token, buys only | chain order, OLDEST first | 100 | On opening the tab; cacheable for good once full | Immutable once full | EB1 | `trades` |
| A32 | Current balance of given wallets in a token | token, up to 100 holders | none | up to 100 | With A31 and top traders | 15 s | EB2 | `balances` |

### 2.3 A list over active tokens

| # | Read | Filter | Order | Returns | Asked | Fresh | Query | Served by |
|---|---|---|---|---|---|---|---|---|
| A18 | Board | active in the last 7 days; stage | per stage: launch block, progress, or last trade | about 100 per stage | Every 4 s per browser; the API runs it once per 2 s for everyone | 2 to 4 s (launches and trades are also pushed) | B1 | `token_board` |

### 2.4 Lookup by another key

| # | Read | Filter | Returns | Asked | Query | Served by |
|---|---|---|---|---|---|---|
| A19 | A creator's launches | creator | 30, newest first, and a count | Every 60 s per tab | D1 | `tokens_by_creator` |
| A20 | One pool | pool id | 1 row | Per quote; on decoder cache miss | P1 | `pools` |
| A21 | Pools of a token | token | up to 9 | Per quote and swap | P2 | `pools_by_token` |
| A22 | Search by prefix | lower-case prefix of symbol or name | 20 | On typing, cached 2 s per query | S1 | `token_meta` |
| A23 | Current dollar rates | last few minutes | 58 rows | Once a minute by the API | QR1 | `quote_prices_1m` |

### 2.5 System reads

| # | Read | When | Query | Served by |
|---|---|---|---|---|
| A24 | Last checkpoint | Restart | K1 | `checkpoints` |
| A25 | State of active tokens | Restart | K2 | `token_board` |
| A26 | One token's holder ledger | A token becomes active in the fold | K3 | `balances` |
| A27 | One token's state on first touch | A token outside the active set has an event | T2 | `token_state` |
| A28 | Rows written per table per window | Audit; restart with a window in doubt | K4 | `ingest_log` |
| A29 | Recount one token from its trades | Low-rate sampler; reorganisation repair | K5 | `trades` |
| A30 | Raw logs of a block range | Export; re-decode of recent blocks | (range read) | `raw_logs`, `raw_transactions` |

### 2.6 Not database reads

| Read | Served by |
|---|---|
| Live trade, bar, card, holder-figure updates | Push from the fold's memory through Redis |
| A wallet's ETH and dollar-asset balance | RPC |
| Curve reserve (liquidity) | RPC |
| Who funded a wallet | Provider-specific RPC |
| Trade quote, min-out, decimals for execution, receipts | RPC, in the trading service |

---

## 3. What the patterns say

### 3.1 By leading filter

| Leading filter | Patterns | Share of the 25 user-facing patterns |
|---|---|---|
| token | A1 to A17, A21, A31, A32 | 20 of 25 |
| active set | A18 | 1 |
| creator | A19 | 1 |
| pool id | A20 | 1 |
| text prefix | A22 | 1 |
| time only | A23 | 1 |
| block number | none | 0 |
| wallet alone | none | 0 |

- No user-facing read starts from a block number. Block order is needed only by the system (export, re-decode), and only on raw tables. So no user-facing table is sorted by block first. That was Solana's main sorting mistake: the trades table is sorted by slot and 92% of the bytes read from it were filtered by token (MEASURED, Phase 3).
- No read starts from a wallet alone. So nothing is sorted by wallet first. This is where a wallet page would change the design (04b, P2).

### 3.2 By what is returned against what today's code reads

| Pattern | Rows the user needs | Rows today's statement reads (CODE, or the authors' measurement) |
|---|---|---|
| Board (A18) | about 300 | 7 days of every token's trades, every token, every holder row: 7.7 million per call when measured |
| Header (A3) | 1 | The token's entire trade history |
| Windows (A12) | 1 row of sums | 8 days of the token's trades |
| Holders' trade totals (A15) | up to 100 | The token's entire trade history |
| Top traders (A16) | 50 | The token's entire trade history or 90 days of daily rows, plus the header read again |
| Creator's launches (A19) | 30 | Every token on the chain, three times |
| Pools of a token (A21) | up to 9 | Every pool on the chain |

In each row the user needs a current answer. History was being read to compute it.

### 3.3 Freshness

| Need | Patterns | Consequence |
|---|---|---|
| Sub-second | Live tape, live bar, card updates | Push from memory. The database is not on this path |
| 2 to 4 s | A3, A6, A12, A18 | A commit window of about 2 s is enough |
| 15 s and up | A14 to A16, A19 | Could be written less often; kept on the same window for one checkpoint |
| Immutable | A1, A20, A21 | Cached by the API without expiry |

### 3.4 Skew

| Fact | Source | Consequence |
|---|---|---|
| A few tokens have most of the trades; most tokens are dead within days | Typical of launchpads; on Solana 10 wallets hold 57.9% of tracker rows (MEASURED) | Per-token reads must be cheap for the small token (floor) and bounded for the large one (bars, totals). Both are designed for |
| Quote assets (WETH, USDG) have very many holders and no token page | DOC | Their holder rows are stored (so the rule "every Transfer is folded" has no exceptions) but never loaded into the fold's memory |

---

## 4. Patterns that were considered and rejected as requirements

| Pattern | Why rejected | Reference |
|---|---|---|
| "All trades in a block range" as a product read | No caller. System needs are met by raw tables | 04b |
| "A wallet's trades across all tokens" | No screen | 04b, P2 |
| "A wallet's token balances" | No screen. The balance chip shows ETH and one dollar asset by RPC | 04b |
| "Distinct traders of a token over 7 days" for the board | A stand-in for holders | 04b, U3 |
| "Is this token's history loaded" | History is complete after the one-time load | 04b, U22 |
| "Swaps against a non-primary, non-verified quote" | No reader | 04b, J22 |
