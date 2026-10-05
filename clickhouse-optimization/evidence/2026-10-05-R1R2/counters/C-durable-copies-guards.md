# C: durable copies of token counter state, and the write-side guards against double counting

Date: 2026-10-05. Read-only code fact-finding, deployed commit `af9b3b44b` of `solana-terminal`.
No production access was used. Nothing here is a measured production number unless it is quoted
from a code comment (and then it is marked "code comment").

Sources
- Rust: export at `…/scratchpad/st-af9b3b44b/crates/...` (line numbers = deployed commit). Paths below
  are relative to the repo root (`crates/st-indexer/src/...`, `crates/st-common/src/metrics.rs`).
- SQL migrations are NOT in the export. They were read with `git show af9b3b44b:migrations/clickhouse/<file>`
  from `/home/anand/TrenchersAI/solana-terminal` (same commit, read-only). Cited as `migrations/clickhouse/<file>:LINE`.
- Prod env: `k8s/frankfurt/apps/st-indexerd.yaml` in the export.

Legend: **[V]** verified in code at the cited line. **[I]** inferred (my reading, not stated by one line).
**[NF]** not found (with what was grepped).

Prod env confirmed in the manifest [V]: `CH_WRITER_MAX_BATCH_AGE_MS` (:556), `CH_LIVE_LANE_DEDUP=1` (:568-569),
`CH_MINT_DAILY_WRITE_FOLD` (:575), `CH_ZERO_AUTHORITATIVE=0` (:591-592), `CH_TRADES_MINT_ORDERED=0` (:598-599),
`CH_OLD_LANE_DEDUP` (:657), `CH_SHADOW_SAMPLE_PERMILLE=10`, `CH_SHADOW_MAX_PER_DAY=200`,
`CH_SHADOW_VERIFY_POST_WRITE=1` (:681-686), `CH_TRADES_RETENTION_FLOOR_DAYS=0` (:705-706),
`CH_ROLLUP_ERROR_NO_RAW=0` (:710-711), `CH_MINT_DAILY_REPAIR_PER_HOUR=60` (:720-721), `CH_MINT_DAILY_BACKFILL` (:761),
`CH_MINT_DAILY_MV` (:841), `CH_MINT_DAILY_CUTOVER=2026-08-07` (:843-844), `CH_MINT_DAILY_READ` (:958),
`ST_RESUME_FROM_SLOT=0` (:315-316), `ST_RESUME_FROM_FRONTIER=1` (:327-328).

---------------------------------------------------------------------------------------------------

## C1. Redis card snapshot (`persistence/snapshot.rs`)

### Key layout [V]
- `registry:snapshot`: ONE Redis hash, field = mint, value = gzipped JSON of `TokenStateSnapshot`
  (`snapshot.rs:69`, module doc `:3-5`, gzip `:245-262`, encode `:286`).
- `registry:meta`: hash with `last_snapshot_slot` and `last_snapshot_at` (`:78-81`).
- `registry:ledger`: hash, field = mint, holder-ledger books (cohorts, not counters) (`:75`).
- `registry:closed_mints`: set of terminal tombstones, loaded before restore (`:820-826`).
- TTL: none. No `EXPIRE` anywhere in the file [NF: `grep -n -i "expire\|ttl" snapshot.rs` returns only comments].
  Deletion is explicit: HDEL-on-evict drain every tick (`:1505-1530`) plus an hourly `HKEYS` orphan sweep (`:1934-1953`).
- Durability caveat stated in code: "The snapshot is a rebuildable cache (AOF off in `k8s/*/redis.yaml`)" (`:252-253`),
  and `token_card.rs:6-8` calls it "a boot cache and explicitly not durability".

### Cadence, and which cards [V]
- Tick = 1 s, not env-tunable (`DEFAULT_INTERVAL`, `:84`).
- Each tick writes only DIRTY cards: `registry.snapshot_iter_since(since)` = cards whose
  `last_updated >= since` (`snapshot.rs:1848-1852`, `registry/mod.rs:30912-30918`).
- Every `SNAPSHOT_REWRITE_EVERY_TICKS` (default 3600, about 1 h) a FULL pass rewrites every card
  (`snapshot_iter()`, default mode `Full`) and sweeps orphans (`:98-119`, `:203`, `:1848-1850`).
- Writes are chunked (2000 fields per HSET, 10 ms pacing), NON-atomic, leader-fenced (`:129`, `:136`, `:1871-1903`).
  So the hash is always "mixed-age fields" (`:1870`): there is no single consistent cut.

### Which counter fields are serialized [V] (`TokenStateSnapshot`, `:2082-2616`; writer `:2650-2708`)
| card field | wire name | line |
|---|---|---|
| `counted.buys / sells / tx` (the NET "counted" tally) | `buy_count` / `sell_count` / `tx_count` | `:2324-2329`, written `:2688-2690` |
| `counted.vol_lamports` | `counted_volume_lamports` (+ `total_volume_sol` twin) | `:2349`, `:2358-2359`, written `:2691-2692` |
| `buy_count / sell_count / tx_count` (PUBLIC every-fill counters) | `all_fill_buy_count / all_fill_sell_count / all_fill_tx_count` | `:2376-2380`, written `:2695` |
| `total_volume_sol` (display) | `display_volume_sol` | `:2382`, written `:2696` |
| `total_volume_usd` | `total_volume_usd` | `:2385`, `:2699` |
| `total_fees_sol` (venue protocol + creator fees) | `total_fees_sol` | `:2386`, `:2700` |
| `global_fees_paid_sol` | `total_network_fees_sol` (renamed on the wire) | `:2416-2417`, `:2701` |
| `last_signature`, `last_slot`, `last_trade_at` | same | `:2154-2156`, `:2650` |

NOT serialized [V]:
- Windowed counters (5m/1h/6h/24h volumes and buy/sell counts): "Window vitals are NOT snapshotted; they're rebuilt
  from ClickHouse on boot (Step 2.4) and by live trades thereafter" (`:2996-2998`).
- Any seen-signature set. The only per-card position is `last_slot` + `last_signature` [NF: `grep -n -i "seen_sig"`].
- Per-process revisions (`pool_fee_rev`, etc., `:2989-2994`), the price pin (`:2940-2942`).

### Does the snapshot record the position the counters are valid as of? [V]
- Per card: `last_slot: Option<u64>` = "The slot of the last trade this card applied" (`registry/mod.rs:11111-11117`).
  It is a slot, not a (slot, tx, event) position.
- Global: `registry:meta.last_snapshot_slot` = running max over flushed cards of `last_slot.unwrap_or(slot)`,
  monotonic (`snapshot.rs:1855-1859`, written `:1956-1977`).
- There is no per-counter "valid as of" stamp and no content hash; a counter-rebuild (`set_cumulative_counters`)
  deliberately does NOT move `last_slot` (`registry/mod.rs:15724-15726`).

### What a restart restores [V]
1. `hydrate()` reads `last_snapshot_slot` FIRST (a floor), then HSCAN-pages the hash and calls
   `registry.restore(snap.into_state())` per field (`snapshot.rs:806-814`, `:838-840`, `:953-962`).
2. `into_state()` restores the counters verbatim: public counters from `all_fill_*` falling back to the counted ones
   (`:2959-2961`), `counted` tally (`:2969-2976`), volumes and fees (`:2977-2980`), `last_slot` (`:2908`),
   windows = default/empty (`:2998`).
3. `registry.restore` does not mark anything for rebuild and does not bump `last_updated`
   (`registry/mod.rs:31569-31598`). It refuses closed mints (`:31585`).
4. Windows: rebuilt from the last 24 h of ClickHouse trades `slot <= last_snapshot_slot`, only for mints with a card
   (`bin/st-indexerd.rs:6916-6962`).
5. Counter gap: "ClickHouse restart-backfill": `stream_trades_between(after_slot = last_snapshot_slot, ..)` folded
   through `replay_gap_trade` (`bin/st-indexerd.rs:6979-6999`, `:7047-7071`). Two dedup rules:
   - `replay.admit(slot, signature, event_index)` (key set for this replay), `:7060`;
   - `already_on_card`: skip when `slot <= card.last_slot` (`:7062`, definition `:6400-6411`
     `snap.is_some_and(|s| slot <= s)`).
6. After that, `hydrate_durable_card` fills MISSING enrichment from `pulse.token_card` (`bin/st-indexerd.rs:6821`).

[I] Consequences worth testing in production:
- The per-card gate is slot-grained (`slot <= last_slot` means "already on the card"). A card snapshotted after
  applying only SOME of its trades in slot S has `last_slot = S`; the rest of slot S is then skipped by the replay
  (undercount by the same-slot remainder). The reverse (double apply) is prevented by the same rule.
