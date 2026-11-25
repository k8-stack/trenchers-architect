# Phase 2: the query workload

> **Corrections, 2026-11-23 (Phase 3).** (1) The "1,100 times" figure quoted from Phase 1 is replaced by 41 to 158 times. (2) The "82% repeated work" share is my classification, not a measurement. Phase 3 measured it two ways: 28% of bytes are byte-identical statements repeated within one day (a floor), and 96% of the bytes in families keyed by one wallet or token are spent on a second or later read of that same wallet or token within the day (a ceiling, because it includes paging). See `03-root-cause-analysis.md` section 2.

**Deliverable 2 of the brief.** How the application reads ClickHouse today, measured on production and traced to the code. Read-only. No schema is designed here and no table is recommended for removal.

Labels used throughout:

- **MEASURED**: a production number from `system.query_log`, 2026-11-17 to 2026-11-22 (6 full days), unless another date is given.
- **CODE**: read from the deployed commit `7541a10fc9` of `solana-terminal`, with file and line in the evidence files.
- **INFERRED**: a conclusion that was not checked directly.
- **OCTOBER**: taken from the earlier program in `architect/clickhouse-optimization/`, with its own date.

Where the evidence is:

| File | What it holds |
|---|---|
| `02a-query-family-inventory.md` | Every one of the 196 query families with all measurements |
| `evidence/phase2/code-query-inventory-pulse.md` | About 600 market-data statements: SQL, source line, feature, tables, filters |
| `evidence/phase2/code-query-inventory-wallet-tracker.md` | The 69 wallet tracker statements: SQL, source line, trigger, feature |
| `evidence/phase2/october-research-recovered.md` | What the October program learned: 62 families, SQL, fixes, before and after |
| `evidence/phase2/*.tsv` | Raw production measurements and SQL samples |

---

## 1. The answer in short

1. **Only 13% of the bytes are read for a user who is waiting.** The wallet tracker reads 58%, the indexer's own background jobs read 28%, and user-facing screens read 13%.
2. **82% of the bytes are work that is repeated.** The same wallet, token or day is read again by a poll, a check, a rebuild or a count that comes before the real read. Only 5% of the bytes are reads that are as large as the question they answer.
3. **The wallet tracker is expensive for four reasons, and none of them is the sort key.** Its tables are sorted by wallet and its queries use that. The cost comes from re-reading whole wallets, from one large raw column, from a floor of about 60,000 rows per call, and from a few very large wallets.
4. **On 2026-11-22 one query read 19.1 TB for 5 wallets.** One wallet alone took 7.2 TB in 34,340 calls.
5. **The market-data side still pays for the `slot` sort key.** 53 query families read `pulse.trades`, almost all by token or trader. They read 14.9 TB a day.
6. **A warm token page costs no ClickHouse query. A cold one costs 11 to 13.** The card is served from memory when the token is loaded. When it is not, one page reads up to 11 tables.
7. **The same fact is stored and read in several places.** The all-time high comes from 6 stores, the latest price from 5, token name and image from 3, and the creator of a token from 5.
8. **Real SQL joins are rare.** There are 6 in the whole workload. The joining is done in the application: one query's result becomes the next query's `IN` list.
9. **The workload is changing week to week.** One wallet tracker query fell from 2.17 million calls a day to about 100 thousand after a code change on 2026-11-18. Any number here is a snapshot.

---

## 2. Who reads, and how much

**By lane (MEASURED, per day)**

| Lane | What it is | Families | Queries | TB read | Share of bytes | CPU seconds | Share of CPU |
|---|---|---:|---:|---:|---:|---:|---:|
| `wallet_tracker` | The wallet tracker's three services | 44 | 2,584,914 | 23.8 | 58% | 73,520 | 66% |
| `background` | The indexer's and API's own jobs: repair, backfill, verify, seed | 68 | 692,321 | 11.6 | 28% | 27,766 | 25% |
| `interactive` | A user is waiting: chart, tape, token page, search, tabs | 34 | 367,155 | 5.5 | 13% | 9,328 | 8% |
| `ai`, `writer`, `ops`, untagged | AI tools, writer checks, ops reads | 50 | 3,965 | 0.4 | 1% | 867 | 1% |
| **Total** | | **196** | **3,648,355** | **41.3** | | **111,481** | |

**By database user (MEASURED, per day)**

| User | Who | Queries | TB read | p95 |
|---|---|---:|---:|---:|
| `wt_walker` | Wallet tracker history walker (background) | 771,942 | 18.26 | 1,088 ms |
| `trenchers` | Indexer and API, all lanes | 1,199,078 | 17.37 | 142 ms |
| `wt_live` | Wallet tracker writer (per-trade updates) | 1,826,943 | 5.14 | 26 ms |
| `wt_api` | Wallet tracker HTTP reads (user requests) | 20,766 | 0.44 | 290 ms |
| `ops_mcp_ro` | Ad-hoc ops reads | 512 | 0.25 | 1,670 ms |

Reading this: of the wallet tracker's 23.8 TB a day, 0.44 TB is for a user request. The other 23.4 TB is its walker and its writer.

**Concentration (MEASURED):** the top 5 families read 65% of the bytes, the top 10 read 79%, the top 20 read 88% and the top 40 read 97%.

