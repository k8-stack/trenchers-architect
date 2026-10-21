# TRE-7454: initial (genesis) candle on manual trading charts

Status 2026-10-21: PR st#3714 open to dev (branch `fix/tre-7454-initial-candle`, clone `/home/anand/TrenchersAI/st-wt-initial-candle`, first commit c80f5209b). Not merged, not deployed. Greptile and CI: see the end of this file.

Reported by Prakhar (FE issue fe#9333): a 52 s old pump.fun token with only the dev's "Add" tape row; Axiom draws a first candle, ours is empty.

## Checks (all prod read-only, bounded)

| # | Question | Answer | Label |
| --- | --- | --- | --- |
| a | Durable create record with time and venue | `pulse.creates` has `venue LowCardinality(String) DEFAULT 'pump.fun'`, `block_time`, `ORDER BY mint`, `PARTITION BY tuple()`, no TTL; 5.26 M rows | MEASURED (`SHOW CREATE TABLE`) |
| a | Venue mix, 7 d | pump.fun 326,587; meteora_dbc 20,020; damm_v2_native 8,521; stonkfun 4,760; bags 791; raydium_launchpad 753; cpmm_native 557; bonk 306; orca_native 249; moonshot 190; jupiter_studio 167; bonkers 2; clmm_native 1; surge 1. Boop, Sugar, Send, Trench, Heaven: 0 | MEASURED |
| b | Untraded share, 60 min window ending 5 min ago | pump.fun: 3,121 creates, 661 no trade within 5-65 min, 2,360 traded in the create second, 40 within 1-10 s, 60 after >10 s. Others: 282 creates, 29 untraded | MEASURED |
| c | Does a first pump.fun trade's stored open equal genesis? | Open = `pre_price_sol` (`candle_open_price_sql!`, 0122). 3 h of pump.fun first-second bars: 5,205 of 6,495 exactly genesis, 1,067 above (missing or ineligible dev-buy fill INFERRED), 223 below | MEASURED + CODE |
| c | Why below genesis | Stored `pre_price_sol` of large first buys is wrong: BaDGxp...pump first fill post 1.1351x genesis (from reserves 31.08 SOL / 979.3 T), stored pre 0.9456x; 31vX6j... pre 0.9155x. The curve cannot price below genesis | MEASURED; separate bug, not fixed here |
| - | LaunchLab family first opens vs constant | bonk 0.47x to 1.52x (custom configs); stonkfun / raydium_launchpad mixed | MEASURED: excluded |
| - | ClickHouse `pulse.sol_usd_minute` | a mirror filled by repair/backfill, not written live; Postgres `sol_usd_minute` is the source of record (st-api writes live) | CODE |

## Design as built

- New module `crates/st-indexer/src/terminal/genesis_bar.rs` (+ `genesis_bar_tests.rs`).
- `genesis_for(venue, created_at)`: pump.fun only (`venue_has_fixed_genesis`), price `curve_model(venue).genesis()` via `price_sol` (2.7959e-8 SOL).
- `overlay(rows, res_secs, window, complete_to, created_at, price, limit)`: inserts O=H=L=C, zero volume/trades, at `bucket_of(created_at, res)` only when inside `[from, to)`, no served bar at or before it, and a count page is not full. `provisional` by `complete_to`.
- Called at the END of `finish_served_candles` (after the bridge, the last-line guard that drops `trades = 0`, and `mark_sources`), mint-wide only, and at the end of `serve_usd_candles` (USD price).
- `ensure(client, registry, mint)`: registry `seen_create` first, else `SELECT any(venue), toInt64(toUnixTimestamp(min(block_time))), count() FROM pulse.creates WHERE mint = ?` (shape `creates_lookup`, interactive lane, 800 ms timeout). Joined beside the candle read in `handle_candles`, `serve_candle_page`, `/open`, and `serve_usd_candles`. Cache: forever once known; 60 s for no row; failures not cached.
- `ensure_usd`: `SolUsdAtBlock::rate_at(created_at)` over Postgres `sol_usd_minute` (own minute, else nearest settled within 5). Installed at daemon boot on the existing history pool (`install_minute_rates`); no DB means no USD genesis bar. Retry 15 s when unsettled, 10 min when no minute.
- Never stored, never in the ring or coalescer. Room path unchanged (live bars are traded buckets; a traded creation bucket replaces the genesis bar).
- Metric `st_indexer_candle_genesis_bars_total{unit}`, materialized with the room-bar metrics.
- Docs: `st-indexerd.md` section "The one exception: the genesis bar"; `candle-data-model-and-repair.md`; `terminal.md` bar rules; `st-common.md` metric row.

## Not done / follow-ups

1. Other fixed-curve venues (Boop, Sugar, Send, Trench, Heaven): measure first bars when they have creates, then extend `venue_has_fixed_genesis`.
2. LaunchLab family: a launch price from the pool's own init event (per-config virtual reserves) would be needed.
3. Separate bug: stored `pre_price_sol` on large first pump.fun buys (5-50 % low first opens). Worth its own Linear issue.
4. pump.fun first bars above genesis (1,067 of 6,495): the dev-buy fill may be missing or ineligible; not investigated.
5. Post-ship: `st_indexer_candle_genesis_bars_total` moves on prod; open a fresh untraded pump.fun token and confirm a flat launch bar in SOL and USD; confirm `st_indexer_candle_api_bar_rejected_total{reason="no_trades"}` stays 0.

## Greptile / CI

(updated below as rounds complete)

## Live check on prod, 2026-10-21 14:50 UTC

Merged as st#3714 (89e49bbc1, 09:15Z); on prod in 98d9c5dac (st-indexerd restarted 14:22:57Z).

| Check | Result | Label |
| --- | --- | --- |
| Untraded native SOL pump.fun token `8RzRhbE1kperb5j8iQmacevTAYE49k6sgaruUUtyLm54` (created 14:48:03) | one flat bar at the create bucket, SOL 2.7959e-8, at 1S / 15S / 1m; USD 3.0028e-6 (rate 107.40, create minute; live rate was 107.71); zero volume, 0 trades | MEASURED (`/terminal/{mint}/candles` in the pod) |
| Bar ts vs `pulse.creates.block_time` | equal (1792594083) | MEASURED |
| `st_indexer_candle_genesis_bars_total` | sol 4, usd 78 since restart | MEASURED |
| `..._api_bar_rejected_total{reason="no_trades"}` and room equivalent | 0 | MEASURED |
| Paired pump.fun launches (quote not native SOL) | no bar, by design | MEASURED |

**Gap found:** of 25 untraded pump.fun creates 14:25-14:48, **24 were paired launches** (22 quoted in PUMP `pumpCmXq...`, others in MET, `A7bdiYdS...`, `4k3Dyjzv...`) and only 1 native SOL (decoded from each token's CreateEvent via public RPC). So today most untraded pump.fun charts still show nothing. Drawing them needs a quote-unit genesis price (seed reserve in the quote's units) and a quote-to-SOL/USD rate at create time. Belongs with the "all launchpads" part of TRE-7464.
