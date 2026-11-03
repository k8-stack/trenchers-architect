# 09 — Open questions, branches and missing measurements

Source: audit doc 11 Part C and "Unresolved questions", doc 17 §13. Until a question is answered the
roadmap takes the **safe default** (column "Default"). Only Anand / product can answer Part C; the technical
unknowns are collectable by an owner with read-only access.

## 1. Part C — the 15 product questions and what each answer does to the roadmap

| Q | Question | If A | If B | Default | Roadmap effect of B |
|---|---|---|---|---|---|
| **1** | **Scope.** Robinhood Chain (public L2, id 4663) only? Or also Robinhood-issued stock tokens, the brokerage, Robinhood Wallet? If stock tokens: trade them or only see them? | chain only | + stock tokens / brokerage | chain only | asset model beyond ERC-20; KYC/jurisdiction (Q10); Phase 3 re-scoped |
| **2** | **Read vs write.** Pulse/token pages/holders/wallet tracking only (what ft-1 does), or buy/sell from our wallets on day one? If trading: custodial Privy wallets, autonomous bots, or user-signed in browser? | read-only | trading | read-only | adds R-37 (execution adapter; Privy EVM unverified), FM-BX-20, EVM funding gate; R-06/R-07 become hard prerequisites; **changes sequencing, not only scope** |
| 3 | **Venues.** Pons only; Pons + Uniswap v3/v4 post-graduation; or all launchpads (Noxa, Bags, Flap, Clanker, Doppler, Trench, Bow)? Service level for onboarding a new launchpad by config? | Pons only | + others | Pons only | one `VenueDecoder` per venue; X4 per venue; `bytes32` `PoolId` for v4 |
| 4 | **Assets / quote.** Native ETH and USDG only, or WETH and other stables? Which source prices USD (on-chain pool vs oracle)? Any non-ERC-20 asset? | ETH + USDG | more | ETH + USDG | quote-book entries; a USD pricing source that is logged (determinism) |
| 5 | **Parity at launch.** Pulse boards, candles, holders — or also cohorts, bots, signals, copy-trade, wallet tracking, alerts? Which Solana features are explicitly out? | pulse, candles, holders | more | pulse, candles, holders | each feature adds state (R-27 memory, cohort aggregator) and its own acceptance run |
| 6 | **Latency promise.** 1–3 s acceptable (ft-1 block→CH p50 2.4 s), or "same as Solana" (single-digit ms hops)? Show the sequencer feed (soft finality)? | 1–3 s | same as Solana | 1–3 s | needs T0 soft feed and in-process `ChainEvent` only (no broker hop ever on the EVM lane); sequencer-feed spike |
| 7 | **Reorg stance.** Depth-N only, or soft-finality data with correction frames? Accept a lost or retracted trade appearing for under a second? | depth-N | soft + corrections | depth-N (T1) | `corrected`/undo frames in ADR-032; counters tier |
| 8 | **Counters tier.** Buys/volume/holders provisional with `corrected` frames, or confirmed-only? (open item in ADR-009 §5) | confirmed-only | provisional + corrected | confirmed-only | ADR-026 `Undo` handling changes |
| 9 | **History.** Backfill from chain genesis (2026-07-01) or from go-live? Testnet data? Retention (30 d hot / 90 d warm in the registry proposal)? | from go-live | from genesis | from go-live | X4 backfill cost; replay needs (T-det relevance) |
| 10 | **Accounts.** One user = one EVM address across all EVM chains? Can a Solana-only account hold Robinhood positions? KYC/jurisdiction gating for Robinhood-branded assets? | one address across EVM | gating needed | one address | a gating layer before exposure |
| 11 | **Fees.** Platform fee on EVM trades? In what token? How does it map to the Solana fee ledger? | fee | none | none (read-only) | only with Q2 = trade |
| 12 | **Chain #3 and #4.** Which next (Base, BSC, Ethereum appear in the ft-1 record)? Any non-EVM, non-SVM family? | EVM | other family | EVM | invalidates the adapter boundary test (04 §1); third trait family; I2 sooner; **changes sequencing** |
| 13 | **"Environment".** A production chain, or testnet 46630 as staging for bots? | prod chain | testnet too | prod chain | testnet registry entry; bot paper mode on testnet |
| 14 | **Providers and budget.** Alchemy only, or add QuickNode/Chainstack/dRPC? Monthly ceiling? Self-hosted Nitro node ever acceptable? Also: Helius plan upgrade vs cut 55 % of RPC? | one vendor + backup endpoint | more / self-host | one + backup | self-host changes cost (node, disk) and removes provider-CU risk; **provider cost is an unknown input to the cost model** |
| 15 | **Ownership.** Who owns the Robinhood lane after the merge: the ft-1 author (Prakhar) or the platform team? Who owns the `wallet_tracker` walker (end date, disk quota)? | platform | ft-1 author | platform | a handover period before R-32 |

