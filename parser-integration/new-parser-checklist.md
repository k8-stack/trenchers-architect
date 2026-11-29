# New parser checklist

These are the edge cases we already hit while adding launchpad and venue parsers.
They are collected from the `TrenchersAI/trenchers-context` repo (`memory/` and
`handoff/`).

Source files:

- `project_launchpad_parsers`
- `project_parser_venue_audit_sep24`
- `project_launchpad_lifecycle_audit_sep28`
- `project_launchpad_truth_audit`
- `project_send_trench_launchpads`
- `project_cpmm_unpaired_swap_events`
- `project_foreign_quoted_pools_are_quarantined`
- `project_new_rail_tokens_without_data`
- `project_dust_pool_dbc_factory`
- `project_migrated_phantom_flood`
- `project_100b_supply_incident`
- `project_pumpswap_decimals_zero`
- `project_launchpad_routers`
- `feedback_page_every_idl_alert`

Go through every item before opening the PR.

## 0. First, check whether it needs a parser at all

- [ ] **Check whether it is a brand on an existing rail.** Many "launchpads" are
  only a config on a program we already parse:
  - Meteora DBC: Soar, Bags, Believe, Jupiter Studio.
  - Raydium LaunchLab: Surge, Bonk, Bonkers, StonkFun, Float.

  For these, add the config key to the brand registry. No new decoder is needed.
- [ ] **Check that it is on Solana.** "liquid" turned out to be Hyperliquid.
- [ ] **Check that it is alive.** Look at the last 1000 signatures on the program.
  Send.fun and tren.ch both died within days of being integrated.
- [ ] **Run a live simulation if we will trade on it, not just index it.**
  Checking the layout and math cannot prove authorization. Send DEX needed a
  partner co-signer, and only a live simulation showed that.

## 1. Decoding

- [ ] **Check the event against its own instruction.** pump.fun, Moonit, Heaven
  and LaunchLab share the TradeEvent discriminator `bddb7fd3`. A foreign event
  attached to a real LaunchLab swap wrote an 8.5M SOL phantom trade.
- [ ] **Never use a positional or last-context fallback to pair an event with an
  instruction.** CPMM and DAMM v2 did this in multi-hop router txs and wrote
  7,533 corrupt rows, up to `u64::MAX`. When the pair is not found, drop the
  event and count it with `note_unpaired_swap_event()`.
- [ ] **Skip failed txs (`meta.err`) in every lane.** That includes live, chain
  catch-up, gap heal, redrive and backfill. About 64% of sampled pump.fun
  signatures were failed txs.
- [ ] **Set the trader to the real wallet, not the router PDA.** Use the
  authority if it signed the tx; otherwise use a non-relayer signer. A PDA
  cannot sign.
- [ ] **Store the real token decimals from the mint account.** `0` means
  "unknown" and readers fall back to 6. Watch for real 0-decimal mints. The
  repair lanes once wrote 0 for Raydium V4, which made BONK read 10x high.
- [ ] **Take base/quote orientation from the pool accounts, never from a price
  guess.** About 78% of PumpSwap pools are inverted (WSOL is the base).
- [ ] **Pin layouts against both the IDL and real tx bytes.** Deployed accounts
  differed from the IDL on Send.
  - The real fee-rate offset in the LaunchLab PlatformConfig differed from the
    recon doc.
  - Commit the IDL to `docs/idl/<venue>/`.
- [ ] **Handle unknown discriminators loudly.** Count them as metrics and page on
  them. Set the coverage flags only inside matched arms, so an unknown event does
  not count as seen.
- [ ] **Check fee and volume conventions.** Is the event amount gross or net of
  fee? Make buy and sell use the same convention.

## 2. Quote assets

- [ ] **Know which quotes get priced.** Only WSOL, USDC and USD1 are priced
  directly. Every other quote goes to `pulse.trades_unpriced`
  (`reason='exotic_quote'`), unless the quote-price book can price it. In that
  case the card freezes. This hits about 4,390 tokens a day.
- [ ] **Note which quotes the venue allows and decide how to handle each.**
  Examples: stock tokens on Float and StonkFun, CNDL on Candle, USDC on Pangea
  and Rise.
- [ ] **Never convert a USD leg at heal-time prices.** The repair lanes must use
  the SOL/USD price at trade time.

## 3. Lifecycle (create, graduate, close)

