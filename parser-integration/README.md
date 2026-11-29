# Parser integration: launchpads Axiom has and we don't

Written 2026-11-20. This lists the protocols in Axiom's Pulse "Protocols" filter
that our indexer does not support, and whether each one can be built from public
information.

The baseline is `solana-terminal` `origin/main`, `crates/st-indexer-core/src/venue.rs`
(`Venue` and `Dex` enums).

Before writing any parser, read [new-parser-checklist.md](new-parser-checklist.md).
It collects the edge cases we hit on earlier parsers.

Raw research notes, with all transaction signatures and sources, are in
[research/](research/). Candle's IDL is in [idl/](idl/).

All on-chain checks used the public RPC (`api.mainnet-beta.solana.com`), not Helius.

---

## 1. What Axiom lists and we already support

There are 29 of these. pump.fun is counted twice: "Pump" (the bonding curve) and
"Pump AMM" (PumpSwap).

- Pump and Pump AMM.
- Bonk, Bonkers and Stonkfun.
- Bags, Believe, Jupiter Studio and Moonshot.
- Moonit.
- Send.fun and Send.fun AMM. Send.fun AMM maps to our `SendDexNative`.
- Sugar, Surge and Soar.
- Printr, Daos.fun, Heaven and Boop.
- LaunchLab.
- Dynamic BC. This maps to our `MeteoraDbc`.
- Raydium CPMM and Raydium CLMM.
- Meteora AMM V1, Meteora AMM V2 and Meteora DLMM.
- Orca.

We also have Trench, which Axiom does not list.

Two are only partly covered:

- **Raydium V4.** It exists as a graduation `Dex`. Its live swaps are not read by
  the live indexer: `parsers/raydium_amm.rs` is used only by gap_heal,
  chain_catchup and trade_backfill. Tokens born directly on V4 are not picked up.
- **Mayhem.** This is a pump.fun mode with 2B supply. We handle it as a flag, and
  it has no venue of its own. The lifecycle audit found that its market cap reads
  at half the real value.

## 2. The missing 11

| # | Protocol | Verdict | Kind | Activity |
|---|---|---|---|---|
| 1 | Float | READY, no parser needed | Raydium LaunchLab brand | High |
| 2 | PancakeSwap CLMM | READY, add a program ID | Raydium CLMM fork | High, mostly arbitrage bots |
| 3 | rise.rich v2 | READY | Standalone Anchor program | Alive |
| 4 | Rise Rich v1 | READY | Standalone Anchor program | Trades every few minutes; creates are rare |
| 5 | Candle | READY | Standalone Anchor program | Low, about 3 to 4 tx per day |
| 6 | Pangea | MOSTLY READY | Launcher with DAMM v2 pools | Low |
| 7 | MetaDAO | READY, but it is a fundraise and has no curve | Standalone Anchor program | Alive |
| 8 | Vertigo | READY for trades | Standalone AMM | Trades in bursts; no launches since July |
| 9 | Wavebreak (Orca) | PARTIAL | Standalone program | Very low, about 5 tx per day |
| 10 | pve.win | BLOCKED | Unknown | Unknown |
| 11 | Hostile | BLOCKED | Unknown | Unknown |
| + | Raydium V4 native launches | READY, but bigger than it looks | Non-Anchor AMM | High |

**Totals:** 9 of the 11 can be built today. 2 are blocked. Raydium V4 native is
extra work on top of the 11.

---

## 3. Per protocol

### 3.1 Float (floatlaunch.xyz): READY, no new parser

- **What it is:** a brand on Raydium LaunchLab (`LanMV9sAd7wArD4vJFi2qDdfnVhFxYSUg6eADduJ3uj`).
  Coins are paired with tokenized stocks.
- **How to identify it:** the platform config is `2TDPJJPV6nvTEqXABxrqno6Uzpipxxvh1zjLN3SMYn69`.
  We decoded it on chain: it holds the name "Float" and the web address
  floatlaunch.xyz. Match `PoolState.platform_config`, which sits at offset 165.
- **Float's own program:** `3KguFi7YYzLgttG46fRism16CfcuNCkDh6U7td9JTqxX`. It
  only handles fee claims, holder payouts and buybacks, so we can ignore it.
