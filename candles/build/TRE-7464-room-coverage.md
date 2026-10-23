# TRE-7464 part 1: terminal room coverage

Date: 2026-10-22. Linear: TRE-7464 (part 1 only; part 2, the initial candle, is TRE-7454).
PR: solana-terminal #3814 to `dev`, branch `fix/tre-7464-room-coverage`, clone `/home/anand/TrenchersAI/st-wt-room-coverage`.

## Answer

The token was never dropped by the indexer. Its create is indexed. It read
price $0 / MC $0 / "No trades yet" because it is an **untraded DBC shell that
was restored after a pod restart**. The fix for that class is st#3732. It was
merged to `dev` on 2026-10-22 05:47Z and is **not in prod** (prod image
`689fc5e17`, promoted 10-21 18:22Z). PR #3814 adds no production code. It pins
st#3732 on the real mainnet bytes of the reported token. Nothing in the root
cause needs a design decision. **What is left is a deploy.**

## What the report was

| Claim | Label |
|---|---|
| The address in the report, `2gE8Mzat4uCtkPGQUN9UYrm91qktRaVTmChwpZ8JHUjA`, is the DBC curve **pool** (account 5 of `InitializeVirtualPoolWithSplToken`). Axiom puts the pool in its URL. `/pulse/token/2gE8…` answers `unknown mint` by design. | MEASURED (public RPC create tx) |
| The Axiom tab is base mint `2xu3XeU1ZVAQFsFaC7U2DaRuVLAi592DTNJcfjWkjupx` (Troll Real). The Trenchers tab on the screenshot is its sibling `FBCMgWRyCjcEg7sKHfrXiNcb9J9ZMhR7XH7nPJs1jupx` (Nyan Real), created 6 min later by the same creator `2YQG…U8G` with the same preset (USDC, liquidity $6.35k). | MEASURED (`pulse.creates`, screenshot) |
| Both are in `pulse.creates` (venue `jupiter_studio`) and in the live card store: `quote: usdc`, `price_sol: 0`, `price_usd: null`, `market_cap_usd: null`, `last_trade_at: null`, `tx_count: 1`. | MEASURED |
| Create tx `5AM5LcaJ…` (slot 458,959,890): `CreateConfig` + `InitializeVirtualPoolWithSplToken` + locker `Initialize` + `TransferPoolCreator`. Plain SPL Token (no Token-2022, no transfer fee: Axiom's "1% tax" is the curve fee), 6 dec, USDC quote, config `9JjW6W9t…` born in the same tx. | MEASURED |
| Config `sqrt_start_price` = 583,337,268,641,059,956: launch price $0.001 and launch MC $1,000,000, which matches Axiom. | MEASURED (config account, 1,048 bytes, valid shape) |
| Neither mint has a swap. Each has 1 signature. `pulse.trades` 0 rows is correct. | MEASURED |

## Root cause (CODE, prod build `689fc5e17`)

- `crates/st-indexer/src/bin/st-indexerd.rs:13495-13552` (dev line numbers). The DBC create loop seeds the launch price only if the config is already cached. On a miss it enqueues a fetch and stashes the shell (`mc_reconciler.remember_shell`).
- On prod, a config born in the create tx answers `value: null` at finalized commitment about 1 s later. The fetch gave up without a retry (st#3732 gap 1).
- On prod, `mc_reconciler::run_pass` walked `registry.visible_cards()` only. A shell that left the 60-wide non-pump visible slice was never seeded (gap 2).
- After a restart, a restored shell has no stash entry. On prod it reaches the chain resolver only while visible, so it is never resolved (gap 3). Prod pass logs show `no_shell=0` on every pass in 13 h (MEASURED).
- On dev, st#3732 closes all three. `crates/st-indexer-core/src/dbc_curve_params.rs` retries a not-found read. `crates/st-indexer/src/mc_reconciler.rs:331-380` (`pass`) walks the whole stash. `:392-428` (`sweep_restored`) sweeps every untraded DBC shell in the registry, newest first. A 15 s stash pass and a 20 s drain pass do the rest. Its doc comment already names `FBCMgWRy..`, `FAeRQAEC..` and `2xu3XeU1..` (local-mt-05).

Ruled out: an unknown instruction or discriminator, the USDC quote filter, Token-2022 or transfer fees, a config allow-list, log truncation, and the ingest filter. The create was parsed and written. CODE + MEASURED.

## Impact (MEASURED, prod, 2026-10-22 ~07:50Z, pod up 13 h)

| Venue | 7-day creates | Never traded | Price 0 now |
|---|---:|---:|---:|
| meteora_dbc | 18,834 | 930 | 162 |
| bags | 795 | 136 | 48 |
| jupiter_studio | 169 | 71 | 10 |
| moonshot | 182 | 0 | 0 |
| **Total** | **19,980** | **1,137** | **220** |

- Of the 220: 215 were created before the pod started (restored, gap 3) and 5 after it (gap 2; their configs are shared SOL configs, not same-tx).
- Price-0 cards by quote: sol 147, stock 49, usdc 12, other 11, usd1 1. Exotic quotes are not the blocker: 108/119 "other" and 123/172 "stock" untraded shells are priced.
- Method: CH `pulse.creates FINAL` (7 d, DBC-family venues) LEFT JOIN `pulse.mint_daily` (trades), EXPLAIN ESTIMATE 5.3 M + 15.8 M rows. Then `/pulse/token/{mint}` for all 1,137 mints. Raw files are in `/tmp/claude-1000/-home-anand-TrenchersAI/fb470376-2982-4629-9d7e-a950d2ba2252/scratchpad/tre7464-rooms/data/`.
- Every restart recreates the class until st#3732 is live. INFERRED.

## Fix

No new production code (CODE: st#3732 already covers the class). PR #3814 adds:

| File | What |
|---|---|
| `crates/st-indexer-parsers/src/parsers/fixtures/meteora_dbc_usdc_shell_create_2xu3.json` | the real `getTransaction` result |
| `crates/st-indexer-parsers/src/parsers/fixtures/meteora_dbc_usdc_shell_config_9JjW.json` | the real `getAccountInfo` answer for config 9JjW |
| `meteora_dbc.rs` test `should_parse_a_same_tx_config_usdc_create_into_a_seedable_shell` | the decode the restored-shell walk runs: mint, pool, creator, same-tx config, USDC, 6 dec. Also checks the seeded USD price is $0.001 (MC $1M) at SOL $80 / $104.3 / $250, so USD is the curve's USDC price and does not move with the SOL rate |
| `mc_reconciler.rs` test `should_heal_the_reported_usdc_shell_from_its_real_create_and_config` | the production `RpcShellResolver` and `DbcCurveParams` fetch run against a wiremock keyed on the real mint, signature and config. A card below the visible window goes from $0 to $0.001 / $1M, `last_trade_at` stays None |
| `docs/architecture/st-indexerd.md` §6.6e | the finding and the impact numbers |

Trades and tape: there are no trades to cover. Once a swap lands, the live DBC swap path prices it (existing behaviour). The "Add" row Axiom shows, and the initial candle, are TRE-7454.

Not changed, noted: a USDC DBC card stores `price_sol` and derives `price_usd` as `price_sol × the live SOL/USD`. Between the seed and the first trade, the recompute sweep can therefore move the USD figure with SOL. This is the existing DBC design for all USD-quoted curves (`quote-denomination-proof.md`). Changing it is a design decision, not part of this bug. INFERRED / UNKNOWN size.

## Greptile and CI

- Local pre-push Greptile: round 1 scored 4/5 with one P2 ("Wrong requests still pass": the mocks matched on method name only). Fixed in `68cc4f978` by keying each mock on its mint, signature or config. Round 2 scored 5/5 with no findings.
- Hosted Greptile and CI on #3814: see the status section below.

## Proposed follow-ups (not done, not authorized)

1. **Deploy**: promote `dev` (with st#3732 and #3814) to `main`. After deploy, the first full pass runs about 20 min after start (the first tick is skipped). The drain then seeds about 215 restored shells at 8 per 20 s, in about 10 min. Check that the `mc_reconcile` pass logs show `no_shell>0` and then `seeded>0`, and that `/pulse/token/2xu3XeU1…` and `/pulse/token/FBCMgWRy…` read `market_cap_usd ≈ 1000000`.
2. **Backfill: none needed.** The seed is in RAM, and the sweep heals restored shells on every boot. ESTIMATE of chain cost at deploy: about 215 mints × about 3 Helius calls = about 650 calls, once.
3. Edge, INFERRED: a chain walk that fails transiently (429 or timeout) is marked `attempted` and is not retried until the next restart. The size is unknown until st#3732 is live. Measure it from the `DBC shell config resolution failed` warn count after deploy.
4. UX, INFERRED: pasting an Axiom pool URL into Trenchers gives `unknown mint`. A pool-to-mint lookup on search would make that work (FE / search). This was not the cause of this report.
