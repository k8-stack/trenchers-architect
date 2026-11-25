# Phase 4i: capacity and performance model

How much data, how many writes, how much merging and how much reading the design implies.

**Read this first.** Nothing in this file is a measurement of the proposed schema. No Robinhood data is loaded anywhere I could reach, and I could not run a scratch ClickHouse in this session. Every figure is one of:

| Label | Meaning |
|---|---|
| MEASURED | Read from the chain RPC on 2026-11-23, or measured on Solana production in Phases 1 to 3 |
| DOC | Stated in the load handoff or a repo document |
| ESTIMATE | My arithmetic. The formula is shown. Ranges are wide on purpose |
| HYPOTHESIS | Depends on ClickHouse behaviour that must be tested |

The two inputs with the widest error are the number of trades and the number of distinct (token, holder) pairs. Both can be counted exactly from the archive in a few minutes before the load (section 8).

---

## 1. The answer in short

| Question | Answer | Label |
|---|---|---|
| Size after loading history | 60 to 130 GB | ESTIMATE |
| Growth per year at recent activity | 85 to 300 GB | ESTIMATE |
| The handoff's own estimate for decoded history | 350 to 500 GB, plus 150 to 200 GB raw staging | DOC |
| Largest table | `trades`: 25 to 55 GB now. A third of it is transaction hashes | ESTIMATE |
| Inserts | 12 per 2-second window, about 6 a second | Design |
| Rows inserted per day | 60 to 160 million, most of them balance changes and raw logs | ESTIMATE |
| Bytes merged per day | 30 to 300 GB written by merges | ESTIMATE from Solana ratios |
| Board read | 20,000 to 100,000 rows every 2 seconds, whatever the trade volume | ESTIMATE |
| Today's board read | 7.7 million rows per call, growing with trades | DOC (authors' measurement) |
| Smallest read for a token's newest trades | 3,000 to 6,000 rows | ESTIMATE |
| Same read on Solana's token-sorted copy | about 164,000 rows | MEASURED |

---

## 2. Inputs

### 2.1 Chain

| Input | Value | Label |
|---|---|---|
| Blocks so far | 121.5 million (head on 2026-11-23) | MEASURED |
| Block rate | 9.07 to 9.98 a second: 784,000 to 862,000 a day | MEASURED |
| History in the archive | 120,626,216 blocks; 1,228,551,712 transactions; 2,761,249,919 selected logs; 141.97 GB | DOC |
| Chain really active since | 2026-07-02 (block 1,000,000). 143 days to the archive's end | MEASURED |
| Transactions per day, average since July | 8.55 million | ESTIMATE (total / days) |
| Selected logs per day, average since July | 19.3 million | ESTIMATE |
| Transactions per day, last 2 days | about 20 million | ESTIMATE from 6 blocks: weak |
| Selected logs per day, last 2 days | 20 to 53 million | ESTIMATE from 2 blocks: weak |
| ERC-20 Transfers among selected logs | about 2.0 billion of 2.76 billion (72%) | DOC |
| Other selected logs (swaps, sync, mint, burn, launch events) | about 0.76 billion | Derived |
| Largest block seen | 482 transactions, 14.9 million gas | MEASURED |
| Finalized lag | 15,000 to 16,100 blocks | MEASURED |

### 2.2 Derived row counts

| Quantity | Estimate | How |
|---|---|---|
| Trades in history | 0.25 to 0.5 billion | A third to two thirds of the 0.76 billion non-transfer logs. The rest are Sync, Mint, Burn, PairCreated and launch events. Cross-check: the old lane wrote about 900,000 Pons trades a day in September (DOC), which alone is about 100 million over the active period |
| Trades per day, average | 1.7 to 3.5 million | History / 143 days |
| Trades per day, recent | 4 to 8 million | Scaled by the recent rise in transactions (weak) |
| Transfers per day | 14 million average; 15 to 38 million recent | 72% of selected logs |
| Balance-change rows per day | 28 to 75 million | 2 per transfer, less netting inside a window |
| Distinct (token, holder) pairs | 100 to 400 million | Not derivable from totals. Guess: about 1 million tokens at 100 to 400 holders ever. COUNT THIS before the load |
| Distinct (token, trader) pairs | 100 to 200 million | Trades / 2 to 3 trades per pair |
| One-minute bars in history | 80 to 150 million | Trades / 3 to 5 per bar |
| Tokens | 0.3 to 1 million | 96,692 on 2026-09-13 (DOC); about 2,000 to 3,000 launches a day since (Doppler 990, Flap 622 in sampled days: DOC) |
| Tokens active in 7 days | 20,000 to 100,000 | New launches in 7 days plus older tokens still moving |
| Pools | 0.2 to 0.5 million | V2 factory alone has 151,553 pairs (DOC); about 250 new v4 pools a day |

