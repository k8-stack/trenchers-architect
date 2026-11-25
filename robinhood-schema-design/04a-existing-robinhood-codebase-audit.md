# Phase 4a: audit of the existing Robinhood indexer and backend

What the Robinhood Chain code does today, component by component. This is a reference for requirements. It is not the design.

**Source.** `solana-terminal`, branch `robinhood`, commit `d45e154138` (read through `git show`, nothing checked out). Frontend: `trenchers_fe`, branch `origin/ft-1-hood` at `29066c2b4`. Chain facts: the public RPC, 59 calls on 2026-11-23, plus one check of my own.

**Labels.** CODE = read in the source. VERIFIED = a helper traced it and I re-read the source myself. MEASURED = read from the chain RPC. INFERRED = follows from two code facts but was not seen running. DOC = written in a repo document.

**What could not be measured.** The testing cluster that ran this lane is stopped. There is no live Robinhood ClickHouse, no metrics, no query log. Everything about traffic is "what the code asks for", not what users do.

**Full detail (each about 1,000 lines, every claim with file and line):**

- `evidence/phase4/robinhood-indexer-code-audit.md`
- `evidence/phase4/robinhood-api-and-product-audit.md`
- `evidence/phase4/robinhood-chain-facts.md` and `evidence/phase4/rpc-samples/`

---

## 1. The answer in short

1. **Two binaries run.** `evm-indexer` writes. `evm-api` reads. A third design ("Hood v2": roles, hash ring, block ledger, truth tables) exists as documents and 12-line stubs. No image builds it (VERIFIED).
2. **The product is a port of the Solana screens.** Board, token page, chart, tape, holders, top traders, dev tokens, search. Trading is built and gated. There is no wallet page, no portfolio view, no bots, no alerts, no watch list on this chain (CODE).
3. **The board is one statement over history.** `/pulse` reads 7 days of every token's trades with FINAL, every token, every stored holder row and every image marker. The authors measured 7.7 million rows per call and 10-second timeouts, and wrote that the fix is "per-token aggregates maintained at insert time", not built (DOC, quoted in the API audit).
4. **A token page costs about 125 statements a minute per open tab** before caches. Top traders alone is 7 to 9 chained statements (INFERRED from statement counts and poll intervals).
5. **Nothing handles a reorg.** No hash is checked. A removed log from the socket is ignored. The function that would write a tombstone is only called from tests (VERIFIED).
6. **The word "trader" means three things.** On Pons it is the paying address, which is a router on routed trades. On Flap it is the venue's own field, often a router. Only on pools is it the transaction sender (CODE).
7. **Pool trades are second-class.** They carry "decimals unknown", so the candle and trader views skip them. Charts and top traders for a graduated token miss its pool trades (INFERRED from the row builder and the view filters, both read).
8. **Dollars are never stored.** The two dollar columns are 0 on every row from every writer. Dollars are computed at read time from in-memory rates (VERIFIED).
9. **Holder figures exist for about 1,000 tokens.** The ledger lives in memory, covers the newest 500 launches plus up to 500 tokens people are looking at, and is rebuilt by replaying transfers from the launch block after every restart (CODE). In September 4,191 of 96,692 tokens had a complete ledger (DOC).
10. **The graduation block is never written.** Every writer sets `graduated_block` to 0. The trading path decides "graduated" by testing `graduated_block > 0` (VERIFIED: six writer sites and the reader).
11. **Finality is slower than the design assumed.** The design document says finalized lags 14 to 16 minutes. I read 26.8 minutes (16,105 blocks) today; the helper read 25 minutes twice (MEASURED).

---

## 2. Inventory

Status values: **Used** (has a reader that a user reaches), **Internal** (exists only to support the indexer itself), **Unused** (no reader found), **Stub**, **Broken** (runs but its output is wrong or never usable).

### 2.1 Indexer (`evm-indexer`)