**Concurrency (MEASURED, 2026-11-22, from total query time):** the wallet tracker keeps about 2.5 queries running at all times, background 0.6 and interactive 0.08. The busiest minute had about 5 running in the wallet tracker lane and 5 in background. The server has 4 CPUs.

---

## 3. Cost ranking: the 30 heaviest families

MEASURED, per day. The full list of 196 is in `02a-query-family-inventory.md`, with CPU, memory, parts and granules for each.

| # | Family | Lane | Queries | GB read | Rows read per query | Rows returned | p95 | Why it costs (section 6) |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 1 | `wt:raw_tx_wallet` | wallet tracker | 33,632 | 9,192 | 57,066 | 998 | 2.9 s | repeated, wide column |
| 2 | `ath_seed` | background | 164,509 | 7,666 | 804,840 | 60 | 0.5 s | sort key, repeated |
| 3 | `wt:card_heads` | wallet tracker | 634,324 | 4,207 | 3,820 | 0.2 | 30 ms | repeated, wide column |
| 4 | `wt:fold_wallet_tx_page` | wallet tracker | 137,903 | 3,433 | 69,266 | 5,772 | 1.3 s | repeated, floor |
| 5 | `wt:fold_legs_page` | wallet tracker | 137,893 | 2,516 | 53,996 | 4,822 | 1.0 s | repeated, floor |
| 6 | `terminal_pools` | interactive | 1,242 | 2,035 | 9,843,545 | 6.7 | 5.0 s | sort key |
| 7 | `wt:version_probe` | wallet tracker | 20,822 | 1,291 | 974,498 | 1 | 1.9 s | repeated |
| 8 | `top_traders_rollup` | interactive | 948 | 1,049 | 5,772,271 | 21,801 | 2.6 s | as large as the question |
| 9 | `tape_page` | interactive | 2,896 | 753 | 1,591,227 | 138 | 0.6 s | sort key |
| 10 | `wt:fold_page_tx_rows` | wallet tracker | 173,928 | 624 | 61,105 | 1 | 1.2 s | repeated, floor |
| 11 | `coverage_lookup` | background | 30,233 | 517 | 313,662 | 1 | 37 ms | sort key, floor |
| 12 | `wt:fold_page_leg_rows` | wallet tracker | 173,915 | 484 | 47,555 | 1 | 0.9 s | repeated, floor |
| 13 | `counters_split` | background | 369 | 439 | 8,305,149 | 1 | 4.7 s | sort key, repeated |
| 14 | `wt:fold_wallet_tx_capped` | wallet tracker | 9,442 | 386 | 112,055 | 20,644 | 0.4 s | repeated, floor |
| 15 | `quote_price_pool` | background | 721 | 353 | 6,832,999 | 8.3 | 1.9 s | repeated |
| 16 | `chart_1s` | interactive | 127,974 | 348 | 18,147 | 27 | 0.2 s | as large as the question |
| 17 | `api_consistency_parity` | background | 66 | 301 | 30,730,124 | 1.2 | 7.6 s | sort key, repeated |
| 18 | `wt:fold_legs_capped` | wallet tracker | 9,442 | 294 | 91,713 | 17,530 | 0.3 s | repeated, floor |
| 19 | `wt:card_head_exists` | wallet tracker | 1,131,540 | 291 | 4,758 | 1 | 13 ms | repeated, floor |
| 20 | `wt:fold_page_bounds` | wallet tracker | 13,364 | 285 | 349,043 | 6.9 | 0.9 s | repeated |
| 21 | `token_card_lookup` | background | 89,517 | 265 | 23,910 | 2.1 | 0.3 s | floor, repeated |
| 22 | `chart_trades_exist` | interactive | 32,362 | 255 | 148,704 | 0 | 0.2 s | sort key, repeated |
| 23 | `wt:fold_wallet_tx` | wallet tracker | 10,569 | 242 | 63,533 | 3,274 | 1.5 s | as large as the question, floor |
| 24 | ad-hoc reads by `ops_mcp_ro` | untagged | 453 | 240 | 9,771,975 | 10 | 2.2 s | not product |
| 25 | `wt:card_positions` | wallet tracker | 1,822 | 238 | 37,626 | 2.6 | 0.7 s | wide column, floor |
| 26 | `candle_backfill` | background | 3,570 | 236 | 587,175 | 10 | 20 ms | sort key, repeated |
| 27 | `terminal_marks` | interactive | 80,709 | 235 | 14,951 | 7.7 | 38 ms | several tables |
| 28 | `ath_candle_floor` | background | 82,147 | 222 | 49,891 | 126 | 0.2 s | repeated |
| 29 | `candle_trust` | background | 3,594 | 214 | 6,631,543 | 1,219 | 1.6 s | repeated |
| 30 | `candle_repair` | background | 7,344 | 209 | 154,864 | 0.6 | 95 ms | sort key, repeated |

**Other rankings (MEASURED)**