- **Graduation:** to Raydium CPMM, with a Burn & Earn lock.
- **Work:** add Float to the LaunchLab brand registry, then add a `Venue::Float`
  wire label.
- **Caveat:** quote mints can be Token-2022 stock tokens. Those pools land in
  `trades_unpriced`, the same as StonkFun today. Only SOL, USDC and USD1 pools
  will show a price.
- **Evidence tx:** `VDHYBDe6G2k9RtGSo1WTckfVgc6Kyig7Kr9wf3gR1bbrGdifFX8xzHMeB2TnhPHh8kZNnjGkBDwv3Wgkdr552NY`

### 3.2 PancakeSwap CLMM (Solana): READY, small change

- **Program:** `HpNfyc2Saw7RKkQd8nEL4khUcuPhQ7WwY1B2qjx8jxFq`, executable and
  upgradeable. The ID comes from the hummingbot/gateway `pancakeswap-sol` README.
  PancakeSwap's own docs do not list it.
- **IDL:** the same as Raydium CLMM. A copy is at hummingbot/gateway
  `src/connectors/pancakeswap-sol/idl/clmm.json`.
- **Events:** emitted as `Program data:` logs. The SwapEvent discriminator is
  `40c6cde8260871e2` and the PoolCreatedEvent discriminator is `195e4b2f7063353f`.
  Swaps usually happen as nested calls at depth 2 inside arbitrage transactions.
- **Work:** run the Raydium CLMM parser for this second program ID. Give it its
  own venue label and its own event-index band.
- **Not checked:** whether any tokens are actually born on it.
- **Evidence tx:** `nCnynzvJVJdZ5pq3Nhv8dpz6W4Msz9gjYAzxdfnUwzGX4Xir518GyzBUZZ9hw5mG4a2PP4cEz17a4hqLpQLQypN`

### 3.3 rise.rich v2 ("Rise Pro"): READY

- **Program:** `RiseP9yY3UnMxd1df7mgGJiR39frg9QGsr1ro3zxrDq`.
- **Docs and IDL:**
  - IDL and indexing guide: https://github.com/riserich/rise-docs, files
    `idl/rise_pro.json` and `INDEXING_PRO.md`. The guide lists every event
    discriminator.
  - SDK: `@riserich/sdk`.
- **Events:** emitted with `emit_cpi`. The tag is `e445a52e51cb9a1d`.
  - `BuyEvent`: `67f4521f2cf57777`.
  - `SellEvent`: `3e2f370aa503dc2a`.
  - `MarketInitializedEvent`: `46ad60ca648f2d19`. It carries name, symbol, uri,
    mints and fees.
- **Model:**
  - Curves are hinged exponentials, backed by a floor and an exit book.
  - There is lending, leverage and holder reflection.
  - **There is no graduation.**
- **Quote:** USDC (6 decimals) or SOL (9 decimals). Token decimals equal the
  collateral decimals. The mint is always Token-2022.
- **Evidence txs:**
  - Create: `2QNNzWT5K5pGcnQWQ57kvHz9yeStnZp7hwmtwMziVSYTKgDv6FAC5mAJ188mDCsQgg5MBPMJfiB3vBqhtbFo7dZm`
  - Buy: `235cM1TqVYdwANK2ZBA7Yc2aorxbrJTWRhVHgfhn9SAwt5LKY5GQGJEsWGQLRkhGf4cTLqdDv6e3Z3dpUQHraNMQ`
  - Sell: `2xhiau9VSuACLbGzeFqBmfjCF8EtrsBB7ym3qjX8CCsFgDR7kinVbx4uyYNzLrZ7UYfshs4PMZGQVN4aHsaiLpSP`

### 3.4 Rise Rich v1: READY

- **Programs:** Rise v1 is `RiseZSHaLdj7pfn1tisUoSdG2i3QcVz9sQKuaRG9rar`. It
  calls the Mayflower curve program, `AVMmmRzwc2kETQNhPiFVnyu62HrgsQXTD6D7SnSfEz7v`.
- **Docs and IDL:** in the same repo, `idl/idl.json` plus `INDEXING.md`.
  INDEXING.md says events come from `Program data:` logs. That paragraph is
  stale: live transactions use emit_cpi.
- **Events:**
  - `BuyWithExactCashInEvent` and `SellWithExactTokenInEvent`.
  - `LeverageBuy` and `LeverageSell` events.
