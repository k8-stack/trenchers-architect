# FIX7: unpriced Pons curve trades

Date: 2026-11-25. Database: `robinhood` on ft-1 (read-only queries).

## Counts (measured on 2026-11-25, live indexer still writing)

Curve trades with `usd_per_quote_raw = 0`: 240,124 (the rebuild reported 240,020; the rest are live rows written since). All are venue `pons-v2`.

| Quote of the curve | Unpriced trades | Quotes | Markets | Cause |
|---|---|---|---|---|
| Not a quote asset (an ordinary token) | 228,365 | 30 | 3,603 | No rate for an unlisted quote |
| cbBTC (onchain) | 5,490 | 1 | 76 | Trades 2026-08-28 18:39 to 22:03, first cbBTC rate minute 22:03 |
| CRCL (onchain) | 2,799 | 1 | 31 | Trades 2026-08-07 to 2026-08-15, first CRCL rate minute 2026-08-16 00:21 |
| WYFI (`usd_method = none`) | 3,467 | 1 | 68 | Unpriced by owner decision (F31) |

The 30 unlisted quotes are community tokens that themselves trade on Uniswap v3/v4. Every one of their own trades is priced (for example `0xaa07a0e9...28a3`: 712,702 trades, all priced; it quotes 116,772 unpriced curve trades). `quote_prices_1m` has no row for any of them, as designed: they are not quote assets.

## Cause

`RateBook::rate_for` (`foldv3/quotes.rs`) returns `(0, none)` for any quote that is not in the verified list. A Pons curve may be quoted in any ERC-20, so a curve quoted in a community token got no dollar rate, although the chain gives one: the quote token's own price against WETH or a stock.

## Fix (branch `hood/FIX7`)

`TokenUsd` in `foldv3/quotes.rs`: the fold keeps each token's last USD price per raw unit, taken only from its trades against a quote asset (direct price; one hop, a derived price is never stored). In `Fold::emit_trade`, a trade whose quote has no rate and is not a listed asset takes that token's last price as `usd_per_quote_raw`, with `usd_source = 'onchain'`. Listed assets with method `none` (WYFI) stay unpriced. No schema change. Unit test: `should_price_a_curve_quoted_in_a_traded_token`.

Not changed: cbBTC and CRCL residue (8,289 trades). Those trades happened before any market for the quote existed, so the chain gives no rate at that time. A backward fill would invent a price; left alone.

## What a re-run of A2/B1 would change

- A2 (`quote_prices_1m`): nothing. The fix touches only trade rows.
- B1 (trades) for folders holding Pons curve trades quoted in community tokens: measured, all 228,368 such trades come after the quote token's first priced trade in history. The book is in memory and starts empty at each B1 folder, so a curve trade before the quote token's first priced trade INSIDE the same folder stays unpriced. Estimate: most of the 228,368 become priced; the exact number depends on folder boundaries and was not measured.
- Expected curve coverage after a re-run: about 8,289 + 3,467 + the per-folder start gap unpriced, from 240,124 now (estimate, not measured).
- Token state (`volume_usd`, ATH USD) of the affected curve tokens moves from 0 to a value once the Full fold re-folds them.

## Follow-ups

- The live preview in `foldv3/live.rs` uses the rate book only, so a curve trade quoted in a community token shows no USD in the socket until it is committed.
- Seed `TokenUsd` at fold start from `token_state` (last_price_raw x last_usd_per_quote_raw) to close the per-folder and per-restart gap.
