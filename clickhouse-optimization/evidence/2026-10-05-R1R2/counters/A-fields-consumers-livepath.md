# Counters on the token card: fields, consumers, live path (A + registry half of B)

Date: 2026-10-05. Source: read-only export of deployed commit `af9b3b44b` (solana-terminal). All paths are under `crates/`; `reg` = `st-indexer/src/registry/mod.rs`, `idx` = `st-indexer/src/`. Frontend = `trenchers_fe` HEAD 456f2638 (main), paths under `src/`. Test code ignored. Nothing was run against production.

Status tags: **[V]** verified by reading the code at the cited line, **[C]** stated by a code comment at the cited line (not independently traced), **[I]** inferred.

---

## A. Counter-like fields on the card

The card is `TokenState` (`reg:3446`). Its `Serialize` impl is the wire for HTTP, WS/Redis frames and the board projection; windows are flattened into it (`reg:4334-4336`). Bots get a typed mirror, `SignalsStateCore`, built in `signals_state_core` (`reg:12048-12180`).

### A.1 Lifetime ("running") counters

| Field | Type | Line | Additive? | On FE wire | On bot wire |
|---|---|---|---|---|---|
| `tx_count` | u64 | reg:4090 | yes, +1 per fill; seeded 1 on a witnessed CREATE (genesis ADD) | yes | yes (reg:12148) |
| `buy_count` | u64 | reg:4088 | yes | yes | yes (reg:12146) |
| `sell_count` | u64 | reg:4089 | yes | yes | yes (reg:12147) |
| `total_volume_sol` | f64 (6 sig figs on wire) | reg:4096 | yes (net of wash-matched PumpSwap legs live; GROSS after a rebuild) | yes on full card; NOT on the board | yes (reg:12149) |
| `total_volume_usd` | Option<f64> | reg:4100 | NOT additive: `total_volume_sol x current SOL/USD`, revalued on each trade (reg:35056-35058, reg:22105-22107) and on rebuild (reg:15804) | yes | yes |
| `total_fees_sol` (venue fees: protocol + creator) | f64 | reg:4102 | yes | yes | yes |
| `global_fees_paid_sol` (Axiom "Global Fees Paid": network fee + counted tips + router share, per trade EVENT) | f64 | reg:4126 | yes | yes | yes |
| `global_fees_since` | Option<DateTime> | reg:4170 | label, derived at every commit door | yes (absent when None; `null` on board) | no |
| `counted: CountedTally {tx, buys, sells, vol_lamports}` | u64 x4 | reg:4094, struct reg:3164-3178 | yes; the NET population (excludes fully wash-matched PumpSwap legs) | **no** (`#[serde(skip)]`, reg:4093) | no |
| `last_trade_at` / `last_signature` / `last_slot` | | reg:3768-3770 | last-value, monotone | yes | yes |

No unique-trader / unique-buyer / maker counter exists on the card. Grepped `unique_|uniq|makers|distinct_|traders_count|buyers|sellers` over `reg` fields: the only trade-derived wallet counts are `tier2.kol_count`, `tier2.pro_traders_count`, `tier2.bundler_count` (reg:2615-2700), which are set memberships maintained by the holder ledger and reconcilers, not per-trade additive counters. **[V] NOT FOUND**: buyers/sellers/makers per window. (A `unique_traders` count does exist, but on the bot signals tally, not the card: see A.5.)

### A.2 Windowed counters: `WindowVols` (reg:2247-2347)

| Keys | Type | Windows |
|---|---|---|
| `volume_{5m,1h,6h,24h,1m,30m}_sol` | f64 | all six |
| `volume_{5m,1h,6h,24h,1m,30m}_usd` | Option<f64> | all six |
| `buy_volume_{5m,1h,6h,24h}_usd`, `sell_volume_{..}_usd` | Option<f64> | four (no 1m/30m) |
| `buy_count_{5m,1h,6h,24h,1m,30m}`, `sell_count_{..}` | u32 | all six |
| `price_change_{5m,1h,6h,24h,1m,30m}` | Option<f64> | not a counter (first priced point to newest) |

Net flow is not a stored key: FE derives buy minus sell; `WinAgg::net_vol_sol` (idx `window_ring.rs:206`) feeds the Discover ranker only.

Window implementation [V]: one `WindowTracker` per mint (`window_ring.rs:213`), a **per-trade `VecDeque<Pt>`** holding every trade of the last 24h in ARRIVAL order (`window_ring.rs:215`), plus one running aggregate per window with a forward-only cursor; a point is added to all windows on arrival and subtracted from each once as it ages out (`WinAgg::add/sub`, `window_ring.rs:165-198`). Granularity = one point per fill, time = block time in whole seconds. Spans: `WINDOW_SECS = [300, 3600, 21600, 86400, 60, 1800]` (`window_ring.rs:107`). "Now" for eviction is the highest trade time seen, so idle mints decay only through the registry sweep (`decay_quiet_windows`, reg:26498) and, independently, every serializer masks a window to zero once its whole span has passed since the newest trade (`masked_at`, reg:2386-2446; hook `serialize_windows_masked`, reg:2454). USD window values are SOL x the current oracle rate at write time (`write_window_vols`, reg:32680).

