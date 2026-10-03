# 2026-10-03 sweep: triage and fix order

**Scope:** the 53 findings F-176..F-228 from the 2026-10-03 live-data sweep (`FINDINGS.md`), plus the older findings
they explain. **Owner:** Sahil Gill (all Linear issues). **Rule used to rank:** what a user or bot SEES or LOSES comes
first; then how many of them (breadth, measured); then how much work the fix is. Severity (S1-S4) is the ledger's
classification; **Priority** here is the fix order. Linear priority = the Tier below (Tier 0 → Urgent, Tier 1 → High,
Tier 2 → High/Medium, Tier 3 → Medium/Low).

Effort: **S** < 1 day · **M** 1-3 days · **L** > 3 days or needs a design decision. `TRE` column = Linear issue
(see "Linear tracking" in `FINDINGS.md`).

---

## Tier 0 · This week. Users see wrong numbers on every chart/board, or cannot trade

| # | Finding | What the user sees | Breadth (measured) | Effort | Fix in one line | TRE |
|---|---|---|---|---|---|---|
| 1 | **F-226** | Board and token header show hundreds of "5m buys/sells" on tokens that stopped trading 5-15 min ago; discover score reads the same | 16 of 225 board cards over-stated > 10% at one instant; repaint 11-16 min late | M | Compute windows at serialisation (`advance_to(now)` on a copy) so no served window depends on the decay sweep; export T75 gauges | |
| 2 | **F-196** | A false crash wick (7-98% below real price) on the chart and tape on every pool-sized PumpSwap fill; card price moves with it | ~185 fills / 6 h on ~184 mints, exactly graduation snipes and dumps | S | Vet V against the fill's own constant-product value (or the pool's previously accepted V) instead of the 0.5-2.0× executed-ratio band; reprice affected rows | |
| 3 | **F-192** | "Something went wrong" on manual swaps; 103 consecutive failures for one user in a day | 115 failures / 14 d, 3 users, recurring; 2 st-api pods | S | DB/Privy fallback on `privy_wallet_mapping` map miss; warm on login; label `wallet_not_ready` | |
| 4 | **F-210** | Holder top-10% shows a bundler at 79-99% who dumped seconds after graduation; bot safety filters read it | 1,129 traded mints serve a stale `largest` snapshot (p50 56 h old) | M | Age-gate the served snapshot; refresh holders by "traded in 24 h", not only "visible" (T68) | |
| 5 | **F-176** | 1s candles open one second early vs chain/Axiom on every non-PumpSwap venue | ~40% of slots | done | **PR st#3037 open → dev** (hold-until-BlockMeta); verify with the two-lane query after deploy | TRE-5771 |

## Tier 1 · This sprint. Money records or real trades are lost, or a bot/feature silently does not work

**Cluster A · PumpSwap fills lost** (one change, three findings): store the `pulse.trades` row BEFORE the card commit and count every NOT_APPLIED exit (T70); then fix the replay (T71).

| # | Finding | What is lost | Breadth | Effort | TRE |
|---|---|---|---|---|---|
| 6 | **F-216** | Every fill after the 2nd in a PumpSwap bundle (the sniper/bundler sells users watch) | max `event_index` = 2 over 1 M sigs; 141k 2-row sigs/day | M (measure first with T70, then fix) | |
| 7 | **F-217** | ~3% of real single PumpSwap fills on known pools, with no quarantine row | 5.9 M fills/day leave Registry→Stored uncounted | M (same change) | |
| 8 | **F-218** | First ~100 s of fills after a graduate is re-adopted (24.5 SOL in the example) | 7 replays of 1.09 M parked fills | M | |

**Cluster B · Bot and rakeback money ledgers**

| # | Finding | What is lost / wrong | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 9 | **F-202** | Deleting a bot erases its trades, fee-ledger rows, points; user lifetime PnL changes; notifications 404 | ~6.14 SOL of fees already orphaned, 9 users | S | Tombstone (`state='deleted'`) instead of DELETE; `SET NULL` on `fee_ledger.bot_id`; FE hides orphan notifications | |
| 10 | **F-220** | One user can never claim rakeback again (claim stuck `pending` 10 days) | 1 user now; structural | S | Reconciler arm for `pending` + `signature IS NULL` older than N min → failed; timeout on `send_sol` | |
| 11 | **F-221** | Claims fail with a raw treasury-balance error; float ran dry once; 38 rent failures | 45 + 38 failed claims, 11+ users | S | Pre-check = amount + fee + rent reserve; rent guard on destination; alert float < max claimable (T73) | |
| 12 | **F-203** | Reverted bot txs never charged (15,000 lamports each) | 157 / 7 d | S | Signed delta for the resolver (`.abs()` at `client.rs:929` vs `< 0` at `tx_cost_resolver.rs:71`) | |

