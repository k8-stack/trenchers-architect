# Pangea recon (2026-11-20)

Status: Axiom label CONFIRMED by Anand 2026-11-20 (MEOWRIO `4JGfEs…` shows "Open on Pangea"). Rule approved and unified with MetaDAO (section 3). Build in progress on `feat/parser-pangea` (st) and `feat/protocol-pangea` (fe).
All chain reads via public RPC `api.mainnet-beta.solana.com`.

## 1. Verified on chain

| Fact | Result |
|---|---|
| Launcher `EnLq33Zq…8qZP` | executable, BPFLoaderUpgradeable, programdata `7RBVRc61Bc2bv6EaWKHCDyNazyZFMS1JpCNqLcrR8XSk` |
| Bridge v4b `8K7DTNE4…2LK3` | executable, upgradeable, programdata `CggsCerLQxJVSjFzxcRXUaKAZeACwvdH8DbeGtCe9yCA` |
| Bridge v4a `Eeb1VmcM…VF6N` | executable, upgradeable, programdata `8hV2y4fDT9dT1C1c7LLpUKvmPwD4xNxtccgNZikqhq4w` |
| IDL launcher v4 | 75,279 B, sha256 prefix `c1aa701f05476527`, `address` matches program |
| IDL bridge v4b | 164,350 B, sha256 prefix `839ebe10d1eb1071`, `address` matches |
| IDL bridge v4a | 164,279 B, sha256 prefix `44040aaeddacb975` |
| Emission | `Program data:` logs, Anchor `sha256("event:<Name>")[..8]`. No emit_cpi. |
| IDL layouts vs real bytes | `ChainOpened` 113/113 B, `CoinInitialized` 197/197 B, `OpenedV4` 240/240 B: every byte consumed, values sane |

### Discriminators used
- ix `open_v4` `6f439b6180557574`, `open_v4_staged` `5fc39e244b149069`, `launch` `99f15de116454a3d`, `launch_with_buys` `67259a915da6f7f5`, `claim_fees` `52fbe99c0c34b8ca`
- bridge ix `open_coin` `5ea6662f46845b32`, `bind_pool` `2afdb7f63a6a5cf3`
- ev `OpenedV4` `ce556312f2b2bf00` (launcher), `LaunchedV4` `3e99f7798768ace0` (launcher), `CoinInitialized` `461d88a624e722a4` (bridge), `ChainOpened` `7f4761011f276210` (bridge)

### Evidence tx `5ZsqQasB…yCA2` (slot 471410944, 2026-11-19 16:57:54 UTC, ok)
One top-level ix: launcher `OpenV4`. Inside it, in order:
1. bridge `OpenCoin` (depth 2): creates the Token-2022 mint (MetadataPointer + TokenMetadata), mints full supply. Emits ChainOpened, CreatorChanged, CoinInitialized (pool/quote still zero here).
2. DAMM v2 `InitializeCustomizablePool` (depth 2, CPI from launcher).
3. DAMM v2 `PermanentLockPosition`.
4. bridge `BindPool`, then launcher emits `OpenedV4`.

Decoded `OpenedV4`: mint `4JGfEsrUAAFapyX1jnTgQ7XVLM7KQtnuy74PydeFv6ea`, pool `J6WTPK5t66y7rvqdsYwYyoJmCgkYMtAyLWFFPEWAYvrY`, opener `Hcwx3cpe…pqMz`, supply `1e18` raw (1B at 9 decimals), own_bought 0.

**Quote is NOT USDC here:** the pool quote is `Xsf9mBktVB9BSU5kf4nHxPq5hCBJ2j2ui3ecFGxPRGc` = GMEx (xStock, Token-2022, 8 dec). That pair goes to `trades_unpriced` unless the quote book prices it.

Prod check: `pulse.creates` has **no row** for `4JGfEs…` at all, so today this token is not even adopted as `meteora_damm_v2_native` (exotic-quote gate, presumably). Pangea tokens are partly missing, not only mislabelled.

### Activity
Last 1000 launcher signatures span 2026-11-15 01:29 → 2026-11-19 20:18 UTC (~200/day), 41 failed. Per-instruction breakdown: scan running, filled in below.

## 2. Is it a brand on an existing rail?
No new trade parser is needed (trades are DAMM v2, already parsed), but it is not config-only either: DAMM v2 has no "config key" brand registry like DBC/LaunchLab. The brand signal is the **invoking program** of the pool init. So: small create parser + attribution rule.

## 3. DAMM v2 attribution rule (APPROVED, unified with metadao/recon.md section 4)

Owner: this session (Pangea) lands the shared change. MetaDAO and Candle add one row each.

