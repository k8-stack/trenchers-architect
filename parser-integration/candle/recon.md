# Candle (candle.tv): recon

Session date 2026-11-20. All chain reads via `api.mainnet-beta.solana.com`.
`getTransaction` is persistently 429 for our IP (parallel sessions share it);
txs were fetched with `getBlock` (v1 txs present, `maxSupportedTransactionVersion: 1`)
and filtered by signature. A sweep of all 1,104 program signatures is in progress
(scratchpad `candle/txs/`).

Worktrees: `~/TrenchersAI/st-wt-parser-candle` (`feat/parser-candle`, from origin/dev
f986f5f7d4), `~/TrenchersAI/fe-wt-parser-candle` (`feat/protocol-candle`, ed7f3b994).

## Verified facts

| Fact | Status | Evidence |
|---|---|---|
| Program `6wXT…zdssG` executable, BPF upgradeable | VERIFIED | getAccountInfo |
| Programdata `9FFztK7YQip1M6cdGiHRVhQLnkbR6zrRj7UXnHqo4ERe` (read from chain) | VERIFIED | for program_watch |
| Upgrade authority `3syTj8uxB4K3HWQ2JPa57PGKTFGBwpS85pu1NdkCbPDf` | VERIFIED | |
| Last deploy slot 465544066 = 2026-11-05 | VERIFIED | programdata header |
| On-chain IDL `J3jFy…GkGY` == local `idl/candle_gated_bonding_curve.json` | VERIFIED byte-equal JSON | inflated IDL account |
| All 7 discriminators in candle.md | VERIFIED = sha256 Anchor hashes | `buy`/`sell` are really `swap_quote_to_base` / `swap_base_to_quote` |
| Events via emit_cpi (self-CPI, tag e445a52e51cb9a1d, depth 2) | VERIFIED | buy K4NN…, creates |
| Pool account 365 bytes, layout = IDL | VERIFIED on all 150 pools (gPA) | |

## Shape (from real txs)

- `initialize_pool` args carry name, symbol, uri, **token_decimals**, **total_supply**,
  initial_base_supply (curve side, 9e14 = 90% of 1e15 on sampled creates), fee_bps,
  migration_threshold and the full curve (sqrt_start, seg0/seg1 target + liquidity).
  So identity and supply come from the ix itself; Metaplex is not needed.
- Create emits `PoolInitialized` (+ `LaunchRulesCreated` when rules are set).
- `SwapExecuted`: `amount_in` is GROSS, `fee` = fee_bps of it (8,000,000 in, 80,000 fee,
  net 7,920,000 lands in `quote_reserve`). Sell side still to confirm on a fixture.
- Trader: event `user` == payer on the sampled buy (direct, no router).

## Curve price: proven