---

## 3. Storage

Bytes per row are compressed sizes, estimated column by column. Random bytes (hashes, addresses in random order) do not compress; everything else is assumed to compress as similar Solana columns did.

| Table | Rows | Bytes per row | Size now | Growth per year |
|---|---|---|---|---|
| `trades` | 0.25 to 0.5 B | 95 to 110 (32 of them the transaction hash) | 25 to 55 GB | 60 to 220 GB |
| `candles_1m` | 80 to 150 M | about 110 | 9 to 17 GB | 12 to 40 GB |
| `candles_1h` | about a fifth of that | about 110 | 2 to 4 GB | 3 to 8 GB |
| `token_trader_stats` | 100 to 200 M | about 70 | 7 to 14 GB | 5 to 15 GB |
| `balances` | 100 to 400 M | about 36 | 4 to 15 GB | 3 to 10 GB |
| `token_state` | 0.3 to 1 M (after merges) | about 250 | under 1 GB | small |
| `token_board` | 20,000 to 100,000 | about 250 | under 0.1 GB | none |
| `tokens`, `token_meta`, `pools` and their copies | 1 to 3 M | 80 to 300 | under 1 GB | small |
| `token_events` | a few M | about 80 | under 1 GB | small |
| `blocks` | 121 M, +25 M a month | about 8, plus 32 for the newest 90 days | about 3.5 GB | about 2.5 GB |
| `quote_prices_1m` | up to 30 M a year | about 16 | under 0.5 GB | under 0.5 GB |
| `raw_logs` (hot tail, about 4 folders) | 100 to 240 M | about 50 | 5 to 12 GB | none (steady) |
| `raw_transactions` (hot tail) | 40 to 96 M | about 70 | 3 to 7 GB | none (steady) |
| Control tables | small | | under 0.5 GB | none |
| **Total** | | | **60 to 130 GB** | **85 to 300 GB** |

For scale: Solana's ClickHouse holds about 1.8 TB, of which the wallet tracker is 646 GiB and signatures stored as text are 605 GiB (MEASURED).

**Where the bytes go, and the levers.**

| Lever | Saves | Cost |
|---|---|---|
| Transaction hash on `trades` (32 bytes, a third of the table) | Dropping it saves 8 to 16 GB now | The tape's explorer link would need a lookup by (block, log). Kept: the link is on every tape row |
| `tx_from` beside `trader` | Dropping it saves about 10% | Loses the ability to change the trader rule without re-decoding. Kept until product answers P3 |
| Not storing transfers | About 90 GB (2 billion rows at about 45 bytes) | None today (no reader) |
| Not storing 1-second bars | Unknown, larger than the 1-minute table | Sub-minute charts read trades |
| Raw in the archive, not in ClickHouse | 100 to 150 GB | Old-history re-decodes read Parquet |

---

## 4. Ingestion

### 4.1 Per window

A window is 20 blocks, about 2 seconds.

| | Average day | Busy (recent) | Peak block seen |
|---|---|---|---|
| Selected logs in a window | about 450 | 500 to 1,200 | one block held 482 transactions |
| Trades | 40 to 80 | 90 to 190 | |
| Balance-change rows | 650 to 900 | 700 to 1,700 | |
| `token_state` rows | 20 to 100 | up to a few hundred | |
| Inserts | 12 | 12 | 12 |

All ESTIMATE (daily figures divided by 43,200 windows).

### 4.2 Per day

| Table | Inserts | Rows inserted | Bytes inserted |
|---|---|---|---|
| `raw_logs` | 43,200 | 20 to 50 M | 1 to 2.5 GB |
| `raw_transactions` | 43,200 | 8.5 to 20 M | 0.6 to 1.4 GB |
| `balances` | 43,200 | 28 to 75 M | 1.1 to 3 GB |
| `trades` | 43,200 | 1.7 to 8 M | 0.2 to 0.9 GB |
| `candles_1m`, `candles_1h`, `token_trader_stats` (by view) | 43,200 each | up to one row per trade each | 0.4 to 2 GB together |
| `token_state` (+ `token_board` by view) | 43,200 | 1 to 8 M, twice | 0.5 to 4 GB |
| Everything else | 43,200 each | small | under 0.2 GB |
| **Total** | about 520,000 statements, about 650,000 new parts | 60 to 160 M | 4 to 14 GB |