Windows are **not persisted** in the Redis snapshot (`persistence/snapshot.rs:2998` restores `WindowVols::default()`); they are re-primed from ClickHouse at boot and by the trade backfill (`prime_window_trade*`, reg:12196-12241; callers `trade_backfill.rs:8145`, `:9667`). Primes are additive `record` calls with no dedup of their own; the backfill primes only rows it confirmed written (`trade_backfill.rs:8134-8147`).

### A.3 Lifetime or since-adoption? What labels a value as partial?

- Cards born from a witnessed CREATE: `tx_count: 1`, `counted.tx: 1`, everything else 0, `seen_create: true`, `history_complete: true` (reg:5101-5102, reg:5187-5198). Lifetime by construction.
- Every other birth starts at ZERO and counts since adoption until a rebuild lands (see B.5). The doc on `set_cumulative_counters` says so: "Fixes mid-life-adopted tokens whose shell started every counter at zero (volume reading $135 when the chain says $3K)" (reg:15712-15714).
- `history_complete: bool` (reg:3547) is the "we hold history from birth" flag. It is on the full card JSON (`/pulse/token`, WS card frames) but **not in `BOARD_CARD_FIELDS`** (`board_publisher.rs:169-243`), and **the frontend never reads it** (grep `history_complete|historyComplete` in trenchers_fe/src: one comment only, `lib/tradingview/pulse-candles.ts:116`). The "still backfilling dot" the Rust comment promises (reg:3541) does not exist in FE main. It is flipped one-way to true by `set_history_complete` (reg:27507) when the trade backfill reaches birth (`trade_backfill.rs:11018-11020`). It IS persisted in the snapshot (`snapshot.rs:2631`, `:2819`) despite the field doc saying restored cards read false.
- `global_fees_since` (reg:4170) labels Global Fees Paid as partial (since max(2026-09-16 fee-leg cutover, detected_at) when that is more than 60s after a proven pool birth). On the board and full card. **FE does not read it** (grep `global_fees_since|globalFeesSince`: 0 hits).
- `/terminal/{mint}/status` returns chart-history completeness (`http_server.rs:4294`, `:4764-4784`), consumed by FE for the "Preparing full history" chart badge only (`lib/tradingview/pulse-candles.ts:129-133`).
- Nothing labels `tx_count` / `buy_count` / `sell_count` / `total_volume_*` / `total_fees_sol` as partial to a client or a bot. **[V] NOT FOUND** (grepped `counters_complete|history_covered|partial|since` on the card struct).
- The wash predicate's input (`counted`) is explicitly since-adoption forever: "nothing re-derives this pair. A card adopted mid-life is judged on the fills observed since adoption" (reg:3142-3145).

### A.4 Consumers

**(a) HTTP (indexer `http_server.rs:7855-7880`)**: `/pulse/new`, `/pulse/final_stretch`, `/pulse/migrated`, `/discover/{top,trending,early,surging,dex_screener}`, `/search`, `/pulse/token/{mint}`, `/terminal/{mint}/snapshot`. All serialize `TokenState`, so JSON keys = field names above.

**(b) WS / fanout**: `PulseEvent::{New, Trade, Migrated, FinalStretchEntry, MetadataUpdate, Evict}` (`fanout/broadcast.rs:162`) each carry the full `Arc<TokenState>`. The Rev 5 board feed carries only `BOARD_CARD_FIELDS` (`board_publisher.rs:169-243`): `tx_count`, `buy_count`, `sell_count`, `total_volume_usd`, `total_fees_sol`, `global_fees_paid_sol`, `global_fees_since`, `volume_{5m,1h,6h,24h}_usd`, `buy_count_{5m,1h,6h,24h}`, `sell_count_{5m,1h,6h,24h}`. NOT on the board: `total_volume_sol`, all `*_sol` window volumes, `buy_volume_*`/`sell_volume_*`, 1m/30m windows, `history_complete`.

**(c) Server-side filters**

| Where | Rule | Reads |
|---|---|---|
| `pulse_filter.rs:311-334` `matches_metrics` (params `txns_min/max`, `buys_*`, `sells_*`, `vol_*`, `fees_*`, doc `pulse_filter.rs:33-36`) | inclusive range, missing value fails | `s.tx_count`, `s.buy_count`, `s.sell_count` (LIFETIME); vol = first present of 24h/6h/1h/5m USD window then `total_volume_usd`; fees = `global_fees_paid_sol` else `total_fees_sol` |
| Wash/copycat suppression `card_wash_fingerprint` (reg:1173-1240), hides a card from Discover, all three trenches columns and both WS pushes | (a) `counted.tx >= WASH_MIN_TXNS(500)` and buy/sell symmetry and mean trade <= threshold; (b) `counted.tx / holder_count` | `counted` only (never the displayed counters) |
| Discover ranker `discover_score_inputs` (reg:30199-30216) | card skipped if window `txns() == 0`; score uses window vol, txns, net vol | the `WindowTracker` directly |
| Page sort tie-break | `buy_count` desc (reg:29154, :29355, :29530) | lifetime `buy_count` |

Quoted predicate (`pulse_filter.rs:327-334`):
```rust
        self.liq.matches(s.liquidity_usd)
            && self.vol.matches(vol)
            && self.mcap.matches(s.market_cap_usd)
            && self.bcurve.matches(Some(s.bonding_curve_pct))
            && self.fees.matches(fees)
            && self.txns.matches(Some(s.tx_count as f64))
            && self.buys.matches(Some(s.buy_count as f64))
            && self.sells.matches(Some(s.sell_count as f64))
```
Discrepancy to note: `pulse_filter.rs:3-8` says the FE now sends filters as query params; FE main at 456f2638 sends none (only `?source=`) and applies the same predicate client-side (`lib/apply-trenches-stage-filters.ts:377-400`). Either FE main is behind the backend or the FE half is unmerged. [I]

