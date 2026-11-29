# PHYSICAL SCHEMA DESIGN

| Field | Value |
|---|---|
| Purpose | Review every table of the current `base` ClickHouse schema (`origin/feat/base-v3`, migrations 0001 to 0004) against Base's measured volume and reads, and propose numbered migrations 0005 and up |
| Summary | The current schema is right in its keys, partitions and engines for Base. Base's trade rate (20.5 a second, MEASURED) is about the same as Robinhood's average, so `trades`, bars and trader totals keep month partitions, token-first keys and 512-row granules. Nothing needs a new sort key. Seven small migrations add columns that make unknown values explicit (R-15) and one optional table and one skip index that need a benchmark first. No extra token-keyed copy is added: `pools_by_token` already exists (R-30), and R-11 is met first by a skip index, not a second raw table. Three things are new risks at Base volume: token_state write rate (about 1 M versions a day), the busiest-token reads TT1 and M1, and disk for full history (about 130 to 230 GB against 149 GB free on ft-1) |
| Status | COMPLETE (design; every read figure is an ESTIMATE from layout and from Robinhood FIX9 measurements; no Base data exists to measure) |
| Owner session | Phase 4 schema design agent (sub-session of the main orchestrator) |
| Last updated | 2026-11-25 |
| Sources | `migrations/clickhouse-base/0001_init.sql` to `0004_usd_rate_nullable.sql` and `read_v3.rs` on `origin/feat/base-v3` (read with `git show`); benchmarks/BASE_CHAIN_WORKLOAD.md; design/REQUIREMENTS.md; Robinhood `04f`, `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`, `review/FIX9-slow-queries.md` |
| Open questions | Section 10 |
| Next actions | Phase 5: apply 0001 to 0004 plus 0005 to 0009 once, on ft-1 `base`, before any data; run BM-1 and BM-2 on the first live day; decide 0010 and 0011 from BM-5 and BM-4 |