| Ranking | Top entries |
|---|---|
| Most CPU per day | `wt:fold_wallet_tx_page` 23,816 s, `ath_seed` 16,265 s, `wt:raw_tx_wallet` 12,140 s, `wt:fold_legs_page` 11,786 s, `wt:card_heads` 6,158 s |
| Slowest p95 (20 or more calls a day) | `api_kol_day_chunk` 78.7 s, `pro_trader` 50.7 s, `card_base_bulk` 26.5 s, `wt_fills_read` 8.0 s, `api_consistency_parity` 7.6 s, `reserves_lookup` 6.2 s, `terminal_pools` 5.0 s |
| Most memory per query | `wt:card_positions` 334 MB, `wt:raw_tx_wallet` 287 MB, `api_kol_day_chunk` 170 MB, `wt:card_buckets` 170 MB, `terminal_pools` 129 MB (peak 1,529 MB) |
| Most failures per day | `wt:version_probe` 859, `wt:fold_page_bounds` 332, `ath_seed` 313, `wt:quoted_trades` 176, `terminal_pools` 106, `wt_token_identity` 104 |

---

## 4. Wallet tracker investigation

The brief asks for this first. The wallet tracker reads 23.8 TB a day, 58% of everything.

### 4.1 What it is (CODE)

It keeps an exact ledger and profit-and-loss for watched wallets. It is one program run as three services:

| Service | Database user | Job |
|---|---|---|
| Writer | `wt_live` | Takes the live stream, writes the ledger, updates each wallet's stored summary after each trade |
| API | `wt_api` | Answers HTTP requests from the main API. Computes a wallet's PnL when the stored summary cannot answer |
| Walker | `wt_walker` | Loads history, fills gaps, rebuilds summaries, and re-parses stored raw transactions after a parser change |

Its tables, all sorted by wallet first:

| Table | Rows | What one row is |
|---|---:|---|
| `raw_tx` | 934 M | One transaction for one wallet, with the whole transaction stored as a JSON `body` |
| `wallet_tx` | 1,599 M | One transaction for one wallet, decoded: balances, fees, class |
| `legs` | 839 M | One asset movement inside that transaction |
| `wallet_card` | 17,851 | The stored summary of one wallet, including two JSON columns |
| `pos_state` | 35 M | One position of one wallet, including a JSON report of about 3.4 KB |
| `wallet_bucket` | 60 M | One 15-minute PnL bucket of one wallet |

The key idea is the **fold**: PnL depends on trade order, so computing it needs every row of the wallet in order. A fold reads the whole wallet.

### 4.2 Which queries cost the most (MEASURED, per day)

| Query | User | Calls | GB read | Rows read per call | Rows returned | CPU s | What it does (CODE) |
|---|---|---:|---:|---:|---:|---:|---|
| `raw_tx_wallet` | walker | 33,632 | 9,192 | 57,066 | 998 | 12,140 | Reads 1,000 raw transaction bodies of one wallet, to re-parse them |
| `card_heads` | writer | 634,324 | 4,207 | 3,820 | 0.2 | 6,158 | Reads a wallet's stored summary before writing it |
| `fold_wallet_tx_page` | walker | 137,903 | 3,433 | 69,266 | 5,772 | 23,816 | Reads one height range of a wallet's transactions |
| `fold_legs_page` | walker | 137,893 | 2,516 | 53,996 | 4,822 | 11,786 | Reads the same height range of the wallet's legs |
| `version_probe` | walker | 20,822 | 1,291 | 974,498 | 1 | 916 | Counts a wallet's rows to see if anything changed |
| `fold_page_tx_rows` | walker | 173,928 | 624 | 61,105 | 1 | 3,636 | Counts a wallet's transactions before reading them |
| `fold_page_leg_rows` | walker | 173,915 | 484 | 47,555 | 1 | 2,905 | Counts a wallet's legs before reading them |
| `fold_wallet_tx_capped` and `fold_legs_capped` | writer | 9,442 each | 680 | 112,055 and 91,713 | 20,644 and 17,530 | 4,261 | Reads a whole wallet to start its in-memory state |
| `card_head_exists` | writer | 1,131,540 | 291 | 4,758 | 1 | 3,024 | Checks whether a wallet has a stored summary |
| `fold_page_bounds` | walker | 13,364 | 285 | 349,043 | 6.9 | 647 | Finds page boundaries for a very large wallet |
| `fold_wallet_tx` and `fold_legs` | API | 10,569 each | 417 | 63,533 and 48,873 | 3,274 and 2,563 | 2,784 | Reads a whole wallet to compute PnL for a request |
| `card_positions` | API | 1,822 | 238 | 37,626 | 2.6 | 307 | Reads a wallet's positions |

The hash-to-name matching that the code trace left open is settled: production stores the name of every wallet tracker query in `log_comment`.

### 4.3 The filters and columns (MEASURED from the query text)

- **Filters.** Every heavy query filters `chain = 'solana' AND wallet = ...`, most with a `height` range. That is the leading part of the sort key. Index use is good: `fold_wallet_tx_page` selects 37 granules across 30 parts.
- **`FINAL`.** Every ledger read uses `FINAL` to drop older versions of a row.
- **Columns.** `fold_wallet_tx_page` reads about 44 of the 52 columns. `fold_legs_page` reads 25 of 35. `raw_tx_wallet` reads the `body` column. `card_heads` reads about 43 columns including the two JSON columns.
- **Size per call.** `raw_tx_wallet` reads 273 MB per call. `card_positions` reads about 130 MB to return 2.6 rows. `card_heads` reads 6.6 MB to return 0.2 rows.

### 4.4 Why it is expensive

**Reason 1. The same wallet is read again and again (MEASURED, 2026-11-22).**