- **No create event.** Decode the `initMarket` instruction instead, which carries
  name, symbol and uri. Mints end in "rise".
- **Model:** an elastic-supply floor curve. Buys mint tokens and sells burn them.
  There is no graduation.
- **Quote:** SOL or USDC, set per market by `mintMain`.
- **Evidence txs:**
  - Buy: `3tZS8iVH6n95zQ6MDP2YxZMgjWZxEqYA6cZLqngeNK2zhmxotnCahUwWYciH2S37kQs4Sv42K8F6r6tEiK9heLnL9n`
  - Sell: `6bhpFViQhYR7Ayyn6kv6n6dTs15ZHn5mGfcQSpjc4kL9RavMpGfHjiLXtoNGfrTtCjzn6w7YXyv7ULfvn4kouKb`
- **Still needed:** we found no v1 create transaction. Get one before writing
  fixtures.

### 3.5 Candle (candle.tv): READY

- **Program:** `6wXTwJwdtA5RhNu6VyYnBzrV51TbsMpTbo5kZv2zdssG` (`gated_bonding_curve`),
  upgradeable. Last upgraded 2026-11-05.
- **Docs:** written for indexers, and they name Axiom, GMGN and Fomo:
  https://docs.candle.tv/ecosystem-integrations/solana-market-identification.md
- **How to identify it:** every launch transaction carries the read-only signer
  `CNDLVYCkAw5agDbwpSDKiagdyqBdbSgxP4kmysbt24Y2`.
- **IDL:**
  - On chain: `J3jFy9rBfH7YTQJabNrUAFb6Nj9pgf1godrUWkF2GkGY`.
  - Hosted: https://docs.candle.tv/idl/gated_bonding_curve.json
  - Local copy: [idl/candle_gated_bonding_curve.json](idl/candle_gated_bonding_curve.json).
- **Discriminators:**

  | Name | Kind | Bytes |
  |---|---|---|
  | `initialize_pool` | instruction | [95,180,10,172,84,174,232,40] |
  | `buy` | instruction | [58,30,190,32,188,101,164,184] |
  | `sell` | instruction | [19,60,200,100,34,177,72,204] |
  | `SwapExecuted` | event | [150,166,26,225,28,89,38,79] |
  | `PoolInitialized` | event | [100,118,173,87,12,198,254,229] |
  | `PoolMigrated` | event | [250,204,24,195,37,253,152,6] |

- **Events:** emitted with `emit_cpi`, the same shape as our Sugar parser.
  `SwapExecuted` carries the pool, user, amounts, fee, reserves and migration
  threshold.
- **Name, symbol and uri:** come from the Metaplex metadata in the create
  transaction.
- **Curve:** two-segment concentrated liquidity, in Q64 sqrt price. Tokens are
  SPL Token.
- **Quote:** SOL, USDC or CNDL (`9dXSV8VWuYvGfTzqvkBeoFwH9ihVTybDuWo5VaJPCNDL`).
  CNDL-quoted pools will be quarantined.
- **Graduation happens in two steps:**
  1. The buy that crosses the threshold emits `PoolMigrated`.
  2. Candle's service then calls `withdraw_for_migration` and creates a Meteora
     DAMM v2 pool.

  That DAMM v2 pool must be linked to the token. It must not be adopted as a new
  `meteora_damm_v2_native` token.
- **Evidence txs:**
  - Create: `3b8qrSBDhpvwZhZk6iZiyp3yFhEVkXfMYxufeCWS8Ci46t6wWHvpif9YTd24qaN7GH6u7wAqXbjMwZCqBVTpJ5fA`
  - Buy: `K4NNuTjeu1iWPPR4phbYpg8BmVfSHTFoKzmSenodQssdVR2WDhnQ2S2u88r1goz1CPQKRbQgqA29Wd6hA93HLC3`

### 3.6 Pangea (pangea.trade): MOSTLY READY

- **What it is:** a cross-chain launchpad using LayerZero OFT and Hyperlane. It
  has **no bonding curve**. Each Solana coin gets a Meteora DAMM v2 pool with
  permanently locked LP, so trades are plain DAMM v2 swaps, which we already
  price.