`quote_reserve = Σ_seg L·(√P_end − √P_start) / 2^128` (Q64 sqrt, Q64 L).
`base_sold = Σ L·(√b − √a) / (√a·√b)`.
Pool `Gpm6…` (after buy K4NN…): forward from on-chain `sqrt_price` gives quote 7,920,000
vs 7,920,001 and base sold off by 1 raw. Inverting the event's `quote_reserve` to √P
gives price 2.48115e-8 SOL/token, within ~1e-10 relative of chain
(the fill's average price is 2.5e-4 off). `SwapExecuted` does NOT carry √P, so the parser
needs per-pool params: 29 distinct param sets across 150 pools (no presets). Params are
immutable after init: decode from `initialize_pool` in every lane, plus a one-shot
`getAccountInfo(pool)` fallback for pools born before we index.

## Population (gPA, 2026-11-20)

- 150 pools; 48 graduated (`is_migrated`).
- Quote: SOL 143, CNDL 6 (4.0%; 3 graduated), USDC 1.
- fee_bps: 100 ×141, 200 ×7, 300 ×2. Pool authorities: `LL1w3…` 78, `GVXj…` 51, `4GVQ…` 21.
- 1,104 program signatures 2026-02-17 .. 2026-11-19, 49 failed.

## Attribution signer: PARTLY TRUE

`CNDLVYCk…` signs create `3b8q…` (VAMPG, authority LL1w3) but is absent from
`48FA…` ("B3539 NoBuy Diag", authority `4GVQ…`), which is a diagnostic token on the
same program. Plan: label every pool on the program `candle`, and record the signer flag.
The share of creates without it is still to measure from the sweep.

## BLOCKER for the graduation link: needs Anand (Stop-and-ask: adoption rule)

Prod already mislabels Candle graduates. `CFgJSw5M…` (graduated Candle pool `19Uw…`) is in
`pulse.creates` as **`meteora_damm_v2_native`**, born 2026-10-12 14:38:58, creator
`LL1w3WikdTWX7M11uAW269D6QB99H3pC8LXPgVKHRe1` (= the Candle pool authority, which also
creates the DAMM v2 pool), and its 84 trades are `meteora_damm_v2`.

For tokens whose Candle create we index, the existing lanes behave correctly: the DAMM v2
create arm only `mark_also_on` for a known non-DBC mint, and swaps reprice once
`migration_target_dex == meteora_damm_v2`. The gap is (a) the DAMM v2 create/swap
adoption paths have no Candle-authority skip (like `DBC_MIGRATION_AUTHORITY`), and
(b) the ~48 existing graduates need relabeling. Both touch the shared DAMM v2 adoption
rule, which Pangea and MetaDAO also change.

## Still to do in recon
- Fixtures: sell, PoolMigrated buy, withdraw_for_migration (+ does the same tx create
  the DAMM pool?), failed tx, router/CPI-nested tx (awaiting sweep).
- Whether graduation fires exactly at `quote_reserve >= migration_threshold`.
- Live check of Axiom's "Candle" label for a CNDL-suffix mint.

---

## Final findings (2026-11-20, after the full sweep)

- **Full sweep, all 1,104 program txs:** 470 buys, 124 sells, 150 creates,
  41 PoolMigrated, 230 withdraws, 49 failed.
- **Three historical event encodings:**
  1. Current emit_cpi (`e445a52e…`).
  2. A legacy self-CPI wrapper `c497be8f…` (u32 length prefix; 10 creates).
  3. `Program data:` logs for builds up to 2026-03-19 (102 swaps), using a
     105-byte `SwapExecuted` with no `migration_threshold`.

  All three are decoded exactly. `40f4bc78…` is Anchor `IdlWrite` (benign).
- **Attribution:** 127 of 150 creates carry `CNDLVYCk…` as a required signer;
  the other 23 (21 diagnostic, by `4GVQ…`) get no card.
- **Candle's own verify API shows 40 of 150.** Within the 78 creates under
  `LL1w3…` + signer, shown and hidden pools match on every on-chain field. The
  only difference is the creator wallet (24 shown, 12 hidden, disjoint). There
  is no on-chain rule, so all 127 attributed creates are shown (Anand: decide
  a creator deny-list later).
- **Prod today:** Candle-listed graduates PUMPIE (`8KxR3g…`) and `BH1H7s…`
  are `meteora_damm_v2_native` with creator `LL1w3…`. Their DAMM pools
  (`ARCHKP…`, `CifHx…`) equal Candle's own records.
- **Replay of the 25 newest swaps through the Rust parser:**
  - Amounts match the vault deltas on 20 of 20 fills.
  - Reserves match the pool accounts on 5 of 5 pools.
  - Max price error is 1.0e-10.
  - The other 5 txs are on unattributed pools, dropped by design.
- **DexScreener** lists only 2 Candle mints (PUMPIE and CNDL, both on DAMM v2).
  PUMPIE's DexScreener price is within 0.5% of our last prod fill.
- **CNDL quote share:** 6 of 150 pools (4%), 27 of 492 events.
- **Low volume:** natural silences of up to 154 h in the last 60 days, so the
  dead-venue alert uses a 7-day window and posts to Slack only.
- **PRs:** solana-terminal#4679 and trenchers_fe#12813. Fixes tracker entry
  cmwoshh8y1bxeof23tckazunk, check 2026-11-23.
