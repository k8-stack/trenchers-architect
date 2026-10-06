# Phase 4: Storage

**Studied:** 2026-09-30 → · **IN PROGRESS**
**Brief:** `04-storage-BRIEF.md`. Scope: what survives a restart and what serves history: ClickHouse `pulse.*`, the indexer's write
path into it, materialized views and derived tables, retention/tiering, and where history is read from.
**Code:** `solana-terminal` at **`0450a8009`** (prod `st-indexerd-6c7c7f4898-vvljl`, `st-api` ×2, `st-botd`, `st-ws-server`: all the
same image, read from the live pods 2026-09-30 ~06:30Z; indexer up 2026-09-29 23:13Z). `origin/dev` = `9da79ce2d` (79 commits ahead).
ClickHouse: single pod `clickhouse-0`, `clickhouse/clickhouse-server:24.8.14.39`, up since 2026-08-26 07:02Z.
Paths are under `crates/st-indexer/src/` unless stated.

**Re-checked 2026-10-03 ~14:00Z on prod `9708c2e71`** (all backend pods, deployed 12:49Z; indexer `st-indexerd-7dd66499b7-cw9c7`;
852 commits after `0450a8009`). Sections below cite `0450a8009` unless a 10-03 note says otherwise. Results: writer healthy (0 failed
inserts, 0 failed sends, 0 probe failures); F-041 filters hold (non-live unjudged 0); `trades` 20261001-03 0 unmerged duplicates;
**F-153 fixed from the cutover** (LaunchLab band 0 = 0 since 10-01); **F-156 partly fixed** (backfill part by #3030; 23 live
create/graduate sites unchanged); T52 not built.

Labels: **CONFIRMED** = code and live · **INFERRED** = code only · **UNKNOWN** = could not determine.

---

## 1. Storage map (5.1)

### 1.1 Inventory

