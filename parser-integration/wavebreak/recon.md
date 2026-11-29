# Wavebreak (Orca launchpad): recon

Date: 2026-11-20. Chain reads: public RPC `api.mainnet-beta.solana.com` only.
SDK: npm `@orca-so/wavebreak` 2.0.0, tarball sha256
`85f856172ed9ed5f6e2c7e3eec89b972a44cfdadda243d5e9b308703604b2c55`.
Every event and price claim below was checked by running the SDK's own codec
(`getEventDecoder`, `getBondingCurveDecoder`) and wasm math (`tokenPrice`,
`tokenCurrentFdv`, `totalSupply`) on real mainnet bytes.

## Verdict

- Standalone, non-Anchor program. Not a brand on an existing rail.
- **Nearly dormant.** In 7 months there was 1 launch in the last 30 days and
  1 SOL graduation in our window (`FXnk…wave`, 2026-08-25; details under "Graduation").
- Integrated anyway, as assigned. See "Open questions".

## Facts, re-verified

| Fact | Result | How |
|---|---|---|
| Program `waveQX2yP3H1pVU8djGvEHmYg8uamQ84AuyGtpsrXTF` | executable, BPF upgradeable loader | `getAccountInfo` |
| Programdata | `nEuknUvGZK5UVyq3Tf18tcpNtC7dmjPMirrry66SkAs` | read from the program account, not derived |
| Anchor IDL account | **none**: `J6JhXyVBS9XCGYQxnxpReqXXE9deWa8EYc56yqBWwBGw` is absent | derived with web3.js `createWithSeed(base, "anchor:idl")`, then `getAccountInfo` → null |
| Event framing | `Program data:` (sol_log_data), 1-byte Borsh enum tag, all variants fixed size | SDK codec plus real txs |
| Instruction framing | 1-byte Codama discriminator (e.g. `TokenBuyExactIn` = 8, `GraduateWhirlpool` = 32) | SDK plus real tx data |
| Transaction version | recent txs are **v1**: `maxSupportedTransactionVersion: 0` is refused | RPC error -32015; the repo already uses `st_common::tx_version` = 1 |

## Event tags (all 6)

| Tag | Variant | Bytes incl. tag | Verified on chain? | Evidence |
|---|---|---|---|---|
| 0 | BondingCurveCreated | 1361 | **yes**, 4 txs | `5b1ZmNPw…4k7` (CreateLockedlaunch) and 3 more |
| 1 | TokenBought | 185 | **yes**, 74 events | `4UHACA74…1Duk` and others |
| 2 | TokenSold | 185 | **yes**, 40 events | `2q4T1Vgz…cuMh` and others |
| 3 | TokenRefunded | 129 | SDK codec only: no presale refund in sample | SDK encoder output pinned in fixtures |
| 4 | BondingCurveGraduated | 1137 | **yes**, 1 event | `65oA5Ds3…md66D` (`BondingCurveGraduate`, the second step of a graduation) |
| 5 | BondingCurveClosed | 33 | SDK codec only: no close in sample | SDK encoder output pinned in fixtures |

Sample: all 529 successful txs and 6 failed txs from the last 1000 program
signatures, plus the 2025 graduation curve's last 4 (562 txs).
- **Wavebreak's own frame:** 433 `Program data:` lines (305 buys, 114 sells,
  13 creates, 1 graduation). Every one decoded with
  the SDK at exactly its tag's length, all at invoke depth 1.
- **Foreign frames in the same txs:** 15 lines (Whirlpool tags 225, 100 and
  30; PumpSwap 103). The emitter check must keep these out.
- `PermissionRefund` txs (about 30% of successful traffic) emit **no event**.
  They are permission-rent refunds, not `TokenRefund`.

Layout spec (our own write-up, not a copy of the SDK, whose licence is
`CUSTOM`): `solana-terminal/docs/idl/wavebreak/wavebreak_events.json`.

## Trade conventions (exact, from 3 real txs)

- **Buy:** `quote_after − quote_before = amount_in − protocol_fee`, and
  `base_after − base_before = amount_out`. Example on the 0.01 SOL buy:
  9,900,000 = 10,000,000 − 100,000.
- **Sell:** `quote_before − quote_after = amount_out + protocol_fee`. Example:
  350,962 = 347,452 + 3,510.
- So `amount_in` on a buy is gross and `amount_out` on a sell is net.
  - **Decision:** the quote leg is `|quote_after − quote_before|`, the quote
    that crossed the curve, on both sides. This is the pump.fun convention.
  - `fee` = `protocol_fee`.
  - Both balance equations are checked and fail closed: they are the
    curve's own ledger.
- `base_amount` is cumulative base **sold**: it rises on a buy.
- **Price:** `price_before/after` is a Whirlpool-style Q64.64 sqrt price,
  quote-raw per base-raw.
  - SDK `tokenPrice(curve, quote_amount)` reproduces the event value exactly:
    5451435155661980 and 3176101171501214.
  - Inside a bin the executed ratio equals the spot (within 1e-6).
  - SOL per token = `(sqrt/2^64)^2 × 10^base_decimals / 1e9`.

## Supply, decimals, market cap

- **Mints:** SPL Token, 9 decimals. Decimals are also carried in the Created
  event and in every tx's token balances.
- **Supply is elastic.** Buys mint and sells burn. A fresh mint reads supply
  0, and `E8Bgc…` reads 0 today because it was sold back.
- **Standard config:** SDK `totalSupply` = 1e18 raw = **1B tokens**, and
  `tokenCurrentFdv / spot` = 1e18 at every point on the curve.