| Component | Purpose | Product dependency | Queries | Background work | Status |
|---|---|---|---|---|---|
| Forward walk | Read curve events in block order with `eth_getLogs`, 8 blocks behind the head | Everything | RPC only | Every loop turn; no sleep when behind | Used |
| Socket task | Same events from a websocket for speed. Never moves the cursor | Live tape and board | RPC only | Continuous, reconnects | Used |
| Socket fast path | Write socket trades about 150 ms after they arrive | Live tape | 1 INSERT per burst | Per burst | Used. Rows land inside the 8-block zone and are never retracted (INFERRED) |
| Commit path | Write rows, then holders, then tokens, then the cursor | Everything | 5 INSERTs and a read-modify-write of the cursor (2 statements) | Per walk step | Used. No transaction; order is the only guarantee |
| Insert-once set | Stop a trade being inserted twice | None directly | Boot: read every trade key above the cursor | Boot | Internal. Exists only because the candle views count every insert (CODE comment) |
| Pons V2 decoder | Launch, graduation flag, curve buys and sells | Board, tape, chart | none | Per log | Used. Curve layout is not source-verified; one field's meaning is disputed between code and docs |
| Flap decoder | Launch, quote, trades, tax, progress, graduation flag | Board, tape, chart | none | Per log | Used. Creator unknown, so no dev figures |
| Pool lane (Uniswap v4) | Every pool's creation and swaps, pool naming, launches from pools | Trading route, tape, board | 7 bookkeeping reads; INSERTs into 5 tables | Every 2 s | Used, with gaps: decimals marked unknown on every trade, fee unknown, quote pinned in memory only |
| `trades_secondary` writer | Swaps against a quote that is not the pinned one | None | INSERT | Per tick | Unused (no reader in any crate) |
| Token registry and resolvers | Decimals, name, symbol, supply, curve price, media by `eth_call` | Board, token page, trading guards | 4 to 7 RPC calls per token | Each step, 64 tokens per pass | Used. `resolve_media` runs twice per step |
| Token row writer | Persist the token row when it changed | Board, token page, trading | INSERT; stored-progress read per Flap token | Per commit | Used. Blocked until a full read-back of stored media succeeds |
| Holder ledger | Balances by replaying transfers, in memory | Holders tab, board figures | RPC `eth_getLogs` in 100-address chunks | Each step | Used for about 1,000 tokens only |
| Holder catch-up | Replay a token's transfers from its launch after a restart or when it enters the tracked set | Same | RPC; reads stored holder sets | Every 4th walk, 8 spans per step | Internal. Rebuilds state from history by design |
| Holder snapshot writer | Write top 100 holders, a summary and flags for every tracked token | Holders tab, board | 3 INSERTs | Whenever anything changed | Used. "The most expensive persistence this loop does: every tracked token, not only the one that moved" (CODE comment) |
| Cohorts (sniper, bundler, insider, dev) | Launch-time wallet labels | Board pills, tape flags, chart marks | none extra | With the snapshot | Used for Pons V2 only. Uses the ambiguous trader, so a router can be labelled (INFERRED) |
| Wanted-set loop | The API tells the indexer which tokens people look at, through Redis | Holders for viewed tokens | Redis | Every 10 ticks | Internal. Exists because the ledger cannot cover all tokens |
| Vitals and board cards | 5-minute strip, 1-minute bar, refreshed card, from memory | Live header, chart, board | none | Per trade and per tick | Used (push only, not stored) |
| Publisher | Push frames to Redis, relayed by the websocket server | All live updates | Redis PUBLISH | Per frame | Used |
| Quote dollar refresher | Dollar rate per quote asset from Uniswap v3 swaps, USDG peg, Coinbase for ETH | Every dollar figure | RPC | Every 30 s, in BOTH binaries | Used. One open bug: a wrong value of 3.4e40 once reached the board; root cause not found (CODE comment) |
| Image mirror | Copy token images to the CDN | Board, token page | INSERT markers | Per new image | Used |
| Backward backfill | Walk history downward | Old tokens' history | RPC | Off in the deployed manifest | Unused |
| `heal_from` / `heal_to` | Planned gap repair | None | none | Never | Unused (always 0) |
| `evm-probe` | Diagnostic | None | optional writes | Manual | Internal |
| Hood v2 stubs (heal, hot, fold, enrich, audit, read) | Planned roles | None | none | None | Stub |

### 2.2 API (`evm-api`)