**(d) Bots**: see section A.5 (from the bot-crate sweep).

**(e) Frontend (trenchers_fe/src)**

| Key | Declared | Rendered |
|---|---|---|
| `tx_count` | `lib/api.ts:33-35`, `lib/ws.ts:528` | Trenches row "TX" `components/trenches/token-list-row.tsx:1098` -> `live-cells.tsx:48`; bot watch card `components/ai-agent/global-watch-rich-card.tsx:915` |
| `total_volume_usd`, `volume_*_usd` | `lib/api.ts:130,197-210` | Trenches volume cell = first positive of 24h, total, 1h, 5m (`live-cells.tsx:78-82`); terminal header "5m Vol / Buys / Sells / Net Vol." `components/terminal/terminal-header-volume-stats.tsx:257-300` |
| `buy_count_*`, `sell_count_*` | `lib/api.ts:166-186`, `lib/discover-top.ts:118-132` | Discover table "TXNS" = buys + sells of the selected window (`lib/discover-top.ts:387`, `components/discover/discover-table.tsx:286-301`) |
| `global_fees_paid_sol`, `total_fees_sol` | `lib/api.ts:140,148` | "F" cell (`live-cells.tsx:100-104`), terminal "Global Fees Paid" (`components/terminal/terminal-token-header.tsx:512`); resolver falls back to venue fee `lib/global-fees.ts:37-46`; FE applies its own raise-only max to this one field (`token-view-patch.ts:103-124`) |
| filters | `components/trenches/trenches-filters-constants.ts:168-177` (`txns`, `numBuys`, `numSells`, `volume`, `globalFeesPaidSol`) | predicate `lib/apply-trenches-stage-filters.ts:377-400`; Discover's txns/buys/sells filters read LIFETIME `tx_count`/`buy_count`/`sell_count` while the table shows the windowed value (`discover-filters-foreign.ts:495-496`); Monitor `lib/monitor-filters.ts:145` |

FE never computes counters locally from trade frames (it copies server values, `store/live-mints-store.ts:308`). FE reads no `volume_*_sol` key and no 1m/30m buy/sell volume.

### A.5 Bot / sniper consumers

Source: a sweep of st-common, st-sniper, st-botd, st-engine, st-copytrade, st-bus, st-ws, st-ws-server, st-api, st-mcp, st-analysis, st-wallet-tracking by a sub-agent; the lines marked (checked) I re-read myself.

**Headline: no bot gate reads the card's lifetime `tx_count` / `buy_count` / `sell_count` / `total_volume_*`, and no gate reads any windowed counter.** The only production gates on trade counts are in `st-sniper/src/bot_decision.rs` and they read `ev.signals` (`TradeSignals`, `st-common/src/signals.rs:94`), a SEPARATE per-mint tally kept by `TradeSignalsTracker` (`st-indexer/src/trade_signals.rs`) that counts only since that tracker was created. The one gate on a card counter is Global Fees Paid.

Wire structs:
- `SignalsStateCore` (`st-common/src/signals.rs:282`) carries lifetime card copies: `buy_count` :459, `sell_count` :461, `tx_count` :463, `total_volume_sol` :465, `total_volume_usd` :467, `total_fees_sol` :469, `global_fees_paid_sol` :492, and `windows: WindowVolsWire` flattened at :496 (struct :179-256, the same 38 window keys as the card).
- `TradeSignals` (:94): `unique_traders` u32 (:97; `HashMap` length, stops growing at `WALLET_CAP = 512`, `trade_signals.rs:54` (checked)), `buys`/`sells` (:99-100, non-creator), `total_volume_lamports` (:103, all trades), `recent_buy_ratio_bp` (:146, last 5/10/20 trades), `first_window_vol_bp` (:149, first 5/10/30 s after create), `max_wallet_share_bp` (:152), `non_creator_trades` (:154), `dev.{buys,sells,buy_lamports,sell_lamports}` (:80-87). All "since tracker start". `spread_birth_anchored` (:140) is the only partial-history flag and covers the buy-spread ladder only.
- `counted` and `history_complete` are not on the bot wire.

Gates (`evaluate_buy_signals_at`, `bot_decision.rs:1487`; config `BotConfig`, `st-common/src/types.rs:1067`):