| Query | Calls | Distinct wallets | Calls per wallet | Most calls for one wallet | Share of bytes from the top 10 wallets |
|---|---:|---:|---:|---:|---:|
| `raw_tx_wallet` | 73,248 | 5 | 14,650 | 34,340 | 100% |
| `fold_wallet_tx_page` | 224,125 | 2,959 | 76 | 34,338 | 28% |
| `fold_page_tx_rows` | 263,356 | 8,215 | 32 | 34,351 | 29% |
| `card_head_exists` | 1,085,568 | 8,877 | 122 | 161,935 | 57% |
| `card_heads` | 158,874 | 8,461 | 19 | 4,648 | 16% |
| `version_probe` | 26,556 | 7,987 | 3.3 | 74 | 6% |

About 10,285 wallets have a stored summary. The wallet tracker runs 2.6 million queries a day for them.

**Reason 2. A few very large wallets.** On 2026-11-22 `raw_tx_wallet` read 19.1 TB and all of it was for 5 wallets. One wallet took 7.2 TB. The walker pages through that wallet's raw transactions 1,000 at a time, and each page selects on average 48,454 granules.

**Reason 3. One wide column.** `raw_tx.body` is 85.6% of a 597 GiB table. The re-parse job reads it for every stored transaction after each parser change. The parser is at version 13 (CODE).

**Reason 4. A floor of about 60,000 rows per call.** A wallet has rows in nearly every part of the table. ClickHouse must read at least one granule from each part. `wallet_tx` has about 30 parts at 2,048 rows per granule, which is about 61,000 rows. A query that returns one number still reads 61,105 rows. The same holds for `legs` (23 parts, 47,555 rows) and `raw_tx` (58 parts at 1,024).

**Reason 5. A count before each read, and a read before each write (CODE, confirmed by matching call counts).**

- The two count queries run 173,928 and 173,915 times a day, in pairs, before the read that follows. They read the same granules as that read.
- `card_head_exists` and `card_heads` run before every summary write. A catch-up for a large wallet reads the head three times.
- `version_probe` counts every row of a wallet to decide whether to read every row of that wallet.

**Reason 6. Summaries are rebuilt from the full history.** When a wallet's in-memory state is missing, the writer reads the whole wallet to rebuild it (`fold_wallet_tx_capped`). The writer holds at most 50,000 positions in memory and drops the rest (CODE). The walker rebuilds a wallet after each finished gap-fill job. A code comment records about 38,000 such jobs a day on 2026-11-22, mostly for the same few wallets.

### 4.5 Is it scanning history it does not need? (answers to the brief's questions)

| Question | Answer | Basis |
|---|---|---|
| Are queries scanning history unnecessarily? | Yes, by design. A fold needs the whole wallet, and four different triggers each start a full read: a user request with a stale cache, a missing in-memory state, a finished gap-fill job, and a parser change | CODE, with MEASURED call counts |
| Are several queries fetching overlapping data? | Yes. Count then read, probe then read, head read before write, and `wallet_tx` and `legs` always read for the same wallet and height range | CODE and MEASURED pairs |
| Is the sort key wrong? | No. Filters match the key and granule selection is tight | MEASURED |
| Is it user traffic? | No. 0.44 of 23.8 TB a day is the API user | MEASURED |

### 4.6 It is moving (MEASURED, per day)

| Query | 11-17 | 11-18 | 11-19 | 11-20 | 11-21 | 11-22 |
|---|---:|---:|---:|---:|---:|---:|
| `raw_tx_wallet` GB | 10,783 | 1,247 | 1,292 | 6,410 | 16,321 | 19,100 |
| `card_heads` calls | 2,174,876 | 1,227,109 | 105,074 | 74,093 | 65,900 | 158,874 |
| `card_head_exists` calls | 0 | 1,061,953 | 2,057,330 | 1,487,902 | 1,096,488 | 1,085,568 |
| `fold_wallet_tx_page` GB | 2,396 | 1,802 | 3,194 | 3,974 | 3,881 | 5,350 |

`card_heads` fell 20 times when a cheap existence check was put in front of it on 2026-11-18. `raw_tx_wallet` follows the re-parse job, which runs in bursts. More changes shipped on 2026-11-23 and are not in these numbers.

---

## 5. Product feature to query map

From the code. "RAM" means the answer is served from memory with no ClickHouse query at request time.

### 5.1 Token and market features

