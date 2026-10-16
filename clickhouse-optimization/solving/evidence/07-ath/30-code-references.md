# 07-ath / 30: code references for every `ath_candle_floor` / `ath_seed` read

Source: `solana-terminal` at **ebd949373** (prod st-indexerd, merged 2026-10-16 21:36 +0530), compared with
**af9b3b44b** (deployed 2026-10-05 13:40 +0530). Read-only, via `git show` / `git grep`. All `file:line` are at ebd949373
unless marked otherwise.

Shape constants: `crates/st-common/src/ch_shapes.rs:215` `ATH_SEED = "ath_seed"`, `:375` `ATH_CANDLE_FLOOR = "ath_candle_floor"`.

## 0. Map: every caller that tags a read with these shapes

| Family | Shape | Builder | Runner | Trigger |
|---|---|---|---|---|
| A | ath_candle_floor | `fanout/data_quality.rs:1266` `ath_sql` | `data_quality.rs:1378` `ath_lane_tick` (query at :1397) | 60 s timer, mints a person looked at |
| B | ath_seed | `trade_backfill.rs:3790` `trades_max_price_body_sql` | `trade_backfill.rs:3859` `seed_ath_from_history_with` (query ~:3971) | tail of every counter rebuild |
| C (batch) | ath_candle_floor | `ath_clean_peak.rs:251` `clean_peak_sql_over(list)` | `ath_clean_peak.rs:310` `read_clean_peaks`, called by `ath_candle_floor.rs:775` | 5 s floor-lane tick, after a D-batch answer that would raise a card |
| C (one mint) | ath_seed | same SQL with `?` bound 3 times (`ath_clean_peak.rs:247`) | `ath_clean_peak.rs:330` `read_clean_peak`, called by `trade_backfill.rs:4026` | ATH seed, when its best peak would raise the card |
| D (batch) | ath_candle_floor | `ath_candle_floor.rs:521` `floor_sql` | `ath_candle_floor.rs:728` `drain_once` (query at :747) | 5 s floor-lane tick |
| D (one mint) | ath_seed | `trade_backfill.rs:3664` `summary_peak_sql` | `trade_backfill.rs:3678` `read_summary_peak` (`.shape` at :3681) | first rung of every ATH seed not skipped |

No other code tags these shapes (`git grep ATH_SEED|ATH_CANDLE_FLOOR` returns only these sites). The `ath_seed` `target:` strings
in `registry/mod.rs:19591..19631` are log targets, not reads. `ATH_REPAIR` (`ch_shapes.rs:372`) is a separate shape.

**Hash note.** A one-mint C batch from the floor lane renders `IN ('x')` three times. That is the same text the seed's
bound one-mint read produces after client-side bind, so it gets the **same normalized hash** as the seed's C read.
In `03-repeat-per-mint-1015.txt` hash `10069850113691833875` has exactly 3 mint literals per call and 9,474 calls,
which is 4,902 (floor) + 4,574 (seed). So the "3.5 M rows/call" C rows are one-mint reads, and the "9.5 M rows/call" C hash
is the multi-mint floor batch.

**Why the rows are large even for one mint.** `pulse.candles_1m` is `PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)`,
granularity 8192 (`migrations/clickhouse/0015_candles_1m.sql`), with a **365-day** TTL (`0053_candles_1m_year_retention.sql`).
A, and both C forms, read `candles_1m WHERE mint IN (...)` with **no `ts` bound**. So each read opens up to ~365 day
partitions and reads at least one granule per part per mint, whether or not the mint has bars there. Hence ~3.5 M rows
for ONE mint (C single) and ~71 M rows for ~64 mints (A). `mint_price_summary` (one row per mint, `ORDER BY mint`) and
`token_card` (`ORDER BY (chain, mint)`, `PARTITION BY tuple()`, granularity 1024) are cheap.

---

## 1. Family A: data-quality "verified ATH" lane (`candles_1m` UNION `mint_price_summary`)

### 1.1 Builder, SQL, bound, settings
`crates/st-indexer/src/fanout/data_quality.rs:1266` `ath_sql(mints)`:

```sql
SELECT mint, max(h) AS max_high, min(t) AS first_ts FROM (
  SELECT mint, maxIf(high, isFinite(high) AND high > 0 AND abs(high - S) > S * 1e-12) AS h, toInt64(min(ts)) AS t
  FROM pulse.candles_1m WHERE mint IN ({list}) GROUP BY mint
  UNION ALL
  SELECT mint, maxIf(ath_high, <same rule>) AS h, toInt64(min(first_ts)) AS t
  FROM pulse.mint_price_summary WHERE mint IN ({list}) GROUP BY mint
) GROUP BY mint
```
(`S` = `U64_MAX_OVER_1E18`.) Base58 mints are interpolated. **No time bound**: all 365 days of `candles_1m`.
It runs through `trade_backfill::guarded_query(..., ATH_CANDLE_FLOOR, Background, deadline)` (`data_quality.rs:1394-1400`).
`guarded_query` (`trade_backfill.rs:1801`) attaches the lane guard as URL options: `max_threads`,
`max_bytes_before_external_group_by/sort`, `max_memory_usage`, `priority=10`,
`read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`, cancel-on-close, and `max_execution_time = 5`
(`DQ_ATH_LANE_DEADLINE_SECS`). **No `max_rows_to_read` or `max_bytes_to_read`.**

### 1.2 Trigger, frequency, dedup, retry
* Spawned once at boot by `data_quality::install` (`data_quality.rs:268-279`) when `ST_DATA_QUALITY` is on.
* `ath_lane_loop` (`:1365`) sleeps `DQ_ATH_LANE_EVERY_SECS` (60) and then runs one tick. That is ~1,440 ticks a day per process,
  which matches 1,435 calls a day.
* What feeds it: `evaluate_state_with` (`:783`) calls `note_ath_wanted` for every **Board / Http / QualityRoute /
  TokenBatch** evaluation (`wants_ath`, `:187`). Signals and pulse frames do not feed it. The wanted set is in memory,
  has a 10-minute TTL (`ATH_WANTED_TTL_MS`), and is capped at 5,000.
* `pick_ath_batch` (`:1301`) picks a wanted mint when it has **never been read**, when its cached read is older than
  `DQ_ATH_CACHE_SECS` (600 s), or when its card ATH **moved** after the read (and has been settled for 120 s). Moved mints
  go first, capped at `DQ_ATH_LANE_MAX_MINTS` (500). So any mint that stays on a board is re-read about every 10 minutes,
  and again each time its ATH moves.
* Dedup: the in-memory `book().ath` cache only. Nothing durable: a restart re-reads everything.
* Retry: up to 3 attempts per tick (`ATH_LANE_ATTEMPTS`, 250 ms backoff doubling, plus jitter, `:1387-1430`). A tick that
  fails leaves the cache as it was, so those mints are picked again on the next tick.

### 1.3 Use of the result
`apply_ath_read` (`:1336`) stores a `VerifiedHigh{high_sol, first_candle_ms, read_ms}`. `usable_high` (`:655`) passes it
on only when it is FRESH (600 s), SETTLED (120 s after the book first saw the current ATH) **and COVERING**:
the earliest candle is within `DQ_ATH_COVERAGE_SLACK_SECS` (3,600 s) of the card's **anchored** `created_at`.
Otherwise it passes `None` and the check is skipped. The value goes into `CardFacts.verified_max_high_sol` (`:595, :622`).
The rule is in `crates/st-common/src/data_quality.rs:1104-1115`:
`ath_price_sol > high * (1 + DQ_ATH_TOLERANCE[0.10])` ⇒ reason `ath_out_of_range` ⇒ verdict **Blocked**, and the field `ath`
is marked untrusted (`:269-273`). Nothing is written to ClickHouse or Redis. It is a serve-time verdict on frames, cards
and boards, and a bot gate (§7).

### 1.4 Flags
`ST_DATA_QUALITY` (on), `DQ_ATH_LANE_EVERY_SECS`=60, `DQ_ATH_LANE_MAX_MINTS`=500, `DQ_ATH_LANE_DEADLINE_SECS`=5,
`DQ_ATH_CACHE_SECS`=600, `DQ_ATH_SETTLE_SECS`=120, `DQ_ATH_COVERAGE_SLACK_SECS`=3600, `DQ_ATH_TOLERANCE`=0.10.

### 1.5 History
The whole module is **new since 10-05**. It came in with `3027b7ef9` (10-09, `SELECT mint, max(high) FROM candles_1m
WHERE mint IN (...)`, batched up to 500 from day one). `830855751` added the UNION with `mint_price_summary` and `first_ts`
(the coverage rule), and `5ad36234b` added the per-source sentinel `maxIf`. It reached main in #3275 (`91d12cb8b`,
2026-10-09 15:11). It was absent on 10-05, so all 5.5 TB a day is new.