**Cluster C · Bots that look alive but are not**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 13 | **F-191** | Live bot "running" for 12-16 days, never buys, never told it is unfunded | 2 bots, ~250 failed buys/day each | S | Dormancy threshold = executor's `need`; flip to unfunded after N consecutive insufficient-balance buys | |
| 14 | **F-190** | Paper bot with 0.0001 SOL buys records zero-token trades, 10k failed sells/day | 1 bot, 1,340 fictional trades | S | Minimum `sol_buy_amount_lamports`; never retry a sell of a zero-token position | |
| 15 | **F-193** | Auto-tune reviews never happen (96 of 162 due; 7 ran in 7 d) | all tuner users; fleet-wide alerts since 10-02 | M (cause unknown: log the provider 400 body first, T61) | | |
| 16 | **F-194** | AI chat cannot answer market-data questions | all AI users | **hand step** | Set `ST_AI_CH_RO_PASSWORD` on prod st-api | |

**Cluster D · Platform availability and spend (hand steps, minutes each)**

| # | Finding | Risk | Effort | Action | TRE |
|---|---|---|---|---|---|
| 17 | **F-177** | Next Redis restart refuses every write (registry mirror, bots bus, leader lock) | **hand step** | Apply `k8s/frankfurt/data/redis.yaml` in a planned window (RollingUpdate restarts the pod) | |
| 18 | **F-178** | Helius at 130% of plan, 11 days left; LaserStream is the only ingest | **hand step** | Confirm cap vs overage with Helius (T55); act on the 128 M RPC share | |
| 19 | **F-189** | Every open tab refetches its whole account every ~4 s (1.1 M holdings calls/day); real lost facts are indistinguishable | all online users | M | Don't owe a resync for state-tick lag; FE debounce `user_resync`; T58 | |

## Tier 2 · Next sprint. Wrong numbers users see, smaller or slower to notice

**Cluster E · Token card identity and graduation** (one repair job + one re-adoption rule closes four findings and most of F-122/F-132)

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 20 | **F-208** | "unknown" name, no logo, no dev, wrong age/platform badge after a card is re-adopted | 4,050 traded tokens unknown identity; 4,339 graduates without creator; 2,952 ages drifted | M | Re-adoption seeds identity/creator/age/launchpad from `pulse.creates` + last card row; `unknown` never replaces a named identity; one-off repair | |
| 21 | **F-209** | Wrong dev wallet (fee recipient shown as creator); dev-sold/dev% wrong | 2,384 traded pump.fun cards | S | One-shot repair: card.creator := creates.creator where they differ | |
| 22 | **F-213** | A real, actively traded token has no card at all (page reads empty) | 1,098 traded mints, 48 with ≥ 20 trades/7 d | M | Create the card from the first trade when no create was seen (T65) | |
| 23 | **F-215** | Graduation badge disagrees with the graduations table both ways | 4,517 + 180 + 152 + 131 + 86 cards; 35 + 45 reverse | S | One graduation truth (the `graduations` row) feeds the card; natives never `graduated=1` | |

**Cluster F · Holders** (settles F-123)

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 24 | **F-211** | Holder book sums to more than supply; top-10% from the book would read 94% where chain says 24% | 76 of 200 complete books | M | Bootstrap rows superseded by the walk; sum-vs-supply invariant demotes a book (T67) | |
| 25 | **F-212** | Book supply 1000× low on 9-decimal tokens (latent, cold reads) | 128 tokens | S | Fix the decimals scaling in the book's supply resolver | |