| Feature | Queries at request time | Tables read |
|---|---|---|
| Token page, token loaded in memory | none (RAM) | none |
| Token page, token not in memory ("cold card") | 11 to 13, six of them in parallel | `token_card`, `trades`, `mint_price_summary`, `mint_daily`, `pools`, `cohorts`, `candles_1m_last_close`, `dex_checked`, `holder_snapshots`, `holder_state`, `creates` |
| Opening a token (the page bundle) | chart, completeness, first fill, plus the cold card and a cold tape if the token is not in memory | `candles_1s` or `candles_1m`, `candles_1m_day_high`, `coverage`, `mint_first_fill`, `mint_price_summary`, plus the cold card tables |
| Chart | `chart_1s` or `chart_1m`; then `chart_day_bounds`; if empty, `chart_trades_exist`; if trades exist, `chart_from_trades` | one of 8 candle tables, `candles_1m_day_high`, `trades`, `mint_first_fill`, `pools` |
| Trade tape, first page | none (RAM) for a loaded token | none |
| Trade tape, older pages or cold token | `tape_page` | `trades`, `mint_price_summary`, `pools`, `creates` |
| Trade markers on the chart | `terminal_marks` | `trades_marks` (or `trades`), `graduations`, `dex_orders`, `fee_claims`, `token_boosts`, `creates` |
| Top Traders tab | `top_traders_rollup` or `top_traders`, then `trader_funders`, `terminal_holder_flows`, `terminal_holder_fanout` | `trader_pnl_daily`, `trades`, `wallet_links`, `transfers` |
| Holders tab | `holder_book_read`, `holder_state_owners`, the Top Traders aggregate, `trader_funders`, flows | `holder_book`, `holder_book_meta`, `holder_state`, `transfers`, `trades`, `trader_pnl_daily`, `wallet_links` |
| Pools tab | `terminal_pools` (6 statements) | `pools`, `trades`, `creates`, `mint_daily` |
| Dev tokens tab | `dev_tokens` | `creates`, `graduations` |
| Token search | RAM for loaded tokens; `search_mint_in` for the rest | `token_card`, `creates`, `mint_price_summary`, `mint_daily`, `trades` |
| Pulse boards, Discover, trending, rankings | none found (RAM) | none (INFERRED: not traced past the handler) |
| Position cards in bulk | RAM, else `tokens_batch_cold` (4 batch reads for up to 100 tokens) | `token_card`, `mint_price_summary`, `candles_1m`, `holder_snapshots` |
| Portfolio and positions | `api_identity_lookup`, `api_last_trade_price`, `api_cost_basis_lookup` | `creates`, `candles_1m_last_close`, `trades`, `transfers` |
| KOL leaderboard | `api_kol_day_chunk` and helpers | `trades` by trader |
| AI tools | `ai_token_summary`, `ai_pulse_window`, `ai_token_traders`, `ai_market_sql` | `trades`, `creates`, `graduations`, `cohorts` |
| Bots, sniper, copy trade | no ClickHouse query. They use the API or the wallet tracker over HTTP | none |

### 5.2 Wallet features

| Feature | Queries | Tables | Live in production? |
|---|---|---|---|
| Wallet scan card (hover or click on a wallet) | stored summary read; if it cannot answer, `version_probe` then a full fold; plus up to 8 activity pages | `wallet_card`, `pos_state`, `wallet_bucket`, `wallet_tx`, `legs` | yes |
| Wallet activity tab | `activity_page`, `activity_legs` | `wallet_tx`, `legs` | yes |
| Transfers tab | the same two, per wallet | `wallet_tx`, `legs` | yes |
| Tokens created by a wallet | `wallet_created_mints` (reads the whole wallet) | `wallet_tx` | yes |
| Monitor tab, Live Trades, tracked-wallet list | none from the tracker | none | no. The switch `WT_TRACKER_STRICT` is off in the manifest (INFERRED from the manifest, not checked on a running pod) |
| Per-trade summary update (internal) | head read, position read, sometimes a full wallet read | `wallet_card`, `pos_state`, `pos_ckpt`, `wallet_tx`, `legs` | yes |
| History walk, gap fill, rebuild, re-parse (internal) | `raw_tx_wallet`, the count pair, the page pair, `version_probe` | `raw_tx`, `wallet_tx`, `legs` | yes |

### 5.3 What the features in the brief's list map to

| Feature in the brief | Where the answer comes from today |
|---|---|
| Token detail page | RAM, or 11 to 13 queries when cold |
| Token search | RAM, or `search_mint_in` |
| Token trade history, latest trades | RAM for the newest trades; `tape_page` on `trades` for the rest |
| OHLCV candles | 8 candle tables, with a fallback to raw `trades` |
| Trending tokens, token rankings | RAM (INFERRED) |
| Wallet profile, wallet PnL | stored wallet summary, or a full fold of the wallet |
| Wallet trade history | `wallet_tx` and `legs` |
| Wallet holdings | `pos_state` |
| Holder analytics | `holder_book`, `holder_state`, `holder_snapshots`, `transfers` |
| Bot strategy | no ClickHouse on the bot path |
| Backtesting | not found in the read workload. A lab database holds bot signal frames (OCTOBER). Not traced |

---

## 6. Read amplification: why each read is as large as it is

"Amplification" is rows read divided by rows returned.

### 6.1 The five causes

| Cause | What it means | Share of bytes that carry this cause | Examples |
|---|---|---:|---|
| **Repeated work** | The same wallet, token or day is read again by a poll, a check, a count or a rebuild | 82% | all the wallet tracker reads, `ath_seed`, `counters_split`, `candle_trust` |
| **Granule floor** | One granule is read in every part, whatever the answer size | 35% | every "one row per token" lookup, every wallet tracker count |
| **Wide column** | A large JSON or text column is read with the row | 33% | `raw_tx.body`, `wallet_card` JSON, `pos_state.report` |
| **Sort key mismatch** | The filter column is not the leading sort column | 32% | every read of `trades` by token or trader |
| **As large as the question** | The read is honest: the answer needs these rows | 5% | `chart_1s`, `top_traders_rollup`, a fold for a user request |

A family can carry more than one cause, so the shares add up to more than 100%. The cause of each family is in the last column of `02a-query-family-inventory.md`. The assignment is my reading of the SQL and the code, not a measurement.

