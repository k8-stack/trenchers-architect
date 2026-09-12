# Code audit: ClickHouse schemas, write paths, read paths (both lanes)

*Audited 2026-09-12 against `origin/robinhood` @ `6661c87d5`. Input for `../storage-architecture.md`, `../clickhouse-architecture.md`, `../query-architecture.md`. The final section is the agent's own addendum correcting two earlier statements; both are kept so the correction is visible.*

---

I have everything I need. Writing up the audit.

---

# ClickHouse storage & query audit — `st-wt-arch` @ `robinhood` / 6661c87d5

**Top-line correction to the brief.** Migration 0028 does **not** touch `pulse.trades`. It drops the partition key from `pulse.creates` and `pulse.graduations` only (`migrations/clickhouse/0028_mint_keyed_repartition.sql:1-2`, `:119-123`). `pulse.trades` **still has `ORDER BY (slot, signature, event_index)`** exactly as created in 0001 (`0001_init.sql:104`). The mint-first re-key is `trades_v2`, migration **0049, which does not exist in this tree** (numbering gaps: 0011, 0014, 0045, 0049, 0065). Its design lives in `docs/architecture/trades-v2-rekey-runbook.md:189-191` (`ORDER BY (mint, block_time, signature, event_index)`). 0036 adds a *projection* as a partial substitute and is also unapplied-by-boot.

---

## 1. Table catalogue

### 1.1 `pulse` (Solana) — live definition after all migrations

| Table | Engine (version col) | PARTITION BY | ORDER BY | TTL (now) | Indexes / projections |
|---|---|---|---|---|---|
| `trades` | ReplacingMergeTree(`block_time`) | `toYYYYMMDD(block_time)` | **`(slot, signature, event_index)`** | **60 DAY TO VOLUME 'cold'** (0001 `30d DELETE` → 0006 `30d TO VOLUME` → 0040 `60d TO VOLUME`; `0040:39-41`) | `idx_mint` bloom(0.01) G4, `idx_trader` bloom(0.01) G4 (`0001:79,91`); projection `p_mint_slot (mint, slot) ORDER BY (mint, slot)` **designed, not boot-applied** (`0036`) |
| `creates` | RMT(`block_time`) | **`tuple()`** (0028 applied, verified prod 2026-08-24 per `0036:258-262`) | `mint` | none | `idx_symbol_lc` bloom, `idx_name_ngram` ngram (0010) |
| `graduations` | RMT(`block_time`) | **`tuple()`** (0028) | `mint` | none | — |
| `transfers` | RMT(`block_time`) | `toYYYYMMDD(block_time)` | `(mint, slot, signature, event_index)` | **60 DAY TO VOLUME 'cold'** (`0040:52-54`) | — |
| `wallet_transfers` | RMT(`block_time`) | `toYYYYMMDD(block_time)` | `(owner, slot, signature, event_index)` | 0017 shipped `90d DELETE`; **0044 replaced it with `ingest_time + 90 DAY TO VOLUME 'cold'`** (`0044:119-124`) | — |
| `candles_1s` | AggregatingMergeTree | `toYYYYMMDD(ts)` | `(mint, ts)` | `ts + 30 DAY DELETE`, `ttl_only_drop_parts=1` (0016) | — |
| `candles_1m` | AggregatingMergeTree | `toYYYYMMDD(ts)` | `(mint, ts)` | `ts + 30 DAY DELETE`, `ttl_only_drop_parts=1` | — |
| `trade_rollup_5m` | AggregatingMergeTree | `toYYYYMMDD(bucket)` | `(mint, bucket)` | `bucket + 30 DAY DELETE` | — |
| `trader_pnl_daily` | AggregatingMergeTree | `toYYYYMM(day)` | `(mint, trader, day)` | `day + 90 DAY DELETE` | — |
| `mint_daily` | AggregatingMergeTree | `toYYYYMM(day)` | `(mint, day)` | **none** | — |
| `mint_price_summary` | AggregatingMergeTree | `tuple()` | `mint` | none | — |
| `trades_unpriced` | ReplacingMergeTree (no version arg) | `toYYYYMMDD(block_time)` | `(reason, mint, slot, signature, event_index)` | `block_time + 30 DAY` | quarantine; **feeds no MV, enforced by a CI grep** (`0046:23-44`) |
| `token_card` | RMT(`ver`) | `tuple()` | **`(chain, mint)`** | none | `idx_symbol_lc` bloom, `idx_name_ngram` ngram; `index_granularity = 1024` |
| `cohorts` / `coverage` | RMT(`updated_at`) | none | `mint` | 365 DAY TO VOLUME 'cold' (0021, gated `CH_COLD_RETENTION`, **off in prod**) | — |
| `holder_snapshots` | RMT(`ts`) | none | `(mint, ts)` | 180 DAY TO VOLUME 'cold' (0021) | — |
| `holder_book` | MergeTree | none | `(mint, snap_ts, owner)` | `snap_ts + 2 HOUR` | — |
| `holder_state` / `holder_book_meta` | RMT(`ver`) | none | `(mint, owner)` / `(mint)` | none | — |
| `pools` | RMT(`ver`) | — | `(mint, venue, pool)` | none | — |
| `slot_expected` | RMT(`flushed_at`) | `toYYYYMMDD(flushed_at)` | `(slot, writer_epoch)` | `flushed_at + 90 DAY` | — |
| `ingest_breaks` / `slot_shortfall` / `slot_shortfall_judged` | RMT | `tuple()` | `(kind, slot_from, slot_to)` / `slot` / `slot` | none | — |
| `dex_orders` / `dex_checked` | MergeTree / RMT(`checked_at`) | — | `(mint, order_type, payment_at, observed_at)` / `mint` | none | — |
| `fee_claims` | MergeTree | — | `(claimer, block_time, signature, event_index)` | none | — |
| `venue_reconciler_price_events` | MergeTree | — | `(mint, observed_at)` | `observed_at + 90 DAY` | — |
| `mint_decimals` + 3 audit tables (0033) | RMT(`version`) | — | `mint` etc. | none | — |
| `watermark` | RMT(`updated_at`) | — | `id` (singleton) | none | — |
| `exports`, `wallet_links`, `shed_ranges` | RMT | — | — | exports 365d TO cold | — |
| `wt.*` (13 objects, 0026/0041/0050) | RMT(`ver`/`rev`) + 2 AggregatingMergeTree | `intDiv(slot, 216000)` on fills/flows/user_feed | all keyed `(…, chain, …)` after 0050 | none | empty in prod as of 2026-08-20 |