| Component | Purpose | Product dependency | Queries | Background work | Status |
|---|---|---|---|---|---|
| `GET /{chain}/pulse` | Three-stage board | The board | 1 statement, 6 table scans, 7 days of trades with FINAL | 1 per 2 s for all users | Used. The heavy one |
| `GET /{chain}/board` | Flat list | A diagnostic page only | 1 statement | 1 per 2 s | Used by developers only |
| `?launchpad=` on both | Server-side filter | None (pills filter in the browser) | Same statement per filter | On demand | Unused |
| `GET /{chain}/search` | Search | Search box | 1: aggregate every token, then prefix filter | On typing | Used |
| `GET /{chain}/tokens/{t}` | One board row | Token page (4 s poll) | 1 over the token's whole trade history | Per request | Used |
| `GET /{chain}/tokens/{t}/trades` | Raw trades | None | 1 | None | Unused |
| `.../terminal/{t}/overview` | Header and windows | Token page (4 s poll) | 2 in parallel, plus an RPC call | Per request, 2 s cache | Used |
| `.../terminal/{t}/trades` | Tape | Token page (4 s poll) | 2 | Per request | Used. Paging cursor and trader filter have no caller |
| `.../terminal/{t}/candles` | Bars | Chart; also polled each minute only to learn the quote symbol | 2 to 4 | Per request | Used |
| `.../terminal/{t}/holders` | Holders tab | Token page (15 s poll) | 3 or 4, one over the token's whole trade history | Per request, 5 s cache | Used |
| `.../terminal/{t}/top-traders` | Top traders | Token page (15 s poll) | 7 to 9 chained | Per request | Used |
| `.../terminal/{t}/dev-tokens` | Creator's launches | Token page (60 s poll) | 4; three aggregate every token on the chain | Per request | Used |
| `.../terminal/{t}/marks` | Chart bubbles | Chart | 2 | Per request, 10 s cache | Used |
| `.../terminal/{t}/status` | "Is this token's history loaded" | Chart | 2 | Per request | Used. Exists only because history is incomplete |
| `.../terminal/{t}/open` | First-paint bundle | Token page open | 17 to 19 | Once per open | Used |
| `.../terminal/{t}/funding` | Who funded the creator | Token page (60 s poll) | 1, plus a provider-specific RPC | Per request, 600 s cache | Used |
| `GET /{chain}/wallets/{w}/balances` | A wallet's ETH and dollar balance | Balance chip, trade panel | 0 (RPC only) | Per request, 30 s cache | Used |
| Candle views (`candles_1s`, `candles_1m`) | Stored bars, 30-day life | Chart | In the database, on every trade insert | Created only by a manual operator pass | Used if the pass was run; unknown |
| `trader_daily` view | Per-trader daily totals, 90-day life | Top traders | In the database | Same manual pass | Used if the pass was run; unknown |
| Wanted publisher | Tell the indexer what is being viewed | Holder figures | Redis | Throttled per token | Internal |

### 2.3 Trading path (`st-api`, `/hood/*`)

| Component | Purpose | Product dependency | Queries | Background work | Status |
|---|---|---|---|---|---|
| Availability, quote, swap, order status, wallet register | Buy and sell on a curve, a v4 pool or Flap | Trade panel | Point reads of `tokens` and `pools` only, 3 s timeout, refuse on failure | None | Used, behind an allow-list flag and owner settings with no defaults |
| Pools-of-token read | Find a token's v4 pools | Trade route | Scans the chain's pools (table is sorted by pool id) | Per quote | Used. Will slow as pools grow |
| "Graduated" test | Choose curve or pool route | Trade route | Reads `graduated_block > 0` | Per quote | Broken: no writer ever sets it (VERIFIED) |
| Receipt follower | Fills and finality from receipts | Order status | Postgres and RPC | Every 2 s | Used |
| Positions table (`evm_positions`) | The user's own positions | None yet | Postgres | Recomputed from fills | Unused (no reader outside tests) |

### 2.4 Storage that exists but nothing uses

| Item | Evidence |
|---|---|
| "Hood v2" tables: `block_ledger`, `reorg_log`, `transfers`, `protocol_events`, `token_stats`, `token_meta`, `candles` (v2), `native_usd_1m`, `wallet_funding`, `audit_findings` | Not applied by the deploy script and written by no code (CODE) |
| Frontend v2 client (five files) | Marked unused in its own headers; no server serves its routes (CODE) |
| `known_funders` list | Empty on purpose (CODE) |

---

## 3. Dependency diagram

```
                          Robinhood Chain (10 blocks a second)
                                        |
                 RPC provider: one key, no fallback, free-tier 10-block cap
                    |                   |                        |
              eth_getLogs walk     websocket logs          eth_call per token
              (truth, 8 behind)    (speed only)            (decimals, name, media)
                    |                   |                        |
                    +---------+---------+                        |
                              v                                  v
                    +-------------------- evm-indexer (one process, memory is the state) ---------+
                    |  decoders: Pons V2, Flap, Uniswap v4                                        |
                    |  registry (tokens)        holder ledger (about 1,000 tokens)                |
                    |  cohorts                   vitals (5-minute strip, 1-minute bar)            |
                    |  quote dollar rates (also a second copy inside evm-api)                     |
                    +---+---------------------+---------------------------+------------------------+
                        |                     |                           |
                 INSERT (no txn)        PUBLISH frames              PUT images
                        v                     v                           v
     +------------ ClickHouse pulse_evm ------------+      Redis  ------> ws server ---> browser (live)
     | trades  --view--> candles_1s --view--> candles_1m   ^   |
     |         --view--> trader_daily                      |   | "wanted" tokens
     | tokens, pools, trades_secondary (no reader)         |   v
     | holders, token_holders, wallet_cohorts              +-- evm-api <--- browser (poll 4 s, 15 s, 60 s)
     | watermark, lane_cursors, image_mirror, quote_assets      |  reads 12 tables, 1 to 19 statements a request
     +----------------------------+------------------------+    |  also calls RPC for balances, reserves, funding
                                  |                             |
                                  | point reads (tokens, pools) |
                                  v                             |
                              st-api /hood/*  <-----------------+--- browser (trade panel)
                                  |
                          Postgres (orders, fills, positions)  +  RPC (quotes, receipts)
```