### 6.2 Sort key mismatch: reads of `pulse.trades` (MEASURED)

53 families read `pulse.trades`. Together they read 14.9 TB a day. The heaviest:

| Family | Filter (from the SQL) | Rows read per query | Rows returned | GB/day |
|---|---|---:|---:|---:|
| `ath_seed` (the part on `trades`) | one token, whole life | 9,038,793 | 1 | about 4,200 on 11-22 |
| `terminal_pools` | one token and its pools, 24 hours | 13,682,295 | 5 | 2,035 |
| `tape_page` | one token, a time window | 1,591,227 | 138 | 753 |
| `coverage_lookup` (the part on `trades`) | one token, whole life: min and max slot, count | 27,692,935 | 1 | about 410 on 11-22 |
| `counters_split` | one token | 8,305,149 | 1 | 439 |
| `api_consistency_parity` | 5 tokens and a list of signatures | 30,730,124 | 1.2 | 301 |
| `chart_trades_exist` | one token, a time window, `LIMIT 1` | 148,704 | 0 | 255 |
| `candle_backfill` | whole days | 587,175 | 10 | 236 |
| `api_kol_day_chunk` | a list of traders, one day | 16,222,298 | 2,771 | 116 |
| `ai_pulse_window`, `ai_token_summary` | one token | 4,963,741 and 2,831,169 | 1 | 100 |

Two details from the samples:

- `terminal_pools` is listed against the small `pools` table, but its bytes come from a 24-hour scan of `trades`. One statement read 775 of that day's bytes for 330 calls.
- `chart_trades_exist` asks "is there any trade for this token in this window" with `LIMIT 1`. It runs 32,362 times a day, reads 148,704 rows each time, and returns nothing almost every time. It runs only after a candle read came back empty (CODE).

Phase 1 and Phase 3 measured the same question from the index side: the slot-sorted table reads 41 to 158 times more rows than the token-sorted copy for the same token and window (corrected figure, see `03-root-cause-analysis.md`).

### 6.3 Granule floor: lookups of one row (MEASURED)

| Family | Table | Parts read | Granules read | Rows read per query | Rows returned |
|---|---|---:|---:|---:|---:|
| `wt:fold_page_tx_rows` | `wallet_tx` | 30 | 33 | 61,105 | 1 |
| `terminal_completeness` | `coverage` | 7 | 7 | 41,072 | 0.6 |
| `token_completeness` | `token_completeness` | 5 | 5 | 36,644 | 0.3 |
| `holder_meta` | `holder_book_meta` | 7 | 7 | 35,493 | 0.6 |
| `graduations_lookup` | `graduations` | 5 | 5 | 30,754 | 0.6 |
| `token_card_lookup` | `token_card` | 12 | 25 | 23,910 | 2.1 |
| `mint_daily_counters` | `mint_daily` | 12 | 12 | 10,502 | 1 |
| `card_base` | `mint_daily` | 12 | 12 | 10,493 | 1 |
| `cohort_backfill` | `cohorts` | 13 | 15 | 4,725 | 1.4 |
| `wt:card_head_exists` | `wallet_card` | 2 | 2 | 4,758 | 1 |

In every row, granules read is equal to parts read, or close to it. The index is doing its job. The read is "one granule per part", and the size of the read is set by how many parts the table has and how many rows one granule holds. `coverage` at 8,192 rows per granule costs 41,072 rows. `cohorts` at 256 costs 4,725.

### 6.4 Repeated work (CODE, with MEASURED volumes)

| Pattern | Families | GB/day |
|---|---|---:|
| Re-parse of stored raw transactions | `wt:raw_tx_wallet` | 9,192 |
| Re-computing the all-time high from history at the end of every counter rebuild | `ath_seed`, `ath_candle_floor` | 7,888 |
| Read before write | `wt:card_heads`, `wt:card_head_exists`, `token_card_lookup`, `wt:card_position_vers` | 4,821 |
| Count or probe before the real read | `wt:version_probe`, `wt:fold_page_tx_rows`, `wt:fold_page_leg_rows`, `wt:fold_page_bounds` | 2,684 |
| Re-reading a wallet page by page | `wt:fold_wallet_tx_page`, `wt:fold_legs_page` | 5,949 |
| Verifying a rollup against raw trades | `counters_split`, `rollup_repair`, `counters_reconcile`, `fold_confirm`, `consistency_jobs`, `api_consistency_parity` | 1,167 |
| Candle checks that re-read a day of trades | `candle_backfill`, `candle_trust`, `candle_repair` | 659 |
| Polling a registry | `quote_price_pool` (reads 6.8 million rows of `pools` per call, 721 times a day) | 353 |

None of this is a user request.

### 6.5 Honest reads

| Family | What it answers | Rows read | Rows returned |
|---|---|---:|---:|
| `chart_1s` | Bars for one token and a time window | 18,147 | 27 |
| `chart_1m` | Bars for one token and a time window | 4,742 | 17 |
| `top_traders_rollup` | Every trader of one token, ranked | 5,772,271 | 21,801 |
| `terminal_holder_flows` | Transfer flows for a list of wallets on one token | 121,854 | 79 |
| `wt:fold_wallet_tx` | A whole wallet, for a PnL request | 63,533 | 3,274 |