| Gate | Line | Config | Rule | Reads |
|---|---|---|---|---|
| external_activity | 1548 (checked) | none | `s.non_creator_trades > 0` | signals |
| min_buys | 1571 (checked) | `min_buy_trades` | `s.buys >= cfg.min_buy_trades as u64` | signals.buys |
| buy_sell_ratio | 1579 | `min_buy_sell_ratio` | buys / sells (buys when sells == 0) `>=` threshold | signals |
| unique_traders | 1594 (checked) | `min_unique_wallets` | `s.unique_traders >= cfg.min_unique_wallets` | signals (capped at 512) |
| dev_spend | 1601 | `max_dev_buy_lamports` | `s.dev.buy_lamports <= max` | signals.dev |
| recent_buys | 1636 | `rug_min_recent_buy_ratio`, `rug_recent_trade_window` | ring ratio `>=` min | signals |
| first_window_vol | 1647 | `rug_max_first_window_volume_pct` | share `<=` max | signals |
| wash_dominance | 1658 | `wash_min_trades`, `wash_single_wallet_dominance` | only when `non_creator_trades >= wash_min_trades` | signals |
| dev_not_sold | 1713 | `require_dev_not_sold` | `s.dev.sells == 0` | signals.dev |
| min_volume | 1759 (checked) | `min_volume_lamports` | `s.total_volume_lamports >= cfg.min_volume_lamports` when > 0 | signals |
| **min_global_fees_paid** | 1310-1340 (checked) | `min_global_fees_paid_sol` | `fees >= cfg.min_global_fees_paid_sol`; 0 / negative / NaN counts as unknown and BLOCKS | **card `state.global_fees_paid_sol`** (since-adoption, see A.3) |

Migration mode (`evaluate_buy_signals_migration`, :1877) has no count gate, only the global-fees gate (:1971). The legacy `should_buy(&PoolState)` path (:547-596) counts locally and is fed only by the paper-mode fake-event simulator.

Non-gate uses of the lifetime counters in st-sniper: `ev.state.tx_count` is part of the post-fill frame dedup key (`st-sniper/src/bot_engine.rs:8297` (checked)); `tx_count`/buys/sells/`total_volume_usd` are copied into the watch-card view for display (`bot_engine.rs:8825-8849`).

Why the signal counts are partial, with no flag telling the bot: `update_signals` folds nothing while there are no subscribers or with the fold disabled (reg:11839-11847 (checked)); signal trackers are evicted with the card and by `evict_signal_trackers` (reg:11803); a new tracker starts at zero. No consumer checks `history_complete` or any partial marker before a count gate; `require_fresh_launch` -> `seen_create` (`bot_decision.rs:1517`) is a separate optional gate.

`tx_count` inside the signals tracker: `observe_tx_count` (`trade_signals.rs:159-168`, called at reg:11858) uses a jump other than +1 in the card's `tx_count` to clear `birth_anchored` (so a counter rebuild that raises `tx_count` un-anchors the spread ladder); a new tracker is anchored only when `seen_create && tx_count == 2` (reg:11883).

Pass-through services: st-api does not proxy the card (pulse/token surfaces are served by the indexer directly, `st-api/src/routes/tokens.rs:9`); its `/bots/{id}/watching` family returns the sniper's watch view. st-ws-server relays the indexer's `board_snapshot` / `board_tick` bytes on `/pulse` and room frames on `/ws` unchanged (`st-ws-server/src/pulse_route.rs:1-20`). st-api's internal AI routes compute their own `uniqExact(trader)` from `pulse.trades` (`st-api/src/routes/internal_ai.rs:1463`, `:1667`), independent of the card.

NOT FOUND in the consumer crates (grepped the counter and window field names plus `min_txns|max_sells|min_volume_usd|min_makers|history_complete`): any gate on lifetime tx/buys/sells/volume, any windowed volume or count gate (only `momentum_5m/1h_bp`), any makers / unique-buyers / unique-sellers counter, any HLL.

---

## B. The live path (registry half)

### B.1 Increment sites

Two production choke points, both private to the registry, each a clone-mutate-commit:

| # | Function | Increments | Callers |
|---|---|---|---|
| 1 | `update_with_trade` (reg:34736), increments at **reg:35029-35067** | `buy_count`/`sell_count` 35030/35033; `tx_count` 35036; `counted.*` 35031/35034/35044/35052; `total_volume_sol` 35053; `total_volume_usd` 35057; `total_fees_sol` 35067; `global_fees_paid_sol` 35078-35080 | only `handle_trade_with_leg` (reg:13792), at reg:14060 (sticky-Migrated branch) and reg:14135 |
| 2 | `handle_pumpswap_trade_outcome` (reg:21407), increments at **reg:22061-22107** | `buy/sell_count` 22062/22064; `tx_count` 22066; `counted.*` 22073-22081 and `total_volume_sol` 22082 only when `counted_vol > 0`; `total_fees_sol` 22094; `global_fees_paid_sol` 22101; `total_volume_usd` 22106 | live PumpSwap arm `bin/st-indexerd.rs:2942` |

Windows: `update_windows` (reg:10328) for site 1; inline at reg:22136-22142 for site 2 (only when the leg counted toward volume).

Site 1 (reg:35029-35053, abridged):
```rust
    if e.is_buy {
        s.buy_count += 1;
        s.counted.buys += 1;
    } else {
        s.sell_count += 1;
        s.counted.sells += 1;
    }
    s.tx_count += 1;
    ...
    s.counted.tx += 1;
    let fill_sol = e.sol_amount_lamports as f64 / 1e9;
    s.counted.vol_lamports = s.counted.vol_lamports.saturating_add(e.sol_amount_lamports);
    s.total_volume_sol += fill_sol;
```

`handle_trade` is ONE function but FOUR lanes feed it (so "one choke point, several feeders"):