Labels: MEASURED, ESTIMATE (formula shown), CODE (read in `origin/feat/base-v3`). "Read floor" is the playbook formula: rows read = (parts holding the key) x (rows per granule) + (the key's own rows).

## 1. The answer

| Question | Answer |
|---|---|
| Is the current key and partition design right for Base? | Yes, for all 24 tables (section 4). No ORDER BY or PARTITION BY change is proposed |
| Month partitions for `trades`? | Keep. One month is about 53 M rows and 3.9 GiB (ESTIMATE), far below any merge cap (section 3) |
| Extra table for the token-keyed Transfer path (R-11)? | Not yet. Add a bloom skip index on `raw_logs.address` (0010) and benchmark (BM-5). A second raw table only if BM-5 fails |
| Extra table for pools by token (R-30)? | Already exists (`pools_by_token`). The trading statement must read it (it reads `robinhood.` and only `kind = 'v4'` today). Per-pool liquidity needs `pool_state` (0011), only if R-30 ranks by liquidity. Benchmark first |
| Search copy? | No. Scan `token_meta` narrow columns. Benchmark at 3 M rows (BM-6); keep the symbol-sorted copy as the fallback |
| Migrations proposed | 0005 `trader_step`; 0006 `pools.factory`; 0007 state and board flags; 0008 bar `usd_trades`; 0009 price `hops`; 0010 `raw_logs` address index (benchmark); 0011 `pool_state` (benchmark, default not adopted) |
| Biggest risk at Base volume | `token_state` and `token_board` versions: about 1 M rows a day each (ESTIMATE), plus top traders and marks on the busiest token (section 6) |

## 2. Base inputs (slots filled)

Each slot S-xx is from design/REQUIREMENTS.md part 3. Values come from benchmarks/BASE_CHAIN_WORKLOAD.md (now COMPLETE). A row marked SLOT is still not measured, and the range used is an ESTIMATE.

| Slot | Value used | Label |
|---|---|---|
| S-01 logs per day | 37.5 M logs (25.4 M to 51.1 M), 6.0 GB of log bytes; ERC-20 Transfer 11.25 M a day (30.1 percent); DEX and launchpad set F1 3.12 M a day (8.3 percent); dense archive 1.64 GB a day compressed (without calldata) | MEASURED (sample of 50 blocks x 19 days) |
| S-02 swap share by venue | v3-style 1.34 M a day (76 percent), v4 307 k (17 percent), Aerodrome v2 61 k, Uniswap v2 56 k. Slipstream-style factories about 47 percent of swaps; 39 percent are two factories unknown to the fold. Quote shares: USDC 47 to 61 percent, WETH 26 to 35 percent, cbBTC 8 to 11 percent | MEASURED |
| S-03 tokens and pools | New pools 3,068 a day (2,070 to 5,338); v4 `Initialize` 2,699; launches 1,988 (Zora 521, Clanker v4 384, Clanker v5 + o1 309, Doppler 775). Total tokens at go-live 1 to 3 M | MEASURED rate; total ESTIMATE |
| S-04 pools that never trade | Not measured. Range used 30 to 70 percent | ESTIMATE |
| S-05 active per 24 h | Distinct swap pools 4,000 to 13,000 (mid 7,000). Distinct pools per 10 blocks (2 s): about 22 | ESTIMATE (power-law extrapolation of 87, 157, 272, 398, 574 pools in 50, 100, 250, 500, 1,000 blocks, MEASURED) |
| S-06 trader attribution | Known routers explain 19 percent of swaps; EntryPoints 5.2 percent; `tx.from` = recipient 8.9 percent; 76 percent via unlisted contracts | MEASURED |
| S-08 busiest token | Busiest pool 3 to 9 percent of swaps = 53 k to 160 k trades a day; benchmark at 200 k a day, 73 M a year | MEASURED share, ESTIMATE rows |
| S-09 holders per token | Not measured. Range used: median tens, p99 thousands, busiest 0.5 to 2 M | ESTIMATE |
| S-14 reorg and finality | 0 replaced blocks in 959 head blocks; `safe` 203 blocks (40 s), `finalized` 8,560 blocks (28.5 min) behind | MEASURED |
| S-15 parts a day | Window 10 blocks = 2 s = 43,200 windows a day, so 43,200 inserts a day into each table written every window | derived from MEASURED 0.2 s |
| S-16 RPC | 5 to 10 requests a second at head | ESTIMATE from MEASURED sizes |
| S-17 time to block | Switch to 0.2 s at block 53,556,127 (2026-11-05 18:00:01 UTC). Block 19,000,000 is near 2024-08-27 (arithmetic from 2 s blocks; REQUIREMENTS says "about Feb 2024") | MEASURED switch; ESTIMATE date |
| S-07, S-10, S-18, S-19 | Not measured | SLOT |

Derived per window of 10 blocks (2 s): 41 trades (20.5 a second x 2 s), 22 distinct pools, 216 logs (86.5 x 10), 220 transactions (22 x 10).

## 3. Partition granularity at Base volume

### 3.1 Trades

| Quantity | Base | Robinhood (proxy) |
|---|---|---|
| Trades per second | 20.5 mean (peak day 29.2) MEASURED | about 19 (404 M trades over about 7 months, ESTIMATE) |
| Trades per month | 53 M (37 M to 76 M) | about 58 M |
| Bytes per trade on disk | 73 (Robinhood MEASURED 72.9; Base adds about 0.3 byte for `trader_step`) | 72.9 MEASURED |
| One month closed | 3.9 GiB (2.7 to 5.5) | about 4 GiB (27.97 GiB for 7 months) |
| Windows (inserts) a day | 43,200 | 43,200 (20 blocks of 0.1 s) |
| Parts in the whole table before the month merge | 51 (MEASURED on Robinhood, same insert cadence) | 51 MEASURED |
| Parts after merging closed months | 13 to 15 (MEASURED on Robinhood) | same |

The Base trade rate is within 10 percent of Robinhood's, and the insert cadence is identical (2 s windows), so the Robinhood measurements transfer. That is the strongest fact in this document.

| Option | Parts holding a token active for 12 months | Read floor, median token | One partition size | Verdict |
|---|---|---|---|---|
| Day | up to 365 x (1 to 3) | 365 x 512 = 187 k rows | 0.13 GiB | Reject. This is the old `pulse_evm` shape; B-QRY-04 MEASURED a floor of 170 k to 260 k rows for an 8-trade token |
| Week | up to 52 x (1 to 3) | 52 x 512 = 27 k rows | 0.9 GiB | Reject unless month merges fail |
| **Month (current)** | 12 closed (1 part each after merge) + open month (13 to 55) | (12 + 1) x 512 = 6.7 k rows for a median token; a token that traded only this month: 512 rows | 3.9 GiB | **Keep** |
| None | one partition | merges rewrite the whole table (8 to 27 bytes merged per byte inserted without partitions, MEASURED on Solana) | 47 GB a year | Reject |

Merge cap: ClickHouse stops automatic merges above `max_bytes_to_merge_at_max_space_in_pool` (default about 150 GB, to verify on the production version, 24.8). A Base month is 3.9 GiB, so the cap is not reached. The partition becomes a problem only at about 38 times today's volume (150 / 3.9).

Conditions that would move this to half-month partitions: BM-1 shows the open month holds more than 60 parts and the busiest token's tape read touches more than 25 parts (that read would cost 25 x 512 = 12.8 k rows plus 100, about 20 ms, so the trigger is generous); or closed-month merge fails for disk.

Open-month part count (the one new risk). On Robinhood the open table had 51 parts before the manual month merge (MEASURED). Base is the same. A nightly `OPTIMIZE TABLE trades PARTITION <open month>` (no FINAL) rewrites at most 3.9 GiB (Robinhood merged about 26 GiB in 770 s, MEASURED) and keeps the hot-token floor at about 15 parts. Proposed as operations item OP-1, decided by BM-1.

### 3.2 Other partitioned tables

| Table | Partition | Rows a month (ESTIMATE) | Verdict |
|---|---|---|---|
| `blocks` | month of `block_time` | 13 M (432 k a day) | Keep. 157 M a year, about 7 GB a year (a 32-byte hash is incompressible) |
| `candles_1m` | month of `bucket` | 11 M to 20 M (0.2 to 0.37 of trades, Robinhood ratio) | Keep |
| `candles_1h` | year of `bucket` | 2 M to 4 M a year | Keep |
| `token_events` | year | about 120 k a month (pool created 3,068 + launches 1,988 a day) | Keep |
| `quote_prices_1m` | year of `minute` | 12 quotes x 43,200 = 0.5 M a month | Keep |
| `raw_transactions`, `raw_logs` | `intDiv(block_number, 1000000)` | see 3.3 | Keep, with the regime caveat |
| All registry, state, control tables | none | | Keep (small, merged as one) |

### 3.3 Raw tables by block number

`intDiv(block_number, 1000000)` matches the archive folder layout (`archive_exports.folder`, L11), which is why Robinhood used it. Base has a regime change: 1,000,000 blocks are 23 days of 2 s blocks before block 53,556,127 and 55.6 hours after (MEASURED). Slow-regime blocks hold about 9 times more logs per block (763 against 86.5, MEASURED), so one 1 M-block partition holds 763 M dense logs in the slow regime and 86.5 M in the fast one. For the hot tail (selected logs only, F1 plus registered Transfers, about 8 M rows a day, ESTIMATE) this is 190 M rows in a slow partition and 21 M in a fast one. Both are fine for MergeTree. Keep the 1 M-block partition, state the drop unit for the hot tail as "55.6 hours today", and let archive replay load folder by folder.

## 4. Every table as it is now, and the verdict

Source: `0001_init.sql` after `0004`. Every table has `non_replicated_deduplication_window = 10000` (CODE). Granule is `index_granularity`. No Nullable column except `trades.usd_per_quote_raw` (0004). The only TTL is `token_board`. "Rows" are ESTIMATE per year unless marked.

| # | Table | Engine | ORDER BY (= PRIMARY KEY) | PARTITION BY | Granule | TTL | Rows a year | Right for Base? |
|---|---|---|---|---|---|---|---|---|
| 1 | `blocks` | MergeTree | `number` | `toYYYYMM(block_time)` | 8192 | none | 157 M (MEASURED rate) | Yes. Range reads and one point read per restart. Largest of the small tables: about 7 GB a year |
| 2 | `raw_transactions` | MergeTree | `(block_number, tx_index)` | `intDiv(block_number, 1000000)` | 8192 | none | hot tail only | Yes. `input` stays empty (`input_known = 0`, R-10), so no calldata cost |
| 3 | `raw_logs` | MergeTree | `(block_number, log_index)` | `intDiv(block_number, 1000000)` | 8192 | none | hot tail only | Yes for replay order. R-11 address path: add skip index (0010) |
| 4 | `tokens` | ReplacingMergeTree(ver) | `token` | none | 256 | none | 0.7 to 1.1 M (launches 1,988 a day + pool tokens) | Yes. Point reads. History 1 to 3 M rows at go-live |
| 5 | `tokens_by_creator` | ReplacingMergeTree(ver) | `(creator, launch_block, token)` | none | 256 | none | same as tokens with a creator | Yes. Statement D1 must change (section 6, S-D1). Creators that are zap contracts hold 100 k+ rows |
| 6 | `token_meta` | ReplacingMergeTree(ver) | `token` | none | 256 | none | same as tokens | Yes. Search reads `symbol_lc`, `name_lc`, `token` only |
| 7 | `pools` | ReplacingMergeTree(ver) | `pool_id` | none | 256 | none | 1.1 M (3,068 a day) | Yes. Add `factory`, `stable` (0006) |
| 8 | `pools_by_token` | ReplacingMergeTree(ver) | `(token, pool_id)` | none | 256 | none | pools with a token | Yes. R-30 token-keyed path exists. Trading statement P2 must read it for all kinds |
| 9 | `quote_assets` | ReplacingMergeTree(ver) | `address` | none | 8192 | none | 11 now, tens later | Yes. Read with FINAL (tiny) |
| 10 | `trades` | MergeTree | `(token, block_number, log_index)` | `toYYYYMM(block_time)` | 512 | none | 645 M (MEASURED rate x 365) | Yes. Add `trader_step` (0005) |
| 11 | `token_events` | MergeTree | `(token, block_number, log_index)` | `toYear(block_time)` | 1024 | none | about 1.5 M | Yes |
| 12 | `token_state` | ReplacingMergeTree(version) | `token` | none | 256 | none | 1 to 3 M after merge; about 1 M inserted versions a day | Yes for reads. Write rate is the risk (BM-2) |
| 13 | `token_board` | ReplacingMergeTree(version) | `token` | none | 8192 | `last_activity_time + 7 DAY` | 30 k to 120 k live rows; about 1 M inserted versions a day | Yes. Statement B1 must change (R-02, section 6) |
| 14 | `balances` | AggregatingMergeTree | `(token, holder)` | none | 1024 | none | inserted up to 10 M rows a day; after merge 0.2 to 0.7 B rows a year | Yes. Bloom on `token`. BM-3 for merge cost |
| 15 | `candles_1m` | AggregatingMergeTree | `(token, quote_token, bucket)` | `toYYYYMM(bucket)` | 1024 | none | 130 M to 240 M | Yes. Add `usd_trades` (0008) |
| 16 | `candles_1h` | AggregatingMergeTree | `(token, quote_token, bucket)` | `toYear(bucket)` | 1024 | none | 26 M to 48 M | Yes. Add `usd_trades` (0008) |
| 17 | `token_trader_stats` | AggregatingMergeTree | `(token, trader, quote_token)` | none | 1024 | none | 130 M rows after merge (0.2 of trades, Robinhood ratio 82.6 M / 404 M) | Yes. Keys match HO2 and TT1 |
| 18 | `quote_prices_1m` | ReplacingMergeTree(ver) | `(quote_token, minute)` | `toYear(minute)` | 8192 | none | 6 M (12 quotes x 525 k minutes) | Yes. Add `hops`, `via` (0009) |
| 19 | `checkpoints` | MergeTree | `(lane, seq)` | none | 8192 | none (L38) | 15.8 M (43,200 a day) | Yes. Statement K1 needs an EXPLAIN check (section 6) |
| 20 | `ingest_log` | MergeTree | `(window_start, table_name)` | none | 8192 | none | about 180 M (0.5 M a day, Robinhood figure) | Yes. About 11 GB a year (ESTIMATE at 60 bytes); see 5.3 |
| 21 | `reorg_log` | MergeTree | `detected_at` | none | 8192 | none | near zero | Yes |
| 22 | `correction_log` | MergeTree | `(run_id, status)` | none | 8192 | none | tens | Yes |
| 23 | `archive_exports` | ReplacingMergeTree(exported_at) | `(folder, dataset)` | none | 8192 | none | 3 per 1 M blocks: 186 a year at 0.2 s | Yes |
| 24 | `cohort_members` | ReplacingMergeTree(ver) | `(token, cohort, wallet)` | none | 1024 | none | tens of M | Yes. Reads are by `token` prefix |

Materialized views (CODE): `tokens_by_creator_mv`, `pools_by_token_mv`, `token_board_mv` (plain copies), `candles_1m_mv`, `candles_1h_mv`, `token_trader_stats_mv` (aggregates of `trades`). Six views, each with a distinct sort or aggregation of the same fact. L3 holds: nothing is duplicated without a different key or granularity.

### 4.1 Sort key against read filter

| Table | Key | Reads filter on | Prefix match |
|---|---|---|---|
| `trades` | `(token, block_number, log_index)` | token; token + side; token + trader; token + time; token + cursor | token (all); trader by bloom, time by minmax |
| `candles_1m`, `candles_1h` | `(token, quote_token, bucket)` | token, quote, time range | full |
| `token_trader_stats` | `(token, trader, quote_token)` | token + quote + trader IN, or token + quote | token; quote is the third key, so trader IN uses the set index on `(token, trader)` and quote filters after (ESTIMATE: still one granule per trader per big part) |
| `balances` | `(token, holder)` | token; token + holder IN | full |
| `tokens_by_creator` | `(creator, launch_block, token)` | creator, newest first | creator; direction issue in D1 |
| `pools_by_token` | `(token, pool_id)` | token (kind filter after) | token |
| `token_state`, `tokens`, `token_meta` | `token` | token IN | full |
| `token_board` | `token` | whole table, filter on `last_activity_time` | none, by design (whole-table read, granule 8192) |
| `quote_prices_1m` | `(quote_token, minute)` | all quotes, last 15 minutes | minute is the second key; with about 12 quote values the generic exclusion search still prunes |
| `checkpoints` | `(lane, seq)` | lane = 'ingest', newest | lane; `ORDER BY seq DESC, written_at DESC` has a non-key tie-break |
| `raw_logs` | `(block_number, log_index)` | block range (replay); address + range (R-11) | block; address by skip index (0010) |
| `cohort_members` | `(token, cohort, wallet)` | token | token |

### 4.2 Codecs

Every column has an explicit codec in 0001 (Delta or DoubleDelta on counters and times, T64 on integers, ZSTD(1), NONE on hashes, ZSTD(3) on `data`, `input`, `description`). Nothing to change before data exists. Proposed trial (BM-9, not a gate): one day of `trades` with `price_raw` as `Gorilla`, `token_amount_raw`/`quote_amount_raw` with `ZSTD(3)`; keep only if the table shrinks more than 10 percent. Amounts for USDC are small `UInt256` values, so most bytes are zeros and ZSTD already removes them.

## 5. Volume and disk (ESTIMATE, formulas shown)

### 5.1 Writes per window (2 s, 10 blocks)

| Item | Per window | Per day |
|---|---|---|
| Trades inserted | 41 | 1.77 M |
| Parts created in `trades` | 1 | 43,200 |
| Rows into `candles_1m_mv`, `candles_1h_mv` | about 30 each (22 pools, a few with two quotes) | 1.3 M each |
| Rows into `token_trader_stats_mv` | about 41 | 1.77 M |
| State rows (`token_state` + `token_board`) | 22 to 40 each (pools with trades plus registered tokens with Transfers) | 0.9 M to 1.7 M each |
| `balances` rows | up to 232 (up to 5 M Transfers a day x 2 sides, B-P12-04) | up to 10 M |
| Parts created across about 20 tables | up to 20 | up to 860 k |

Robinhood ran the same cadence live, so the part rate is proven; the number of rows per insert is not (S-15 confirms). The tables that deserve a first-day look are `token_state` and `token_board`, which rewrite whole rows of 54 columns (BM-2).

### 5.2 Disk

Ratio used: Robinhood chain total 47.5 GiB for 404 M trades is 126 bytes of table per trade, all tables except raw (MEASURED). Applied to Base:

| Scope | Trades | Table total | Label |
|---|---|---|---|
| One year of live | 645 M | about 80 GB (47 GB `trades`) | ESTIMATE |
| History from block 19,000,000 (about 27 months, 820 days) | 1.0 B to 1.5 B | 126 to 190 GB | ESTIMATE (history rate unknown; per-second tx rate was about the same, 101 against 110 tx/s) |
| Last 90 days only | 160 M | about 20 GB | ESTIMATE |
| Hot raw tail, 7 days of F1 + registered Transfers (about 8 M rows a day x 75 bytes) | | about 4 GB | ESTIMATE |
| Dense raw logs in `base_raw`, 1 day | 37.5 M logs | about 2.8 GB (75 bytes a row in ClickHouse; Parquet is 26 bytes) | ESTIMATE |
| `base_raw` dense, 30 days | | about 85 GB | ESTIMATE |

ft-1 `clickhouse-evm-0` has 149 of 540 GB free (MEASURED, B-INF-02) and is shared with Robinhood and the BNB program. Full history (126 to 190 GB) does not fit. Plan: test with the last 90 days (about 20 GB) plus a bounded raw window; full history only on a disk Anand approves (buying storage is outside the orchestrator's authority, D0-4).

### 5.3 Control table growth

`checkpoints` 15.8 M rows a year and `ingest_log` about 180 M a year are never deleted (L38). At 60 bytes a row that is 1 GB and 11 GB a year. Acceptable. If it hurts, thin `ingest_log` by moving rows older than 90 days into a daily summary; that is a data deletion and needs Anand (PROMPT section 2).

## 6. Hot spots at Base volume

| # | Spot | Why | Fix | Gate |
|---|---|---|---|---|
| 1 | `token_state` / `token_board` write rate | 22 to 40 versions per window, full 54-column rows, replacing merges over the whole table (no partition) | None now. Measure. Fallback: write a state row only when a figure shown on the board changed, or batch two windows | BM-2 |
| 2 | TT1 top traders on the busiest token | Robinhood: 293 k traders of the busiest token = 671 k rows, 110 ms, 128 MiB (MEASURED, FIX9 S3). Base busiest token for a year: about 73 M trades, so about 3 M traders (4 percent of trades, Robinhood ratio) = about 3 M rows, 0.5 s and about 1.3 GB (ESTIMATE, scaling 437 bytes per row of memory) | `SETTINGS optimize_aggregation_in_order = 1` (group key is the sort key after the token constant; FIX9 used it for `fetch_ledgers`: 1.01 GiB down to 327 MiB). Also on HO1 | BM-7 |
| 3 | M1 chart marks | Robinhood 229 to 241 ms, 3.6 M rows for 21 wallets over 1-day buckets of the busiest token (MEASURED). Base busiest token is 10 times bigger: about 2.4 s (ESTIMATE) | Bound the window in seconds for creator and cohort marks (a sniper is within 10 blocks of launch, so the window is tiny). A trader-ordered projection halves the read at 66 percent more disk (MEASURED on Robinhood); not proposed | BM-7 |
| 4 | Tape filtered by trader (Q10) | Bloom filter per 512-row granule: a one-year busiest token has 143 k granules, so about 86 MB of index read per query (ESTIMATE: 512 traders x 9.6 bits = 0.6 KB per filter) | None; no caller yet. Benchmark before a caller exists | BM-1 |
| 5 | Registry in the fold | Robinhood needed 6.7 GiB for 2.21 M tokens (MEASURED) against a 3 Gi pod. Base starts at 1 to 3 M tokens and 2 to 4 M pools | R-23: active tokens only in memory, point reads on first touch. The boot reads K7 (`tokens FINAL`) and K8 (`pools FINAL ORDER BY init_block`) must become an active-set read plus keyed reads | fold task |
| 6 | `checkpoints` K1 | `ORDER BY seq DESC, written_at DESC LIMIT 1`; `written_at` is not in the key. If the server cannot read in order it scans 15.8 M rows (126 MB of `seq`) | Run `EXPLAIN PLAN actions = 1` on a table of that size. Fallback statement in QUERY_DESIGN.md | BM-8 |

## 7. Extra tables: needed or not

| Candidate | Requirement | Decision | Reason (L3) | Gate |
|---|---|---|---|---|
| Token-keyed Transfer path | R-11 | Not now. Skip index `bf_address` on `raw_logs` (0010) | A token promoted at first trade needs its Transfers since creation. The hot tail covers days, so the scan is bounded by `block_number >= token creation` when known and by tail length otherwise. A second table of Transfers is 11.25 M rows a day, about 0.8 GB a day, 300 GB a year (ESTIMATE): too large to add without proof. Older promotions use an address-filtered archive read (R-08 c) | BM-5. If BM-5 reads more than 20 percent of the partition's granules for a one-week-old token, add `raw_transfers_by_address` with `ORDER BY (address, block_number, log_index)` for topic0 = Transfer only, tail window only |
| `pools_by_token` | R-30 | Exists | Statement P2 reads it. No table change | none |
| `pool_state` | R-30 ranking by liquidity | Optional (0011), default NOT adopted | A new fact (per-pool liquidity and volume), not a copy. Costs 22 to 40 rows per window. The trading path can rank by the quoter's on-chain answer at order time instead | BM-4 and a product decision |
| Symbol-sorted search copy | R-24, Robinhood W8 | No | Scan of two narrow columns: 33 ms at 1 M and 158 to 199 ms at 5 M tokens (MEASURED, compute only). Base 1 to 3 M tokens is about 33 to 100 ms (ESTIMATE) | BM-6 at 3 M and 10 M rows |
| `trades_secondary` (swaps with no verified quote) | none | No | No reader (B-SCH-09). Such swaps stay in raw and are counted by reason | none |
| Wallet-first tables | none | No | Robinhood P2 | none |

## 8. Proposed migrations

Rules: every statement is idempotent (`IF NOT EXISTS`), `ALTER` only adds columns or an index (metadata operations on MergeTree, no rewrite), and there is no back-fill because `base` does not exist yet (MEASURED B-INF-02, D3-4). The fold code that writes the new columns is a separate task; the fold reads column types from `system.columns` (CODE `ch.rs`), so a new column with a DEFAULT is safe before the fold writes it. Seeds are generated from code and are not proposed here.

Apply 0005 to 0009 in the same session as 0001 to 0004, before the first insert. After data exists, a changed materialized view text must also change `foldv3/correct.rs`, which holds refills to the same aggregate text (CODE comment in 0004).

| Id | Name | Needs benchmark before adoption? | Expected read gain |
|---|---|---|---|
| 0005 | `trades.trader_step` | No | None on reads; makes the weak-trader share one `GROUP BY` |
| 0006 | `pools.factory`, `pools.stable`, same on `pools_by_token` | No | None on reads; venue relabel without re-decode (H1 in DATA_MODEL) |
| 0007 | state and board flags: `launch_known`, `trades_history_known`, `balances_known`, `unpriced_trades`, `trades_hourly` | No for the columns. B1-Base statement needs a test on 100 k synthetic rows | Board shows an Active stage without scanning trades: 0 extra rows read |
| 0008 | `usd_trades` on `candles_1m`, `candles_1h` | No | None; makes an all-unpriced bar return null |
| 0009 | `quote_prices_1m.hops`, `via` | No | None; labels chained prices |
| 0010 | `raw_logs` bloom index on `address` | Yes (BM-5) | Address lookup in the hot tail: from a full scan of one partition to the granules that hold the address (ESTIMATE: 90 to 99 percent skipped for a token younger than a week) |
| 0011 | `pool_state` | Yes (BM-4); default hold | Pool ranking in one keyed read of at most 64 pools instead of 64 on-chain calls |

### 0005_trades_trader_step.sql

Reason: R-12 and R-15. The trader rule has four steps (DATA_MODEL section 4); only the last is weak.

```sql
-- Base (8453), P-physical 0005. Appended last; the fold writes it from the
-- trader rule (base_routers.rs steps 1 to 4). 'unset' = written before the fold knew.
ALTER TABLE base.trades
    ADD COLUMN IF NOT EXISTS `trader_step`
        Enum8('unset' = 0, 'beneficiary' = 1, 'transfer' = 2, 'userop' = 3, 'tx_from' = 4)
        DEFAULT 'unset' CODEC(ZSTD(1));
```

Cost: 645 M rows x about 0.3 byte (4 values, sorted by token) = about 190 MB a year (ESTIMATE). The three views do not read it.

### 0006_pools_factory.sql

Reason: venue must come from the pool's factory, not the topic (workload finding 5); the factory is the key to relabel 47 percent of swaps once the Slipstream-style factories are identified. `stable` is Aerodrome v2's stable-curve flag (its `PoolCreated` carries it), needed so a `Sync`-based liquidity claim is not made for a stable pool (R-06).

```sql
ALTER TABLE base.pools
    ADD COLUMN IF NOT EXISTS `factory` FixedString(20) DEFAULT toFixedString('', 20) CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `stable` UInt8 DEFAULT 0 CODEC(ZSTD(1));

ALTER TABLE base.pools_by_token
    ADD COLUMN IF NOT EXISTS `factory` FixedString(20) DEFAULT toFixedString('', 20) CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `stable` UInt8 DEFAULT 0 CODEC(ZSTD(1));

ALTER TABLE base.pools_by_token_mv MODIFY QUERY
SELECT token, pool_id, kind, currency0, currency1, fee, tick_spacing, hooks, quote_token, venue,
       init_block, ver, factory, stable
FROM base.pools
WHERE token != toFixedString('', 20);
```

Cost: 1.1 M pools a year x 21 bytes x 2 tables = about 50 MB a year (ESTIMATE). For a v4 pool `factory` is the PoolManager.

### 0007_state_board_flags.sql

Reason: R-02 (board stages), R-04 (launch known), R-08 (old tokens), R-15 (unpriced volume). `trades_hourly` is the 24 hourly trade counts beside `vol_usd_hourly`, so the Active stage floor needs no trade read. Defaults are 0 = not known, so a row written before the fold knows a flag is never read as known.

```sql
ALTER TABLE base.token_state
    ADD COLUMN IF NOT EXISTS `launch_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `trades_history_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `balances_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `unpriced_trades` UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `trades_hourly` Array(UInt32) CODEC(ZSTD(1));

ALTER TABLE base.token_board
    ADD COLUMN IF NOT EXISTS `launch_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `trades_history_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `balances_known` UInt8 DEFAULT 0 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `unpriced_trades` UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `trades_hourly` Array(UInt32) CODEC(ZSTD(1));

-- Same text as 0001; applied again so the view reads the new columns (verify
-- with SHOW CREATE TABLE on a scratch server that `*` is re-expanded).
ALTER TABLE base.token_board_mv MODIFY QUERY
SELECT * FROM base.token_state;
```

Cost: about 60 bytes a row before compression (24 x 4 bytes of `trades_hourly` plus flags), about 25 bytes after ZSTD (ESTIMATE). On 1 to 3 M state rows that is under 100 MB, and under 1 M versions a day x 25 bytes = 25 MB a day before merge. `STATE_SELECT` and the `COLUMNS` list in `foldv3/state.rs` must add the five names in the same order; a unit test already fails when a written column is not selected (CODE `state.rs` test).

### 0008_candles_usd_trades.sql

Reason: R-15 and Q14. After 0004 the views turn an unpriced trade into a zero rate. An all-unpriced bar returns `open_usd = 0` (the sentinel key makes `argMin` return `price * 0`), which reads as a price of zero. A count of priced trades per bar lets the API return null.

```sql
ALTER TABLE base.candles_1m
    ADD COLUMN IF NOT EXISTS `usd_trades` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1));
