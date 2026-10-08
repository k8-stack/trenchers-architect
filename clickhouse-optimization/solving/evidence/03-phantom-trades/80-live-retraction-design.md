# 80 · Live retraction of fake fills (issue 3 step 7, I3-T03): buildable design

Date 2026-10-09. Read-only design. Code refs: backend `solana-terminal` `origin/main` @ `d40111e62` (production); frontend `trenchers_fe` `origin/dev`. Every claim is MEASURED (file:line or Prometheus, production `franktrench-production`, read 2026-10-09) or marked INFERRED. Product rule in force: **P2 DECIDED 2026-10-09: a retracted fill disappears silently** (tape row removed; chart, counters, price, mcap, ATH step back; no marker).

Backend paths are under `crates/st-indexer/src/` unless they name another crate. FE paths are under `trenchers_fe/src/`.

---

## 0. Summary

- **What is wrong today.** A fill from a block that is later abandoned reaches the screen at once, through several paths:
  - the room tape
  - the live candle
  - the token card (price, mcap, ATH, counters, anchor)
  - the RAM caches that HTTP serves: `memory_tail`, `live_tail`, the RAM tape and top traders
  - the Redis snapshot

  Only the card's five counters are ever taken back, on the FINAL verdict, and only on cards the exact store holds.
- **Measured size (24 h to 2026-10-09):**
  - 49 abandoned slots, all `skipped_by_finalized`, 0 `dead`.
  - 585 fake fills pushed to users (`ws_push`), 60 fake ATH raises, 184 fake card anchors.
  - Users see a fake fill for a median of 8 s.
- **The design:**
  1. A new **retraction book** (`live_retract.rs`) records every fill pushed to a screen at a pending slot, with the card's state before it. It drops the entry when the slot is confirmed.
  2. A **complete resolver**, not the best-effort broadcast, re-judges every slot in the book whenever the tracker moves.
  3. On abandonment the indexer corrects every RAM state that HTTP or WebSocket serves:
     - card price, mcap, reserves, anchor, pin, ATH, counters, global fees
     - `memory_tail`, the room tape, the room ledger, room bars and the room header
  4. It then sends one cumulative **`trades_retracted`** room frame plus the corrected card on the existing paths.