- **Decision:** market cap is **fully diluted on 1B** (`WavebreakCurve`, like
  pump.fun's constant). Spot checks against the SDK:
  - empty curve: 29.64 SOL FDV;
  - the 23.8 SOL raised in `4UHACA74`: 87.33 SOL;
  - at graduation: 434.35 SOL.
- **Shared-code change (Anand approved 2026-11-20).** The supply enricher
  stamps the mint's circulating supply, which would otherwise win over the
  model's 1B. `registry::fully_diluted_venue` puts Wavebreak on the Mayhem
  path, so 1B wins for MC, ATH and `display_supply`.

## Quotes and graduation target

- **Population:** 1,540 bonding-curve accounts (`getProgramAccounts`, all
  2,048 bytes, all decoded).
  - Quote: SOL 1,531, USDC 7, `7M6UCJXp…` 2 (a 9-dec test token).
- **Recent curves:** since 2026-06, **129 of 129 curves are WSOL** with one
  identical config.
  - start/end price 3097735099580089 / 12157396593351804
  - control points 4076/3725/6969/6768
  - graduation target **85 SOL**, graduation reward 0.1 SOL
  - fees: swap 100 bps, quote 118 bps, base 100 bps
  - every curve needs buy permission (CAPTCHA)
- **Decision:**
  - Only WSOL fills are priced. Every other quote goes to `trades_unpriced`
    as `exotic_quote` on live and writes no `pulse.trades` row in any lane.
  - Bonding % = quote raised / 85 SOL. The 41 old 0.2 SOL test curves would
    read wrong; none has traded in our window.
- **First bin:** sqrt price 3176101171501214. That is what the create-time
  buy fills at and what a new card opens at. It is not the config's
  `start_price` field, which is the Bezier endpoint.

## Graduation: read from the instruction

- **Graduation is two transactions.** Verified on `FXnk99La…wave`, a real
  SOL token, on 2026-08-25:
  1. `GraduateWhirlpool` (`56Dah7yK…AtWY`, 15:03:30) seeds Whirlpool
     `DS2Cfv6H…ng1jy`.
  2. `BondingCurveGraduate` (`65oA5Ds3…md66D`, 15:04:01) finalizes the curve
     and writes the tag-4 event.
  The 2025 test graduation (`3afBFnhi…rbrh`) has the same first step.
- **Step 1's log hits the 10,000-byte cap.** The 8 Whirlpool CPIs fill it, so
  it cannot be read from logs.
- **The `GraduateWhirlpool` instruction cannot be cut.** Data `[32]`, 35
  accounts:
  - `[2]` bonding curve
  - `[3]` quote mint
  - `[8]` base mint
  - `[14]` the Whirlpool (account `[6]` of the pool-init CPI, owned by
    `whirLb…`, 653 bytes)
- **The tag-4 event names no pool.** A method's `destination` is the LP
  authority (account `[1]`). This corrects the research note.
- **Parser:** the graduation is the instruction, the moment the pool exists.
  The later event is validated and counted as understood, so the token is not
  re-graduated 30 s late. `GraduateManual` (33) is never observed and not
  handled.
- **Lanes:** `handle_migration(target "orca", pool)`.
  - The token keeps `wavebreak`.
  - Whirlpool fills are admitted by `migration_target_dex == "orca"`.
  - An unknown mint is shelled under `wavebreak` before the Whirlpool create
    arm runs, so it is never adopted as `orca_native`.

## Activity

- **Last 1000 program signatures:** 2026-04-22 to 2026-11-18, which is about
  210 days, or about 5 per day.
  - 529 succeeded.
  - The failed ones in our sample are bot txs that list the program without
    invoking it (`wjbduZFj…`).
- **Newest launch:** 2026-10-29. Launches by window:

  | Window | Launches |
  |---|---|
  | 2026-06 to 2026-11 | 129 |
  | Last 30 days | 1 |

- **Flatline alert.** The generic floor (50 tx/24h) never arms for this venue,
  so it cannot page nightly, and it also cannot catch the venue dying. Added
  `StIndexerdWavebreakFeedFlatlined` instead:
  - zero tx over 7 days after a week with at least 5;
  - warning, no pager.
  - Gaps of 1.4 days are normal here, so a shorter window would ring on
    ordinary quiet.

## Collision guards (1-byte tag)

A foreign line must pass all three guards to become a card event:

1. **Emitter:** `log_attribution` innermost frame = Wavebreak.
2. **Exact length:** the variant's exact size.
3. **Balance invariants:** trades must satisfy both balance equations.

How the counters are split:
- A well-formed Wavebreak event from another frame is counted in
  `st_indexer_log_event_refused_total{venue="wavebreak"}`. That counter does
  **not** page, because an attacker can trigger it.
- An unknown tag or failed layout from Wavebreak's own frame is counted in
  `st_indexer_wavebreak_events_total{kind="unknown_tag"|"failed_parse"}`,
  which **pages** (`StIndexerdWavebreakDecodeFailure`, `pager: call`).

## Not verified / scoped out

- **Tags 3 and 5 on a real log:** none in 562 txs. Pinned to the SDK encoder.
- **`GraduateManual` (33) and `BondingCurveGraduate` (50):** never observed.
  Not handled.
- **USDC curves:** quarantined, not priced. Seven, all old.
- **CPI-nested (router) trade:** none in the sample (all at depth 1). Covered
  by a synthetic framing test built from a real payload.
- **Axiom's "Wavebreak" label:** not checked against an Axiom token. The FE
  check needs a live token, and there were none in the last 30 days.
- **Live LaserStream check:** the venue does about 5 tx/day, so a 5 to 10
  minute stream will very likely see nothing.