| Lane | Call site | In-memory guard against re-applying a trade |
|---|---|---|
| Live venue arms (pump.fun, LaunchLab, DBC, Boop, Sugar, Moonit, Heaven, Send, DAMM v1/v2, CPMM, Orca, CLMM, DLMM, Raydium V4) | `bin/st-indexerd.rs:15250, 15926, 16253, 16495, 16670, 16996, 17219, 17407, 17591, 17867, 18379, 19449, 19909, 20246, 20538, 20916, 21249` | none in the registry |
| CPMM poller | `bin/st-indexerd.rs:31714` | mutually exclusive with the stream lane by `CPMM_SOURCE` (`bin/st-indexerd.rs:25470-25477`) |
| Boot restart replay from ClickHouse | `replay_gap_trade` `bin/st-indexerd.rs:425-454`, driven by `replay_durable_window` `:7044` | `DurableReplay` (B.2) |
| `chain_catchup` (per-mint RPC walk) | `apply_gap_trade` `chain_catchup.rs:1012-1049`; also `:2538`, `:2627` | `until: last_signature` anchor (B.2) |
| `seven_day_backfill` | `push_trade` `seven_day_backfill.rs:2648` | none; env-gated `BACKFILL_7D=1`, docs call it safe because "counters self-correct via the raise-only rebuild" (`seven_day_backfill.rs:66-69`) |

Pre-count early exits inside `handle_trade`: trade-leg bound refusal (reg:13832-13841), closed mint (reg:13834-13836), dust (reg:13874-13909). Dust reprices but does not count.

### B.2 What stops a trade being counted twice in memory

**There is no signature set, LRU or per-card (slot, tx_index) watermark in the registry.** Stated four times in the code and consistent with the handler body, which has no lookup of any kind before the increments:

- `chain_catchup.rs:44` "`handle_trade` has NO dedup of its own, so we never feed it a trade it already saw."
- `bin/st-indexerd.rs:6338-6339` "The registry has no signature dedup, so this is what stands between a re-read and a double count."
- `bin/st-indexerd.rs:25475-25476` "`registry.handle_trade` has no signature dedup, so a dual poller+stream run would double-count the card's V/TX/F even though ClickHouse dedups."
- `resume.rs:716-719` "The registry has no signature dedup, and only CPMM and Pyth consult `admit_card_edge`; pump.fun and PumpSwap fills fold into the card unconditionally."

Grepped in `reg` production code for `seen_sig|SeenSig|recent_sig|dedup|already_applied|duplicate|LruCache`: no trade-level hit.

What exists instead, per lane:

| Guard | Where | Key | Capacity / TTL | Survives restart |
|---|---|---|---|---|
| `DurableReplay.recent` (boot replay + standby tails + takeover delta only) | `bin/st-indexerd.rs:6341-6470`; `admit` at `:6437-6451` | `(signature, event_index) -> slot` in a `HashMap` | unbounded map, pruned to slots above `through - 1500` (`DURABLE_TAKEOVER_OVERLAP_SLOTS`, `:6097`; `prune` `:6464-6469`); floor = snapshot slot; `card_floor` skips rows at or below the restored card's own `last_slot` (`:6399-6411`) | no (process-local, built per boot) |
| chain_catchup anchor | `chain_catchup.rs:41-70`, `:1594-1603` | card `last_signature` (RPC `until:`), fallback `slot > last_slot` | n/a | yes (`last_signature`/`last_slot` are in the snapshot) |
| Boot band | `resume.rs:1018-1028` `admit_card_edge` | slot range | until live edge or 15 min | no |
| Exact-resume planning | `resume.rs:714-725`, `bin/st-indexerd.rs:23030-23038` | stream starts at `covered + 1` / `H + 1` | n/a | n/a |

`DurableReplay::admit` (`bin/st-indexerd.rs:6437-6451`):
```rust
    fn admit(&mut self, slot: u64, signature: &str, event_index: i32) -> bool {
        if slot <= self.floor {
            return false;
        }
        if self
            .recent
            .insert((signature.to_string(), event_index), slot)
            .is_some()
        {
            return false;
        }
        self.through = self.through.max(slot);
        true
    }
```

Consequences [I], each grounded in the lines cited:
1. Any duplicate delivery on the LIVE stream (provider replay, a `from_slot` resubscribe whose band is not exact, a non-exact boot band) is counted twice on the card for every venue except CPMM, because only CPMM (and Pyth) check `admit_card_edge` (`bin/st-indexerd.rs:19396`, `:10736`; `resume.rs:716-719`).
2. A chain_catchup walk racing the live stream for the same mint has no guard beyond the anchor captured when the listing was made.
3. The ClickHouse writer measures the symptom: `st_indexer_trade_duplicate_lane_pairs_total{kept_lane="live",dropped_lane="live"}`, documented as "both copies went through the registry, so users and bots saw the trade twice" (`st-common/src/metrics.rs:3505-3517`).
4. The commit doors MAX-merge the tallies (B.4), so two writers that each clone the same card and each add one fill commit `N+1`, not `N+2` (a lost update, the opposite sign). The door docs describe exactly this class for stale clones (reg:16113-16118). Whether two trade writers for one mint can run concurrently depends on lane partitioning, which I did not trace.

### B.3 Do heal / catch-up / backfill lanes touch card counters directly?