- **Which verdict triggers it.** Retract on the **EARLY verdict** (`BypassedByConfirmed`, p50 0.07 s, p99 2.5 s after the slot's first frame). If finalization disagrees, an exact **restore** puts the fills back. Measured disagreements so far: 0 of 49.
- **Frontend.** One handler that removes tape rows silently and replaces twin rows, plus the chart's existing `bar_reset` path.
- **ws-server.** One small change: the new kind gets its own backlog slot.

---

## 1. Every path a live fill takes to a screen, and what a fake fill leaves behind

### 1.1 Indexer fan-out (one fill, in hot-path order)

| # | Path | Where (MEASURED) | Carries fill identity? | What a fake fill leaves |
|---|---|---|---|---|
| A | **Registry fold** `handle_trade_with_leg` → `update_with_trade` | `registry/mod.rs:13824`, `:35289-35695` | n/a (state) | **Price and reserves:** `price_sol`, reserves, liquidity, `bonding_curve_pct`, `price_usd`, `market_cap_usd` (`:35385`, `:35459-35493`, `:35559-35575`). They are written only if `e.slot >= last_slot` (`:35314`). **Anchor:** `last_signature`, `last_slot`, `last_trade_at` (`:35316-35319`). **Raise-only fields:** ATH via `bump_ath_from_trade` (`:35581`, `:33533`). **Counters** (`:35582-35633`), including `global_fees_paid_sol` (`:35631`). **Other:** windows (`:14177`), holders tier-2 copy (`:14178`), cohorts `note_buy`/`note_sell` (`:13987`, `:14005`), KOL record (`:26340`). **No previous fill is kept** (only `price_pin`, the latest, `price_pin.rs:126`) |
| A' | Dust fill `note_dust_trade` | `registry/mod.rs:13626-13790` | n/a | Moves price, reserves, MC, ATH (`:13734`) and anchor (`:13751-13755`). No counters, no frame |
| B | **`PulseEvent::Trade`** (full card keyframe) | `fanout/broadcast.rs:178-185`, `#[serde(tag="kind")]` (`:160-161`); sent at `registry/mod.rs:14132`, `:14331`, `:22542`; published on `pulse:events` as `<mint>|json` (`fanout/redis_bridge.rs:64`, `:562-567`); routine frames are downsampled to `price_update`, with a keyframe every 10 s (`redis_bridge.rs:75`, `:169-232`) | No (`mint` + `state`) | A card snapshot: replace semantics on the FE |
| C | **Daemon choke point** `send_trade_and_stamp_with` | `bin/st-indexerd.rs:168` | yes (record) | In order: ATH raise `raise_card_ath_from_record` → `raise_ath_on_candle_basis` (max, `registry/mod.rs:18703`, `:18766-18769`; st-indexerd `:344-352`); header price pin `pin_card_price_from_record` → `pin_price_to_close` (`:358`; `registry/mod.rs:18835`, which refuses slots older than the pin, `:18845`); room feed `feed_rooms_from_record` (`:365-367`); `memory_tail::prepare`/`commit` (`:384-400`) |
| D | **`PulseEvent::TerminalTrade`** (`kind:"terminal_trade"`, viewed mints only) | `fanout/broadcast.rs:312-509` (`signature` `:324`, `slot` `:486`, `tx_pos` `:488`); `registry/mod.rs:8229-8236` | **yes:** signature, slot, (tx_index, event_index) | FE: chart fallback fold, bubbles, header patch, holders and top-traders refetch, own portfolio (§1.3) |
| E | **Room frames** on `room:events` (`<mint>|msgpack`) | `terminal/rooms.rs:1512-1733`; channel `st-common/src/room_contract.rs:28`; `fanout/room_bridge.rs:80-86` | `trades` rows (`TapeRow`, `rooms.rs:851-898`) carry `signature` only: **no slot, no event_index** | Room state is not keyed per fill (`rooms.rs:1915-1995`): **tape ring** `TradeTape` (500, push and pop only, `:927-958`); **ledger** `WalletTokenLedger` (sums per wallet, `:1062-1127`, `WalletStats::apply` `:984`); **live bars** `LiveBarBook` (additive fold, `room_bars.rs:1180`); **header** `last_price_usd`/`mc`; **climb-only ATH peak** |
| F | **`memory_tail`** (served candles, "memory first") | `terminal/memory_tail.rs:116-127`, `:258-260`; key `(signature, event_index)` with no slot; 4,096 per mint, 120 s; **no remove-by-key** (`:150-170`); merged into served candles at `http_server.rs:914-931` | yes, but the slot is not in the key | The fake fill is in served candles for ≤120 s. **And:** a real twin at another slot is refused as a duplicate key, so the real copy is lost from this cache |
| G | **`live_tail`** | `terminal/live_tail.rs:51-67`; aggregated `LiveBar`s from `LiveBarBook::tail()` (`room_bars.rs:1154`); read at `http_server.rs:905`, `:935-942` | no | Fake volume, high and low in the open bucket. An existing correction is available: `revise()` (`room_bars.rs:710-760`) through `RoomInput::CandleRevision` (`rooms.rs:1876`, applied `:2057-2061`) sends `bar_reset` and stops publishing the touched open buckets |
| H | **RAM tape / top traders served by HTTP** | `terminal/room_ledger.rs:36`, `:42` (snapshots of room tape and ledger, 200 rows); `ram_trades` `http_server.rs:6821-6837` (used `:3113-3123`); `ram_top_traders` `:6291-6302` | no | A rehydrate or new joiner gets the fake row and fake per-wallet sums back |
| I | **Redis snapshot** `registry:snapshot` | `persistence/snapshot.rs:69`, dirty cards every 1 s (`:84`, `:97-118`); stores anchor, price, MC, ATH, pin slot, reserves (`:2154-2300`) | n/a | Survives restarts. **st-api reads it as its live price** (`crates/st-api/src/wallet_scan.rs:39`, `:618`, `:646`; `order_executor.rs:16`, `:177`) |
| J | **Board** `board:pulse` | `board_publisher.rs` samples cards (100 ms window, `:76`; snapshot every 10 s, `:278`) | n/a | Follows the card. Fixed automatically once the card is fixed |
| K | Holders: stream B `HolderFrame` → `HolderLedger::set_balance` | `holder_stream.rs:3925-3958`, `:887`/`:936` (PROCESSED); `holder_ledger.rs:2483-2532`; room `RoomInput::HolderBalance` (`registry/mod.rs:10510-10548`), `MetadataUpdate` (`:10831`) | slot only | **Absolute** balance at slot S. A later real update at S' ≥ S overwrites it. A real update at S' < S is rejected (`holder_ledger.rs:2496-2513`). If the wallet never moves again it persists until the hourly re-bootstrap (`holder_stream.rs:579`, `rebuild_holders` `holder_ledger.rs:2621`, `:2679-2690`) |
| L | Bots `signals:trades` | `registry/mod.rs:11840`; `st-common/src/signals.rs:651` | slot | **Out of scope** (step 8, P1) |

**Exposure measured by phantom observation O3** (`increase(st_indexer_phantom_exposure_total[24h])`):

| surface | items / 24 h |
|---|---|
| `ws_push` | 585 |
| `card_counters` | 585 |
| `bot_signal` | 585 |
| `card_last_signature` | 184 |
| `card_ath` | 60 |
| `create` | 3 |
| `ch_row` | **0** (the gate holds) |

`st_indexer_phantom_exposure_seconds` p50 = 8 s for every live surface.

**What is already retracted.** Exact card counters only (`registry/exact_counters.rs:3367-3392`). The worker:
- ignores early verdicts (`:3376`) and calls `retract_slot` (`:2306`);
- then `exact_counters_republish` (`registry/mod.rs:16496-16541`) re-sends the WHOLE card, including the fake price and ATH it still holds.

`retracted_total{reason="abandoned"}` = **147 / 24 h against 585 counted fake fills.** INFERRED cause: fills on cards the store does not own (pending or parked, e.g. `uncovered_history`) never enter the overlay, so their counters keep the fake fill. Today's card is therefore only partly corrected. §4.1 closes this gap.

### 1.2 st-ws-server relay (MEASURED, `crates/st-ws`, `crates/st-ws-server`)

- **`pulse:events`.** Raw pass-through, never decoded into a closed enum:
  - `broadcast_pulse_raw` (`st-ws-server/src/redis_bridge.rs:710-712`; `st-ws/src/manager.rs:5772-6102`).
  - An unknown `payload.kind` is sent to **every** session (`manager.rs:5814`).
  - Backlog: keep-latest per `<kind>:<mint>` (`:5944-5950`).
- **`room:events`.** Forwarded byte-for-byte to sessions subscribed to that mint (`redis_bridge.rs:1399-1418`; `manager.rs:5004`). Only a `#[serde(default)]` seq probe is decoded (`redis_bridge.rs:1456-1474`). An unknown kind gets metric label `other` (`st-common/src/metrics_realtime.rs:410-424`).
  - **Gap:** an unknown kind shares the plain `mint` backlog slot (`manager.rs:1041`). On a slow session a later `stats`, `bar` or `cohorts` frame **silently replaces a parked retraction**. The precedent for fixing this is the own slots for `bars` and `holders` (`manager.rs:1000-1043`).
- **Hidden tab.** Latest-class frames are suppressed, not parked (`manager.rs:3484-3490`). On visibility the client does one coarse resync (`:4781-4790`). Retraction therefore **must** also be correct in what HTTP serves.
- **Replay buffers.** None for trades: subscribe only acks (`manager.rs:4598-4663`). No ws-server state would re-send a retracted fill.
- **Typed channels** (`bots:events`, `grpc:*`, `board:pulse`, `token:*`) drop unknown kinds (`st-common/src/types.rs:2697-2699`; `redis_bridge.rs:855-879`, `:1685-1697`). They are not used here.

### 1.3 Frontend consumers (MEASURED, `origin/dev`)

| Consumer | Input | State | Fake fill effect | Removal path today |
|---|---|---|---|---|
| Tape `useTrades` (`hooks/use-trades.ts:59`, room listener `:168-207`, merge `:121`) | room `trades` (`ROOM_TAPE` on) | RQ cache `["token","trades",mint]` (`query-client.ts:995`), `MintTrade[]` keyed by `tx_hash` = signature (`lib/ws.ts:885`); `mergeTapeBatch` keeps the **earliest copy** per signature (`lib/terminal-trade.ts:992`) | fake row shown; **its real twin (same signature, other slot) is dropped as a duplicate** | none. Rehydrate keeps cached rows newer than the fetch (`use-trades.ts:84-92`), and `terminalTradesCache` lasts 10 s (`terminal-trade.ts:~1050-1150`) |
| Render copies (`components/.../trades-table.tsx:1582` `mergeOwnFills`, `:1660` `useKeptTapeRows` → `hooks/use-kept-tape-rows.ts:37`, `:1698` `useFrozenFeedRows`) | tape | kept rows remembered | the row persists in chip and pin views | none |
| Chart, server live bars (default, `CHART_SERVER_LIVE_BARS`, `env.ts:558`) (`lib/tradingview/trenchers-datafeed.ts:6927-6966`) | room `live_bars` / `bar_reset` | server bar replaces the drawn one | fake OHLCV in the open bar | `bar_reset{from_ts}` → `scheduleServerReset` (`:6941`, `:6169`) does a probe read and swaps via `onResetCacheNeededCallback` |
| Chart, fallback fold (`trenchers-datafeed.ts:6554`, `foldLiveTrade` `terminal-trade.ts:809`) | `terminal_trade` | aggregate `formingBar` only; `heldTrades` raw ≤2000 (`:6541-6552`) | cannot subtract; resync only widens (`terminal-trade.ts:544`, `candle-continuity.ts:324`) | reset only |
| Bubbles (`tradingview-chart.tsx:1854`, `getMarks` `trenchers-datafeed.ts:4913`) | `terminal_trade` → `/marks` | marks | marks are fetched from CH (the gate drops phantoms) but only added | `clearMarks()` + `refreshMarks()` (`lib/tradingview/apply-bubble-selection.ts:36-37`) |
| Header `useTokenView` (`hooks/use-token-view.ts:259-283`, `lib/token-view-patch.ts:83/114`) | `terminal_trade` card fields; room `stats` (`hooks/use-terminal-fast-paint.ts:108-122`, ATH may go down); `/pulse/token` re-read every 4 s | replace | fixed by a corrected card, **except** `global_fees_paid_sol`, which is raise-only in the client (`token-view-patch.ts:150`, `:208/238` `keepMonotoneLive`) | replace by a new value |
| Holders `useHolders` (`hooks/use-holders.ts:214`), `useHolderDeltas` (`hooks/use-holder-deltas.ts:493`) | refetch on `terminal_trade`; room `holders` absolute balances | server truth | follows the server | refetch |
| Top traders `useTopTraders` (`hooks/use-top-traders.ts:96`) | throttled invalidate | server truth (`ram_top_traders`) | follows the server (path H) | refetch |
| Own portfolio `usePortfolioLiveRefresh` (`hooks/use-portfolio-live-refresh.ts:80`, `:176-184` → `lib/portfolio-refetch.ts:1253` `applyOptimisticSwap`) | own-wallet `terminal_trade` | **incremental delta** | own holding moved by a fake fill | `reconcileAfterSwap` (throttled) |
| Discover (`hooks/use-discover-feed.ts:224`), position cards (`position-token-store.ts:381`), Trenches (`lib/pulse-plane-client.ts:618-660`) | pulse `trade` keyframe / `price_update`; `board:pulse` | replace | fixed by a corrected card keyframe | already works |
| Unknown frames | all | — | old clients drop them with a counter: `ws.ts:2975`; room `room_unknown_kind` `lib/terminal-room.ts:523`, `ws.ts:~2836` | safe to ship |

---

## 2. A complete, bounded source: "slot S abandoned, these are the fills we pushed"

### 2.1 What exists, and why it is not enough

- **`slot_status::subscribe_abandoned`** (`slot_status.rs:1234`). A `tokio::broadcast` with 4,096 capacity (`:147`, `:899-900`), sent from `ingest` (`:912-948`). Two weaknesses:
  - **Best effort.** A verdict that becomes decidable only later (a parent link arriving out of order) is answered by `verdict` but not broadcast (`slot_status.rs:72-80`, G5).
  - **Lossy on lag.** `RecvError::Lagged` is only counted (`exact_counters.rs:3385-3386`). `abandoned_lagged_total` = 0 over 7 d, but a lag still loses verdicts.
- **`phantom_observe`.** Its exposure book stores **counts only, no keys** (`phantom_observe.rs:7-11`, `:156-163`, `:180-185`). It does have a **complete resolver**: after every tracker effect that can move a verdict (`slot_status.rs:964-970`), it re-judges every pending slot with the final `verdict` (`:972-978`). That runs only with `ST_PHANTOM_OBSERVE` on (`:915`).

### 2.2 Decision: a new keyed book, with the same complete resolver

**New module `live_retract.rs`, `ST_LIVE_RETRACT`, default off.**

```text
RetractBook (one std::sync::Mutex, process-global, like phantom_observe::OBSERVER)
  pending: BTreeMap<slot, SlotEntry>                    // only slots not yet confirmed
  SlotEntry {
    first_push: Instant,
    by_mint: HashMap<mint, MintEntry>,
    early_retracted: bool,       // retracted on BypassedByConfirmed, awaiting the final verdict
  }
  MintEntry {
    pre: CardPreImage,           // the card BEFORE the first fill of this slot touched it (§4.1)
    post_price: PriceImage,      // the card's price fields AFTER this slot's last fill (for restore)
    fills: Vec<RetractFill>,     // in push order
  }
  RetractFill { signature, event_index, trader, side_is_buy, sol_lamports, token_amount,
                price_sol, mc_usd, ts, global_fee_lamports, counted: bool, room: Option<RoomTrade> }
  resolved: BTreeMap<slot, Resolution>                  // recent verdicts, for late fills (bounded = window)
```

**When a fill is recorded.** At its first push, and only if its slot is **not already confirmed**: `slot > slot_status::confirmed_watermark()` (a lock-free load, `slot_status.rs:1198`), or `verdict != Confirmed` when a `try_verdict` is cheap. Cost: one relaxed load per fill, plus a mutex push for the ~0.3 s of slots not yet confirmed. Over the ~3,000 pending keys the issue doc estimates (§6.2), that is about 69 fills a slot.

**The hooks.** There are three, because the fill has different shapes on the three paths:

1. **Registry**, at the top of `handle_trade_with_leg` (`registry/mod.rs:13824`) and in `note_dust_trade` (`:13626`). This captures `CardPreImage` on the first touch of `(slot, mint)`. A shared helper `retract_note_card(&prev_state, e)` is used, because the dust branch returns before the counted fold. The fold sites that already call `observe_ws_push` (`:14139`, `:14338`, `:22549`) add the fill's counted fields and global-fee lamports.
2. **Daemon**, in `send_trade_and_stamp_with` (`bin/st-indexerd.rs:168`), after `feed_rooms_from_record` (`:365-367`). This attaches the `RoomTrade` (signature, chain order, amounts, price, mc) to the fill.
3. **`emit_terminal_trade`** (`registry/mod.rs:8229`) and the PumpSwap emit (`bin/st-indexerd.rs:3613`) need no extra hook. They carry the same key, and the FE retracts by the key.

**Resolution is complete: re-judge, never rely on the broadcast.**

1. `slot_status::ingest` (`slot_status.rs:912`) already computes `moved` (`:964-970`). Gate that block on `phantom_observe::enabled() || live_retract::enabled()`. When moved, call `live_retract::notify()`, a `tokio::sync::Notify`. `notify()` is lossless, because it coalesces to "something changed".
2. Worker task `live_retract_resolve`, spawned via `watched::spawn_watched`, the same pattern as the exact-counter workers. It waits on `Notify`, or on a 250 ms safety tick, then:
   - takes `book.pending_slots()`
   - judges them under one tracker lock with BOTH `verdict_early` and `verdict` (`slot_status.rs:820-861`), adding a pub fn `verdicts_both(&[u64])` beside `try_verdicts_early` (`:1183`). This is a blocking `lock()`, which is fine off the writer and feed paths; the writer only `try_lock`s.
   - acts on each outcome as follows:

| verdict for slot S | action |
|---|---|
| `Confirmed` | drop the entry (normal case, ~0.3 s). If `early_retracted`, **restore** (§2.3) |
| `Abandoned(BypassedByConfirmed)`, not yet retracted | **retract** (§4), mark `early_retracted`, keep the entry until the final verdict |
| `Abandoned(Dead \| SkippedByFinalized)` | retract if not yet done; drop the entry; remember `resolved[S] = Abandoned` |
| `Pending`, `Unknown(CoverageGap)` | keep |
| `Unknown(OutOfWindow)` / the entry leaves the 8,192-slot window undecided | drop; count `missed_total{reason="unjudged"}` |

3. **Late fill.** A fill pushed for a slot already in `resolved` as abandoned (arriving after the verdict) is retracted at once on the next worker turn. Count it `late_fills_total`.
4. **The broadcast is not used.** The book is the authority, so G5 (best effort) and `Lagged` cannot lose a slot. The resolver uses the same triggers that make `phantom_observe` complete.

**Bounds.**
- `pending` ≤ the tracker window (8,192 slots).
- Fills are capped at `LIVE_RETRACT_MAX_FILLS` (default 50,000, ~13× a 60 s confirmation stall at the ~69 fills a slot measured).
- Over the cap, a new pending slot is not booked and is counted `missed_total{reason="book_full"}`. Its fills stay visible, as today; the counter makes the leak visible.
- `resolved` ≤ 8,192 slots.

### 2.3 Early or final verdict for the screen: **retract on EARLY, restore on disagreement**

**Facts (MEASURED, production, 24 h to 2026-10-09):**

| Fact | Value | Source |
|---|---|---|
| Slots judged `BypassedByConfirmed` | 49 | `increase(st_indexer_slot_status_bypassed_by_confirmed_total[24h])` |
| Early verdict checked at finality | 49 agree, **0 disagree** | `st_indexer_slot_status_early_verdict_check_total` |
| Final abandonments | 49 `skipped_by_finalized`, 0 `dead`, 0 `unknown` | `_slots_never_confirmed_total` |
| First frame → early verdict | p50 0.07 s, p99 2.51 s | `_verdict_seconds{verdict="bypassed_by_confirmed"}` |
| First frame → final verdict | p50 9.8 s, p99 12.9 s | `{verdict="skipped_by_finalized"}` |
| Fake fill visible today | p50 8 s | `st_indexer_phantom_exposure_seconds` |

**Why reversal is possible but practically never happens.** Reversal needs a third of stake to vote against its own optimistic confirmation (`slot_status.rs:229-235`; doc "Fast abandonment"). The writer gate already acts on the early verdict, but it still double-checks at finality and re-injects on disagreement (`confirmed_gate_early.rs`; doc table at "Keep until final").

**Decision: retract on the early verdict.** It cuts the exposure from a ~10 s median to ~0.1 s (p99 ~2.5 s). To stay exact in the theoretical disagree case, the book keeps the retracted slot's data until the final verdict:

- **Final verdict agrees** (Dead or Skipped). Drop the entry. The exact store's provisional exclusion becomes a removal (§4.1).
- **Final verdict disagrees** (Confirmed). Run **restore**, the mirror of retract:
  - **Exact counters:** clear the exclusion.
  - **Card price:** if the card's anchor still equals the retraction-time image, put back the stored `post_price`.
  - **ATH:** raise it back to `max(card ATH, max price of the restored fills)` through `raise_ath_on_candle_basis` (`registry/mod.rs:18703`).
  - **Global fees:** add them back.
  - **Room:** re-feed the stored `RoomTrade`s as `RoomInput::Trade`. The room tape and ledger re-add them, and the FE receives normal `trades` rows.
  - **`memory_tail`:** re-insert the fills.
  - **Room bars:** `revise` again, so the gate's re-injected CH rows (`released`, reason `disagree`) are reloaded.

  Count every restore in `restored_total`.
- **Fallback.** `ST_LIVE_RETRACT_ON_EARLY=0` retracts on the final verdict only, with no restore path exercised. This is the rollback lever if `disagree` ever moves.
- **Rejected alternative: retract on final only.** It is simpler (no restore), but the fill is visible ~10 s instead of ~0.1 s. Restore costs about 150 lines and one test family, and the early tracker already double-checks at finality.

---

## 3. Wire contract

### 3.1 Frame: room kind `trades_retracted` on `room:events`

**Why a room frame.** The tape, live bars, header stats and ledger all live in the room (`terminal/rooms.rs`). The room is what owns and corrects them, so the room emits the frame **after** it has corrected its own state. The frame then goes only to viewers of that mint (`manager.rs:5004`). A pulse kind would go to every session (`manager.rs:5814`).

**Lists and cards outside the terminal** (Discover, position cards, Trenches, board) need **no new frame**. They replace their state from the corrected card, which is published as a forced full `PulseEvent::Trade` / `Migrated` keyframe (see §4.1, item 7).

**Shape** (msgpack map, `to_vec_named`, like every room frame, `fanout/room_bridge.rs:80-86`):

```text
{ kind: "trades_retracted",
  v: 1,                                   // FE ignores v > known
  seq: <room seq>,                        // numbered like `trades`; an old FE drops it and sees a gap -> harmless rehydrate (use-trades.ts:157-191)
  pub_ms,
  retracted: [ { slot, signature, event_index, ts, trader } ... ],   // CUMULATIVE: every fill of this mint retracted in the last 60 s
  restore:   [ TapeRow ... ],             // twins: the surviving real copy of a retracted signature, if the room tape holds one (§4.3)
  reinstated:[ TapeRow ... ],             // disagree restore (rare): rows put back
  card: { price_usd, market_cap_usd, ath_market_cap_usd, global_fees_paid_sol, tx_count, buy_count, sell_count, total_volume_sol, total_fees_sol },
  bars_from_ts: <min ts of retracted fills>  // informs the FE; the room also sends its normal `bar_reset` (§4.4)
}
```

**Cumulative and idempotent.** Each frame repeats all retractions of the mint from the last 60 s; that is at most a few hundred rows a day in total. Keep-latest conflation therefore never loses one. Applying a frame twice changes nothing.

**`TapeRow` gains two fields:** `#[serde(default)] slot: Option<u64>` and `event_index: Option<i32>`. They are additive: room rows are msgpack maps, and the existing fields already use this pattern (`rooms.rs:875-897`). The FE can then match a row by `(signature, slot)`, and the server tape can find it. `TapeRow::from_trade` (`rooms.rs:900-921`) fills them from `RoomTrade.chain_order` (`rooms.rs:298`).

### 3.2 Compatibility

- **Old FE.** An unknown room kind is dropped and counted (`terminal-room.ts:523`; `ws.ts:~2836`). Unknown `TapeRow` keys are ignored, since msgpack map decoding is by name. Old clients keep today's behaviour, with the corrected card, `bar_reset` and HTTP still applying.
- **Version.** `v` is in the frame. No negotiation is needed. The FE may also gate on a `connected` capability later (`ws.ts:2985` pattern), but this is not required.

### 3.3 ws-server: one small change (`crates/st-ws/src/manager.rs`)

- `room_backlog_scope` (`:999-1043`): add `if kind == "trades_retracted" { return format!("{mint}|retract"); }` so a `stats`, `bar` or `cohorts` frame cannot supersede it. This mirrors the `bars` and `holders` fixes.
- `st_common::metrics_realtime::event_for_room_kind` (`metrics_realtime.rs:410-424`): add the label `room_retract` (a test pins the label set).
- Forwarding needs no change: pass-through (`redis_bridge.rs:1399-1418`).

---

## 4. Server-side state to correct on retraction (first build in scope unless marked)

Order in the worker, per retracted slot S, ascending (so consecutive abandoned slots of one fork chain correctly):

### 4.1 Card (registry). New `TokenRegistry::retract_fills(mint, slot, &MintEntry) -> RetractOutcome`, under the `by_mint` entry guard, in place, like `exact_counters_republish` (`registry/mod.rs:16496-16541`)

1. **Price, mcap, reserves, liquidity, bonding %, price pin.**
   - **Restore when S is still the card's anchor.** If `card.last_slot == S`, no later fill repriced the card. Restore `pre`: the price fields, reserves, `price_pin` / `price_pin_slot` (`registry/mod.rs:4014`, `:4024`), `last_signature` / `last_slot` / `last_trade_at`.
   - **Chain through an earlier abandoned slot.** If `pre.last_slot` is itself an abandoned or early-retracted slot in the book, use that slot's `pre` instead.
   - **Leave it when a later fill moved it.** If `card.last_slot > S`, a later fill already repriced and re-anchored the card. That is the common case: the confirmed chain continues at slots above S, because the bypassing link jumps `P < S < C`. Leave the price alone.
   - **Why the pin must be restored too.** Otherwise a late real fill below S is refused by `pin_price_to_close` (`:18845`) and by `update_with_trade` (`:35314`).
   - **Effect:** removes the chain catch-up hazard. `until: last_signature` with a phantom signature (`chain_catchup.rs:45-47`, `:1655`) is the 184 fake anchors/day.
   - USD fields are recomputed with the current SOL/USD, as in `update_with_trade` (`:35559-35575`).
2. **ATH** (raise-only today: `bump_ath_from_trade` `:33533`, `raise_ath_on_candle_basis` `:18703`, `merge_candle_ath` `:16299`).
   - **When it applies.** Only if the card's ATH was raised by a fill of S. Each `RetractFill` notes whether `raise_card_ath_from_record` returned true (the `CardAth` hook site, `bin/st-indexerd.rs:347`).
   - **New ATH.** `max(pre.ath, max price over the card's fills since pre's instant that are not retracted)`.
   - **The fills since then come from `memory_tail`**, which keeps 120 s per mint (`memory_tail.rs:66`). The early verdict is ≤2.5 s p99 and the final is ≤13 s p99, so the window is always inside it.
   - **Applied through the existing lowering door** `set_ath_on_candle_basis` (`:18945`, owner repair, may lower). It moves `ath_price_set_at`, so the commit-door max-merge does not resurrect the old value.
   - **Fallback.** If `memory_tail` cannot cover the interval (killed by `TERMINAL_MEMORY_FIRST_CANDLES=0`, or a gap of more than 120 s), call the existing recompute `reset_ath` (`:9158`, used by the recompute path `:25372`). Its CH `mint_price_summary` read is exact once the gate is on (`ch_row` exposure = 0). Count it `ath_recomputed_total`.
3. **Counters (exact store owns the card).**
   - Early verdict: `ExactStore::exclude_slot(S)`, a new provisional mark on the overlay entries recorded at S. The value excludes them. Final agree: `retract_slot(S)`, existing (`exact_counters.rs:2306`). Disagree: `include_slot(S)`.
   - The existing final-verdict worker stays (`:3367`). An exclusion followed by the final removal is idempotent.
4. **Counters (store does NOT own the card: pending, parked, fallen back).** This is the 147 vs 585 gap (§1.1).
   - Subtract each counted fill (`counted: true`) from `tx_count`, `buy_count`/`sell_count`, `counted.*`, `total_volume_sol`, `total_fees_sol`, with the same expressions `update_with_trade` added (`:35582-35633`).
   - **A rebuild's raise-only write cannot resurrect them.** The durable rows never existed (the gate drops them; `ch_row` = 0), and the rebuild reads the store.
5. **`global_fees_paid_sol`.** Subtract the fill's `tx_per_event_fee_lamports_for_trade(...)` (`:35631`), stored in lamports at push time.
   - **INFERRED:** the durable `pulse.token_card.global_fees_paid_lamports` (`token_card.rs:~722`) takes the corrected value at its next card image. Verify in the issue-2 build that the fold (`ROW_STAMP`/`FOLD`) is not also double-subtracting.
6. **`last_updated = now`.** The Redis snapshot rewrites a dirty card within 1 s (`persistence/snapshot.rs:97-118`). This fixes path I and st-api's price read with no snapshot code.
7. **Publish.** Send the card as a **forced keyframe** `PulseEvent::Trade` / `Migrated`. Add `force_keyframe` so `TradeKeyframer::maybe_downsample` (`fanout/redis_bridge.rs:169-232`) does not turn it into a `price_update`; without it the counters wait for the 10 s keyframe (INFERRED from `:75`). The same fix benefits `exact_counters_republish` today.
8. **Room correction.** If the mint has a room, send `RoomInput::Retract` (§4.3).

**Not in the first build** (each counted so its size is known):
- **Windows** (`update_windows`, `:14177`). Rolling 5m/1h/24h stats that age out by design, so they are bounded, not permanent. The REST view reads them. Count `not_corrected_total{field="windows"}`.
- **Cohorts and KOL record** (`holders.note_buy`/`note_sell` `:13987`/`:14005`; `record_or_stage_kol_trade` `:26340`). Derived classification, not displayed values. Fixing them means undo semantics inside the cohort engine. Follow-up after measuring, `not_corrected_total{field="cohorts"|"kol"}`.
- **Sticky flags:** `is_mayhem` (`:35324`), DBC instant-graduation latch (`:11183`), final-stretch crossing (`:14242`). Rare. Count the case where a retracted fill was the one that set them.

### 4.2 `memory_tail` (`terminal/memory_tail.rs`)

- **Key change.** Make the key `(signature, event_index, slot)` instead of `(signature, event_index)` (`:116-127`). A real twin at another slot is then kept, not refused as a duplicate (today it is lost from served candles). Same-slot redeliveries are still deduped. The room's `FedKeys` already includes the slot (`terminal/room_feed.rs:391-508`), so the two now agree.
- **New `memory_tail::retract(mint, slot, keys) -> usize`.** Removes the matching `RoomTrade`s from the `VecDeque` and the key set. Served candles (`http_server.rs:914-931`) are then exact on the next read.

### 4.3 Room (`terminal/rooms.rs`): new `RoomInput::Retract { slot, fills: Vec<(signature, event_index)>, card: RetractCard, restore: bool }`

- **Tape** (`TradeTape`, `:927-958`). Add `remove(|row| row.signature == sig && row.slot == Some(S))`.
  - **Twins.** If another row with the same signature (another slot) remains, put it into the frame's `restore` list. The FE kept the earliest copy and dropped that one (`terminal-trade.ts:992`).
  - **Snapshot.** The `room_ledger` tape snapshot (`room_ledger.rs:42`) is refreshed on the next coalesce tick by marking the room dirty (`rooms.rs:3175-3196`). That fixes `ram_trades` (path H).
- **Ledger** (`WalletStats`, `:984-1005`). Subtract `bought_sol`/`sold_sol`/`*_tokens` and `buys`/`sells`, then remove the wallet if `buys + sells == 0`.
  - `first_ts`/`last_ts` and the sticky flags are not reversible: accepted. They are a display hint, and `last_ts` is at most seconds off.
  - This fixes `ram_top_traders` (path H).
- **Live bars.** Call the existing `live.revise(min_ts, max_ts)` (`room_bars.rs:710-760`) with reason `retraction` (a new label for `revise_as`).
  - It stops publishing the touched open buckets, queues `bar_reset`, and seals FINAL with a second `bar_reset` (`finalize`) once `complete_to` passes.
  - The reload reads ClickHouse, which never had the phantom (the gate drops it), merged with the corrected `memory_tail`.
  - `live_tail` (path G) stops serving the tainted buckets through the same `held_before` mechanism.
- **Header and ATH.** Set `last_price_usd`/`last_mc_usd` from `card` and publish `stats`.
  - Lowering the room's climb-only peak uses the existing `apply_ath_repair` (`rooms.rs:1881-1895`, replace not max) with the card's new `ath_price_sol` and `ath_price_set_at`.
- **Frame.** Emit `trades_retracted` (§3.1) on the coalesce tick, after `stats` and `bar_reset`.
  - The room keeps a 60 s list of retracted fills for the cumulative frame (≤ a few hundred entries).
  - On `restore: true` (disagree), re-apply the stored `RoomTrade`s through `apply_trade` and list them in `reinstated`.
- **No room open** (nobody viewing). No room work and no frame. Only the card, `memory_tail` and the card keyframe are corrected, and a later viewer reads corrected HTTP state.

### 4.4 Holders (stream B)

**Not in the first build.** Separate PR, stream 4. Reasons:

1. It is another subscription with **absolute** account state. A real update at a slot ≥ S overwrites it, and after a fork the canonical chain continues above S, so a phantom balance survives only if that wallet never moves again. Even then the hourly re-bootstrap removes it (`holder_stream.rs:579`; `holder_ledger.rs:2679-2690`). It is bounded, not permanent.
2. Its size is UNKNOWN (issue §9 U5). No exposure surface counts it (`phantom_observe.rs:83-92` has no holder surface).
3. The undo needs a fence-aware write. `set_balance` rejects anything below the row's slot (`holder_ledger.rs:2496-2513`), so a `restore_balance(owner, pre_raw, pre_slot, only_if_row_slot == S)` is new ledger API, with tombstone handling (`:2531-2532`) and a `RoomInput::HolderBalance` re-send.

First build: record a `holder_ws` surface (`HolderFrame` slot) in `phantom_observe` so the follow-up is sized by data. Stream 4 then puts `(mint, owner, pre_raw, pre_slot)` in the same book and calls `restore_balance` at retraction.

### 4.5 Explicitly out of scope

- **Bots** (`signals:trades`, step 8, P1).
- **Durable tables.** The gate already keeps phantoms out: `ch_row` = 0. Leaks are counted by I3-T01, which is not being built.

---

## 5. Frontend changes (silent, P2)

The frame arrives as a room frame (`ws.ts:2826-2860` → `parseRoomFrame` → `deliverRoomFrame` `:2328` → `onRoomFrame` listeners `:2273`).

1. **Decode.** In `lib/terminal-room.ts`: add `trades_retracted` to the `RoomDataFrame` union (`:86`) and a case in `parseRoomFrame` (`:503`). Ignore `v > 1`. Add `slot?`, `event_index?` to `RoomTapeRow` (`:27`), and map them in `roomTapeRowToMintTrade` (`lib/room-tape.ts:44`) onto `MintTrade` as `slot?`/`event_index?` (`lib/ws.ts:885`). Then update `feedTypeForRoomFrame` (`ws.ts:1139`) and `eventForRoomKind`/`isRoomDataKind` (`lib/realtime-telemetry-labels.ts:296`, `:606`).
2. **Tape** (`hooks/use-trades.ts`, in the existing `onRoomFrame` listener `:168-207`):
   - New pure `applyTapeRetraction(prev: MintTrade[], f): MintTrade[]` in `lib/terminal-trade.ts`, beside `mergeTapeBatch` (`:992`). It:
     - removes rows with `tx_hash === signature && (row.slot === slot || row.slot == null)`;
     - then, for each `restore` row whose signature is no longer present, inserts it in timestamp order;
     - then merges `reinstated` through `mergeTapeBatch`.
   - Apply it with `qc.setQueryData(queryKeys.token.trades(mint), prev => applyTapeRetraction(prev, f))`.
   - Also evict the signatures from `terminalTradesCache` (`terminal-trade.ts:~1050-1150`) and from the 150 ms batch buffer (`use-trades.ts:121`), so a buffered fake row is not re-merged.
   - Invalidate the per-trader keys by prefix (`query-client.ts:999`).
3. **Render copies.**
   - `useKeptTapeRows` (`hooks/use-kept-tape-rows.ts:37`): expose `forget(signatures)` and call it from a small `onTradesRetracted` bus in `use-trades.ts`.
   - `useFrozenFeedRows` (`trades-table.tsx:1698`): filter the frozen list by the same set on the next render.
4. **Chart.**
   - **Server live bars (default).** No code. The room sends `bar_reset` (§4.3), handled at `trenchers-datafeed.ts:6941`.
   - **Fallback fold.** In the `pulse_event` path (`:6554`), subscribe to the retraction bus. Drop the signatures from `heldTrades` (`:6541-6552`), then call `scheduleServerReset("retraction", bars_from_ts)` (`:6169`), the same swap a `bar_reset` triggers.
   - **Bubbles.** `clearMarks()` + `refreshMarks()` (`lib/tradingview/apply-bubble-selection.ts:36-37`), only if a retracted fill is inside the visible range.
5. **Header.**
   - Apply `card` through `patchTokenViewWithTrade(prev, headerPatchFromCard(f.card))` (`lib/token-view-patch.ts:83/114`).
   - In the patch and in `keepMonotoneLive` (`:150`, `:208/238`), allow `global_fees_paid_sol` to go **down** only when the patch is marked `{ retraction: true }`.
   - Room `stats` already replaces price, MC and ATH (`use-terminal-fast-paint.ts:108-122`).
6. **Holders and top traders.** One throttled invalidate on the retraction bus: `useHolders` (`hooks/use-holders.ts:214`), `useTopTraders` (`hooks/use-top-traders.ts:96`). The server state is already corrected (§4.3).
7. **Own portfolio.** If any `retracted[].trader` is one of the user's wallets, call `reconcileAfterSwap` immediately (`lib/portfolio-refetch.ts`, from `hooks/use-portfolio-live-refresh.ts:176-184`). That refetches the truth instead of reversing the optimistic delta.
8. **Telemetry.** `rtAnomalyDetail`-style counters `retract_frames`, `retract_rows_removed`, `retract_rows_restored`. No UI element, no toast (P2).
9. **Flag.** `VITE_LIVE_RETRACT`, default on in code once the backend flag exists. The handler is inert if no frame arrives.

---

## 6. Build plan

| # | Stream / PR | Repo / branch base | Flag (default off) | Depends on |
|---|---|---|---|---|
| R1 | **Book + resolver + card correction + memory_tail + forced keyframe** (`live_retract.rs`; hooks in `registry/mod.rs`, `bin/st-indexerd.rs`; `slot_status.rs` `verdicts_both` + notify; `exact_counters.rs` exclude/include; `memory_tail.rs` key + `retract`; `fanout/broadcast.rs` `force_keyframe`) | solana-terminal → `dev` | `ST_LIVE_RETRACT` (needs `ST_SLOT_STATUS`); `ST_LIVE_RETRACT_ON_EARLY` (default 1 when the main flag is on); `LIVE_RETRACT_MAX_FILLS` | none |
| R2 | **Room correction + `trades_retracted` frame + `TapeRow.slot/event_index`** (`terminal/rooms.rs`, `room_bars.rs` reason label, `room_ledger.rs`) | solana-terminal → `dev`, on R1 | the same `ST_LIVE_RETRACT` | R1 |
| R3 | **ws-server backlog slot + metric label** (`st-ws/src/manager.rs:999-1043`; `st-common/src/metrics_realtime.rs`) | solana-terminal → `dev` (independent; it can merge first) | none needed: inert until the kind exists | none |
| R4 | **Frontend handler** (§5) | trenchers_fe → `dev` | `VITE_LIVE_RETRACT` | the frame contract only; it can be built in parallel against a fixture |
| R5 | **Holders undo** (§4.4) and the `holder_ws` surface | solana-terminal | `ST_LIVE_RETRACT_HOLDERS` | R1, plus data from the surface |

### 6.1 Tests

**R1 (unit, pure where possible):**
- Book: record, then each verdict outcome, for every row of the §2.2 table, including a late fill, out-of-window, a full book and the window bound.
- Completeness: a slot whose verdict becomes decidable only through `repair_with_new_link` (the G9 path) is still retracted. This is the test that the broadcast would fail.
- Early → agree: one retraction, no restore. Early → disagree: an exact restore of price, ATH, counters and fees.
- Price restore when S is the anchor, and the chain through two consecutive abandoned slots. No restore when a later fill re-anchored the card.
- ATH lowered when a retracted fill raised it. Kept when a later real fill is higher. Recompute fallback when `memory_tail` cannot cover.
- Exact-owned and non-owned counter paths. Global fees subtract.
- `memory_tail` twin kept by slot, and `retract` by key.
- Forced keyframe not downsampled.
- **Source-scan test:** the resolver never subscribes to `subscribe_abandoned`.

**R2:**
- Room: tape remove by `(signature, slot)`; twin `restore`; ledger subtract and wallet removal; `revise` reason `retraction` queues `bar_reset`; `stats` and ATH repair.
- Frame: cumulative 60 s list; idempotence; msgpack round-trip, including an old-FE decode of `TapeRow` without the new keys.

**R3:** `room_backlog_scope("m","room_other","trades_retracted",_) == "m|retract"`; metric label pinned.

**R4 (FE):**
- `applyTapeRetraction` table tests: remove; twin replace; reinstated; slot-less rows; idempotent.
- `parseRoomFrame` round-trip; unknown `v` ignored.
- The header patch lowers fees only on retraction.

**End to end (issue §8 X5):** testing-cluster replay with an injected abandoned slot and a fork pair. Check the card, the room frames, `/terminal/{mint}/trades`, served candles and `ram_top_traders`.
- Staging cannot run the feed (no Helius spend). R1/R2 tests therefore drive `slot_status::ingest` with synthetic `SlotUpdate`s through a test-only feeder.

### 6.2 Metrics (`st_indexer_live_retract_*`, rendered at zero when the flag is on)

| Metric | Labels / meaning |
|---|---|
| `slots_total` | `{verdict="early"\|"final"}`: slots retracted |
| `fills_total` | `{surface="card"\|"room_tape"\|"memory_tail"\|"ledger"}` |
| `restored_total` | `{surface}`: disagree path |
| `missed_total` | `{reason="unjudged"\|"book_full"}` |
| `late_fills_total` | fills pushed after their slot's verdict |
| `ath_lowered_total` | |
| `ath_recomputed_total` | |
| `price_restored_total` | |
| `not_corrected_total` | `{field="windows"\|"cohorts"\|"kol"\|"sticky"}` |
| `seconds` | first push → retraction applied, `{verdict}` |
| `book_slots`, `book_fills` | gauges |
| `frames_total` | room frames emitted |

On the ws side, the existing `rt_events_*{event_type="room_retract"}` carries it via R3's label.

### 6.3 Production checks to add to `solving/solved-todo-later.md` (same turn each PR ships)

1. **After R1 is deployed with the flag on, 24 h:**
   - `live_retract_slots_total{verdict="early"}` ≈ `slot_status_bypassed_by_confirmed_total`, and the final count ≈ `slots_never_confirmed_total{outcome!="unknown"}`.
   - `fills_total{surface="card"}` ≈ `phantom_exposure_total{surface="card_counters"}`. That is the 147 vs 585 gap closed.
   - `missed_total` = 0; `restored_total` = 0, or every restore matched by `early_verdict_check_total{result="disagree"}`.
   - `phantom_exposure_seconds{surface="ws_push"}` stays as it is: it measures to the final verdict. Read `live_retract_seconds{verdict="early"}` p99 < 3 s instead.
2. **Anchor hazard gone:** `registry_out_of_order_fills_total{source="non_live"}` and catch-up RPC calls per walk drop (issue §9 U9).
3. **ATH spot check:** for 3 tokens with `ath_lowered_total`, the card ATH equals `pulse.mint_price_summary` (`ch_query`).
4. **After R2 + R3 + R4, one retracted slot traced end to end:**
   - `/terminal/{mint}/trades` (RAM) holds no row with that signature at S.
   - Served candles for the second match ClickHouse.
   - The ws `room_retract` counter > 0 with `reason="conflated"` drops = 0.
   - FE telemetry `retract_rows_removed` > 0.
5. **Snapshot check:** the Redis `registry:snapshot` entry of a retracted card holds the restored `last_signature` within 2 s.
6. **Rollback levers:** `ST_LIVE_RETRACT=0` restores today's behaviour exactly. `ST_LIVE_RETRACT_ON_EARLY=0` means final-only.

---

## 7. Open items (for the build, not for Anand)

- **INFERRED, verify in R1:**
  - the cause of the 147 vs 585 gap: non-owned cards;
  - the keyframe downsample delaying counter republish;
  - `pulse.token_card` global-fees convergence.
- **Prune the windows, cohorts and KOL items** from §4.1 only after their `not_corrected_total` is measured.
- **Holders (R5):** size first with the `holder_ws` surface.