- **Secondary check, any swap (rows only for verified-constant creators; MetaDAO has none, per metadao/recon.md §7):** `damm_pool_origin` reads `Pool.creator` (byte 648) and looks it up in `st_indexer_core::damm_v2_launchers::DAMM_CREATOR_AUTHORITIES`. A hit gives `PoolOrigin::Launchpad(venue)`.
  - Pangea row: `FRsqKos8whrdQqq3KZ7LGZVnhdb3rDaTu6xxeT8n82D1`. Read on **213/213** Pangea pools, listed from the launcher's `LaunchRecord` accounts. It is a PDA: no account, never a tx signer.
  - MetaDAO adds `w35v9Ras…`. Candle adds `LL1w3WikdTWX7M11uAW269D6QB99H3pC8LXPgVKHRe1`.
- **PRIMARY check, at the create (the birth tx names the brand):** `DAMM_V2_LAUNCHER_PROGRAMS`. The birth tx must carry the launcher's own-frame launch event (Pangea `OpenedV4`), and that event must name the same `(mint, pool)` as the `EvtInitializePool`.
- **Precedence:** launchpad > dbc_family > native, upgrade-only.
  - A native card is relabelled; a DBC or other card is never touched. The age is kept.
  - Only the launchpad pool prices the card. Every other pool (any quote) is a side pool: refused, counted, `also_on`.
  - The launch pool is remembered per mint (`damm_pool_origin::LAUNCH_POOLS`).
- **Any quote:** a launchpad pool adopts with USDC (and books any priced quote). Stock or exotic quotes still get the card, with no price.
- **pulse.creates:** a launchpad row is read first (`create_anchor_sql`).
- **Unknown or unanswered origin:** HOLD, unchanged.

Open risk: whether cp-amm requires `creator` to SIGN the pool init is **unverified**.
- If it does not, anyone can create a pool naming Pangea's PDA and get their own token labelled `pangea` through the swap path.
- It can only mislabel the spoofer's own token, never move another card's price.
- Mitigation if needed: confirm swap-path adoptions against the launcher's `LaunchRecord` (gPA memcmp on mint at offset 40).

## 3b. Answers to the Axiom-page questions (2026-11-20)

- **Stock-quoted launches:** all 213 `LaunchRecord`s decoded:

  | Quote | Launches |
  |---|---|
  | WSOL | 157 |
  | USDC | 34 |
  | GMEx (`Xsf9mB…`, xStock, 8 dec) | 10 |
  | ANTHROPIC (`Pren1F…`, 9 dec) | 8 |
  | TTWO (`TTWofw…`) | 2 |
  | OPNW (`oPNWKY…`) | 1 |
  | AMZNx (`Xs3eBt…`) | 1 |

  - That is **22 exotic (10%)**.
  - Prod today: 158 are carded `meteora_damm_v2_native` and **55 have no card at all**, because native adoption is WSOL-only.
  - This PR cards all of them as `pangea`. USDC prices through the oracle. The 22 exotics get a card with no price.
  - To price them, the quote book needs a USD price for each stock token: its own deepest USDC/SOL pool (the multi-hop `quote_leg` graph already does this for books it has seen), or the DAS/xStocks price lane.
  - Not built here.
- **Supply 3B (Axiom) vs 1B (us):** chain says **1B**.
  - Live `getTokenSupply` for MEOWRIO = 1e18 raw (9 dec) = 1,000,000,000.
  - Its `LaunchRecord.total_supply`, documented as "the coin's supply on ALL chains", = 1e18 = **1B as well**.
  - So 3B is not the cross-chain total the program records. Axiom's MC $1.8K ÷ price $0.0000006 = 3B, so Axiom uses 3B as the denominator.
  - Best guess: Axiom sums a 1B figure per chain over the coin's EVM deployments (`CoinInitialized.chains` lists 6 chain ids). Unverified.
  - Our MC (live mint supply, 1B) matches the chain. Axiom's reads 3x high.
- **"B.Curve 4.59%":** not a curve state.
  - MEOWRIO's pool (`J6WTPK5t…`) has never traded: sqrt_price == init == sqrt_min, sqrt_max = the cp-amm maximum (full range).
  - So range progress is 0.000% and coin sold is 0%, nothing near 4.59%.
  - Axiom's figure does not come from the locked DAMM v2 range. It is likely a generic heuristic (quote reserve against a nominal graduation threshold).
  - **We should not show it.** The FE suppresses bonding % for `pangea`.
## 4. Other risks
- **Supply:** OFT bridge can mint/burn on Solana; MC must use live mint supply (`supply_enricher`), never the 1e18 constant.
- **Quotes:** USDC → oracle path; xStocks and other exotics → quarantined (`trades_unpriced`).
- **No graduation**: no migrate tx exists by design; no bonding % in the FE.

## 5. Open / not yet verified
- Axiom label: CONFIRMED.
- Fixtures collected: GMEx create (`open_v4`), USDC create (`open_v4_staged_fee`, an instruction NOT in the published IDL, same `OpenedV4`), routed buy, sell, failed swap. Every value matches the vault deltas exactly.
- Whether bridge-v4a era coins (before 2026-11-12) used the same `open_v4` path.
