# Float (floatlaunch.xyz) recon, 2026-11-20

All reads are from the public RPC (`api.mainnet-beta.solana.com`) plus prod ClickHouse through the ops MCP.
Worktree: `~/TrenchersAI/st-wt-parser-float`, branch `feat/parser-float` from `origin/dev` @ `f986f5f7d4`.

## Verdict
Float is a **brand on Raydium LaunchLab**. It needs a config entry and a `Venue::Float` label. It does not need a decoder, a band, fixtures for a new program, or program_watch, because LaunchLab is already parsed and watched.
Float tokens are **already indexed today** under the generic `raydium_launchpad` label. 4 sampled Float mints have 568 rows in `pulse.trades`, all `venue = raydium_launchpad`.

## Facts re-verified
| Fact | Result |
|---|---|
| Config `2TDPJJPV6nvTEqXABxrqno6Uzpipxxvh1zjLN3SMYn69` | Owned by LaunchLab, 944 bytes (PlatformConfig with no curve params). The name is "Float", the web is `https://www.floatlaunch.xyz` and the image is `…/icon.png`. |
| Config admin | `81wf6qE4sJ5Rgn4yGvEcZYCq4N35pibUVmELVDH3wdz4`. `PDA["platform_config", 81wf…]` = `2TDP…`, derived locally. The same key is also the fee wallet (offset 16) and the NFT wallet (offset 48). |
| Evidence the config belongs to Float (the registry's admin-evidence bar) | Float's own program `3KguFi7Y…` (executable, upgradeable) has upgrade authority `2gJuHVeXf8x3VGLfWeDNkrGdReZomtNb635jf3ohSCTU`. Its config account `AgaKFP4S…` (owned by `3Kgu…`, 426 bytes) stores `2TDP…` at **offset 107**, and its first key is the same `2gJu…` authority. Only Float's program authority can write that state, so a copier cannot produce this link alone. The config's name and web are NOT the evidence. |
| Second config | **None found.** A `getProgramAccounts` on LaunchLab with `memcmp(16) = 81wf…` returns only `2TDP…`. A config with a different fee wallet would not show up in this search, so re-check if one appears. |
| Pool match offset | **173, not 165** as float.md says. `dataSize=429, memcmp(173)=2TDP…` → 5,498 pools. Offset 165 → 0 pools. This matches the existing code and docs (venue.rs StonkFun note). Matching on swap/init account[3] is what the parser does. |
| Pool status | 5,437 trading (status 0) and 61 migrated (status 2). |
| Decimals | Base is always 6. Quote decimals are 9 (3,248), 6 (1,228), 8 (949, the xStocks), 12, 4 and 5. |
| Float's own program | It only does fee claims and payouts, as the research says. It is out of scope. |

## Quote mix (5,498 pools, read 2026-11-20)
- WSOL: 3,013 (54.8 %). USDC: 106 (1.9 %). USD1: about 0.7 %. **Priced: 57.4 %.**
- Unpriced (exotic → `trades_unpriced`): 42.6 % across 179 other quote mints. The largest are `Xsc9…qEh` NVDAx (4.7 %), `Xs3o…pH8` (3.6 %), `NVDAV…` (2.3 %) and `TTWo…` (2.1 %). Stock pricing is out of scope, as instructed.

## Not done yet (waiting on the scope decision)
- Graduation link check for a Float CPMM graduate (61 are available).
- The `Venue::Float` diff itself. These places need the new variant, following `StonkFun`:
  - `venue.rs`: the enum, `ALL`, `COUNT`, `metric_slot`, `as_str`, `from_source`, `is_launchlab_family`, `bonding_recomputable_from_reserves`, the curve model arm and `LAUNCHLAB_BRAND_CONFIGS`.
  - `st-common/src/launchpads.rs`: the registry rows.
  - `st-labd/src/feed/reader.rs`: the source list.
  - `trade_leg_bound` and `modelled_fee_bps` (the fee is unknown; we would measure it).
- Existing generic cards are not relabelled. StonkFun needed a boot relabel pass (`stonkfun_backfill`) for this. Without one, the history stays `raydium_launchpad`.

## Real-data parser check (2026-11-20, later the same day)

I ran the real LaunchLab bridge (`parse_launchlab_from_rpc_json_with_quotes`) over 160+ real Float transactions from the public RPC, and checked each result against the transaction's own pre/post token balances.

**Trades: correct.**
- 21 priced trades (WSOL, USDC, USD1). All are `source = float`, base decimals 6, and every token amount equals the vault balance change exactly. One example: a routed sell of 151,983,794,762 raw tokens, where the seller's balance changed by -151,983,794,762.
- 83 exotic-quoted trades were skipped to `trades_unpriced`, as expected.
- No LaunchLab trade went missing in any transaction.
- **Routing:** 101 of 110 trades go through Jupiter. The rest go through GMGN, Bloom or Float's own program, and one is a direct LaunchLab call.

**Lifecycle on one token, `Dys6…rkrv` (WSOL quote):**
- **Create** `5NSdz4tN…` is a version-1 transaction. Float's program `3Kgu…` runs `Launch`, which calls LaunchLab `InitializeV2` and `BuyExactIn` by CPI. The create time matches the block time (2026-11-17 02:34:17).
- **Migrate** `5vLJcVYt…` is `MigrateToCpswap`, then `InitializeWithPermission`, then `LockCpLiquidity` (the Burn & Earn lock). The parser reports `raydium_cpmm` and keeps the `float` label.
- **Failed migrate** `4bbRDnF6…` (Custom 6006) produces no rows.

**Float's own program `3Kgu…` is the CREATE entry point.** It does more than fee claims: every create goes through its `Launch` instruction.

## Bug 1 (FIXED in st#4639): every Float token's creator was Float's PDA
- **Cause:** Float's `Launch` passes LaunchLab a per-coin PDA as `creator`. That PDA has no account and never signs.
- **Effect:** prod `pulse.creates` stores the PDA as the creator. For `Dys6`, that is `AQeq…`, where the real launcher is `CdxPuj…`. This holds for 9 of 9 creates checked.
- **Fix:** `attribute_float_creators` applies the trade path's signer rule to Float creates only. A creator that signed is kept; otherwise the creator becomes the first non-relayer signer, which is the fee payer.
- **Checked against chain:** the fee payer equals the first-buy trader in the same create transaction.
- **Signers in a Float create:** the fee payer, the vanity `…Loat` mint keypair, and sometimes `CGU9MF…`, an unknown co-signer that is not in Float's config.

## Bug 2 (FIXED in st#4639): Float has THREE listed configs, not one
- **Where they are listed:** `AgaK…`, the config account of Float's own program, holds a Vec of length 3 at offset 103. It lists `2TDP…` (5,517 pools), `7paQ…` (609) and `CKpE…` (480).
- **Why the first census missed two:** each config has its own fee wallet, so the fee-wallet search found only `2TDP`.
- **Impact:** 6 of 8 recent Float creates were labelled `raydium_launchpad`.
- **Fix:** `7paQ` and `CKpE` are added on the same evidence as `2TDP`.
- **Candidates left out:**
  - `HWQg…` (53 pools, named "Float") and `FWML…` (6 pools) were used by Float's `Launch`, but neither is in Float's config.
  - They are not added under the registry's evidence rule.
  - That leaves 59 of about 6,665 Float pools (0.9 %) labelled generic.