**Solana MV graph (source → target):**
- `pulse.trades` → `candles_1s_mv` → `candles_1s` (0009)
- `pulse.candles_1s` → `candles_1m_mv` → `candles_1m` (0015, cascade with `argMinMergeState`/`argMaxMergeState`)
- `pulse.candles_1s` → `mint_price_summary_mv` → `mint_price_summary` (0038)
- `pulse.trades` → `trade_rollup_5m_mv` → `trade_rollup_5m` (0013)
- `pulse.trades` → `trader_pnl_daily_mv` → `trader_pnl_daily` (0019, with a `block_time >= __TRADER_PNL_CUTOVER__` predicate)
- `pulse.trades` → `mint_daily_mv` → `mint_daily` (0022)
- `wt.user_feed` → `user_wallet_position_mv` / `user_daily_mv` → those tables (0026:887, :960)

**Trade-row identity, Solana:** `(slot, signature, event_index)` — the sort key and the dedup key. `block_time` is the version column, chosen because duplicate rows are byte-identical (`0001:93-101`). There is **no `is_deleted`**: Solana has no reorg retraction model; a replay collapses at merge.

### 1.2 `pulse_evm`

| Table | Engine | PARTITION BY | ORDER BY | TTL |
|---|---|---|---|---|
| `trades` (0051) | RMT(`ver`) | `toYYYYMMDD(block_time)` | **`(chain, token, block_number, tx_hash, log_index)`** | **none** |
| `tokens` (0052/0057/0068) | RMT(`ver`) | `tuple()` | `(chain, token)` | none |
| `holders` (0055) | RMT(`ver`) | `tuple()` | `(chain, token, holder)` | none |
| `token_holders` (0056) | RMT(`ver`) | `tuple()` | `(chain, token)` | none |
| `candles_1s` (0058) | AggregatingMergeTree | `toYYYYMMDD(ts)` | `(chain, token, ts)` | `ts + 30 DAY DELETE` |
| `candles_1m` (0060) | AggregatingMergeTree | `toYYYYMMDD(ts)` | `(chain, token, ts)` | `ts + 30 DAY DELETE` |
| `trader_daily` (0062) | AggregatingMergeTree | `toYYYYMM(day)` | `(chain, token, trader, day)` | `day + 90 DAY DELETE` |
| `image_mirror` (0066) | RMT(`ver`) | `tuple()` | `(chain, token)` | none |
| `quote_assets` (0067) | RMT(`ver`) | — | `(chain, address)` | none |
| `derived_populated` (0064) | RMT(`ver`) | — | `(chain, target)` | none |
| `watermark` (0051/0053) | RMT(`updated_at`) | `tuple()` | `chain` | none |

Skip indexes on `pulse_evm.trades`: `idx_block` **minmax** on `block_number` (exact — monotonic with `block_time`) and `idx_trader` bloom(0.01) (`0051:246-250`). Four CHECK constraints reject unstamped writes: `venue != ''`, `chain != ''`, `ver != 0`, `quote_token != ''` (`0051:256-271`).

**EVM MVs:** `trades` → `candles_1s_mv` → `candles_1s`; `candles_1s` → `candles_1m_mv` → `candles_1m`; `trades` → `trader_daily_mv` → `trader_daily`. All three MV bodies filter `WHERE is_deleted = 0 AND decimals_known = 1 AND quote_decimals_known = 1` (`0059:57-59`, `0063:34-37`) — so an unpriceable row is dropped from the ladder rather than folded as a guess.

**Trade-row identity, EVM:** `(chain, token, block_number, tx_hash, log_index)`. `ver` is the version column and `is_deleted` an **ordinary column**, deliberately *not* `ReplacingMergeTree(ver, is_deleted)` — the two-argument form physically deletes tombstoned rows at merge, which violates the never-delete doctrine and destroys the reorg audit trail (`0051:98-104`).

---

## 2. Write paths

### 2.1 Solana — `st-indexerd` (`crates/st-indexer/src/persistence/clickhouse.rs`, 16,418 lines)

Single writer, leader-elected. Hot path pushes `WriterEvent` into a **bounded mpsc of 100,000** (`clickhouse.rs:141`); one drain task per table via the `clickhouse` crate's `Inserter`.

- **Batch:** `DEFAULT_BATCH_SIZE = 5000` rows (`:482`), `DEFAULT_MAX_BATCH_AGE_MS = 1000` (`:489`). Env `CH_WRITER_BATCH_SIZE` (clamp 100–100k), `CH_WRITER_MAX_BATCH_AGE_MS` (clamp 50–10,000). Prior values were 500/200 ms; raised to cut part formation ~5×.
- **Format:** RowBinary via `clickhouse::Row` derive — **positional**, so struct field order is a wire contract (`:7829-7861`).
- **`async_insert`: NOT USED, and forbidden.** `docs/architecture/clickhouse-runbook.md:37-47` — *"`insert_deduplication_token` is in the async queue's `settings_to_skip`, so async deliberately merges inserts with different tokens into one block, destroying the entire basis of retry safety."*
- **Insert settings:** `INSERT_SETTINGS = [("max_insert_threads","1"),("max_insert_block_size","100000")]` (`:2853-2856`).
- **Dedup tokens:** every trades/transfers insert carries `insert_deduplication_token` (content-derived SHA-256), `deduplicate_blocks_in_dependent_materialized_views=1`, and a deterministic `query_id = st-indexer:{table}:{token}` (`:4125-4132`). `non_replicated_deduplication_window` is raised at boot (`CH_TRADES_DEDUP_WINDOW`, default 1000) on `trades`, `transfers`, **and every enabled MV target** — omitting a rung would let a retry double-fold it (`:4166-4200`).
- **Failure behaviour:** bounded exponential retry — 3 retries at 1 s / 4 s / 16 s, ~21 s total (`:511-535`, env `CH_WRITER_RETRY_ATTEMPTS`, `CH_WRITER_RETRY_BASE_MS`). After that the batch is **declared lost to the gap healer**, not silently dropped. On channel-full the LIVE hot path uses `try_send` (drop + WARN + counter, persist frontier notes the gap); the off-hot-path chain catch-up blocks up to 2 s first (`:16-26`).
- **Per-table drop counters** exist for all 19 tables (`:199-240`) and are exported as `record_ch_rows(table, "dropped", …)`.
- **Boot schema:** `ensure_schema` `include_str!`s ~35 migration files, warn-and-continue. **0006, 0028, 0036, 0037, 0040, 0050 and the entire `pulse_evm` family are in the `MANUAL` allowlist** (`:10507+`) and never run at boot.

### 2.2 EVM — `evm-indexer` (`crates/st-indexerd-evm/src/writer.rs`)

