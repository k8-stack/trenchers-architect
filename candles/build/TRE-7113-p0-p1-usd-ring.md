# TRE-7113 phase 0 + phase 1 · Chart read labels, USD windows through the ring

**Answer.**
- **Phase 0, st#3959** (draft to `dev`): every accepted `/terminal/{mint}/candles` request now carries `caller` (`open` / `catch_up` / `scroll_back`) and `warm` (`0`/`1`) on `st_http_candles_total` and on the ClickHouse `log_comment` of every chart read it runs (`shape=chart_1s lane=interactive caller=open warm=1`). Measurement only. Settles H4 and U2 after deploy.
- **Phase 1, st#3962** (draft to `dev`, independent of #3959): `?unit=usd` WINDOW reads go through the closed-candle ring (`RingUnit::Usd`) and the coalescer, like SOL. Count pages stay direct. Fenced to windows at or after `owned_from` (prod 2026-10-06 00:00Z) with `complete_to` proven.
- **Expected effect is modest (ESTIMATE).** At 10-24 traffic the 1S USD statement is 25,672 calls / 0.101 TB. A partial hit still sends one (tail) statement, and bytes per call are part-bound (§13.6), so a tail saves about half the bytes, not 90 %. A full hit sends none. With the SOL ring's current partial-hit share (37 %, MEASURED below) USD drops to ~0.08 TB/day; at the 10-16 share (86 %) ~0.06 TB/day. Calls/day fall only by the full-hit share. The big USD cut already came from the FE (fe#9326/9327, §15).
- Nothing needs Anand's decision. Merges are Anand's.

## 1. Before numbers

| What | Value | Label |
|---|---|---|
| 1S USD statement (hash `1257712733717235287`, `pulse.candles_usd_1s`), 10-24 | 25,672 calls, 0.101 TB | MEASURED (brief, `system.query_log`) |
| 1S requests by `source`, last 24 h to 10-25 ~10:40Z | `usd` 24,118 · `mv` 16,599 · `mixed` 10,018 · `page` 529 · `raw` 242 · `none` 55 · `error` 52 · `ring` 2 | MEASURED (`increase(st_indexer_candles_request_duration_seconds_count{resolution="1S"}[1d])`) |
| SOL 1S ring partial-hit share | 10,018 / (10,018 + 16,599) = 37.6 % | MEASURED (was 86 % on 10-16) |
| Ring bytes | peak 9.0 MB per pod over 1 d; cap pinned 64 MiB in prod | MEASURED (`max_over_time(st_indexer_candle_ring_bytes[1d])`, `_cap_bytes`) |
| Ring entries | peak 953 | MEASURED |
| USD `owned_from` (R7) | 2026-10-06 00:00Z: `candle_q_live_from` 1791244800, `candles_usd_1s_mv_created_11326724497023728938` 2026-10-05 08:24:03 → next midnight = pin | MEASURED (prod `pulse.ingest_pins`, read-only) |
| Caller / warm split | UNKNOWN (no label: H4) | settled by phase 0 |

## 2. Phase 0 (st#3959, branch `perf/tre-7113-p0-candle-labels`)

**Cause.** H4: no metric or `log_comment` separated warm prefetches from real opens. The phase 3 burst of 10-25 07:25Z (2,400 mints of non-warm SOL reads in 10 minutes) could not be attributed.

**Fix (CODE).**
- `terminal/candles/read_tag.rs` (new): a tokio task-local `Cell<Option<CandleReadTag>>`. `handle_candles` runs its body in the scope; once the request is accepted it sets `caller` = `candle_request_caller` with the warm short-cut OFF, and `warm` = the `warm=1` flag. A task-local because a read passes through the ring, coalescer and MV ladder before the one bind site; the coalescer runs the leader's read in the leader's task (moka `try_get_with`), so a joined read is billed to the leader.
- `candles.rs` `chart_query` (used by `bind_candles_query`, carry-close, trades-exist): appends `caller=<c> warm=<0|1>` to the `log_comment` only inside a scope. Room seeds, ring hydration, mini charts and the parity lane keep the bare comment byte for byte.
- `st-common`: `st_http_candles_total{unit, caller, warm}`, 18 series armed at 0, `http_candles_count(unit)`.
- Cannot do in the backend: tell the FE USD companion from a direct USD request (no marker from the FE; a new query parameter splits the edge cache key).

**Invariants kept.** No behaviour change. Fixed `&'static str` tokens only, so no mint/window reaches a label or a comment.

**Tests.** `read_tag::tests` (tokens, scope lifetime, the comment reaching the statement through a wiremock ClickHouse, bare comment outside a scope); `should_count_charts_by_caller_and_warm`.

**After (how measured).**
```sql
SELECT extract(log_comment,'caller=(\\w+)') c, extract(log_comment,'warm=(\\d)') w,
       count() calls, round(sum(read_bytes)/1e12,3) tb
FROM system.query_log WHERE event_date = today() AND type='QueryFinish'
  AND log_comment LIKE 'shape=chart_1s%' GROUP BY c, w ORDER BY tb DESC
```
`c = ''` is the non-HTTP reads (room seeds). Prometheus: `sum by (unit, caller, warm) (increase(st_http_candles_total[1d]))`.

## 3. Phase 1 (st#3962, branch `perf/tre-7113-p1-usd-ring`)

**Cause.** H1: `serve_usd_candles` called the driver directly: no ring, no coalescer. Every 1S USD window read all 1,500 buckets.