---

## 2. Family B: raw `pulse.trades` ATH max (the seed's second rung)

### 2.1 Builder, SQL, bound, settings
`trade_backfill.rs:3790` `trades_max_price_body_sql(bound, ceiling)` plus `capped_guard_bg` (`:1789`):

```sql
SELECT maxIf(greatest(open_price, price_sol) AS p, ohlc_eligible AND NOT (p >= 18.4467 AND abs(p / 18.446744073709553 - 1) < 1e-12)) AS max_price
FROM (SELECT multiIf(post_price_sol > 0, ...) AS price_sol, <CANDLE_OPEN_PRICE_SQL> AS open_price,
             <CANDLE_DUST_COND_SQL> AS is_dust, <CANDLE_ELIGIBLE_SQL> AS ohlc_eligible
      FROM pulse.trades WHERE mint = ?{lifecycle floor}{ceiling} AND ohlc_side_pool = 0 AND is_wash_dust = 0)
WHERE isFinite(price_sol) AND price_sol > 0
SETTINGS max_threads=.., ..., max_execution_time = <granted>, max_rows_to_read = 50000000,
         max_bytes_to_read = 2147483648, read_overflow_mode = 'throw'
```
* Lower bound: `AND slot >= F AND block_time >= toDateTime64(edge)` (`ch_bounds.rs:351-368`) when a lifecycle floor
  resolved and `CH_BOUND_RAW_READS` / `CH_BOUND_ATH` allow it. Upper bound: `AND block_time <= horizon`
  (`ch_bounds.rs:419-425`, `ath_raw_ceiling` `trade_backfill.rs:2934`) only for an old mint whose summary answered and
  whose floor is behind the horizon. The horizon is `max(now - 29 d, mv_created)`, or `backfilled_at - 29 d` when
  `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX` is set and valid (`:2800`).
* Caps: `ATH_RAW_MAX_ROWS` 50 M (`:3063`), `ATH_RAW_MAX_BYTES` 2 GiB (`:3067`), `throw`. Deadline = the caller's leftover,
  else `CH_QUERY_MAX_SECS` (60), and **refused when < 20 s** (`ATH_RAW_MIN_SECS`, `:3056`).

### 2.2 Trigger, frequency, dedup, retry
`seed_ath_from_history` is called **only** at the tail of `rebuild_counters_inner` (`:4753-4762`), with what is left of
the rebuild's deadline. It is not called when the rollup answered an authoritative zero (`served_zero`). `rebuild_counters`
has four callers:

| Caller | Line | Deadline | Notes |
|---|---|---|---|
| coverage queue `advance_coverage_work` | `trade_backfill.rs:9064` | none (60 s) | sources Boot / Served board snapshot / Viewer (`terminal::interest`, 16/sweep) / Fresh request (16/sweep) / Durable Redis pending (8/sweep), `:10690-10850`; settled stamp `SETTLED_TTL_SECS` = 86,400 (`:283`) |
| walk settle `rebuild_after_durable_coverage` | `:9457` | none | after a history walk; `coverage_complete = reached_birth` |
| history heal lane `heal_lane_tick` | `:10122` | none | after a heal finishes a mint |
| gap healer | `gap_heal.rs:7252` (`rebuild_counters_for_with_deadline`) | ~15 s | always below the 20 s floor, so the raw read is **`deferred`**, never issued |

The ladder (`:3859-4070`):
0. `ath_seed_skip` (`:3011`): skip when the card has a reset fence, or when it has `ath_history_seeded_at` and no history
   write is in the ch_bounds ledger after it (`last_written_at < stamp`, and the stamp is after `ledger_forgotten_upto`).
   **The stamp is in memory only** (the doc says "off the wire and out of the snapshot"), so every restart loses it for
   every card. Only `ath_history_seeded_ever` survives in the snapshot, and it just moves the read to the Recheck budget lane.
   The write ledger holds 16,384 entries (`ch_bounds.rs:1091`). When it overflows it publishes a forgotten-upto watermark
   (`:1126-1150`; on a full `clear` that watermark is **now**), and that voids every earlier stamp in one go.