Simpler and synchronous. `TradeWriter` buffers rows in `self.pending`; `flush_inner` opens one `client.insert::<TradeRowWire>("trades")`, writes every buffered row, and `end()`s it (`writer.rs:684-712`). There is **no row-count or age threshold** — the flush cadence is the scan cycle (`flush_for_scan(scanned_to)`, called from `indexer.rs:2189`). Separate un-batched inserters exist for `tokens`, `quote_assets`, `holders`, `token_holders`, `image_mirror`.

Two hard contracts:
1. **`FlushToken`** — a proof-of-durability type only `flush()` can mint; the watermark advance requires one, so the cursor can never overshoot what landed (`writer.rs:16-17`, `:459`, `:499`).
2. **Two ClickHouse clients.** The insert client deliberately carries **no read bounds**, because the shared 10 s `max_execution_time` would start failing large batches (`writer.rs:533-534`, `:855-856`, pinned by a test at `:1244`).

**`ver = (writer_epoch << 40) | seq`** (`crates/st-indexerd-evm/src/ver.rs:16-38`). 24 bits of leadership epoch in the high bits, 40 bits (~1.1e12) of per-term sequence in the low. Because the epoch dominates, **any row from a newer term outranks every row from an older one**, which is the tiebreak a bare per-writer counter cannot give: on a leadership change or against a zombie, a naive counter would emit an equal-or-lower `ver` for the same key and lose the merge — leaving a retracted trade visible or replacing a valid trade with a stale tombstone, silently. `writer_epoch` is also stored as its own column so a zombie's rows stay filterable without unpacking. `pack()` refuses epoch 0 (`ver = 0` would fail `CONSTRAINT ver_stamped`), epoch > 2²⁴−1, and seq > 2⁴⁰−1. Epochs are minted from wall-clock minutes *plus* a guard, because two processes starting in the same minute would otherwise mint colliding `ver`s (`ver.rs:70-80`).

---

## 3. Read paths

### 3.1 `st-indexerd` HTTP (Solana terminal)

| Endpoint | SQL site | Table | Bounds | FINAL? |
|---|---|---|---|---|
| candles (query-time fallback) | `terminal/candles.rs:236-266` | `pulse.trades` | `mint = ?` **AND** `block_time >= ? AND < ?`; `LIMIT 1 BY signature, event_index` | no |
| candles (1s rung) | `candles.rs:298-320` | `pulse.candles_1s` | `mint = ?` + `ts` half-open; `argMinMerge`/`argMaxMerge` | no |
| candles (1m rung) | `candles.rs:345-365` | `pulse.candles_1m` | same shape | no |
| candles (MV-empty probe) | `candles.rs:671-675` | `pulse.trades` | `mint = ?` + span, `LIMIT 1` | no |
| trade tape | `terminal/trades.rs:392-415` | `pulse.trades` | `mint = ?` **AND `block_time >= now() - INTERVAL {window_hours} HOUR`**, keyset `before`, `LIMIT ?` | no |
| top traders | `terminal/traders.rs:438-460` | `pulse.trades` | `mint = ?` + optional `recency_clause`; **`GROUP BY trader` over the mint's whole window**, `LIMIT 1 BY signature, event_index` | no |
| top traders (rollup arm) | `traders.rs:222`, `:255` | `pulse.trader_pnl_daily`, `…_backfill_ledger FINAL` | keyed | **FINAL on the tiny ledger only** |
| holders | `holder_state_reader.rs:812`, `:833`, `:849` | `holder_book_meta`, `holder_state` | `mint IN (…)` / `(mint,owner) IN (…)`, `GROUP BY` | no |
| search (point) | `search_ch.rs:545-553` | `pulse.token_card` | `chain = 'solana' AND mint = ?`, `ORDER BY ver DESC LIMIT 1 BY chain,mint` | no |
| search (text) | `search_ch.rs:607-621` | `pulse.token_card` | `chain = 'solana' AND (lower(symbol)=lower(?) OR lower(name) LIKE ?)` — **rides `idx_symbol_lc` / `idx_name_ngram`**; `ORDER BY created_at DESC` then `LIMIT ?` | no |
| search (card point, second site) | `search_ch.rs:1818-1826` | `pulse.token_card **FINAL**` | `chain` + `mint = ?`, `LIMIT 1` | **YES** — the only FINAL on a serving path in st-indexer |
| dev-tokens | `terminal/dev_tokens.rs:67`, `:75`, `:86-99` | `pulse.creates` | `WHERE creator = ?` — **no time bound** (table has no TTL, `tuple()` partition, but `creator` is *not* the sort key: `ORDER BY mint`) | no |
| completeness | `terminal/completeness.rs:114` | `pulse.coverage` | `mint = ?` `ORDER BY updated_at DESC LIMIT 1` | no |
| marks | `terminal/marks.rs:900`, `:1699`, `:1732`, `:1776`, `:1799` | trades/graduations/dex_orders/fee_claims/creates | mint-keyed | no |

**Flagged.** `dev_tokens` and `search`'s creator arms filter `pulse.creates` on `creator`, which is not in `ORDER BY mint` and has no skip index — a **full scan of an untiered, never-TTL'd table** (~187k rows on ft-1, ~1.9M on prod; small today, unbounded forever). `traders.rs:438` is the single heaviest terminal query; `docs/architecture/terminal.md:144-149` measured it at 8.5 s in prod and records that several concurrent ones dragged candle reads from 14 ms to a 1.8 s p99 by contention alone. The whole family carries `ch_mem_guard_interactive()` and `TERMINAL_CANDLE_MAX_SECS` (default 5 s); tests pin that **no candle SQL contains `FINAL`** (`candles.rs:2655`) — *"a whole-table merge OOMs the capped instance."*

Flag gating: `TERMINAL_CANDLE_MV` (default ON) arms the ladder; `TERMINAL_CANDLE_MV_FLOOR_DAYS` (28) routes older requests to raw trades; `TERMINAL_CANDLE_1M_READ` is off pending the `candles_1m` repair; `CH_MINT_DAILY_READ=0` and `CH_WINDOW_MV` default off.

### 3.2 `evm-api` — and why `/robinhood/pulse` reads ~7.1M rows

All reads live in `crates/st-indexerd-evm/src/read.rs` and route from `http_server.rs:947-959`. Bounds are **URL parameters, not a SQL `SETTINGS` clause** (`read.rs:67-73`): `max_execution_time=10`, `max_memory_usage=1e9`, `max_bytes_before_external_group_by=5e8`, `max_rows_to_read=2e8`, `max_threads=4`. `READ_BOUNDS` is deliberately the empty string (`:85`) — because `clickhouse-rs` switches GET→POST above 8,192 bytes of SQL and appends `readonly=1`, at which point ClickHouse rejects an inline `SETTINGS` clause with Code 164. Adding the cohort CTEs took `/pulse` from under the threshold to **19 KiB**, and the board went blank.