**Fix (CODE, dev `b3eef62e2`).**
1. `candle_ring.rs`: `RingUnit { Sol, Usd }` in `RingKey`. `get`/`fill` are unchanged SOL wrappers over `get_unit`/`fill_unit` (keeps the seeds agent's and hydration's call sites untouched).
2. `candles.rs`: `fetch_usd_candles` runs the same `build_usd_candles_sql` through `run_candles_query` (coalescer) then `keep_priced_usd_bars`; `fetch_usd_read` wraps it as a `CandleRead` on the MV arm. `candle_read_path` names `usd_1s` / `usd_1m` (arm `Mv`), so USD reads now appear in `st_indexer_candle_reads_total` and never as `trades`.
3. `http_server.rs` `serve_usd_via_ring`: full hit = RAM (`source="usd_ring"`); partial hit = read `[split, to)`, `splice_decision` with the word re-read after the await, extend the entry (`usd_mixed`); miss = read and fill (`usd`). `CANDLE_SOURCES` gains `usd_ring`, `usd_mixed`.
4. USD-only fence `usd_ring_admits(count_mode, lo, owned_from, complete_to)`: window mode, `complete_to` proven, `lo >= owned_from`. The ring context's settle uses the `complete_to` the handler sampled before the read (the one the response echoes).

**Invariants kept.**

| Invariant | Why it holds | Proof |
|---|---|---|
| A shown bucket is the stored bucket | F3 is per mint and covers both units. Writers of a USD bucket in an owned day: live flush and old-partition lane (USD MV folds the same `pulse.trades` INSERT; `persistence/clickhouse.rs` arm sites), WAL replay (`ch_wal.rs`), candle repair (USD delete + reinsert, incl. repricing unpriced USD bars from `sol_usd_minute`; arm before `store.publish`). The owner backfill arms none and is refused for days `>= owned_from`; the fence excludes those days. Retraction never changes stored rows. TTL drop moves `usd_from`, which bounds the window. | `should_drop_cached_usd_bars_when_a_writer_changes_them` (revised + repriced bucket), `should_not_serve_or_fill_while_a_write_is_in_flight`, `every_usd_writer_arms_the_history_fence` (source pin), ring tests `a_history_write_invalidates_the_usd_entry_too`, `a_write_during_a_usd_read_refuses_the_fill` |
| After `complete_to` always fresh | Stored buckets are `< min(now-90, complete_to)` | `should_read_every_bucket_after_complete_to_fresh` (late fill at now-300 with complete_to now-600, no fence, served on next read), `the_usd_entry_never_holds_the_unsettled_edge` |
| USD is trade-time USD | Same rung rows, same SQL, `keep_priced_usd_bars` is per bucket so prefix + tail = whole | `should_serve_usd_bars_identical_to_the_direct_read` (whole `Candle` equality on miss, partial, full hit; tail-only statement; zero statements for a settled window) |
| SOL and USD never mix | Separate `RingKey.unit` | `units_are_keyed_separately` |
| Warm prefetch earns no RAM | hot gate = `is_viewing` | `should_not_fill_for_a_mint_nobody_views` |

**Memory.** Peak 9.0 MB of 64 MiB; a second 1S entry (~132 KB) per viewed mint fits (MEASURED + INFERRED).

**After (how measured).**
- R1: `sum by (source) (increase(st_indexer_candles_request_duration_seconds_count{resolution="1S",source=~"usd.*"}[1d]))`. Target: `(usd_ring + usd_mixed) / all usd*` close to the SOL `mixed / (mixed + mv)` share (37.6 % now).
- `system.query_log`, 1S USD statement: the SQL text is unchanged, so hash `1257712733717235287` should hold (verify; if it moved, filter `tables` has `pulse.candles_usd_1s` and `log_comment LIKE 'shape=chart_1s%'`). Calls/day and TB/day vs 25,672 / 0.101 TB (10-24). Expect read_rows per call to fall on tail reads.
- `st_indexer_candle_reads_total{path="usd_1s"}` now exists (new series).

## 4. CI / Greptile

| PR | Local Greptile | CI | State |
|---|---|---|---|
| st#3959 phase 0 | 5/5, no findings | see report; lint was red from dev's `doc_lazy_continuation` (#3953) and is fixed in-PR | draft |
| st#3962 phase 1 | 5/5 after 2 fixes (st-common doc for `CANDLE_SOURCES`; tests compare whole bars) | see report; same dev lint fix in-PR | draft |

Both PRs carry the same one-line doc fix in `bin/st-indexerd.rs` (dev is red on clippy since #3953). Identical hunks merge cleanly; if a separate dev fix lands first, merge dev in.

## 5. Merge notes and follow-ups

- **Conflict with st#3961 (1h-from-1m, parallel agent):** both touch `fetch_usd_candles`. #3961 inserts the 1m day-prune block after `let sql = build_usd_candles_sql(res);`; #3962 changes the next line to `run_candles_query`. Resolution: keep both (day-prune block, then `run_candles_query(client, &sql, ...)`). The ring path calls `fetch_usd_candles`, so the prune reaches it.
- **Phase 3 (st#3960)** does not touch `candle_ring.rs` or `serve_candles_via_ring`; no overlap found.
- The coalescer still joins ~0 at 1S (windows move every second); unchanged by design (§D of `31-…`).
- The SOL partial-hit share fell from 86 % (10-16) to 37.6 % (now). Why is UNKNOWN (more `mv` full reads: the hot gate, more first opens, or the ring sweep). Worth a look; it also caps the USD gain.
- Clean the task CI topic: none used (PR CI only).
