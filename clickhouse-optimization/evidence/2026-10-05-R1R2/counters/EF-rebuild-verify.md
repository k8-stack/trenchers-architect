# EF: counters rebuild + post-write verify, code facts

Source: read-only export of solana-terminal @ af9b3b44b (deployed 2026-10-05 08:21 UTC). All paths relative to `crates/st-indexer/src/` unless they start with `crates/` or `docs/`. `#[cfg(test)]` code ignored. No production access was used. Legend: **V** = verified in code at the cited line, **I** = inferred from code (reasoning stated), **NF** = not found (grep stated).

Prod env assumed (given): CH_SHADOW_VERIFY_POST_WRITE=1, CH_SHADOW_SAMPLE_PERMILLE=10, CH_SHADOW_MAX_PER_DAY=200, CH_BOUND_REBUILD=1, CH_BOUND_RAW_READS=1, CH_ZERO_AUTHORITATIVE=0, CH_MINT_DAILY_READ=1, CH_LIVE_LANE_DEDUP=1, CH_OLD_LANE_DEDUP=1.

Reference-list check (`2026-10-05-A1/counters/99-code-references.md`): all line refs hold, with these corrections: `choose_rebuilt` is at trade_backfill.rs:4331-4348 (enum `RebuildSource` 4323-4329); `bound_shadow_sql` 4421-4441; `maybe_shadow_bound` 4448-4545; `post_write` 4729-4730; trigger 4731-4736; `set_cumulative_counters` call 4826-4838; `send_writer_batch` 7631-7659 (stamp at 7651-7655).

---

## E1. rebuild_counters end to end

### Inputs (V)
`rebuild_counters(ch, registry, ch_tx: Option<&ClickHouseSender>, mint, coverage_complete: bool, deadline_secs: Option<u64>) -> bool` trade_backfill.rs:4589-4596; inner 4628-4640. No floor, no ceiling, no day set, no slot range is passed by any caller: the function knows only the mint. `coverage_complete` only gates the downward fee correction (4864, 5033-5035). `deadline_secs = None` means the shared guard `ch_mem_guard()` (max_execution_time = CH_QUERY_MAX_SECS, default 60: trade_backfill.rs:1381, 1409-1413, 1437-1439; used at 4175-4178). Return = "the ClickHouse read succeeded", not "the card changed" (doc 4226-4227).

### Callers (V; every non-test call site, grep `rebuild_counters(` / `rebuild_counters_for`)
| # | caller | file:line | trigger | deadline | cooldown / budget |
|---|---|---|---|---|---|
| 1 | coverage lane, stage `NeedsRebuild` | trade_backfill.rs:10630-10638 | a coverage row's writer ack came back `Committed` (10590-10606) | None (60 s) | 1 rebuild per sweep `COVERAGE_REBUILD_MAX_PER_SWEEP=1` (191, enforced 10924); per-mint failure cooldown 300 s doubling to 6 h (`should_attempt_rebuild` 1194-1196, `rebuild_cooldown_secs` 1205-1209, consts 222, 226) |
| 2 | `rebuild_after_durable_coverage` (main walk settle) | trade_backfill.rs:11011-11034; called from 11082, 11158, 11165, 11185, 11240, 11244 | a per-mint history walk settled / reached birth | None (60 s) | same failure cooldown (11021); on success calls `queue_post_write_verify_if_written` (11038) |
| 3 | history-heal finish | trade_backfill.rs:11748 | `history_heal` lane finished a mint (11739) | None (60 s) | none; result ignored (`let _ =`); then `queue_post_write_verify_if_written` (11752) |
| 4 | gap healer sweep, via `rebuild_counters_for_with_deadline` (trade_backfill.rs:5088-5105) | gap_heal.rs:6488-6496 | mint is in `HealState.touched` | fixed 15 s (`REBUILD_FIXED_DEADLINE` gap_heal.rs:171; server deadline = same, `rebuild_deadline_secs` 241-249) | sweep cadence 30 s (gap_heal.rs:385); `REBUILD_BUDGET_PER_SWEEP=10` (139); section wall 20 s (184); breaker `REBUILD_COOLDOWN` 300 s (267); `coverage_complete=false` (6493) |