- The replay reads `pulse.trades`, so a trade the card applied in RAM but the ClickHouse writer had not flushed
  (writer batch age 5 s) is on the snapshot but not in ClickHouse: the card can be AHEAD of raw after a crash.
- A counter rebuild that raised `tx_count` without moving `last_slot` means the snapshot's counters and its
  `last_slot` are not one cut.

---------------------------------------------------------------------------------------------------

## C2. `pulse.token_card` (ClickHouse)

### DDL [V] `migrations/clickhouse/0047_token_card.sql:105-203`
```
CREATE TABLE IF NOT EXISTS pulse.token_card ( chain, mint, ver UInt64, name, symbol, uri, creator, launchpad,
  also_on, created_at, create_slot, creation_anchored, decimals, decimals_known, supply_raw UInt128,
  supply_resolved, token_program, image_url, description, twitter, website, telegram, dex_paid, dex_paid_at,
  lp_burned, graduated, graduated_at, identity_src, identity_rank, updated_at MATERIALIZED now(), ... )
ENGINE = ReplacingMergeTree(ver)
PARTITION BY tuple()
ORDER BY (chain, mint)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 1000;
```
Added later: `lp_burned_known` (0099), and 0139 (`migrations/clickhouse/0139_token_card_fee_fields.sql:50-54`):
`global_fees_paid_lamports UInt64 DEFAULT 0, pool_fee_bps Nullable(UInt32), pool_fee_venue, pool_fee_at`.

### Counter columns [V]
- ONLY `global_fees_paid_lamports` (`token_card.rs:747-752`, built at `:941-943`).
- NO tx_count / buys / sells / volume / total_fees_sol column. The record struct (`token_card.rs:696-768`) has none,
  and the module says "the card holds identity, not market data" (`:66-71`, `:595-599`).

### When a row is written [V] (`CardWriteTrigger`, `token_card.rs:601-663`, labels `:664-680`)
`create`, `enrichment`, `supply_resolved`, `dex_paid`, `graduation`, `eviction`, `creator_repair`, `readoption`,
`creator_learned`, `age_anchor`, `mint_facts`. "There is deliberately NO per-trade trigger" (`:66-71`), and no
periodic trigger. Every write is a FULL image built by the single constructor `TokenCardRecord::full_image(&TokenState, ver)`
(`:770-831`). Eviction and creator-repair are ACKED writes through `DemotionQueue` / `run_demotion_writeback`
(`:73-93`, `:1753`); the rest are fire-and-forget (`:612-614`). Flag `TOKEN_CARD_WRITER` default ON (`:95-116`, `:152`).

### Merge semantics [V]
- `ReplacingMergeTree(ver)`: whole row replaced by the highest `ver` (`token_card.rs:17-23`).
- `ver = (durable_epoch << 40) | in-process counter`, never a wall clock (`:32-56`, `:199-214`); the epoch is the
  leadership term and the writer refuses when it cannot vouch for it (`:337-339`, `:377-395`).
- "The card also feeds NO materialized view, so the additive double-fold hazard (#1617) cannot apply to it by
  construction" (`:69-71`).

### Who reads it back, into which fields [V]
- `TokenRegistry::hydrate_durable_card` (`registry/mod.rs:31339`), contract "FILL-ONLY" (`:31290-31297`), with one
  counter rule: "Global Fees Paid is RAISE-ONLY as a number (the max of the card and the row, never lowered)"
  (`:31298-31302`; applied `:31508-31511`: `if durable > sol_to_lamports(state.global_fees_paid_sol) { state.global_fees_paid_sol = durable/1e9 }`).
  "DOES NOT RESURRECT. A mint with no card is skipped" (`:31322-31326`).
  Callers: boot (`bin/st-indexerd.rs:6821`), cold search (`search_ch.rs:2657`), creator repair (`creator_repair.rs:2461`).
- The sticky merge on re-adoption (`token_card_sticky.rs`, described at `token_card.rs:634-639`) restores sticky
  identity fields, not counters.
- So re-adoption after eviction does NOT restore tx/buys/sells/volume from `token_card`. Those come back only through
  the counter rebuild (`trade_backfill::rebuild_counters`, rollup first then raw; it counts re-adopted mints via
  `registry.note_readopted_rebuild_started`, `trade_backfill.rs:4613`) which is RAISE-ONLY on `tx`
  (`registry/mod.rs:15716-15718`, `:15780-15782`).

---------------------------------------------------------------------------------------------------

## C3. `pulse.mint_daily` and the guards against a re-inserted trade being summed twice

### DDL [V] `migrations/clickhouse/0022_mint_daily_rollup.sql:158-190`
```
CREATE TABLE IF NOT EXISTS pulse.mint_daily (
  mint String, day Date,
  min_slot SimpleAggregateFunction(min, UInt64), max_slot SimpleAggregateFunction(max, UInt64),
  first_sig  AggregateFunction(argMin, String, Tuple(UInt64, Int32)),
  first_time AggregateFunction(argMin, DateTime64(3,'UTC'), Tuple(UInt64, Int32)),
  last_sig   AggregateFunction(argMax, String, Tuple(UInt64, Int32)),
  trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64),
  sells  SimpleAggregateFunction(sum, UInt64), vol_lamports SimpleAggregateFunction(sum, UInt64),
  fees_lamports SimpleAggregateFunction(sum, UInt64) )
ENGINE = AggregatingMergeTree
PARTITION BY toYYYYMM(day)
ORDER BY (mint, day)
SETTINGS index_granularity = 8192, non_replicated_deduplication_window = 1000;
```
No USD column. No TTL ("NO DELETE TTL either, and that is a correctness requirement", `:48-54`).

### The live MV [V] `0022:208-245`, same body re-applied by `0027_mint_daily_fee_threshold.sql:78-114` (`ALTER ... MODIFY QUERY`)
```
CREATE MATERIALIZED VIEW IF NOT EXISTS pulse.mint_daily_mv TO pulse.mint_daily AS
SELECT mint, toDate(block_time) AS day, min(slot), max(slot),
       argMinState(signature, (<ord>, event_index)) AS first_sig, argMinState(block_time, ...) AS first_time,
       argMaxState(signature, ...) AS last_sig,
       toUInt64(count()) AS trades, toUInt64(countIf(side = 'buy')) AS buys, toUInt64(countIf(side = 'sell')) AS sells,
       toUInt64(sum(sol_amount_lamports)) AS vol_lamports,
       toUInt64(sum( multiIf(fee_lamports > toUInt64(sol_amount_lamports * if(venue='meteora_damm_v2',0.55,0.10)),
                             toUInt64(sol_amount_lamports*0.0030), fee_lamports)
                   + multiIf(creator_fee_lamports > ..., toUInt64(sol_amount_lamports*0.0030), creator_fee_lamports) )) AS fees_lamports
FROM pulse.trades
WHERE block_time >= toDateTime64('__MINT_DAILY_CUTOVER__', 3, 'UTC')
GROUP BY mint, day;
```
- Columns of `pulse.trades` read: `mint, block_time, slot, signature, event_index, side, sol_amount_lamports,
  fee_lamports, creator_fee_lamports, venue`. `buyback_fee_lamports` is excluded on purpose (`0022:196-205`).
- The ONLY `WHERE` is the cutover on `block_time`. No `is_backfill`, no priced filter, no dedup predicate.
- `day = toDate(block_time)` (UTC event time, not insert time).
- `<ord>` = `if(block_time >= '__CANDLE_ORD_CUTOVER__', slot*2^30 + bitAnd(cityHash64(signature), 2^30-1), slot)` (`0022:216-224`).
- The header states the hazard itself (`0022:138-147`): "An MV sees RAW inserted blocks, never the ReplacingMergeTree
  collapse. A gRPC reconnect-replay that re-inserts the same trade in a NON-identical block passes block dedup and
  double-counts the SUM/COUNT legs ... The MIN/MAX/argMin/argMax legs ... are IDEMPOTENT under replay."

### `CH_MINT_DAILY_CUTOVER` [V]
- Substituted into `__MINT_DAILY_CUTOVER__` at boot, default TOMORROW, "baked in at FIRST creation (IF NOT EXISTS
  never touches an existing view)" (`0022:104-111`). The code reads the boundary BACK from the deployed MV's stored
  DDL, never from this boot's env (`mint_daily_backfill.rs:98-103`, `fetch_baked_cutover` `:926`).
- Ownership split: `block_time >= cutover` is the live MV's, `< cutover` is the backfill's
  ("single-writer-per-time-range split is the load-bearing guarantee", `0022:107-111`).
