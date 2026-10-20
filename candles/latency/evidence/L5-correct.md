# Lane L5: candle correctness, re-check and beyond (prod, 2026-10-20 07:50 to 08:40Z)

Raw queries and outputs: `L5-correct.txt` (same folder). Every data read was `--readonly 1`, `max_execution_time=60`, `max_memory_usage=4e9`, one at a time, EXPLAIN ESTIMATE first. Slot bounds from `pulse.slot_expected` (10-19 00h 458,625,972; 10-19 12h 458,825,375; 10-20 00h 459,023,915).
One limit breach: the `sol_usd = 0` scan of 10-19 was not estimated per day (the 2-day estimate was 26.8 M; 10-19 alone is about 21 M). It returned in time.
Code read at backend `97913ebbf`, FE `eb0431013`. Two Explore sub-lanes read code for sections 3 and 5 to 6; their file:line claims are marked CODE.

Labels: MEASURED, CODE, INFERRED, ESTIMATE, UNKNOWN.

## 1. Known issues today

| ID | State 10-19 | State today | Label |
|---|---|---|---|
| K1 10-10 hole | 1,429 failed, 1,429 without candles | **Same: 1,429 failed, 1,429 without candles.** No new `failed` rows on any day 10-08..10-19. Repairs for 10-11..10-19 are all `done` (640 to 1,043 mints a day). | MEASURED |
| K2 10-16 lost folds | 4 min short, 10,626 trades | **Same:** 4 minutes short, 1 minute over, 10,626 net (0.1035 %). Not repaired. | MEASURED |
| K3 10-18 sol_usd = 0 | 4,961 USD buckets unpriced | **Same: 4,961.** No new `sol_usd = 0` rows on 10-19 or 10-20 (0 rows). | MEASURED |
| K6/K7 double count, no un-fold | | No new double count: 0 minutes over on 10-19 and 10-20. | MEASURED |

## 2. New checks

| # | Check | Sample | Mismatches | Verdict |
|---|---|---|---|---|
| 1 | Raw trades vs `candles_1m` count per minute, all mints | 10-19 00-12h (7,926,622 trades), 10-19 12-24h (10,637,930), 10-20 00:00-07:40 (5,020,266) | 0 short, 0 over | clean |
| 2 | USD vs SOL 1s bucket parity | 10-19: 7,015,920 buckets; 10-20: 2,059,653 | 0 missing, 0 count, 0 unpriced | clean |
| 3 | Restart 10-20 06:04Z: per-minute trades 05:50-06:20 | 30 minutes | no dip (7,929 to 12,184 / min) | clean. Loss-floor heal at 06:07:56 landed 1,145 rows late; folds are in candles (check 1) |
| 4 | Bucket alignment (`toStartOfInterval`, server tz) | constants | none | UTC, all 14 widths divide 86,400, so epoch-aligned. 1D returns DateTime UTC. `from` aligned down, floors aligned up (CODE `candles.rs:1224-1237`, test `:6791`) |
| 5 | API SQL (1m rung, main-pool projection) vs raw recompute, 5 top mints, 10-19 00-12h | 1H 40 bars, 5m 478, 12H 4; 15S from `candles_1s` 8,800 | 0 open/high/low/close/volume/count | clean |
| 6 | Same, 150 random mints with ineligible trades, 10-19 00-12h | 1H 244, 5m 495, 1m 1,160, 30S 1,881 | 1,244 trades (1.3 %) and 257 minutes missing from stored side in the first runs; 0 after 07:57:30 | **new defect N1 (repair window)**, else clean |
| 7 | Quote rung `candles_q_1s` vs `candles_1s` trades per (mint, s) | 10-19, 1,046,094 quote buckets | 0 quote-only, 0 quote > SOL, 240 quote < SOL (310 trades, 0.014 %) | expected (rows without `quote_usd`/`sol_usd`) |
| 8 | Mini charts | code | | same fetch and SQL as the main chart, MV only, no live tail (CODE `mini.rs:19-52, 339-348, 459-463`). So check 5/6 covers its bars. |
| 9 | Ineligible share hidden from main-chart volume | 10-19 all mints | 50,650 trades (0.27 %), 159,329 SOL (1.12 % of volume) | by design (dust pools, 10x exec guard, notional cap, `ohlc_main = 0`) |
| 10 | `trades_unpriced` per day | 10-12..10-19 | 0.93 to 1.23 M rows/day (about 5.5 % of trades) | see N2 |
| 11 | `slot_missing_rows` written off | 10-01..10-16 | 10-13: 70 slots, 3,667 rows; 10-16: 442 slots, 2,798 | inspected 10-13: landed counts normal (1,957 vs ~2,100 neighbours), `expected_rows` doubled (3,785 vs ~2,000). Accounting artifact, not loss (INFERRED) |
| 12 | `pg_pulse_parity` (user fills absent from `pulse.trades`) | 10-18, 10-20 | 1 of 5, 1 of 17 | see N4 |
| 13 | Gap heal outcomes 10-13..10-20 | 300+ ranges | 0 unfetchable; all resolved | heal works; but late rows up to 20 h (10-19 10:19 range re-healed 10-20 06:09, 22 rows) |