ALTER TABLE base.candles_1h
    ADD COLUMN IF NOT EXISTS `usd_trades` SimpleAggregateFunction(sum, UInt64) CODEC(ZSTD(1));

ALTER TABLE base.candles_1m_mv MODIFY QUERY
SELECT
    token,
    quote_token,
    toStartOfMinute(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders,
    countIf(usd_per_quote_raw > 0) AS usd_trades
FROM (SELECT * REPLACE (ifNull(usd_per_quote_raw, 0) AS usd_per_quote_raw) FROM base.trades)
GROUP BY token, quote_token, bucket;

ALTER TABLE base.candles_1h_mv MODIFY QUERY
SELECT
    token,
    quote_token,
    toStartOfHour(block_time) AS bucket,
    argMinState(price_raw, block_number * 1048576 + log_index) AS open,
    argMaxState(price_raw, block_number * 1048576 + log_index) AS close,
    max(price_raw) AS high,
    min(price_raw) AS low,
    argMinState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 18446744073709551615)) AS open_usd,
    argMaxState(price_raw * usd_per_quote_raw,
                if(usd_per_quote_raw > 0, block_number * 1048576 + log_index, 0)) AS close_usd,
    max(price_raw * usd_per_quote_raw) AS high_usd,
    min(if(usd_per_quote_raw > 0, price_raw * usd_per_quote_raw, inf)) AS low_usd,
    sum(token_amount_raw) AS volume_token_raw,
    sum(quote_amount_raw) AS volume_quote_raw,
    sumIf(quote_amount_raw, side = 'buy') AS buy_volume_quote_raw,
    sum(toFloat64(quote_amount_raw) * usd_per_quote_raw) AS volume_usd,
    sumIf(toFloat64(quote_amount_raw) * usd_per_quote_raw, side = 'buy') AS buy_volume_usd,
    count() AS trades,
    countIf(side = 'buy') AS buys,
    uniqState(trader) AS traders,
    countIf(usd_per_quote_raw > 0) AS usd_trades
