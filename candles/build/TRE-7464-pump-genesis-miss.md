# TRE-7464 / TRE-7454: two pump.fun creates with no genesis bar (9V9Kc2jk.., 8FXGS1J3..)

Status 2026-10-25: investigated on prod image 77c133bc2 (read-only). NOT A CODE BUG. No PR opened.

## Answer

- The two tokens are NOT native-SOL launches. Both are PAIRED curves quoted in the pump.fun coin "BTC"
  (`C5xph2yL6gMdxmuLGxJBkGpmuDFfyi5fqkBNhvL6pump`). MEASURED from the create transactions' own `CreateEvent`.
  The 10-25 live check (solved-todo-later, "TRE-7464 part 2 LIVE CHECK") mislabeled them as native SOL.
- At both create seconds the quote book had no price for BTC: every pump.fun fill quoted in BTC in those seconds was
  quarantined as `exotic_quote` in `pulse.trades_unpriced`. MEASURED.
- A paired launch is converted only at the create's own rate, and with no rate there is no bar
  (`genesis_bar.rs:272`, `create_quote` returns `None`, then `pump_fun_launch` returns `None` at
  `genesis_bar.rs:350`, so `note_pump_fun_launch` notes nothing at `genesis_bar.rs:554`). CODE. That is the
  designed behaviour: a later rate would break "USD is the trade-time price".
- Class (9.9 h, 2026-10-24 21:20Z to 10-25 07:15Z): 73 of 2,497 untraded pump.fun creates have no bar (2.9 %).
  All 73 are paired, 0 native. Every one had its quote unpriced by the book at the create (67 with quarantined
  fills of that quote within 10 s, 6 whose quote had no fill at all). In the control sample of 80 creates WITH a
  bar, 0 had an unpriced fill of their quote nearby. MEASURED.
- The real gap is quote-book coverage for small pump.fun quote coins, which also quarantines their fills
  (10,125 pump.fun fills as `exotic_quote` in the same window, about 1.3 % of 745 k paired pump.fun fills). That is a
  pricing issue, not a genesis issue. Follow-up below.

## Evidence

Downloads (public RPC `api.mainnet-beta.solana.com`, `maxSupportedTransactionVersion: 1`) and scripts:
`/tmp/claude-1000/-home-anand-TrenchersAI/fb470376-2982-4629-9d7e-a950d2ba2252/scratchpad/{tre7464-miss-dl,scripts7464m}/`.

### The two creates (MEASURED)

| Mint | Signature | Block time (UTC) | Instruction | `CreateEvent` quote | Seed (vtr / vsr) | Quote width in tx |
| --- | --- | --- | --- | --- | --- | --- |
| `8FXGS1J3Nd1SALem2YVfQWf2Chzd3JvNtSoTHb7dZRtx` (SLING) | `2NM57gGHT6p2gA9BwokipesENigBU1WHHFPb29YsLg34dnHfdnEhswUYafvxgBEmX4oKaW1u4cjY3ZmC5PzZFMq3` | 03:21:44, slot 461102944 | `CreateV2`, no dev buy | `C5xph2yL..` (BTC) | 1.073e15 / 371,619,767,244 | 6 |
| `9V9Kc2jkBy1y6vxeXwnVfbJbZHs7dB4KTrBZsqKZpump` (TIT) | `4TSWB9ootqD2DZJ11w6S9dnXkE6Ky5gZ5G6sWS2szgQFt4enyeoDvBZvt9TwPNHxWPoJZJaDeT1vcCSPuy2fu9NE` | 03:35:11, slot 461106730 | `CreateV2`, no dev buy | `C5xph2yL..` (BTC) | 1.073e15 / 348,584,117,077 | 6 |

- Neither token has any `pulse.trades` row (03:00 to 08:00). MEASURED.
- `GET /terminal/{mint}/candles?res=1s` on the prod indexer pod returns `count: 0` for both. MEASURED.
- The pod (`st-indexerd-66d5649f45-qrjvx`, up since 10-24 ~13:30Z) witnessed both creates live, so the
  "created before restart" gap does not apply. MEASURED (pod age) / INFERRED (single replica).
- Ingest lag of the create rows 3.6 s and 2.4 s, far inside `CREATE_RATE_MAX_AGE_SECS = 30`. MEASURED.

### The quote book at the create (MEASURED)

| Window | BTC-quoted pump.fun fills priced | BTC-quoted fills quarantined `exotic_quote` |
| --- | --- | --- |
| 03:21:42 to 03:21:46 (8FXG create 03:21:44) | 0 (2 priced at 03:21:46, `outside` tier) | 22 (pump.fun 16, pumpswap 6) |
| 03:20:40 to 03:22:00 | 2 | 338 |
| 03:34:50 to 03:35:20 (9V9K create 03:35:11) | 2 (all before 03:34:51) | 130 |
| first priced BTC fill after 9V9K | 03:35:25 (`corroborated`) | |

