# PancakeSwap CLMM (Solana): recon

Session started 2026-11-20. Public RPC only (`api.mainnet-beta.solana.com`).
Worktree: `~/TrenchersAI/st-wt-parser-pancakeswap-clmm`, branch `feat/parser-pancakeswap-clmm` off `origin/dev` (f986f5f7d4).

## Verified on chain

| Fact | Result |
|---|---|
| Program `HpNfyc2Saw7RKkQd8nEL4khUcuPhQ7WwY1B2qjx8jxFq` | executable, owner `BPFLoaderUpgradeab1e…`, programdata `66S4Bs8HVyaPdQ5JGfKixEZMf5CczcfnLGgGYEKnvi3Z` (read from chain, for `program_watch`) |
| Evidence tx `nCnyn…QypN` | slot 471453357, `err: null`; HpNfyc invoked at depth **2**; one `Program data:` line inside the HpNfyc frame starts `QMbN6CYIceI` = `40c6cde8260871e2` = SwapEvent. Confirmed. |
| Pools | `getProgramAccounts` dataSize 1544 (PoolState, same size as Raydium): **1,702 pools**. 849 have exactly one of WSOL/USDC/USD1 (400 WSOL, 436 USDC, 13 USD1), 20 are quote/quote, 833 have no priced quote. |

## IDL diff (hummingbot `pancakeswap-sol/idl/clmm.json`, metadata name `amm_v3`, "Pancake concentrated liquidity AMM")

Against our pinned `crates/st-indexer/parser/idls/raydium_clmm_v0.1.0.json`:

- `swap`, `swap_v2`, `swap_router_base_in`: same discriminator, args and account list.
- `create_pool`: **identical**.
- `SwapEvent`, `PoolCreatedEvent`, `PoolState`, `AmmConfig`: **identical** types.
- Event discriminators identical (SwapEvent `40c6cde8260871e2`, PoolCreatedEvent `195e4b2f7063353f`).

Differences (none on the decode path we use):
- Pancake has NO `create_customizable_pool(_v2)`, no limit orders, no dynamic fee (all newer Raydium additions present only in `raydium_clmm_published_e7e0c96.json`).
- Pancake-only: `create_permissionless_farm_switch`, `toggle_permissionless_farm_switch` (admin/farm).
- Error codes differ (irrelevant to decode).

Conclusion: the Raydium decoders apply byte-for-byte; only the program ID differs.

## Native launches (the UNVERIFIED item)

Method: for each of the 849 single-quote pools, take the pool's oldest signature (when < 1000 sigs), fetch that tx, and check (a) `Instruction: CreatePool` in logs and (b) an `initializeMint*` of the base mint in the same tx. Script: scratchpad `native_scan.py`.

Result (public RPC, rate-limited; scan stopped at 350 of 849 pools to free the RPC for fixtures):

| Outcome | Pools |
|---|---|
| Oldest tx found and it is the `CreatePool` tx | 74 (40 USDC, 33 WSOL, 1 USD1; created 2025-06-23 .. 2026-10-17) |
| Pool has >= 1000 signatures (busy, established market; oldest tx not reached) | 128 |
| RPC 429 / not fetched | 148 |
| **Base mint initialized in the same tx as `create_pool` (native launch)** | **0 of 74** |

The last pool create on the program was 2026-10-17, about a month before this
recon: pool creation is rare, and the creates are LP pools for existing tokens
(cbBTC, SENB…, stables). The `InitializeMint2` seen inside creates is the
position-NFT mint (`OpenPositionWithToken22Nft`), never the base.

**Decision (per the task file):** scope is swap pricing for tracked tokens.
Because the decoder is shared, the Raydium adoption rule comes for free and
stays: it fires only on proof (base mint initialized in the create tx), so it
stays dormant unless a real native launch appears. No PancakeSwap-specific
adoption code was written.

## Live activity (2026-11-20 ~01:50 UTC)