| Lane | In-memory counters | Evidence |
|---|---|---|
| `gap_heal.rs` | **No.** ClickHouse rows only, then raise-only rebuild | `gap_heal.rs:40-45` "The registry is NEVER fed through `handle_trade` from here"; only registry mutator in prod code is `set_card_quote` (`gap_heal.rs:5232`); rebuild call `gap_heal.rs:6488` (`rebuild_counters_for_with_deadline`, `coverage_complete=false`) |
| `chain_catchup.rs` | **Yes, directly** via `handle_trade`, AND writes the row | `chain_catchup.rs:15-19`, `:1049`, `:2538`, `:2627`. Post-graduation V4 / DAMM v2 legs only reprice (`apply_migrated_amm_price`), no count (`chain_catchup.rs:52-57`) |
| `trade_backfill.rs` | **No direct increments.** Writes rows, then `rebuild_counters` -> `set_cumulative_counters`; also primes windows | no `handle_trade` call in the file (grep of every `registry.*(` call); `trade_backfill.rs:28-31`; apply at `:4826-4836`; callers `:10630`, `:11024`, `:11748` |
| `seven_day_backfill.rs` | **Yes, directly** via `handle_trade` (+ `handle_create_with_anchor`, `handle_migration`) | `seven_day_backfill.rs:2648`; gated by `BACKFILL_7D` (`:903`) |
| Boot restart replay | **Yes, directly**, key-deduplicated | `bin/st-indexerd.rs:425-454`, `:7044-7095` |

### B.4 `set_cumulative_counters` and every other writer of the counters

Signature and gate (reg:15768-15782):
```rust
    pub fn set_cumulative_counters(
        &self, mint: &str, tx: u64, buys: u64, sells: u64, vol_sol: f64, fees_sol: Option<f64>,
    ) -> bool {
        let Some(existing) = self.by_mint.get(mint).map(|s| (**s).clone()) else {
            return false;
        };
        if tx <= existing.tx_count {
            return false;
        }
```
Overwrites (reg:15795-15806):
```rust
        state.tx_count = tx;
        state.buy_count = buys;
        state.sell_count = sells;
        // `state.counted` is deliberately NOT assigned - see the doc comment.
        state.total_volume_sol = vol_sol;
        state.total_volume_usd = self.read_sol_usd().map(|u| vol_sol * u);
        state.total_fees_sol = fees_sol;      // = rebuilt fee, or the card's own when the rebuild derived none
        state.last_updated = Utc::now();
```
- Caller passes `c.tx_count + 1` (genesis ADD convention), `trade_backfill.rs:4826-4836`.
- Does NOT touch: `counted`, any windowed field, `global_fees_paid_sol`, `last_signature/last_slot/last_trade_at`, `created_at`, `phase` (reg:15724-15729, 15741-15767).
- `total_volume_usd` is set to `None` on a cold oracle (reg:15719-15723).
- Commits through `commit_card_with_counter_overwrite` (reg:17529): refused if the stored `tx_count` is now strictly above the incoming level (reg:17578-17580); otherwise the rebuilt tuple lands REBASED with the live increments since the caller's clone (reg:17603-17619).
- Emits `PulseEvent::Migrated` for a migrated card, else `PulseEvent::Trade` (full-row repaint) (reg:15818-15836).

**The gate is raise-only on `tx_count` only.** When it passes, `buy_count`, `sell_count`, `total_volume_sol`, `total_volume_usd` and `total_fees_sol` are plain overwrites and CAN go down. The door says so: "it must be able to walk a poisoned volume DOWN" (reg:15808-15810; door doc reg:17491-17497).

Every function that sets, resets or lowers a counter:

| Function | Line | Effect | Can lower? |
|---|---|---|---|
| `set_cumulative_counters` | reg:15768 | see above | tx: no. buys/sells/vol/vol_usd/fees: **yes** when tx rises |
| `set_total_fees_sol` | reg:15862 | plain overwrite of `total_fees_sol`, no tx gate; caller gates on complete coverage (`trade_backfill.rs:5037`) | **yes** (documented walk-back, reg:15843-15849) |
| `reconcile_global_fees_paid_sol` | reg:15929; refusal at reg:16017-16026 | raise-only, lamport compare, `RefusedLower` outcome | no |
| `commit_card_inner` (every plain commit) | reg:16728; merge reg:17096-17130 | max-merges `tx_count`, `buy_count`, `sell_count`, `total_volume_sol`, `global_fees_paid_sol`; `counted` = stored + this writer's fill. `total_fees_sol` deliberately NOT merged (reg:16133-16135) | tallies: no. `total_fees_sol`: a stale clone can roll it back [I from reg:16134] |
| `adopt_quote_asset_with` | reg:20546-20547 | `tx_count = 0`, `counted = default` on a NEW card built from `adopt_shell` (only when `by_mint` is vacant, reg:20534) | n/a (new card) |
| `restore` / `commit_card_restored` | reg:31582, reg:16563 | boot hydrate from the Redis snapshot; counters come from `TokenStateSnapshot::into_state` (`persistence/snapshot.rs:2957-2980`) | replaces a process's state at boot only |
| `restore_from_durable_image` | reg:19485 | re-adoption restore from `pulse.token_card`; that row holds no tx/buy/sell/volume (see B.6) | no |
| Eviction then re-adoption | reg:31072 then B.5 | card dropped, new shell at zero | **yes, effectively** (the visible value restarts from 0/1) |
| Windows: `decay_quiet_windows` reg:26498, `flush_window_vols` reg:12254, wire mask reg:2386 | | windows fall as trades age out | yes, by design |