- **Programs:**
  - Launcher: `EnLq33Zqv6j15km7zxBXgwn8w6TiUxKQSeRosBFK8qZP`.
  - Bridge v4b (current): `8K7DTNE4bqPwZiueTPn8wD3NULAt3PxCMPA9nkFc2LK3`.
  - Bridge v4a (coins before 2026-11-12): `Eeb1VmcMeYEfjaDsnbqdnVK4NKvwTafm2EKfx3hJVF6N`.
- **IDL:**
  - https://www.pangea.trade/idl/pangea-launcher-v4.json
  - https://www.pangea.trade/idl/pangea-bridge-v4-v4b.json
- **Events:** emitted as `Program data:` logs. Names include `LaunchedV4`,
  `OpenedV4` and `CoinInitialized`.
- **Quote:** USDC by default. The coin mint is Token-2022.
- **Work:** a small parser for the launch and create events, plus a rule so the
  Pangea label wins over `meteora_damm_v2_native` adoption.
- **Not confirmed:** that Axiom's "Pangea" label means this Solana launcher.
- **Evidence tx:** `5ZsqQasBBRrjV2CVujtKKbfsGakok5HmbSMxjvs8qBVGTQgRsj1apWgVqzMDz9M1XLz8fvdAGTitkk6gBEJpyCc2`

### 3.7 MetaDAO launchpad: READY, but it is a fundraise and has no curve

- **What it is:** a fixed-price USDC raise. The steps are:
  1. initialize_launch
  2. start_launch
  3. fund
  4. complete or settle
  5. claim or refund

  After settlement it creates a futarchy DAO and Meteora DAMM v2 liquidity.
- **Program:** v0.7 is `moontUzsdepotRGe5xsfip7vLPTJnVuafqdUWexVnPM` and is
  active. v0.8 is `moonDJUoHteKkGATejA5bdJVwJ6V6Dg74gyqyJTx73n`, which has shown
  only failed transactions.
- **Source:** https://github.com/metaDAOproject/programs, branch `develop`,
  `programs/v0X_launchpad`. TypeScript IDL types are under
  `sdk/src/launchpad/v0.7/types/`.
- **Events:** emitted with `emit_cpi`. Names are LaunchInitialized, Started,
  Funded, Settled or Completed, Refunded and Claim. We did not extract the
  discriminators; they derive from these names.
- **Work:** a raise data model, because the program has no trade events. The
  trading after launch is DAMM v2, and it needs the same labelling rule as Pangea.
- **Evidence tx:** `3EK8w8Y1Mt7zvNVmkMtpe6LaxHao4bW7A8s4azoZqWh5iK86kamTBPVLPqxAcjDNGwEJuT3LFM6RRzg7wmo27S4V`

### 3.8 Vertigo (vertigo.so): READY for trades, launch side dormant

- **Programs:**
  - AMM: `vrTGoBuy5rYSxAfV3jaRJWHH6nN9WK4NRExGxsk1bCJ`.
  - SPL token factory: `FactRtzKDU69a88rVZbnTofJFSVSDtzEHQG36NigvJjS`.
  - Token-2022 factory: `FAcTgvrF2jAiPnWEZGLCV3PTQJrypa8GXLFowBv8T4Vs`.
- **IDL:** in the npm package `@vertigo-amm/vertigo-sdk@2.0.6`. The GitHub repo
  is private.
- **Events:** emitted as `Program data:` logs.
  - `BuyEvent`: [103,244,82,31,44,245,119,119].
  - `SellEvent`: [62,47,55,10,165,3,220,42].
  - `PoolCreated`: [202,44,41,88,104,220,157,82].
- **Name, symbol and uri:** not in the events; they come from the factories.
- **Graduation:** none. The pool is the final market.
- **Activity:** the factory programs have shown only failed transactions since
  July. Low priority.
- **Not confirmed:** that Axiom's "Vertigo" label is this program.

### 3.9 Wavebreak (Orca): PARTIAL

- **Program:** `waveQX2yP3H1pVU8djGvEHmYg8uamQ84AuyGtpsrXTF`. The ID comes from
  the npm SDK `@orca-so/wavebreak`.
- **Source:** the source repo is private. The SDK and
  `orca-so/wavebreak-sdk-examples` are public, and there is a crate called
  `orca_wavebreak`.
