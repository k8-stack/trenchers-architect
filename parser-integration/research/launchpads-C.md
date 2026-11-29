# Launchpad parser readiness C: Wavebreak, Float, PancakeSwap CLMM (Solana), Raydium V4
Research date 2026-11-20. Public RPC only (api.mainnet-beta.solana.com). No repo modified.

## 1. Wavebreak (Orca)  -> PARTIAL (leaning READY; low volume)
- What: Orca's standalone launchpad (orca.so/tokens). Bézier-curve bonding curve, human-gated (CAPTCHA -> on-chain "permission" consumption), graduates into an Orca Whirlpool.
- Program: `waveQX2yP3H1pVU8djGvEHmYg8uamQ84AuyGtpsrXTF` (found in the official npm SDK @orca-so/wavebreak 2.0.0). RPC: executable, BPFLoaderUpgradeable, programData nEuknUvGZK5UVyq3Tf18tcpNtC7dmjPMirrry66SkAs.
- IDL/source: no Anchor IDL account checked; but official TS client (generated Codama code, instruction/account/event types) is on npm `@orca-so/wavebreak` (+ `@orca-so/wavebreak-authorization-provider`), repo github.com/orca-so/wavebreak is NOT publicly readable (API 404) but github.com/orca-so/wavebreak-sdk-examples (ts-sdk, rust-sdk) is public; third-party Rust crate `orca_wavebreak` on lib.rs (0.8.x). Math doc is shipped in the npm package (src/math/README.md).
- Instructions (from SDK): createLaunch, createLockedlaunch, createPresale, tokenBuyExactIn/ExactOut, tokenSellExactIn/ExactOut, tokenRefund, bondingCurveGraduate, graduateWhirlpool, graduateManual, bondingCurveClose, collectFees, lp*, permission*.
- Events: emitted as `Program data:` logs (sol_log_data), NOT emit_cpi. Payload = 1-byte Borsh enum tag (not an 8-byte sha256 discriminator) + fields. Enum `Event` order: 0 BondingCurveCreated, 1 TokenBought, 2 TokenSold, 3 TokenRefunded, 4 BondingCurveGraduated, 5 BondingCurveClosed (tag 2 confirmed on a real TokenSellExactIn tx: log began 0x02). Field layouts in SDK dist/generated/types/event.d.ts: TokenBought/TokenSold = buyer|seller, baseMint, quoteMint, amountIn, amountOut, priceBefore/After, quote/base amounts before/after, protocolFee. Created has quote mint, decimals, both token programs, curve params, graduation targets/methods. (Tag-order inference should be re-verified against the SDK codec before coding.)
- Curve: cubic Bézier discretised into bins with constant sqrt_price (Whirlpool-style Q64 sqrt price); start/end price + 2 control points; graduationTarget in quote; quote mint and decimals/token program per-curve (read from BondingCurveCreated). Math is open (Rust/wasm in SDK).
- Migration: graduates into Orca Whirlpool (whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc), LP escrowed/locked options.
- Evidence: buy `4UHACA746r4ma2ScrsoYrXBX7XCmai2NUdHw5v7jrXhj7LQiRVzuj9QbZyrsjT9B3N4VycP2u9mckwjB5wiM1Duk`; sell `2q4T1VgzhrtvMjxJ7oorfJH65sxAA2tBE83CvFzvgaHFrea8CevupU89PtLTNmpyX8v4ro5StpSf9UQKCdyrcuMh` (also did a Whirlpool SwapV2 in the same tx); create `5b1ZmNPwUsewdccX3NpFpu3G5K7qAjBnpRs1jS7R1GqMDGs98Bi6WeVsZzamEfc5JChowH89kW6FJ3g93hu6E4k7` (CreateLockedlaunch).
- Activity: LOW. Last 1000 program sigs span ~210 days (~5 tx/day), 53% success. Last tx ~1.4 days before research. Barely worth a parser.
- Verdict: PARTIAL. Everything needed is public via npm SDK, but no on-chain IDL/repo confirmed and non-Anchor event framing; volume tiny.