`DEDUPED_CTE` (`read.rs:119-142`) is `SELECT … FROM trades FINAL WHERE chain = ? AND is_deleted = 0`. **This is the one place `FINAL` is used on a hot path anywhere in the repo, and it is deliberate**: the previous `GROUP BY <sorting key> argMax(col, ver)` built a hash table keyed by every trade on the chain — measured at 2.79M trades, the dedup alone cost **1.51 GiB against the 1 GB `max_memory_usage`**, so both `/pulse` and `/board` failed with Code 241. `FINAL` merges parts in sorted order instead: 307 MiB, 382 ms. Equivalence was verified over a frozen block range across all 48,827 tokens (`read.rs:88-118`).

`pulse_sql` (`read.rs:1361-1755`) is **not** unbounded in time. `deduped_cte_windowed(BOARD_LOOKBACK_DAYS)` injects `AND trades.block_time >= now() - INTERVAL 7 DAY`, qualified so the `toYYYYMMDD(block_time)` partition key prunes (`:147-160`). **The scan is unbounded in *tokens*, not in time.** Concretely, every request:

1. reads the **entire 7-day window** of `pulse_evm.trades` under `FINAL` — at ~1M rows/day that is ~7M rows, which is the observed 7.1M;
2. feeds it to `agg`, which does `GROUP BY token` **over all tokens** with `count()`, six `sumIf`/`countIf`s, two `argMax(PRICE_SQL, EVENT_ORD_SQL)` and **`uniqExact(trader)`** — an exact per-token hash set, the most expensive aggregate available;
3. runs four further chain-wide CTEs: `tok` (all `tokens`), `th` (all `token_holders`), `hold` (all `holders`, grouped per `(token, holder)`), `hold_n`, and `seen` (a second pass over `holders`, correctly restricted to `(token, deployer)` pairs — `:1493-1502` records that written open it was a full second pass);
4. LEFT JOINs five ways from `tok`, then `ARRAY JOIN`s a computed `progress_approx`;
5. applies `row_number() OVER (PARTITION BY stage ORDER BY …)` over **every joined row**;
6. and only then applies `WHERE rn <= {limit} ORDER BY rn, launch_block DESC LIMIT {limit}`.

So `limit=300` prunes nothing before the work is done. At ~9.9 s against `max_execution_time=10` the query is one Code 159 away from a 502 on every poll, and `/pulse` is polled on a ~4 s interval (`:32-38`).

**A bounded version needs the per-token aggregate to stop being computed per request.** Three levers, in order of leverage:

- **Serve `agg` from a rollup.** `pulse_evm.trader_daily` (0062) is `ORDER BY (chain, token, trader, day)` and already holds `buy_quote_raw/sell_quote_raw/buys/sells/first_trade/last_trade`. Rolling it to `(chain, token, day)` gives trades/buys/sells/volume for the board as a key-range read of a few thousand rows. It cannot give `uniqExact(trader)` (needs a `uniqState`) or `last_price_quote` (needs an `argMaxState` on `(block_number, log_index)`) — so the honest fix is a **new `token_board_5m` AggregatingMergeTree `ORDER BY (chain, token, bucket)`** carrying `uniqState(trader)`, `argMaxState(price, ord)`, and the sums, fed by an MV off `trades`. Board reads then touch O(tokens × buckets-in-window), not O(trades).
- **Candidate-set first.** Rank tokens from `tokens` alone (cheap: `tuple()` partition, `(chain, token)` key, 96k rows) to ~3×limit per stage, then aggregate **only those tokens** — turning a 7M-row window scan into ~900 primary-key seeks on `(chain, token, …)`. This is pure SQL restructuring, no new storage.
- **Drop `uniqExact` to `uniq`** (HyperLogLog) on the board specifically. It is a display count, not money.

Also note: the *token* tape (`read.rs:706-735`) and `trader_agg_trades_sql` (`:543-565`) use the **unwindowed** CTE and rely on predicate pushdown of `WHERE token = ?` through `FROM trades FINAL` into the primary key. *(Inference: correct on 24.8/25.3 for this shape, but it is an optimiser property the code never asserts — a plan regression turns a point read into a lifetime scan with nothing failing.)* `candles`' fallback (`candles.rs:259-313`) and `ladder_sql` (`:220-250`) are both `(chain, token, ts/block_time)`-bounded and safe.

`dev_tokens` (`read.rs:995-1046`) deliberately dedups `tokens` chain-wide **before** filtering on deployer, and runs a second full pass for the count — the header calls this "a few hundred thousand rows and bounded", which is true at 96k tokens and will not stay true.

### 3.3 st-api and st-ai

`crates/st-api/src/wallet_scan.rs` contains **no ClickHouse SQL** (Redis + DexScreener + Jupiter only). `crates/st-ai` has **no ClickHouse client at all** (ADR-0005) — it reaches ClickHouse only by relaying **model-authored SQL** to `POST /internal/ai/market/query`, which `routes/internal_ai.rs:3951` forwards **without inspecting it**; the `st_ai_ro` role and the `st_ai_sql` profile (`max_rows_to_read` 40M in prod, `k8s/frankfurt/data/clickhouse.yaml:576`) are the entire boundary. That is the single largest unbounded read surface in the system.

`consistency_parity.rs:337-348` is the best-bounded `pulse.trades` query in the repo — `mint IN` (bloom) + `signature IN` + a half-open `block_time` range, with a regression test pinning the bounds. It is also the **only** place st-api writes `pulse.*`, and only to `pulse.ingest_breaks` (`:446-456`, pinned by `should_only_ever_write_to_the_break_ledger`).

Flagged in st-api: `wallet_ledger/ch.rs:612-621` reads `wt.fills WHERE wallet = ?` with **no slot bound** on a table with **no TTL**, and `ORDER BY slot DESC` — the reverse of the sort key, i.e. the whole wallet history must be read before the first row can be returned. `clickhouse_trades.rs:265-272` (`pulse.creates`, no `block_time`) is the highest-volume CH query in st-api, on 8 call sites across `/portfolio/*`, `/trades` and `/trackers/*`. `internal_ai.rs:1965-1988` sorts the entire post-`GROUP BY trader` set by a computed PnL expression with **no `max_bytes_before_external_sort`**. **No st-api query anywhere uses `FINAL`** — every dedup is `argMax` / `LIMIT 1 BY … ORDER BY ver DESC`.