FROM (SELECT * REPLACE (ifNull(usd_per_quote_raw, 0) AS usd_per_quote_raw) FROM base.trades)
GROUP BY token, quote_token, bucket;
```

Cost: 8 bytes a bar before compression; a count of priced trades is small and repetitive. About 130 M to 240 M one-minute bars a year x about 1 byte after ZSTD (ESTIMATE). `foldv3/correct.rs` and `candles_sql` change in the same task (the USD arms add `sum(usd_trades) AS j_usd_trades`).

### 0009_quote_prices_depth.sql

Reason: R-19, chained prices to depth 2 or 3 (Zora, if content coins quote in creator coins).

```sql
ALTER TABLE base.quote_prices_1m
    ADD COLUMN IF NOT EXISTS `hops` UInt8 DEFAULT 1 CODEC(ZSTD(1)),
    ADD COLUMN IF NOT EXISTS `via` FixedString(20) DEFAULT toFixedString('', 20) CODEC(ZSTD(1));
```

Cost: 6 M rows a year (12 quotes) x 21 bytes, about 1 to 2 MB after ZSTD. If creator coins become quote assets (question 2 of DATA_MODEL) rows rise to the number of active creator coins x active minutes; ESTIMATE up to 1 M rows a day.

### 0010_raw_logs_address_index.sql (needs BM-5)

Reason: R-11. Find all `Transfer` logs of one token address in the hot tail without a second table.

```sql
ALTER TABLE base.raw_logs
    ADD INDEX IF NOT EXISTS bf_address address TYPE bloom_filter(0.01) GRANULARITY 4;