**Explicit answer:** on a live card that stays in memory, `tx_count` is never lowered by any path. `buy_count`, `sell_count`, `total_volume_sol`, `total_volume_usd` can be lowered only by a counter rebuild that also raises `tx_count`. `total_fees_sol` can be lowered by `set_total_fees_sol` (and by that same rebuild). `global_fees_paid_sol` is never lowered. There is **no retract-trade path and no fork rollback** (grepped `retract|rollback|undo|fork|orphan` in `reg` around the counters: nothing that decrements). A processed-commitment trade that is later dropped by a fork stays counted until a rebuild that happens to raise tx overwrites the other four.

Raise-only also makes an OVERCOUNT sticky: `trade_backfill.rs:4712-4718` records a real case where an inflated rollup "raised its card to tx 1,855" against 1,066 deduplicated rows, which is why rollup answers are now verified against raw rows before being applied (always after a recent walk/heal for the mint, 1% sample otherwise).

### B.5 What a new card starts with

| Path | Constructor | tx / counted.tx | other counters | seen_create | history_complete | What triggers a rebuild |
|---|---|---|---|---|---|---|
| Witnessed CREATE | `from_create` reg:5073 | 1 / 1 (reg:5187-5193) | 0 | true (5101) | true (5102) | none needed |
| Native pool init (AMM natives) | `from_native_birth` reg:5253-5263 | 0 / 0 | 0 | false | false | "Nothing enrols a walk on this flag alone" (reg:5246-5248) |
| First-seen trade ("adopted mid-life") | `shell_from_trade` reg:5272; used at reg:14049, reg:14115 | 0 / 0 (reg:5369-5374), then the adopting fill counts -> 1 | 0 | false (5298) | false (5299) | `request_backfill` + `request_trade_backfill` when `!prior_existed`, skipped if past the 7-day page window (reg:14242-14282) |
| Migration seen first | inline shell in `handle_migration` reg:14483-14484, reg:14566 | 0 / 0 | 0 | false | false | not traced |
| PumpSwap graduate adoption / RE-adoption after eviction | `adopt_pumpswap_graduate` reg:20078; shell at reg:20151-20152, reg:20240-20246 | 0 / 0 ("Counters start at zero; this fill is then counted", reg:20064-20065) | 0 | false | false | backfill kicks on the bounded channels (reg:20051-20054); re-adoption is tracked for telemetry at reg:20377 |
| Quote-asset adoption | `adopt_quote_asset_with` reg:20524 | 0 / 0 (reg:20546-20547) | 0 | false | false | `request_trade_backfill` in `primary_pool` mode (reg:20511-20515) |
| Cold-open shell (terminal page) | `adopt_shell` reg:5552 | 1 / 1 sentinel (reg:5641-5647) | 0 | false | false | local backfill candidate only, never inserted (reg:5540-5551) |
| Boot hydrate | snapshot `into_state` `persistence/snapshot.rs:2957-2980` | persisted values | persisted | forced false (`snapshot.rs:2813`) | persisted | boot replay of trades after the snapshot slot |

There is **no `needs_rebuild` flag on the card**. The "needs a rebuild" state is: `history_complete == false` on the card, plus membership in the trade-backfill request queue / Redis pending set (`crate::backfill::request_trade_backfill`, `note_trade_backfill_pending`). Re-adoption is NOT restored from the durable card for counters (B.6), so a re-adopted card reads `tx_count = 1` until a rebuild lands; state_obs records "five of thirteen sampled cards still read `tx_count = 1` against 3,485-78,050 real trades" one hour later (`registry/state_obs.rs:149-151`) and "~4,300/day in prod" re-adoptions (`state_obs.rs:144`).

### B.6 Eviction

Removal from `by_mint` happens at exactly two sites: `drop_cards_and_queue_hdel` (reg:31072) and `evict_terminal_card` (reg:14892, on a terminal close).

| Reason label | Trigger | Line |
|---|---|---|
| `cold` | off every column index AND `last_updated` older than `COLD_CARD_TTL_SECS = 3600` (`holder_reconciler.rs:70`); bounded per pass, coldest first | `prune_cold_cards_bounded` reg:30966; label `holder_reconciler.rs:629-634` |
| `emergency` | same prune, but the TTL was shortened by cgroup memory pressure | `holder_reconciler.rs:608`, `:629-631` |
| `budget` | `card_count > CARD_STORE_MAX`; sheds coldest off-page cards idle more than 300s (`BUDGET_EVICT_MIN_IDLE_SECS`, `holder_reconciler.rs:78`) in batches | `evict_over_budget` reg:30986; `holder_reconciler.rs:647-656` |

Labels: `CardEvictionReason::{Budget, Cold, Emergency}` reg:6898-6912. Cap: `DEFAULT_CARD_STORE_MAX = 600_000`, clamp 100k..5M (reg:6783-6790), env `CARD_STORE_MAX` (reg:6843); not set in `k8s/frankfurt/apps/st-indexerd.yaml` (grep: no hit), so prod runs the default [I]. Paged cards are never evicted (reg:30977-30978). The dead/weird evictor (`evict_dead_and_weird`, reg:28621; reasons `weird_shell`, `weird_low_liq`, `weird_low_holders`, `dead_no_trade`, reg:2135-2156) only removes from the column indexes, leaves the card in `by_mint`, and is OFF unless `STALE_EVICTOR_ENABLED` is set (`holder_reconciler.rs:510`).