- **Events:** emitted as `Program data:` logs with a **1-byte enum tag**, not
  8-byte Anchor discriminators. The tag order is:

  | Tag | Event |
  |---|---|
  | 0 | Created |
  | 1 | Bought |
  | 2 | Sold |
  | 3 | Refunded |
  | 4 | Graduated |
  | 5 | Closed |

  Only tag 2 has been verified on a real transaction.
- **Curve:** a cubic Bézier curve split into bins. Buys need CAPTCHA permission.
- **Graduation:** to Orca Whirlpool.
- **Gaps:** confirm the other tags against the SDK codec. The volume is tiny.
- **Evidence tx (sell):** `2q4T1VgzhrtvMjxJ7oorfJH65sxAA2tBE83CvFzvgaHFrea8CevupU89PtLTNmpyX8v4ro5StpSf9UQKCdyrcuMh`

### 3.10 pve.win: BLOCKED

- **What we found:** no program ID, IDL or docs. The site sits behind
  Cloudflare and looks pre-launch, with a waitlist. Solana Tracker does list a
  "pve.win" tag.
- **To unblock:** take one token Axiom tags "pve.win" and read its create
  transaction. If it runs on pump.fun, DBC or LaunchLab, it only needs a config
  entry.

### 3.11 Hostile: BLOCKED

- **What we found:** the only candidate is hostile.xyz, which pairs memecoins
  with microcap stocks through Sunrise or Backpack. Nothing about it is public.
- **To unblock:** use the same method as pve.win, starting from one
  Axiom-tagged token.

### 3.12 Raydium V4 native launches (extra item): READY, but bigger than it looks

- **Program:** `675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8`. It is not an
  Anchor program. Source: https://github.com/raydium-io/raydium-amm.
- **Instruction tags:**

  | Tag | Instruction |
  |---|---|
  | 1 | Initialize2 |
  | 9 | SwapBaseIn |
  | 11 | SwapBaseOut |
  | 16 | SwapBaseInV2 |
  | 17 | SwapBaseOutV2 |

- **Logs:** written as `ray_log: <base64>` in bincode. The first byte is the log
  type:

  | Byte | Log type |
  |---|---|
  | 0 | Init |
  | 3 | SwapBaseIn |
  | 4 | SwapBaseOut |

- **Tokens and quotes:** SPL Token only. Quote is WSOL, USDC or USDT.
- **Why it is bigger:** the trenchers-context notes say V4 has **no live parser
  path at all**. The repair lanes also write `token_decimals: 0`, which is
  checklist item 5. Wire the live path first, then add native-launch adoption,
  using the same rule as Orca and CLMM.
- **Not verified:** what the swap `direction` field means. Check it against the
  inner transfers.

---

## 4. Suggested order

1. **Float and PancakeSwap CLMM.** These are config or program-ID additions.
2. **rise.rich v2, then Candle.** Their IDLs are public and both are alive.
3. **Pangea and Rise Rich v1.**
4. **Raydium V4 live path and native launches.**
5. **MetaDAO.** It needs the raise model.
6. **Wavebreak and Vertigo.** Both are low volume.
7. **pve.win and Hostile.** Unblock them by finding an Axiom-tagged token for
   each.

**Before starting:** confirm Axiom's meaning of Pangea, Vertigo and Hostile
against one Axiom-tagged token each.

## 5. Parallel session prompts

Each folder holds a self-contained prompt for one Claude session. Start a
session with:

> Read `~/TrenchersAI/architect/parser-integration/<name>/<name>.md` and do it.

| Folder | Band | First step |
|---|---|---|
| `float/` | none, uses `launchlab` | Config entry only |
| `pancakeswap-clmm/` | 31_000 | Measure native launches |
| `rise-rich-v2/` | 32_000 | Full parser |
| `rise-rich-v1/` | 33_000 | Find a create tx first |
| `candle/` | 34_000 | Full parser plus graduation link |
| `pangea/` | 35_000 | Confirm the Axiom label; design the DAMM v2 attribution rule |
| `metadao/` | 36_000 | Design and get approval before coding |
| `vertigo/` | 37_000 | Confirm it is worth building |
| `wavebreak/` | 38_000 | Verify the 1-byte event tags |

Every session sets `EVENT_INDEX_BANDS_END = 39_000`.

Pangea and MetaDAO both touch the DAMM v2 adoption rule, so they must agree
on one rule. Rise v1 and Rise v2 should share helpers.
