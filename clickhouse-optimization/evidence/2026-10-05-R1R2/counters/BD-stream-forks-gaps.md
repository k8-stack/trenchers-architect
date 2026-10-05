# BD: stream commitment, forks, duplicate delivery, gaps, restart (code facts)

Source: read-only export of deployed commit `af9b3b44b` (solana-terminal). All paths are relative to that
export (`crates/...`, `k8s/...`). Line numbers are the deployed commit's. `#[cfg(test)]` code ignored.
SDK facts are from `~/.cargo/registry/src/index.crates.io-*/helius-laserstream-0.4.1/src/client.rs`
(the version `laser.rs:3878` names; not part of the export).

Legend: **V** = verified in code, **I** = inferred (reasoned from code, not proven by a line), **NF** = not found (grep stated).

Short answer for the counters program:

- The live stream is **Processed**. There is no slot-status subscription in our code. Nothing removes a trade
  from an abandoned block anywhere (card, `pulse.trades`, `pulse.mint_daily`). Candles are the only thing rebuilt.
- The in-memory registry has **no signature dedup** (stated in code three times). Every duplicate delivery that
  reaches `handle_trade` is counted twice on the card, and the only repair (`set_cumulative_counters`) is
  **raise-only**, so an over-count on a card is permanent until restart-from-snapshot (which restores it too).
- `pulse.trades` is protected against duplicates by table probes keyed `(slot, signature, event_index)` plus a
  15-minute in-RAM door keyed `(signature, event_index)`. A fork twin (same signature, other slot) is only
  caught by the door; outside its window or after a restart both rows are stored and folded.

---

## Q1. Commitment

| Fact | Where | V/I |
|---|---|---|
| Default live commitment is `Processed` | `crates/st-indexer/src/laser.rs:1016-1020` | V |
| Env `ST_PUMP_COMMITMENT` (`processed`/`confirmed`/`finalized`), default processed | `crates/st-indexer/src/bin/st-indexerd.rs:6182-6188`, `laser.rs:1025-1032` | V |
| Used for the stream-A request | `st-indexerd.rs:27257` (`let commitment = pump_commitment_from_env();`), passed to `build_stream_a_request` at `st-indexerd.rs:27788-27805` | V |
| One commitment for the whole request (transactions + blocks_meta + accounts) | `laser.rs:1966-1970` (`commitment: Some(commitment as i32)`) | V |
| k8s prod does NOT set `ST_PUMP_COMMITMENT` (so Processed) | grep `-i commitment k8s/` = 0 hits; env list of `k8s/frankfurt/apps/st-indexerd.yaml` read in full | V |
| `from_slot` resume/replay only works at processed; at confirmed/finalized the handover and frontier anchors are ignored | `st-indexerd.rs:23057-23072` | V |
| Gap-heal gRPC replay is hard-coded Processed | `crates/st-indexer/src/gap_heal.rs:5077` | V |
| Other streams: holder stream B and transfer stream T take their own commitment args (`holder_stream.rs:887`, `transfers_live.rs:247`); not on the trade-counter path | | V (not traced further) |

```rust
// laser.rs:1016
/// Default live commitment: `Processed` (head-of-chain, sub-second), in the
/// Helius proto. Keep `ST_PUMP_COMMITMENT=processed` in prod ...
pub const DEFAULT_PUMP_COMMITMENT: CommitmentLevel = CommitmentLevel::Processed;
```
```rust
// laser.rs:1954-1970  (the ONE transactions filter + the request commitment)
transactions.insert(PUMP_FUN_FILTER_NAME.to_string(), SubscribeRequestFilterTransactions {
    vote: Some(false), failed: Some(false), account_include, ..Default::default() });
let mut req = SubscribeRequest { transactions, commitment: Some(commitment as i32), ..Default::default() };
```
Subscriptions in the request (`laser.rs:1972-2010`): `transactions` (1 filter), `blocks_meta` (1 filter, unless
`minimal_filters`), `accounts` (Pyth, venue programdata, Clock sysvar). **No `slots` filter, no `blocks`.**

Prod env facts that matter here (`k8s/frankfurt/apps/st-indexerd.yaml`): `ST_RESUME_FROM_SLOT=0` (:315),
`ST_RESUME_FROM_FRONTIER=1` (:327), `GAP_QUEUE_BACKFILL_SCAN=1` (:340), `ST_STANDBY_SHADOW=1` (:371),
`ST_CUTOVER_2C=1` (:373), `ST_TEE_ENABLE=true` (:285), `ST_INGEST_SOURCE` unset (= `helius`,
`st-indexerd.rs:27393-27395`), `replicas: 1`, RollingUpdate maxSurge 1 / maxUnavailable 0 (:19, :32-36).

---

## Q2. Slot status, slot ledger, "was this slot abandoned?"

### Slot status updates
- **NF in our request**: grep `SubscribeUpdateSlot|SlotStatus|SubscribeRequestFilterSlots|req\.slots|FirstShred|SlotDead`
  over `crates/st-indexer/src`, `crates/st-common/src` = no hit that builds or consumes a slot subscription.
  The only `UpdateOneof::Slot` mentions are a slot getter (`laser.rs:2457`) and a latency classifier
  (`stream_latency.rs:314`). `ingest_observe.rs:85` lists "slot-status" as a frame class with no slot read.
- **V (SDK)**: the Helius SDK adds its OWN internal slot subscription when `replay` is on (default), uses it only
  to track `tracked_slot`, and filters it out before yielding to us (`helius-laserstream-0.4.1/src/client.rs:102-113, 195-216`).
  So slot updates exist on the wire but our code never sees them. We never set `with_replay(false)`
  (grep `with_replay` in `crates/st-indexer/src` = 0 code hits; `laser.rs:339-346`).