---

## 4. Isolation model

**Why EVM has its own ClickHouse.** Migration `0051:36-48` gives four reasons, and `k8s/testing/evm/evm-lane.yaml:11-15` repeats the operational one:

1. **`parts_to_throw_insert` is a per-table MAX across partitions.** In a shared table one jammed EVM backfill partition throws **Solana money-path inserts**. This is not hypothetical — it is the Jul 23–26 2026 mechanism (`clickhouse-workstream-context.md:44-46`).
2. **Per-day `DROP PARTITION` is the house repair primitive**, and becomes cross-chain destructive in a shared table.
3. **The numeraire lives in per-database MV bodies** instead of conditional soup — and never in a `dictGet` on the ingest path, where an unloaded dictionary could fail a money-path insert.
4. **Node saturation.** "A second chain cannot land on the saturated 4CPU/24GiB pod anyway; a separate database moves cleanly to its own node." The lane header adds: *"the Solana ClickHouse is the single hottest pod in the tenant … the lane can be sized, restarted and wiped without touching the Solana charts."*

The open question 0051 flags rather than decides (`:80-90`): `PARTITION BY toYYYYMMDD(block_time)` is chain-blind, so argument (2) **reappears one level down** — a per-day DROP of one ethereum day also destroys that day's base and bsc rows.

**Prod topology — confirmed single node, no replication.** `k8s/frankfurt/data/clickhouse.yaml:1359` `replicas: 1`; no `<zookeeper>`, no `<keeper>`, no `<remote_servers>`, no `<macros>`, and **zero `Replicated*` engines anywhere in `migrations/clickhouse/`** (grep returns nothing). Image pinned `clickhouse/clickhouse-server:24.8.14.39` (`:1397`). `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`, `terminationGracePeriodSeconds: 300`, `max_suspicious_broken_parts: 2000`. Resources are **cpu 2→4 / memory 24Gi**, `max_server_memory_usage=20e9`, `mark_cache_size=2GiB` (`:16-17`, `:1455-1459`). **The docs are stale here** — `clickhouse-production-readiness.md:14` still says 6.5Gi / 2 CPU / 5.5e9, which predates the 2026-08-20 chpoole4 migration.

**Backup sidecar — present in the manifest, status contradicted in the docs.** `altinity/clickhouse-backup:2.8.0`, `args: ["server","--watch"]`, at `k8s/frankfurt/data/clickhouse.yaml:1565-1566` (confirmed at the line you named). `WATCH_INTERVAL=1h`, `FULL_INTERVAL=24h`, `BACKUPS_TO_KEEP_LOCAL=1`, `BACKUPS_TO_KEEP_REMOTE=180` (~7.5 days), `UPLOAD_MAX_BYTES_PER_SECOND=20 MiB/s`, `AZBLOB_PATH=backup` + `AZBLOB_OBJECT_DISK_PATH=object_disks` (required, or clickhouse-backup refuses to run at all against object disks). `WATCH_IS_MAIN_PROCESS` is left false on purpose so a failed backup cannot crashloop the sidecar and take prod ClickHouse out of the Service endpoints.

**Do the docs say it is applied and working? No, and they contradict each other.** `clickhouse-backup-restore.md:3-5` says "ships with the sidecar … (this PR)". `clickhouse-runbook.md:267-268` — written later — says *"backups (#951) are **not live yet**"*. `clickhouse-workstream-context.md:18` says "no backups". `clickhouse-tiering.md:681-684` asserts they exist. The **drill log is empty**: `clickhouse-backup-restore.md:317` reads `| (first drill pending) | | | | | |`. The readiness scorecard marks *Offsite backups* and *Restore drilled, RTO measured* as **FAIL** today (`clickhouse-production-readiness.md:224-226`). Remote retention is quoted as 180 in one doc and 28 in another.

**Tiering.** Policy `hot_cold`: volume `default` (local Premium SSD, now 512 GiB P20) and volume `cold` → `blob_cached` (a `cache` disk over an `azure_blob_storage` disk, account `trenchchcold`, container `ch-cold`). Cache: `max_size 45Gi`, `cache_on_write_operations=1`, `cache_policy=SLRU` with `slru_size_ratio=0.7` (~31.5Gi protected / 13.5Gi probation) so a one-pass scan can churn probation but never evict the protected hot set, `max_elements=1000000`, `load_metadata_threads=8`, `enable_filesystem_query_cache_limit=0` (disabled 2026-08-20 — on 24.8.14.39 it throws Code 49 on a cold cache and broke all cold-part reads). Cold volume carries `perform_ttl_move_on_insert=false` (a **volume** parameter — in `merge_tree` it is silently ignored) and `prefer_not_to_merge=true`. `move_factor 0.10`, and `keep_free_space_bytes` is deliberately **not** set, because on 24.8 a reserve moves the eviction trigger *earlier*, not later.

---

## 5. Data-volume facts in the docs

- `pulse.trades`: **577.9M rows / 93.07 GiB in 4,298 active parts across 403 daily partitions**, of which 4,220 (90.73 GiB) on blob and **3,922 holding under 1,000 rows each, totalling 38.78 MiB** — 92.5% of parts carrying 0.04% of the bytes (`clickhouse-tiering.md:322-325`). Later: **147 GiB, ~94% on cold** (`clickhouse-projection-runbook.md:84-85`); 172 GiB compressed whole-table (`0040:6-7`).
- **Growth ~3.2 GiB/day** hot-set (`clickhouse-tiering.md:119`). Jun 88M → Jul 300M rows (`:770-771`).
- **Column shares:** `signature` 75.08 GiB = **50.9%**, `trader` 28.64 GiB = 19.4%, `mint` 6.07 GiB = 4.1%, `slot` 138.67 MiB = 0.1% (`0036:75-82`). This is why `p_mint_slot` is narrow: `SELECT *` would cost ~147 GiB.
- **Read cost:** `pulse.trades` served **4.05 TiB across 9,250 queries and 23,890 s of query time in a 3-hour window** — 2.2× wall clock on 2 cores; three `WHERE mint = ?` shapes are 88% of it (`clickhouse-tiering.md:531-540`). Later: **5.98 TiB = 93% of all server reads** (`clickhouse-projection-runbook.md:13-16`).
- Cold set ~53–55 GiB; 45Gi cache keeps ~85% resident, <0.4% fallthrough, ~$0.22/day vs the $250–680/mo the operation-dominated cold tier cost before Phase 1 (`clickhouse-tiering.md:130-131`, `:697-700`, `:786-794`).
- Query-log percentiles over 157,702 successful queries / 7 days: `read_rows` p95 6.16M, p99 30.9M, max 538M; `read_bytes` p95 326 MiB, p99 1.35 GiB (`:1607-1611`).
- `candles_1s` 174.6M rows / 31 days; `candles_1m` 15.3M rows / 22 days (`candles-1m-repair-runbook.md:13-17`).
- `creates` 420.41 MiB / 1.9M rows, `graduations` 20.67 MiB (`0028:52`, `:162`).

