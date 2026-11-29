# Proposal: count every decoded AMM venue toward a card's volume, and let any of them be its main pool

Status: **PROPOSAL, no code.** Written 2026-11-20 for Anand to decide on after the parser PRs land.
Origin: PancakeSwap CLMM integration (TRE-10493, st#4663). Not part of that PR.

## 1. The problem, with real numbers

A card is fed only by fills from venues its **routing guard** admits. Each AMM arm in `st-indexerd` admits a fill only when the card is that arm's native (for example `raydium_clmm_native`), or the venue reconciler has placed the card's market on that venue (`migration_target_dex`), or the quote-asset gate admits that pool as the asset's primary. Every other fill of a known token is refused (`inc_venue_fill_refused`, cause `unknown_mint` or `secondary_pool`). It is stored as a side row only behind `store_side_pool_trades_enabled`.

So a token with a card on venue A that really trades on venue B shows venue A's volume, and its price comes from venue A's pool only.

**CAKE (`4qQeZ5LwSz6HuupUu8jCtgXyW1mYQcNbFAW1sWZp89HL`), prod, 2026-11-20 ~08:00 UTC:**

| | Value |
|---|---|
| Card `source` | `raydium_clmm_native`, phase `migrated`, `migration_target_dex` null |
| Card main pool | `7XZQAxmB…` (Raydium CLMM) |
| Card `volume_24h_usd` | **$4,385** |
| `pulse.trades` rows, 24 h | 211, all `raydium_clmm`, 2 pools |
| PancakeSwap CAKE fills in two 7-minute live captures (4 pools) | 246 |
| PancakeSwap CAKE/USDC pool `J734vwZx…` alone | ~221 USDC per 7 min, so roughly **$45k/day** |

Price is fine today (card 0.021712 SOL against 0.02171 on PancakeSwap), because the pools arbitrage each other. **Volume is off by about 10x**, and the main pool is probably the wrong one.

This is not specific to PancakeSwap. Any card whose real market is a venue other than the one it was born on has the same gap. The PancakeSwap PR only made it visible.

## 2. What we want

1. **Volume:** every decoded, priced fill of a carded token counts toward that card's volume, trade count, buyers/sellers and the tape, whatever venue it came from.
2. **Price:** the card's price comes from its **main pool**, and the main pool may be on any decoded venue. It moves to another venue only when that venue is clearly the market.
3. **Money path is protected.** The card price is republished to Redis `price:updates` (`st-api/src/price_publisher.rs`), and `order_executor.rs` fires limit, stop-loss, take-profit and trailing orders from it. A thin pool must never set it.

Not in scope: adoption. Trades still never create cards. The `*_native` label and the card `source` brand stay as they are.

## 3. Why this is dangerous: the dust-pool history

Read `trenchers-context/memory/project_dust_pool_dbc_factory.md` first. In short:

- **Aug 2026 DBC "token factory" launches.** The curve graduates instantly into a DAMM v2 pool holding dust (SPCX: 8.9 tokens + 0.00024 SOL). The real market is a self-seeded PumpSwap pool with 2,000 WSOL. Axiom priced the dust pool. We did not, by luck of which writer won. Then `OOB_REPRICE_ESCAPE = 3` let three out-of-band fills re-anchor a card to the dust pool. HOOD took 70 DAMM v2 fills against 74 PumpSwap fills in one minute.
- **Live prevalence (7-minute capture, 2026-08-19):** 4 of 15 new PumpSwap pools were DBC-born mints, each with a dust (< 0.05 SOL) DAMM v2 migration pool. Depth ratios were 5,363x to 21,565x.
- **The pool that owns a card genuinely changes hands.** SPCX drained from 2,572 WSOL to 1e-08 in 24 h, and its deepest pool became a new 0.187 WSOL DAMM v2 pool. So "the first pool wins forever" is wrong too.
- **The verdict on a depth arbiter (14-agent review, 2026-08-19): do not build a refusal gate.**
  - A refused price write leaves `last_trade_at` ticking, so `card_is_trade_stale` never trips and no heal runs. **The card freezes, silently and permanently.**
  - A depth veto with a sub-floor short-circuit exempts the very dust pools it exists for.
  - The asymmetry: **a wrong fire is bounded by router slippage; a freeze is unbounded and silent.** Prefer a precedence rule to a refusal.

Opening more venues to the card multiplies the number of pools that can compete for it. Any design here must be at least as safe as today against a dust pool, and must not introduce a freeze.

## 4. What already exists and should be reused

`crates/st-indexer/src/candle_main_pool.rs` (migrations 0126, 0127, 0132, 0159; TRE-10062) already runs a **cross-venue main-pool book per mint**, decided at ingest, stored on the row (`pulse.trades.ohlc_main`) and read by the card door (`candle_main_pool::decide_at_card_door_with_depth`). It already has the properties this proposal needs:

- **One sticky main pool per mint.** Every pool keeps its volume; only the main draws the price.
- **Hysteresis.** A market pool takes over only at `TAKEOVER_RATIO` = 2x the incumbent's measured depth, or after the incumbent has been silent for `STALE_SLOTS` (30 min). A newly seen pool is only provisional for `CONFIRM_SLOTS`.
- **Dust yield (0132/0159).** A drained main yields to the next non-drained pool, and a dust fill never prices the candle. "Drained" uses the dust floor on the depth the row states (`depth_is_dust`, `candle_trade_is_dust`).
- **No freeze.** A pool that has not priced a fill never holds the line for longer than `STALE_SLOTS` against one that is trading (the BPSTR lesson, `project_foreign_quote_graduate_side_pool_freeze.md`).
- **Comparable depth across venues.** Since TRE-10062, DLMM, Whirlpool and CLMM measure their pool vaults (`book_depth_lamports`, half the pool's value), so they compete on the same measure as constant-product pools. A fill with unknown depth can win only on silence, never on depth.

**The gap is upstream of that book.** Today the per-venue routing guard refuses a fill before the card door sees it. So the book that already knows how to pick a main pool safely across venues never sees the PancakeSwap (or any off-venue) pool for that card.

## 5. Proposed design

### 5.1 Split the guard into "does this fill belong to a card" and "may it price the card"

For each AMM arm (PumpSwap, DAMM v1/v2, DLMM, Whirlpool, Raydium CLMM, PancakeSwap CLMM, CPMM, V4):

1. **Admission (volume):** a fill of a mint the registry already holds is admitted for VOLUME whatever its venue, provided it passes every existing per-fill check: a priced quote leg (WSOL, USDC or USD1, or a book-priced foreign leg that passed the quote-scale guard), the dust filter, the quote-asset refusals, strict decimals, and `meta.err`. Adoption stays create-only. Unknown mints are still refused.
2. **Pricing (card price):** an admitted fill reaches the card door, and **only a `Main` verdict from the main-pool book may set the card price, MC and quote label**. An `Other` verdict counts the volume and writes the row with `ohlc_main = Other`, and never touches the price. This is how the book already treats side pools for candles; the proposal applies the same verdict to the card.

The venue-specific primary-pool gates (`secondary_pool` on the CLMM bridges, the DAMM v2 hysteresis) stay as they are. They pick the best pool **within** a venue. The main-pool book picks **across** venues.

### 5.2 How a dust pool is kept from capturing the card price

Defence in depth, in the order a fill meets it. Each layer is one that exists today, or a small change to one:

1. **Dust fills never price** (existing, 0159). Below the dust floor a fill counts volume only.
2. **A new pool cannot take the main without depth.** A challenger needs 2x the incumbent's measured depth (`TAKEOVER_RATIO`). A pool whose depth the row cannot state cannot win on depth at all. A dust pool cannot reach 2x of a real pool, which is the 5,000x to 20,000x ratio measured above.
3. **A newly seen pool is provisional** for `CONFIRM_SLOTS`. Its fills read `Unknown`, and **for the card this proposal treats `Unknown` as "does not price"**. That is a change from the candle rule, where `Unknown` keeps the pre-0127 behaviour. It is needed because the card is a money path and the candle is not. It must not freeze: see layer 6.
4. **Takeover by silence is guarded too.** Today an incumbent silent for `STALE_SLOTS` yields to any trading pool. For the card, a silence takeover additionally requires the challenger's depth to be above the dust floor and its price to be inside the existing card band (the same 0.02x to 50x band, with the `OOB_REPRICE_ESCAPE` re-anchor, as on the trade paths). A thin pool that keeps trading after the real market goes quiet then prices only once it is plausibly the market.
5. **The card band stays on every price write**, including `apply_migrated_amm_price` (PR #1386 fixed the hole there). A takeover that would move the price outside the band needs the K-escape: K consecutive out-of-band fills, **from the new main pool**, not from any pool.
6. **No freeze, by construction.** No layer refuses a price write while leaving the card looking fresh. If no pool qualifies to price, the card's price-staleness clock must run, so the existing stale-card heal (venue reconciler) fires. Concretely: when an admitted fill is volume-only, it must not refresh the timestamp that `card_is_trade_stale` reads for **price** freshness. This needs a separate "last priced at" stamp if the current one is shared. This is the one genuinely new piece of state, and it exists to keep the freeze lesson.

### 5.3 Money path: an extra guard on what the order executor sees

Independently of the pool choice, when the card's main pool changes venue, the price that reaches `price:updates` should be held to the previous main's price within a tolerance (for example 5%) for the first N seconds after a takeover, or until two pools agree. A takeover is the moment a mispick would fire stop-losses, and it is rare, so a short confirmation costs little. Whether this is needed depends on the shadow-mode numbers (section 6). Decide it then; do not build it speculatively.

### 5.4 What changes for users

- Volume, trade count and tape on cards like CAKE become the token's real numbers across venues.
- The header's venue (`active_venue`) and pool switcher follow the main pool when it moves to another venue. `source` (the brand) never changes.
- Prices change only when the main pool moves, and only under the rules above.

## 6. Rollout: measure before switching

The base rate of multi-venue mints and of cross-venue takeovers is **unmeasured** (also flagged in the Aug verdict). Ship in three steps:

1. **Shadow mode (no behaviour change).**
   - For every refused off-venue fill of a known mint, record what the book WOULD have answered.
   - New counter: `st_indexer_cross_venue_shadow_total{venue, verdict=main|other|unknown|dust}`.
   - Per-card sample: the would-be volume, against today's.
   - Takeover log: `mint`, from-pool and to-pool (venue, depth), price on each side, and the band verdict.
   - Run it for 7 days.
2. **Decide on data.** Look at:
   - how many cards would change main pool;
   - how many of those takeovers went to a pool under 10x the dust floor;
   - how many would have moved the card price by more than 5%.

   Hand-check every takeover in the last group against chain and DexScreener.
3. **Switch volume first, price second.** Two flags:
   - `ST_CROSS_VENUE_VOLUME` (low risk: volume and rows only, the price untouched);
   - later `ST_CROSS_VENUE_PRICE` (the main pool may move across venues).

   Each flag is default off, then staging, then prod.

## 7. Tests the implementation must carry

- **SPCX shape:** a seeded PumpSwap market and a dust DAMM v2 pool for one mint; the dust pool trades 70 times a minute. The card price never comes from the dust pool, while both pools' volume counts.
- **Drain then hand-off:** the main pool drains; a new pool above the dust floor trades; the main moves to it after the takeover rules, and the card's price-staleness clock runs in between (no freeze).
- **CAKE shape:** a card born on Raydium CLMM; PancakeSwap carries 10x the volume with deeper vaults. Volume counts both. The main moves to PancakeSwap only past 2x depth or after `STALE_SLOTS` silence.
- **Thin pool after silence:** the real main goes quiet for `STALE_SLOTS`; a thin, out-of-band pool keeps trading. It does not price until the K-escape and the depth floor are met.
- **Unknown-depth pool:** a pool whose row states no depth never takes the main on depth.
- **Restart:** the book is RAM-only. After a restart the first fill seen is provisional and does not price the card until it is confirmed (layer 3), and the card does not freeze meanwhile (layer 6).
- A replay and repair-lane parity test: catch-up, gap heal and backfill write the same `ohlc_main` verdicts the live lane would, or `Unknown`, which never prices the card.

## 8. Open questions for Anand

1. Is a separate "last priced at" stamp acceptable as new card state (layer 6)? It is the only new state, and it is what keeps the no-freeze rule.
2. Should the post-takeover price hold (5.3) be in scope from the start, or decided from the shadow data?
3. Venue reconciler: should it keep the authority to set `migration_target_dex`, with the book allowed to move the main only within the venues the reconciler has seen? Or should the book become the only authority? This proposal assumes the book decides the main and the reconciler keeps healing stale cards.
4. Is the shadow-mode cost acceptable? It is one extra book lookup per refused off-venue fill, in the live arm, with no I/O.

## 9. Files this would touch (for sizing, not a plan)

- `crates/st-indexer/src/bin/st-indexerd.rs`: the routing guard in every AMM arm (`clmm_fill_gate_for`, `orca_fill_admitted`, `dlmm_fill_admitted`, the DAMM arms, PumpSwap).
- `crates/st-indexer/src/candle_main_pool.rs`: the card-door verdict for `Unknown`, and the silence-takeover depth and band check.
- `crates/st-indexer/src/registry/mod.rs`: the price-staleness stamp, and the band guard on takeover.
- `crates/st-indexer/src/history_live_admits.rs` and `history_venues.rs`: the repair-lane mirror of the admission split.
- `st-common` metrics for the shadow counters.