### `slot_ledger.rs` (what it is)
A completeness ledger, **not** a finality ledger. V, `crates/st-indexer/src/slot_ledger.rs:1-31`:
```text
//! Per-slot dual-entry ingest ledger (`pulse.slot_expected`), the durable
//! break record it produces (`pulse.ingest_breaks`), and the J1 audit job ...
//!   socket lane            handler                writer                 ClickHouse
//!   expected_txs  ---->  expected_rows  ---->  committed_rows  ---->        landed
```
- Per slot, in RAM: `SlotCounts { expected_txs, expected_rows, committed_rows }` (`slot_ledger.rs:545-550`) plus a
  `forced` taint (`:560-568`). Ring cap 6,000 slots (`:295`), sealed 64 slots behind BlockMeta (`:281`), late
  notes remembered 512 slots (`:342`).
- Fed by: socket tx frame -> `expected_txs`, socket BlockMeta -> seal frontier (`slot_ledger.rs:1657-1668`);
  handler `WriterEvent::Trade` send -> `expected_rows` (`:1685-1687`); writer ack -> `committed_rows`
  (`persistence/clickhouse.rs:17467`).
- Durable: `pulse.slot_expected`, keyed `(slot, writer_epoch)`, `ReplacingMergeTree(flushed_at)`, 90-day TTL
  (`slot_ledger.rs:102-104, 193`); breaks in `pulse.ingest_breaks`, keyed `(kind, slot_from, slot_to)`,
  `ReplacingMergeTree(updated_at)` (`:164, 2468`). Kinds written here: `slot_missing_rows` (`:2797`),
  `slot_expected_short` (`:2806`), `forced_eviction` (`:2815`), `cap_refused` (`:2821`), `expected_lost` (`:2828`);
  statuses `open` / `resolved` / `written_off` (`:2838-2841`).
- Used for: **gap/loss detection only** (J1 audit every 300 s, `:421`): `max(expected_rows)` per slot vs
  `count(DISTINCT (signature, event_index))` per slot in `pulse.trades` (`:2528-2573`). Verdict (`:2421-2427`):
```rust
match expected.cmp(&landed) {
    Equal   => SlotVerdict::Balanced,
    Greater => SlotVerdict::Missing(expected - landed),       // -> ingest_breaks slot_missing_rows
    Less    => SlotVerdict::DuplicateBand(landed - expected), // counter only, never a break
}
```
- It has **no fork knowledge**: an abandoned slot the socket saw whole is "expected" and its phantom rows
  "landed", i.e. Balanced. Flags `ST_SLOT_LEDGER`, `ST_SLOT_AUDIT` default ON (`:231-236`); not set in k8s.

### Code that learns "slot N was abandoned / this row never finalized" (all four, V)
1. **T7 phantom audit** (`crates/st-indexer/src/consistency_jobs.rs:1120-1141`, hourly, leader only,
   `ST_PHANTOM_AUDIT` default ON `:1189-1196`): `getBlocks(start,end,{commitment:"finalized"})` (`:1562`) over a
   closed ~9,000-slot window 150 slots behind the tip, then counts `pulse.trades` rows in the slots the chain
   skipped (`phantom_rows_sql`, `:1257-1276`). **Measurement only**:
```rust
// consistency_jobs.rs:1129-1131
// actually produced (`getBlocks`), and counts the `pulse.trades` rows stored in
// the others. Measurement only: it never writes, deletes or changes a row.
```
2. **T26** (same pass): splits J1 `slot_missing_rows` slots into chain `skipped` vs `produced`
   (`consistency_jobs.rs:1296-1353`). Metric only.
3. **J7 finalized recount** (`crates/st-indexer/src/recount.rs:14-47`, daily, ONE sampled hour, `ST_RECOUNT`
   default ON): count-only replay of the hour; phantom leg over the first 300 slots only (`recount.rs:149`).
   A landed `(slot, signature)` the finalized replay did not deliver -> `phantom_finalized` row in
   `pulse.ingest_breaks` + counter (`recount.rs:404-441`). Blind to skipped slots (a replay never delivers one;
   `recount.rs:398-403`, `consistency_jobs.rs:1126-1128`).
```rust
// recount.rs:38-42
//!   we hold a (slot, signature) the FINALIZED replay never delivered
//!             => processed-fork PHANTOM: a row from an abandoned fork
//!                that nothing removes today (a ReplacingMergeTree cannot
//!                dedup a unique WRONG row)
```
4. **Writer key door, `fork_reinclusion`** (`crates/st-indexer/src/persistence/clickhouse.rs:16604-16653, 16803-16900`):
   same `(signature, event_index)` at ANOTHER slot inside the door's window -> first copy kept, later copy
   dropped, both ledgered in `pulse.trade_key_breaks` (`kept=1` / `kept=0`). It does not know which is canonical.

What consumes those findings: only the **candle repair worker** (`crates/st-indexer/src/candle_repair.rs:124-131,
2893-2920`; `st-indexerd.rs:25288-25296`). It rebuilds candle `(mint, day)` keys from `pulse.trades` as stored.
```rust
// candle_repair.rs:2916-2920
// is ever edited: ... A phantom with no re-inclusion (the transaction never
// landed canonically) is rebuilt as it stands in `pulse.trades`: the candle
// then agrees with the trades, and removing the row itself is not this
// module's job.
```
The terminal resync poll explicitly does not treat `phantom_finalized` as a loss (`terminal/resync.rs:896-900`).

---

## Q3. Fork twins and phantom rows: what removes them

Greps run over `crates/st-indexer/src` + `crates/st-common/src/metrics.rs`: `phantom`, `fork`, `orphan`, `abandon`,
`rollback`, `retract`, `unconfirmed`, `dead slot`, `skipped slot`, `finaliz`, `getSignatureStatuses`,
`DELETE` near `trades`, `slot_status`.