`docs/architecture/pulse-evm-schema.md` carries **no** EVM volume numbers — it is explicitly "DESIGN ONLY" (`:3-6`). The ft-1 figures you supplied are the only EVM volume data.

---

## 6. Chain-agnosticism

**Solana tables with a `chain` column:** `pulse.token_card` — and it is the **sort-key prefix**, `ORDER BY (chain, mint)` with `DEFAULT 'solana'`, under Ruling R11: *"every new table carries the chain column … the serving plane is (chain, address) from the first row and an EVM chain needs no migration to join it"* (`0047:107-110`, `:195`). Plus the whole `wt.*` database after 0050, which re-keyed all 13 tables on `(address, chain)` **while they were still empty** — because Ethereum/Base/BSC share one address space and in ClickHouse the sort key *is* the identity: on an AggregatingMergeTree two chains' amounts would be **summed into one row**, and a partial-aggregate fold has no retraction (`0050:29-45`). Every `pulse_evm` table leads its `ORDER BY` with `chain`, so a second EVM chain shares the database with no migration.

Nothing else in `pulse.*` has a chain column — `trades`, `creates`, `graduations`, `transfers`, `candles_*`, all rollups are Solana-implicit.

**Common vs divergent, for a unified event/trade schema:**

| Concept | `pulse.trades` | `pulse_evm.trades` |
|---|---|---|
| chain | *(absent)* | `chain LowCardinality`, sort prefix, CHECK ≠ '' |
| ordinal | `slot UInt64` | `block_number UInt64` (+ `idx_block` minmax) |
| tx id | `signature String` (base58, 50.9% of bytes) | `tx_hash String` (0x, lowercased at writer) |
| intra-tx | `event_index Int32` | `log_index UInt32` |
| time | `block_time DateTime64(3)` DoubleDelta+ZSTD | identical |
| asset | `mint String` | `token String` |
| actor | `trader`, `creator` | `trader`, `pool` |
| side | `side LowCardinality` | identical |
| base amount | `token_amount_raw UInt64` | `token_amount_raw **UInt128**` |
| quote amount | `sol_amount_lamports UInt64` (SOL implicit) | `quote_amount_raw UInt128` + **`quote_token`** + `quote_decimals`/`_known` |
| decimals | `token_decimals UInt8` with a **0-means-6 fallback** | `token_decimals` + **`decimals_known`, no fallback constant** |
| USD | *(none on the row; one Pyth SOL feed at read)* | `value_usd_e6`, `quote_usd_e6`, **`quote_usd_source`** |
| fees | 3 columns (`fee`, `creator_fee`, `buyback_fee`) | `fee_raw` + `fee_known` |
| reserves | 4 virtual/real reserve columns | *(none — price from the swap legs)* |
| venue | `DEFAULT 'pump.fun'` — the named trap | **no DEFAULT + CHECK ≠ ''** |
| version | `block_time` | **`ver` composite + `writer_epoch` + `is_deleted`** |
| retraction | none | tombstone, `argMax`/`FINAL` + `is_deleted = 0` |

Candles are structurally identical (`AggregatingMergeTree`, argMin/argMax states, Simple sums) and differ only in key (`(mint, ts)` vs `(chain, token, ts)`) and numeraire column name (`vol_sol` vs `vol_quote`). Holders diverge hardest: Solana has `holder_state (mint, owner)` + `holder_book_meta (mint)` + a 2-hour `holder_book`; EVM has `holders (chain, token, holder)` + `token_holders (chain, token)` with an explicit `ledger_complete` / `incomplete_reason` verdict pair the Solana side lacks. Token dimension: `token_card (chain, mint)` vs `tokens (chain, token)` — largely alignable, but EVM carries `curve`, `graduation_threshold`, `position_id`, `quote_token`, `curve_price_*` that have no Solana analogue.

**The five EVM inventions a unified schema should adopt wholesale:** chain-first key; `*_known` companions with no fallback constant; UInt128 raw amounts; `quote_token`+`quote_decimals` carried *on the row* rather than looked up (no `dictGet` on the ingest path); CHECK constraints instead of DEFAULTs.

---

## 7. Retention

**Kept forever (never deleted):** `pulse.trades` and `transfers` (60d **move**, no DELETE since 0006), `wallet_transfers` (90d move on `ingest_time` since 0044), `creates`, `graduations`, `wallet_links` (no rule at all — gated out of 0021 because their TTL columns are **event-time**, and an event-time MOVE TTL on a backfilled table mints born-expired parts on a never-merging volume), `cohorts`/`coverage`/`exports` (365d move — permanent records that "must NEVER gain a DELETE TTL"), `holder_snapshots` (180d move), `token_card`, `mint_daily`, `mint_price_summary`, `pools`, `holder_state`, `watermark`, and **every `pulse_evm` table except the three derived ones**.

**Deleted:** `candles_1s`, `candles_1m`, `trade_rollup_5m` at 30d; `trader_pnl_daily` at 90d; `trades_unpriced` at 30d; `slot_expected` at 90d; `venue_reconciler_price_events` at 90d; `holder_book` at **2 hours**. EVM: `candles_1s`/`candles_1m` 30d, `trader_daily` 90d. Every one is rebuildable from a source that outlives it — except `candles_1s` at 30d against trades at 60d, which the audit flags as a coupled pair (`clickhouse-tiering.md:889-893`).

The **owner ruling** (2026-07-31, `0021:6-11`): *"I don't think you should delete it, start putting them to cold storage because that is cheap."* A unit test, `cold_retention_ddl_moves_to_cold_and_never_deletes`, pins that 0021 contains no DELETE clause.

`CH_COLD_RETENTION` is **off in prod**; only `CH_COLD_COMPACT=1` is pinned.

---

## 8. Known problems documented in the repo