The pump.fun fill path reads the same `QuotePriceBook::get_with_trust_at` (`st-indexerd.rs:5293`) as the
genesis path (`genesis_bar.rs:272`), so a quarantined fill in the same second is direct evidence the book returned
`None` for that quote at that moment. INFERRED (same call, same process, same second).

### Class size (MEASURED)

- 16,478 pump.fun creates, 2,497 with no pump.fun fill in the window. Each untraded mint read through the prod
  indexer API (`res=1s`, create +- 30 s): 2,424 with a bar, 73 without.
- All 73 misses decoded from their own create tx: 73 paired, 0 native, 0 Mayhem; 66 `CreateV2`, 7
  `CreateCoinAndBuyJupiterBondingCurve` (the buy leg is a different mint). 22 distinct quotes; top:
  `9uNgkUWs..` 15, `C6YAkAbE..` 10, `78PREB1e..` 9, `6GmAFSYs..` 7, `C5xph2yL..` (BTC) 6, `GYFGHK9e..` 4.
- Quote state at each miss (+-10 s): 45 only quarantined fills of the quote; 22 mixed (priced fills come from
  another path, e.g. `derived_1` on stonkfun/raydium_cpmm for `6GmAFSYs..`, or a book row that expired seconds
  before: `8GmHKYra..` priced at -3 s, unpriced from -2 s); 6 no fill of the quote at all (several quotes,
  e.g. `C6YAkAbE..`, `78PREB1e..`, had no priced pump.fun fill in the whole 10 h).
- Control: 80 random creates WITH a bar: 17 native at the genesis seed, 63 paired; all 62 paired with a quote fill
  nearby had it priced with 0 quarantined. The paired miss rate is about 73 / (73 + ~1,910) = 3.7 %. ESTIMATE
  (paired share of the hits scaled from the 80-sample).

## Cause

No code defect in the genesis path. The genesis bar of a paired pump.fun launch needs the quote's price at the
create (`create_quote`, `genesis_bar.rs:249-287`). For these 73 creates the quote book did not hold one
(small pump.fun coins used as quotes whose book row lapses or never forms), so the bar is absent, the same way the
fills of those quotes are quarantined rather than priced at a guessed rate. Candidates ruled out:

| Candidate | Result |
| --- | --- |
| CreateEvent missing / mint mismatch / non-"pump" mint | Event present, mint equals the create's mint for both (8FXG.. included). MEASURED |
| Different instruction / variant | Plain `CreateV2`, handled by `parse_pump_fun_create`. MEASURED |
| Native seed not exactly the genesis seed | Not native at all. MEASURED |
| Registry race / restart / map clear | Evidence is the precondition; a paired launch with no rate is never noted. Same pod witnessed both. CODE + MEASURED |
| Bar written then removed | The bar is never stored (pure overlay, `genesis_bar.rs:36-42`). CODE |
| Create rate freshness (30 s) | Lag 2.4 to 3.6 s. MEASURED |
| Quote width proof (`chain_decimals`) | Tx states BTC at 6 decimals; book misses before this check. MEASURED |

## Impact

- 73 untraded paired creates in 9.9 h (about 7/h) show an empty chart until their first priced fill. Native launches
  are unaffected (0 misses). MEASURED.
- When such a token does trade while its quote is still unpriced, its fills are quarantined too, so the chart stays
  empty for the same reason. Fixing quote coverage fixes both.

## Fix

None in the genesis path, by design. Pricing the bar at a later rate would violate the rule that USD is the
trade-time USD price. No PR.

## CI / Greptile

Not applicable (no PR).

## Follow-ups (need Anand's decision)

1. Quote-book coverage for pump.fun quote coins: `C5xph2yL..` (BTC) alone had 4,423 quarantined pump.fun fills in
   9.9 h while 88 k of its fills (all venues) were priced, so its book row flaps; `9uNgkUWs..`, `GYFGHK9e..`, `FAuc5ZDy..` similar;
   `C6YAkAbE..`, `78PREB1e..` never priced on pump.fun. Owner: quote pricing (quote_canonical / DAS lane), not
   candles. Worth a ticket: why the canonical tier (`quote_canonical::serve`, a pump coin's own market) does not
   cover a pump coin like BTC that has a PumpSwap market.
2. Correct the 10-25 live-check note: the "2 native SOL" misses are BTC-paired, same class as the 26 "quote other".