| Surface | What neutralises a phantom (never-finalized) row | What neutralises a fork twin (same sig, 2 slots) |
|---|---|---|
| (a) in-memory card counters | **Nothing** (NF). Applied at Processed via `handle_trade` -> `update_with_trade` (`registry/mod.rs:35029-35044`), no finality check; rebuild is raise-only (`registry/mod.rs:15768-15781`) | **Nothing**: both deliveries are applied (registry has no signature dedup) |
| (b) `pulse.trades` | **Nothing** (NF): no delete, no sign/flag column, no read-time filter. `ALTER ... DELETE`/`DELETE FROM pulse.trades` grep = only a test string (`unpriced_reprice/tests.rs:2107`) | Writer door drops the LATER copy if it arrives within 15 min / 400k keys of the first in the same process (`clickhouse.rs:16249, 16260, 16855-16870`). The kept copy may be the abandoned one. Outside the window: both rows stored (key includes slot) |
| (c) `pulse.mint_daily` | **Nothing** (NF). Additive fold of every inserted row; drift checks compare against `pulse.trades FINAL` which holds the phantom too | Only via the door above (a row never inserted is never folded) |
| (d) candles | Not removed; candle `(mint, day)` rebuilt from trades as stored (`candle_repair.rs:2916-2920`) | `fork_reinclusion` ledger rows queue a `(mint, day)` rebuild "from the deduplicated trades" (`candle_repair.rs:124-131`, `st-indexerd.rs:25288-25292`) |