- Code comment, prod history: cutover 2026-08-07 but the MV was created 2026-08-08 06:10, leaving 20260807 "owned by
  NOBODY" and 20260808 partially folded (`mint_daily.rs:59-77`). Post-cutover days can only be rebuilt when
  explicitly named in `CH_MINT_DAILY_REBUILD_DAYS` and strictly before today (`mint_daily_backfill.rs:640-659`).

### `mint_daily_backfill_mv` and its Null table [V] `mint_daily_backfill.rs:353-396`
```
CREATE TABLE IF NOT EXISTS pulse.mint_daily_backfill_null AS pulse.trades ENGINE = Null
DROP TABLE IF EXISTS pulse.mint_daily_backfill_mv
CREATE MATERIALIZED VIEW pulse.mint_daily_backfill_mv TO pulse.mint_daily AS
  SELECT <same body as the live MV, no cutover WHERE> FROM pulse.mint_daily_backfill_null GROUP BY mint, day
CREATE TABLE IF NOT EXISTS pulse.mint_daily_backfill_ledger (day UInt32, done_at DateTime)
  ENGINE = ReplacingMergeTree(done_at) ORDER BY day
```
- The Null table stores nothing; the MV on it folds each inserted block into `pulse.mint_daily` (`:22-27`).
- Two feeders:
  1. the one-shot day backfill (`CH_MINT_DAILY_BACKFILL=1`; prod = 0): `INSERT INTO pulse.mint_daily_backfill_null
     SELECT ... FROM pulse.trades FINAL WHERE toYYYYMMDD(block_time) = {day}` (`day_insert_sql`, `:434-449`);
     rebuild path = retract ledger, `ALTER TABLE pulse.mint_daily DELETE WHERE day = toDate('{iso}') SETTINGS
     mutations_sync = 1` (`:462-467`), re-insert, re-ledger (`:525-534`);
  2. the write-time fold (next item).
- The staging pair is provisioned at every boot where the MV is on and kept (`:83-96`).

### The ledger of built days [V]
`pulse.mint_daily_backfill_ledger (day, done_at)` `ReplacingMergeTree(done_at) ORDER BY day`
(`mint_daily_backfill.rs:391-394`). Written by `ledger_insert_sql` (`:470-472`) only after the rollup rows are
CHECKED to exist (`:61-64`), retracted before a destructive rebuild (`:493-498`). `done_at` doubles as the fee-model
provenance of a day (`mint_daily.rs` `stale_fee_model_days_sql`, `:1069`).

### `CH_MINT_DAILY_WRITE_FOLD` (`mint_daily_fold.rs`) [V]
- What: after the OLD-PARTITION lane's raw insert of a sealed, probe-filtered chunk is acknowledged, the SAME chunk
  (projection `STAGING_COLUMNS`) is inserted into `pulse.mint_daily_backfill_null`, so the staging MV folds it
  (`mint_daily_fold.rs:24-38`). Only for days strictly before the cutover; "Rows at or after the cutover are never
  folded here: the live MV already did" (`:36-38`).
- Who is the writer when:
  | row's `block_time` | lane | folded into mint_daily by |
  |---|---|---|
  | `>= cutover`, partition < 2 UTC days old | live lane | live MV, at the raw INSERT |
  | `>= cutover`, partition >= 2 UTC days old (`OLD_PARTITION_MIN_AGE_DAYS = 2`, `clickhouse.rs:1234`, `:1677-1679`) | old-partition lane | live MV, at the raw INSERT |
  | `< cutover` | old-partition lane | write-time fold (`CH_MINT_DAILY_WRITE_FOLD`), or nobody (cell goes to the repair ledger) |
- Invariant (`:40-66`): folded only if the insert door decided it novel AND the raw insert was acked; a fail-open
  (unfiltered) chunk is NOT folded and its cells go to the repair ledger (`rollup_repair::note_unfolded_cells`,
  called at `clickhouse.rs:3213` and `:3259`); the fold carries `insert_deduplication_token = fold:<chunk token>`
  with `deduplicate_blocks_in_dependent_materialized_views = 1` (`:56-59`, `fold_token` `:321`, options `:328`);
  skipped while the day backfill runs in-process, or when staging is not provisioned (`:60-66`).
- Auto-ledger: after a fold into an unledgered pre-cutover day under 1,000,000 physical rows, if rollup `sum(trades)`
  equals raw `count()` over `FINAL` the day is ledgered (`:73-84`, `AUTO_LEDGER_MAX_ROWS` `:116`, `auto_ledger_day` `:517`).
- Default ON; `0` restores "pre-cutover novel rows land in raw and nobody folds them" (`:86-95`).

### pulse.trades: engine, key, does it dedupe itself? [V]
`migrations/clickhouse/0001_init.sql:102-106`:
```
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (slot, signature, event_index)
```
(prod runs the pre-0092 layout: `CH_TRADES_MINT_ORDERED=0`, manifest `:598-599`.)
- Yes: a re-inserted row with the same `(slot, signature, event_index)` collapses at merge, and reads dedupe at read
  time with `LIMIT 1 BY signature, event_index` or `FINAL` (`clickhouse.rs:30-35`, `:54-55`). So raw is "eventually
  exact" for a same-key duplicate while every additive MV has already counted it twice (`rollup_repair.rs:7-15`).
- Two exceptions where raw does NOT collapse [V]:
  - a fork re-inclusion (same signature at ANOTHER slot) is a different RMT key; if both copies are stored they are
    two raw rows forever (`clickhouse.rs:16804-16818`). Raw reads that use `LIMIT 1 BY signature, event_index` still
    count it once; `FINAL` (key includes slot) counts it twice.
  - `0001_init.sql:105` carries `TTL ... + INTERVAL 30 DAY DELETE`; the code says prod's table has a MOVE rule
    (`TO VOLUME 'cold'`) instead and that a DELETE TTL tenant (ft-1) loses raw rows the rollup already counted
    (`clickhouse.rs:1306-1336`). Prod TTL should be confirmed from `system.tables.engine_full`.

### (a) Insert deduplication tokens [V]
- Token derivation: `trade_batch_token_of(rows)` = `canonical_batch_token("tb2", rows, TradeRow::update_batch_identity)`
  (`clickhouse.rs:7632-7634`): SHA-256 over a domain string, the family, the row COUNT, then every persisted field of
  every row IN ORDER, each length-prefixed (`:7604-7626`); rendered `"{family}:{sha256 hex}:{rows}"`. It is a CONTENT
  hash of the exact ordered batch, not a batch id. `writer_epoch` is one of the hashed fields, so "a block rebuilt
  under another leadership term intentionally gets a new identity. This is not cross-leader semantic deduplication"
  (`:7570-7574`).
- Options on every retryable trade/transfer INSERT (`trade_insert_options`, `:7665-7680`):
  `insert_deduplication_token=<token>`, `deduplicate_blocks_in_dependent_materialized_views=1`,
  `query_id=st-indexer:<table>:<token>`, `log_comment=<producer lane mix>`.
- Window: `non_replicated_deduplication_window` = `CH_TRADES_DEDUP_WINDOW` (default 1000 blocks, clamp 0..=10000,
  `:7774-7782`), boot `ALTER TABLE pulse.<t> MODIFY SETTING` (`:7791-7795`, applied `:12462-12489`) on `trades`,
  `transfers`, and each enabled MV target incl. `mint_daily`, `candles_1s`, `candles_1m`, `trade_rollup_5m`,
  `trader_pnl_daily`, `trades_recent` (`dedup_window_tables`, `:7811-7845`). `mint_daily` also sets it at CREATE (`0022:190`).
- Per lane: live lane = one token per flushed batch; old-partition lane = one token per SEALED chunk, frozen so a
  retry is byte-identical (`:4267-4270`); the write-time fold = `fold:<chunk token>`; a rollup repair's re-insert =
  `rollup-repair:{mint}:{day}:{nonce}:{run}` (`rollup_repair.rs:1857`).
- What IS deduped: an exact retry of the same batch after an ambiguous failure (retry policy 3 retries at 1s/4s/16s,
  `:1135-1176`), including the dependent MV folds.