## 3. History/live boundary

All CODE from a sub-lane read (`rb` = `terminal/room_bars.rs`, `rs` = `terminal/room_seed.rs`). Not run against data.

* The room seam is a time cut, not a key match. The fold skips trades before each lane's `fold_from` (rb:1394). The seed reads end at `plan.hi`, the largest `fold_from` (rs:102-129, 164). `fold_from` = room creation + 5 s, rounded up to min(res, 60) (rb:731).
* The straddle bucket (lanes coarser than 1m) is seed prefix [bucket start, `fold_from`) plus the fold, summed (`join`, rs:260-300). Open comes from the prefix, close from the tail. Until a prefix exists, the fold part is withheld (rb:1766).
* HTTP `/candles`: a room or memory bar can only win a bucket that is not final (live_tail.rs:126). It REPLACES the ClickHouse row when its trade count is greater or equal (live_tail.rs:130). Final buckets are always ClickHouse's. No summing, so no double count there.
* `finish_served_candles` (http_server.rs:1036) runs: drop carried bars, merge memory tail, merge room tail, count trim, bridge plus OHLCV guard, provisional marking.

| Scenario | Guarded? | Outcome |
|---|---|---|
| Trade in ClickHouse and also folded live | yes, time cut | no double count (CODE) |
| Late fill older than `fold_from` after the seed | seed re-read every 1 s then 10 s until `complete_to >= hi` (rs:129-136); bars stay provisional (rb:1780) | heals |
| Late fill for a closed bucket | dropped from fold, reloaded once final, or `bar_reset` if already sealed (rb:1405-1412) | heals |
| Phantom retract, mailbox drop | `revise_as` reloads from ClickHouse (rb:866) | heals |
| Trade stamped at or after `fold_from` but delivered before the room existed (block-time skew over 5 s) | no guard found | room confirms a short final bar; stays wrong in live frames until refresh (INFERRED) |
| Same trade delivered twice to the room (fork twin, replay) | no bar-level dedup | double count in the live bar until reload, unless upstream stops it (INFERRED, upstream not checked) |
| Room bar with equal count but arrival-order open/close | replace rule is `>=` | can replace a correct ClickHouse bar in a non-final bucket with arrival-order open/close (INFERRED) |
| Bridge (F-199) | `BRIDGE_TOLERANCE_REL = 1e-3` (rb:260-325) | rewrites open and widens high/low of real bars, final ones included, about 1 in 10^4 bars by its own comment. Skips the first bar of a response, so the same bar can differ between two paged responses (INFERRED) |

The straddle bucket is never served as final from a seed that is not exact (rb:1780). HTTP bars that end after `complete_to` are flagged provisional (live_tail.rs:170).

## 4. New defects

### N1. A repair batch blanks the day for its mints for about 1 to 2 minutes (MEASURED + CODE)

* Mechanism: `candle_repair.rs` deletes each rung (`DELETE ... WHERE mint IN (256 mints)`), then re-inserts `candles_1s` (cascade rebuilds `candles_1m`), then quote and USD. Readers in between see no rows for those mints on that day. The ring and coalescer are fenced; the edge cache is not (`candle_repair.rs` header: "viewers converge within its s-maxage", default 60 s).
* Size: batch at 07:55:22Z: `candles_1m` DELETE done 07:55:29, `candles_1s` re-insert done 07:56:09, `candles_usd_1s` 07:57:02 (query_log). So about 40 s blank on SOL 1m, about 95 s on USD 1m, plus up to 60 s edge cache. My reads at 07:55:30 to 07:57:01 saw 1,244 of 97,403 trades (1.3 %) missing for the 150-mint sample. Batches run every ~15 min from 05:21Z (10 batches seen 05:21-07:55 on 10-20), so each day's repaired mints (640 to 1,043) each get one blank window. A chart opened then for a multi-day range shows a hole for that day, since other days are non-empty and the raw fallback does not fire (INFERRED).
* Confidence: high for the window, medium for user impact (needs a viewer at that minute).
* Regression SQL (run during a batch; expected 0):
```sql
SELECT q.mint, countIf(c.n = 0) missing FROM
 (SELECT mint FROM pulse.candle_repair_queue FINAL WHERE day = toYYYYMMDD(today() - 1) AND state != 'done') q
 LEFT JOIN (SELECT mint, count() n FROM pulse.candles_1m WHERE toYYYYMMDD(ts) = toYYYYMMDD(today() - 1) GROUP BY mint) c ON q.mint = c.mint
GROUP BY q.mint HAVING missing > 0
```
and the timing from `system.query_log` (`DELETE FROM pulse.candles_1m` to the next `INSERT INTO pulse.candles_1s` QueryFinish).

### N2. Exotic-quote trades never reach candles (MEASURED + CODE)

