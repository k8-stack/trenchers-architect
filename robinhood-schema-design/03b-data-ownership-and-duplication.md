# Phase 3b: data ownership and duplication

For each fact that is stored in more than one place: where it first comes from, every place it is kept, who writes it, whether the copies can disagree, and why each copy exists. Description only. No table is recommended for removal and nothing is merged here.

Labels: **CODE** (commit `7541a10fc9`; file and line for every row are in `evidence/phase3/data-ownership-code-trace.md`), **MEASURED** (production, 2026-11-23), **VERIFIED** (I re-read the source or re-measured), **INFERRED**.

The code trace was done by a helper agent. I verified the items marked VERIFIED and measured the disagreement rates in section 3 myself.

---

## 1. The answer in short

1. **The live owner of almost every token fact is the indexer's memory, not ClickHouse.** A loaded token is served from an in-memory card. ClickHouse holds copies that are used when the token is not loaded, and after a restart.
2. **13 facts are kept in 5 to 12 stores each.** No fact has fewer than 5.
3. **The copies do disagree in production.** On a sample of 471 tokens that traded on 2026-11-22, the creator differed between two stores for 3.4%, the name for 8.6%, the all-time high for 3.2%, and the last-trade time for 6.2%.
4. **Most disagreement comes from different rules, not from lost writes.** Each store derives the fact its own way: latest row wins, earliest row wins, maximum ever seen, or a rank order.
5. **Several copies exist only because reading `pulse.trades` by token was too expensive.** Their migration notes say so in those words.
6. **Repair jobs exist because the copies disagree, and several of them are switched off in production.**

---

## 2. The source-of-truth matrix

"Stores" counts ClickHouse tables, memory, Redis and Postgres. "Owner today" is what the code serves to a user for a live value.

| # | Fact | Original source | Stores | Owner today | Copies that exist because the base read was too expensive | Copies that answer a different question |
|---:|---|---|---:|---|---|---|
| 1 | Latest price, last trade time | Each trade event | 9 | Memory card for a loaded token. `candles_1m_last_close` as last resort | `candles_1m_last_close`, `mint_price_summary.last_ts` | The candle tables per price unit; the boot snapshot |
| 2 | All-time high | Each trade event | 7 | Memory, a maximum that only rises. `mint_daily.high` when the token is not loaded | `mint_price_summary`, `mint_daily.high` | `candles_1m_day_high`, a bound used to skip days |
| 3 | Token creator | The create instruction | 11 | `pulse.creates` for the birth; the card for serving | none: each holds a different derivation | `cohorts`, `creates_provisional`, `creates_mint_genesis`, `trades.creator` |
| 4 | Name and symbol | Create instruction arguments, then on-chain metadata | 7 | Memory when loaded; `token_card` when not; `creates` is the birth log | `wt.token_identity` is a cache of metadata calls | `creates` |
| 5 | Image, link, socials, decimals, supply | Token metadata, fetched from the token's link | 12 or more | Memory when loaded; `token_card` when not | `wt.token_identity`; the image cache | `holder_book_meta.supply_raw` (declared supply, for percentages) |
| 6 | Volume, trade counts, fees | Each trade event | 8 | Memory: the `mint_daily` base plus committed plus pending | `mint_daily`, `trader_pnl_daily`, candle volume | Candles (priced volume only), per-trader sums |
| 7 | First trade, token birth | Create instruction; first trade event | 10 | `creates` for a witnessed birth; the card for a proven birth | `mint_price_summary.first_ts`, `mint_daily` first fields | `coverage`, `mint_first_fill`, `creates_mint_genesis` |
| 8 | Graduation | The migration event | 5 | Memory for the live phase; `pulse.graduations` as the durable event | none | `pools`, indirectly |
| 9 | Holder count, top-10 share, balances | Token transfers; account scans | 8 | The in-memory holder ledger when complete | `holder_state` and `holder_book_meta` (to avoid paid account scans) | `holder_book` (the Holders tab), `holder_snapshots` (history) |
| 10 | PnL of a trader on a token | Trade events | 8 | The `trader_pnl_daily` rollup plus the live in-memory book | `trader_pnl_daily` | The app's own user positions; the wallet ledgers |
| 11 | Wallet summary and statistics | Every transaction of the wallet | 12 or more | `wallet_tracker.wallet_card` with `pos_state` | The summary store itself (to avoid a re-fold after restart) | The older `wt.*` ledger; the app's user positions |
| 12 | SOL/USD per minute | A price oracle | 9 | Postgres `sol_usd_minute` for history; Redis and memory for live | `pulse.sol_usd_minute` (a mirror, INFERRED to avoid a cross-database lookup) | The wallet tracker's own price bars; the rate stored on each trade |
| 13 | Pools and reserves | Pool creation and liquidity events; trade events | 6 | Memory when loaded; `pulse.pools` when not | The reserve in `pulse.pools` | `liquidity_events` |