What is persisted for an evicted card before it is dropped:
1. The mint is remembered: `note_evicted_market` and `note_durable_evicted` (reg:31090-31095), the latter a `HashSet<u64>` capped at 1.5M (`LIVE_EVICTED_CAP`, `registry/durable_mints.rs:108`).
2. The full card image goes to `pulse.token_card` through the card sink (`sink.note_evicted(&evicted)`, reg:31127-31129). **`TokenCardRecord` carries `global_fees_paid_lamports` and no other counter**: no tx_count, buy_count, sell_count, volume or venue fees (`token_card.rs` struct fields; grep `tx_count|buy_count|sell_count|total_volume|total_fees` in `token_card.rs`: 0 hits; `global_fees_paid_lamports` at `token_card.rs:752`, `:931`). A full demotion queue drops the image, counted (reg:31117-31126).
3. The Redis snapshot hash entry is deleted (queued HDEL, reg:31056-31059).
4. Window tracker and signals tracker are dropped with the card (reg:31155-31169).

So for an evicted card, lifetime tx/buys/sells/volume/venue-fees survive only as `pulse.trades` (and its rollups); the card's own numbers are gone, and re-adoption depends on the ClickHouse rebuild.

---

## Prometheus metrics to query

| Metric | Labels | Defined |
|---|---|---|
| `st_indexer_card_evictions_total` | `reason` = budget / cold / emergency | `st-indexer/src/daemon_metrics.rs:2816-2835` |
| `st_indexer_card_store_max` (gauge) | none | `daemon_metrics.rs:2803` |
| `st_indexer_card_count` (gauge) | | `daemon_metrics.rs:2528` |
| `st_indexer_prior_existence_total` | `lane`, `decision` = refused_birth / readopted, `prior` = evicted / durable. Only re-adoption lane: `lane="pumpswap"` | `daemon_metrics.rs:2867-2885`; lanes `registry/durable_mints.rs:350-359` |
| `st_indexer_readopted_card_outcome_total` | `lane`, `outcome` = repaired_1h / still_thin_1h / evicted_before_1h / live_only_1h / untracked | `daemon_metrics.rs:582`; labels `registry/state_obs.rs:176-182` |
| `st_indexer_readopted_history_rebuild_total` | `outcome` = requested / done / deadline / failed / not_requested | `daemon_metrics.rs:598`; `state_obs.rs:189-190` |
| `st_indexer_history_rebuild_total` | `lane` (e.g. trade_backfill), `outcome` = done / deadline / failed | `st-common/src/metrics.rs:8097-8103`; emitted `trade_backfill.rs:4609` |
| `st_indexer_gap_heal_rebuild_failures_total`, `st_indexer_gap_heal_rebuild_deferred_total`, `st_indexer_gap_heal_rebuilds_skipped_total`, `st_indexer_gap_heal_rebuild_breaker_open` | not read | `st-common/src/metrics.rs:12596`, `:12508`, `:12490`, `:12526` |
| `st_indexer_trade_duplicate_lane_pairs_total` | `scope`, `kept_lane`, `dropped_lane`; **`live`/`live` = a trade the registry counted twice** | `st-common/src/metrics.rs:3505-3517` |
| `st_indexer_trade_duplicate_keys_total` | `scope` | `st-common/src/metrics.rs:9194-9198` |
| `st_indexer_ingest_duplicate_band_rows_total` | none | `st-common/src/metrics.rs:9016-9020` |
| `st_indexer_durable_known_mints` (gauge) / `st_indexer_durable_known_mints_events_total` | `part` = seeded / live; `event` = live_refused / unseeded_lookups / seed_failures | `daemon_metrics.rs:2847`, `:2857` |
| `st_indexer_token_card_writes_total`, `st_indexer_token_card_sticky_total` | `outcome` | `st-common/src/metrics.rs:12864-12868`; `daemon_metrics.rs:2888` |
| `st_indexer_resume_subscribes_total`, `st_indexer_frontier_resume_total` | `outcome` | `st-common/src/metrics.rs:10002-10006`, `:4272-4276` |
| `st_indexer_catchup_walks_total`, `st_indexer_catchup_sweeps_total`, `st_indexer_catchup_stale_cards` | not read | `st-common/src/metrics.rs:12663`, `:12686`, `:12636` |
| `st_indexer_pumpswap_wash_legs_total`, `st_indexer_pumpswap_wash_lamports_total` | none | `daemon_metrics.rs:969`, `:976` |
| `st_indexer_wash_suppressed_cards_{a,b,c}`, `st_indexer_wash_suppression_scanned_cards` | none | `daemon_metrics.rs:1068-1089` |
| `st_indexer_window_tracker_points`, `st_indexer_window_tracker_capacity_points`, `st_indexer_registry_side_map_entries` | | `daemon_metrics.rs:516-544` |

NOT FOUND as metrics: a counter of first-time adoptions from a trade (`shell_from_trade`), a counter of `set_cumulative_counters` applied vs refused, and any counter of duplicates dropped IN MEMORY (there is no in-memory dedup to count; the boot replay's `already_applied` / `already_on_card` numbers are log fields only, `bin/st-indexerd.rs:7078-7090`). Grepped `"st_[a-z_]*(adopt|shell|durable_replay|restart_replay)` in `st-common/src` and `st-indexer/src`.

## Not traced
- Whether two trade writers for the same mint can run concurrently (lane partitioning in `laser.rs` / `partition.rs`).
- `handle_migration`'s shell: which backfill it requests.
- `rebuild_counters_sql` body (the other agent's half of B).