* Mechanism: a trade whose quote has no SOL/USD conversion goes to `pulse.trades_unpriced` (`reason = 'exotic_quote'`, mostly detail `quote_unpriced`). The only way back is the hand-run `unpriced_reprice --apply` binary (CODE `bin/unpriced_reprice.rs:1-5`).
* Size 10-19: 76,595 trades on 2,928 mints. 1,306 of those mints have no candles at all that day (15,211 trades); the other 1,622 lose 61,384 trades, 6.4 % of their candle trades. The biggest quote is `3NZ9JMVB...qmJh` (30,233 trades, 317 mints), which is itself the 3rd most traded mint of the day and has SOL candles, so it is priceable. WLFI-like `WLFinEv6...` 4,520. Also `unrouted` pumpswap 56 trades, 22 SOL.
* Dust (993 k rows, 209 SOL) is by design.
* Confidence: high on counts; medium on whether 3NZ9 "should" be priced at those times (the oracle may lack its USD price).
* Regression SQL:
```sql
SELECT quote_mint, count() n, uniqExact(mint) mints FROM pulse.trades_unpriced FINAL
WHERE toYYYYMMDD(block_time) = 20261019 AND reason = 'exotic_quote' GROUP BY quote_mint ORDER BY n DESC LIMIT 10
```

### N3. Market cap uses today's total supply for every bar; FE invents 1e9 for AMM natives (CODE)

* FE multiplies each bar by one `supply` (`pulse-candles.ts:413-431`). It is the card's current TOTAL supply (`registry_supply.rs:25-31`), so a burn or mint rescales all history.
* Backend `mc_supply_denominator` (`registry/mod.rs:36720-36775`): `dex_real_supply`, else None for unknown or AMM-native, 2B for Mayhem, else 1e9. DBC keeps 1e9 until resolved although real DBC supply runs 7.3 M to 100 B. A stale Mayhem floor is only labelled.
* FE `supplyFromCard` (`terminal-token.ts:274-291`, verified) returns 1e9 for any known source when `dex_real_supply` is missing, including AMM natives where the backend says None. So the chart can show a market cap the header refuses.
* Refresh: T1 visible every 10 min, T3 traded-24h every 6 h; the enqueue is `try_send` into 4,096 and drops when full (`registry_supply.rs:18-53`).
* Size: UNKNOWN (needs a registry count of cards with no `dex_real_supply` by source).

### N4. Platform users' own fills missing from `pulse.trades` (MEASURED)

* `ingest_breaks` J5: 10-18 1 of 5, 10-20 1 of 17 confirmed user fills absent (`4m9jghNJ...`, `2YG4AKTj...`). Not in `trades_unpriced` either (10-17..10-20). Open, unhealed.
* Size small (2 fills), but these are the user's own trades, so their chart and PnL markers miss them. Cause UNKNOWN.
* Regression: `SELECT detected_at, expected, landed, detail FROM pulse.ingest_breaks FINAL WHERE kind = 'pg_pulse_parity' AND status = 'open'`.

### N5. Late heal rows up to 20 h (MEASURED, by design but unbounded)

* 10-20 06:09 a restart re-queued the 10-19 10:19 range and 22 rows landed new, 20 h late; 06:25 one more. Folds are correct in ClickHouse, but any client or edge cache holding 10-19 bars was wrong for 20 h. Loss-floor heals ("trades lost before durability") landed 520 rows on 10-19 and 1,145 on 10-20, minutes late.

## 5. Silent-loss paths (CODE, sub-lane)

* Dropped live `try_send` calls `note_dropped(slot)`; the healer queues `[floor, floor + 50k]` (`gap_heal.rs:9110-9160`). Not covered: slots past `GAP_HEAL_MAX_REGRESSION_SLOTS` (warn only), `GAP_HEAL_QUEUE=0`, old-partition shed rows (`note_historical_dropped`, backfill probes only), non-trade tables (no frontier), confirmation-gate abandoned rows (no `note_dropped`). Writer drops at shutdown not checked.
* Metrics exist (`st_indexer_watermark_loss_floor_total{outcome}`, gap queue ranges by source, `st_indexer_ch_rows{outcome="dropped"}`, `st_indexer_store_rule_refused_total`); not read (no Prometheus in this lane).
* Exclusions: dust under $0.10 (or 0.0006 SOL on a cold oracle) leaves candles entirely, volume included; side pools excluded (re-admitted only by a later `Main` verdict, and MVs never un-fold); quarantine (`exec_disagrees`, `implies_impossible_fdv`) makes a fill volume-only in the store but the main-pool projection then drops it from bar volume too (check 9: 1.12 % of SOL volume).

## 6. Not measured

* Live tail and room merge in practice (no room access); section 3 is code only.
* Prometheus drop and heal counters.
* Market-cap supply errors in data (registry not in ClickHouse).
* 1D bars over a full day vs raw (a full-day raw read is over 20 M rows); 12H bars were checked instead, and 1D only changes the interval.
* Cause of N4.