---

## 3. Do the copies disagree? Measured

MEASURED on production, 2026-11-23. Sample: every token that traded on 2026-11-22 whose hash falls in a 1-in-200 bucket. 471 tokens. Query and output: `evidence/phase3/duplicate_fact_consistency_sample.txt`.

| Comparison | Tokens compared | Disagree | Share |
|---|---:|---:|---:|
| Creator: `token_card` against `creates` | 443 | 15 | 3.4% |
| Creator in `token_card` is empty | 471 | 25 | 5.3% |
| Creator: `cohorts` against `creates` | 436 | 1 | 0.2% |
| Name: `token_card` against `creates` | 443 | 38 | 8.6% |
| All-time high: `mint_price_summary` against `mint_daily` (more than 0.1% apart) | 470 | 15 | 3.2% |
| of which `mint_daily` is the higher one | | 13 | |
| of which `mint_price_summary` is the higher one | | 2 | |
| All-time high: `candles_1m_day_high` against `mint_daily` | 470 | 0 | 0% |
| Last trade time: `mint_price_summary` against `candles_1m_last_close` (more than 60 s apart) | about 470 | 29 | 6.2% |

Reading this:

- The sample is small and covers only tokens active on one day. It shows that disagreement is real and common. It does not give a precise rate for the whole database.
- A name difference is not always an error: the card can hold a later, enriched name while `creates` holds the name at birth. A creator difference is harder to explain away.
- The two per-day high tables agree with each other. The two summaries of the all-time high do not.

---

## 4. Each fact: how the copies come to differ, and why each exists

### 4.1 Latest price and last trade time (9 stores)

| Store | Written by | Rule |
|---|---|---|
| Memory card | Every live trade | The newest accepted price. It rejects prices outside 0.02 to 50 times the previous one |
| `candles_1s`, `candles_1m` and the USD, quote and pool families | Materialized views on each `trades` insert | Close of the bucket, for rows that pass the candle eligibility rule |
| `candles_1m_last_close` | A view on `candles_1m` | The latest close per token |
| `mint_price_summary.last_ts` | A view on `candles_1s` | The latest bar time |
| `mint_daily` last signature | A view on `trades` | The latest trade of the day |
| Raw `trades` | The writer | Every row |

- **How they differ.** The card's price filter and the candle eligibility rule are different rules. A design note in the repo says the card header price is "not yet" on the canonical price source (CODE).
- **Why the copies exist.** `candles_1m_last_close` was added as a last-resort price when nothing else has one. The candle families exist for the chart.

### 4.2 All-time high (7 stores)

| Store | Rule |
|---|---|
| Memory | A maximum that only rises |
| `mint_price_summary.ath_high` | Maximum of candle highs. It never comes down |
| `mint_daily.high` | Maximum per day from `trades` |
| `candles_1m_day_high` | Maximum per day from candles |
| Candle bars and raw trades | Recomputed on demand by the seed job |

- **How they differ.** A maximum cannot be corrected downward. One bad bar raises the summary for good. The code records a token shown at 21 to 35 SOL against a true 0.0012 (CODE).
- **Why the copies exist.** VERIFIED from the migration header of `mint_price_summary`: it was added "so the lifetime ATH probe stops scanning every one of a mint's 1-second candles". The probe measured 18,442 calls reading 1,016 GiB in one day.
- **Repair.** An automatic repair exists and is off in production (`ST_ATH_AUTO_REPAIR=0`, VERIFIED on the running pod).
- **Cost today.** `ath_seed` and `ath_candle_floor` together read 7,888 GB a day (MEASURED, Phase 2) to reconcile these stores.