Counter raise-only gate (V), the reason an in-memory over-count sticks:
```rust
// registry/mod.rs:15768-15781
pub fn set_cumulative_counters(&self, mint: &str, tx: u64, buys: u64, sells: u64, vol_sol: f64, fees_sol: Option<f64>) -> bool {
    let Some(existing) = self.by_mint.get(mint).map(|s| (**s).clone()) else { return false; };
    if tx <= existing.tx_count { return false; }
```
(`trade_backfill.rs:3961-3963`: "`set_cumulative_counters` is raise-only, so it can never walk an inflated card
back down"; only `total_fees_sol` has an unconditional setter, `trade_backfill.rs:3996-3998`.)

### Dedup key of `pulse.trades` (V from code comments; the migrations dir is not in the export)
- Table key `(slot, signature, event_index)`, ReplacingMergeTree: `clickhouse.rs:1855-1856`, `:2085`, `:16803-16805`
  ("`pulse.trades` keys on `(slot, signature, event_index)` and its additive materialized views fold every
  INSERTed row"), `gap_heal.rs:46-47`. Version column `block_time` (`clickhouse.rs:12995`). 0092 mint-first layout
  `(mint, slot, signature, event_index)` is OFF in prod (`CH_TRADES_MINT_ORDERED=0`, yaml :598; `clickhouse.rs:12587-12591`).
- **Yes, the same signature can be two rows in two slots**:
```rust
// consistency_jobs.rs:1252-1255 (T7 SQL doc)
/// ... a replayed copy still in an unmerged part
/// would otherwise count twice (review of #2737), while two stored rows of one
/// signature in DIFFERENT slots are two rows and must stay two (#2743).
```
- Table probes (`boot_band`, `committed`, `old_partition`) all read `SELECT slot, signature, event_index ...
  WHERE slot IN (batch slots)` (`clickhouse.rs:1906`, `:2404-2421`), so a twin at another slot is "novel" to them.
  Only the in-RAM door is keyed without slot: `trade_key_hash(signature, event_index)` (`clickhouse.rs:16371`).
```rust
// clickhouse.rs:16634-16637
fn trade_key_relation(held: TradeFacts<'_>, later: TradeFacts<'_>) -> TradeKeyRelation {
    if held.slot != later.slot { return TradeKeyRelation::ForkReinclusion; }
// clickhouse.rs:16860-16867
R::ForkReinclusion => {
    // The stored copy stays, whichever slot is higher: a second copy would be a second fold.
    keep[i] = false; out.forks_across += 1; note_trade_key_fork(&mut out, held, row); continue; }
```
  Door memory: `DUPLICATE_KEY_WINDOW = 15 min` (`:16249`), `DUPLICATE_KEY_WINDOW_MAX = 400_000` keys (`:16260`),
  per process (lost at restart), committed only after a successful insert (`:16264-16268`).
  The doc at `:16820-16823` says the ledger "hands the decision to a repair that asks the chain
  (`getSignatureStatuses` ...) and swaps the stored row"; **that repair does not exist** (NF: grep
  `getSignatureStatuses` = this comment only).
- **No commitment/finality/forked column on `pulse.trades`** (V: full field list of `struct TradeRow`,
  `clickhouse.rs:14598-14747`; `writer_epoch` is stored, `lane` is `skip_serializing`).
- Scoreboards that count forked rows: T7 (`st_indexer_phantom_skipped_slot_rows_total`), J7
  (`st_indexer_recount_phantom_rows_total` + `ingest_breaks kind='phantom_finalized'`), the door
  (`st_indexer_trade_fork_reinclusions_total` + `pulse.trade_key_breaks kind='fork_reinclusion'`), census
  (`st_indexer_ingest_breaks{kind,status}`). None in `consistency_jobs.rs` removes anything.
- Read paths that dedup without slot (so a stored twin counts once there): per-mint counter rebuild
  `LIMIT 1 BY signature, event_index` (`trade_backfill.rs:3940-3943`); restart replay key
  `(signature, event_index)` (`st-indexerd.rs:6443-6456`). J1 landed leg is per slot, so a twin counts in both slots.

---

## Q4. Duplicate delivery on the live path before the registry

**The registry has no dedup (V, three independent statements):**
```rust
// st-indexerd.rs:6336-6339
/// ... The registry has no signature dedup, so this is what
/// stands between a re-read and a double count.
// resume.rs:716-719
/// The registry has no signature dedup, and only CPMM and Pyth consult
/// [`admit_card_edge`]; pump.fun and PumpSwap fills fold into the card unconditionally.
// chain_catchup.rs:44-45
//!   * **In-RAM:** `handle_trade` has NO dedup of its own, so we never feed it a trade it already saw.
```
`update_with_trade` counts even an out-of-order fill ("The older trade is still COUNTED", `registry/mod.rs:34748-34761`)
and only counts it in `st_indexer_registry_out_of_order_fills_total` (`registry/mod.rs:34486-34503`).

### (a) gRPC reconnect / replay
1. **SDK-internal silent reconnect (V in SDK, I for impact).** After a server-side clean close the SDK reconnects
   by itself and at Processed rewinds 31 slots; our code is not told (`laser.rs:3890-3892`, `:2904-2908`):
```rust
// helius-laserstream-0.4.1/src/client.rs:133-140
if tracked_slot > 0 && replay_enabled {
    let from_slot = match commitment_level {
        0 => tracked_slot.saturating_sub(31), // PROCESSED: rewind by 31 slots
        1 | 2 => tracked_slot, ...
    current_request.from_slot = Some(from_slot);
// :227-230   } else { // Stream ended   break; }   -> outer loop reconnects, nothing yielded
```
   No boot band is armed for it, so every re-delivered pump.fun / PumpSwap / other venue fill goes through
   `handle_trade` again = **card counters double count ~31 slots of trades per silent reconnect** (I: follows from
   "no dedup" + "not told"; how often Helius clean-closes is a production question). ClickHouse side is protected:
   committed-frontier probe (`clickhouse.rs:17193-17206`, rows at or below `flushed_max_slot`) then the door.
   Production tell-tales: `st_indexer_stream_late_frames_total{distance="gt8"}` and
   `st_indexer_stream_late_frame_max_distance_slots` (~31) (`laser.rs:2937-2990`; the BlockMeta high-water is not
   reset by an internal reconnect), `st_indexer_trade_duplicate_lane_pairs_total{kept_lane="live",dropped_lane="live"}`,
   `st_indexer_heal_rows_already_in_table_total{lane="live",filter="committed"}`,
   `st_indexer_registry_out_of_order_fills_total{source="live"}`.
2. **Supervised resubscribe** (a run that ended on an error / silence watchdog; `laser.rs:4655-4680`). Planned by
   `resume::plan_next` (`st-indexerd.rs:27821-27880`):
   - resume disabled for this process (prod pin `ST_RESUME_FROM_SLOT=0`, and the boot had no handover/frontier
     anchor): live edge, no replay, **no duplicate; a hole** (`LiveEdgeReason::Disabled`, `resume.rs:260-263`),
     recorded by the stream-reset detector (Q5).
   - resume enabled for this boot (a handover or frontier anchor sets `resume_cfg.enabled = true`,
     `st-indexerd.rs:27717-27735`): `from_slot = max(boot_watermark, last_seen)` and deliberately NOT `+1`
     (`resume.rs:243-256, 264`), with a NON-exact boot band (`st-indexerd.rs:27843-27850`). The boundary slot is
     re-delivered. The band protects ClickHouse (R12 probe) and CPMM/Pyth card edges only
     (`st-indexerd.rs:19396`, `:10736`); pump.fun/PumpSwap fills of the boundary slot fold into the card again
     (`resume.rs:716-724`). **Double count bounded to the last-seen slot per resubscribe** (I for size).
3. **Dedup mechanisms on this path**: none in the registry. In the writer: boot-band probe (fail-closed),
   committed-frontier probe (fail-open, `CH_LIVE_LANE_DEDUP=1`, yaml :568), 15-min/400k-key door. No seen-signature
   set and no slot watermark in front of `handle_trade`.

### (b) Two-pod cutover on deploy (`leader.rs`, `shadow.rs`, `cutover.rs`, `cutover_hold.rs`)
- **Yes, the standby applies trades to its own in-memory cards while shadowing** (V, `shadow.rs:8-21`): it replays
  ClickHouse through the leader's committed slot `C`, subscribes stream A from `C + 1`, and routes frames at or
  below the old leader's applied progress to its lanes as `OutputMode::Shadow` (all outputs off, ClickHouse writer
  held at floor `u64::MAX`).
