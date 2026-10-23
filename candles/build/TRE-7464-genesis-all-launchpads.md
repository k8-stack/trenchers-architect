# TRE-7464 part 2: genesis candle for every launchpad whose create proves its launch

Status 2026-10-22: PR st#3815 open to dev (branch `feat/tre-7464-genesis-all-launchpads`, clone `/home/anand/TrenchersAI/st-wt-genesis-paired`). Not merged, not deployed. Greptile and CI: end of this file.

## Answer

The genesis bar now draws for every venue whose create transaction itself states the launch price, priced from that create's own bytes:

| Venue | Evidence | Enabled | First stored open matches | Label |
| --- | --- | --- | --- | --- |
| pump.fun native SOL | `CreateEvent` sentinel + 30 SOL / 1.073B seed | yes (TRE-7454) | 5,205 of 6,495 | MEASURED 10-21 |
| pump.fun paired | `CreateEvent` `quote_mint` + own seed, converted at the create | yes | 494 of 494 at the fill's own rates | MEASURED |
| `raydium_launchpad`, `bonk`, `stonkfun` | `PoolCreateEvent` curve + vesting params | yes | 95 of 103 | MEASURED |
| `meteora_dbc` | pool config `sqrt_start_price` | yes | 39 of 52 exact, 46 of 52 within 0.1 % | MEASURED |
| `moonshot` (DBC) | same | yes | 19 of 19 | MEASURED |
| `jupiter_studio` (DBC) | same | no | 3 of 10 (most others 0.05 to 0.4 % above) | MEASURED |
| `bags` (DBC) | same | no | 2 of 11 (stored 1.3 to 19 % above config start 2.9e-8) | MEASURED |
| Moonit, AMM natives | pool init is not a launch | no | - | CODE |
| Boop, Sugar, Send, Trench, Heaven, Surge, Bonkers | no creates in 7 d (TRE-7454) | no | - | MEASURED 10-21 |

## Measurements (prod read-only; public RPC for raw transactions)

Scripts and downloads: `/tmp/claude-1000/-home-anand-TrenchersAI/fb470376-2982-4629-9d7e-a950d2ba2252/scratchpad/{scripts,tre7464-genesis}/`.

### pump.fun paired

- 3 h of pump.fun creates, first fill per mint with `quote_mint != ''`: 516 mints, 494 priced. Stored `pre_price_sol` equals `(pre_quote_reserve / 10^qd x quote_usd / sol_usd) / (pre_token_reserve / 1e6)` for 494 of 494 (1e-6). MEASURED.
- 482 of 516 first fills start from 1.073e15 tokens; seeds vary per create (PUMP: 671,711,573,297 / 664,433,494,036 / 681,617,318,015 ...). MEASURED.
- 7 of 7 sampled create transactions (one per quote): `CreateEvent` `(vsr, vtr)` equals the first fill's pre-reserves exactly; the quote's decimals are in the tx balances. MEASURED.
- 10 untraded creates 14:xx: 8 PUMP, 1 DJTu7vi8, 1 native; every paired one names the quote's decimals in its own token balances (so the width proof works with no dev buy). MEASURED.
- Many pump.fun transactions are now version 1 (`maxSupportedTransactionVersion: 1` needed on public RPC). MEASURED.

### LaunchLab family

- 24 h of creates: stonkfun 678 (8 untraded), raydium_launchpad 90 (1), bonk 47 (0). MEASURED. (That read estimated 23 M trade rows, slightly over the 20 M budget; later reads were split into 7 h windows.)
- `PoolCreateEvent` tail decoded on 114 sampled creates. The program's virtual reserves are, with `A = total_base_sell`, `Q = total_quote_fund_raising`, `S = supply - total_locked_amount`: `n = Q*A*A/(S-A)`, `d = Q*A/(S-A) - Q`, `vb = n/d`, `vq = Q*Q/d` (integer division). Equal to the same-tx `TradeEvent` constants 91 of 91 (plus 3 of 3 later first-trade txs), to the unit. Migrate fee does not enter. MEASURED.
- Launch price vs stored first open (first fill's own rates): stonkfun 41 of 44, raydium_launchpad 31 of 34, bonk 23 of 25 = 95 of 103. Misses: first stored fill has `real_base_before > 0` (earlier fills not stored: `7ZCnmhFL`, `3e6ZaaMw`), or the stored open disagrees with the on-chain constants by about 9.4x on non-standard pools (`CBjDr1n4`, `CJz97FMg`, `Dk6LcNP1`, `AsNbYXHv`; for `CBjDr1n4` the first fill's own TradeEvent shows `rbb = 0` and constants equal to ours). MEASURED; the stored-open bug is separate, not fixed here.