## 2. Float (floatlaunch.xyz)  -> NO NEW TRADE PARSER NEEDED (brand on Raydium LaunchLab)  READY via existing LaunchLab parser
- What: memecoins "on top of tokenized stocks"; every coin launched on Raydium LaunchLab. Own thin program only handles fee payouts/claims (PayHolders, ClaimCoinFees, ClaimDevFees, ClaimCreatorFee, buyback); it CPIs LaunchLab ClaimCreatorFee/Harvest/ClaimPlatformFeeFromVault. Trades are plain LaunchLab buy/sell.
- Rail: Raydium LaunchLab `LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj`.
- **LaunchLab platform_config = `2TDPJJPV6nvTEqXABxrqno6Uzpipxxvh1zjLN3SMYn69`** (owner LanMV9..., 944 bytes, PlatformConfig discriminator a04e8000f853e6a0; decoded strings: name "Float", web https://www.floatlaunch.xyz). Filter LaunchLab pools by this pubkey (PoolState.platform_config at offset 165) to tag Float launches.
- Float program: `3KguFi7YYzLgttG46fRism16CfcuNCkDh6U7td9JTqxX` (executable, upgradable; admin Squads 2-of-3 2gJuHVeXf8x3VGLfWeDNkrGdReZomtNb635jf3ohSCTU), Float config `AgaKFP4SfEeeM4r4GcSWBwpEAbfHh7wLkJGHqpWrLBQV` (owned by Float program). Source: floatlaunch.xyz/docs (no GitHub). Only needed if you want fee/holder-payout analytics.
- Params (docs): 1B supply, ~$20k start mcap, graduates ~$150k, creator fee 1/2/2.5%, quote = paired tokenized stock / SOL / USDC etc. (Token-2022 appears in the txs), migrates to Raydium CPMM with Burn & Earn lock (`LockrWmn6K5twhz3y9w1dQERbmgSaRkfnTeTKbpofwE`).
- $FLOAT token `Bv1a7cEj5aRnJQhMw4kRQqAFesMSd5LwcDnUzq52BMmr` (not found as a LaunchLab PoolState by base_mint memcmp, so it may have been launched differently; irrelevant to parsing).
- Evidence: LaunchLab txs touching the platform config e.g. `VDHYBDe6G2k9RtGSo1WTckfVgc6Kyig7Kr9wf3gR1bbrGdifFX8xzHMeB2TnhPHh8kZNnjGkBDwv3Wgkdr552NY`; Float program calls e.g. `4HmnsYvJ2oK7Trt3UPe4hUzW58CYx1Jn6MaF6F3DJNJ2FXAo1q6XgWhvsrRAYBB7iVXHZP572DEdqsd4LSxTLnc8` (ClaimCoinFees+Harvest).
- Activity: ~1000 txs referencing the platform config in ~15 min (~1/s); Float program ~1000 sigs in ~43 min (mostly payout/claim bot). Active.
- Verdict: READY (no new parser; tag by platform_config). Caveat: stock-paired quote mints are Token-2022 / non-SOL, so quote pricing path must handle them.

## 3. PancakeSwap CLMM on Solana  -> READY (reuse Raydium CLMM parser, new program id)
- What: PancakeSwap v3-style CLMM on Solana. It is a fork of Raydium CLMM (amm_v3) with the same IDL. Not a launchpad (no native launches); it is a venue/AMM.
- Program: `HpNfyc2Saw7RKkQd8nEL4khUcuPhQ7WwY1B2qjx8jxFq` (source: hummingbot gateway pancakeswap-sol README; RPC verified executable, BPFLoaderUpgradeable). Official PancakeSwap docs/Solscan page do not list it (docs.pancake.xyz page 404); the SDK `@pancakeswap/solana-core-sdk` on npm still has the Raydium id CAMMCzo5... as a default, so do not take the ID from there.
- IDL: hummingbot/gateway `src/connectors/pancakeswap-sol/idl/clmm.json` (same as Raydium CLMM; instructions create_pool, swap, swap_v2, open_position*, increase/decrease_liquidity*, etc.; events SwapEvent, PoolCreatedEvent, Create/IncreasePosition etc.).
- Emission: Anchor `emit!` -> `Program data:` logs (NOT emit_cpi). Confirmed on real tx: after "Instruction: SwapV2", Program data starts 40c6cde8260871e2 = sha256("event:SwapEvent")[:8]. PoolCreatedEvent disc 195e4b2f7063353f. Instruction discs: swap f8c69e91e17587c8, swap_v2 2b04ed0b1ac91e62, create_pool e992d18ecf6840bc.
- Math: concentrated liquidity, sqrt_price_x64 (Q64.64), ticks, same as Raydium CLMM. Token programs: Token/Token-2022 via swap_v2.
- Evidence: SwapV2 inside arb-bot tx `nCnynzvJVJdZ5pq3Nhv8dpz6W4Msz9gjYAzxdfnUwzGX4Xir518GyzBUZZ9hw5mG4a2PP4cEz17a4hqLpQLQypN` (CPI at depth 2, so parser must scan inner instructions/logs).
- Activity: HIGH raw count: 1000 sigs in 107 s (~9/s), only ~38% successful (arb-bot noise, Custom 6001 etc.).
- Native-launch adoption: same rule as Raydium CLMM (pool created same tx as mint init) works unchanged; not checked how many tokens are launched natively on it (probably ~none).
- Verdict: READY (config change: add program id to the CLMM parser's program set).

## 4. Raydium V4 (AMM v4) `675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8`  -> READY
- RPC verified: executable, upgradeable loader, programData A7ZG7ByDi8DpzT9Ab7CiXhvgYTJQmaDPJkMDoPitaCQV.
- Source: github.com/raydium-io/raydium-amm (program/src: instruction.rs, log.rs, state.rs). Non-Anchor; native Borsh-ish with 1-byte instruction tag.
- Instruction tags (instruction.rs unpack): 1 Initialize2 (nonce u8, open_time u64, init_pc_amount u64, init_coin_amount u64), 3 Deposit, 4 Withdraw, 6 (SetParams), 7 WithdrawPnl, 9 SwapBaseIn (amount_in u64, minimum_amount_out u64), 11 SwapBaseOut (max_in, amount_out), 16 SwapBaseInV2, 17 SwapBaseOutV2 (no OpenBook accounts).
- Events: `Program log: ray_log: <base64>`; bincode, first byte log_type: 0 InitLog {time, pc_decimals u8, coin_decimals u8, pc_lot, coin_lot, pc_amount, coin_amount, market}, 1 Deposit, 2 Withdraw, 3 SwapBaseInLog {amount_in, minimum_out, direction (1 = coin->pc? check against account order), user_source, pool_coin, pool_pc, out_amount}, 4 SwapBaseOutLog {max_in, amount_out, direction, user_source, pool_coin, pool_pc, deduct_in}. Real logs seen: `A0B4fQEA...` (type 3) in tx `3Qzk1Awcxa1Xp149JxdnQxPDg4Dv5Cb34QGh8bv8nDdG9FjdKwbSaNH6XGHkNkafDjq4zwiDtUXTVn96sEqZDwwM`, `A7gwBp...` in `5mQJJAp8nhGwbktTg7zzrBGiETG4mm2jMeTEyodb27pK9hN91gYYnt8Gse26HDZNJ1as8pgh2Bakt5HboZdyE5La`. ray_log gives pool reserves (pool_coin/pool_pc) so price needs no balance deltas, but inner transfers give exact amounts and avoids the direction ambiguity.
- Pool create: Initialize2 account order (coin mint, pc mint at known indices ~8/9, lp mint, amm id, vaults, market). Native-launch rule works: same tx initializes base mint + create pool, InitLog gives initial pc/coin amounts and decimals. Pool state layout in state.rs (AmmInfo) for polling reserves/status.
- Quote: SOL (wSOL, 9 dec) / USDC / USDT (6); coin mint/pc mint order is pool-specific. Token program: SPL Token only (V4 does not support Token-2022).
- Activity: very high, ~15 tx/s on the program, 90% success.
- Verdict: READY.

## Summary table
| Item | Type | Program / config | Verdict |
|---|---|---|---|
| Wavebreak | standalone (Orca) | waveQX2yP3H1pVU8djGvEHmYg8uamQ84AuyGtpsrXTF | PARTIAL: SDK public, event tag layout to verify, low volume |
| Float | brand on Raydium LaunchLab | platform_config 2TDPJJPV6nvTEqXABxrqno6Uzpipxxvh1zjLN3SMYn69; fee program 3KguFi7YYz... | READY, no parser |
| PancakeSwap CLMM | Raydium CLMM fork | HpNfyc2Saw7RKkQd8nEL4khUcuPhQ7WwY1B2qjx8jxFq | READY (add program id) |
| Raydium V4 | native AMM | 675kPX9... | READY (ray_log + Initialize2) |

Sources: npm @orca-so/wavebreak 2.0.0; github.com/orca-so/wavebreak-sdk-examples; lib.rs/crates/orca_wavebreak; api.llama.fi/protocol/orca-wavebreak; floatlaunch.xyz + /docs; docs.raydium.io launchlab; github.com/hummingbot/gateway (pancakeswap-sol connector, idl/clmm.json); github.com/raydium-io/raydium-amm; Solana mainnet RPC getAccountInfo / getSignaturesForAddress / getTransaction.
