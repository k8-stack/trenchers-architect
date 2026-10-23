# Phase 2: Decode

**Studied:** 2026-09-25 (in progress)
**Brief:** `02-decode-BRIEF.md`. Scope: from the raw transaction handed to a decoder, to the typed trade / create /
migrate event handed to the registry and writer.
**Code:** `solana-terminal` at **`58625438f`** (prod `st-indexerd`, pod `st-indexerd-6f58dbd6f6-ljsmx`, started
2026-09-22 12:24:44Z; image re-read 2026-09-25). `origin/dev` = `7ed0a7c42` at the time of writing.
All code paths below are under `crates/st-indexer/` unless stated.

Labels: **CONFIRMED** = code and live/chain · **INFERRED** = code only · **UNKNOWN** = could not determine.

---

## 1. Venue map (4.1)

### How decoding is organised

- **Two parser layers.** `src/parsers/*.rs` is what the daemon calls. For LaunchLab, Meteora DBC, DAMM v1/v2, DLMM,
  CPMM and Whirlpool it wraps the pure `parser` crate (`parser/`, "bytes-in, events-out", `Cargo.toml:128-132`).
  pump.fun, PumpSwap, boop, sugar, heaven, moonit, send and trench are hand-written in `src/parsers`.
  The `parser` crate also contains Raydium v4, Raydium CLMM, bonkswap and moonshot parsers that **no live path calls**.
- **One handler, every parser, every transaction.** The stream-A handler in `src/bin/st-indexerd.rs` calls each
  venue parser unconditionally (F-022). Call sites below.
- **pump.fun and PumpSwap trades are decoded from LOGS, not instructions**: `extract_all_trade_events(&meta.log_messages)`
  (`st-indexerd.rs:3519-3522`) and `extract_all_pumpswap_events` (`:3534`) read the Anchor `emit!` "Program data:"
  lines. pump.fun creates and migrates are decoded from instruction bytes and accounts (`:3423`, `:3458`).
- **Subscription.** Stream A's `account_include` = the 15 fixed venue programs of `STREAM_A_VENUES`
  (`src/laser.rs:746-761`), optionally narrowed by `ST_STREAM_A_VENUES` (`laser.rs:821-856`, fail-safe to all), plus
  the CPMM create-pool fee receiver, watched CPMM pools, tracked/bot wallets and quote mints (`laser.rs:910-928`).
  `ST_STREAM_A_VENUES` is not in the deployment env; it could be in `trenchers-secrets` (key names unreadable), so the
  live value is UNKNOWN. Every one of the 15 has delivered at least once in 30 days, so none is narrowed out in practice.

### Table

Delivered = `sum by (venue) (increase(st_stream_a_venue_tx_total{namespace="trenchers"}[24h]))` (overlapping: a router
tx counts once per venue it touches). Stored = `SELECT venue, ix_name, count() FROM pulse.trades WHERE block_time >=
now() - INTERVAL 24 HOUR GROUP BY venue, ix_name`. Both taken 2026-09-25 ~08:42Z. Coverage = is the venue in the
"touched but decoded nothing" monitor (`src/coverage.rs:53-72`).