**Cluster G · Chart and card numbers**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 26 | **F-197** | ATH line orders of magnitude above any candle, or useless for older tokens | 785 of 6,597 active mints | S | Rebuild `mint_price_summary` from `candles_1m` with a sane-high guard; retract on repair | |
| 27 | **F-198** | Every historical USD/mcap bar off by SOL's move since then (up to 7%) | every USD chart | M | Serve per-bucket `sol_usd` with candles; convert per bar | |
| 28 | **F-227** | One card shows half the 5m trades and 1/20 of the volume the tape shows; a rebuild flips it | wash-pair heavy PumpSwap tokens (PEXRA: 3,227 of 3,445 sigs) | L (design: one population per surface) | Record every leg in window counts, net only volume; persist counted notional | |
| 29 | **F-228** | Txns/Buys/Sells cells drift below truth and disagree with each other | 5 of 225 board cards, monotone | M | Merge displayed counters at the commit door like `counted`; T76 violation counters | |
| 30 | **F-199** | Bar opens silently rewritten (3%); smooths over F-196 and missing trades | 598 of 19,746 adjacent 1m pairs/h | S | Label the bridge counter by cause (T69); fix CPMM pre/post fee basis | |

**Cluster H · Portfolio and rewards numbers**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 31 | **F-200** | Rewards win rate too low; points multiplier under-awarded | 12% of winning live round trips booked as losses | S | `position_pnl_lamports.unwrap_or(pnl) > 0`; recount `bot_points` | |
| 32 | **F-201** | `/bots/{id}/stats` win rate counts legs (arena, AI, MCP read it) | 3 sampled bots 12-18 pts high | S | TRE-3437 flip after backfill | TRE-3437 |
| 33 | **F-225** | Realized PnL $ changes daily with no trade | all manual traders | M | Persist `price_usd` at fill; USD realized column | |
| 34 | **F-223** | Selling a token acquired off-platform realises $0 | 30 pairs, 6.13 SOL, 14 users | S | Basis-unknown marker or zero-cost lots, labelled | |
| 35 | **F-224** | A SOL purchase shows as an unpriced "token" position with cost 1.0-1.67 SOL/SOL | 4 users | S | SOL/WSOL is quote on both legs | |
| 36 | **F-204** | Dead tokens held at cost basis forever, archived bots still "hold" | 276 positions, 33 live | S | Write-off sweep: no trade in N days or bot archived | |
| 37 | **F-205** | Same person sees an empty account on one login path | 7 pairs, 3 with bots on both | M | Unique on `lower(email)` with merge, or Privy linked-account resolution | |

## Tier 3 · Backlog. Observability, infra hygiene, cost

| # | Finding | Why it matters | Effort | TRE |
|---|---|---|---|---|
| 38 | **F-179** | Mechanism behind F-147 stale counters: 1,000-2,400 rebuild timeouts/day | M (attribute per mint, T74) | |
| 39 | **F-180** | Alert rules on metrics that do not exist (otelcol names, `ai_budget_usd`, publish-gap pre-promotion) | S | |
| 40 | **F-182** | ClickHouse disk fills in ~40-50 days; alert gives 13 days | S (predict_linear alert) | |
| 41 | **F-181** | Tempo OOM 8×/day, traces lost, no page | M | |
| 42 | **F-186** | Drift gate red every run and blind to data StatefulSets | S | |
| 43 | **F-214** | Market cap overstated up to 6% on burning Token-2022 graduates | S | |
| 44 | **F-222** | Deposit ledger ignores fees and refunds (ops page only) | S | |
| 45 | **F-195** | UI lets users submit more than balance + fees (201 failed trades / 7 d) | S | |
| 46 | **F-206** | 627 nil-bot-id notifications/day (`bot_id_of` misses two event kinds) | S | |
| 47 | **F-183** | `txs_undecodable` rewritten 144k×/day, 45 GiB I/O | S | |
| 48 | **F-184** | 357 unmerged parts in Blob partitions from the transfers backfill | S | |
| 49 | **F-185** | Expired candle part cannot drop (F-167 side effect) | with F-167 | |
| 50 | **F-187** | ops MCP targets a deleted cluster | S | |
| 51 | **F-188** | promtail dropped 1,414 lines/24 h; Loki at 71% | S | |
| 52 | **F-207** | Heartbeat table never pruned | S | |
| 53 | **F-219** | 9,134 benign ClickHouse parse errors drown real ones | S | |

---

## Recommended order (one line)

Tier 0 #1-#4 in parallel (four independent code paths, all S/M) → Cluster D hand steps the same day (minutes) →
Cluster B (small, money) → Cluster A with T70 first → Cluster C → Clusters E/F/G/H → Tier 3.

## What this unlocks

Fixing #1, #2, #4 and Cluster E removes every known way a board or token page shows a number that is simply wrong.
Cluster A removes the known ways real trades vanish. Cluster B removes the known ways money records vanish.
After those, the remaining items are drift (≤ 7%), hygiene and observability.