-- Only on a table that already has parts:
-- ALTER TABLE base.raw_logs MATERIALIZE INDEX bf_address;
```

Size: one filter per 4 granules = 32,768 rows; about 3 to 4 k distinct addresses in that many logs (ESTIMATE from 1,000 distinct emitters per 1,000 blocks = 86 k logs, MEASURED 430 to 522), 9.6 bits each = about 4 to 5 KB a filter. Per day of dense logs (37.5 M rows, 1,144 filters) 5.5 MB; for the selected tail (8 M rows a day) 1.2 MB a day. Same index on `base_raw.logs` (section 9).

### 0011_pool_state.sql (needs BM-4; default not adopted)

Reason: R-30 asks to rank pools of a token by validated liquidity or recent volume. Today only the main market's liquidity is stored (on the token row), and no per-pool figure exists. Adopt only if the product keeps this ranking.

```sql
CREATE TABLE IF NOT EXISTS base.pool_state
(
    `pool_id` FixedString(32) CODEC(NONE),
    `version` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_block` UInt64 CODEC(T64, ZSTD(1)),
    `as_of_log_index` UInt32 CODEC(T64, ZSTD(1)),
    `last_trade_block` UInt64 CODEC(T64, ZSTD(1)),
    `last_trade_time` DateTime CODEC(ZSTD(1)),
    `trades` UInt64 CODEC(T64, ZSTD(1)),
    `vol_hour` UInt32 CODEC(T64, ZSTD(1)),
    `vol_usd_hourly` Array(Float32) CODEC(ZSTD(1)),
    `liquidity_known` UInt8 CODEC(ZSTD(1)),
    `liquidity_quote_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_token_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_active_raw` UInt256 CODEC(ZSTD(1)),
    `liquidity_sqrt_price_x96` UInt256 CODEC(ZSTD(1)),
    `liquidity_tick` Int32 CODEC(ZSTD(1)),
    `liquidity_as_of_block` UInt64 CODEC(T64, ZSTD(1))
)
ENGINE = ReplacingMergeTree(version)
PRIMARY KEY pool_id
ORDER BY pool_id
SETTINGS index_granularity = 256, non_replicated_deduplication_window = 10000;
```

Cost: 22 to 40 rows a window, about 1 M rows a day, about 100 bytes a row before merge (ESTIMATE): about the size of `token_state` writes. That is why it is not default. Alternative with no table: the trading path asks the quoter contract for each of up to 64 pools of the token and picks the best (R-30 allows "rank by recent volume": derive from `trades` is not possible without scanning the token).

## 9. `base_raw` (design only, archive format unknown)

D3-5: the archive is being produced by another engineer; its format, location and coverage are unknown until audited. Design shape for loading it, to be confirmed against what arrives:

| Table | Order | Partition | Skip index | Note |
|---|---|---|---|---|
| `base_raw.blocks` | `number` | `intDiv(number, 1000000)` | none | |
| `base_raw.transactions` | `(block_number, tx_index)` | `intDiv(block_number, 1000000)` | none | No calldata unless the archive holds it (R-10) |
| `base_raw.logs` | `(block_number, log_index)` | `intDiv(block_number, 1000000)` | `bf_address` (as 0010), `bf_topic0` (bloom, 0.01, GRANULARITY 4) | Replay in block order; address lookup by skip index. 86.5 M dense logs per fast 1 M-block partition, 763 M per slow partition (MEASURED per block); the dense archive in ClickHouse is about 2.8 GB a day (ESTIMATE) |
| `base_raw.receipts` | `(block_number, tx_index)` | same | none | Only if the archive has them (L1 fee for other people's trades is not a product read) |

A folder is 1 M blocks. Because the regime change makes folders uneven, replay work units should be by log count or time, not by folder number (workload finding 1).

## 10. Benchmarks needed before adoption

Report for each: median, p99, p99.9 and busiest token; rows read, bytes, marks, parts, memory, cold and warm (L18). All on ft-1 `base_scratch`, never on `robinhood`.

| Id | What | Pass line | Gates |
|---|---|---|---|
| BM-1 | Open month of `trades` under 20.5 trades a second synthetic load for 24 h: parts count, hot-token tape read, trader-filter read, with and without nightly OPTIMIZE | Parts touched by the busiest token's tape at most 25; tape p99 under 100 ms warm; trader filter under 600 ms | OP-1, month partition |
| BM-2 | `token_state` + `token_board` at 22 to 40 rows a window for 24 h: merge CPU, parts, B1 rows read with FINAL | B1 under 150 ms and under 300 k rows read; insert time per window under 200 ms | state write design |
| BM-3 | `balances` at 10 M inserted rows a day: merge bytes per inserted byte; HO1 on a 1 M-holder token with and without `optimize_aggregation_in_order` | HO1 under 300 ms and under 500 MB | no partition on `balances` |
| BM-4 | `pool_state` write cost; trading read of 64 pools | Under 50 ms; write under 20 ms a window | 0011 |
| BM-5 | `raw_logs` with `bf_address`: all Transfers of one token younger than 1 week, in a 7-day tail of selected logs and in 1 day of dense logs | Granules read under 20 percent of the partition; under 500 ms | 0010, R-11 |
| BM-6 | Search over `token_meta` at 1 M, 3 M and 10 M rows, prefix of 1, 2, 3 letters | Under 300 ms at 3 M | no search copy |
| BM-7 | TT1 and M1 on a synthetic token with 73 M trades and 3 M traders | Memory under 1 GB with in-order aggregation; M1 under 1 s with a bounded window | statement changes |
| BM-8 | K1 `EXPLAIN PLAN` and run on `checkpoints` with 16 M rows | Under 20 ms, read-in-order shown | K1 fallback |
| BM-9 | Codec trial on one day of `trades` | Keep a codec only for more than 10 percent smaller | optional |
| BM-10 | Disk: last 90 days loaded on ft-1; table sizes per table | Matches section 5.2 within 30 percent | disk plan |

Operations item OP-1: nightly `OPTIMIZE TABLE base.trades PARTITION <open month>` (and `candles_1m`, `token_trader_stats` do not need it, they merge on their own as aggregating tables). Adopt only if BM-1 shows more than 25 parts touched.

## 11. Open questions

| # | Question | Needed for |
|---|---|---|
| 1 | Accept 0005 to 0009 as additions before the first apply? They change only columns and views, no data exists | Phase 5 |
| 2 | Is `pool_state` (0011) wanted, or does the trading path rank by the on-chain quoter? | R-30 |
| 3 | Disk: full history is 126 to 190 GB (ESTIMATE) against 149 GB free on a shared pod. Test window of 90 days, or a bigger disk (Anand) | Phase 6 |
| 4 | Is `ingest_log` at 180 M rows a year acceptable to keep without a TTL (L38)? | 5.3 |
| 5 | Bytes per trade on Base are unmeasured (73 is Robinhood's); repeat 5.2 after the first 7 days of data | All size figures |