Outcome metric for all four: `st_indexer_history_rebuild_total{lane="trade_backfill", outcome="done"|"deadline"|"failed"}` (trade_backfill.rs:4605-4624; def crates/st-common/src/metrics.rs:8097-8116). `deadline` is also what a dropped future (gap healer's outer `tokio::time::timeout`) records.

### Door 1: `mint_daily::counters` (V) mint_daily.rs:3105-3130
Tier `CountersAndFees` (3085). Door 2: `counters_without_fees` mint_daily.rs:3179-3210, tier `History` (3090). Both issue the SAME SQL (`counters_sql`, mint_daily.rs:349-360):
```sql
SELECT toUInt64(sum(trades)) AS tx_count, toUInt64(sum(buys)) AS buy_count,
       toUInt64(sum(sells)) AS sell_count, toUInt64(sum(vol_lamports)) AS vol_lamports,
       toUInt64(sum(fees_lamports)) AS fees_lamports, toUInt64(max(max_slot)) AS max_slot
FROM pulse.mint_daily WHERE mint = ? {mem_guard}
```
Shape `mint_daily_counters`, Lane::Background (mint_daily.rs:2809). No floor, no ceiling: the rollup side is the mint's WHOLE folded life. Door 1 returns `RollupCounters{tx, buy, sell, vol, fees_lamports, max_slot}`; door 2 returns the same minus the fee leg (fee column fetched and dropped). `tx_count == 0` goes to `zero_answer` (with CH_ZERO_AUTHORITATIVE=0 that is `Unavailable(ZeroUnproven(FlagOff))`, mint_daily.rs:2343-2345). Refusals (`fetch_one` 2781-2832): `Disabled`, `GateClosed` (tier verdict 2795-2797, or per-mint distrust from `rollup_repair::trust_token` 2806 / `still_trusted` 2817), `QueryError`. Each answer is counted: `st_indexer_rollup_answer_total{read, state, reason}` (`recorded`, mint_daily.rs:2444-2448; crates/st-common/src/metrics.rs:11821, 11890-11898).
In the rebuild: door 1 first (trade_backfill.rs:4668); door 2 only when door 1 is `Unavailable` (4685-4706). A served tuple carries `ceiling: RawCeiling::Slot(r.max_slot)` (4679, 4696); a ZERO carries `RawCeiling::BlockTime(now - zero fold window)` (4667, 4684, 4701).

### The raw SQL, in full (V) trade_backfill.rs:4170-4206
```rust
fn rebuild_counters_sql_bounded(max_secs: Option<u64>, bound: &RawBound, ceiling: &RawCeiling) -> String {
    let mem_guard: String = match max_secs {
        Some(secs) => mem_guard_with_deadline_bg(secs),
        None => ch_mem_guard().to_string(),
    };
    let pred = format!("{}{}", bound.predicate(), ceiling.predicate());
    format!(
        "SELECT toUInt64(count()) AS tx_count, \
                toUInt64(countIf(side='buy')) AS buy_count, \
                toUInt64(countIf(side='sell')) AS sell_count, \
                toUInt64(sum(sol_amount_lamports)) AS vol_lamports, \
                toUInt64(sum( \
                    multiIf( \
                        fee_lamports > toUInt64(sol_amount_lamports * \
                            if(venue = 'meteora_damm_v2', 0.55, 0.10)), \
                            toUInt64(sol_amount_lamports * 0.0030), \
                        fee_lamports \
                    ) \
                    + multiIf( \
                        creator_fee_lamports > toUInt64(sol_amount_lamports * \
                            if(venue = 'meteora_damm_v2', 0.55, 0.10)), \
                            toUInt64(sol_amount_lamports * 0.0030), \
                        creator_fee_lamports \
                    ) \
                )) AS fees_lamports \
         FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, \
                      venue \
               FROM pulse.trades WHERE mint = ?{pred} \
               ORDER BY slot, signature, event_index \
               LIMIT 1 BY signature, event_index) \
         {mem_guard}, optimize_aggregation_in_order = 1, {SLOT_DEDUP_SORT_SETTING}"
    )
}
```
`SLOT_DEDUP_SORT_SETTING = "optimize_read_in_order = 0"` (4155). Issued by `raw_rebuild_counters` (4354-4375): shape `counters_rebuild`, Lane::Background, one bind (the mint); the ONLY issuer.

- **Dedup** (V): `ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index` in the subselect. Key is `(signature, event_index)` WITHOUT slot, so a fork re-inclusion under two slots collapses to the lowest-slot copy (comment 4129-4137). No FINAL, no argMax, no GROUP BY.
- **Floor = `RawBound`** (V): `Lifecycle(LifecycleFloor)` renders ` AND slot >= {slot} AND block_time >= toDateTime64({block_time_unix}, 3, 'UTC')` (ch_bounds.rs:354-373). Resolved lazily once per rebuild (`RebuildFloor::bound` trade_backfill.rs:4558-4575) by `ch_bounds::resolve_floor` (ch_bounds.rs:737-760), source chain: (1) the registry card's ANCHORED create: slot = create slot, time = created_at - 600 s (`from_anchor` 275-282, `CREATE_TIME_SLACK_SECS` 239); (2) else the rollup's earliest `(min_slot, day midnight)` (`from_rollup` 288-295, read `earliest_floor_with_deadline`, 5 s); (3) else the `pulse.creates` row (`creates_floor` 804-826); else unbounded with a reason (`Unanchored`/`NoCard`/`FlagOff`/`Tripped`, 317-327). Applied only if `CH_BOUND_RAW_READS` (master, 525-528) and the group kill flag (`CH_BOUND_REBUILD`) are on and the process-wide trip `REBUILD_BOUND_TRIPPED` is not set (701-706, 574-576). Counted: `st_indexer_ch_raw_read_total{shape="rebuild_counters", bound=lifecycle|lifecycle_rollup|lifecycle_creates|unanchored|flag_off|tripped|no_card|by_design}` (ch_bounds.rs:844-846; crates/st-common/src/metrics.rs:12001-12014).
- **Ceiling = `RawCeiling`** (V) ch_bounds.rs:409-430: `None` (""), `Slot(n)` = ` AND slot <= {n}`, `BlockTime(t)` = ` AND block_time <= toDateTime64({t}, 3, 'UTC')`. For a served rollup tuple it is the ROLLUP ANSWER'S OWN `max(max_slot)` (trade_backfill.rs:4679, 4696). For a ZERO it is `now - zero_min_age_secs` (mint_daily.rs:2729-2731). It is not "now - N slots" and not a lifecycle value. A verification read carries the ceiling (4745); the fallback read (rollup Unavailable) carries `RawCeiling::None` (4763-4764).

### What is compared (V)
`CounterTuple {tx, buys, sells, vol_lamports}` (ch_bounds.rs:1261-1267), integer-exact, fees NOT compared:
```rust
pub(crate) fn compare_tuples(a: CounterTuple, b: CounterTuple) -> ShadowResult {
    ShadowResult {
        outcome: if a == b { ShadowOutcome::Agree } else { ShadowOutcome::Disagree },
        rel_error: Some(tuple_rel_error(a, b)),
    }
}   // ch_bounds.rs:1284-1293
```
Called as `compare_tuples(rollup.tuple(), raw.tuple())` (trade_backfill.rs:4338).

**Is the ceiling on both sides?** (V + I)
- V: the raw side carries `slot <= rollup.max_slot`. The rollup side carries no predicate; its tuple is "everything folded when the rollup query ran", and `max_slot` comes from that same row, so the two sides are meant to cover the same slot range. Rows the live path writes ABOVE max_slot after the rollup read are excluded from raw, so ordinary live trading at new slots is not a disagreement (comment 4722-4725).
- I (three asymmetries the code does not close; none is fenced, unlike `rollup_repair::verify_fenced`):
  1. **Floor on one side only.** The raw side carries the lifecycle floor; the rollup SQL has none. Any real row below the floor (wrong anchor on an adopted/old mint) is in the rollup and not in raw: a false disagree where RAW is the wrong side. Matches the measured 232,780 vs 2,843 case.
  2. **Late rows at or below max_slot.** The two reads are sequential, not one snapshot. A row with `slot <= max_slot` inserted between the rollup read and the raw read (same-slot live stragglers, or exactly the heal/backfill insert that stamped the mint) is in raw and not in the rollup tuple.
  3. **Dedup key.** Raw collapses `(signature, event_index)` across slots; the MV folds each inserted row, and the writer doors key on `(slot, signature, event_index)` (persistence/clickhouse.rs:2085-2098 "Known limit": a fork copy stored at ANOTHER slot is not seen). A cross-slot fork copy makes rollup = raw + 1. This is a true rollup over-count, and plausibly the "off by 1 to 5" population.

### choose_rebuilt (V) trade_backfill.rs:4331-4348
```rust
fn choose_rebuilt(rollup: Option<(RebuiltCounters, bool)>, verification: Option<Result<RebuiltCounters, ()>>)
    -> Option<(RebuiltCounters, bool, RebuildSource, Option<ShadowResult>)> {
    match (rollup, verification) {
        (Some((c, zero)), None) => Some((c, zero, RebuildSource::Rollup, None)),
        (Some((c, zero)), Some(Ok(raw))) => {
            let r = ch_bounds::compare_tuples(c.tuple(), raw.tuple());
            if r.outcome == ShadowOutcome::Agree { Some((c, zero, RebuildSource::RollupVerified, Some(r))) }
            else { Some((raw, false, RebuildSource::RawAfterDisagreement, Some(r))) }
        }
        (Some(_), Some(Err(()))) => None,
        (None, Some(Ok(raw))) => Some((raw, false, RebuildSource::Raw, None)),
        (None, Some(Err(()))) | (None, None) => None,
    }
}
```
| case | applied | log (level, target, message) | metric |
|---|---|---|---|
| not verified | rollup tuple | DEBUG `trade backfill: counter rebuild source` fields mint, source, zero, bounded (4809-4815) | none |
| agree | rollup tuple (fee leg from door 1 only; door 2 = keep card fee) | same DEBUG | `st_indexer_rollup_shadow_total{check="rollup_vs_raw", trigger="post_write"|"sampled", outcome="agree"}` (4786) |
| disagree | the RAW tuple (floored + ceilinged), incl. raw fees | WARN target `rollup_shadow`: `rollup and raw counter rebuilds disagree; the raw tuple is applied`, fields mint, check="rollup_vs_raw", trigger, bounded, rollup_tx, rollup_buys, rollup_sells, rollup_vol_lamports, raw_tx, raw_buys, raw_sells, raw_vol_lamports, rel_error (4787-4803) | same counter `outcome="disagree"`; gauge `st_indexer_rollup_shadow_last_rel_error{check="rollup_vs_raw"}`; if the rollup said ZERO also `check="zero_vs_raw"` + `st_indexer_rollup_zero_disagreements_total` (4804-4806, ch_bounds.rs:1245-1257) |
| verify error (raw query failed / killed / no row) | NOTHING; returns false | WARN `trade backfill: counter rebuild query failed` (mint, error) (4370) then WARN `trade backfill: rollup answer could not be verified against the raw table; not applied` (mint, trigger) (4777-4781) | `outcome="error"` (4769-4776); wrapper records `st_indexer_history_rebuild_total{outcome="failed"|"deadline"}` |
| rollup Unavailable + raw ok | raw tuple, no ceiling | DEBUG source=Raw | none on the shadow family |
A disagreement does NOT call `rollup_repair`, does not distrust the mint, does not clear the stamp (NF: grep `rollup_repair::` in trade_backfill.rs returns only line 1241 `note_post_write`). After any successful raw read with a bound, `maybe_shadow_bound` runs (4806-4808).
Metric defs: crates/st-common/src/metrics.rs:18890-18927 (`st_indexer_rollup_shadow_total` labels check, trigger, outcome; outcomes agree, disagree, error, skipped, inconclusive).

---

## E2. How the result is applied

Call (V) trade_backfill.rs:4826-4838:
```rust
let applied = registry.set_cumulative_counters(
    mint,
    // +1 for the genesis liquidity ADD (curve-seed) — Axiom counts it as a
    // transaction; ClickHouse `pulse.trades` holds only buys/sells, so the
    // rebuilt tx_count = buys + sells + 1 (matches the born-token path).
    c.tx_count + 1, c.buy_count, c.sell_count, c.vol_lamports as f64 / 1e9, fees_sol);
```
Raise-only condition (V) registry/mod.rs:15768-15781:
```rust
let Some(existing) = self.by_mint.get(mint).map(|s| (**s).clone()) else { return false; };
if tx <= existing.tx_count { return false; }
let fees_sol = fees_sol.unwrap_or(existing.total_fees_sol);
```
Then (15782-15815) it OVERWRITES `tx_count`, `buy_count`, `sell_count`, `total_volume_sol`, `total_volume_usd`, `total_fees_sol` through `commit_card_with_counter_overwrite` (live increments since the clone are rebased; `None` = the map moved strictly ahead, returns false, 15813-15815) and fans out `PulseEvent::Trade` / `Migrated` (15816-15835).

Consequences (V from the condition):
- The gate is on `tx` ONLY. `raw_tx + 1 <= card.tx` is a silent no-op: nothing is written, not even volume. So a rebuild can NEVER lower an over-counted `tx_count`, and when raw < card nothing happens at all.
- When `tx` does rise, buys / sells / volume are overwritten, so volume (and buys or sells individually) CAN go down in the same apply ("must be able to walk a poisoned volume DOWN", 15805-15808).
- Fees: door 2 passes `None` = keep the card's fee (`fee_leg_to_apply` trade_backfill.rs:4252-4254). The only downward fee path is `set_total_fees_sol`, gated on `coverage_complete` and a derived fee leg (5033-5043).
- So what the raw verify protects against is exactly one thing: an INFLATED rollup raising a card too far. An understated rollup is harmless to the gate; an inflated card is not repairable by this path.

Is the apply outcome counted? **NF as a metric.** `applied` is used only for an INFO log `trade backfill: cumulative counters rebuilt from ClickHouse` (mint, tx, buys, sells, vol_sol) at trade_backfill.rs:5017-5025 (Loki-countable). Nearest metric, re-adopted cards only: `st_indexer_readopted_card_outcome_total{lane,outcome=repaired_1h|...}` and `st_indexer_readopted_history_rebuild_total{outcome}` (registry/state_obs.rs:154-191). Grepped: `applied` in trade_backfill.rs 4826-5075, metrics calls inside `commit_card_with_counter_overwrite` (registry/mod.rs:17529-17590: none).

---

## E3. "Recently written"

Structure (V) ch_bounds.rs:1119-1228: `static DashMap<String, i64>` mint -> unix seconds (`written_ledger` 1127-1130). In-memory only, process-global, empty after every restart (NF: no persistence, no hydrate). `RECENT_WRITE_SECS = 3_600` (1119), `WRITTEN_LEDGER_CAP = 16_384` (1125): at the cap, expired entries are dropped, and if still full the whole map is cleared (1162-1178). Monotonic: an entry only moves later (1179-1181). `written_recently(mint, now)` = `now - at < 3600` (1224-1228). Consumer: trade_backfill.rs:4729-4730 `post_write = verify_post_write_enabled() && written_recently(mint, now)`.

**Nothing clears a stamp.** NF: `written_ledger()` is touched only at 1161 (insert), 1190 and 1225 (reads); `.remove` appears only in tests (1766, 1782). A successful verify, agree or disagree, leaves the stamp, so EVERY rebuild of that mint by ANY of the four callers within 3600 s of the latest stamp runs the lifetime raw read. The stamp carries no day, slot or row count: mint + time only.

### Every production call site of the stamp (grep `note_mint_written|note_mints_written|note_mints_committed_now` over the crate)
| # | site | lane | ACCEPT or COMMIT | stamps mints whose rows were all dropped as duplicates? |
|---|---|---|---|---|
| 1 | trade_backfill.rs:7651-7655 in `send_writer_batch` | every `WriterEvent::Trade` sent through this door: the per-mint history walk and history-heal (callers 7840 `enqueue_coverage`, 8152 `confirm_awaiting` retry, 9647 `drain_pending`). hot_transfers.rs:1548 and transfers_backfill.rs:1235 also use the door (V: grep `WriterEvent::Trade(` in both files = zero hits, so no stamp) | **ACCEPT**: after `reserve_many` succeeds, before `permit.send`, i.e. before the writer or any dedup door has seen the row | **YES** |
| 2 | gap_heal.rs:3612 in `HealState::note_touched` | gap healer; called from 4557, 4562, 6660, 7450, 7657, 7676, 7701 and the requeue at 6528 | neither: stamped when a chunk outcome is handled, with the DECODED mint set | **YES**. The set is filled at decode time (`touched.insert` 1891, 2086, 2706, 4675, 5314; `mints.insert` 5519, 5928, 5936, 5951, 5976), BEFORE the R12 pre-existence filters (replay `finish` 4409-4441; block walk `buf.retain` 5984-5992), and `touched.extend(mints)` at 6018 is unconditional. The R12 retry path even stamps when rows were refused (7450) |
| 3 | persistence/clickhouse.rs:4449-4451 | old-partition lane, ambiguous earlier attempt found present by read-back | COMMIT (clock read after the probe) | no: only mints in the sealed chunk, which is the probe's novel set when the probe answered (4288-4291); an all-duplicate chunk returns at 4372-4379 before any stamp |
| 4 | persistence/clickhouse.rs:4550-4552 | old-partition lane, insert Ok | COMMIT | no (same). Exception: a fail-open chunk (`probe_failed`) or `CH_OLD_LANE_DEDUP=0` is sealed unfiltered (4365, 4369-4370) and stamps all its mints |
| 5 | persistence/clickhouse.rs:17504-17507 | live lane, insert Ok, only rows with `slot <= flushed_max_slot` (`history_writer_mints` 2444-2448) | COMMIT | no: runs after the boot-band filter (17114-17116), the committed-frontier filter (17193-17221; all-duplicate batch returns at 17211-17219) and the in-memory key door (17354-17367; empty batch returns at 17393-17416). Exception: committed-probe fail-open (17222-17262) inserts unfiltered. Note: any LIVE straggler at or below the flushed frontier is stamped too |

Helpers: `note_mints_written` 1216-1221 (distinct mints), `note_mints_committed_now` 1203-1207.

**Gap healer requeue** (V): `run_rebuild_batch` (gap_heal.rs:1576-1648) pushes to `out.requeue` every mint that (a) was not started for budget (1595-1599), (b) hit an open breaker (1600-1604), (c) returned `false` (1614-1629; this includes a killed raw read AND "verification failed, nothing applied"), (d) was cut by the outer timeout (1630-1643), plus the untouched rest (1646). Then gap_heal.rs:6527-6528:
```rust
st_common::metrics::note_heal_touched_requeued(outcome.requeue.len() as u64);
st.note_touched(outcome.requeue);
```
and `note_touched` (3605-3627) calls `note_mint_written(&m, now)` for each. The code states it: "each requeued mint is re-stamped 'written now', so a mint the breaker or budget keeps skipping is verified forever" (6519-6521). So a mint whose lifetime read cannot finish in 15 s loops: fail -> requeue -> fresh 3600 s stamp -> next sweep. A mint whose rebuild SUCCEEDS leaves `touched` but keeps its stamp for the rest of the hour. Metrics: `st_indexer_heal_touched_requeued_total` (crates/st-common/src/metrics.rs:8121-8126), `st_indexer_gap_heal_touched_mints` gauge (gap_heal.rs:6534), `st_indexer_gap_heal_rebuilds_skipped_total{reason}`, `st_indexer_gap_heal_rebuild_deferred_total`, `st_indexer_gap_heal_rebuild_failures_total{kind}`, `st_indexer_gap_heal_rebuild_breaker_open` (crates/st-common/src/metrics.rs:12490, 12508, 12596, 12526).

---

## E4. What the caller knows at verify time

### The channel (V)
`pub type ClickHouseSender = mpsc::Sender<WriterEvent>` (persistence/clickhouse.rs:4724). `send_writer_batch(ch_tx, events: Vec<WriterEvent>, wait) -> bool` (trade_backfill.rs:7631-7659): `true` = the channel reserved capacity and took the events. Nothing else comes back. The gap healer uses `ctx.ch_tx.try_send(ev)` directly (gap_heal.rs:4293, 4448) or `commit_slot` (5999).
Acks that exist on `WriterEvent` (writer.rs:152-159, 290-352): `TradeFlush(Vec<TradeDurabilityKey>, watch::Sender<Option<bool>>)`, `TokenCardDurable`, `CoverageDurable`, `Mark`. `TradeFlush` answers one bool: "none of these exact rows is still buffered and the live batch committed". It does NOT say inserted versus dropped-as-duplicate. `TradeDurabilityKey {mint, slot, signature, event_index}` (writer.rs:415-421).

### What the WRITER knows per flush (V)
- Live lane (`flush`, persistence/clickhouse.rs ~17100-17530): rows in the batch; rows dropped by the boot-band filter (`stats.trades_dedup_boot_band`, 17119), by the committed-frontier probe (`trades_dedup_committed`, 17198), by the in-memory key door (`trades_dedup_in_batch`, 17367); the surviving `self.rows` with full rows (mint, slot, signature, event_index, block_time, producer `lane`). So per flush it knows (a), (b) and (c) at ROW granularity, hence per mint, per (mint, day) (`rollup_cell()` -> (mint, yyyymmdd), 2965) and per producer lane (`lane_tally`, `WriteLane` writer.rs:449-471).
- Old-partition lane (4269-4379): `split_preexisting` returns `(novel, dropped)` (1952-1956); the sealed chunk records `filtered` and `unjudged` (`SealedChunk` 3386-3403). Same row-level knowledge.
- The INSERT ack: `insert_trades_with_retry -> Result<u32, clickhouse::error::Error>` (18044-18048) and `insert_old_batch -> Result<u32, _>` (3074-3079); the `u32` is the ATTEMPT count. `insert.end().await` yields `Ok(())` (18068-18070). So the code receives no rows-written figure from ClickHouse, and an insert collapsed by the server's `insert_deduplication_token` is indistinguishable from a real one. (I: the HTTP interface exposes `X-ClickHouse-Summary.written_rows`, but nothing in this code reads it; NF grep `written_rows|X-ClickHouse-Summary` not run against the client crate, only the indexer.)

### What is returned to the producer (V)
Nothing per row. The writer's verdicts leave only as metrics and process-global side effects:
- `st_indexer_ch_rows_total{table="trades", outcome="dedup_preexisting"|"dedup_boot_band"|"dedup_committed"|"dedup_in_batch"|"shed_historical"|"past_retention"|...}` (persistence/clickhouse.rs:607-655; def crates/st-common/src/metrics.rs:8670-8674)
- `st_indexer_heal_rows_already_in_table_total{lane=<producer>, filter="boot_band"|"committed"|"old_partition"}` (persistence/clickhouse.rs:2053-2082; def metrics.rs:3837-3845): dropped duplicates BY PRODUCER LANE
- `st_indexer_heal_rows_unjudged_total{lane, reason="before_first_flush"|"probe_failed"|"filter_off"}` (3176-3180, 17526; def 3850-3858)
- `st_indexer_ch_dedup_probe_failures_total{lane="live"|"walk_confirm"}` (637-640; trade_backfill.rs:8057)
- `st_indexer_mint_daily_fold_rows_total{outcome}` (664-; def metrics.rs:19223)
- `st_indexer_trade_duplicate_keys_total{scope}` (def metrics.rs:9196)
- side effects: the `ch_bounds` stamp (mint only), `rollup_repair::note_fail_open_cells` / `note_unfolded_cells` ((mint, day) cells, only on fail-open / unfolded), `slot_ledger::note_committed_batch`, `candle_revision::note_committed`.

### What each PRODUCER already knows on its own (V)
- **History walk / history heal**: after sending, `confirm_awaiting` (trade_backfill.rs:8076-8160) waits for `TradeFlush` (`wait_for_trade_flush` 8011-8029) and reads the keys back (`persisted_trade_keys` 8034-8071). Per row it classifies Written / Refused / Missing (8117-8128) and records the UTC days of written rows in `MintProgress.written_days: BTreeSet<u32>` (7194, 8138, `note_written_days` 1223-1231). "Written" means PRESENT in the table, not "inserted by me": a row the door dropped as pre-existing also reads back present. So this lane knows (mint, day) of rows it sent that are now in the table, with slots and signatures in hand (`expected: Vec<TradeRecord>`, 8082-8086), but not which were new.
- **Gap healer**: it runs its own pre-probe (`committed` key set) and a durability read-back. `chunk_durability` (gap_heal.rs:3081-3118) + `durable_tally` (3139-3160) give `DurableTally {landed_new, store_refused, past_floor, missing}` (3122-3136); `ReplayTally {inserted, landed_new, preexisting, ...}` (4033-4041); `ChunkOutcome {healed_lo, landed_new, preexisting, store_refused, skipped, mints, landed_upper_bound, held_slots}` (7345-7365). With `GAP_HEAL_WALK_PROBE` on (default, gap_heal.rs:342, 446) every sent key was absent at probe time, so "sent and found on read-back" = landed by this chunk (3064-3070). The sent keys are `SentRow = (TradeDurabilityKey, block_time_ms)` (3030), which carry mint, slot, signature, event_index and block time. So at chunk end the healer has, in memory, the exact (mint, day, slot) of every row it really landed, but collapses that to COUNTS (`landed_new: u64`) and passes the unrelated decoded-mint set (`mints`) to `note_touched`. Metrics: `st_indexer_heal_inserted_rows_total{lane, size_bucket}` (crates/st-common/src/metrics.rs:4490-4498), `st_indexer_gap_walk_preexisting_rows_total` (4656).

### Neutral statement of what would have to carry it
At verify time `rebuild_counters` receives only `mint`. To scope a verify to what was written, one of these carriers would have to change:
1. `ch_bounds::written_ledger`: value type `i64` -> a struct carrying days and/or a slot range and/or a rows-landed count; `note_mint_written(mint, now)` / `note_mints_written` signatures; consumer `written_recently` and `rebuild_counters_inner` (trade_backfill.rs:4729).
2. Gap healer: `DurableTally` / `ChunkOutcome.mints` / `HealState::note_touched(mints)` / `HealState.touched: BTreeSet<String>` would carry the landed `SentRow` cells instead of decoded mints; `run_rebuild_batch`'s `RebuildOutcome.requeue: Vec<String>` likewise.
3. Writer -> producer: no per-batch result type exists. It would be a new `WriterEvent` ack variant or an extension of `TradeFlush`'s `watch::Sender<Option<bool>>` payload; inside the writer the facts are in `split_preexisting`'s `(novel, dropped)`, `SealedChunk`, and the live flush's `self.rows` after the doors.
4. The commit-time stamps (persistence/clickhouse.rs:4449, 4550, 17504) already iterate committed rows and could emit `rollup_cell()` (mint, day) instead of the mint (the fail-open path already does exactly this at 17250-17260 and 4335-4340).

---

## E5. The narrower verify: rollup_repair

`note_post_write(mint, days: &BTreeSet<u32>)` rollup_repair.rs:2386-2398: queues ROUTINE (non-evidence) ledger cells `(mint, day)` with trigger `PostWrite`, newest `MAX_DAYS_PER_TRIGGER = 8` days only (163, `days_to_verify` 509-515). Day granularity; no slots.

**Only one caller** (V; grep `note_post_write` crate-wide): `queue_post_write_verify_if_written` trade_backfill.rs:1236-1242, itself called at 11038 (walk settle, only after `rebuild_counters` returned true) and 11752 (history-heal finish). Its input is `prog.written_days`, filled only by `confirm_awaiting` (8138).
**The gap healer never calls it** (NF: grep `rollup_repair` in gap_heal.rs = zero hits). The coverage lane (caller 1) does not either. Other doors into the same ledger: `note_fail_open_cells` (live probe failed, persistence/clickhouse.rs:17250), `persist_fail_open_cells` (old-lane probe failed, 4339), `note_unfolded_cells` (pre-cutover chunk not folded, 3213, 3259), operator list `CH_MINT_DAILY_REPAIR_MINTS` (2406-2427), hydrate from `pulse.mint_daily_repair_pending`.
**The inline `rollup_vs_raw` disagreement does not enqueue anything** (V: trade_backfill.rs:4784-4807 only logs and counts). This is why `st_indexer_rollup_repair_total` can sit at 0 while ~470 disagreements a day are logged: the two mechanisms are not connected.

Conditions for a cell to be enqueued and verified (V):
- `mint_daily_mv_enabled()` (`CH_MINT_DAILY_MV` in 1/true/yes/on; persistence/clickhouse.rs:7956-7958, 7870-7875), else `note_cells` returns at once (2258-2260) and `start()` does not spawn the worker (2512-2521).
- `CLICKHOUSE_URL` set (2522-2528); worker started at bin/st-indexerd.rs:25254.
- Ledger hydrated (2463-2472); not `CH_READ_ONLY` (2434-2455).
- For `PostWrite`: a walk or history-heal confirmed at least one row by read-back AND then settled with a successful rebuild.

Reads per cell (V), `verify_fenced` rollup_repair.rs:1756-1800: raw, rollup, raw again (three statements), each 30 s deadline (`VERIFY_MAX_SECS` 155), shape `rollup_repair`.
```sql
-- raw_day_legs_sql, rollup_repair.rs:297-318 (binds: mint, yyyymmdd)
SELECT toUInt64(count()) AS trades, toUInt64(countIf(side = 'buy')) AS buys,
       toUInt64(countIf(side = 'sell')) AS sells, toUInt64(sum(sol_amount_lamports)) AS vol_lamports,
       toUInt64({FEES_SQL}) AS fees_lamports
FROM (SELECT side, sol_amount_lamports, fee_lamports, creator_fee_lamports, venue FROM pulse.trades
      WHERE mint = ? AND toYYYYMMDD(block_time) = ?
      ORDER BY slot, signature, event_index
      LIMIT 1 BY signature, event_index) {guard}
-- rollup_day_legs_sql, rollup_repair.rs:322-332 (binds: mint, ISO date)
SELECT toUInt64(sum(trades)) AS trades, toUInt64(sum(buys)) AS buys, toUInt64(sum(sells)) AS sells,
       toUInt64(sum(vol_lamports)) AS vol_lamports, toUInt64(sum(fees_lamports)) AS fees_lamports
FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?) {guard}
```
Scope = one mint, one day partition, whole day; not slot-bounded; same dedup as the lifetime read. Snapshot rule: the `InsertFence` must be clean across the reads and raw-before must equal raw-after, else `Inconclusive` ("insert_in_flight" / "insert_overlapped" / "raw_moved"). Comparison `compare_legs` (459-478) over `DayLegs::tuple()` = FIVE legs: trades, buys, sells, vol_lamports, fees_lamports (rollup_repair.rs:249-258), integer-exact. Unlike the inline check, fees ARE compared here.

On disagree (`process_cell` 1914-2075): mark the cell EVIDENCE -> the mint is DISTRUSTED -> `mint_daily::fetch_one` answers `GateClosed` for it (mint_daily.rs:2806) so every rollup read of that mint falls to the raw path until a fenced verify agrees. Then repair: durable intent row, `DELETE FROM pulse.mint_daily WHERE mint = ? AND day = toDate(?)` (337-342), re-insert the cell's aggregate states from the deduplicated raw rows of that mint+day (`reinsert_cell_sql` 371-), fenced re-verify, up to `REPAIR_RUNS = 3` (1845-1890).
Budget: `CH_MINT_DAILY_REPAIR_PER_HOUR`, default 60, max 10,000, 0 = verify-only (165-168, 494-498, 554-563), fixed UTC-hour window (`RepairBudget::allow` 538-550); one successful repair per cell per 3600 s (170); one worker, 5 s tick, 32 cells per pass (211-212); ledger cap 65,536 (183); routine cells dropped after 6 inconclusive tries (186). Refusal reasons logged as `why`: mutations_not_allowed, ordering_key_unreadable, intent_not_durable, cell_cooldown, hourly_budget.

Metrics (defs crates/st-common/src/metrics.rs:18890-19097):
- `st_indexer_rollup_shadow_total{check="mint_day_vs_raw", trigger="post_write"|"operator"|"fail_open"|"recovered"|"unfolded", outcome="agree"|"disagree"|"error"|"inconclusive"|"skipped"}`: THE verify counter; the enqueue has no counter of its own
- `st_indexer_rollup_repair_total{trigger, outcome="repaired"|"still_disagree"|"failed"|"refused"}`
- `st_indexer_rollup_repair_pending_cells{class="evidence"|"routine"}` (gauge; the queue depth)
- `st_indexer_rollup_distrusted_mints`, `st_indexer_rollup_distrust_all`, `st_indexer_rollup_distrust_fallback_total`
- `st_indexer_rollup_repair_ledger_overflow_total{class}` (routine = check dropped)
- `st_indexer_rollup_shadow_last_rel_error{check="mint_day_vs_raw"}`
All materialized at 0 at boot (18983-19011), so a flat zero is an answer.
Logs: DEBUG target `rollup_shadow` `mint-day rollup cell agrees with the deduplicated raw rows`; WARN target `rollup_shadow` `mint-day rollup cell disagrees with the deduplicated raw rows; the mint's rollup reads fall back to the raw scan until a verification agrees` (fields mint, day, trigger, check="mint_day_vs_raw", rollup_* and raw_* five legs); INFO target `rollup_repair` `mint-day rollup cell repair finished` (mint, day, trigger, outcome, before_trades, raw_trades, elapsed_ms) and `repair refused; the cell stays distrusted and is retried` (why).

To settle "does anything enqueue in production" query: `sum by (trigger, outcome) (increase(st_indexer_rollup_shadow_total{check="mint_day_vs_raw"}[24h]))` and `st_indexer_rollup_repair_pending_cells`. If post_write is zero: either CH_MINT_DAILY_MV is not in the accepted spellings, or no walk/heal settles with `written_days` non-empty.

---

## E6. Shadow

`maybe_shadow_bound(ch, mint, bound, now)` trade_backfill.rs:4448-4545. Runs after every rebuild whose raw read SUCCEEDED with a bound (4806-4808), returns at once if the bound is not `Lifecycle` (4449-4451). Via `ch_bounds::spawn_shadow(ShadowCheck::BoundVsUnbounded, ...)` (ch_bounds.rs:1081-1109): 10 permille sampler, 200/day cap (the cap applies to this background check, 945-978), one global shadow slot, own tokio task, never on the caller's deadline. Capped or slot-busy selections are counted `outcome="skipped"`.
SQL `bound_shadow_sql` (4421-4441), shape `counters_bound_shadow`: ONE unbounded lifetime read `FROM pulse.trades WHERE mint = ?` with the same `ORDER BY slot, signature, event_index LIMIT 1 BY signature, event_index`, returning the four legs unbounded plus the same four as `countIf/sumIf({bound condition})` and `min(slot)`; deadline `ch_query_max_secs()` (60).
Compares `compare_tuples(bounded, unbounded)` (4469): does the lifecycle floor drop real rows. Why: a floor can only understate, which raise-only ignores, so the check's job is to detect a wrong floor. On disagree: if the floor source was the rollup and a fresh read shows it moved (`floor_moved`, ch_bounds.rs:831-841) -> INFO `the rollup floor moved below the raw rows since the bound was resolved; no verdict` (outcome error); otherwise WARN target `rollup_shadow` `the lifecycle bound drops rows of an anchored mint` (mint, check="bound_vs_unbounded", source, bounded_* / unbounded_* legs) and `ch_bounds::trip_rebuild_bound()` (ch_bounds.rs:587-595): the rebuild bound is OFF for the whole process until restart, gauge `st_indexer_ch_read_guard_tripped{guard}` = 1, WARN `ch bounds: bounded and unbounded counter rebuilds DISAGREED on an anchored mint; the rebuild bound is off until restart (CH_BOUND_REBUILD=0 to keep it off)`. Read failure: INFO `bound shadow read failed; no verdict`.
Metric: `st_indexer_rollup_shadow_total{check="bound_vs_unbounded", trigger="sampled", outcome}`.
(I: with a 1 % sample of successful verifies and one trip per process, a wrong floor on old mints is caught only if such a mint's 60 s unbounded read completes; those are the reads that get killed.)

`verification_trigger(post_write, sampled)` ch_bounds.rs:1233-1241: `PostWrite` if stamped (and flag on); else `Sampled` when `shadow_sampler(ShadowCheck::RollupVsRaw).admit(now)`, evaluated only if not post_write AND the rollup answered (trade_backfill.rs:4731-4736); else `None` = trust the rollup. The RollupVsRaw sampler is every 100th call at 10 permille and is NOT day-capped (`(0, false)` ch_bounds.rs:953, 970-972: "the inline verification is on the caller's own budget"). The Sampled verify is the same lifetime read, inline, on the caller's deadline.

---

## E7. Design notes in docs/ (grep: post-write, post_write, rollup_repair, note_mint_written, CH_SHADOW_VERIFY_POST_WRITE, rollup_vs_raw, mint_day_vs_raw)
1. docs/architecture/st-indexerd.md:34745-34749: skipping the post-write verification was rejected ("it catches real inflation ... 380 disagree of ~21,570"); "The structural fix is a mint-ordered read path".
2. docs/architecture/st-indexerd.md:34750-34757: "Considered and NOT done (2026-09-26): skipping the verification when the served tuple could not raise the card" (an understated rollup still needs raw to raise; fee-tier concern).
3. docs/architecture/st-indexerd.md:20815-20817 and 50712-50715: intended split: inline `rollup_vs_raw` corrects the CARD, `mint_day_vs_raw` corrects the ROLLUP cell "so the next read needs no correction". No text wires an inline disagreement into the repair ledger.
4. docs/architecture/st-indexerd.md:17296: refused rows never enter `written_days`.
5. NF: no note proposing a (mint, day)- or slot-scoped inline verify, or stamping only on landed rows.

---

## Metric and log index (for production queries)
Prometheus:
- `st_indexer_history_rebuild_total{lane="trade_backfill", outcome}`
- `st_indexer_rollup_answer_total{read="counters"|"counters_without_fees"|..., state, reason}`
- `st_indexer_rollup_shadow_total{check, trigger, outcome}`; `st_indexer_rollup_shadow_last_rel_error{check}`; `st_indexer_rollup_zero_disagreements_total`
- `st_indexer_ch_raw_read_total{shape="rebuild_counters", bound}`; `st_indexer_ch_read_guard_tripped{guard}`
- `st_indexer_rollup_repair_total{trigger, outcome}`; `st_indexer_rollup_repair_pending_cells{class}`; `st_indexer_rollup_distrusted_mints`; `st_indexer_rollup_distrust_all`; `st_indexer_rollup_distrust_fallback_total`; `st_indexer_rollup_repair_ledger_overflow_total{class}`
- `st_indexer_heal_touched_requeued_total`; `st_indexer_gap_heal_touched_mints`; `st_indexer_gap_heal_rebuilds_skipped_total{reason}`; `st_indexer_gap_heal_rebuild_deferred_total`; `st_indexer_gap_heal_rebuild_failures_total{kind}`; `st_indexer_gap_heal_rebuild_breaker_open`
- `st_indexer_heal_inserted_rows_total{lane, size_bucket}`; `st_indexer_gap_walk_preexisting_rows_total`
- `st_indexer_ch_rows_total{table="trades", outcome}`; `st_indexer_heal_rows_already_in_table_total{lane, filter}`; `st_indexer_heal_rows_unjudged_total{lane, reason}`; `st_indexer_ch_dedup_probe_failures_total{lane}`; `st_indexer_mint_daily_fold_rows_total{outcome}`; `st_indexer_trade_duplicate_keys_total{scope}`
- `st_indexer_readopted_card_outcome_total{lane, outcome}`; `st_indexer_readopted_history_rebuild_total{outcome}`
Loki message strings:
- `rollup and raw counter rebuilds disagree; the raw tuple is applied` (WARN, target rollup_shadow)
- `trade backfill: rollup answer could not be verified against the raw table; not applied` (WARN)
- `trade backfill: counter rebuild query failed` (WARN)
- `trade backfill: cumulative counters rebuilt from ClickHouse` (INFO; the only apply=raised signal)
- `trade backfill: counter rebuild source` (DEBUG)
- `trade backfill: history settled`; `trade backfill: coverage-only history settled`; `history heal: mint healed (full-range walk + gated re-insert)` (INFO)
- `trade backfill: counter rebuild persistently failing` (WARN, at 3 fails)
- `the lifecycle bound drops rows of an anchored mint` (WARN); `ch bounds: bounded and unbounded counter rebuilds DISAGREED on an anchored mint` (WARN); `bound shadow read failed; no verdict` (INFO)
- `gap heal: rebuild section stopped early; requeueing the remainder` (DEBUG); `gap heal: raise-only counter rebuilds for heal-touched mints` (DEBUG)
- `mint-day rollup cell disagrees with the deduplicated raw rows` (WARN); `mint-day rollup cell repair finished` (INFO, target rollup_repair); `repair refused; the cell stays distrusted and is retried` (INFO)
- `ClickHouse: old-partition rows already present; dropped before insert` (DEBUG); `ClickHouse: replayed rows already present; dropped before insert` (DEBUG); `ClickHouse: pre-existence probe failed; inserting the whole chunk` (WARN); `ClickHouse: committed-frontier pre-existence probe failed` (WARN)

## Not verified / open
- Whether the clickhouse client crate could surface server-side written-row counts (only the indexer crate was read).
- Whether prod sets `CH_MINT_DAILY_MV` (not in the given env list); it gates the whole repair ledger.
- `Ledger::note` admission rules for a routine cell that already exists (Known / Renewed) were not read line by line.