Questions that change **sequencing**, not only scope: Q2 (whether Phase 3 includes R-37 and whether EVM bots
exist, which multiplies pool load and the I1–I12 restatement), Q6 (whether a broker hop is ever acceptable
on the EVM lane), Q12 (a non-EVM, non-SVM family re-opens the adapter boundary), Q14 (provider cost).

## 2. Technical unknowns (doc 11)

1. Does Robinhood's sequencer re-order after publishing to the feed? Not stated by any page fetched. → X2.
2. Do Alchemy and the public RPC expose `safe`/`finalized` tags correctly for this chain? → X3.
3. Does the sequencer feed carry enough (logs/receipts) to avoid per-block receipt fetches? Evidence says
   transactions only, ~120 KB/s (Sept). → 10-minute read-only capture.
4. Are `eth_getLogs` result/range caps tighter than the walk's batch size? → X3.
5. What does Privy offer for EVM wallets (latency, delegation, policies)? → owner sandbox call.
6. How are Robinhood stock tokens represented on this chain (contract design, restrictions)? → Q1 first.
7. Is Pons still the dominant venue in October? → X1.
8. Is `logIndex` block-scoped on Nitro as on standard Ethereum (the within-tx position argument)? → X3.
9. Trader attribution rule per venue (`tx.from` vs router vs recipient vs ERC-4337 bundler). → decoder design.

## 3. Measurements still missing, and the safe way to collect each

| Needed | Why | Safe collection |
|---|---|---|
| Prod rows with `chain != 'solana'` | confirm no stray chain data | `ch_query`: `SELECT chain, count() FROM pulse.token_card GROUP BY chain`; same on `wallet_tracker.wallet_tx` (read-only) |
| Current Robinhood rates (blocks/s, tx/s, logs/s, venue share), Oct 2026 | sizing; cost per chain | public RPC `eth_blockNumber` + 200-block sample (read-only HTTP); Blockscout/DefiLlama |
| Reorg / parent-hash break rate | depth N | 7 d `newHeads`, log breaks and `removed` logs (no prod impact) |
| Provider limits (`getLogs` range, CU cost, WSS limits, tags) | replay cost, vendor choice | Alchemy dashboard/docs by the account owner |
| Venue-filtered log volume per day | backfill cost | one day of `eth_getLogs` with topic0 filter on a test key |
| Privy EVM wallet support and latency | execution (Q2 = B) | Privy docs / sandbox by owner |
| Sequencer feed content | latency (Q6) | connect read-only for 10 min |
| Workload baseline for Solana (replaces stale ft-1 ratios) | isolation arithmetic | doc 05 (done); X5 for the CH CPU split |

## 4. Unresolved risks that bear on multi-chain (doc 17 §15, subset)

- **Robinhood facts are stale (50 days):** rate 15 trades/s, venue mix, block time (undocumented), reorg
  depth, provider limits, Privy EVM support. EVM CPU per event equal to Solana's is a Judgement.
- **Everything capacity-shaped above 872 frames/s is Modelled**; E1 has not run.
- **The ClickHouse CPU split is an assumption**; X5 can move the first-bottleneck call, and ClickHouse is the
  binding constraint in every multi-chain scenario.
- **Replay completeness on Solana is conditional** (anchored boot only); the EVM provider is a complete
  block-addressed replay source, so the two chains have different recovery stories.
- **Staging is not an isolation boundary** (PA-12-05); fault injection needs the lab cluster, whose parity
  with prod is not established.
- **Rev-2 items not re-examined**: multi-region (ADR-007), control-plane distribution (ADR-016). No
  measurement supports or refutes them.
- **Schedule:** Phase 0 holds ~13 changes with one owner-role list; several Phase 3 items need a named owner
  (Q15).