- What is NOT deduped:
  - a DIFFERENT batch containing the same row ("a replay that seals different chunk boundaries than the original
    writer (which every replay does) hashes differently and inserts", `:2606-2612`; also `:2310-2317`, `:17101-17106`);
  - an exact retry after the window rolled: "the window is roughly 17 minutes of wall clock ... by the second retry
    the entry is long evicted and the token is a no-op" on the old lane (`:4407-4415`); mitigated there by a
    last-row presence probe on any ambiguous retry (`:4423-4430`), which itself fails OPEN.
  - Note for prod: the "17 minutes" figure assumes 1 block/s; with `CH_WRITER_MAX_BATCH_AGE_MS=5000` the live lane
    inserts about every 5 s, so 1000 blocks is longer [I]. The window is table-wide and shared by both lanes.

### (b) The writer's "key door" and the three table probes [V]
There are FOUR pre-insert filters, in this order on the live lane (`clickhouse.rs:17098-17370`):

1. **Boot-band probe (R12), FAIL-CLOSED** (`split_preexisting_boot_band`, `:2147-2168`). Only while a boot band is
   armed (`resume::boot_band_armed`, `resume.rs:996`); probes `SELECT slot, signature, event_index FROM pulse.trades
   WHERE toYYYYMMDD(block_time) = {day} AND slot IN (...)` (`preexisting_keys_sql`, `:1904-1920`) for in-band slots
   and drops rows whose full key exists. Probe failure after 3 attempts: the batch is NOT inserted, frontier
   regresses, gap healer replays (`:17143-17170`). Counter: `st_indexer_ch_rows_total{table="trades",outcome="dedup_boot_band"}`,
   failures `st_indexer_resume_band_probe_failures_total`.
2. **Committed-frontier probe = `CH_LIVE_LANE_DEDUP`, FAIL-OPEN** (`split_preexisting_committed`, `:2472-2499`;
   kill switch `:2355-2370`).
   - It IS a ClickHouse pre-existence SELECT: `SELECT slot, signature, event_index FROM pulse.trades WHERE
     toYYYYMMDD(block_time) = {partition} AND slot IN ({slots})[ AND mint IN (?, ...)]` (`committed_keys_sql`,
     `:2407-2422`); the `mint IN` bound only when the batch names <= 64 mints (`:2376`, `:2531-2535`).
   - Key tuple: `(slot, signature, event_index)` (`:2539-2541`, `drop_preexisting_in_band` `:2283-2303`), which also
     collapses a second in-scope copy inside the batch.
   - Scope / window: only rows with `slot <= flushed_max_slot` (the highest slot THIS writer process has flushed) and
     NOT in the boot band (`committed_probe_scope`, `:2428-2434`). Rows above the frontier are never probed ("a row
     above it cannot be [in the table], from this writer's point of view", `:2323-2327`). Inert until this process's
     first flush (`flushed_max_slot == 0`, `:17183-17188`): the first batch after a restart is judged only by the
     boot band when one is armed, and is counted as `unjudged` reason `before_first_flush`.
   - Timeouts: 5 s per attempt, one retry, 12 s wall (`:2379-2397`).
   - On probe failure: batch inserted UNFILTERED; `st_indexer_ch_dedup_probe_failures_total{lane="live"}` += 1;
     every `(mint, day)` cell the scoped rows name goes to the repair ledger as EVIDENCE BEFORE the insert
     (`note_fail_open_cells`, `:17249-17260`); unjudged reason `probe_failed`.
   - Dropped rows metric: `st_indexer_ch_rows_total{table="trades",outcome="dedup_committed"}` (`:632-636`) and, by
     producer lane, `st_indexer_heal_rows_already_in_table_total{lane, filter="committed"}` (`note_rows_already_in_table`, `:2059-2082`).
3. **In-memory key door, always on (not behind either flag)** (`apply_trade_key_door`, `:16829-16900`; applied `:17288-17367`).
   - An in-memory map `RecentTradeKeys { seen: HashMap<u128, CommittedTrade> }` (`:16281-16283`), key = 128-bit
     SipHash digest of `(signature, event_index)` with per-process random keys (`trade_key_hash`, `:16371-16390`).
     NOTE: slot is NOT in the key, so it also catches the same signature at another slot.
   - Window: 15 minutes (`DUPLICATE_KEY_WINDOW`, `:16249`), capped at 400,000 keys, oldest evicted first
     (`:16260`, `:16345-16358`). Keys enter ONLY after a successful insert (`:16264-16269`, `:17497-17507`). Lost on restart.
   - Per row, against the committed window and then against earlier rows of the same batch
     (`trade_key_relation`, `:16634-16652`):
     `SameTrade` (same slot, mint, side, raw amount) -> dropped silently;
     `Collision` (same key, different trade) -> second dropped, both ledgered in `pulse.trade_key_breaks`,
     `st_indexer_trade_key_collisions_total{venue_a,venue_b,era}`;
     `ForkReinclusion` (same signature, other slot) -> FIRST copy seen is kept, later dropped, both ledgered,
     `st_indexer_trade_fork_reinclusions_total{scope}`.
   - Rows outside the window: not seen by this door at all ("a replay arriving LATER than this still escapes", `:16244-16247`).
   - Metric for rows dropped: `st_indexer_ch_rows_total{table="trades",outcome="dedup_in_batch"}` (`:644-649`, set at `:17367`);
     `st_indexer_trade_duplicate_keys_total{scope="within_batch"|"across_batches"}`;
     `st_indexer_trade_duplicate_lane_pairs_total{scope,kept_lane,dropped_lane}`.
4. **Old-partition lane probe = `CH_OLD_LANE_DEDUP`, FAIL-OPEN** (`split_preexisting`, `:1953-2029`; kill switch
   `:1857-1873`). At SEAL time of each chunk (max 50,000 rows, `:1621`; `:4267-4294`): same `preexisting_keys_sql`,
   chunks of 5,000 slots (`:1878`), 15 s wall (`:1888`), one retry. Drops rows whose `(slot, signature, event_index)`
   exists and second copies inside the chunk (`drop_preexisting`, `:2100-2118`).
   - Known limit stated in code: "the probe is keyed by the ARRIVING rows' slots, so a fork copy stored at ANOTHER
     slot ... is not seen, and the canonical copy is inserted as a second row" (`:2092-2099`).
   - On probe failure: the chunk is inserted unfiltered, but FIRST its cells are persisted to the durable repair
     ledger and waited on; if the intent cannot be made durable the chunk is HELD, not inserted (`:4325-4345`).
     `st_indexer_ch_dedup_probe_failures_total{lane=...}`.
   - Dropped rows: `st_indexer_ch_rows_total{table="trades",outcome="dedup_preexisting"}` (`:612-616`),
     `st_indexer_heal_rows_already_in_table_total{lane, filter="old_partition"}`.
   - Rows past a DELETE retention are refused at admit (`st_indexer_ch_old_lane_dropped_total{lane, reason="past_retention"}`,
     `:1326-1330`); prod floor is `None` (MOVE-only TTL) per `:1332-1336`.

Rows that reach the INSERT with no table verdict are counted: `st_indexer_heal_rows_unjudged_total{lane, reason}`,
reasons `before_first_flush`, `filter_off`, `probe_failed` (`clickhouse.rs:17183-17191`, `:17248`, `:17429-17443`;
metric `metrics.rs:3852`).

### (c) Pre-existence probes in heal / backfill lanes before insert [V]
- All heal/backfill producers write through the same two writer lanes, so (b)2 and (b)4 are their probes. The
  comment at `clickhouse.rs:2305-2312` lists who re-drives history through the live lane: chain catch-up (every 30 s),
  the gap healer's block walk, the undecodable-window redrive, the history heal, the per-mint history walk.
- Targeted re-ingest (J1 / quarantine replay): `committed_trade_keys` = `SELECT slot, signature, event_index FROM
  pulse.trades WHERE slot BETWEEN {from} AND {to}` (`:2590-2595`, `:2614-2620`), FAIL-CLOSED ("`Err` therefore means
  'insert nothing'", `:2597-2613`), band capped at 5,000 slots (`:2549`).
- Old-lane ambiguous retry: last-row presence probe before re-inserting a sealed chunk (`:4418-4430`), fails OPEN.
- Only the per-mint walk and the history heal re-drive a refused row (TradeFlush barrier + key read-back); gap heal's
  gRPC replay, chain catch-up and the seven-day backfill advance their cursor at SEND time (`:2339-2345`). That is the
  stated reason the live filter fails OPEN.

### Residual double-count paths the code itself names [V unless marked]
1. Committed-frontier probe failure (fail-open) -> evidence cells, repair is the backstop (`:2346-2353`).
2. Old-lane probe failure (fail-open) -> durable evidence cells (`:4325-4345`).
3. First batch after a restart when no boot band is armed (`before_first_flush`, `:17183-17188`).
4. A replay older than the 15 min in-memory window AND above this process's `flushed_max_slot` [I: by the scope rule
   such a row is not probed by (b)2; in steady state rows above the frontier are the live tail, but after a restart
   the frontier starts at 0 and climbs from the first flush].
5. Fork copy at another slot on the old lane (`:2092-2099`); on the live lane only inside the 15 min window.
6. Exact retry after the dedup window rolled (`:4407-4415`).
7. An insert that straddles a repair's DELETE..INSERT (`rollup_repair.rs:66-73`).
8. Different leader term re-building a block (new token by design, `:7570-7574`).

---------------------------------------------------------------------------------------------------

## C4. Can a durable copy be decremented or corrected? `rollup_repair.rs`

### What can go DOWN [V]
| copy | can it be lowered? | by what |
|---|---|---|
| `pulse.mint_daily` cell `(mint, day)` | yes | `rollup_repair` (lightweight DELETE + re-insert from deduplicated raw) |
| `pulse.mint_daily` whole day | yes | `CH_MINT_DAILY_REBUILD_DAYS` (`ALTER ... DELETE WHERE day` + re-seed from `trades FINAL`), operator, one boot |
| `pulse.trades` | only by RMT collapse of same-key rows; `rollup_repair` "never touches `pulse.trades`" (`rollup_repair.rs:131`) | merges |
| RAM card `tx/buys/sells/total_volume_sol` | NO: `set_cumulative_counters` returns false unless rebuilt `tx > existing.tx_count` (`registry/mod.rs:15780-15782`). When it does apply it overwrites volume (can walk volume down, `:15809-15813`) | counter rebuild |
| RAM card `total_fees_sol` | yes, `set_total_fees_sol` "MAY LOWER the value" (`registry/mod.rs:15845-15856`), only when coverage is complete | counter rebuild |
| RAM card `global_fees_paid_sol` | yes via `reconcile_global_fees_paid_sol` (`registry/mod.rs:15940`; "the one door that can LOWER", `trade_backfill.rs:4855-4858`) | exec-fee re-derivation |
| `token_card.global_fees_paid_lamports` | the row is replaced by the highest `ver` (so a later lower image wins in the table), but every reader merges raise-only (`token_card.rs:747-752`) | - |
| Redis snapshot | overwritten with whatever the card holds | 1 s flush |

### End to end [V]
- Unit: one `(mint, yyyymmdd)` cell. Ledger = in-memory `Ledger` (cap 65,536 cells, `:183`, `:962-981`) + durable
  intent table `pulse.mint_daily_repair_pending` (`:225`): `migrations/clickhouse/0094_mint_daily_repair_pending.sql:48-68`
  `(mint, day UInt32, reason, state UInt8, ver UInt64) ENGINE = ReplacingMergeTree(ver) ORDER BY (mint, day)`,
  TTL 30 days on cleared rows (`:94`). Pending = newest row has `state = 1` (`load_pending_sql`, `:429-446`).
- Two classes of cell (`Cell.evidence`, `:915`):
  - EVIDENCE: the mint is DISTRUSTED (`distrusts`, `:1041-1043`) so `mint_daily::fetch_one` refuses it; persisted durably.
  - ROUTINE: "a check with no evidence against the cell"; not persisted (`dirty: evidence`, `:1131`), not distrusted,
    dropped if the ledger is full (`:1104-1107`), dropped after `ROUTINE_MAX_ATTEMPTS = 6` inconclusive/error tries
    (`:186`, `:1227-1230`).
- Triggers (who puts a cell in the ledger) (`ShadowTrigger`, `metrics.rs:18811-18846`):
  | trigger label | class | call site |
  |---|---|---|
  | `fail_open` | evidence, first check after 60 s (`FAIL_OPEN_SETTLE_SECS`, `:193`) | live lane probe failure `clickhouse.rs:17250`; old lane probe failure `clickhouse.rs:4339` (durable first) |
  | `unfolded` | evidence | write-time fold skipped/failed `clickhouse.rs:3213`, `:3259` |
  | `post_write` | ROUTINE | `note_post_write` <- `trade_backfill.rs:1241` only |
  | `operator` | routine | `CH_MINT_DAILY_REPAIR_MINTS` at boot (`:2406-2427`, `:2510`) |
  | `recovered` | (hydrated from the durable table; default for unknown labels, `metrics.rs:18850-18855`) | `hydrate_pass` `:2109` |
  | `day_sweep` rows | evidence overflow: a full ledger turns the day into a sweep and distrusts EVERY mint (`:1108-1122`, `distrust_all` `:1029-1031`) | - |
- Worker: one task, tick 5 s or on wake, up to 32 due cells per pass, evidence first (`:211-212`, `run_worker`
  `:2429-2502`, `due` `:1236-1252`). Until the durable ledger is hydrated every rollup read is distrusted
  (`Ledger::new(LEDGER_CAP, !read_only())`, `:2209`; `distrust_all`).
- Verification (`verify_fenced`, `:1756-1799`): takes a GLOBAL fence snapshot (returns `Inconclusive("insert_in_flight")`
  if ANY `pulse.trades` insert of this process is in flight or the fence is tainted, `:837-845`), then reads
  raw, rollup, raw again; `Inconclusive("insert_overlapped")` if the global generation moved (`:848-852`),
  `Inconclusive("raw_moved")` if the two raw reads differ; else exact integer compare of FIVE legs
  (trades, buys, sells, vol_lamports, fees_lamports; `DayLegs` `:241-259`, `compare_legs` `:459-479`).
  - raw side (`raw_day_legs_sql`, `:297-317`): `SELECT count(), countIf(side='buy'), countIf(side='sell'),
    sum(sol_amount_lamports), <FEES_SQL> FROM (SELECT ... FROM pulse.trades WHERE mint = ? AND toYYYYMMDD(block_time) = ?
    ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index)`, 30 s deadline (`VERIFY_MAX_SECS`, `:155`).
  - rollup side (`rollup_day_legs_sql`, `:322-332`): `SELECT sum(trades), sum(buys), sum(sells), sum(vol_lamports),
    sum(fees_lamports) FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?)`.
  - A failed/ambiguous insert taints the fence for `INSERT_TAINT_SECS = 300` s (`:198`).
- `process_cell` (`:1914-2077`): Agree -> `resolve_agree` removes the cell (and queues a durable clear). Inconclusive
  or Error -> `retry_later` (backoff 30 s * 2^n, cap 1800 s, `:188-189`, `:501-506`). Disagree -> `mark_evidence`
  (the mint becomes distrusted), WARN `target: "rollup_shadow"`, `check = "mint_day_vs_raw"`, then the repair unless refused.
- Refusals (each increments `st_indexer_rollup_repair_total{trigger, outcome="refused"}`, `:1999-2010`):
  `mutations_not_allowed` (`CH_READ_ONLY` or the day backfill is running, `:2400-2404`), `ordering_key_unreadable`,
  `intent_not_durable`, `cell_cooldown` (one SUCCESSFUL repair per cell per 3600 s, `:170`), `hourly_budget`.
- Budget: `CH_MINT_DAILY_REPAIR_PER_HOUR` (default 60, max 10,000, 0 = verify only; `:165-168`, `:494-499`).
- The rewrite (`repair_cell`, `:1845-1891`), up to `REPAIR_RUNS = 3`:
  1. durable intent row written and waited on BEFORE the delete (`:2026-2044`);
  2. `DELETE FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) SETTINGS lightweight_deletes_sync = 2,
     max_execution_time = 120` (`delete_cell_sql`, `:337-342`). Lightweight DELETE, not `ALTER`;
  3. `INSERT INTO pulse.mint_daily (...) SELECT mint, day, min(slot), max(slot), argMinState(...), ..., count(),
     countIf(...), sum(sol_amount_lamports), <FEES_SQL> FROM (SELECT ... FROM pulse.trades WHERE mint = ? AND
     toYYYYMMDD(block_time) = ? ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index)
     GROUP BY mint, day` (`reinsert_cell_sql`, `:371-401`), token `rollup-repair:{mint}:{day}:{nonce}:{run}` (`:1857`);
     no slot watermark (`:60-73`);
  4. up to 4 fenced verifications 500 ms apart (`:208-209`); Agree -> `Repaired`; Disagree -> rewrite again;
     never agreed -> `StillDisagree` (cell stays evidence).
  It is a whole-cell swap from raw, not a negative/delta insert.
- Out of scope by its own words: "It repairs `pulse.mint_daily` only: the candle and trader rollups a fail-open insert
  also double-folds are out of scope" (`:134-136`).

### `st_indexer_rollup_repair_total` [V]
- Defined `crates/st-common/src/metrics.rs:18965-18972`, labels `["trigger", "outcome"]`.
  trigger in {`post_write`, `operator`, `fail_open`, `recovered`, `unfolded`} (materialized at 0 at start, `:18991-19002`);
  outcome in {`repaired`, `still_disagree`, `failed`, `refused`} (`:18941-18962`).
- Incremented in exactly two places, BOTH only after a fenced verification returned `Disagree`:
  `rollup_repair.rs:2000` (refused) and `:2055` (the repair's outcome).
- So "repair counter = 0" means: no per-day fenced verification has ever returned Disagree in this process's lifetime
  (counters reset on restart). It says nothing about verifications that were Inconclusive or never queued.

### `note_post_write` (`rollup_repair.rs:2386-2398`) [V]
- Body: for the newest `MAX_DAYS_PER_TRIGGER = 8` days of the set (`days_to_verify`, `:509-515`, `:163`), `note_cells(...,
  ShadowTrigger::PostWrite, evidence = false, first_check_at = now)`.
- ONE call site in the crate: `trade_backfill.rs:1241` inside `queue_post_write_verify_if_written` (`:1236-1242`),
  itself called at `trade_backfill.rs:11038` and `:11752` (a settled walk / a finished heal).
  [grep: `grep -rn "note_post_write" crates/` -> only those and the definition.]
- The day set is `prog.written_days`, filled only by `note_written_days` at `trade_backfill.rs:8138` = the UTC days of
  rows the per-mint walk CONFIRMED present in ClickHouse (`:1220-1230`).
- It issues no read itself. The read is the worker's `verify_fenced` above (bounds: one mint, one day partition, 30 s).
- On mismatch: `process_cell` path above (evidence + repair). On Inconclusive: retried with backoff, and because the
  cell is ROUTINE it is silently DROPPED after 6 tries (`:1227-1230`); nothing is counted for the drop except the
  per-attempt `st_indexer_rollup_shadow_total{check="mint_day_vs_raw",trigger="post_write",outcome="inconclusive"}`.

### The other check: lifetime verify in `trade_backfill.rs::rebuild_counters_inner` (`:4628-4795`) [V]
- Rollup answer first: `mint_daily::counters` (fee tier) else `counters_without_fees` (history tier) (`:4671-4706`),
  SQL `SELECT sum(trades), sum(buys), sum(sells), sum(vol_lamports), sum(fees_lamports), max(max_slot) FROM
  pulse.mint_daily WHERE mint = ?` (`mint_daily.rs:349-360`): ALL days of the mint, lifetime.
- Verification trigger (`:4728-4735`): `post_write` = `CH_SHADOW_VERIFY_POST_WRITE` (prod 1) AND
  `ch_bounds::written_recently(mint, now)` (a HISTORY-writer row for the mint was committed within
  `RECENT_WRITE_SECS = 3600` s, `ch_bounds.rs:1119`, `:1224-1228`); otherwise a 1% sample capped at 200/day
  (`CH_SHADOW_SAMPLE_PERMILLE=10`, `CH_SHADOW_MAX_PER_DAY=200`).
  `written_recently` is stamped by BOTH writer lanes at commit for any producer (`clickhouse.rs:17503-17506`
  `history_writer_mints` = live-lane rows `<= flushed_max_slot`; old lane whole batch; plus `gap_heal.rs:3612`,
  `trade_backfill.rs:7653`, `:15182`).
- Raw side: `rebuild_counters_sql_bounded` (`:4170-4206`): `FROM pulse.trades WHERE mint = ?{lifecycle floor}{ceiling}
  ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index`, ceiling `slot <= rollup.max_slot`
  (`RawCeiling::Slot(r.max_slot)`, `:4681`). Whole mint, bounded below by the lifecycle floor (`RebuildFloor`, `:4565-4581`).
- NOT fenced: two independent reads, no `InsertFence` (nothing in `:4628-4795` references the fence).
- Compare: `ch_bounds::compare_tuples` exact equality of the 4-leg tuple (`ch_bounds.rs:1284-1293`; `choose_rebuilt`
  `trade_backfill.rs:4331-4349`).
- On Disagree (`:4768-4793`): `record_shadow(ShadowCheck::RollupVsRaw, trigger, r)` ->
  `st_indexer_rollup_shadow_total{check="rollup_vs_raw", trigger, outcome="disagree"}`; WARN `target: "rollup_shadow"`,
  `check = "rollup_vs_raw"`, with `rollup_tx / raw_tx / bounded / rel_error`; the RAW tuple is applied to the card
  (`RebuildSource::RawAfterDisagreement`); if the rollup had answered ZERO, `note_zero_disagreement`.
- **It does NOT enqueue a rollup repair.** There is no `rollup_repair::` call anywhere in `rebuild_counters_inner`
  [V: read `:4628-4900`; `grep -rn "rollup_repair::" trade_backfill.rs` -> only `:1241`]. It does not mark the mint
  distrusted either, so the next rebuild reads the same rollup again.

### Why the repair counter can be 0 while `rollup_vs_raw` logs about 470 disagreements a day [I, from the code above]
The two mechanisms share a metric family (`st_indexer_rollup_shadow_total`) and a log target, nothing else.
1. No wiring: a `rollup_vs_raw` disagreement never creates a ledger cell (verified above). The only bridge is
   indirect: a walk that settles queues ROUTINE `post_write` cells for the days it wrote.
2. Different populations: `rollup_vs_raw` post-write fires for a mint written by ANY history producer in the last hour
   (catch-up, gap heal, seven-day backfill, live-lane rows at/below the frontier); `note_post_write` fires only for the
   per-mint walk/heal's confirmed days, newest 8 only.
3. Different comparison: lifetime (all days, incl. pre-cutover days, the 20260807/08 boundary days, any day whose
   repair is impossible because it is not named) vs. one day. A mint can disagree lifetime on a day the walk did not write.
4. Different rigor: `rollup_vs_raw` is two unfenced reads while a history writer is, by construction of the trigger,
   actively inserting rows for that mint. Rows with `slot <= max_slot` that land between the rollup read and the raw read
   make raw > rollup with no defect. The per-day check refuses exactly that case as `Inconclusive`.
   Test: in the WARN lines, is `raw_tx > rollup_tx` (race / unfolded) or `rollup_tx > raw_tx` (double fold)? And `bounded=true|false`.
5. The per-day check may rarely reach a verdict: `verify_fenced` uses the GLOBAL fence (`snapshot` / `still_clean`),
   which the module itself documents as overlapped by unrelated inserts ("prod inserts into `pulse.trades` every 1 to 4
   seconds ... a candle repair verification ... was overlapped by an unrelated insert every single time",
   `rollup_repair.rs:636-648`); the keyed `watch` exists but `verify_fenced` does not use it. Routine cells are dropped
   after 6 inconclusive tries. Test: `st_indexer_rollup_shadow_total{check="mint_day_vs_raw"}` by `outcome`.
6. Raise-only card: even an inflated rollup answer that agrees with nothing is applied only if `tx` rises, and the
   disagreement path applies raw, so the card is protected while the rollup cell stays wrong.
7. The bounded raw read uses a lifecycle floor; a wrong/late anchor would make raw < rollup (looks like inflation).
   `maybe_shadow_bound` (`:4795`) and `check="bound_vs_unbounded"` measure that separately.

---------------------------------------------------------------------------------------------------

## C5. The day-grained gate in `mint_daily.rs`

### What exists [V]
| thing | what it is | where stored | how computed | cadence |
|---|---|---|---|---|
| `unledgered_days` | pre-cutover `pulse.trades` partitions missing from the backfill ledger | not stored (derived); gauge | `backfill_gap_sql` (`:622-632`): `system.parts` partitions `< cutover` `NOT IN (SELECT day FROM pulse.mint_daily_backfill_ledger FINAL)` | each verdict refresh |
| fold candidates (screen) | per day: `rollup_rows = sum(trades)` from `pulse.mint_daily` vs `raw_rows = sum(rows)` from `system.parts` (PHYSICAL) | not stored | `fold_candidates_sql` (`:956-979`), days `d < today AND (d >= cutover OR ledgered)` | each refresh |
| suspect | screen fails: `rollup*100 < raw*95` (short) or `rollup*10000 > raw*(10000+10)` (inflated by > 0.10%) | - | `is_fold_suspect` (`:995-1003`), `MIN_LIVE_FOLD_PCT = 95` (`:413`), `SCREEN_OVERSHOOT_BP = 10` (`:506`) | each refresh |
| confirm | exact deduplicated raw rows of ONE day | memory `FOLD_CONFIRMED: HashMap<day, (physical_rows_seen, deduped_rows)>` (`:1328-1330`) + durable `pulse.mint_daily_confirmed` (`:1333`; `0090_mint_daily_confirmed.sql:59-80`: `(day UInt32, physical_rows, deduped_rows, confirmed_at) ReplacingMergeTree(confirmed_at) ORDER BY day`) | `dedup_rows_sql` (`:1053-1066`): `SELECT toYYYYMMDD(block_time) d, count() FROM pulse.trades FINAL WHERE toYYYYMMDD(block_time) IN (...) GROUP BY d`, 240 s budget, ONE day per refresh (`FOLD_CONFIRM_MAX_DAYS = 1`, `:718`); screened-clear post-cutover days are audited round-robin, every 4th cycle when suspects are waiting (`:879-890`, `:1645-1665`) | 1 day per refresh |
| `inflated_days` | confirmed: `rollup*100 > dedup*(100+1)` (`MAX_FOLD_OVERSHOOT_PCT = 1`, `:459`) | derived; gauge | `fold_gaps_from_confirmed` (`:1884-1888`) | each refresh |
| `unfolded_live_days` | confirmed short (`rollup*100 < dedup*95`) and `day >= cutover` | derived; gauge | `:1890-1899` | each refresh |
| `drifted_backfill_days` | confirmed short, `day < cutover`, ledgered | derived; gauge | `:1899-1901` | each refresh |
| `unconfirmed_days` | suspects / audited days with no FRESH dedup count (fresh = physical rows within 0.10% of when confirmed, `confirmation_is_fresh` `:1835-1843`) | derived; gauge | `:1894`, `:1911` | each refresh |
| "fold ratio" `worst_fold_pct` | min over confirmed-short days of `rollup_rows*100 / raw_rows` (physical), 100 when nothing is short | gauge | `:1906-1907` | each refresh |
| fee tier `fees_current` | baked cutover `>= 20260814` AND zero ledger days with `done_at < 2026-08-13 08:33:28` | derived; gauge | `fees_current_from` (`:1270-1272`), `FEE_MODEL_MIN_CUTOVER` (`:521`), `stale_fee_model_days_sql` (`:1069-1076`) | each refresh |
| verdict | `GateVerdict { history_complete, fees_current }` | memory `COMPLETENESS` (`:577`), TTL 300 s (`:394`) | `derive_verdict` (`:1918-1974`); `history_complete = ledger_gap == 0 && unfolded_live == 0 && drifted == 0 && unconfirmed == 0 && inflated == 0` (`complete_from_probes`, `:1090-1100`) | observer every 270 s (`GATE_OBSERVER_INTERVAL`, `:2227`, `start_mint_daily_gate_observer` `:2277-2311`), or lazily on read when stale |
| zero floor | earliest day a ZERO may be claimed for | memory `ZERO_FLOOR` (`:2570`) | `derive_zero_floor` (`:2599`) | with the verdict |
| per-mint distrust | mints with an EVIDENCE cell, or everything while unhydrated / a day sweep is pending | `rollup_repair::Ledger` (memory) + `pulse.mint_daily_repair_pending` | see C4 | continuous |

Gate fences: `shut_completeness_gate` / `reset_completeness_gate` bump `GATE_FENCE` so a derive racing a rebuild is
discarded (`:1992-2018`, `:2120-2159`); a second concurrent refresh fails closed (`:2112-2119`).

### What it gates [V]
`fetch_one` (`mint_daily.rs:2781-2832`), the single choke point for every rollup read:
1. `!enabled()` -> `RollupUnavailable::Disabled` (`CH_MINT_DAILY_READ` and `CH_MINT_DAILY_MV`, `:2323-2325`);
2. `!rollup_verdict(ch).admits(tier)` -> `GateClosed` (`:2794-2796`). Tiers: `History` needs `history_complete`;
   `CountersAndFees` needs both (`:545-562`). `counters()` uses `CountersAndFees` (`:3094`, `:3105`);
   `counters_without_fees()` uses `History` (`:3099`, `:3179`);
3. `rollup_repair::trust_token(mint)` is `None` -> `GateClosed` (`:2806`), counted in
   `st_indexer_rollup_distrust_fallback_total`;
4. after the query, `!still_trusted(mint, token)` -> `GateClosed` (answer discarded, `:2814-2819`);
5. query error / no row -> `QueryError` (`:2820-2831`).
`RollupUnavailable` reasons (`:2329-2341`): `Disabled`, `GateClosed`, `QueryError`, `ZeroUnproven(ZeroBlock)` with
`ZeroBlock` in {`FlagOff`, `Unanchored`, `Young`, `Tripped`, `UncoveredDay`, `CoverageUnknown`} (`:2344-2362`).
On prod `CH_ZERO_AUTHORITATIVE=0`, so a zero aggregate is `ZeroUnproven(FlagOff)` and falls to raw.
Prod fee tier: the code comment says it is "closed by construction (baked cutover 2026-08-07 predates
`FEE_MODEL_MIN_CUTOVER`)" (`trade_backfill.rs:4651-4658`), so `counters()` is always `GateClosed` and rebuilds use
`counters_without_fees()` (4 legs from the rollup, fee leg left as the card has it).

### What the system already knows per day about rollup correctness [V + I]
- Per DAY, table-wide (all mints summed): physical raw rows, rollup `sum(trades)`, ledgered or not, and for days that
  were suspects or audited: the exact deduplicated raw row count at confirmation time, persisted in
  `pulse.mint_daily_confirmed` (one row per day, newest wins). Only the `trades` leg is compared; buys/sells/volume/fees
  are not checked at day grain.
- Today's day is never judged (`d < {today}`, `:977`).
- Tolerances: a day may be inflated by up to 1% of its deduplicated rows and still be "complete" (`:415-459`); the
  code quantifies that as about 146,000 rows on a 14.6M-row day (`:441-445`).
- Per MINT it knows nothing at day grain except the repair ledger's cells. The code states the blind spot twice:
  "the duplicates are a rounding error per DAY and a 2x error per MINT" (`clickhouse.rs:2319-2321`); "The completeness
  gate is global and day-grained; it cannot see ONE mint's rollup running at 2x inside a healthy day"
  (`trade_backfill.rs:4707-4709`).

---------------------------------------------------------------------------------------------------

## C6. Anything else durable that holds counters (one line each)

ClickHouse (all fed by MVs over `pulse.trades` unless noted; additive = folds every inserted row, so shares the
double-fold hazard; none is repaired by `rollup_repair`):
- `pulse.trades`: the raw rows; RMT by `(slot, signature, event_index)`; exact after dedup read. The only source every
  repair derives from. [V `0001_init.sql:38-106`]
- `pulse.trades_recent`: 3-day copy, `ReplacingMergeTree(block_time) ORDER BY (slot, signature, event_index)`,
  TTL 3 days. Rows, not counters; exact after dedup. [V `0093_trades_recent.sql:167-236`]
- `pulse.mint_daily`: per (mint, day) trades/buys/sells/vol_lamports/fees_lamports; additive; lifetime; NOT exact (C3).
- `pulse.trade_rollup_5m`: per (mint, 5 min) `vol_sol, vol_token, trades, buys, sells` (Float64 volume);
  AggregatingMergeTree; TTL 30 days; additive, not exact; window data, not lifetime. Gated by `CH_WINDOW_MV`. [V `0013_trade_rollup.sql:36-69`]
- `pulse.candles_1s` / `pulse.candles_1m`: per (mint, bucket) `vol_sol, vol_token, trades, buys, sells` + OHLC;
  AggregatingMergeTree; TTL 30 days in 0009/0015 (0053 changes 1m retention); additive, only priced rows
  (`WHERE isFinite(price_sol) AND price_sol > 0`); not exact; has its own repair lane (`candle_repair.rs`, not read here). [V `0009_candles.sql:30-87`, `0015_candles_1m.sql:35-79`]
- `pulse.trader_pnl_daily`: per (mint, trader, day) `buy_lamports, sell_lamports, buy_tokens_raw, sell_tokens_raw, buys,
  sells`; AggregatingMergeTree; TTL 90 days; additive; `WHERE trader != '' AND block_time >= <TRADER_PNL_CUTOVER>`;
  not exact; per trader, not a token counter. [V `0019_trader_pnl_rollup.sql:64-106`]
- `pulse.mint_price_summary`: per mint `ath_high (max), first_ts (min), last_ts (max)`, fed from `candles_1s`;
  NO counters; max/min legs are replay-idempotent. [V `0038_mint_price_summary.sql:138-158`]
- `pulse.token_card`: only `global_fees_paid_lamports` (C2); latest image wins; raise-only on read.
- `pulse.exec_fee_inflated`: worklist of mints whose exec-fee total was found inflated, RMT by mint; a worklist, not a counter. [V `0091:92-132`; contents not read]
- `pulse.slot_expected` / `slot_shortfall`: per-SLOT expected vs committed row counts (J1 dual-entry audit), TTL 90 d;
  per slot, not per token. [V `0043_slot_ledger.sql:96-280`]
- `pulse.trade_key_breaks`: ledger of collisions / fork re-inclusions the key door dropped (`clickhouse.rs:2930`,
  `:16656-16657`); evidence of dropped rows, not a counter.
- `pulse.mint_daily_confirmed`, `pulse.mint_daily_backfill_ledger`, `pulse.mint_daily_repair_pending`: the three
  correctness ledgers (C3-C5).

Redis:
- `registry:snapshot` (hash): the full card incl. all lifetime counters; a copy of RAM as of each card's last flush
  (<= 1 s for dirty cards); no TTL; AOF off per code comment; not independently exact. Also read by st-api
  (`crates/st-api/src/wallet_scan.rs:39`).
- `registry:meta`: `last_snapshot_slot`, `last_snapshot_at`; position only.
- `registry:ledger`: holder cohort books; no trade counters.
- `pulse:events` (pub/sub channel, `PULSE_REDIS_CHANNEL`): card frames carrying counters to the edge; not durable.
- `backfill:trade_pending` (set), `registry:cpmm_watch`, `pool_fee:v1`, `dbc:curve_params`, `price:SOL_USD`,
  `indexer:progress`, `indexer:handover`, `indexer:cutover`: no token counters (names only; contents not read). [I]

Postgres:
- `pf_tokens` / `pf_trades` (`writer.rs:2324`, `:2460-2530`, "roll per-mint cumulative counters on top of the existing
  row" `:2527-2529`): a legacy Postgres writer still in the tree under `#![allow(dead_code)]` ("many of the per-table
  SQL helpers below are unused now that trade events flow to ClickHouse instead of pf_trades", `writer.rs:1-6`).
  `st-indexerd` states "no `DATABASE_URL` dependency at all" (`bin/st-indexerd.rs:17`) and has no `start_writer` call
  [NF: `grep -n "start_writer" bin/st-indexerd.rs` -> nothing]. So no Postgres copy of token counters is written by the
  deployed indexer [I: other binaries/crates were not searched].

Not found:
- A durable per-mint LIFETIME counter row other than the sum over `pulse.mint_daily` (grepped DDL for
  `tx_count|buys|sells|trades|volume` across the migrations listed above).
- A USD-volume durable copy other than the Redis snapshot's `total_volume_usd` (no USD column in `mint_daily`).
- A durable "counted (net) tally" outside the Redis snapshot: the code says `pulse.trades` cannot reproduce it
  (`registry/mod.rs:15741-15766`). If Redis is lost, the counted pair restarts from live trading.

---------------------------------------------------------------------------------------------------

## Prometheus metrics to query in production

Name | labels | defined at (`crates/st-common/src/metrics.rs` unless noted)

Rollup verification and repair
- `st_indexer_rollup_shadow_total` | `check` in {`rollup_vs_raw`,`zero_vs_raw`,`bound_vs_unbounded`,`mint_day_vs_raw`}, `trigger` in {`sampled`,`post_write`,`operator`,`fail_open`,`recovered`,`unfolded`}, `outcome` in {`agree`,`disagree`,`error`,`skipped`,`inconclusive`} | `:18892-18899`
- `st_indexer_rollup_shadow_last_rel_error` | `check` | `:18901-18908`
- `st_indexer_rollup_repair_total` | `trigger`, `outcome` in {`repaired`,`still_disagree`,`failed`,`refused`} | `:18965-18972`; incremented `rollup_repair.rs:2000`, `:2055`
- `st_indexer_rollup_repair_pending_cells` | `class` in {`evidence`,`routine`} | `:19019-19026`
- `st_indexer_rollup_distrusted_mints` | - | `:19030-19036`
- `st_indexer_rollup_distrust_all` | - | `:19042-19048`
- `st_indexer_rollup_distrust_fallback_total` | - | `:19051-19057`
- `st_indexer_rollup_repair_ledger_overflow_total` | `class` in {`evidence`,`routine`} | `:19064-19071`
- `st_indexer_rollup_answer_total` | `read`, `state`, `reason` | `:11819-11826`
- `st_indexer_rollup_zero_disagreements_total` | - | `:12334`; incremented `:18924-18926`

Day-grained gate
- `st_indexer_mint_daily_gate_open` (`:14013`), `st_indexer_mint_daily_unledgered_days` (`:14027`),
  `st_indexer_mint_daily_unfolded_live_days` (`:14720`), `st_indexer_mint_daily_drifted_backfill_days` (`:14742`),
  `st_indexer_mint_daily_unconfirmed_drift_days` (`:14765`), `st_indexer_mint_daily_inflated_days` (`:14788`),
  `st_indexer_mint_daily_worst_fold_ratio` (`:14804`, whole percent), `st_indexer_mint_daily_fee_model_current` (`:14821`). No labels read.

Write-side dedup
- `st_indexer_ch_rows_total` | `table`, `outcome`; for `table="trades"`: `inserted`, `dedup_preexisting` (old lane),
  `dedup_boot_band`, `dedup_committed` (CH_LIVE_LANE_DEDUP), `dedup_in_batch` (in-memory key door), `past_retention`,
  `shed_historical`, `dropped` | `:8670`; set at `persistence/clickhouse.rs:607-655`
- `st_indexer_ch_dedup_probe_failures_total` | `lane` (`live`, old-lane label) | `:19112`
- `st_indexer_resume_band_probe_failures_total` | - | `:10038`
- `st_indexer_heal_rows_already_in_table_total` | `lane` (producer), `filter` in {`boot_band`,`committed`,`old_partition`} | `:3839`
- `st_indexer_heal_rows_unjudged_total` | `lane`, `reason` in {`before_first_flush`,`filter_off`,`probe_failed`} | `:3852`
- `st_indexer_trade_duplicate_keys_total` | `scope` in {`within_batch`,`across_batches`} | `:9196`
- `st_indexer_trade_duplicate_lane_pairs_total` | `scope`, `kept_lane`, `dropped_lane` | `:3517`
- `st_indexer_trade_key_collisions_total` | `venue_a`, `venue_b`, `era` | `:9258`
- `st_indexer_trade_fork_reinclusions_total` | `scope` | `:9283`
- `st_indexer_trade_key_breaks_lost_total` | (labels not read) | `:9305`
- `st_indexer_ch_old_lane_dropped_total` | `lane`, `reason` (e.g. `past_retention`) | `:19141`
- `st_indexer_ch_inserts_total` | `table`, `outcome` in {`committed`,`failed`} | `:8698`
- `st_indexer_ch_flush_errors_total` | - | `:10796`

Write-time fold
- `st_indexer_mint_daily_fold_rows_total` | `outcome` in {`folded`,`fold_failed`,`skipped_not_ready`,`skipped_backfill_running`,`skipped_unfiltered`} | `:19221-19237`
- `st_indexer_mint_daily_auto_ledger_total` | `outcome` in {`ledgered`,`too_large`,`disagree`,`probe_failed`} | `:19250-19260`

Counter rebuild / snapshot
- `st_indexer_history_rebuild_total` | `lane` (`trade_backfill`), `outcome` in {`done`,`deadline`,`failed`} | `:8099-8101`; recorded `trade_backfill.rs:4607`
- `st_indexer_snapshot_flush_failures_total` (`:10831`; recorded with `"states"` at `snapshot.rs:1502`, label name not read);
  fence rejections `snapshot_fence_rejections_total()` (`snapshot.rs:408-413`)
- token_card writer outcomes `enqueued|refused_flag|refused_ver|refused_channel` (`token_card.rs:991-994`): `st_indexer_token_card_writes_total` (`:12866`, labels not read)

Suggested first queries
1. `sum by (trigger, outcome) (increase(st_indexer_rollup_shadow_total{check="mint_day_vs_raw"}[24h]))` : does the
   per-day check ever reach `agree`/`disagree`, or is it all `inconclusive`?
2. `sum by (trigger, outcome) (increase(st_indexer_rollup_shadow_total{check="rollup_vs_raw"}[24h]))` : the ~470/day.
3. `sum by (outcome) (increase(st_indexer_ch_rows_total{table="trades"}[24h]))` : size of each dedup door.
4. `sum by (lane, reason) (increase(st_indexer_heal_rows_unjudged_total[24h]))` and
   `increase(st_indexer_ch_dedup_probe_failures_total[24h])` : rows that reached the MV with no verdict.
5. `st_indexer_rollup_repair_pending_cells`, `st_indexer_rollup_distrusted_mints`, `st_indexer_rollup_distrust_all`.
6. Loki: `target="rollup_shadow"` + `check="rollup_vs_raw"`: compare `rollup_tx` vs `raw_tx` sign, and `bounded`.