`top_traders_rollup` is the largest honest read: 1,049 GB a day. It reads every (trader, day) row of a token to rank the traders.

---

## 7. Overlapping data requirements

The same fact, stored and read in more than one place (CODE). File and line for each site is in `evidence/phase2/code-query-inventory-pulse.md`, section 5.

| Fact | Where it is read from | Stores |
|---|---|---:|
| All-time high of a token | `mint_price_summary.ath_high`, `mint_daily.high`, `candles_1m`, raw `trades`, `candles_usd_1m`, `candles_1m_day_high` | 6 |
| Creator of a token | `creates.creator`, `token_card.creator`, `cohorts.creator`, `creates_mint_genesis`, `trades.creator` | 5 |
| First trade or start of history | `mint_price_summary`, `mint_first_fill`, `candles_1m`, `mint_daily`, `coverage`, raw `trades`, `creates`, `token_card.create_slot` | 8 |
| Latest price | `candles_1m_last_close` (read from 4 places), `mint_price_summary`, raw `trades`, the candle tables, memory | 5 |
| Holder counts and balances | `holder_book`, `holder_state`, `holder_book_meta`, `holder_snapshots`, `transfers`, memory | 6 |
| Volume, trade counts, fees | `mint_daily`, raw `trades`, the candle tables, `trader_pnl_daily`, `trades_marks` | 5 |
| Token name, symbol, image | `token_card`, `creates`, `wt.token_identity` | 3 |
| A wallet's PnL and cost basis | `trades`, `trader_pnl_daily`, `wt.fills`, `wallet_tracker.*`. The cost formula is written three times in the API | 4 |
| History completeness | `coverage`, `token_completeness`, `trades_marks_coverage`, candle ledgers | 4 |
| Pools and reserves | `pools`, `liquidity_events`, raw `trades` | 3 |
| SOL/USD per minute | `pulse.sol_usd_minute`, `wallet_tracker.sol_usd_minute` | 2 |
| A wallet's transactions | `raw_tx` (raw), `wallet_tx`, `legs`, and `pulse.trades` for the trade itself | 4 |

**Which overlaps are the same requirement, and which are independent**

| Group | Verdict | Reason |
|---|---|---|
| All-time high, latest price, first trade, volume and counts | The same requirement: a small set of running facts per token | Each exists because reading `trades` by token is too expensive, so the answer was saved somewhere. The card takes the maximum of several of them |
| Token name, symbol, image, creator | The same requirement: token identity | Three stores were filled by three different pipelines. A repair job (`creator_repair`) exists because they disagree |
| Holder book, holder state, snapshots | Related but not identical | Current balances, a top-N view and a history of counts are different questions |
| Candles in SOL, USD, per quote asset, per pool | The same shape, four times | Different price units or grouping of the same trades |
| Market-data trades and wallet tracker ledger | Independent | The wallet tracker records every asset movement of a wallet, not only trades, and has its own correctness rules |
| Completeness ledgers | Independent of product data | Bookkeeping about the data, not the data |

---

## 8. Joins and repeated lookups

### 8.1 SQL joins (CODE)

There are 6 statements with a SQL `JOIN` in the read workload:

| Statement | Join | Lane |
|---|---|---|
| `ath_seed`, statement 3 | `candles_1m` LEFT JOIN `token_card` LEFT JOIN `mint_price_summary` | background |
| `token_card_backfill`, statement 3 | `creates` LEFT JOIN `wt.token_identity` LEFT JOIN `graduations` | background |
| `cohort_rederive` | `trades` (or `trades_marks`) INNER JOIN an inline list | background |
| `pro_trader`, statement 8 | `system.parts` LEFT JOIN `mint_daily_repair_pending` | background |
| `dev_ratio`, statement 3 | `graduations` INNER JOIN `creates` | not called at this commit |
| wallet tracker schema checks | CROSS JOIN of two `system.tables` reads | boot |

No user-facing query uses a SQL join.

### 8.2 Joins done in the application (CODE)

This is how the workload really joins: a query returns a list, and the list becomes the `IN (...)` of the next query.

| Feature | Chain |
|---|---|
| Top Traders and Holders | ranked wallets from `trades` or `trader_pnl_daily` go into `wallet IN` for `wallet_links`, then into `transfers`, then the flows feed a fan-out read of `transfers` |
| Chart | day bounds from `candles_1m_day_high` set the time range; a coverage read picks the candle table; an empty result triggers an existence check on `trades`; a hit triggers a raw fold of `trades` |
| Cold token card | six parallel reads of six tables, then up to five more depending on what came back |
| Portfolio | positions from Postgres go into `mint IN` for `creates`, `candles_1m_last_close` and `trades` |
| KOL leaderboard | the KOL wallet list goes into `trader IN` on `trades`, one day per statement |
| Dev tokens | `creates` by creator, then `creates` again by token, then `graduations` |
| Wallet activity | a page of `wallet_tx`, then `legs` for that page's height range |

### 8.3 Repeated lookups (CODE, with MEASURED calls per day)