- **The parts bomb / born-expired rows.** `clickhouse-tiering.md:974-984` and `clickhouse-production-readiness.md:21-35`. A part whose TTL-move rule is already expired at INSERT is written straight to the cold volume where `prefer_not_to_merge` means it never merges; the partition ratchets to `parts_to_throw_insert = 3000` and **every** insert into the table throws Code 252. Partition `20260623` hit exactly 3000 and ingest was down **34 hours**; nobody was paged. Four legs, removing any one prevents it. Fixed by `perform_ttl_move_on_insert=false` + the #948 old-partition lane. The runbook adds the writer people miss: chain catch-up (`CATCHUP_ENABLED`) defaults **ON** (`clickhouse-runbook.md:91-120`).
- **MV double-fold on replay (#1617).** Walk/heal replays are harmless in the raw ReplacingMergeTree but **every additive MV counted them again, permanently**: `20260811` went from a clean re-seed to **102.16%** in 2.5 hours of ordinary traffic, which held the `mint_daily` read gate shut. Fixed by probing `pulse.trades` for the batch's distinct slots at SEAL time and dropping pre-existing keys (`docs/architecture/st-indexerd.md:3238-3250`). This is the reason `trades_unpriced` is forbidden an MV forever, enforced by a CI grep (`0046:23-44`).
- **`candles_1m` repair.** `docs/architecture/candles-1m-repair-runbook.md` — the target is missing `20260715` and `20260717`–`20260724` and is partial elsewhere (`20260725`: source 12.7M vs target 8.09M). `TERMINAL_CANDLE_1M_READ` must stay off. Requires DROP PARTITION + re-INSERT under a **fenced writer**, never the DROP alone (`:210-212`).
- **Full-disk deadlock.** `clickhouse-runbook.md:188-211` — at 100% you cannot `DROP PARTITION` to recover, and `move_factor` starts evicting the **freshest** parts to blob, which is the Jul 13 chain. `system.text_log` reached ~44 GiB and filled the SSD.
- **`metric_log` merge kill on the EVM CH.** `k8s/testing/evm/evm-lane.yaml:54-72` — measured on ft-1 2026-09-10: the 1,212-column `metric_log` merge failed Code 241 **8,646 times in three hours**, about once a second, each attempt driving the memory tracker to the 5.59 GiB cap while the process held under 2 GiB, and the overcommit tracker killed **603 `pulse_evm` inserts in 40 minutes** (tokens 267, holders 263, trades 73). Fixed with `<metric_log remove="1"/>` plus a `DROP TABLE system.metric_log SYNC` in `migrate.sh:248-252`.
- **Projection Code 344 trap.** `ADD PROJECTION` on a ReplacingMergeTree fails unless `deduplicate_merge_projection_mode` is changed from `throw`; use `'rebuild'`, never `'drop'` — `'drop'` silently discards the projection on merge and queries go back to full scans with nothing failing to say so (`clickhouse-projection-runbook.md:57-66`).
- **Silent-no-op TTLs.** `CREATE TABLE IF NOT EXISTS` cannot alter an existing table: prod `candles_1s` held **5 months** against a 30d TTL (`0016:3-7`).
- **Never `async_insert`, never unscoped `OPTIMIZE … FINAL`, never `SYSTEM STOP MERGES`, never codec `MODIFY COLUMN` on a tiered table, never remove the startupProbe** (`clickhouse-runbook.md:37-84`).
- **Doc contradictions worth resolving before the review lands:** backup live vs not (three docs disagree); 180 vs 28 remote backups; 30d vs 60d trades hot window; and the **6.5Gi/2CPU figures are stale** — the manifest says 24Gi/4CPU.

---

## 9. Write and read paths

```mermaid
flowchart TB
 subgraph SOL["SOLANA LANE — prod, 1 node, 24Gi/4CPU, no replication"]
  LS[Helius LaserStream] --> IDX["st-indexerd (leader)"]
  IDX -->|"mpsc 100k, try_send=drop"| W["CH writer task<br/>5000 rows / 1000 ms<br/>RowBinary, dedup token<br/>3 retries 1/4/16s"]
  W --> T[("pulse.trades<br/>RMT(block_time)<br/>ORDER BY slot,sig,evt<br/>60d TO VOLUME cold")]
  W --> OT[("creates / graduations<br/>transfers / token_card<br/>trades_unpriced / …")]
  T -->|MV| C1[("candles_1s 30d")] -->|MV| C1M[("candles_1m 30d")]
  C1 -->|MV| MPS[("mint_price_summary")]
  T -->|MV| TR5[("trade_rollup_5m 30d")]
  T -->|MV| TPD[("trader_pnl_daily 90d")]
  T -->|MV| MD[("mint_daily")]
  T -.->|"60d TTL TO VOLUME"| BLOB[("Azure Blob ch-cold<br/>blob_cached 45Gi SLRU<br/>prefer_not_to_merge")]
  IDX -->|"terminal HTTP"| RD1["candles / tape / top-traders<br/>holders / search / dev-tokens"]
  RD1 --> T & C1 & C1M & OT
  API["st-api"] -->|"creates identity, parity probe"| OT
  API -->|"wt.fills, wallet_coverage"| WT[("wt.* — empty in prod")]
  AI["st-ai (python)"] -->|"model SQL, uninspected"| API
  BK["clickhouse-backup 2.8.0 sidecar<br/>1h incr / 24h full → ch-backups"] -.-> T
 end
 subgraph EVM["EVM LANE — own ClickHouse, ft-1 node, 6Gi cap"]
  RPC["getLogs walk + WSS"] --> EI["evm-indexer"]
  EI -->|"per-scan flush<br/>FlushToken gates watermark<br/>ver=epoch<<40|seq"| ET[("pulse_evm.trades<br/>RMT(ver), is_deleted<br/>ORDER BY chain,token,bn,tx,log<br/>NO TTL")]
  EI --> ETK[("tokens / holders<br/>token_holders / quote_assets<br/>image_mirror / watermark")]
  ET -->|"MV, is_deleted=0<br/>+ both _known=1"| EC1[("candles_1s 30d")] -->|MV| EC1M[("candles_1m 30d")]
  ET -->|MV| ETD[("trader_daily 90d")]
  EAPI["evm-api"] -->|"/pulse — 7d window<br/>FINAL + GROUP BY token<br/>ALL tokens, ~7.1M rows, 9.9s<br/>vs max_execution_time=10"| ET
  EAPI -->|"/board, /tokens/:t"| ET & ETK
  EAPI -->|"/candles — ladder if 0064 marker"| EC1 & EC1M
  EAPI -->|"fallback past 28d floor"| ET
  EAPI -->|"/top-traders — rollup if age≤88d"| ETD
  EAPI -->|"/holders, /dev-tokens, /status"| ETK
 end
 style T fill:#3b2f2f,color:#fff
 style ET fill:#2f3b3b,color:#fff
 style BLOB fill:#2f2f3b,color:#fff
```

---

**Three things I would put at the top of the review's action list.** (1) `/robinhood/pulse` is not fixable by tuning — it computes a chain-wide per-token aggregate per request and needs a `(chain, token, bucket)` rollup or a candidate-set-first restructure. (2) The backup sidecar is in the manifest but no document claims it is verified and the drill log is empty — prod has one node, one PVC, no replica, and an unproven restore. (3) `pulse.trades` still has the slot-first key; every mint-keyed read on it is a bloom-filtered scan, that is 93% of all server read bytes, and the fix (0049 / `trades_v2`) has a written runbook and no migration file.

---

The third research agent returned after I'd written up §3.1 from my own partial reads. Its inventory is more complete and **corrects two things I said**. Addendum below; everything in §1, §2, §4–§9 stands.

## Correction 1 — FINAL is used in more places than I said

I wrote that `search_ch.rs:1824` is "the only FINAL on a serving path in st-indexer." Wrong. There are four:

| Site | SQL | Guarded? |
|---|---|---|
| `terminal/traders.rs:1107` | `SELECT wallet, funder FROM pulse.wallet_links **FINAL** WHERE wallet IN (…) AND funder != ''` — the Top Traders "Funding" column | **No SETTINGS clause at all** |
| `search_ch.rs:1824` | `FROM pulse.token_card **FINAL** WHERE chain='solana' AND mint = ? LIMIT 1` | yes |
| `terminal/traders.rs:255` | `pulse.trader_pnl_backfill_ledger **FINAL**` (gate probe) | no |
| `terminal/resync.rs:871` | `FROM pulse.ingest_breaks **FINAL**` (background lane) | yes |

`completeness.rs:95-105` records the reasoning that made FINAL the exception rather than the rule: measured **32–45 ms with FINAL vs 9–10 ms** with `ORDER BY updated_at DESC LIMIT 1` on `pulse.coverage`.

## Correction 2 — the candle MV is effectively off unless a second env var is set

`TERMINAL_CANDLE_MV=1` (default ON) is **not sufficient**. `candles.rs:586-608` requires `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` to be set to a positive past UTC-midnight ≤ the effective `from`. **With that boundary unset, every candle request falls through to the query-time `pulse.trades` aggregation**, behind a 2-permit semaphore (`CANDLE_RAW_CONCURRENCY = 2`, `CANDLE_RAW_WAIT = 2500 ms`, `:817`/`:828`). That is the mechanism `terminal.md:103-108` describes as avoiding "silently joining stale and current price or token-volume states in one chart" after a forward-only MV definition change — but the operational consequence is that the 0009/0015 ladder can be fully built and still serve nothing.

Compounding it: **`TERMINAL_CANDLE_1M_READ` defaults OFF** (`candles.rs:465`), so every resolution including 1d rolls up from `candles_1s` — a 30-day-TTL table with a 28-day served floor (`DEFAULT_MV_FLOOR_DAYS = 28`, `:472`, per-rung overrides `_1S`/`_1M` composed by `max()` with the legacy var at `:507`).

## New material for §3.1 — read paths I under-covered

**Router:** `http_server.rs:5059-5099`. `/terminal/{mint}/{candles,trades,marks,holders,top-traders,dev-tokens,status,open,snapshot}`, `POST …/marks/wallets`, `/search`, `/pulse/token/{mint}`. `/snapshot` is RAM-only, no ClickHouse.

**Windows and caps I didn't have:**
- trade tape: `TERMINAL_TRADES_WINDOW_HOURS` default **72** (clamp 1–720), `LIMIT` 50/200 max
- trader aggregate: `TERMINAL_TRADER_AGG_WINDOW_DAYS` default **7** (clamp 1–90), `TERMINAL_TRADER_AGG_MAX_SECS` 8 s
- marks: `TERMINAL_MARKS_WINDOW_HOURS` default **672 (28d)**, `MARKS_INLIST_MAX` 5000 interpolated cohort wallets, 32 MiB result cache
- search metrics: `SEARCH_METRICS_WINDOW_DAYS = 30`, hardcoded to match the blob-tier boundary (`search_ch.rs:826`)
- candle guard: `max_rows_to_read = 20M`, `max_bytes_to_read = 1 GiB`, `max_result_rows = 2000`, both overflow modes `'throw'`, `max_execution_time = 5`

**Marks** (`terminal/marks.rs`) is a whole read family I compressed into one table row: a shared mint+time-bounded inner scan over `pulse.trades` (`:890`) feeding a counts projection (`:930`) and a `LIMIT {k} BY bucket_ts, kind` tops projection (`:960`), plus four lifecycle point reads — `graduations` (`:1697`), `dex_orders` (`:1727`), **`fee_claims` keyed on `claimer`, not `mint`** (`:1771`), and `creates` (`:1798`). All four are time-unbounded.

**Holders** (`http_server.rs:3767`) serves from RAM and only hits ClickHouse when the book is incomplete: `holder_book.rs:515` runs `WHERE mint = ? AND snap_ts = (SELECT max(snap_ts) FROM pulse.holder_book WHERE mint = ?)` — a **correlated subquery that re-scans the same mint**, with **no SETTINGS guard**. It also borrows the trader aggregate (§3a) for enrichment, 20 s cached and single-flighted per mint.

**Three interactive statements carry no guard at all:** `traders.rs:1107`, `holder_book.rs:515`, `traders.rs:249`.

## The finding that belongs on the action list

I flagged `traders.rs:438` as the heaviest terminal query. It is worse than that: `build_trader_agg_sql` at **`traders.rs:407`** is the same projection with **no recency clause** — a **full-lifetime unbounded scan of `pulse.trades` for one mint**, spawned as a phase-2 background convergence after every serve (`:921`). The 7-day bound applies only to the phase-1 serving arm. And neither arm has a result-row cap: the row count is the mint's distinct-trader count.

The rollup that exists to replace both (`pulse.trader_pnl_daily`, 0019) is **unreachable**: `rollup_read_enabled()` ANDs `TRADER_PNL_ROLLUP_READ` with `has_token_decimal_provenance`, which is **hardcoded `false`** at `traders.rs:163` — because 0019 stores raw token sums without decimal provenance and its fixed `/1e6` projection would overstate a 9-decimal token by 1000× (`terminal.md:151-156`). So the two most expensive reads on the Solana terminal have a purpose-built rollup sitting beside them that cannot be switched on until the rollup carries decimals.

Also confirmed: **`CH_MINT_DAILY_READ` and `CH_WINDOW_MV` both default OFF**, and no terminal HTTP route reads `mint_daily` or `trade_rollup_5m` at all — those are backfill/cohort paths only. Three of the six Solana MV ladders are therefore built and unread on the serving path.

(Note: the worktree is no longer my working directory, so these citations are from the completed reads rather than re-verified just now.)