For scale: the Solana wallet tracker makes 88,395 inserts a day into `wallet_tx` alone and merges 18.8 bytes per byte inserted (MEASURED).

**New parts per day is the number to watch.** Each insert makes one part in each table it reaches (views included). About 15 parts per window is about 650,000 small parts a day across all tables, 43,200 per table. Each is a few hundred rows and merges away within seconds. HYPOTHESIS: the server keeps up with ease, as it does on Solana at similar per-table rates. If not, the window goes from 20 to 50 blocks (5 seconds), which cuts parts 2.5 times and costs 3 seconds of freshness on polled reads. The live push is not affected.

### 4.3 History load

| | Value | Label |
|---|---|---|
| Rows to read | 4.11 billion (blocks, transactions, logs) | DOC |
| Window in replay mode | 100,000 blocks: about 1,200 windows | Design |
| Rows written | about 4.5 to 5.5 billion (4 billion balance changes before netting, 0.25 to 0.5 billion trades and their views) | ESTIMATE |
| Time at 200,000 source rows a second | about 6 hours | ESTIMATE. The rate is a guess until the fold exists |
| Enrichment afterwards | 4 to 7 RPC calls per token for 0.3 to 1 million tokens: 1 to 7 million calls | ESTIMATE. This, not the database, sets how soon every token shows a name and decimals |

---

## 5. Merges

Solana measured how many bytes merges write per byte inserted (Phase 3): about 5 for day partitions, 8 to 27 for month partitions and for unpartitioned tables.

| Table | Partition | Bytes inserted a day | Ratio assumed | Merge writes a day |
|---|---|---|---|---|
| `raw_logs`, `raw_transactions` | 1,000,000 blocks (about 1.2 days) | 1.6 to 3.9 GB | 5 | 8 to 20 GB |
| `trades` | month | 0.2 to 0.9 GB | 8 to 27 | 2 to 24 GB |
| `balances` | none | 1.1 to 3 GB | 8 to 27 | 9 to 80 GB |
| Views of `trades` | month, year, none | 0.4 to 2 GB | 8 to 27 | 3 to 54 GB |
| `token_state`, `token_board` | none | 0.5 to 4 GB | 8 to 27 | 4 to 108 GB |
| **Total** | | 4 to 14 GB | | **30 to 300 GB** |

All ESTIMATE. 300 GB a day is 3.5 MB a second on average.

**Collapsing tables merge better than the ratio suggests.** `balances` and `token_state` shrink when merged: many rows for one key become one. A merge that reads 1 GB may write 0.1 GB. The ratio above was measured on tables that do not collapse, so the upper ends for these two are pessimistic. HYPOTHESIS.

**Part counts in steady state** (ESTIMATE; this is what sets the read floor):

| Table | Parts a read visits | Why |
|---|---|---|
| `trades`, token present only in the current month | 6 to 12 | The active month's merge levels. Closed months are one part each and are skipped by the bloom filter if they do not hold the token |
| `trades`, without the bloom filter working | 6 to 12 plus one per closed month (7 now, 36 in three years) | Each closed month costs one granule |
| `token_state` | 5 to 10 | One unpartitioned table with merge levels |
| `balances` | 8 to 15 | Same, larger |
| `candles_1m` | 4 to 8 in the current month, 1 per older month in range | |
| `token_board` | 3 to 8 | Small table |

On Solana the token-sorted trades copy had 165 parts (MEASURED). The difference here is a table 50 times smaller and closed months merged to one part.

---

## 6. Reads

### 6.1 Per statement

Formula (MEASURED as the right model on Solana, wallet tracker audit 06): rows read = parts visited x granule + the key's own rows.