`system.tables WHERE database='pulse'` (2026-09-30 ~06:40Z): **66 objects = 58 tables + 7 materialized views + 1 plain view.**
(The brief's "47" was `ch_tables`, which omits the 11 empty tables.) Newest row checked for the live tables: all within
seconds of now (`trades`, `transfers`, `candles_1s`, `trades_unpriced` 06:45:46-47Z; `candles_1m` 06:45:00).

**Tiering** (`system.parts`, active): only two tables use the `hot_cold` storage policy.

| Table | local disk | Azure Blob (`cold`) |
|---|---|---|
| `trades` | 305 parts, 883M rows, 143.8 GiB, partitions 20260806 → 20260930 | 1,365 parts, 870M rows, 138.4 GiB, 20240820 → 20260816 |
| `transfers` | 94 parts, 14M rows, 1.2 GiB, 20260831 → | 1,930 parts, 372M rows, 37.4 GiB, 20240129 → 20260830 |

Everything else is on the local disk. (Partitions 20260806-16 of `trades` sit on both disks: 60-day move TTL is per part; UNKNOWN
whether that is lag or late inserts into old partitions. Settled in §4.)

### 1.2 The main tables

| Table | Engine · ORDER BY · PARTITION · TTL | Raw / derived | Written by | Read by (24h, `system.query_log`) | Rows · size |
|---|---|---|---|---|---|
| `trades` | ReplacingMergeTree · `(slot, signature, event_index)` · day of `block_time` · to Blob at 60 d, never deleted | **raw** | ClickHouse writer `persistence/clickhouse.rs:17244` (`insert_trades_with_retry`); old-partition lane `:3066` (`insert_old_batch`); `candle_backfill.rs`, `terminal/marks.rs` (SQL) | indexer jobs, st-api, st-db (see 1.4) | 1.753B · 282 GiB |
| `transfers` | ReplacingMergeTree · `(mint, slot, signature, event_index)` · day · to Blob at 30 d | raw | writer (`TABLE` `clickhouse.rs:3016`) | indexer only | 386M · 38.6 GiB |
| `trades_unpriced` | ReplacingMergeTree · `(reason, mint, slot, signature, event_index)` · day · deleted at 30 d | raw (quarantine: trades live refused to price) | `clickhouse.rs:17339` (`insert_unpriced_records`) | indexer | 29.4M · 2.8 GiB |
| `candles_1s` | AggregatingMergeTree · `(mint, ts)` · day · deleted at 30 d | **derived** by `candles_1s_mv` FROM `trades` | MV; `terminal/candles.rs` (SQL insert) | indexer | 194M · 13 GiB |
| `candles_1m` | AggregatingMergeTree · `(mint, ts)` · day · deleted at 365 d | derived by `candles_1m_mv` FROM `candles_1s` (cascade), and `candles_1m_backfill_mv` FROM the `Null` table `candles_1m_backfill_null` | MVs; backfill; `quote_scale_repair/settle.rs` | indexer | 69M · 4.7 GiB |
| `mint_daily` | AggregatingMergeTree · `(mint, day)` · month · none | derived by `mint_daily_mv` FROM `trades` (rows ≥ 2026-08-07) and `mint_daily_backfill_mv` FROM `mint_daily_backfill_null` | MVs; `rollup_repair.rs`; `mint_daily_fold.rs` | indexer (9 files) | 6.6M · 1.7 GiB |
| `trader_pnl_daily` | AggregatingMergeTree · `(mint, trader, day)` · month · deleted at 90 d | derived by `trader_pnl_daily_mv` FROM `trades` (rows ≥ 2026-08-08, `trader != ''`) | MV only | indexer | 146M · 10.2 GiB |
| `mint_price_summary` | AggregatingMergeTree · `mint` · none · none | derived by `mint_price_summary_mv` FROM `candles_1s` (ATH high, first/last ts) | MV; `mint_price_summary_backfill.rs`; `quote_scale_repair/graduate.rs` | indexer | 2.4M · 132 MiB |
| `holder_state` | ReplacingMergeTree · `(mint, owner)` · none · none | durable holder book (per owner) | writer (`CH_WRITER_TABLES`) | indexer | 159M · 8.6 GiB |
| `holder_book_meta`, `holder_snapshots`, `holder_book` (2 h TTL), `cohorts` | ReplacingMergeTree / MergeTree, by mint | holder-side state | writer | indexer; `cohorts` also st-api | 2.1M / 1.6M / 135k / 4.2M |
| `creates` | ReplacingMergeTree · `mint` | raw (token births) | writer; `terminal/marks.rs` | indexer (15 files), st-api | 4.2M · 1.2 GiB |
| `token_card` | ReplacingMergeTree · `(chain, mint)` | derived (the durable card identity; Phase 3: fill-only hydrate) | indexer | indexer | 2.5M · 569 MiB |
| `graduations`, `pools` | ReplacingMergeTree · `mint` / `(mint, venue, pool)` | raw events (F-091, F-139 are about their labels) | writer | indexer, st-api | 331k / 440k |
| `coverage`, `wallet_links`, `dex_checked`, `dex_orders`, `fee_claims`, `token_boosts`, `quote_price_log`, `exec_fee_inflated`, `creator_launch_history`, `wallet_transfers` | mostly ReplacingMergeTree by mint/wallet | side data | writer (`clickhouse.rs:16945` fee_claims, `:17109` token_boosts; the rest via `CH_WRITER_TABLES`), `exec_fee_inflation.rs:429`, `dev_lifetime.rs:127` | indexer | small |

### 1.3 Control and ledger tables (not user-facing, but they decide what the user-facing ones hold)

| Table | What it is | Rows |
|---|---|---|
| `watermark` | durable ingest watermark (Phase 1, F-044) | 2 (5 unmerged) |
| `ingest_breaks` | every known ingest hole (Phase 1, F-008) | 237k |
| `ingest_pins` | slot cutover pins (`event_index_band_cutover_slot`, `pumpswap_raw_index_from_slot`, ...) | 3 |
| `slot_expected`, `slot_shortfall`, `slot_shortfall_judged` | per-slot expected-row ledger (gap detection) | 6.2M / 1 / 1 |
| `shed_ranges` | ranges the writer SHED (dropped) under pressure, for redrive | 31.8k |
| `trade_key_breaks` | trade-key disagreements seen by candle repair (`candle_repair.rs:2097`) | 28.5k |
| `candle_repair_queue`, `candle_repair_owner`, `candle_day_trust`, `candle_unsafe_days`, `candle_unsafe_mints` | candle repair machinery | 14k / 1 / 337 / 0 / 0 |
| `candles_1m_backfill_ledger`, `mint_daily_backfill_ledger`, `mint_daily_confirmed`, `mint_daily_repair_pending`, `token_card_backfill_ledger`, `trader_pnl_backfill_ledger`, `transfers_backfill_*` | per-day backfill / confirmation state | ≤ 448 each |
| `schema_fingerprint` | DDL fingerprint (boot schema check) | 1 |
| `programs_undecoded`, `txs_undecodable` | decode-drift quarantine (Phase 2, F-083) | 1.7M / 11.7k |
| `candles_1m_backfill_null`, `mint_daily_backfill_null` | `Null` engine: rows inserted here exist only to feed a backfill MV | 0 by design |

**Memory corrections (verified):** `trades_v2` does not exist (dropped; `trades` is the only trades table). The `candles_1m`
backfill is **alive**, not "dead since 09-13": `candles_1m_backfill_ledger` shows days 20260819-26 `done` between 2026-09-29 18:04Z
and 23:19Z, and 17 `INSERT INTO pulse.candles_1m_backfill_null ... SELECT ... FROM pulse.trades` ran in the hour to 06:42Z.

### 1.4 The one structural fact everything else hangs on

**Every derived table is fed at INSERT time, not from the deduplicated table.** A ClickHouse materialized view is a trigger on
each inserted block: `candles_1s`, `mint_daily`, `trader_pnl_daily` see every row of every `INSERT INTO pulse.trades`, and
`candles_1m` / `mint_price_summary` see every block `candles_1s` receives. `trades` is a ReplacingMergeTree, so a second copy of a
key disappears from `trades` at merge time, **but the MV fold of that second copy is already summed into the aggregates and never
comes out** (AggregatingMergeTree sums `trades`, `vol_sol`, `buys`, ...; it has no idea which source key a partial state came from).

What protects the derived tables, therefore, is only what stops a duplicate row reaching the INSERT:

| Guard | Scope | Evidence |
|---|---|---|
| Block-level dedup: content-derived `insert_deduplication_token` + `deduplicate_blocks_in_dependent_materialized_views=1` + `non_replicated_deduplication_window = 1000` on `trades` and each MV target | an **identical batch** retried (same rows, same token). A duplicate row inside a DIFFERENT batch has a different token and is NOT caught | CONFIRMED: code `persistence/clickhouse.rs:7423-7436` (`trade_insert_options`), `:7536-7580` (`dedup_window_tables`); table settings in `system.tables`; prod `system.query_log` last 1h: 852 `lane=live` + 6 `lane=mixed` inserts into `trades`, all with a token and `mv_dedup=1`, 0 errors |
| The writer's key window `RecentTradeKeys` (15 min, process memory) and the table probes (boot band, committed frontier, old partition) | rows the writer can see are already written | F-041, T13; studied in §2 |
| Nothing | a second writer outside the ClickHouse writer (`candle_backfill.rs`, `terminal/marks.rs`, repair jobs) | §2 |

`mint_price_summary` has **no** dedup window at all (its `SETTINGS` carry only `index_granularity`), but it aggregates with `max`/`min`,
which is duplicate-safe.

### 1.5 Who reads history (first cut; full study in §5)

24h of `system.query_log` SELECTs on `pulse.*` (one ClickHouse user `trenchers` for every service, so callers are split by client IP):

| Table(s) read | Queries/24h | Bytes read/24h | p50 ms | max ms | errors |
|---|---|---|---|---|---|
| `trades` | 181,160 | **70.86 TiB** | 19 | 81,157 | 2,693 |
| `creates` | 172,248 | 2.15 TiB | 5 | 13,545 | 0 |
| `trades` + `trades_unpriced` | 20,601 | 1.67 TiB | 190 | 11,178 | 0 |
| `mint_daily` | 129,530 | 1.04 TiB | 16 | 7,610 | 7 |
| `holder_state` | 5,720 | 682 GiB | 280 | 5,604 | 13 |
| `token_card` | 166,206 | 670 GiB | 11 | 10,197 | 2 |
| `trader_pnl_daily` | **7** | 72.6 GiB | **120,560** | 133,097 | 0 |

`pulse.trades` (282 GiB on disk) is read ~250× over per day. In the last hour **99.6% of those bytes came from `st-indexerd` itself**
(10.224.0.106: 6,642 queries, 1.37 TiB, 92 errors; the two st-api pods 20 + 11 queries, 5.8 GiB). So history read cost is the
indexer's own jobs (rebuilds, heals, repairs), not user page loads. Which jobs, and what the errors are: §5.

### 1.6 Other durable stores on the user path

- **Redis** `registry:snapshot` / `registry:ledger` (Phase 3 §6, fix-02): the card mirror. It is what boot restores cards from;
  ClickHouse only replays the seconds after the snapshot slot (and skips non-curve venues, F-151).
- **Postgres** (`st-db`): 4 st-db files read `pulse.trades` (via ClickHouse). Whether any Postgres table serves market data: pending (§5).

---

## 2. Write path (5.2), table by table

Anand (2026-09-30): "go deep inside ClickHouse, end to end, every table". Order: A raw feeds (`trades`, `trades_unpriced`,
`transfers`) → B derived → C holders → D token identity → E control. Each table: schema, writer, readers, live health, agreement.

### 2.1 `pulse.trades` (A1)

**Schema** (44 columns, `system.columns` 2026-09-30). Engine `ReplacingMergeTree(block_time)`: the version column is `block_time`,
so of two rows with one key the LATER `block_time` wins, and only if both sit in the same day partition. Groups:

| Group | Columns | Notes |
|---|---|---|
| key | `slot`, `signature`, `event_index` (Int32) | ORDER BY; `event_index` carries the venue band (F-042, F-153) |
| time | `block_time` (DateTime64(3), DoubleDelta+ZSTD), `ingest_time` (MATERIALIZED `now64(3)`: insert time, F-027), `tx_index` (default 4294967295 = unknown) | partition = day of `block_time` |
| who / what | `mint`, `trader`, `creator` (empty for every venue but the pump.fun curve: F-151), `side`, `ix_name`, `venue` (brand, F-019), `pool` | bloom-filter skip indexes on `mint` and `trader` (granularity 4) |
| amounts | `sol_amount_lamports`, `token_amount_raw`, `token_decimals` + `_known` / `_authority` / `_source` (F-085) | |
| fees | `fee_lamports`, `creator_fee_lamports`, `buyback_fee_lamports`, `network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports` | |
| reserves / price | `virtual_*`, `real_*` reserves, `pre_price_sol`, `post_price_sol`, `is_mayhem` | candles derive price from these (§3) |
| non-SOL quote | `quote_mint`, `quote_amount_raw`, `quote_decimals`, `quote_*_reserve_raw` (UInt128), `quote_usd`, `sol_usd`, `quote_path`, `quote_trust` | |
| candle flags | `ohlc_side_pool`, `ohlc_main` (default 2) | read by every candle MV |
| writer | `writer_epoch` (leader epoch, zombie-writer check) | |

**Where the bytes are:** `signature` 142.3 GiB and `trader` 54.2 GiB of 282 GiB (base58, compression ratio 1.0 and 1.3).

**Writer.** One process writes `trades`: the ClickHouse writer task in `st-indexerd` (`persistence/clickhouse.rs`). Producers push
`WriterEvent::Trade` into one bounded channel (capacity 100,000, `:162`); lanes (`writer.rs:449`): `live`, `pool_poll`,
`restart_replay`, `catch_up`, `gap_heal`, `history_walk`, `history_heal`, `seven_day_backfill`, `redrive`. The writer owns the buffer
(`TradeBatchState`, `:15338`) and flushes at `CH_WRITER_MAX_BATCH_AGE_MS` = 5000 (prod env) or the batch size. Older-than-retention
partitions go through a separate old-partition lane (`insert_old_batch`, `:3044`). The two other `INSERT INTO pulse.trades` in the
code (`terminal/marks.rs:5236`, `candle_backfill.rs:5638`) are inside `#[cfg(test)]` modules.
CONFIRMED in prod, 7 days of `system.query_log`:

| lane (`log_comment`) | INSERTs | rows written incl. MV rows | token | errors |
|---|---|---|---|---|
| live | 301,205 | 312.4M | yes | 0 |
| mixed | 3,733 | 5.79M | yes | 0 |
| gap_heal | 666 | 4.36M | yes | 0 |
| restart_replay | 19 | 57k | yes | 0 |
| catch_up | 17 | 220 | yes | 0 |

**The guard chain before each INSERT** (`flush_rows`, `:16317-16744`), in order:

| # | Guard | Scope | Failure polarity | Prod (pod `…vvljl`, ~7.6h) |
|---|---|---|---|---|
| 1 | boot-band probe (`split_preexisting_boot_band`) | rows in the resume band, while armed | fail CLOSED: batch dropped, frontier regressed, healer replays | caught 123 catch-up rows |
| 2 | committed-frontier probe (`split_preexisting_committed`, TRE-4220) | rows at or below `flushed_max_slot`; **inert before the first flush after boot** | fail OPEN: batch inserted, cells sent to the repair ledger | 0 probe failures |
| 3 | key door (`RecentTradeKeys`, 15 min, ≤ 400k 128-bit digests, process memory) | copies within the batch or of a key committed in the window; a different trade on the same key is a COLLISION (kept one, other → `trade_key_breaks`) | n/a | 270 collisions (F-153) |
| 4 | block token + MV dedup | an identical retried batch | n/a | every insert carries it |
| after | retry 3× (1 s / 4 s / 16 s), then frontier regressed to the batch's min slot and the range handed to the healer | | | 0 failed inserts on all 21 tables |

T13 on this pod: 0 rows reached the insert unjudged in any lane. `trades` 20260928-30 hold **0 unmerged duplicate keys**.

**The trade key and F-153.** `ingest_pins`: `event_index_band_cutover_slot` 452,000,000 (pinned 2026-09-29 18:00:27Z),
`candle_tx_order_from_slot` 451,719,008, `pumpswap_raw_index_from_slot` 450,826,000. Live slot at 2026-09-30 ~07:00Z: 451,891,011,
so the cutover is ~109k slots (~12 h) away and 0 rows exist past it. Until then band collisions keep dropping real legs (270 on
this pod). Rows before the cutover stay lost (a heal rebuilds the same key). **2026-10-03: cutover passed on 09-30; LaunchLab rows in
band 0 = 0 on 10-01/02/03; no collision counted on pod `…cw9c7`.**

**Misdated healer rows (F-067).** Fix is live: 0 rows dated outside their slot's day in 20260926-30. Residue: 20260924 7,501 and
20260925 1,634 rows (DAMM v2, LaunchLab, DBC, bags). 0 of 3,702 checked exist on their true day: stored once, wrong day.

**Loss under pressure.** `shed_ranges` holds only the writer's `in_flight` heartbeat rows (18,300 for `trades`, 13,542 `transfers`,
07-31 → now): no real shed recorded. A live trade whose channel send fails is counted (T25 `writer_send_failed` 0 of 5.94M sent).
Creates, graduations and 7-day-backfill trades are NOT counted: **F-156**.