- [ ] **Set create time from the create tx, never from the first trade seen.**
  Otherwise months-old tokens show up as new. Make sure the create lane actually
  fires: Moonit, Heaven, Boop and Printr create lanes were found dark.
- [ ] **Read name, symbol and uri from the right source.** That is either the
  create event or instruction, or the Metaplex metadata in the same tx.
- [ ] **Make supply come from the actual mint, never a venue constant.** See the
  100B-supply incident and Mayhem's 2B supply reading half the market cap. If
  the create event carries initial reserves, supply or genesis, use them.
- [ ] **Decode the migration pool and link it to the token at graduation.**
  - Call `track` for the new pool.
  - Route its trades to the token.

  LaunchLab-to-CPMM graduates froze because the pool was never decoded: only 38
  of 1,165 had trade rows.
- [ ] **Only a WITNESSED migrate sets `migrated_at` and `migration_anchored`.**
  - A fill seen on an AMM must not promote the token to graduated or reset its
    age. That caused the phantom flood on the Migrated tab.
  - A random side pool must not count as graduation either.
  - Set `block_time_onchain` properly.
- [ ] **Keep the venue's own label on its tokens.** A token born on a launchpad
  whose pools are DAMM v2 or CLMM must keep the launchpad label. It must not be
  adopted as `*_native` with a fresh age. This matters for Pangea, MetaDAO and
  Candle graduates.
- [ ] **Parse liquidity removal and closes,** or rugged pools keep their
  liquidity. If the venue closes mints (like Send's recycle), add the
  terminal-close tombstone.
- [ ] **Never let a dust pool capture the card.** Card price feeds limit,
  stop-loss and take-profit orders through Redis `price:updates`, so it is a
  money path. Prefer a precedence rule over a refusal gate, because a refusal
  freezes the card silently.

## 4. Storage and wire

- [ ] **Add a new `Venue` variant with a unique wire label.**
  - Update `Venue::COUNT`.
  - Update `from_source` and `as_str`.
  - Update `Dex` if it is a graduation target.
- [ ] **Give it its own event-index band.** The `pulse.trades` dedup key has no
  mint, so venues that share a band collide.
  - On `origin/dev` (2026-11-20), every band in 0 to 30_000 is taken, and
    `EVENT_INDEX_BANDS_END` is 31_000.
  - The parallel sessions are assigned 31_000 to 38_000, and END becomes
    39_000.
  - Always check `EVENT_INDEX_BANDS` in `venue.rs` first.
  - The context repo's note says "next free is 24_000". That note is stale:
    raydium_clmm took 24_000.
- [ ] **Make every lane build the same row for the same dedup key.** That covers
  live, catch-up, gap heal and backfill: decimals, quote leg and dust filter
  must all match.
- [ ] **Remember CH MVs never recompute on DELETE.** A bad row poisons candles,
  `mint_daily` and `trader_pnl_daily`. Get it right before it ships.
- [ ] **Check the frontend.** It renders `source` and `active_venue`, and gates
  the curve panel on phase. Add a label and an icon to the frontend.

## 5. Monitoring

- [ ] **Add the program to `program_watch` WATCHED.** Read the programdata address
  from chain; do not derive it. For the pump family, also watch devnet.
- [ ] **Alert on unknown discriminators, decode failures, invariant failures and
  IDL changes with `pager: call` plus Slack.** This is the owner's rule.
  - Do not page on things an attacker can trigger.
  - Pin the route in `scripts/test-alertmanager-routes.sh`.
- [ ] **Add a dead-venue (flatline) alert.** The floor is **50 tx per 24h**, not
  500, because send.fun peaked at about 90 a day.
- [ ] **Count invariant failures.** Never drop a trade silently: degrade to warn
  plus fallback, and keep the balance check fail-closed.

## 6. Tests and evidence

- [ ] **Commit real mainnet fixtures** under `crates/st-indexer/src/parsers/fixtures/`.
  Include create, buy, sell, migrate, a failed tx and a router or CPI-nested tx.
- [ ] **Add replay tests against those fixtures.** For a curve, check reserves and
  price exactly against chain.
- [ ] **Run a live check before merge.** Stream the program for a few minutes and
  compare price, market cap and volume against chain or DexScreener.
- [ ] **Write a dev-first PR,** then promote. Merge parser PRs on the same day
  only behind a post-merge main CI gate. Same-day PR fleets broke main twice.