| Program | Venue | Decoder (`st-indexerd.rs` call → parser) | Decodes | Subscribed | Delivered 24h | Stored 24h (`venue` · `ix_name`) | Coverage monitor | Label |
|---|---|---|---|---|---|---|---|---|
| `6EF8rrec…F6P` | pump.fun | `:3423` `parse_pump_fun_create`, `:3458` `parse_pump_fun_migrate` (ix); `:3519` `extract_all_trade_events` (logs); `:3412` collect | create, migrate, buy/sell, fee collect | yes | 5,091,445 | 3,208,071 (`pump.fun` · buy 1,717,085 / sell 1,490,986) | yes | CONFIRMED |
| `pAMMBay6…XEA` | PumpSwap | `:3295` `pool_pair_from_accounts` (orientation), `:3534` `extract_all_pumpswap_events` (logs), `:3401` collect | buy/sell, collect | yes | 36,350,245 | 9,355,984 (**stored as `pump.fun`** · pumpswap_buy 5,681,608 / pumpswap_sell 3,674,376) | **no** | CONFIRMED |
| `LanMV9sA…uj` | Raydium LaunchLab | `:3980` `parsers::launchlab::parse_launchlab_tx_with_quotes` | create/trade/migrate (TBD 4.5) | yes | 917,051 | 584,819 across brands: `stonkfun` 552,297, `raydium_launchpad` 31,929, `bonk` 1,571, `bonkers` 50, `surge` 1 | yes | CONFIRMED |
| `dbcij3LW…aqN` | Meteora DBC | `:4165` `parsers::meteora_dbc::parse_dbc_tx_with_quotes`; printr brand `:4257` | create/trade/migrate (TBD) | yes | 805,926 | 776,000 across brands: `meteora_dbc` 760,135, `bags` 9,970, `moonshot` 4,705, `jupiter_studio` 790 | yes | CONFIRMED |
| `cpamdpZC…sGG` | Meteora DAMM v2 | `:5165` `parse_damm_v2_tx` | swaps | yes | 5,073,944 | 2,076,961 | **no** | CONFIRMED |
| `LBUZKhRx…wxo` | Meteora DLMM | `:5515` `parse_dlmm_tx` | swaps | yes | **14,150,248** | **0** (last row 2026-09-21 22:44:08, F-018) | **no** | CONFIRMED |
| `Eo7WjKq6…UaB` | Meteora DAMM v1 | `:5262` `parse_damm_v1_tx` | swaps | yes | 252,996 | **1** | **no** | CONFIRMED |
| `whirLbMi…yCc` | Orca Whirlpool | `:5337` `parse_whirlpool_tx` | swaps | yes | 4,207,492 | 2,399 | **no** | CONFIRMED |
| `CPMMoo8L…P1C` | Raydium CPMM | `:5410` `parse_cpmm_tx` (+ pool poller, `CPMM_SOURCE`) | swaps, pool init | **dynamic only** (watched pools + create-fee receiver) | in `dynamic_only` 2,320,155 | 22,058 | **no** | CONFIRMED |
| `boop8hVG…ry4` | boop | `:4464` `parse_boop_tx` | create/trade/migrate (TBD) | yes | 7 | 7 | yes | CONFIRMED |
| `MoonCVVN…rG` | moon.it | `:4840` `parse_moonit_tx` | TBD | yes | 65 | 61 | yes | CONFIRMED |
| `HEAVENoP…X2o` | heaven | `:4932` `parse_heaven_tx` | TBD | yes | 48 | 33 | yes | CONFIRMED |
| `deus4Bvf…jhS` | sugar | `:4555` `parse_sugar_tx` | TBD | yes | 0 (369 in 30d) | 0 | yes | CONFIRMED |
| `5R1uFyEE…sfLP` / `84qj5FPZ…sfDX` | send (launchpad / dex) | `:4641` `parse_send_tx` | TBD | yes | 1 / 1 (489 / 250 in 30d) | 0 | yes | CONFIRMED |
| `8ZoPDsvL…F7Hh` | tren.ch | `:4739` `parse_trench_tx` | TBD | yes | 0 (2 in 30d) | 0 | yes | CONFIRMED |
| `T8HsGYv7…print` | printr | not a trade decoder: `printr_branded_mints` (`src/parsers/printr.rs:50`) brands DBC mints | brand only | no | n/a | n/a | no | INFERRED |
| Raydium AMM v4 | raydium | **heal paths only**: `chain_catchup.rs:1382`, `gap_heal.rs:3676`, `trade_backfill.rs:5743` | swaps | **no** | n/a | 0 live | no | CONFIRMED (code) |
| Raydium CLMM, bonkswap, moonshot program | — | `parser` crate only; no caller in the daemon | — | no | n/a | 0 | no | INFERRED |

### What the map shows

1. **Delivered is not trades.** "Delivered" counts every successful tx whose account keys include the program
   (`st-indexerd.rs:3158-3178`), whether or not it swaps there. DLMM 14.15M delivered / 0 stored; DAMM v1 253k / 1;
   Whirlpool 4.21M / 2,399. Proven by-design for DLMM and PumpSwap in §1a.
2. **The venue column is a brand** (F-019, re-confirmed): PumpSwap rows are `pump.fun`; one LaunchLab program yields
   five brands; one DBC program yields four.
3. **The drift detector skips the six DEX venues**, including PumpSwap (the largest by stored rows) and DLMM (F-081).
4. **The drift detector's forensic quarantine has written nothing since 2026-09-21 22:49** (F-083).


### 1a. Proof: delivered vs stored, PumpSwap and DLMM (2026-09-25)

Three independent sources: our delivery counter (Prometheus), our store (ClickHouse), and the chain (public
`api.mainnet-beta.solana.com`, not Helius).