### 4.3 Token creator (11 stores)

| Store | Rule |
|---|---|
| `creates` | A row per create event. Readers take the earliest or the latest, depending on the query |
| `token_card.creator` | Copied from the memory card |
| `cohorts.creator` | Copied when the launch cohort is computed |
| `creates_mint_genesis`, `creates_provisional` | Birth facts for tokens whose create was not seen live |
| `trades.creator` | Copied from the card at the time of each trade |

- **How they differ.** VERIFIED from the header of `creator_repair.rs`: measured on 2026-09-22, 123,334 of 1,089,192 cards (11.3%) carried a placeholder creator. A later pool-creation row can also replace the witnessed create, because `creates` keeps the latest row by time (CODE).
- **Three definitions** sit side by side: earliest by time with an ingest tie-break, no birth rule, and the card's value (CODE).
- **Repair.** `CREATOR_SENTINEL_REPAIR=0` in production (VERIFIED on the running pod).
- **MEASURED today:** 3.4% of sampled tokens differ between card and `creates`, and 5.3% of cards have an empty creator.

### 4.4 Name, symbol, image, metadata (7 to 12 stores)

- **Three derivations:** the create instruction's arguments, an on-chain metadata read cached in `wt.token_identity`, and the card's own ranked choice among sources.
- **How they differ.** A thin card re-created for a token that had been unloaded once erased 12,205 names (CODE, from a comment). That is why a "sticky merge" now reads the stored card before every write: `token_card_lookup`, 89,517 calls and 265 GB a day (MEASURED).
- **Coverage gap.** About 2.42 million of 6.46 million traded tokens have no card row at all (CODE, from a comment dated 2026-11-22).
- **Supply** has two meanings: live supply on the card and declared supply in `holder_book_meta`. A constant supply once made a market cap 100 times wrong (CODE).
- **The indexer and the API read the same columns of `creates`** for names through two different query families (47,884 calls a day together, MEASURED).

### 4.5 Volume, counts and fees (8 stores)

- **Owner.** The memory card: the `mint_daily` base, plus committed, plus pending.
- **How they differ.** Sum columns count a row twice if the row is inserted twice. Candles drop wash-dust and unpriced rows that `mint_daily` counts. `mint_daily` only folds rows from 2026-08-07 onward, and its backfill is off (`CH_MINT_DAILY_BACKFILL=0`, VERIFIED).
- **Repair.** On: a daily exact reconcile against raw trades and a per-cell repair. They read 1,167 GB a day together with the other verify jobs (MEASURED, Phase 2).

### 4.6 First trade and birth (10 stores)

- **How they differ.** Three views order trades inside one block differently (CODE, from the view definitions). A token adopted mid-life was dated at first sighting: one case was 17 months off (CODE).

### 4.7 Graduation (5 stores)

- **How they differ.** A repeated no-op migration event replaced the real row for 523 tokens in 7 days (CODE). The stored venue label and the card's label differ for one venue. A card can be marked migrated with no graduation row.

### 4.8 Holders (8 stores)

- **Owner.** The in-memory ledger. Loading it from ClickHouse is off in production (`HOLDER_HYDRATE=0`, `HOLDER_DURABLE_TRUST=off`, VERIFIED on the running pod).
- **How they differ.** `holder_book` and `holder_state` apply opposite rules for vault accounts on purpose (CODE). They answer different questions.
- **Write cost.** `holder_state` takes 37.2 million rows a day and is read 2,681 times a day (MEASURED, Phase 1).

### 4.9 PnL of a trader on a token (8 stores)

- **How they differ.** Average cost against FIFO. The cost formula is written three times in the API (CODE). A 7-day window omits traders whose last trade is older.

### 4.10 Wallet summaries (12 or more stores)

- **Owner.** `wallet_tracker.wallet_card` with `pos_state`, the only summary store.
- **Three ledger generations** coexist: `wt.*`, `wallet_tracker.*`, and a seed from `pulse.trades`.
- **How they differ.** The store has no compare-and-set, so half-finished writes are fenced off, not prevented (VERIFIED). Details in `03c-wallet-tracker-deep-dive.md`.