Last 1,000 program signatures spanned 65 s (~15 tx/s); 692 of 1,000 failed
(69 %, research said ~62 % failed). The stream subscribes with `failed: false`,
and every lane refuses `meta.err`.

## Fixtures (committed under `crates/st-indexer-parsers/src/parsers/fixtures/`)

| File | Tx | What |
|---|---|---|
| `pancakeswap_clmm_arb_cpi_swap.json` | `nCnyn…QypN` (slot 471453357) | SwapEvent at CPI depth 2 inside an arb; WSOL/cbBTC pool `9Gx2jR…`; `zero_for_one=false`, 27,838 raw cbBTC (8 dp) in, 236,489,524 lamports out = SELL. Vault deltas match exactly. No trade-fee tail in this build (fee reported 0 = unknown). |
| `pancakeswap_clmm_failed.json` | `2sWSsk…naBd` | Failed (InstructionError [4, Custom 6001]) Jupiter-routed tx through Pancake. |
| `pancakeswap_clmm_create.json` | `4WLnNx…6kZbj` (slot 458176010) | Real `create_pool` SENB…/WSOL; base NOT minted in tx. |

No migrate exists (plain AMM). A separate direct (depth 1) buy fixture was not
collected: every successful tx sampled was depth-2 arbitrage, and public RPC
rate limits stopped a wider search. The depth-2 path is the harder one.

## Monitoring facts