### Meteora DBC

- 6 h: meteora_dbc 518 creates (15 untraded), moonshot 6, jupiter_studio 3, bags 1. 290 "meteora_dbc" creates had a first trade on pump.fun or DAMM v2 (mints that also exist elsewhere); the registry-venue check keeps those off. MEASURED.
- 46 distinct configs in 78 sampled creates; some configs are created in the create transaction. So the launch can wait for the config fetch (`PENDING_RETRY`). MEASURED.
- Launch = config `sqrt_start_price` @392: meteora_dbc 39 of 52 exact; 7 within 0.1 % (stored open walked back from the fill); 5 whose first fill bought the whole curve (stored open = config migration price); 1 config created in the create tx (`8vbmAjYN`, 6.7 %). moonshot 19 of 19. jupiter_studio 3 of 10, bags 2 of 11: left off. MEASURED.

## Design as built

- `parser::raydium_launchpad::events`: `LaunchLabPoolCreate.launch: Option<LaunchLabLaunch>` from the tail (`launch_curve`, `constant_curve_launch`, exact 256-bit `mul_div`). Constant curve only.
- `st-indexer-parsers`: `LlCreate.launch` (`attach_launches`, live and RPC-json paths); `PumpFunCreateLaunch.quote_mint`.
- `st-indexer-core::dbc_curve_params::installed_endpoints` (read only).
- `terminal::genesis_bar`:
  - `create_quote`: SOL/WSOL needs no rate; dollar stable at $1; else book `get_with_trust_at` with `chain_decimals` proof and read-only `would_refuse`; only for an on-chain block time within `CREATE_RATE_MAX_AGE_SECS = 30` of now.
  - `pump_fun_launch`, `launchlab_launch` (6-decimal base only), `dbc_launch`; `witnessed_launch` = `quote_raw_per_base_raw x lamports_per_raw x 10^bd / 1e9`.
  - `note_launch` (first per mint stands; a second venue voids), `note_dbc_launch` (pending when the config is not cached), `ensure_with` (resolves pending through `installed_endpoints`).
  - `Genesis.price_usd`: converted launches carry USD at the create's SOL/USD rate; `ensure_usd` skips the minute lookup for them.
  - `venue_draws_genesis`: PumpFun, RaydiumLaunchLab, Bonk, StonkFun, MeteoraDbc, Moonshot.
- `st-indexerd`: pump.fun, LaunchLab and DBC create arms note evidence before `handle_create_with_supply` (`genesis_create_quote` helper; source test extended).
- Metric unchanged: `st_indexer_candle_genesis_bars_total{unit}`; no venue label.
- Docs: `st-indexerd.md` genesis section (per-venue table), `terminal.md`, `candle-data-model-and-repair.md`, `st-common.md` row text.

## Tests (TDD, real bytes)

- `events.rs`: 3 real create + dev-buy pairs (vested raydium_launchpad, stonkfun, 750M raydium_launchpad): derived constants == TradeEvent constants; refused curves, cut tail and non-constant variant state none.
- `pump_fun_event.rs`: DOTCAT fixture names PUMP as `quote_mint`.
- `genesis_bar_tests.rs`: real untraded PUMP-quoted `CreateEvent` (`22y4hf8E...`); stored first open of `QRCNfGbW...` (paired); stored first opens of `14TR4tof...`, `27aRYzs7...`, `3yyo69nG...` (token-quoted, 9 dec); DBC `2LCu6D6S...` config sqrt; create_quote freshness / stable / book / width proof; end-to-end SOL + USD bars; DBC pending -> priced; first-wins / cross-venue void; registry venue mismatch draws nothing; venue off-list.

## Left for Anand / follow-ups

1. Separate bugs found: LaunchLab stored first opens about 9.4x off the on-chain constants on some non-standard pools; DBC whole-curve first fills store the migration price as their open; bags/jupiter_studio stored first opens above config start (unexplained; enable those two once explained).
2. Evidence is RAM only: tokens created before a restart get no bar (same as TRE-7454).
3. Post-ship: `st_indexer_candle_genesis_bars_total` should rise well above the native-only rate (sol 4, usd 78 in the first ~30 min of TRE-7454); open an untraded PUMP-quoted token, a stonkfun and a meteora_dbc token: one flat bar in SOL and USD; `..._api_bar_rejected_total{reason="no_trades"}` stays 0.

## Greptile / CI

(updated below)