| Statement | Parts x granule | Own rows | Expected rows read | Today (CODE or DOC) |
|---|---|---|---|---|
| B1 board | n/a (whole small table) | 20,000 to 100,000 | 20,000 to 100,000 | 7.7 million when measured, growing |
| T2 token state | 5 to 10 x 256 | 1 | 1,300 to 2,600 | The token's whole trade history |
| TP1 newest trades | 6 to 12 x 512 | 101 | 3,000 to 6,200 | The token's trades with FINAL |
| H2 windows | 4 to 8 x 1,024 | up to 1,440 | 4,000 to 9,600 | 8 days of the token's trades |
| C1 chart, 1,000 one-minute bars | 4 to 8 x 1,024 | up to 1,000 | 4,000 to 9,000 | Stored 1 s or 1 m bars, or raw trades after 28 days |
| C3 chart, 1,000 one-second bars | 6 to 12 x 512 | trades in 17 minutes | 3,000 to 6,000 plus the trades | A stored table |
| HO1 top holders | 8 to 15 x 1,024 | holders ever, times unmerged parts | 8,000 to 15,000 plus holders | Stored top 100, tracked tokens only |
| HO2 holders' trade totals | 8 to 15 x 1,024 | up to 100 | 8,000 to 15,000 | The token's whole trade history |
| TT1 top traders | 8 to 15 x 1,024 | traders of the token | 8,000 to 15,000 plus traders | 90 days of daily rows or the whole history, plus 6 to 8 more statements |
| D1 creator's launches | 2 to 4 x 256 | the creator's tokens | under 1,500 | Every token on the chain, three times |
| P2 pools of a token | 2 to 4 x 256 | up to 9 | under 1,500 | Every pool on the chain |
| S1 search | whole table, 2 columns | 0.3 to 1 M | 0.3 to 1 M short strings | Every token row, aggregated |

All ESTIMATE. The bloom filter (HYPOTHESIS) lowers the first column for tokens that are absent from most parts. It was not assumed in these numbers except where stated.

### 6.2 Per open token tab, per minute

| | Rows read a minute (ESTIMATE) |
|---|---|
| 15 x (T2 + H2 + TP1) | 15 x about 14,000 = 210,000 |
| 4 x (HO1 + HO2 + TT1) | 4 x about 40,000 = 160,000, plus the token's holders and traders each time |
| D1 + D2 | about 30,000 |
| **Total** | **about 0.4 million, nearly independent of how many trades the token has** |
| Today, a token with 1 million trades | 75 statements a minute that each read the token's history: tens of millions of rows a minute (INFERRED from the SQL and the poll intervals; never measured) |

### 6.3 The board, per day

| | Value |
|---|---|
| Runs | 43,200 a day (once per 2 seconds, shared by all users: API behaviour kept from today) |
| Rows per run | 20,000 to 100,000 |
| Rows per day | 0.9 to 4.3 billion |
| Bytes per day | 170 to 860 GB uncompressed |

This is the largest steady read in the design and it does not grow with trade volume or with users. If it needs to be smaller: read only rows changed since the last run and keep the list in the API (04h, W2, last paragraph), or shorten the 7-day window (04b, P4).

---

## 7. Memory

| Where | What | Size (ESTIMATE) |
|---|---|---|
| ClickHouse | Primary index of `trades` at granule 512: 32 bytes per mark | 0.25 to 0.5 B rows: 16 to 32 MB. At 5 B rows: about 320 MB |
| ClickHouse | Bloom filter index | Read from disk per query; tens of bytes per granule |
| Fold | Registry of all tokens and pools | about 100 MB per million tokens |
| Fold | State of active tokens | 20,000 to 100,000 x about 300 bytes: under 30 MB |
| Fold | Holder ledgers of tokens with a transfer in the last hour | Thousands of tokens x hundreds of holders x about 60 bytes: 100 to 300 MB. Quote assets are excluded |
| Fold | Headers above `finalized` | 16,000 x 64 bytes: 1 MB |

The existing indexer runs with a 3 GB request and a 5 GB limit (CODE).

---

## 8. What to measure first

In this order. Each replaces an estimate above with a number.

| # | Measurement | How | Replaces |
|---|---|---|---|
| M1 | Logs per event type and per month | One GROUP BY over the archive's log files (or its manifest) | Trade count, transfer count, daily series, peaks |
| M2 | Distinct (token, holder) pairs | One aggregate over the archive's Transfer logs | Size of `balances` |
| M3 | Bytes per row of `trades` and `balances` | Load two archive folders into a scratch server | Section 3 |
| M4 | Parts per table in steady state and merge bytes | Run the fold on the scratch server for a day of chain | Sections 4.2 and 5 |
| M5 | Rows read per statement | Run the 32 statements of 04g on the scratch data | Section 6 |
| M6 | Whether the bloom and min-max indexes cut the floor | EXPLAIN on TP1 and C3 with and without them | Two HYPOTHESES in 04f |
| M7 | Active-set size | Count tokens with an event in 7 days from M1's data | Board read |