**What "delivered" counts.** Successful txs only (`laser.rs:935` `failed: Some(false)`) whose account keys include the
program (`st-indexerd.rs:3158-3178`). A tx that merely lists a pool account counts, swap or not.

**Seven days** (`increase(st_stream_a_venue_tx_total[1d])` vs `pulse.trades` by day):

| Day | PumpSwap delivered tx | PumpSwap rows stored | DLMM delivered tx | DLMM rows stored |
|---|---|---|---|---|
| 09-18 | 35.45M | 9,278,819 | 14.88M | 351 |
| 09-19 | 35.10M | 9,538,771 | 12.71M | 44 |
| 09-20 | 34.76M | 11,077,904 | 12.01M | **0** |
| 09-21 | 34.58M | 10,236,353 | 14.77M | 527 |
| 09-22 | 33.32M | 10,405,635 | 14.58M | 0 |
| 09-23 | 34.63M | 10,723,059 | 12.62M | 0 |
| 09-24 | 34.38M | 9,858,890 | 13.04M | 0 |

(Prometheus points are 24h windows ending ~10:05Z; ClickHouse days are UTC calendar days, so rows align loosely.)
DLMM rows, when present, belong to 1-2 mints per hour for 14 days (`GoLD…`, `3JgF…`, `ADwZ…`, `FeSENori…pump`,
`MRVL…`, `1mPM…`, `9gP2…`).

**DLMM funnel, 24h (every parsed fill accounted for).** Store rule `st-indexerd.rs:8629-8651`: stored only if the mint
is a card AND `migration_target_dex == "meteora_dlmm"`.

| Outcome | Fills | Source |
|---|---|---|
| refused `secondary_pool` (card, but DLMM is not its market) | 1,005,305 | `venue_fill_refused_total{venue="meteora_dlmm_native"}` |
| refused `unknown_mint` (not a card) | 479,470 | same |
| dust | 172,563 | `st_indexer_ingest_dust_dropped_total{venue="meteora_dlmm"}` |
| stored | 0 | `pulse.trades` |

**Chain check, PumpSwap.** `getSignaturesForAddress(pAMMBay6…)`, fully covered slots 450,320,881-885:
672 successful txs. `pulse.trades` `pumpswap_%` rows in those slots: 101 rows / 99 signatures; **99 of 99 are in
the chain list** (0 fabricated). 573 not stored. Random 25 of the 573 (16 fetched):

| Class | n | Stored correctly? |
|---|---|---|
| PumpSwap not invoked (account listed by one bot, `5g9PWc…pump`, 2 programs) | 7 | yes, not a trade |
| Real swap under 0.001 SOL (0.00001-0.0006 SOL) | 7 | policy: dust rule (F-046) |
| Real swap, token never stored in 7 days (`VP938b…KUUi`, 2.44 SOL arb) | 1 | by design: untracked token |
| Real swap 0.0089 SOL, token stored 98 times until 09-23 10:35, nothing since (`3j8NSf…pump`) | 1 | policy: token left the tracked set; its tape is frozen for any viewer |

**Chain check, DLMM.** Slots 450,320,889-899: 758 successful txs; 0 DLMM rows stored; 0 of 40 random signatures
stored under any venue. 9 fetched: 7 non-invocations by the same bot account set, 2 liquidity management
(`AddLiquidityByStrategy2`, `RemoveLiquidityByRange2`, `ClaimFee2`), 0 swaps.

**Conclusion.** No decode loss was found for either venue. The gap between delivered and stored is: txs that are not
swaps on that venue, dust, and tokens we do not track (or no longer track). Sample sizes are small (16 + 9 txs); the
PumpSwap class shares above are indicative, not measured rates. T25 would measure them continuously.

---

## 2. Decoded trade field table (4.2)

`TradeRecord` (`writer.rs:557-668`) → `pulse.trades`. **parsed** = read from the chain event / instruction;
**derived** = computed from parsed values; **guessed** = a default, a constant or context standing in for a value.
Measured against the chain where marked (§6 trace, §1a, §4, §5, §7).