### 4.11 SOL/USD per minute (9 stores)

- **Four minute series with different rules:** first writer wins, upsert of the candle open, the wallet tracker's own bars, and the rate stamped on each trade.
- **How they differ.** About 1,030 minutes are missing in one series. A repair once priced fills at the rate of the day it ran, 2% off (CODE).

### 4.12 Pools and reserves (6 stores)

- **How they differ.** Three venue types report no reserve and store zero. One reports half the value. A withdrawal of liquidity can go unobserved: one case showed 187.6 SOL on the card against 511 lamports in the vault (CODE).
- **Write cost.** `pulse.pools` takes 4.85 million rows a day into a 3.8-million-row table (MEASURED, Phase 1).

---

## 5. Why the copies exist: three groups

| Group | Facts | What the evidence says |
|---|---|---|
| **Because reading the trade table by token was too expensive** | Latest price, all-time high, first trade, lifetime counts | Each was added after a measured incident of heavy reads. With a table that reads cheaply by token, the reason weakens. It does not vanish for large tokens, whose lifetime is still a long scan |
| **Because they answer a different question** | Candles per price unit, the Holders-tab book, holder history, per-trader sums, completeness ledgers | These are not copies of the same thing. Removing duplication does not apply |
| **Because two pipelines grew separately** | Token identity (three stores), SOL/USD minutes (four series), wallet ledgers (three generations), creator (three definitions) | No latency or availability reason was found in the code. These are the cases where the stores disagree most |

---

## 6. Is a copy needed for latency or availability?

| Copy | Needed for latency? | Needed for availability? | Basis |
|---|---|---|---|
| The in-memory card | Yes. It is why a warm token page needs no query | It is lost on restart and rebuilt from the Redis snapshot and ClickHouse | CODE |
| `token_card` in ClickHouse | No, for a loaded token. Yes, for the 11 to 13 queries of a cold page | Yes. It is the durable copy of the card | CODE |
| `mint_price_summary`, `mint_daily.high`, `candles_1m_last_close` | Yes on today's layout | No | VERIFIED from migration notes; INFERRED for the others |
| `wt.token_identity` | It caches paid metadata calls | No | CODE |
| `pulse.sol_usd_minute` | INFERRED: avoids a lookup in Postgres from ClickHouse | No. Postgres is the record | CODE |
| The four candle families | Yes for the chart | No | CODE |

---

## 7. Where ownership could be simpler (opportunities, not decisions)

| # | Observation | Evidence | Caution |
|---:|---|---|---|
| 1 | One rule per fact. Today the creator has three derivations and the all-time high two kinds of maximum | Sections 3, 4.2, 4.3 | A single rule has to handle tokens seen from birth and tokens adopted mid-life |
| 2 | A per-token running state that can go down as well as up | The summary of the all-time high cannot be corrected; sums double-count on replay | Needs versioned or reversible state, not a plain maximum or sum |
| 3 | One identity store for name, symbol, image and metadata | Three stores, a repair, and a read-before-write that costs 265 GB a day | The card is also the durable copy of the in-memory state |
| 4 | One SOL/USD minute series | Four series with different rules, missing minutes | The wallet tracker deliberately keeps its own for exact PnL |
| 5 | Decide the owner before deciding the table | In 9 of 13 facts the live owner is memory, and ClickHouse is a second copy | A design that makes ClickHouse the owner changes restart and latency behaviour |

These feed `03a-optimization-opportunity-matrix.md`.

---

## 8. Not determined

| Gap | Note |
|---|---|
| Writers for `wt.token_dim`, `wt.mint_mark`, `pulse.mint_decimals`, a live `pulse.creator_launch_history`, and the Postgres `pf_*` tables | Not found at this commit. The tables may be dead |
| True disagreement rates across the whole database | Only a 471-token sample of one day was measured |
| Whether the disagreements are visible to users | A warm token is served from memory, so a ClickHouse disagreement shows only on cold paths and after a restart (INFERRED) |
| Redis and Postgres contents | Read from code only. Neither store was queried |
| Stale comments | Four were found where the code and its own header disagree. They are listed in the code trace |