- Card counters are **rebuilt, not transferred**: Redis snapshot restore (old leader's 1 s snapshot) + ClickHouse
  rows after the snapshot slot, key-deduped (`DurableReplay`, `st-indexerd.rs:6341-6456`: `(signature, event_index)`
  set + per-card snapshot slot floor `already_on_card`) + shadow stream. Shadow-applied trade keys are folded into
  the same dedup set (`st-indexerd.rs:6458-6471`, `:7023-7033`; buffer cap `SHADOW_TRADE_KEYS_CAP = 200_000`,
  `output_mode.rs:248`; overflow counted in `st_indexer_shadow_trade_keys_dropped_total`, HELP: "an aborted
  cutover could then double-apply them", `daemon_metrics.rs:1920`).
- **Planned cutover (`ST_CUTOVER_2C=1`)**: old leader proposes `N = P + 1`, sets writer ceiling `N` and a lane gate
  that skips `slot > N` (`cutover.rs:29-48`); the standby goes live in place at `N + 1`, **no replay window, no
  ClickHouse re-read** (`st-indexerd.rs:23162-23175`: "after a cutover there is NO takeover delta"), stream not
  resubscribed (`:23254-23256`). Frames at or below `N` that reach the new socket after go-live are refused and
  healed in ClickHouse, "never doubled" (`laser.rs:3440-3448`) -> those fills are **missing from the new card**
  (`st_indexer_cutover_late_frames_total{side}`). Divergence gauge: `st_indexer_cutover_card_divergence`.
- **Fallback handover (cutover aborted / flag off on one side)**: old leader drains and writes `indexer:handover`
  `{slot H}` (`handover.rs:36-69`); new leader applies only the takeover delta from ClickHouse up to `H`
  (1,500-slot overlap, key-deduped, `st-indexerd.rs:6097`, `:23176-23201`) and resumes the stream at
  `covered_through(H) + 1` with an EXACT band (`:23237-23250`, `:27843-27848`):
```rust
// st-indexerd.rs:6418-6428
fn covered_through(&self, h: u64) -> Option<u64> {
    // A failed LAST read means coverage is not known ... restored cards can hold trades above `through`,
    // and the stream cannot be deduped per card, so resuming anywhere could apply them twice.
    (self.last_read_ok && !self.coverage_unknown).then(|| h.max(self.through))
```
  Coverage unknown -> live edge + the gap handed to the healer as a loss (ClickHouse only) (`:23251-23269`).
- So by design the new leader does not replay a window its snapshot already holds. Residual risks are the
  shadow-key overflow above and a card restored from Redis at a slot above ClickHouse coverage (guarded by
  `already_on_card` for the replay and by `covered_through` for the stream). (I: no counter-example found.)

### (c) Multiple stream sources
- Prod opens ONE Helius stream A (`ST_INGEST_SOURCE` default `helius`); the tee is an OUTPUT of prod
  (`ST_TEE_ENABLE=true`), consumed by staging. Provider failover is sequential, one run at a time
  (`laser.rs:436-443`, `FAILOVER_AFTER_FAILURES = 3`). No merge of two live sources -> no cross-source dedup
  exists or is needed (V for config, I for "none needed").
- Other producers of the same trades into the same writer (not the registry): gap-heal replay/walk, targeted
  re-ingest, chain catch-up, backfills. Dedup = the three table probes + the door (Q3). Chain catch-up is the one
  producer that ALSO applies to the registry (Q5).

---

## Q5. Gap detection and heal

### How a miss is detected (V)
| Detector | What | Where |
|---|---|---|
| fresh gap | live tip moved >= `GAP_HEAL_MIN_GAP_SLOTS` (30) past `pulse.watermark` row 1 | `gap_heal.rs:10-13, 388, 543`; `gap_queue.rs:53` |
| stream reset | a resubscribe resumed past the last slot seen | `ingest_observe.rs:76-82`, `gap_queue.rs:55` |
| stream jump | a live frame > 30 slots past the highest seen on the same connection | `gap_queue.rs:1139-1147` |
| loss floor | writer lost rows before durability | `gap_queue.rs:54`, `clickhouse.rs:17156-17158` |
| restart gap | every leader boot writes `[prev+1, first-1]` to `pulse.ingest_breaks` (`restart_gap`) | `restart_gap.rs:12-28`, `st-indexerd.rs:23381-23407` |
| J1 slot audit | per-slot expected vs landed (`slot_missing_rows`) | `slot_ledger.rs:2885-2917` |
| J7 recount | daily finalized replay of one hour (`recount_delta`) | `recount.rs:14-36` |
| one-shot hole scan | `GAP_QUEUE_BACKFILL_SCAN=1`: runs of >= 20 empty slots since slot 441617872 | `gap_queue.rs:59, 116-119`; yaml :340-343 |
| BlockMeta gaps (metric only) | socket BlockMeta slot gaps | `laser.rs:2913-2925` |

Work is a durable set of ranges in `pulse.ingest_breaks` (`kind='gap_queue'`, <= 1,500 slots per row, `open` then
`resolved`), `gap_queue.rs:16-47`. The heal knows the **slot ranges** it healed; it does not keep a list of the
signatures it inserted (only counters by lane; NF for a per-row heal ledger).

### Lanes and where recovered trades go
| Lane | Source | Goes to | Card counters |
|---|---|---|---|
| gap replay (small / queue, < ~16.7 h old) | secondary gRPC `from_slot` at Processed (`gap_heal.rs:5034-5078`); "beyond ~20 min it serves finalized data" (`:5074-5076`) | `WriterEvent::Trade` only (`ReplayLane::Live` for a hole, `ProbeFiltered` when rows may exist, `gap_heal.rs:3974-3985`) | not applied; raise-only rebuild after |
| block walk (older, or 3 failed replays) | `getBlocks` / `getBlock`, no commitment param (= RPC default, finalized: I) (`gap_heal.rs:2923-2975`), probe-filtered (`GAP_HEAL_WALK_PROBE`, `gap_queue.rs:44-47`) | ClickHouse only | same |
| targeted re-ingest (`restart_gap`, `j7_recount`, other) | gRPC replay, R12 probe, fail-closed | ClickHouse only (`gap_heal.rs:3896-3907`, `restart_gap.rs:33-43`) | same |
| chain catch-up (`chain_catchup.rs`) | per-mint `getSignaturesForAddress{until: last_signature}` + `getTransaction` | **registry via `handle_trade` AND ClickHouse** (`chain_catchup.rs:10-19`) | applied directly |
| restart / takeover replay | `pulse.trades` rows after the snapshot slot | registry only (`st-indexerd.rs:425-470, 7045-7070`) | applied directly, key-deduped |

Load-bearing invariant of the gap healer (V):
```rust
// gap_heal.rs:40-45
//!   * **ClickHouse-only.** Healed trades are written as `WriterEvent::Trade` rows ONLY. The registry is
//!     NEVER fed through `handle_trade` from here — that would double-count live counters and clobber
//!     `last_signature`/`last_slot`, the anchors chain_catchup's `until`-walks depend on.
// gap_heal.rs:58-61
//!   * **Counters move raise-only.** Registry counters are corrected ONLY via
//!     `trade_backfill::rebuild_counters_for_with_deadline` (... + `set_cumulative_counters`, which applies only
//!     when the rebuilt count exceeds the live one).
```
Rebuild budget: <= 10 heal-touched registry-known mints per 30 s sweep, wall-budgeted with a breaker
(`gap_heal.rs:139`, `:6434-6495`). The rebuild SQL dedups `LIMIT 1 BY signature, event_index` (`trade_backfill.rs:3940-3943`).

### Chain catch-up anchor hazard (I, worth a production check)
The walk trusts the RPC to stop at `until = card.last_signature`; with a signature anchor the slot floor is NOT used:
```rust
// chain_catchup.rs:1597-1603
let slot_anchor = if last_signature.is_some() { None } else { last_slot };
let gap = finalize_gap(&newest_first, slot_anchor);
```
`signatures_since` (`chain_catchup.rs:556-615`) has no "anchor not found" check: it pages newest-first up to
`MAX_SIG_PAGES = 10` x 1,000 (`:141`) and marks the listing complete on a short page. The card's `last_signature`
is set from Processed fills (`registry/mod.rs:34761-34766`). If that last fill was a phantom (its signature never
landed on the canonical chain), `until` can never match, so for a card that then goes quiet for > 600 slots
(`cheap_lag_slots`, `chain_catchup.rs:242`) the walk would list the mint's history back to its first signature (or
10,000 signatures) and re-apply fills the card already counted, through `handle_trade` (no dedup). ClickHouse is
protected by the probes/door; the card is not. **Inferred from code; the RPC behaviour for an unknown `until` and
the real frequency are not verified.** Tell-tales: `st_indexer_registry_out_of_order_fills_total{source="non_live"}`,
`st_indexer_catchup_rpc_calls_total / st_indexer_catchup_walks_total`,
`st_indexer_trade_duplicate_lane_pairs_total{dropped_lane=<catch-up lane>}`.

---

## Q6. Restart

Boot order on a leader with no pre-built standby registry (V, `st-indexerd.rs:23210-23237`, `:6791-7000`):
1. **Redis snapshot restore**: hash `registry:snapshot` (one gzipped JSON card per mint, written every 1 s) +
   `registry:meta.last_snapshot_slot` (`persistence/snapshot.rs:1-18, 69-83, 806-814`). Cards carry the counters
   (`tx_count`, buy/sell, counted pair, volume: `snapshot.rs:2303-2380`). `last_snapshot_slot` = max card
   `last_slot` at the flush (`snapshot.rs:1853-1859, 1957-1961`) and is read BEFORE the card scan so it is a floor
   (`snapshot.rs:806-814`).
2. `pulse.token_card` hydrate: fill-only enrichment facts, non-resurrecting; not counters (`st-indexerd.rs:6797-6837`).
3. 24 h window backfill from ClickHouse for `slot <= snapshot slot` (windows are not snapshotted) (`:6895-6935`).
4. **ClickHouse restart-backfill**: every `pulse.trades` row with `slot > last_snapshot_slot` folded through
   `handle_trade`, deduped by `(signature, event_index)` and skipped when `slot <= that card's own snapshot slot`
   (`:6960-6984`, `:7045-7070`, `:6443-6456`, `:6400-6411`).
```rust
// st-indexerd.rs:7052-7059
if !replay.admit(t.slot, &t.signature, t.event_index) { already += 1; }
else if replay.already_on_card(&t.mint, t.slot, || registry.card_last_slot(&t.mint)) { on_card += 1; }
else if replay_gap_trade(registry, &t) { applied += 1; }
```
5. Stream resume point:
   - planned cutover: in place at `N + 1` (`:23094-23096`), no gap, no overlap by design;
   - fresh handover record: `covered_through(H) + 1`, exact band (`:23237-23250`);
   - crash / OOM / eviction with `ST_RESUME_FROM_FRONTIER=1`: **registry coverage + 1** (`DurableReplay::through`),
     only if `pulse.watermark` id=2 is < 5 min old and the replay fits under the real `getSlot` head
     (`resume.rs:578-585, 739-781`; `st-indexerd.rs:23309-23375`);
   - otherwise: **live edge** (`ST_RESUME_FROM_SLOT=0` pin; `LiveEdgeReason::Disabled`).

Window between snapshot and resume:
- **Counted twice?** Not by design: the replay is key-deduped and card-floored, the stream starts strictly after
  registry coverage. (I: no double-count path found on a clean boot.)
- **Missed?** Yes, in three places, all card-only undercounts (ClickHouse is healed):
  1. rows the dead leader applied to cards but had not flushed (writer batch age up to 5 s,
     `CH_WRITER_MAX_BATCH_AGE_MS=5000`, yaml :556) and that were not yet in the 1 s Redis snapshot;
  2. the frontier margin `(frontier - 150, covered]`: "not replayed, it is healed" (`resume.rs:727-733`), i.e.
     re-ingested probe-filtered into ClickHouse only;
  3. a live-edge boot: the whole `[prev+1, first-1]` restart gap is ClickHouse-only
     (`restart_gap.rs:33-43`).
  What covers it: the gap healer's raise-only counter rebuild for heal-touched mints (<= 10 per sweep) and chain
  catch-up for visible/stale cards. Nothing guarantees every touched card is rebuilt.
- A phantom or duplicate already counted on a card **survives the restart**: it is inside the Redis snapshot, and
  the restart replay only adds rows above the snapshot slot.
- Restart gap is always recorded: `pulse.ingest_breaks kind='restart_gap'`, zero-width row when the stream resumed
  exactly (`restart_gap.rs:27-31`).

---

## Prometheus metrics to query (name, labels, definition site)

`M` = `crates/st-common/src/metrics.rs`, `D` = `crates/st-indexer/src/daemon_metrics.rs` (hand-rendered).

### Forks / phantoms
| Metric | Labels | Site |
|---|---|---|
| `st_indexer_phantom_skipped_slot_rows` (gauge, last window; -1 = none yet) | none | M:3749 |
| `st_indexer_phantom_skipped_slot_rows_total` | none | M:3758 |
| `st_indexer_phantom_audit_skipped_slots_total` | none | M:3767 |
| `st_indexer_phantom_audit_slots_total` (denominator) | none | M:3775 |
| `st_indexer_phantom_audit_windows_total` | `outcome` = ok, rpc_failed, ch_failed | M:3783 |
| `st_indexer_recount_phantom_rows_total` | none | M:12768 |
| `st_indexer_recount_missing_rows_total` | none | M:12753 |
| `st_indexer_recount_passes_total` | `outcome` = ok, replay_failed, read_failed | M:12739 |
| `st_indexer_trade_fork_reinclusions_total` | `scope` = within_batch, across_batches | M:9283 |
| `st_indexer_trade_key_collisions_total` | `venue_a`, `venue_b`, `era` | M:9258 |
| `st_indexer_trade_key_breaks_lost_total` | none | M:9305 |
| `st_indexer_slot_audit_missing_slots_total` | `chain_verdict` = skipped, produced | M:8076 |
| `st_indexer_ingest_breaks` (gauge, census) | `kind`, `status` (e.g. kind=phantom_finalized) | M:7997 |
| `st_indexer_ingest_breaks_oldest_open_age_seconds` | `kind` | M:8007 |
| `st_indexer_ingest_breaks_census_total` | `outcome` | M:8017 |
| `helius_rpc_calls_total{lane="phantom_audit"}` | (lane) | `consistency_jobs.rs:1139, 1187` |

### Duplicate delivery / dedup
| Metric | Labels | Site |
|---|---|---|
| `st_indexer_trade_duplicate_keys_total` | `scope` = within_batch, across_batches | M:9196 |
| `st_indexer_trade_duplicate_lane_pairs_total` | `scope`, `kept_lane`, `dropped_lane` | M:3517 |
| `st_indexer_heal_rows_already_in_table_total` | `lane`, `filter` = boot_band, committed, old_partition | M:3839 |
| `st_indexer_heal_rows_unjudged_total` | `lane`, `reason` = before_first_flush, probe_failed, filter_off | M:3852 |
| `st_indexer_ch_dedup_probe_failures_total` | `lane` | M:19112 |
| `st_indexer_resume_band_probe_failures_total` | none | M:10038 |
| `st_indexer_ingest_duplicate_band_rows_total` (J1 surplus) | none | M:9018 |
| `st_indexer_registry_out_of_order_fills_total` | `path`, `source` = live, non_live, band_unknown; `route` | M:3583 |
| `st_indexer_registry_fills_total` (denominator) | `path`, `source` | M:3573 |
| `st_indexer_stream_late_frames_total` | `distance` = 0, 1, 2, 3_8, gt8 | D:1753, `laser.rs:2940` |
| `st_indexer_stream_late_frame_max_distance_slots` | none | D:1766 |
| `st_indexer_stream_tx_frames_total` | none | D:1777 |
| `st_indexer_stream_resubscribes_total` | none | D:1435 |
| `st_indexer_resume_subscribes_total` | `outcome` = from_slot, disabled, no_watermark, window_exceeded, head_unknown, refused | M:10004 |
| `st_indexer_slot_ledger_late_writer_copies_total` | none | `slot_ledger.rs:1714` |
| `st_indexer_mint_daily_inflated_days` (gauge) | none | M:14788 |
| `st_indexer_mint_daily_drifted_backfill_days` (gauge) | none | M:14742 |

### Cutover / handover / restart
| Metric | Labels | Site |
|---|---|---|
| `st_indexer_cutover_total` | `outcome` = transferred, aborted_*, old_died, new_died | D:2049 |
| `st_indexer_cutover_late_frames_total` | `side` = old, new | D:2084 |
| `st_indexer_cutover_gate_skipped_total` | none | D:2093 |
| `st_indexer_cutover_rows_dropped_total` | `side` = old_ceiling, new_floor | D:1868 |
| `st_indexer_cutover_card_divergence` (gauge, -1 = not measured) | none | D:2100 |
| `st_indexer_shadow_trade_keys_dropped_total` | none | D:1920 |
| `st_indexer_shadow_trade_keys_pending` | none | D:1909 |
| `st_indexer_shadow_reconcile_rows_total` | none | D:2010 |
| `st_indexer_shadow_fallback_delta_rows` (gauge) | none | D:2017 |
| `st_indexer_shadow_state`, `st_indexer_shadow_broken_total` | (reason on broken) | D:1937, D:1987 |
| `st_indexer_handover_total` | `outcome` (written, released, resumed_from_handover, stale, absent, disabled, commitment_unsupported, coverage_unknown, ...) | M:4136 |
| `st_indexer_handover_gap_slots`, `st_indexer_handover_pause_ms`, `st_indexer_handover_freeze_ms` | none | M:4038, 4047, 4062 |
| `st_indexer_handover_pending_holes_total` | `outcome` | M:4193 |
| `st_indexer_frontier_resume_total` | `outcome` (resumed_from_frontier, frontier_stale, out_of_window, disabled, absent, no_coverage, head_unknown, commitment_unsupported, not_applicable, refused_fell_back) | M:4274 |
| `st_indexer_frontier_resume_anchor_age_slots` | none | M:4289 |
| `st_indexer_restart_gap_total` | `outcome` (recorded, zero_width, unknown_prev, no_stream, write_failed, enqueue_refused, healed, heal_incomplete, heal_unconfirmed) | M:4376 |
| `st_indexer_restart_gap_slots`, `st_indexer_restart_gap_open_slots`, `st_indexer_restart_gap_unhealed_rows` | none | M:4329, 4341, 4352 |
| `st_indexer_boot_phase_ms` | `phase` (lock_wait, schema_ensure, takeover_delta, ...) | M:4019 |

### Gaps and heal
| Metric | Labels | Site |
|---|---|---|
| `st_indexer_gap_queue_enqueued_total` | `source` = fresh_gap, loss_floor, stream_reset, restart_gap, legacy_cursor, backfill_scan, reload, history_hold | M:4601 |
| `st_indexer_gap_queue_results_total` | `lane` = replay, walk; `outcome` = healed, failed, gave_up | M:4615 |
| `st_indexer_gap_queue_ranges`, `st_indexer_gap_queue_slots` (gauges) | `lane`, `age` = lt_1h, 1h_6h, 6h_24h, gt_24h | M:4570, 4580 |
| `st_indexer_gap_queue_oldest_age_seconds` | none | M:4592 |
| `st_indexer_gap_queue_refused_total`, `..._stream_jumps_total`, `..._persist_failures_total` | none | M:4626, 4637, 4646 |
| `st_indexer_gap_queue_walk_deferred_total`; `st_indexer_gap_queue_density_slots_total{verdict}` | | `gap_queue.rs:2038, 2052` |
| `st_indexer_heal_inserted_rows_total` | `lane` = gap_replay, block_walk, j7_recount, restart_gap, targeted_other; `size_bucket` | M:4492 |
| `st_indexer_gap_walk_preexisting_rows_total`, `st_indexer_gap_walk_probe_failures_total` | none | M:4656, 4664 |
| `st_indexer_gap_replay_block_time_total` | `source` | M:4679 |
| `st_indexer_gap_heal_touched_mints` (gauge), `st_indexer_heal_touched_requeued_total` | none | M:12617, 8123 |
| `st_indexer_gap_heal_rebuild_failures_total` | `kind` | M:12596 |
| `st_indexer_gap_heal_rebuilds_skipped_total` | `reason` | M:12490 |
| `st_indexer_gap_heal_rebuild_deferred_total`, `st_indexer_gap_heal_rebuild_breaker_open`, `st_indexer_gap_heal_lossy_suppressed_slots_total` | none | M:12508, 12526, 12570 |
| `st_indexer_history_rebuild_total` | `lane` = trade_backfill; `outcome` = done, deadline, failed | M:8099 |
| `st_indexer_catchup_walks_total`, `st_indexer_catchup_rpc_calls_total`, `st_indexer_catchup_stale_cards`, `st_indexer_catchup_overdue_cards` | `set` | M:12663, 12675, 12636, 12653 |
| `st_indexer_catchup_sweeps_total` | `budget` | M:12686 |
| `st_indexer_blockmeta_slot_gaps_total`, `st_indexer_blockmeta_frames_total` | none | M:3479, 3468 |
| `st_indexer_ingest_missing_rows_total` (J1) | none | M:9001 |
| `st_indexer_ingest_slot_expected_dropped_total`, `..._slot_force_sealed_total`, `..._slot_partial_dropped_total`, `..._slot_late_note_dropped_total` | none | M:9043, 9055, 9072, 9107 |
| `st_indexer_slot_rejudge_total` | `outcome` | `slot_ledger.rs:3586` |
| `st_indexer_slot_ledger_frontier_slot`, `..._tracked_slots`, `..._sealed_slots_total`, `..._frontier_stalls_total` | none | M:9675, 9664, 9696, 9709 |

### ClickHouse tables to query alongside
- `pulse.trade_key_breaks` (`kind` = `fork_reinclusion` / `key_collision`; columns `chain, day, mint, kind, slot,
  signature, event_index, venue, kept, other_mint, other_slot, detected_at`; `clickhouse.rs:16659-16677`).
- `pulse.ingest_breaks FINAL` (`kind` in `phantom_finalized`, `recount_delta`, `slot_missing_rows`, `restart_gap`,
  `gap_queue`, `gap_queue_scan`, `slot_expected_short`, `forced_eviction`, `cap_refused`, `expected_lost`;
  `status`, `slot_from`, `slot_to`, `expected`, `landed`, `detail`, `detected_at`, `updated_at`).
- `pulse.slot_expected` (`slot`, `writer_epoch`, `expected_txs`, `expected_rows`, `committed_rows`, `flushed_at`).
- `pulse.watermark` id=1 (heal watermark), id=2 (live-committed frontier, written every 10 s).
- Fork twins in raw: `SELECT signature, event_index, uniqExact(slot) FROM pulse.trades WHERE ... GROUP BY 1,2 HAVING uniqExact(slot) > 1`.

## Not verified / limits
- The migrations directory is not in the export, so the `pulse.trades` / `mint_daily` DDL was read from code
  comments and row structs, not from the `.sql` files.
- The SDK source was read from the local cargo registry (0.4.1), not from the export.
- Frequencies (how often Helius clean-closes, how many phantom anchors) are production questions.
- The mid-life resubscribe path after an in-place cutover (which closure plans it) was not traced end to end.
- The background notes (`architect/redesign/FINDINGS.md` F-001, F-006, F-007, F-160) agree with the code above;
  none of their numbers were re-measured here.
