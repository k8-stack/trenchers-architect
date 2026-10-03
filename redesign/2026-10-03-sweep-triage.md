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
| 1 | **F-226** | Board and token header show hundreds of "5m buys/sells" on tokens that stopped trading 5-15 min ago; discover score reads the same | 16 of 225 board cards over-stated > 10% at one instant; repaint 11-16 min late | M | Compute windows at serialisation (`advance_to(now)` on a copy) so no served window depends on the decay sweep; export T75 gauges | [TRE-5830](https://linear.app/trenchersai/issue/TRE-5830/f-226-idle-cards-serve-frozen-5m-windows-for-minutes-the-board-shows) |
| 2 | **F-196** | A false crash wick (7-98% below real price) on the chart and tape on every pool-sized PumpSwap fill; card price moves with it | ~185 fills / 6 h on ~184 mints, exactly graduation snipes and dumps | S | Vet V against the fill's own constant-product value (or the pool's previously accepted V) instead of the 0.5-2.0× executed-ratio band; reprice affected rows | [TRE-5824](https://linear.app/trenchersai/issue/TRE-5824/f-196-pumpswap-fills-larger-than-about-half-the-pool-are-priced) |
| 3 | **F-192** | "Something went wrong" on manual swaps; 103 consecutive failures for one user in a day | 115 failures / 14 d, 3 users, recurring; 2 st-api pods | S | DB/Privy fallback on `privy_wallet_mapping` map miss; warm on login; label `wallet_not_ready` | [TRE-5815](https://linear.app/trenchersai/issue/TRE-5815/f-192-manual-swaps-for-privy-wallet-users-intermittently-fail-with) |
| 4 | **F-210** | Holder top-10% shows a bundler at 79-99% who dumped seconds after graduation; bot safety filters read it | 1,129 traded mints serve a stale `largest` snapshot (p50 56 h old) | M | Age-gate the served snapshot; refresh holders by "traded in 24 h", not only "visible" (T68) | [TRE-5798](https://linear.app/trenchersai/issue/TRE-5798/f-210-the-served-holder-top-10percent-for-cold-but-traded-tokens-is) |
| 5 | **F-176** | 1s candles open one second early vs chain/Axiom on every non-PumpSwap venue | ~40% of slots | done | **PR st#3037 open → dev** (hold-until-BlockMeta); verify with the two-lane query after deploy | TRE-5771 |

## Tier 1 · This sprint. Money records or real trades are lost, or a bot/feature silently does not work

**Cluster A · PumpSwap fills lost** (one change, three findings): store the `pulse.trades` row BEFORE the card commit and count every NOT_APPLIED exit (T70); then fix the replay (T71).

| # | Finding | What is lost | Breadth | Effort | TRE |
|---|---|---|---|---|---|
| 6 | **F-216** | Every fill after the 2nd in a PumpSwap bundle (the sniper/bundler sells users watch) | max `event_index` = 2 over 1 M sigs; 141k 2-row sigs/day | M (measure first with T70, then fix) | [TRE-5810](https://linear.app/trenchersai/issue/TRE-5810/f-216-pumpswap-transactions-with-three-or-more-fills-lose-every-fill) |
| 7 | **F-217** | ~3% of real single PumpSwap fills on known pools, with no quarantine row | 5.9 M fills/day leave Registry→Stored uncounted | M (same change) | [TRE-5812](https://linear.app/trenchersai/issue/TRE-5812/f-217-known-pool-non-dust-pumpswap-fills-vanish-from-both-trades-and) |
| 8 | **F-218** | First ~100 s of fills after a graduate is re-adopted (24.5 SOL in the example) | 7 replays of 1.09 M parked fills | M | [TRE-5814](https://linear.app/trenchersai/issue/TRE-5814/f-218-the-pumpswap-deferred-fill-parkreplay-is-effectively-dead-7) |

**Cluster B · Bot and rakeback money ledgers**

| # | Finding | What is lost / wrong | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 9 | **F-202** | Deleting a bot erases its trades, fee-ledger rows, points; user lifetime PnL changes; notifications 404 | ~6.14 SOL of fees already orphaned, 9 users | S | Tombstone (`state='deleted'`) instead of DELETE; `SET NULL` on `fee_ledger.bot_id`; FE hides orphan notifications | [TRE-5834](https://linear.app/trenchersai/issue/TRE-5834/f-202-hard-deleting-a-bot-cascades-away-its-trades-the-platform-fee) |
| 10 | **F-220** | One user can never claim rakeback again (claim stuck `pending` 10 days) | 1 user now; structural | S | Reconciler arm for `pending` + `signature IS NULL` older than N min → failed; timeout on `send_sol` | [TRE-5818](https://linear.app/trenchersai/issue/TRE-5818/f-220-a-rakeback-claim-stuck-in-pending-blocks-that-users-claims) |
| 11 | **F-221** | Claims fail with a raw treasury-balance error; float ran dry once; 38 rent failures | 45 + 38 failed claims, 11+ users | S | Pre-check = amount + fee + rent reserve; rent guard on destination; alert float < max claimable (T73) | [TRE-5821](https://linear.app/trenchersai/issue/TRE-5821/f-221-the-rakeback-payout-float-ran-dry-on-2026-09-28-and-9-claims) |
| 12 | **F-203** | Reverted bot txs never charged (15,000 lamports each) | 157 / 7 d | S | Signed delta for the resolver (`.abs()` at `client.rs:929` vs `< 0` at `tx_cost_resolver.rs:71`) | [TRE-5835](https://linear.app/trenchersai/issue/TRE-5835/f-203-failed-but-landed-bot-transactions-are-never-charged-bot-tx) |

**Cluster C · Bots that look alive but are not**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 13 | **F-191** | Live bot "running" for 12-16 days, never buys, never told it is unfunded | 2 bots, ~250 failed buys/day each | S | Dormancy threshold = executor's `need`; flip to unfunded after N consecutive insufficient-balance buys | [TRE-5813](https://linear.app/trenchersai/issue/TRE-5813/f-191-two-live-bots-have-stayed-running-for-12-16-days-with-a-balance) |
| 14 | **F-190** | Paper bot with 0.0001 SOL buys records zero-token trades, 10k failed sells/day | 1 bot, 1,340 fictional trades | S | Minimum `sol_buy_amount_lamports`; never retry a sell of a zero-token position | [TRE-5811](https://linear.app/trenchersai/issue/TRE-5811/f-190-a-paper-bot-configured-with-a-00001-sol-buy-records-zero-token) |
| 15 | **F-193** | Auto-tune reviews never happen (96 of 162 due; 7 ran in 7 d) | all tuner users; fleet-wide alerts since 10-02 | M (cause unknown: log the provider 400 body first, T61) | | [TRE-5817](https://linear.app/trenchersai/issue/TRE-5817/f-193-auto-tune-is-not-running-96-of-162-enabled-tuners-are-due-and) |
| 16 | **F-194** | AI chat cannot answer market-data questions | all AI users | **hand step** | Set `ST_AI_CH_RO_PASSWORD` on prod st-api | [TRE-5819](https://linear.app/trenchersai/issue/TRE-5819/f-194-internalaimarketguardrails-returns-503-on-every-probe-642-in-24) |

**Cluster D · Platform availability and spend (hand steps, minutes each)**

| # | Finding | Risk | Effort | Action | TRE |
|---|---|---|---|---|---|
| 17 | **F-177** | Next Redis restart refuses every write (registry mirror, bots bus, leader lock) | **hand step** | Apply `k8s/frankfurt/data/redis.yaml` in a planned window (RollingUpdate restarts the pod) | [TRE-5783](https://linear.app/trenchersai/issue/TRE-5783/f-177-prod-redis-restarts-into-a-cap-smaller-than-its-own-dataset-the) |
| 18 | **F-178** | Helius at 130% of plan, 11 days left; LaserStream is the only ingest | **hand step** | Confirm cap vs overage with Helius (T55); act on the 128 M RPC share | [TRE-5785](https://linear.app/trenchersai/issue/TRE-5785/f-178-helius-plan-credits-are-exhausted-25997-m-used-of-a-200-m-limit) |
| 19 | **F-189** | Every open tab refetches its whole account every ~4 s (1.1 M holdings calls/day); real lost facts are indistinguishable | all online users | M | Don't owe a resync for state-tick lag; FE debounce `user_resync`; T58 | [TRE-5809](https://linear.app/trenchersai/issue/TRE-5809/f-189-st-botds-botsevents-publisher-lags-26-m-events-a-day-every-lag) |

## Tier 2 · Next sprint. Wrong numbers users see, smaller or slower to notice

**Cluster E · Token card identity and graduation** (one repair job + one re-adoption rule closes four findings and most of F-122/F-132)

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 20 | **F-208** | "unknown" name, no logo, no dev, wrong age/platform badge after a card is re-adopted | 4,050 traded tokens unknown identity; 4,339 graduates without creator; 2,952 ages drifted | M | Re-adoption seeds identity/creator/age/launchpad from `pulse.creates` + last card row; `unknown` never replaces a named identity; one-off repair | [TRE-5790](https://linear.app/trenchersai/issue/TRE-5790/f-208-re-adopting-an-evicted-card-rewrites-its-identity) |
| 21 | **F-209** | Wrong dev wallet (fee recipient shown as creator); dev-sold/dev% wrong | 2,384 traded pump.fun cards | S | One-shot repair: card.creator := creates.creator where they differ | [TRE-5795](https://linear.app/trenchersai/issue/TRE-5795/f-209-about-2400-traded-pumpfun-cards-still-show-the-fee-sharing) |
| 22 | **F-213** | A real, actively traded token has no card at all (page reads empty) | 1,098 traded mints, 48 with ≥ 20 trades/7 d | M | Create the card from the first trade when no create was seen (T65) | [TRE-5803](https://linear.app/trenchersai/issue/TRE-5803/f-213-1098-mints-traded-in-the-last-24-h-have-no-token-card-row-at-all) |
| 23 | **F-215** | Graduation badge disagrees with the graduations table both ways | 4,517 + 180 + 152 + 131 + 86 cards; 35 + 45 reverse | S | One graduation truth (the `graduations` row) feeds the card; natives never `graduated=1` | [TRE-5807](https://linear.app/trenchersai/issue/TRE-5807/f-215-token-cardgraduated-and-pulsegraduations-disagree-in-both) |

**Cluster F · Holders** (settles F-123)

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 24 | **F-211** | Holder book sums to more than supply; top-10% from the book would read 94% where chain says 24% | 76 of 200 complete books | M | Bootstrap rows superseded by the walk; sum-vs-supply invariant demotes a book (T67) | [TRE-5799](https://linear.app/trenchersai/issue/TRE-5799/f-211-the-durable-holder-book-sums-to-more-than-the-supply-on) |
| 25 | **F-212** | Book supply 1000× low on 9-decimal tokens (latent, cold reads) | 128 tokens | S | Fix the decimals scaling in the book's supply resolver | [TRE-5801](https://linear.app/trenchersai/issue/TRE-5801/f-212-holder-book-metasupply-raw-is-1000-low-for-128-traded-9-decimal) |

**Cluster G · Chart and card numbers**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 26 | **F-197** | ATH line orders of magnitude above any candle, or useless for older tokens | 785 of 6,597 active mints | S | Rebuild `mint_price_summary` from `candles_1m` with a sane-high guard; retract on repair | [TRE-5826](https://linear.app/trenchersai/issue/TRE-5826/f-197-mint-price-summaryath-high-disagrees-with-the-served-candles-for) |
| 27 | **F-198** | Every historical USD/mcap bar off by SOL's move since then (up to 7%) | every USD chart | M | Serve per-bucket `sol_usd` with candles; convert per bar | [TRE-5828](https://linear.app/trenchersai/issue/TRE-5828/f-198-the-usd-market-cap-chart-converts-the-whole-history-with-one) |
| 28 | **F-227** | One card shows half the 5m trades and 1/20 of the volume the tape shows; a rebuild flips it | wash-pair heavy PumpSwap tokens (PEXRA: 3,227 of 3,445 sigs) | L (design: one population per surface) | Record every leg in window counts, net only volume; persist counted notional | [TRE-5831](https://linear.app/trenchersai/issue/TRE-5831/f-227-on-the-pumpswap-path-the-rolling-windows-record-only-the-netted) |
| 29 | **F-228** | Txns/Buys/Sells cells drift below truth and disagree with each other | 5 of 225 board cards, monotone | M | Merge displayed counters at the commit door like `counted`; T76 violation counters | [TRE-5833](https://linear.app/trenchersai/issue/TRE-5833/f-228-displayed-lifetime-counters-lose-increments-on-busy-cards-tx) |
| 30 | **F-199** | Bar opens silently rewritten (3%); smooths over F-196 and missing trades | 598 of 19,746 adjacent 1m pairs/h | S | Label the bridge counter by cause (T69); fix CPMM pre/post fee basis | [TRE-5829](https://linear.app/trenchersai/issue/TRE-5829/f-199-the-api-bridge-rewrites-3percent-of-adjacent-1m-bar-opens-and) |

**Cluster H · Portfolio and rewards numbers**

| # | Finding | What the user sees | Breadth | Effort | Fix | TRE |
|---|---|---|---|---|---|---|
| 31 | **F-200** | Rewards win rate too low; points multiplier under-awarded | 12% of winning live round trips booked as losses | S | `position_pnl_lamports.unwrap_or(pnl) > 0`; recount `bot_points` | [TRE-5832](https://linear.app/trenchersai/issue/TRE-5832/f-200-the-rewards-win-rate-counts-the-final-legs-pnl-not-the-round) |
| 32 | **F-201** | `/bots/{id}/stats` win rate counts legs (arena, AI, MCP read it) | 3 sampled bots 12-18 pts high | S | TRE-3437 flip after backfill | TRE-3437 |
| 33 | **F-225** | Realized PnL $ changes daily with no trade | all manual traders | M | Persist `price_usd` at fill; USD realized column | [TRE-5827](https://linear.app/trenchersai/issue/TRE-5827/f-225-realized-pnl-in-usd-on-portfoliopositions-is-re-priced-at-todays) |
| 34 | **F-223** | Selling a token acquired off-platform realises $0 | 30 pairs, 6.13 SOL, 14 users | S | Basis-unknown marker or zero-cost lots, labelled | [TRE-5823](https://linear.app/trenchersai/issue/TRE-5823/f-223-manual-trade-positions-realise-dollar0-pnl-on-tokens-sold-that) |
| 35 | **F-224** | A SOL purchase shows as an unpriced "token" position with cost 1.0-1.67 SOL/SOL | 4 users | S | SOL/WSOL is quote on both legs | [TRE-5825](https://linear.app/trenchersai/issue/TRE-5825/f-224-wrapped-sol-bought-with-usdc-is-recorded-as-a-token-position) |
| 36 | **F-204** | Dead tokens held at cost basis forever, archived bots still "hold" | 276 positions, 33 live | S | Write-off sweep: no trade in N days or bot archived | [TRE-5784](https://linear.app/trenchersai/issue/TRE-5784/f-204-live-bots-including-archived-ones-hold-open-positions-on-tokens) |
| 37 | **F-205** | Same person sees an empty account on one login path | 7 pairs, 3 with bots on both | M | Unique on `lower(email)` with merge, or Privy linked-account resolution | [TRE-5786](https://linear.app/trenchersai/issue/TRE-5786/f-205-seven-users-exist-twice-under-the-same-e-mail-with-two-different) |

## Tier 3 · Backlog. Observability, infra hygiene, cost

| # | Finding | Why it matters | Effort | TRE |
|---|---|---|---|---|
| 38 | **F-179** | Mechanism behind F-147 stale counters: 1,000-2,400 rebuild timeouts/day | M (attribute per mint, T74) | [TRE-5787](https://linear.app/trenchersai/issue/TRE-5787/f-179-the-clickhouse-counter-rebuild-times-out-1000-2400-times-a-day) |
| 39 | **F-180** | Alert rules on metrics that do not exist (otelcol names, `ai_budget_usd`, publish-gap pre-promotion) | S | [TRE-5791](https://linear.app/trenchersai/issue/TRE-5791/f-180-alert-rules-in-prod-reference-metrics-that-do-not-exist-so-their) |
| 40 | **F-182** | ClickHouse disk fills in ~40-50 days; alert gives 13 days | S (predict_linear alert) | [TRE-5796](https://linear.app/trenchersai/issue/TRE-5796/f-182-the-clickhouse-local-disk-fills-in-40-50-days-and-the-only-disk) |
| 41 | **F-181** | Tempo OOM 8×/day, traces lost, no page | M | [TRE-5793](https://linear.app/trenchersai/issue/TRE-5793/f-181-tempo-is-oom-killed-about-8-times-a-day-every-trace-that-spans-a) |
| 42 | **F-186** | Drift gate red every run and blind to data StatefulSets | S | [TRE-5804](https://linear.app/trenchersai/issue/TRE-5804/f-186-the-k8s-drift-gate-is-red-on-every-run-and-excludes-the-data) |
| 43 | **F-214** | Market cap overstated up to 6% on burning Token-2022 graduates | S | [TRE-5806](https://linear.app/trenchersai/issue/TRE-5806/f-214-card-supply-is-stale-on-burning-token-2022-graduates-market-cap) |
| 44 | **F-222** | Deposit ledger ignores fees and refunds (ops page only) | S | [TRE-5822](https://linear.app/trenchersai/issue/TRE-5822/f-222-the-wallet-deposits-ledger-misstates-sol-movement-it-ignores) |
| 45 | **F-195** | UI lets users submit more than balance + fees (201 failed trades / 7 d) | S | [TRE-5820](https://linear.app/trenchersai/issue/TRE-5820/f-195-live-trade-funnel-325-tradefail-vs-217-tradeexecute-in-7-days) |
| 46 | **F-206** | 627 nil-bot-id notifications/day (`bot_id_of` misses two event kinds) | S | [TRE-5788](https://linear.app/trenchersai/issue/TRE-5788/f-206-806-of-the-latest-100k-bot-notifications-reference-a-bot-id-that) |
| 47 | **F-183** | `txs_undecodable` rewritten 144k×/day, 45 GiB I/O | S | [TRE-5797](https://linear.app/trenchersai/issue/TRE-5797/f-183-txs-undecodable-146-mib-is-rewritten-144162-times-a-day-45-gib) |
| 48 | **F-184** | 357 unmerged parts in Blob partitions from the transfers backfill | S | [TRE-5800](https://linear.app/trenchersai/issue/TRE-5800/f-184-the-transfers-backfill-writes-into-39-day-old-partitions-that) |
| 49 | **F-185** | Expired candle part cannot drop (F-167 side effect) | with F-167 | [TRE-5802](https://linear.app/trenchersai/issue/TRE-5802/f-185-a-candles-1s-part-expired-9-days-ago-cannot-be-dropped-because) |
| 50 | **F-187** | ops MCP targets a deleted cluster | S | [TRE-5805](https://linear.app/trenchersai/issue/TRE-5805/f-187-the-ops-mcp-still-targets-the-deleted-trenchers-staging-aks) |
| 51 | **F-188** | promtail dropped 1,414 lines/24 h; Loki at 71% | S | [TRE-5808](https://linear.app/trenchersai/issue/TRE-5808/f-188-promtail-dropped-1414-log-lines-in-24-h-loki-was-oom-killed-once) |
| 52 | **F-207** | Heartbeat table never pruned | S | [TRE-5789](https://linear.app/trenchersai/issue/TRE-5789/f-207-bot-engine-heartbeat-is-never-pruned-247-instance-rows-1-live) |
| 53 | **F-219** | 9,134 benign ClickHouse parse errors drown real ones | S | [TRE-5816](https://linear.app/trenchersai/issue/TRE-5816/f-219-the-candles-backfill-ledger-insert-puts-todatetimeunix-inside-a) |

---

## Recommended order (one line)

Tier 0 #1-#4 in parallel (four independent code paths, all S/M) → Cluster D hand steps the same day (minutes) →
Cluster B (small, money) → Cluster A with T70 first → Cluster C → Clusters E/F/G/H → Tier 3.

## What this unlocks

Fixing #1, #2, #4 and Cluster E removes every known way a board or token page shows a number that is simply wrong.
Cluster A removes the known ways real trades vanish. Cluster B removes the known ways money records vanish.
After those, the remaining items are drift (≤ 7%), hygiene and observability.