**Readers.** 24h: 181,160 SELECTs, 70.86 TiB, 2,693 errors; 99.6% of the bytes from `st-indexerd`. Studied in §5.

**Agreement.** Inside `trades`: key uniqueness holds (0 unmerged). Against the chain: F-153 (collisions), F-045 (live loss, Phase 1),
F-001 (phantoms). Against derived tables: §3.

## 3. Materialized views and derived tables (5.3)

_Pending._

## 4. Retention, tiering, partitioning and backups (5.4)

_Pending._

## 5. Read path (5.5)

_Pending._

## 6. Config table

_Pending._

## 7. One real record traced (5.6)

_Pending._

## 8. Failure modes

_Pending._

## Phase 4 findings index (kept current; details in `FINDINGS.md`)

| ID | Sev | Status | Section | One line |
|---|---|---|---|---|
| F-156 | S3 | INFERRED (code), not observed · 10-03 PARTIAL (backfill part fixed by #3030; live sites remain) | 2.1 | create / graduation / 7-day-backfill rows dropped silently on a full writer channel (28 sites), despite "loss is never silent" |
| F-159 | S2 | CONFIRMED | 5 | transfers-backfill traded filter fails 100 % with Code 164 (POST + readonly=1) since 09-29 18:00 |
| F-160 | S1 | CONFIRMED | 2.1 | both copies of a fork-replayed trade are stored and folded; phantom ledger never closes (79-131 pairs/day) |
| F-161 | S3 | CONFIRMED | 4 | 45 GiB Blob cache admits ~22 GB/7 d (background lane bypasses it) on the saturated P20 |
| F-162 | S2 | CONFIRMED | 2.1 | live insert has no timeout; writer stop abandons its channel; grace 60 s vs 120 s assumed; no preStop |
| F-163 | S3 | CONFIRMED | 2.1 | dedup token is a content hash (re-sealed batches re-fold); small-table inserters have none |
| F-164 | S3 | CONFIRMED | 5 | 42 % of rollup answers refused by the gate while folds match raw exactly |
| F-165 | S2 | CONFIRMED | 3 | no candle day trusted/seeded since 08-26; repair queue 13,078 (99 % unattempted); OHLC history under 8 formulas |
| F-166 | S3 | CONFIRMED | 5 | the 09-28/29 p95 plateau was a query-text swap, not the candle deletes |

F-159..F-166 were filed by the independent ClickHouse review (`../clickhouse-production-architecture-independent-review-2026-09-30.md`, evidence `../evidence/clickhouse-2026-09-30-independent/`). Carried and re-measured here: F-041 (T13: filters held, 0 unjudged), F-067 (fix live; 9,135 misdated rows remain, not doubled),
F-153 (cutover passed 2026-09-30; fixed from the cutover, checked 2026-10-03).

## 9. Open unknowns

| # | What is not known | Settle by |
|---|---|---|
| U4-1 | whether `trades` partitions 20260806-16 on the local disk (beside their Blob parts) are TTL-move lag or late inserts into old partitions | §4: `system.parts` `modification_time` / `max_time` per part on those partitions, `system.part_log` moves |
| U4-2 | what the 2,693 failed `pulse.trades` SELECTs in 24h are (timeouts, memory, Blob) and which job issued them | §5: `system.query_log` exceptions grouped by `normalized_query_hash` and error code |

## 10. WHAT THIS DESIGN ASSUMES

_Collected so far:_

| # | Assumption | What breaks it silently | Evidence so far |
|---|---|---|---|
| S-1 | **A trade reaches `INSERT INTO pulse.trades` at most once, or in an identical retried batch.** The derived tables (`candles_1s`, `candles_1m`, `mint_daily`, `trader_pnl_daily`) are folded at insert time; the ReplacingMergeTree merge that removes a duplicate from `trades` never removes it from them. | Any writer that re-sends a key in a different batch: a heal after the 15-min key window, a restart (window is process memory, F-041), a backfill, a second write path. | §1.4 |
| S-2 | **The writer channel never fills.** Only live trades are counted when it does; creates, graduations and backfill trades vanish silently (F-156), and nothing gauges its depth. | A ClickHouse slowdown longer than the channel absorbs (100k rows ≈ a few seconds at peak), or a burst of backfill. | F-156; not observed (0 of 5.94M) |
| S-3 | **A trade's key is unique to that trade.** | Band collisions until slot 452,000,000 (F-153, now passed); a new venue added without its own band (F-042). | 270 collisions in 7.6 h before the cutover; 0 after (10-03) |
| S-4 | **Two copies of a key land in the same day partition.** `ReplacingMergeTree(block_time)` collapses only within a partition. | A writer that stamps a different `block_time` (F-067: 9,135 rows stuck on 09-24/25). | §2.1 |