1. D-single summary read (§5). `covered` stops here. Covered means the first candle is inside the horizon and within 1 h of
   the resolved lifecycle floor's birth (`summary_covers_floor`, `:2877`). In practice only mints born in the last
   ~29 days can be covered (unless the backfill stamp is set).
2. `uncovered`, `miss` or `error` goes to `ath_raw_gate` (`:3609`). It refuses as `deferred` (<20 s), as `over_cap`
   (Redis memo `st:indexer:ath_over_cap:{mint}`, 7 days), or as `budget_skipped` (per-UTC-day Redis
   `INCR st:indexer:ath_raw_budget:{fresh|recheck}:{day}`; 8,000 fresh, 2,000 recheck). Otherwise it issues B.
* Dedup is the in-memory stamp plus the 24 h coverage settle. Both are lost on restart. The budget and the over-cap
  memo are durable in Redis.
* Retry: a failed B (`error`) or an over-cap B leaves the card unstamped, and the next rebuild of that mint re-runs the
  ladder (over-cap is then refused by the memo). A failed **clean** read after B also sets `complete = false`
  (`:4040-4047`), so the card is left unstamped and the next rebuild issues B again. In prod that failure is only ~1 a day
  (`10-prom-outcomes.txt`: `history_seed,read_failed` = 1).

### 2.3 Use of the result
`best = max(summary_max, raw)`. If that would raise the card it is clean-checked (C single). Then
`registry.apply_ath_history_seed(mint, best, complete.then(stamp))` (`:4054`; `registry/mod.rs:19576`). This is a
raise-only max-merge onto `ath_price_sol` / `ath_market_cap_usd` on the RAM card. On a raise it fans out a
`MetadataUpdate` (Redis card / WS). On a complete answer it stamps the card.

### 2.4 Flags
`TERMINAL_ATH_SUMMARY_READ` (on; `=0` sends every seed to B as `miss`), `TERMINAL_ATH_RAW_BUDGET_PER_DAY` (8,000; recheck
= /4), `TERMINAL_ATH_SUMMARY_BACKFILLED_AT_UNIX` (unset ⇒ rolling 29-day horizon), `CH_QUERY_MAX_SECS` (60),
`CH_BOUND_RAW_READS` (off) / `CH_BOUND_ATH` (bound group), `REDIS_URL` (the ledger; fail-closed).

