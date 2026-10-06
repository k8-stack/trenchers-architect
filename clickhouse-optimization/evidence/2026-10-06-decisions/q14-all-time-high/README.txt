Decision for workload-map §6 question 14 (Anand's list: Q9): all-time high (ATH). Run 2026-10-06, read-only, prod image af9b3b44b.
Step 1 evidence: ../../2026-10-05-step1b/price-candles/ (04, 05, 08, 10, 11).

1. Cost, trailing 24 h (ops.ch_query_shapes_hourly, shape ILIKE ath):
   ath_seed on pulse.trades           2,282 calls  1,571 GB  12.0 M rows/call  (outcomes include read_limit)
   ath_candle_floor on mint_price_summary 16,270 calls 167 GB
   ath_seed on mint_price_summary    41,548 calls   91 GB
   => ~1.83 TB/day. Step 1: summary re-read changes nothing 98.7 %; 407 over-cap + 900 deferred seeds/day never complete;
      raw read 1,735 ok / 132 over_cap per day; 59 of 60 sampled raised seeds: raw peak above summary, up to 5.2x.

2. Existing per-token ATH state: pulse.mint_price_summary (migration 0038): AggregatingMergeTree ORDER BY mint, ath_high = max(high)
   from an MV on pulse.candles_1s, no TTL; backfilled from candles_1s on ~2026-08-20 (30-day candle retention), so peaks before
   ~2026-07-21 are missing for older tokens. 2,724,838 rows, 150 MiB. A max cannot be lowered: a phantom, fork or side-pool price
   folded in stays for ever, and correcting it needs the token's whole history.

3. Raw history available for a one-time fold: pulse.trades partitions < 20260820: 157.5 GiB, 990.6 M rows (a handful of stray rows
   in 2024-08..2025-05 partitions; real coverage from 2026-06-12). Columns a price fold needs (compressed, those partitions):
   mint 6.47 GiB, token_amount_raw 6.79, real_sol_reserves 6.67, real_token_reserves 5.96, sol_amount_lamports 5.46,
   virtual_sol_reserves 3.35, virtual_token_reserves 3.32, venue 0.33 => ~35-40 GiB read once.

4. Bot use (crates/st-sniper/src/bot_decision.rs):
   :1205-1233 drawdown_from_ath_bp(market_cap_usd, ath_market_cap_usd), None when unknown.
   :1235-1255 entry gate max_entry_drawdown_from_ath_pct ("corpse-bounce filter"): refuse entry when drawdown > cap; None -> SKIP.
   exit: SellReason::AthDrawdown with max_drawdown_from_ath_pct; None -> exit skips.
   Platform DB (2026-10-06): running live 505 bots: entry ATH gate 9 (6 migration bots), exit ATH drawdown 9;
   running paper 1,476: entry 51, exit 42.

5. Lab pulse.signals_frames, observed migration frames (migration_witnessed=1), 2026-09-29..10-05:
   born before 2026-06-12: 13 frames; born 06-12..08-20: 9; born after 08-20: 9,040. ath_market_cap_usd null: 0.
   => tokens whose ATH may be understated reach a bot entry ~3 times a day across all bots.
   Launch entries are tokens born now: ATH complete by construction.

6. SOL vs USD (2026-10-06, Anand's question):
   Card (registry/mod.rs ~3780-4010): ath_price_sol = max candle high in SOL (main pool, candle rules); ath_price_usd = max of
   price x THAT trade's SOL/USD (owner decision 2026-10-02: trade-time rates); served ath_market_cap_usd = ath_price_usd x supply
   denominator. Bots and the FE use ath_market_cap_usd against market_cap_usd (both USD).
   ClickHouse: pulse.mint_price_summary holds only the SOL peak (max candles_1s.high). candles_1s / candles_1m are SOL.
   candles_usd_1s / candles_usd_1m exist only from 2026-10-04. pulse.trades.sol_usd populated: 0 % on 08-20 and 09-20,
   3 % on 09-28, 5 % on 09-29, 9 % on 10-02, 100 % on 10-05 (countIf(sol_usd > 0) per day).
   History seed (registry/mod.rs:18264 apply_ath_history_seed): takes the SOL peak from the summary or raw trades and converts it
   at the CURRENT oracle SOL/USD rate, not the rate at the time of the peak. So a seeded USD ATH can differ from the live rule.