- Programdata `66S4Bs8HVyaPdQ5JGfKixEZMf5CczcfnLGgGYEKnvi3Z`, upgrade authority
  `Em3wKQYD83ph9LmSt6xBZeB9DpozT55AcGa61EYxHRVh` (single key, not Raydium's Squads).
- No on-chain Anchor IDL account published.

## Not verified / open

- Axiom's "PancakeSwap CLMM" label vs this program id: not checked against an
  Axiom-tagged token (no Axiom access from this session).
- `swap_router_base_in` usage on Pancake: not measured; those events count as
  `unpaired` (not paged).


## Price check (RPC + DexScreener, not the LaserStream rig)

Pool `9Gx2jR…` (cbBTC/WSOL): our decoded fill = 236,489,524 lamports / 27,838 raw
(8 dp) = **849.5 SOL per cbBTC**; the event's post-swap sqrtPriceX64
(200043395199660818) gives 850.3; DexScreener `priceNative` 850.89 at
2026-11-20 ~02:45 UTC (fixture ~30 min older). Agreement within 0.2 %.
The live stream check was run afterwards on Shyft Yellowstone gRPC (see below).


## Live stream check (Shyft Yellowstone gRPC, `trenchers-secrets` creds), 2026-11-20

Two 7-minute captures, `accountInclude=[HpNfyc…]`, `failed: false` (same filter as stream A), CONFIRMED.

| | run 1 | run 2 |
|---|---|---|
| txs delivered | 1,209 | 1,014 |
| SwapEvents written by HpNfyc (frame provenance) | 1,203 | 1,025 |
| same-discriminator SwapEvents from OTHER programs in those txs (rejected) | 314 | 168 |
| single-quote (WSOL/USDC/USD1) fills | 494 | 500 |
| event legs vs pool vault deltas, mismatches | **0 / 494** | **0 / 500** |
| distinct priced pools | 27 | 25 |

Last fill price vs DexScreener `priceNative`, same pool, run 2:

| Pool | Pair | Fills (7 min) | Ours | DexScreener | Δ |
|---|---|---|---|---|---|
| `22HUWiJa` | USDT/SOL | 131 | 0.013724 | 0.01372 | 0.03 % |
| `J734vwZx` | CAKE/USDC | 80 | 1.57535 | 1.5801 | 0.30 % |
| `3nLR2Knq` | WETH/SOL | 61 | 23.9995 | 24.018 | 0.08 % |
| `5YPxToTo` | PUMP/SOL | 58 | 3.5111e-5 | 3.507e-5 | 0.12 % |
| `4WbZ1HKe` | CAKE/SOL | 55 | 0.021766 | 0.02171 | 0.26 % |
| `4Z4zdfKG` | CAKE/SOL | 25 | 0.021649 | 0.02164 | 0.04 % |

Volume shape matches too: CAKE/USDC 221 USDC in 7 min vs DexScreener $216 in 5 min; CAKE/SOL `4WbZ1HKe` 54 of 55 fills are buys vs DexScreener m5 txns 54/1.

**Scope of this check:** the stream was decoded by an independent Node decoder that applies the bridge's rules: program-frame provenance, single-quote orientation, legs checked against vault deltas. It was not the Rust binary. The Rust decoder is pinned to chain by the replay tests. MC and card display were not checked, because no PancakeSwap pool belongs to a tracked card, so nothing reaches a card. USDT/SOL fills are refused by the bridge (USDT is a quote asset); the price here only validates the decode.
## End-to-end check on staging (2026-11-21)

Staging `st-indexerd` runs image `8034a78ea2`, which contains the PancakeSwap merge (`e512f5e0ac`). During the Shyft soak (TRE-9999) staging holds its own Shyft stream, so it already ingests PancakeSwap. Production does not yet: it needs the dev -> main promotion.

**Parser (staging counters, about 60 min since the pod restarted)**

| Metric | PancakeSwap CLMM | Raydium CLMM (reference) |
|---|---|---|
| stream-A txs / bytes | 37,508 / 351 MB | 316,820 / 3.0 GB |
| parser calls matched | 28,526 | 145,744 |
| decode drops (unpaired / unnamed / unknown decimals) | **0 / 0 / 0** | 78 / 0 / 0 |
| unknown discriminators (ix / event) | **0 / 0** | — |
| program_watch deployed slot | 432,564,695 (reporting) | — |
| quote legs priced / anchored / ambiguous | 126 / 6,760 / 22,101 | — |
| fills refused by the routing guard (known mint on another venue / unknown mint) | 6,599 / 24 | — |

PancakeSwap's bytes are about 12 % of Raydium CLMM's. At production's ~43 GB/day for Raydium CLMM that is roughly 5 GB/day more on stream A.

**Pulse filter (dev FE backend: `GET /pulse/{column}?source=pancakeswap_clmm_native`)**: New 0, Final Stretch 0, Migrated 0. That is correct: no token is born on PancakeSwap (0 of 74 creates in recon).

**Token check: CAKE `4qQeZ5Lw…`**

| | Staging card | Prod card (before deploy) | PancakeSwap pool `J734vwZx` | Raydium pool `7XZQAxmB` | Axiom |
|---|---|---|---|---|---|
| price USD | **1.46011** | 1.56841 (on 2026-11-20) | 1.4601 | 1.4625 | — |
| main pool | **`J734vwZx` (PancakeSwap)** | `7XZQAxmB` (Raydium) | | | Raydium pool |
| also_on | meteora_damm_v2_native, **pancakeswap_clmm_native** | meteora_damm_v2_native | | | "+6" pools |
| volume 24h | $7,660 | $4,385 | $14,870 | $11,774 | — |

The price is right on both venues; the pools sit within 0.2 % of each other. **But on staging, CAKE's main pool moved to the PancakeSwap pool**, which differs from Axiom. The routing rule did not change. CAKE is a quote-asset card, and the existing quote-asset gate admits that asset's primary pool on any decoded venue, the same as it already does for Orca and DLMM. The main-pool book then took PancakeSwap: the two pools have about equal liquidity ($50.8k against $53.1k), so the pick comes down to which pool traded first after the restart, or a 30-minute silence. Production will behave the same after deploy. Decide whether that is acceptable; the price is correct either way.

**Not done:** FE screenshots against Axiom. I have no browser session on dev.trenchers.ai, and no PancakeSwap-labelled token exists to screenshot.