| Column | Class | Source | Fallback / notes | Wrong in prod (measured) |
|---|---|---|---|---|
| `block_time`, `slot`, `signature` | parsed | stream frame | heal/backfill lanes: RPC | 0 in trace |
| `event_index` | derived | ordinal among the venue's accepted events + venue band | refused events keep their number (`OwnEvents::indexed`) | — |
| `mint` | parsed | event (pump.fun) / pool orientation (AMMs) | — | **F-029**: quote asset stored as token, 30-90k/day until 2026-09-27 (fixed #2804); ~837k old rows remain |
| `trader` | parsed | event `user` | PumpSwap used the fee payer until #2804 (F1: ≥7.9% of PumpSwap rows were a relayer) | fixed 2026-09-27 |
| `creator` | parsed | pump.fun event only | `''` for every other decoder | 100% empty outside pump.fun (§4) |
| `side` | parsed | event / instruction | — | 0 in trace |
| `ix_name` | **derived** | a side + decode-path label (`buy`/`sell`, `pumpswap_sell`, `cpmm_buy`, `clmm_sell`, …) | pump.fun's event `ix_name` is dropped (`st-indexerd.rs:11159`) | not the instruction name; T25 relies on it as a decoder label |
| `sol_amount_lamports` | parsed (SOL quote) / **derived** (foreign quote: book price) | event; LaunchLab / AMM foreign quotes via `QuotePriceBook` | quote leg stored since 2026-09-26 (F-086) | 2% off in the multi-hop sample (§7); 24% of foreign-quote rows at trust `outside` |
| `token_amount_raw` | parsed | event | — | 0 in trace |
| `token_decimals` + `_known/_authority/_source` | parsed (`mint_account`) / **guessed** (`venue_model`, `program_invariant`) / sentinel 0 (`unknown`) | tx token balances, else a venue constant | candle MVs substitute a brand-keyed table for 0 | **F-085**: 1.7% of rows are 0; the fallback is wrong for ~8% of DAMM v2 cases; LaunchLab `venue_model` 6 right by convention (whole chain) |
| `fee_lamports` | parsed | event fee | 0 when absent | 0 for 4-19% of pump.fun / PumpSwap rows (§4) |
| `creator_fee_lamports` | parsed | event | 0 | — |
| `buyback_fee_lamports` | parsed | pump.fun event | 0 on heal/backfill lanes | a SUB-allocation of `fee_lamports` (§6); summing it double counts; both writers exclude it |
| `is_mayhem` | parsed | pump.fun event | 0 | — |
| `virtual_*/real_*` reserves | parsed | event (curve) / pool state (AMM) | — | 0 in trace |
| `network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports` | derived | tx meta and transfers | — | network fee matched in trace |
| `pool` | parsed (AMMs) | instruction accounts | `''` for curve venues | by design |
| `venue` | **guessed** (brand, not program) | the card's launchpad label (F-019) | — | e.g. PumpSwap fills stored as `pump.fun`; all LaunchLab graduations as `raydium_launchpad` (F-091) |
| `quote_*` (7 columns) | parsed / derived | quote leg of a foreign-quoted fill | empty for SOL quotes | since 2026-09-26 (F-086) |
| `writer_epoch`, `ingest_time` | derived | writer | — | 3.36 s block→row in trace |

Migrate / graduation rows (`pulse.graduations`): `target_dex` is **guessed** from the version on pump.fun v1
(100% wrong, F-091) and parsed elsewhere; `venue` hard-coded to `raydium_launchpad` for the LaunchLab family
(brand lost; fixed on dev #2831). Create rows: see §4 (decimals) and F-085.

## 3. Every guess found

| Guess | Where | Wrong-rate in prod | Finding |
|---|---|---|---|
| pump.fun `target_dex` from instruction version: `v1 → "raydium"`, else `"pumpswap"` | live: `st-indexerd.rs:3460-3465`; copy in the unused Parser-trait seam `src/parser/pumpfun.rs:69-72`. The comment at `st-indexerd.rs:3498-3505` states the label is historical and the current program migrates v1 to PumpSwap too | _to measure (4.5)_ | handoff; F-066 |

## 4. Decimals (4.3) and price / market cap (4.4)

**Code moved:** from 2026-09-26 this section reads prod `3dfa8fa62` (deployed 2026-09-25 13:53Z, 1,073 commits after
`58625438f`). The venue map in §1 was read at `58625438f`.

### Decimals (4.3), in progress

Sources (`writer.rs:465-487`): `mint_account` (the tx's own token balance: ground truth), `program_invariant` (pump.fun 6),
`venue_model` ("AN ASSUMPTION"), `unknown` (`token_decimals = 0`, written by heal / catch-up / backfill lanes).

| Decoder (`ix_name`) | Last hour: not `mint_account` | Verdict |
|---|---|---|
| LaunchLab `buy/sell_exact_in` | 100% (`venue_model` 6, some `unknown`) | assumption **correct for every LaunchLab token on chain** (2026-09-26, see below), but NOT guaranteed by the program |
| pump.fun `buy/sell` | 0% unknown (`program_invariant` 6) | proven by the program |
| PumpSwap | 0.4-1.4% unknown | fallback 6 right for all but 13 of ~124k checked rows |
| DAMM v2 | ~0.1% unknown in the hour, 231k rows / 7 d | fallback 6 **wrong for ~8%** of checked rows (9-decimal tokens) |
| DBC, CPMM, Whirlpool | `mint_account` | measured |

**LaunchLab decimals, whole-chain check (2026-09-26).**
- The program does NOT fix the width: the pool-create event carries `base_mint_param: MintParams { decimals u8, name, symbol, uri }`
  (`parser/src/raydium_launchpad/events.rs:45`), chosen by the creator. Our parser decodes only the fixed 96-byte head and
  skips that tail; the trade arms stamp `DecimalsSource::VenueModel` 6 (`st-indexerd.rs:8270` and siblings at `3dfa8fa62`).
- Every LaunchLab `PoolState` (429 bytes; `base_decimals` at byte 18, `base_mint` at 205, layout from
  `st-engine/src/launchlab.rs:125-175`) scanned on chain with `getProgramAccounts` + `memcmp` on byte 18 for each width 0-5
  and 7-18: **0 pools** for every one. Positive control: `memcmp` 18 = 6 plus `base_mint = Ekoc2LMk…` → exactly 1 pool
  (`status 0, base 6, quote 8`); negative control with 9 → 0. So every LaunchLab token that exists today is 6 decimals.
- Not covered: widths > 18; pool accounts of another layout size. Risk that stays: a creator CAN pass another width and
  the indexer would store 6 silently (reading `MintParams.decimals` or the tx's own token balance would remove the guess).
- Side discovery for 4.4: that control pool (`D39dYHz7…`, mint `Ekoc2LMk…`, brand stonkfun) is quoted in
  `A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS`, an 8-decimal NON-SOL quote. How such trades are converted to SOL is a
  4.4 question.

- 1.7% of all stored trades (7 d) carry the 0 sentinel; the same mint often has both 0 and its real width (F-085).
- Candle MVs substitute a brand-keyed constant (`9` for boop/daos_fun/printr/moonit/heaven, else `6`), but in the checked
  case the candle price was still correct (R-004). Other consumers unverified.

### Other field gaps seen (to classify)

- `creator`: filled only by pump.fun; 100% empty or zero for every other decoder.
- `pool`: empty for curve venues (pump.fun, DBC, LaunchLab, boop); filled by DEX venues.
- `fee_lamports`: 0 for 4-19% of pump.fun / PumpSwap rows.

### Price / market cap (4.4)

Prod code `3dfa8fa62`, measured 2026-09-26.

**Price.** Every decoder stores amounts, not a price; price = `sol_amount / token_amount` scaled by decimals (§4). Hand
recomputes against the chain (pump.fun, PumpSwap, DBC, DAMM v2) matched exactly. The one non-parsed price input is
LaunchLab with a non-SOL quote:

| LaunchLab quote | SOL amount stored | Class |
|---|---|---|
| WSOL | parsed | fact |
| USD stablecoin | derived: quote × SOL/USD oracle | derived |
| other token | derived: QuotePriceBook USD ÷ SOL/USD | derived |
| no book price | not stored as a trade (`trades_unpriced`) | dropped |
| fee not credible | brand-modelled bps | guess |

On `3dfa8fa62` the stored row kept no quote mint and no raw quote amount → not auditable (**F-086**; one case 0.35% off the chain). **Since the 10:37Z prod deploy (`d7ed6bd4b`) new rows carry the quote leg and a trust label; residual: ~24% at trust `outside`.**

**Market cap.** `price × SOL/USD × mc_supply_denominator` (`registry/mod.rs:22483`): resolved `dex_real_supply`
(`getTokenSupply`) if present, else the curve constant (1B pump.fun; DBC also 1B although DBC supplies run 7.3M-100B).

| Venue | Card supply resolved (7d) | Fallback correct? |
|---|---|---|
| pump.fun (normal) | 26% | yes, 1B |
| pump.fun **Mayhem** | 56% (24h) | **no: real supply 2B → MC 2x low for 5,220 tokens/day (F-087)** |
| DBC | 100% | n/a (always resolved; 32% of cards are not 1B) |
| stonkfun | — | yes |

Mayhem check, 24h: 12,062 of 69,335 pump.fun mints (17%) are mayhem; 3/3 unresolved ones = 2,000,000,000 on chain. After
the 24h burn a resolved 2B card can go stale (2 chain-checked: 1.029B, 1.005B), but only 34 such cards traded in 6h.

Query to re-measure F-087:

```sql
WITH m AS (SELECT mint, count() n FROM pulse.trades
           WHERE block_time >= now() - INTERVAL 1 DAY AND venue = 'pump.fun' AND is_mayhem = 1 GROUP BY mint)
SELECT supply_resolved, count() cards, sum(n) trades
FROM pulse.token_card FINAL INNER JOIN m USING mint GROUP BY supply_resolved
```

## 5. Graduation matrix (4.5)

Prod code `d7ed6bd4b` (promoted 2026-09-26 10:37Z), data 7 days to 2026-09-26.

**Where graduation is detected.** Ten emitters in `bin/st-indexerd.rs` write `pulse.graduations`: pump.fun (~6516),
LaunchLab (~7366), DBC + brands (~7685 migrate, ~12190 → DAMM v2, ~13425 → DAMM v1), boop (~7780), sugar (~7875),
send_fun (~7976, `send_dex`), trench (~8085, CPMM), moonit (~8186). Heaven, daos_fun and moonshot have no emitter of their own;
moonshot (258 mints/day) had 0 graduations in 7 days, and whether it graduates through the DBC arm is UNVERIFIED (open).

| Launchpad (graduation `venue`) | Grads 7d | `target_dex` stored | Destination right? (`pulse.pools`, chain) | Trades stored after graduation (4d→1d) |
|---|---|---|---|---|
| meteora_dbc (all DBC brands but two) | 24,148 | meteora_damm_v2 | yes: 98.4% have a DAMM v2 pool; 342 none | 9,862 / 10,461 (94.3%) |
| pump.fun v2 | 7,328 | pumpswap | yes: 7,292 / 7,292 | 3,070 / 3,070 (100%) |
| raydium_launchpad (= stonkfun 1,289, bonk 20, LaunchLab 21) | 1,330 | raydium_cpmm | yes (chain: `MigrateToCpswap`), but only 74 have the CPMM pool in `pulse.pools` | **13 / 567 (2.3%)** → **F-096** |
| pump.fun v1 | 518 | raydium | **no: 518 / 518 on PumpSwap** → F-091 | 116 / 199 (58.3%, before #2714 reached prod) |
| bags | 43 | meteora_damm_v2 | yes | 0 / 1 |
| jupiter_studio | 42 | meteora_damm_v2 | yes | 2 / 2 |
| boop, sugar, send_fun, trench, moonit | 0 | — | — | these launchpads barely trade now (boop 1 trade/day, moonit 29) |

**Handoff claims, verdicts.**
- "`target_dex` guessed; ~49/day v1 wrong, ~27/day v2 wrong": v1 CONFIRMED at 74/day (100% of v1); v2 NOT reproduced → F-091.
- "stonkfun has zero graduation detection": RETRACTED (R-005): 1,289 detected, filed as `raydium_launchpad`.
- "tokens go stale after graduation": true for the LaunchLab family only (F-096); pump.fun v2 and DBC keep flowing.

**Why LaunchLab goes dark (F-096).** Migrate event has no pool → CPMM not on the firehose → CPMM watch set is fed only by
CPMM-native births → the graduation's `InitializeWithPermission` is parsed nowhere. Chain: sampled graduates had 2,380 /
3,009 / >4,738 successful txs after graduation; we stored 0.

**#2714 (F-066) assumptions.** It does not fix the v1 label; it exempts the mint's canonical pump.fun migration pool PDA
from the side-pool refusal while `active_dex_confirmed` is unset, and relies on the venue reconciler (boot burst ~60s,
then round-robin) and on `migration_generation` to keep stale verdicts out. In prod since 10:37Z; no v1 graduation had
happened by 11:1xZ, so its effect is not measured yet (re-run the query below for v1 after a few hours).

Query (post-graduation coverage by destination):

```sql
WITH g AS (SELECT mint, venue gv, target_dex, block_time gt FROM pulse.graduations FINAL
           WHERE block_time >= now() - INTERVAL 4 DAY AND block_time < now() - INTERVAL 1 DAY),
     t AS (SELECT mint, min(block_time) ft, count() n FROM pulse.trades
           WHERE block_time >= now() - INTERVAL 4 DAY AND mint IN (SELECT mint FROM g) AND pool != '' GROUP BY mint)
SELECT gv, target_dex, count() grads, countIf(t.n > 0 AND t.ft >= g.gt - INTERVAL 1 MINUTE) with_dex_trades_after
FROM g LEFT JOIN t USING mint GROUP BY gv, target_dex
```

## 6. One real record traced (4.7)

Prod code `ce0df48df`. Trade picked at random from the last hour (a single-row pump.fun curve buy), checked on
2026-09-28 against the chain (public RPC `getTransaction`, `maxSupportedTransactionVersion: 1`).

**Transaction** `2NjW4VXKEW17dPm8f1wQqMQoN6eg69FqYXStxs1FgjhMMkTkEQjfg6gvuGbbD7GDxuaTNgdCBce2QV37ZadwHZq6`,
slot 451,321,062, block time 2026-09-28 12:37:11Z, legacy message, succeeded, network fee 14,900 lamports.

- Top-level instructions: System (nonce advance), `L2TExMFK…` (a bot helper, 810 CU), 2x ComputeBudget, System
  (create account), Token-2022 `InitializeAccount3`, then **pump.fun `BuyExactSolIn`** (18 accounts).
- Inside pump.fun: CPI to the fee program `pfeeUxB6…` (`GetFeesWithQuoteMint`), Token-2022 `TransferChecked`
  (the tokens), four System transfers (the SOL legs), then the `Program data:` **TradeEvent** (387 bytes) and the
  `emit_cpi!` self-CPI copy of it; **the two copies are byte-identical**.

**Decoder path.** Stream A delivery → `bin/st-indexerd.rs:7561` `extract_all_trade_events(&meta.log_messages)`
→ `parsers/pump_fun_event.rs:538` → `log_attribution::decode_own_events` (the line is accepted because pump.fun is
the innermost open frame) → `parse_trade_event` (`pump_fun_event.rs:366`, fixed offsets to byte 258, then the
Borsh tail) → registry apply → `TradeRecord` built at `bin/st-indexerd.rs:~11120-11175` → `send_trade_and_stamp`
(`bin/st-indexerd.rs:126`) → ClickHouse writer batch → `pulse.trades`, ingested 12:37:14.360 (**3.36 s after the
block**).

**Every field, chain vs stored.**

| Column | Chain (TradeEvent / balances) | Stored | Match |
|---|---|---|---|
| `mint` | `HhLN4Mw7…ybnpump` | same | ✓ |
| `trader` | event `user` `dsegg9CX…` (also the fee payer) | same | ✓ |
| `side` | `is_buy = 1` | `buy` | ✓ |
| `ix_name` | event `ix_name = "buy_exact_sol_in"`, instruction `BuyExactSolIn` | **`buy`** | derived from the side (`st-indexerd.rs:11159`); the event's name is decoded and dropped |
| `sol_amount_lamports` | 464,197,530 (= curve account's SOL delta) | same | ✓ |
| `token_amount_raw` | 9,432,700,476,209 (= trader's token-account delta) | same | ✓ |
| `token_decimals` / `_source` | mint's balance entries say 6 | 6 / `program_invariant` | ✓ (the invariant held) |
| `fee_lamports` | 4,409,877 (95 bps) | same | ✓ |
| `creator` / `creator_fee_lamports` | `DQesEhFo…` / 1,392,593 (30 bps; creator vault `GPwHHtps…` +1,392,593) | same | ✓ |
| `buyback_fee_lamports` | 2,204,938 (5,000 bps **of the fee**; fee recipient got the other 2,204,939) | same | ✓, but it is a SUB-allocation of `fee_lamports`: summing both double counts. Both writers exclude it (`writer.rs:2241`, CH `0022`) |
| `is_mayhem` | `mayhem_mode = 0` | 0 | ✓ |
| `virtual_/real_` reserves | 40,033,765,882 / 804,071,247,516,991 / 10,033,765,882 / 524,171,247,516,991 | same | ✓ |
| `network_fee_lamports` | tx fee 14,900 | same | ✓ |
| `block_time` / `slot` | 12:37:11 / 451,321,062 (event `timestamp` agrees) | same | ✓ |
| `pool` | a curve trade has no pool | `''` | by design |
| `quote_*` | event `quote_mint` = System program (SOL), `quote_amount` = the SOL amount | empty / 0 | by design (SOL-quoted) |
| (not stored) | 16 trailing bytes after `real_quote_reserves`, all zero here | ignored | new pump.fun fields the decoder tolerates (appended, so safe) |

**Cross-check.** Trader SOL delta −472,054,180 = 464,197,530 (curve) + 4,409,877 (fee) + 1,392,593 (creator) +
2,039,280 (new token-account rent) + 14,900 (network fee), to the lamport.

**Result: no stored value differs from the chain.** Two things to know: `ix_name` is a side label on this path, not
the instruction, and `buyback_fee_lamports` is inside `fee_lamports`.

## 7. Failure modes (4.6)

Measured 2026-09-28 on prod code `ce0df48df`.

| Decoder / path | How it fails | What it looks like from outside |
|---|---|---|
| Any of PumpSwap, DAMM v1/v2, DLMM, Whirlpool, CPMM | stops decoding (layout change, discriminator, adoption rule) | nothing: no coverage counter, no WARN, no quarantine row; only a drop in stored rows that nothing alerts on (F-081, F-018); T25 funnel now shows it per venue |
| Launchpad venues (coverage-tracked) | unknown discriminator or decoded nothing | counter + WARN every 60s; forensic rows land again since the F-083 fix (prod 2026-09-26) |
| pump.fun `TradeEvent` (fixed offsets to byte 258, strict tail) | a field inserted in the fixed part shifts every later field | **wrong values, silently** |
| same | an unparseable tail change | `None`: the trade is dropped, silently |
| pump.fun / PumpSwap trades | log cut at the node's 10 KB cap | events past the cut lost although the `emit_cpi!` copy exists: **F-099** (~68k tx/day truncated; lost-trade count needs T46) |
| AMM fill whose base is a quote asset (SOL/USDC pools) | stored with USDC as the token | **F-029**: 30k-90k rows/day until #2804 reached prod 2026-09-27 16:48Z; ~837k pre-fix rows remain |
| Multi-hop route through a non-SOL token | first leg's SOL amount derived from a book price | 2% off the real SOL leg in the sampled tx `2Gtu9m9x…`; auditable since the quote leg is stored (F-086) |
| Multi-venue transaction | one row per decoded fill | 1.6% of stored transactions carry >1 row (9,674 of 609,051 in 1h), max 13; the two sampled were decoded correctly |
| v1 transactions (mainnet since 2026-09-15) | would fail every RPC fetch if pinned to v0 | not a failure: every call site asks for v1 (`tx_version.rs`); 8% of a current block is v1 |
| Every parser on every transaction (F-022) | cost only | 17 parsers x ~1,248 tx/s, 96.7% of calls find nothing |

## 8. Config table

| Constant / flag | Code default (`file:line`) | Live prod |
|---|---|---|
| `STREAM_A_VENUES` (15 programs) | `src/laser.rs:746-761` | all 15 (each delivered ≥1 tx in 30d) |
| `ST_STREAM_A_VENUES` | unset = all (`laser.rs:821-856`) | not in deploy env; secret UNKNOWN |
| Coverage `TRACKED` (10 launchpads) | `src/coverage.rs:53-72` | same |
| `COVERAGE_LOG_SECS` | 60 (`st-indexerd.rs:12200-12204`) | 60 (WARN cadence observed) |
| `CH_SMALL_TABLE_BATCHING` | on | `1` (deploy env) |
| `CH_WRITER_BATCH_SIZE` / `CH_SMALL_TABLE_BATCH_SIZE` | 5,000 (`persistence/clickhouse.rs:750`) / falls back to it (`:843-847`) | not in deploy env; secret UNKNOWN |

## 9. Open unknowns

- ~~Why DLMM stopped storing at the 2026-09-21 deploy~~ answered: it did not stop, it never stored more than 1-2
  tracked mints (§1a, R-003).
- Why no `txs_undecodable` INSERT has happened even though ~2 windows/min × 3 days exceeds the 5,000-row default cap
  (possible: a larger `CH_WRITER_BATCH_SIZE` in the secret, or non-graceful stops losing the buffer).

## 10. WHAT THIS DESIGN ASSUMES

_Pending. Collected so far:_
- A new instruction shape on a DEX venue (PumpSwap, DAMM, DLMM, Whirlpool, CPMM) will be noticed. It will not (F-081).
- pump.fun and PumpSwap emit their trade events as log lines, and those logs arrive complete. (Log truncation not yet
  examined.)
