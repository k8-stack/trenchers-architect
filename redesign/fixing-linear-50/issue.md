# Linear issues: 2026-10-03 live-data sweep

All Linear issues filed from the 2026-10-03 sweep, grouped the way Linear shows them (by priority).
Source of truth for status is Linear; evidence lives in `../FINDINGS.md`, fix order in `../2026-10-03-sweep-triage.md`.

| | |
|--|--|
| Team | Engineering |
| Cycle | sprint 11 (2026-09-28 → 2026-10-12) |
| Assignee | Sahil Gill (all except TRE-5771: Anand) |
| Labels | `realtime-redesign` + `severity:*` |
| Total | 52 issues |

**Priority = fix order by user impact.** Urgent: users see wrong data or cannot trade. High: a user or bot sees a wrong number/state, or money records are lost. Medium: internal correctness, availability or observability risk. Low: cost and hygiene.

## Urgent (4)

| ID | Title | Finding | Severity | Assignee | Status |
|--|--|--|--|--|--|
| [TRE-5815](https://linear.app/trenchersai/issue/TRE-5815/f-192-manual-swaps-for-privy-wallet-users-intermittently-fail-with) | Manual swaps for Privy-wallet users intermittently fail with "Something went wrong" because the per-pod in-memory `privy_wallet_mapping`… | F-192 | critical | sahil gill | Todo |
| [TRE-5824](https://linear.app/trenchersai/issue/TRE-5824/f-196-pumpswap-fills-larger-than-about-half-the-pool-are-priced) | PumpSwap fills larger than about half the pool are priced WITHOUT the pool's virtual quote reserve, printing false crash wicks (up to… | F-196 | critical | sahil gill | Todo |
| [TRE-5798](https://linear.app/trenchersai/issue/TRE-5798/f-210-the-served-holder-top-10percent-for-cold-but-traded-tokens-is) | The served holder top-10% for cold-but-traded tokens is days stale and wrong on chain: 1,129 active mints report a top holder of exactly… | F-210 | critical | sahil gill | Todo |
| [TRE-5830](https://linear.app/trenchersai/issue/TRE-5830/f-226-idle-cards-serve-frozen-5m-windows-for-minutes-the-board-shows) | Idle cards serve frozen 5m windows for minutes: the board shows hundreds or thousands of "5m buys/sells/volume" on tokens that stopped… | F-226 | critical | sahil gill | Todo |

## High (26)

| ID | Title | Finding | Severity | Assignee | Status |
|--|--|--|--|--|--|
| [TRE-5771](https://linear.app/trenchersai/issue/TRE-5771) | Indexer stamps every non-PumpSwap trade with the previous slot's block time → 1s candles open one second early (vs chain / Axiom) | F-176 | high | anand chaudhary | In Progress (PR st#3037) |
| [TRE-5809](https://linear.app/trenchersai/issue/TRE-5809/f-189-st-botds-botsevents-publisher-lags-26-m-events-a-day-every-lag) | st-botd's `bots:events` publisher lags ~26 M events a day; every lag owes a `user_resync` to EVERY online user (~one per connection… | F-189 | high | sahil gill | Todo |
| [TRE-5811](https://linear.app/trenchersai/issue/TRE-5811/f-190-a-paper-bot-configured-with-a-00001-sol-buy-records-zero-token) | A paper bot configured with a 0.0001 SOL buy records zero-token buys and then fails every sell: 71,311 `insufficient_balance` sell… | F-190 | high | sahil gill | Todo |
| [TRE-5813](https://linear.app/trenchersai/issue/TRE-5813/f-191-two-live-bots-have-stayed-running-for-12-16-days-with-a-balance) | Two live bots have stayed `running` for 12-16 days with a balance below one buy plus fees; every buy fails `insufficient_balance`… | F-191 | high | sahil gill | Todo |
| [TRE-5817](https://linear.app/trenchersai/issue/TRE-5817/f-193-auto-tune-is-not-running-96-of-162-enabled-tuners-are-due-and) | Auto-tune is not running: 96 of 162 enabled tuners are due and only 7 ran in 7 days; st-ai tuner turns fail `bad_request` and 8 Tuner… | F-193 | high | sahil gill | Todo |
| [TRE-5819](https://linear.app/trenchersai/issue/TRE-5819/f-194-internalaimarketguardrails-returns-503-on-every-probe-642-in-24) | `/internal/ai/market/guardrails` returns 503 on every probe (642 in 24 h): `ST_AI_CH_RO_PASSWORD` is unset on prod st-api, so the AI… | F-194 | high | sahil gill | Todo |
| [TRE-5826](https://linear.app/trenchersai/issue/TRE-5826/f-197-mint-price-summaryath-high-disagrees-with-the-served-candles-for) | `mint_price_summary.ath_high` disagrees with the served candles for 785 of 6,597 active mints: 66 above (12 of them the u64::MAX/1e18… | F-197 | high | sahil gill | Todo |
| [TRE-5828](https://linear.app/trenchersai/issue/TRE-5828/f-198-the-usd-market-cap-chart-converts-the-whole-history-with-one) | The USD / market-cap chart converts the WHOLE history with ONE current SOL/USD rate, so every historical USD bar is off by SOL's move… | F-198 | high | sahil gill | Todo |
| [TRE-5832](https://linear.app/trenchersai/issue/TRE-5832/f-200-the-rewards-win-rate-counts-the-final-legs-pnl-not-the-round) | The Rewards win rate counts the FINAL LEG's PnL, not the round trip: 12.3% of winning live round trips (60 of 487 in 7 d) and 17.9% of… | F-200 | medium | sahil gill | Todo |
| [TRE-5834](https://linear.app/trenchersai/issue/TRE-5834/f-202-hard-deleting-a-bot-cascades-away-its-trades-the-platform-fee) | Hard-deleting a bot cascades away its trades, the platform fee ledger, points and tx attempts, and leaves notifications pointing at a… | F-202 | high | sahil gill | Todo |
| [TRE-5784](https://linear.app/trenchersai/issue/TRE-5784/f-204-live-bots-including-archived-ones-hold-open-positions-on-tokens) | Live bots, including archived ones, hold open positions on tokens that no longer trade: 260 of 328 old-position mints had 0 trades in 7… | F-204 | medium | sahil gill | Todo |
| [TRE-5786](https://linear.app/trenchersai/issue/TRE-5786/f-205-seven-users-exist-twice-under-the-same-e-mail-with-two-different) | Seven users exist twice under the same e-mail with two different Privy ids; three pairs own bots on both accounts | F-205 | medium | sahil gill | Todo |
| [TRE-5790](https://linear.app/trenchersai/issue/TRE-5790/f-208-re-adopting-an-evicted-card-rewrites-its-identity) | Re-adopting an evicted card rewrites its identity: name/symbol/image/creator are lost, the launchpad is relabelled and… | F-208 | high | sahil gill | Todo |
| [TRE-5795](https://linear.app/trenchersai/issue/TRE-5795/f-209-about-2400-traded-pumpfun-cards-still-show-the-fee-sharing) | About 2,400 traded pump.fun cards still show the fee-sharing recipient as the creator; the learn-once fix stops new cases but nothing… | F-209 | high | sahil gill | Todo |
| [TRE-5799](https://linear.app/trenchersai/issue/TRE-5799/f-211-the-durable-holder-book-sums-to-more-than-the-supply-on) | The durable holder book sums to more than the supply on 38% of books marked complete; one bootstrap row is 8,087× the chain balance | F-211 | high | sahil gill | Todo |
| [TRE-5803](https://linear.app/trenchersai/issue/TRE-5803/f-213-1098-mints-traded-in-the-last-24-h-have-no-token-card-row-at-all) | 1,098 mints traded in the last 24 h have no `token_card` row at all, 48 of them with ≥20 trades in 7 days | F-213 | high | sahil gill | Todo |
| [TRE-5810](https://linear.app/trenchersai/issue/TRE-5810/f-216-pumpswap-transactions-with-three-or-more-fills-lose-every-fill) | PumpSwap transactions with three or more fills lose every fill after the second: a 4-wallet sell bundle is stored as 2 sells, and the… | F-216 | high | sahil gill | Todo |
| [TRE-5812](https://linear.app/trenchersai/issue/TRE-5812/f-217-known-pool-non-dust-pumpswap-fills-vanish-from-both-trades-and) | Known-pool, non-dust PumpSwap fills vanish from BOTH `trades` and `trades_unpriced` (~3% of real fills in the sample), and 5.9 M… | F-217 | high | sahil gill | Todo |
| [TRE-5814](https://linear.app/trenchersai/issue/TRE-5814/f-218-the-pumpswap-deferred-fill-parkreplay-is-effectively-dead-7) | The PumpSwap deferred-fill park/replay is effectively dead: 7 replays out of 1,091,174 parked fills; a re-adopted pump.fun graduate… | F-218 | high | sahil gill | Todo |
| [TRE-5818](https://linear.app/trenchersai/issue/TRE-5818/f-220-a-rakeback-claim-stuck-in-pending-blocks-that-users-claims) | A rakeback claim stuck in `pending` blocks that user's claims forever: nothing reconciles `pending` rows, and a partial unique index… | F-220 | high | sahil gill | Todo |
| [TRE-5821](https://linear.app/trenchersai/issue/TRE-5821/f-221-the-rakeback-payout-float-ran-dry-on-2026-09-28-and-9-claims) | The rakeback payout float ran dry on 2026-09-28 and 9 claims failed with a raw treasury-balance error shown to users; 38 older claims… | F-221 | high | sahil gill | Todo |
| [TRE-5823](https://linear.app/trenchersai/issue/TRE-5823/f-223-manual-trade-positions-realise-dollar0-pnl-on-tokens-sold-that) | Manual-trade positions realise $0 PnL on tokens sold that were never bought on the platform: the proceeds disappear from realized PnL | F-223 | medium | sahil gill | Todo |
| [TRE-5825](https://linear.app/trenchersai/issue/TRE-5825/f-224-wrapped-sol-bought-with-usdc-is-recorded-as-a-token-position) | Wrapped SOL bought with USDC is recorded as a token position with an average cost of 1.00-1.67 SOL per SOL and is never priced | F-224 | medium | sahil gill | Todo |
| [TRE-5827](https://linear.app/trenchersai/issue/TRE-5827/f-225-realized-pnl-in-usd-on-portfoliopositions-is-re-priced-at-todays) | Realized PnL in USD on `/portfolio/positions` is re-priced at today's SOL/USD, so a closed trade's dollar PnL drifts every day with no trade | F-225 | medium | sahil gill | Todo |
| [TRE-5831](https://linear.app/trenchersai/issue/TRE-5831/f-227-on-the-pumpswap-path-the-rolling-windows-record-only-the-netted) | On the PumpSwap path the rolling windows record only the netted (counted) leg while the lifetime counters count every leg, so one card… | F-227 | medium | sahil gill | Todo |
| [TRE-5833](https://linear.app/trenchersai/issue/TRE-5833/f-228-displayed-lifetime-counters-lose-increments-on-busy-cards-tx) | Displayed lifetime counters lose increments on busy cards: `tx_count` falls below `buy_count + sell_count + 1` and below the card's own… | F-228 | medium | sahil gill | Todo |

## Medium (12)

| ID | Title | Finding | Severity | Assignee | Status |
|--|--|--|--|--|--|
| [TRE-5783](https://linear.app/trenchersai/issue/TRE-5783/f-177-prod-redis-restarts-into-a-cap-smaller-than-its-own-dataset-the) | Prod Redis restarts into a cap smaller than its own dataset: the StatefulSet still carries `--maxmemory 2000mb`, live is `CONFIG SET… | F-177 | high | sahil gill | Todo |
| [TRE-5785](https://linear.app/trenchersai/issue/TRE-5785/f-178-helius-plan-credits-are-exhausted-25997-m-used-of-a-200-m-limit) | Helius plan credits are exhausted: 259.97 M used of a 200 M limit (130%) with 11 days left in the cycle; the burn-rate alert has fired… | F-178 | high | sahil gill | Todo |
| [TRE-5787](https://linear.app/trenchersai/issue/TRE-5787/f-179-the-clickhouse-counter-rebuild-times-out-1000-2400-times-a-day) | The ClickHouse counter rebuild times out 1,000-2,400 times a day; each timeout is one mint whose card counters are not rebuilt (the… | F-179 | high | sahil gill | Todo |
| [TRE-5791](https://linear.app/trenchersai/issue/TRE-5791/f-180-alert-rules-in-prod-reference-metrics-that-do-not-exist-so-their) | Alert rules in prod reference metrics that do not exist, so their coverage is fiction | F-180 | medium | sahil gill | Todo |
| [TRE-5793](https://linear.app/trenchersai/issue/TRE-5793/f-181-tempo-is-oom-killed-about-8-times-a-day-every-trace-that-spans-a) | Tempo is OOM-killed about 8 times a day; every trace that spans a kill is lost, and nothing pages | F-181 | medium | sahil gill | Todo |
| [TRE-5796](https://linear.app/trenchersai/issue/TRE-5796/f-182-the-clickhouse-local-disk-fills-in-40-50-days-and-the-only-disk) | The ClickHouse local disk fills in ~40-50 days and the only disk alert fires at 15% free, about 13 days before the full-disk deadlock | F-182 | medium | sahil gill | Todo |
| [TRE-5804](https://linear.app/trenchersai/issue/TRE-5804/f-186-the-k8s-drift-gate-is-red-on-every-run-and-excludes-the-data) | The k8s drift gate is red on every run and excludes the data StatefulSets, so the one drift that matters (F-177) is structurally invisible | F-186 | medium | sahil gill | Todo |
| [TRE-5829](https://linear.app/trenchersai/issue/TRE-5829/f-199-the-api-bridge-rewrites-3percent-of-adjacent-1m-bar-opens-and) | The API bridge rewrites 3% of adjacent 1m bar opens (and widens high/low) and its counter cannot say why; a systematic 0.1-0.5% pre/post… | F-199 | medium | sahil gill | Todo |
| [TRE-5801](https://linear.app/trenchersai/issue/TRE-5801/f-212-holder-book-metasupply-raw-is-1000-low-for-128-traded-9-decimal) | `holder_book_meta.supply_raw` is 1000× low for 128 traded 9-decimal tokens | F-212 | medium | sahil gill | Todo |
| [TRE-5806](https://linear.app/trenchersai/issue/TRE-5806/f-214-card-supply-is-stale-on-burning-token-2022-graduates-market-cap) | Card supply is stale on burning Token-2022 graduates: market cap overstated up to 6.4% in the sample | F-214 | low | sahil gill | Todo |
| [TRE-5807](https://linear.app/trenchersai/issue/TRE-5807/f-215-token-cardgraduated-and-pulsegraduations-disagree-in-both) | `token_card.graduated` and `pulse.graduations` disagree in both directions | F-215 | medium | sahil gill | Todo |
| [TRE-5822](https://linear.app/trenchersai/issue/TRE-5822/f-222-the-wallet-deposits-ledger-misstates-sol-movement-it-ignores) | The `wallet_deposits` ledger misstates SOL movement: it ignores transaction fees and every credit that is not a `system transfer` | F-222 | medium | sahil gill | Todo |

## Low (10)

| ID | Title | Finding | Severity | Assignee | Status |
|--|--|--|--|--|--|
| [TRE-5797](https://linear.app/trenchersai/issue/TRE-5797/f-183-txs-undecodable-146-mib-is-rewritten-144162-times-a-day-45-gib) | `txs_undecodable` (14.6 MiB) is rewritten 144,162 times a day, 45 GiB of I/O on the saturated disk | F-183 | low | sahil gill | Todo |
| [TRE-5800](https://linear.app/trenchersai/issue/TRE-5800/f-184-the-transfers-backfill-writes-into-39-day-old-partitions-that) | The transfers backfill writes into 39-day-old partitions that TTL moves to Blob within seconds, where they are never merged: 357 active… | F-184 | low | sahil gill | Todo |
| [TRE-5802](https://linear.app/trenchersai/issue/TRE-5802/f-185-a-candles-1s-part-expired-9-days-ago-cannot-be-dropped-because) | A `candles_1s` part expired 9 days ago cannot be dropped because the F-167 lightweight deletes re-mutate it every minute | F-185 | low | sahil gill | Todo |
| [TRE-5805](https://linear.app/trenchersai/issue/TRE-5805/f-187-the-ops-mcp-still-targets-the-deleted-trenchers-staging-aks) | The ops MCP still targets the deleted `trenchers-staging` AKS cluster; every multi-cluster tool returns an error for it | F-187 | low | sahil gill | Todo |
| [TRE-5808](https://linear.app/trenchersai/issue/TRE-5808/f-188-promtail-dropped-1414-log-lines-in-24-h-loki-was-oom-killed-once) | promtail dropped 1,414 log lines in 24 h; Loki was OOM-killed once (2026-09-30 14:13Z) and sits at 70.8% of its 1Gi limit | F-188 | low | sahil gill | Todo |
| [TRE-5820](https://linear.app/trenchersai/issue/TRE-5820/f-195-live-trade-funnel-325-tradefail-vs-217-tradeexecute-in-7-days) | Live trade funnel: 325 `trade:fail` vs 217 `trade:execute` in 7 days; 201 failures are `insufficient_balance` at… | F-195 | low | sahil gill | Todo |
| [TRE-5835](https://linear.app/trenchersai/issue/TRE-5835/f-203-failed-but-landed-bot-transactions-are-never-charged-bot-tx) | Failed-but-landed bot transactions are never charged: `bot_tx_attempts.cost_lamports` is 0 on all 2,740 resolved attempts in 7 d while… | F-203 | low | sahil gill | Todo |
| [TRE-5788](https://linear.app/trenchersai/issue/TRE-5788/f-206-806-of-the-latest-100k-bot-notifications-reference-a-bot-id-that) | 806 of the latest 100k `bot_notifications` reference a `bot_id` that is not in `bots`: 627 use the nil UUID `00000000-…` (kinds… | F-206 | low | sahil gill | Todo |
| [TRE-5789](https://linear.app/trenchersai/issue/TRE-5789/f-207-bot-engine-heartbeat-is-never-pruned-247-instance-rows-1-live) | `bot_engine_heartbeat` is never pruned: 247 instance rows, 1 live (`last_seen` 6 s) | F-207 | low | sahil gill | Todo |
| [TRE-5816](https://linear.app/trenchersai/issue/TRE-5816/f-219-the-candles-backfill-ledger-insert-puts-todatetimeunix-inside-a) | The candles backfill ledger INSERT puts `toDateTime(<unix>)` inside a VALUES tuple, so every write trips ClickHouse's Values fast-path… | F-219 | low | sahil gill | Todo |

## Related issues not filed by this sweep

| ID | Note |
|--|--|
| [TRE-3437](https://linear.app/trenchersai/issue/TRE-3437) | F-201 (`/bots/{id}/stats` leg win rate), pre-existing, Backlog |
| TRE-5778, TRE-5779 | F-229, F-230, filed by the concurrent prod re-verification session |
| TRE-5780, TRE-5781 | OQ-S29, OQ-S30 (open questions, not findings) |