### 2.5 What changed 10-05 → 10-15 that touches B's call count
B's own text changed twice, so its normalized hash changed: `ca9940b34` (0159 dust/FDV in the candle expressions, after
the baseline) and `cfb573693` (`AND is_wash_dust = 0`, reached main 10-12 via #3371). Compare days by family, not by hash.
Causal candidates for 1,909 → 4,658 calls, in order of strength from the code:
1. **The exec-fee abort was switched off by `GLOBAL_FEES_EXACT`** (`4079f9580`, main via #3249 on 10-09; flag default
   OFF, `registry/gfee_card.rs:111-119`). At af9b3b44b, every rebuild with `coverage_complete && !served_zero` ran a
   full-history exec-fee raw scan before the seed, and **`return false` on a failed or raced read skipped the ATH seed**
   (af9b3b44b `rebuild_counters_inner`, the "Returning early also skips the price/ATH seeds" arms). The scan also used up
   the rebuild's time first. Under `GLOBAL_FEES_EXACT=1` (c59c2feb4 `trade_backfill.rs:5138-5145`) the scan does not run,
   so every coverage-complete rebuild now reaches the seed. The scan was deleted outright in `f9826e541`, which reached main
   10-16 via #3533, after the 10-15 data. *Check*: `st_indexer_exec_fee_rebuild_total{outcome="query_failed"}` and the
   `raced` total on 10-05, the gfee `Avoided::ExecFee` count on 10-15, and whether prod set `GLOBAL_FEES_EXACT=1`.
2. **Restarts.** Each deploy wipes every in-memory `ath_history_seeded_at`, so every rebuilt mint is read again. The
   coverage settle map is in memory as well. Count the st-indexerd restarts on 10-05 and 10-15. The 10-15 outcome mix shows
   `skipped_seeded` = 1,666 against `covered` = 25,160 and `uncovered` = 4,851: the stamp rarely saves a read.
3. More rebuild demand. Served, Viewer and Fresh sources scale with board and token-page traffic; heal and walk settles
   scale with history writes. This is not a code change, but it moves B one for one.
4. Not drivers: the clean check (`6320a09f6`) adds C reads but almost never un-stamps a card. The TRE-6074 cleanups
   (`246302c8a`, `87c9a07b1`) and the coverage cleanup (`78ffb8236`) all reached main **10-16**, after the 10-15 data.

---

## 3. Family C: the clean 1m candle peak (`clean_high`)

### 3.1 Builder, SQL, bound, settings
`crates/st-indexer/src/ath_clean_peak.rs:251` `clean_peak_sql_over(list)`. `list` is either the interpolated batch (`:233`)
or `?` (`:247`, bound three times at `:340-342`):

```sql
SELECT mint, max(if((supply <= 0 OR high * supply <= 1000000000.0) AND (ts < first_ts + 3600
        OR ((nb = 0 OR high <= 10.0 * nb) AND high <= 100.0 * mh)), high, 0.)) AS clean_high,
       max(high) AS raw_high, toInt64(toUnixTimestamp(min(ts))) AS first_bar, max(supply) AS supply_ui
FROM (SELECT mint, ts, high, supply,
        multiIf(summary_first > toDateTime(86400), least(min(ts) OVER (PARTITION BY mint), summary_first),
                card_created > toDateTime(86400) AND min(ts) OVER (PARTITION BY mint) > card_created + toIntervalDay(300), card_created,
                min(ts) OVER (PARTITION BY mint)) AS first_ts,
        greatest(max(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 15 PRECEDING AND 1 PRECEDING),
                 max(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 1 FOLLOWING AND 15 FOLLOWING)) AS nb,
        median(high) OVER (PARTITION BY mint ORDER BY ts ROWS BETWEEN 15 PRECEDING AND 15 FOLLOWING) AS mh
      FROM (SELECT b.mint, b.ts, b.bar_high AS high, s.supply, f.launch_ts AS summary_first, s.created AS card_created
            FROM (SELECT mint, ts, max(high) AS bar_high FROM pulse.candles_1m WHERE mint IN ({list}) GROUP BY mint, ts) AS b
            LEFT JOIN (SELECT mint, argMax(supply_raw, ver)/pow(10, argMax(decimals, ver)) AS supply, toDateTime(argMax(created_at, ver)) AS created
                       FROM pulse.token_card WHERE chain = 'solana' AND mint IN ({list}) GROUP BY mint) AS s ON s.mint = b.mint
            LEFT JOIN (SELECT ps.mint, min(ps.first_ts) AS launch_ts FROM pulse.mint_price_summary AS ps
                       WHERE ps.mint IN ({list}) GROUP BY ps.mint) AS f ON f.mint = b.mint
            WHERE isFinite(b.bar_high) AND b.bar_high > 0 AND NOT (<sentinel>)))
GROUP BY mint
```
**No time bound**: every retained 1m bar, 365 days, plus three window functions over all of them. It runs through
`guarded_query`, `Background`, with `max_execution_time = 10` (`READ_SECS`, `:88`) and a client timeout of 12 s. There is
**no row or byte cap**.

### 3.2 Triggers, frequency, dedup, retry
* **Floor lane** (`ath_candle_floor.rs:771-793`). After a D-batch answer, `needs_clean_check` (`:563`) keeps only the mints
  whose summary high would RAISE the card (`ath_price_sol` is `None` or lower). The clean read runs for exactly those mints,
  once per drain tick that has any. **On failure the WHOLE batch is requeued** (`requeue_into`, `:266`, `:789`). That
  includes the mints that needed no clean read. Their `attempts` and `due` stay unchanged, and **no age bound is checked**:
  `settle_read`'s 7-day expiry runs only after a successful read. So a batch whose clean read keeps timing out is retaken
  **every 5 s tick, indefinitely**. Each pass costs one D-batch and one C-batch read. `take_from` (`:250`) takes the first
  500 due mints in HashMap iteration order, so the same poison batch tends to come back each time. Prod on 10-15:
  `st_indexer_ath_peak_refused_total{path="candle_floor",reason="read_failed"}` = **2,590** mint-failures/day
  (`10-prom-outcomes.txt`), against `unsupported` = 122.
* **History seed** (`trade_backfill.rs:4024-4048`): runs when `best > 0 && card.ath_price_sol.is_none_or(|p| p < best)`,
  once per seed that would raise. There is no separate dedup: it follows B's and D-single's cadence.

### 3.3 Use
`judge` / `judge_counted` (`ath_clean_peak.rs:166`): **Supported** (within 0.5 %) ⇒ use the candidate. **Unverifiable** ⇒ use
the candidate. That covers a mint with no retained bar, and a summary history more than 1 day older than the first retained
bar while the candidate is under the FDV ceiling and above every retained bar. **Unsupported** ⇒ use the clean max.
**NoCleanBars** ⇒ raise nothing. The result feeds `seed_ath_from_history_price` (floor) or `apply_ath_history_seed` (seed),
both raise-only on the RAM card, with fan-out on a raise.

### 3.4 History (introduced since 10-05)
`6320a09f6` (10-05 12:32, "refuse ATH peaks no clean candle backs") **introduced family C** in both the floor and the
seed, along with the one-time back-fill. It reached main via `#3132` merge `4f7b60613` → main **#3290 `34c733a7b`
2026-10-10 09:14**. It was not in af9b3b44b. Follow-ups (all 10-05, the same train): `c284e2393` docs; `dbb2c1efa`
Unverifiable for highs older than the retained bars, plus the back-fill marker only after notes; `1aec91e52` a high that a
retained bar reaches is judged regardless of summary age; `f2b0f189d` launch hour from the all-time first candle (**adds the
`mint_price_summary` subquery**); `b91a63e82` / `343f70507` alias the summary subquery `ps` (so it does not textually
match the seed's summary read); `340b45087` launch no later than `token_card.created_at`; `99b99bd18` the final `multiIf`
(creation counts only when the first bar is >300 days after creation).

---

## 4. Family D-batch: floor-lane summary read (`ath_candle_floor`)

### 4.1 SQL / settings
`ath_candle_floor.rs:521` `floor_sql`:
`SELECT mint, max(ath_high) AS max_high, toInt64(toUnixTimestamp(min(first_ts))) AS history_from FROM pulse.mint_price_summary WHERE mint IN (...) GROUP BY mint`.
Up to `BATCH` = 500 mints. `guarded_query`, `Background`, `max_execution_time = 10` (`READ_SECS`), client timeout 12 s,
no row cap. It is a point lookup per mint, so it is small.

### 4.2 Trigger, dedup, retry
* Lane: `ath_candle_floor::start` (`:837`). Boot spawn, unless `ST_ATH_CANDLE_FLOOR` is `0/false/off` (default ON, `:828`).
  Each `TICK` (5 s): load the Redis mirror, run the one-time back-fill, sync the mirror, then `drain_once` (`:728`). Nothing
  runs while the SOL/USD oracle is cold. The maximum is 17,280 ticks a day, and prod shows ~15 k calls, so **some mint is
  due on almost every tick**.
* Who notes mints (`note_converted`, `:171`; in-memory pending set capped at 200 k, mirrored in Redis hash
  `ath_candle_floor:pending`):
  1. `registry/mod.rs:19850` `raise_ath_on_candle_basis`, on a card's **first candle-basis peak while it holds any USD
     peak**: `needs_floor = ath_price_sol.is_none() && ath_market_cap_usd.is_some()` (`~:19826`). That includes a
     **provisional** peak. `bump_ath_unfenced` (`registry/mod.rs:~35220`) sets a provisional `ath_market_cap_usd` from
     whatever MC the card held (create, genesis, migration), so in practice **every new token is noted at its first priced
     fill**. Prod counter `st_indexer_ath_provisional_peak_ignored_total{source="live_fill",gap="within_10x"}` = 67,659 on
     10-15. Each of those is a floor note. This path predates the baseline (`63c46883b`, 10-04).
  2. `registry/mod.rs:19728`: a PARTIAL history seed that ignored a provisional peak.
  3. `registry/live_retract_card.rs:252`: a live retraction that lowered the ATH.
  4. The one-time back-fill (`run_backfill`, `:665`), guarded by Redis `ath_candle_floor:backfill_v1_done`. It reads 0 on
     10-15.
* Dedup: one pending entry per mint. A **successful** read settles every answered mint (it is removed from the hash). A mint
  with no summary row is retried 6 times on consecutive ticks, then with doubling backoff up to 1 h, for at most 7 days
  (`FAST_ATTEMPTS`, `MAX_BACKOFF`, `MAX_UNANSWERED_AGE`, `:111-116`). A **failed** D or C read requeues the batch with no
  backoff and no age bound (§3.2). Boot restores the mirror with `attempts = 0` and `due = now`.

### 4.3 Use
Answers go through `apply_checked_floor` (`:588`) → `seed_ath_from_history_price` (raise-only, RAM card, fan-out).

### 4.4 History
Lane and D-batch were already at af9b3b44b (TICK 5 s, BATCH 500). `6320a09f6` (main 10-10) added the C call inside
`drain_once` and the "failed clean read ⇒ requeue batch" arm. `dbb2c1efa` / `1aec91e52` changed the back-fill ordering and
the judge.

## 5. Family D-single: seed summary read (`ath_seed`)
`trade_backfill.rs:3664` `summary_peak_sql`:
`SELECT max(ath_high) AS max_high, toUnixTimestamp(min(first_ts)) AS min_ts_unix FROM pulse.mint_price_summary WHERE mint = ? SETTINGS ... max_execution_time = 5, max_rows_to_read = 4000000, max_bytes_to_read = 536870912, read_overflow_mode = 'throw'`
(`ATH_SUMMARY_MAX_SECS` / `_ROWS` / `_BYTES`, `:3642-3651`). It runs once per seed that is not skipped (≈ 37 k calls a day
matches `covered + uncovered + miss + over_cap + deferred` ≈ 37 k on 10-15). It is only the first rung of B (§2.2). A
sentinel peak is treated as no row.

---

## 6. Commit log af9b3b44b..ebd949373 for these paths

`ath_candle_floor.rs`: `6320a09f6` (C in the floor and the one-time back-fill), `dbb2c1efa` (back-fill marker after all
notes; Unverifiable older highs), `1aec91e52` (a retained-bar-reached high is judged strictly).

`ath_clean_peak.rs` (new file): `6320a09f6` (created), `c284e2393` (docs), `dbb2c1efa`, `1aec91e52`, `f2b0f189d` (+summary
subquery), `b91a63e82` (alias `ps`), `343f70507` (test pin), `340b45087` (+`created_at` cap), `99b99bd18` (final `multiIf`
launch rule). All reached main on 10-10 (#3290).

`fanout/data_quality.rs` (new file): `3027b7ef9` (lane created, `candles_1m` only, batched ≤500), `685099e9d` (sweep off async
workers), `952b2ffa3` (tests), `830855751` (**+summary UNION, `first_ts`, coverage rule; supervised lanes**), `5ad36234b`
(per-source sentinel `maxIf`), `059687549` / `385b56e0c` / `c7f6bdd46` (frame and page handling), `d6b0ce53c` (r3 curve rate),
`56907bd03` / `013970869` (program-watch family). Reached main on 10-09 (#3275).

`trade_backfill.rs` (≈60 commits; the ones that touch the ATH seed or its reachability):
* `6320a09f6`: clean check before `apply_ath_history_seed` (adds C single; a failed clean read leaves the card unstamped).
* `ca9940b34` (0159) and `cfb573693` (0166, `is_wash_dust = 0`): change B's SQL text, so its hash changes.
* `4079f9580` (#3249, main 10-09): under `GLOBAL_FEES_EXACT` the exec-fee raw scan, and its `return false` before the seed,
  are skipped.
* `54a2a77bd` / `2555e624a` (exact counters, main 10-08): an exact-owned card skips the counter apply, but the seed still
  runs.
* `7184252dd` / `230247ab1` / `b07934634` (CH_ZERO_EXACT, default off): a served zero returns before the seed.
* `278db4ba2` / `872357eaf` (main 10-12): quote-asset cards are live-only, with no pool walk.
* `f9826e541` (main **10-16** #3533): exec_fee deleted outright. `78ffb8236` / `62551da22` (main 10-16): coverage cleanup.
  `246302c8a` / `87c9a07b1` (main **10-16** #3555): forced post-write verification and CARD_COUNTERS_EXACT removed. These
  are not in the 10-15 numbers; they apply from now on.
* The rest (TRE-6026 side fills, TRE-6190 R4 pool-gate, CPI recovery, gfee archive backfill) do not touch the seed.

`ch_shapes.rs`: no ATH changes in range (counters, cohort and gfee shapes only). `st-common/src/data_quality.rs`: `0ae71018d`
(contract, including `ath_out_of_range`), `287b45af2`. `st-botd/src/bot_decision.rs` does not exist. The decision code is
`crates/st-sniper/src/bot_decision.rs`.

**Answers:** family C was introduced by **6320a09f6** (prod 10-10). Family A, including its batching, was introduced by
**3027b7ef9**, and its current UNION shape by **830855751** (prod 10-09). The B call rise has no single new caller. It
follows from more rebuilds reaching the seed: `GLOBAL_FEES_EXACT` removed the exec-fee early return
(`4079f9580`, if the flag is on in prod), the in-memory stamp is lost on each restart, and rebuild demand grew.

---

## 7. Metrics (Prometheus) for outcome rates

| Metric | Labels | Path |
|---|---|---|
| `st_indexer_data_quality_ath_lane_total` | `outcome` = ok / error / timeout / no_client / skipped_empty | A |
| `st_indexer_data_quality_flag_total` (`reason="ath_out_of_range"`) | reason, surface, status | A outcome |
| `st_indexer_data_quality_lane_restarts_total` | lane = venue_sampler / ath_lane | A |
| `st_indexer_ath_seed_total` | `source` = summary / off, `outcome` = covered / uncovered / miss / error / skipped_seeded / skipped_reset / deferred / budget_skipped / over_cap | D-single, B gate |
| `st_indexer_ath_raw_read_total` | `result` = ok / over_cap / error | B issued (sum = uncovered + miss + error) |
| `st_indexer_ch_raw_read_total{shape="ath_max_price"}` | shape, bound label | B |
| `st_indexer_ath_ledger_failures_total` | op = budget / over_cap_read / over_cap_write, kind = timeout / error / unavailable | B gate |
| `st_indexer_ath_peak_refused_total` | path = candle_floor / history_seed, reason = unsupported / no_clean_bars / read_failed | C outcomes (`read_failed` counts per mint) |
| `st_indexer_ath_provisional_peak_ignored_total` | source = live_fill / history_seed, gap = over_10x / within_10x / unpriced | floor-note rate (live_fill ≈ notes) |
| `st_indexer_ath_floor_backfill_noted_total` | none | one-time back-fill |
| `st_indexer_history_rebuild_total` | lane = trade_backfill, outcome = done / deadline / failed | seed call volume |
| `st_indexer_exec_fee_rebuild_total` (at af9b3b44b) | outcome incl. query_failed | pre-change seed suppression |

The floor lane has **no counter** for drains, answered, retried or requeued mints. Those appear only in `info!` / `warn!`
logs under `target="ath_candle_floor"`: "converted legacy ATHs floored ...", "floor read failed / timed out; batch
requeued", "clean candle read failed; batch requeued".

---

## 8. Coverage ("complete since birth" vs "since X") and bots

* **Seed**: "complete" is a per-card in-memory stamp, `ath_history_seeded_at` (unix second), plus `ath_history_seeded_ever`
  (snapshot). Complete means either `covered` (summary first candle inside the horizon and ≤1 h after the lifecycle-floor
  birth) or a successful raw read from the lifecycle floor. Anything else is a **partial** seed: applied raise-only, never
  stamped. The "since X" horizon is `ath_summary_horizon_unix`; it is internal and not exposed.
* **Clean check**: `Unverifiable` = history older than the retained 1m bars (`OLDER_HISTORY_SLACK_SECS` 1 day).
* **Data quality**: "COVERING" = first candle (either store) ≤ anchored `created_at` + 3,600 s. When it fails, the ATH check
  is skipped (unknown, never a reason).
* **Wire**: no coverage or completeness field reaches bots. `SignalsStateCore` carries `ath_market_cap_usd`, and data
  quality carries `untrusted_fields: [ath]` only when `ath_out_of_range` fires.
* **Bots** (`crates/st-sniper/src/bot_decision.rs`): `drawdown_from_ath_bp` (`:1600`) returns `None` when ATH or MC is
  unknown. The entry gate `push_entry_ath_drawdown_gate` (`:1629`) then **SKIPS** ("ATH unknown") and the A1 drawdown exit
  is skipped. `apply_data_quality_gate` (`:1218-1255`): when `ath_untrusted()`, every gate in `ATH_GATES = ["entry_ath_drawdown"]`
  (`:1207`) is forced to FAIL, and an `ath_out_of_range` Blocked verdict also fails the data-quality row. So an unknown ATH
  passes, an implausible one blocks, and an incomplete history is treated as known.