| Lookup | Calls/day | What repeats |
|---|---:|---|
| `wt:card_head_exists` then `wt:card_heads` | 1,131,540 and 634,324 | Read the stored summary before every write of it |
| `wt:fold_page_tx_rows` and `wt:fold_page_leg_rows` | 173,928 each | Count before each read |
| `token_card_lookup` | 89,517 | Read the stored card before writing it, in batches of up to 128 tokens |
| `mint_daily_counters` and `card_base` | 109,002 and 42,091 | Two families, the same SQL, the same table |
| `identity_lookup` and `api_identity_lookup` | 33,468 and 14,416 | The indexer and the API read the same columns of `creates` for the same purpose |
| `coverage_lookup` and `terminal_completeness` | 30,233 and 15,872 | The same `coverage` row, read by a background job and by the page |
| `chart_trades_exist` | 32,362 | Asked after every empty candle read |
| `pulse.watermark` | read by three loops every 30 to 60 seconds | One small row |

---

## 9. What this means for a new schema (opportunities, not a design)

Each item is something the evidence supports looking at in Phase 3 and Phase 4. Nothing here is decided.

| # | Opportunity | Evidence | How strong |
|---:|---|---|---|
| 1 | Organise trades for reads by token | 14.9 TB a day in 53 families, almost all filtered by token; 41 to 158 times fewer rows on a token-sorted copy (corrected in Phase 3) | Strong, measured |
| 2 | Plan separately for reads by trader | The KOL leaderboard, cost basis and wallet features filter trades by trader. A token-first table does not serve them. `api_kol_day_chunk` has a p95 of 78.7 s | Strong, measured |
| 3 | Keep the per-token running facts in one place | All-time high in 6 stores, first trade in 8, latest price in 5; a cold card reads 11 tables | Strong, from code |
| 4 | Size granules and limit parts for point lookups | Every one-row lookup reads one granule per part; 256 rows per granule cost 4,725 rows, 8,192 cost 41,072 | Strong, measured |
| 5 | Keep large blobs out of rows that are read often | `wallet_card`, `pos_state.report` and `raw_tx.body` make small answers cost 7 to 273 MB | Strong, measured |
| 6 | Make "has anything changed" cheap | `version_probe`, the count pair and `chart_trades_exist` read thousands to millions of rows for a yes or no | Strong, measured |
| 7 | Design state so it can be updated from the last checkpoint, not from history | Full-wallet folds, all-time-high seeds and counter rebuilds all start from the beginning | Strong, from code and October |
| 8 | Decide how many candle tables are really needed | 8 candle tables of one shape; the chart picks one and can fall back to raw trades | Medium. Needs the Phase 3 trade-off |
| 9 | Plan for very large wallets and very large tokens as their own case | 5 wallets took 19.1 TB in one day; the busiest token dominates trades reads | Strong, measured |
| 10 | Keep identity in one store | Three stores, a repair job because they disagree, two families reading the same columns | Medium, from code |

A caution that the evidence also supports: **a better schema alone would not remove most of today's bytes.** 82% of the bytes are repeated work, and that is application behaviour. The October program cut reads from 68.7 to about 10.5 TB a day mostly by removing work, not by changing tables (OCTOBER, 2026-10-30). The new chain needs both: tables that make the honest reads cheap, and state that does not need to be re-derived.

---

## 10. Unresolved questions and missing evidence

| # | Gap | Why it matters | How to close it |
|---:|---|---|---|
| 1 | Which feature flags are on in production | Several read paths are behind flags. The manifests pin only some | Read the environment of the running pods |
| 2 | The frontend version in production | Poll intervals were read from a working tree dated 2026-11-17 on a feature branch | Check the deployed frontend commit |
| 3 | The split of one family's bytes across its statements | The hourly rollup has one row per family and table. This report used one day of per-statement data (2026-11-22) | Repeat the per-statement query for more days |
| 4 | Whether Pulse boards, Discover, trending and rankings ever read ClickHouse | They looked like memory-only, but were traced only to the handler | Trace the registry page functions |
| 5 | Backtesting and bot-strategy reads | Not found in this workload. The lab database was not examined | Inspect `clickhouse-lab-0` and the code that reads it |
| 6 | Why some key lookups read more than one granule per part | `wt_token_identity` reads 923,365 rows for 150 returned, `dex_checked_lookup` 429,003 for 0.4 | `EXPLAIN indexes = 1` on a sample of each |
| 7 | Whether the wallet tracker numbers are stable | The code changed on 11-18 and 11-23, and the re-parse job runs in bursts | Re-measure after a quiet week |
| 8 | Query concurrency | Only an average from total query time was computed. There is no per-second view | `system.metric_log` or a Prometheus series |
| 9 | Granules read for the heaviest families, per statement | Averages per family are measured. Per-statement `EXPLAIN` was done only for `trades` in Phase 1 | `EXPLAIN indexes = 1` per heavy statement in Phase 3 |
| 10 | What Robinhood Chain traffic will look like | No production traffic exists. This report assumes the Solana feature mix carries over | State the assumption and revisit after launch |
| 11 | Code comments that describe `trades` as token-first | Two files say so (migration 0092). Production is slot-first, measured in Phase 1. The comments are out of date or describe a table that was never switched on | No action. Noted so nobody trusts the comments |
| 12 | The October cause list for today's background jobs | October closed many of them. This report did not re-check each one against today's code | Phase 3 can cross-check the ten October causes against the current top families |

---

## 11. Next step

Phase 3: the performance bottleneck report. It ranks the schema-level and query-level problems by impact, using the Phase 1 table facts and the Phase 2 workload. Waiting for the go-ahead before starting.