What the diagram shows:

- **The indexer's memory is the only place where current state lives.** ClickHouse holds history and snapshots. Every restart rebuilds memory with 19 kinds of read (listed in the indexer audit, section 5.2). None of those reads serves a user.
- **The read API recomputes state from history.** The board, the header, the holders tab and top traders each aggregate trades at request time.
- **Two loops exist only to work around missing state.** The wanted-set loop (API to Redis to indexer) and the holder catch-up.
- **The trading path depends on two tables only**, by point read.

---

## 4. Findings that matter for the new design

Each finding names what is wrong and where the new design answers it.

| # | Finding | Evidence | Answer in |
|---|---|---|---|
| F1 | Current state is recomputed from history on every board and header request | `/pulse` SQL (API audit 1.5.1); authors' measurement 7.7 M rows per call | `token_state`, `token_board` (04f) |
| F2 | The holder ledger is memory-only, partial, and replayed from launch after each restart | Indexer audit 4.2 | `balances` (04f), ownership (04c) |
| F3 | No reorg handling | Indexer audit 2.3; VERIFIED | Lifecycle and repair (04c section 6) |
| F4 | Finality lag is 25 to 27 minutes, not 14 to 16 | MEASURED | 04c section 3 |
| F5 | `trader` is not one thing | Indexer audit 3.2 to 3.4 | `trades.trader` and `trades.tx_from`, rule per venue (04d) |
| F6 | Pool trades are excluded from candles and trader totals | Indexer audit 3.4, view filters | Prices per raw unit; no decimals on the trade (04f rule 5) |
| F7 | Dollars are not stored and depend on read time | Indexer audit 4.5 | `quote_prices_1m`, `trades.usd_per_quote_raw` (04f) |
| F8 | Gross and net amounts are mixed: Pons buys gross, Pons sells net, Flap gross | Indexer audit 3.2 (INFERRED) | One rule: always gross, fee and tax beside it (04d) |
| F9 | Graduation block, pool and amounts are stored nowhere; the trading path's test can never be true | VERIFIED | `token_events`, `token_state.graduated_block` |
| F10 | Three independent version counters plus a fourth scheme in the pool lane; pool-lane token rows always lose | Indexer audit 2.8 | No version on events; one writer per table (04c) |
| F11 | Insert-once is enforced by a memory set re-seeded from storage | Indexer audit 2.9 | Insert tokens on fixed block windows (04c section 5) |
| F12 | A trade on an unknown curve is dropped after 3 cycles | Indexer audit 2.7 | Whole-block decoding in order; a launch is always seen before its trades (04c) |
| F13 | A graduation for a token outside the 5,000-token boot seed is missed | Indexer audit 2.7 (INFERRED) | State is loaded per token on first touch, not seeded by a limit (04c) |
| F14 | Amounts above 2^128 are rejected and the trade is lost | Indexer audit 3.2 | UInt256 |
| F15 | The cursor is a read-modify-write of one row | Indexer audit 2.4 | Append-only `checkpoints` |
| F16 | Candle and trader views need a manual operator pass with the indexer stopped | Indexer audit 4.6 | Views are part of the schema; rebuild is an INSERT SELECT per token range (04c) |
| F17 | Migration numbers 0190 to 0194 collide with different files on `dev` and `main` | Indexer audit 8 | A new database with its own migration directory (04j) |
| F18 | One RPC key, free-tier cap of 10 blocks per call against 10 blocks a second | Manifest (CODE) | Stated as a dependency, not solved by the schema (04j) |
| F19 | No metrics, no health probe on the indexer | Indexer audit 0 | `checkpoints` and `ingest_log` give lag and row counts by SQL (04c) |
| F20 | Two repo documents describe an API and a pipeline that do not exist | API audit section 0 | Noted; not a schema matter |

---

## 5. What could not be determined

| Unknown | Why | Effect on the design |
|---|---|---|
| Real request rates per route, which chart resolutions people use | No metrics, cluster stopped | Read-cost estimates use the code's poll intervals |
| Whether the Robinhood frontend branch is what production serves, and whether any production deployment of this lane exists | Only testing manifests exist | The design assumes a first production deployment |
| Row counts and sizes of the old tables today | Cluster stopped | Sizes are estimated from chain totals |
| Whether the candle and trader views were ever created on the old database | Manual pass; no record | None (they are not reused) |
| The current RPC plan | Outside the repo | Open question in 04j |
| True reorg history of the chain | Nothing ever recorded one; nothing was measuring | The design measures it (`reorg_log`) |
