# BNB Chain data platform: final report

- Purpose: what was built for BNB Chain (chain 56), what is verified, what is still open, what is accepted, and what is blocked.
- Summary: BNB runs on the Robinhood v3 indexer (evm-fold) with its own database `bnb`. It decodes about 97% of swap events, has run on the test cluster ft-1 since 2026-11-25 with contiguous blocks and no duplicate trades (latest: 195,010 blocks, 3,690,134 trades), survives a hard kill, an RPC outage, a ClickHouse write failure and a Redis loss, and publishes live trades at p50 0.29 s / p99 1.28 s. History backfill is parked (D4). Production is untouched.
- Status: COMPLETE for the live lane on the test cluster; history backfill PARKED (D4); production rollout NOT STARTED (needs Anand)
- Owner session: main
- Last updated: 2026-11-27
- Sources: MASTER-TRACKER.md, DECISIONS.md (D0-D11, D-S1-D-S39), open-items/, tests/FIRST_RUN_FT1.md, review/REVIEW-1.md, review/REVIEW-2.md, code on solana-terminal `feat/bnb-v3` (final image be2a219b76, integration green)
- Open questions: none for the code; the backfill hand-over waits for the other engineer (D4)
- Next actions: section 6

## 1. Verified on the test cluster (with evidence)

All evidence is in tests/FIRST_RUN_FT1.md unless stated.

| Area | Result | Evidence |
|---|---|---|
| Separation from Robinhood | Own database `bnb`, Redis prefix `bnbv3:`, chain profile; start-up refuses a node whose eth_chainId is not 56 | B01, RV1C; fold start-up log |
| Data integrity | Blocks contiguous and stored once; 0 duplicate (block, log index) trades; candles and trader stats equal the trade count; token state equals a recount | checks C1-C8, re-run after every test; latest 195,010 blocks, 3,690,134 trades |
| Venue coverage | PancakeSwap v2/v3/Infinity, Uniswap v3/v4, 24 fork DEXs, four.meme, Flap: 96.8% of swap events on a holdout sample | B03, B03X |
| Swaps that are not trades | 62% of v2/v3 swap logs become trades; 25% are quote-quote pools (price only, by design); 13% unregistered pools | tests/run10.sql |
| Unknown is not zero | Unpriced trades carry source none (about 5%); unpriced candles show no USD; discovered tokens show holders and lifetime totals as not tracked; highs with no qualifying trade read null | C6, C7, C10, B13N, B16, B18, B27 |
| Prices | WBNB anchor and stable book prices fed; highs only from real markets (BTCB high $61,431 vs last $60,667, was $468,331) | RV2D, B23, B26, B27, B28 |
| Live push | p50 0.32 s, p90 0.56 s, p99 1.01 s; 0.75% late; 0 duplicates (was p50 4.34 s) | tests/live_latency_sub.py, live_dup_sub.py; B19, B21, B24, B25 |
| Soak | 8.8 h overnight, 0 restarts, contiguous | overnight soak section |
| Hard kill | Commits again 32 s after a force-delete; integrity passes | Phase 11 test 1 (after B21) |
| RPC outage | No crash loop; readiness 503 with backoff retries; commits 8 s after recovery; integrity passes | Phase 11 test 2 re-test (B22) |
| Redis loss | Commits continue; integrity passes; warning and metrics added (RV2C) | Phase 11 test 3 |
| ClickHouse refusing writes | Stops with one clear error, writes nothing, commits 7 s after restore; integrity passes | Phase 11 test 4 |
| Catch-up | 4.6 blocks/s at 16 rps (chain 2.22); a 3.7 h backlog cleared in about 3 h; empty-registry cold start about 38 min (AL-03) | catch-up section |
| CI | Integration GREEN at be2a219b76 (run 45892027530): task CI, full workspace, bnb-fold-clickhouse and hood-fold-clickhouse. run.py merges a task PR only after every non-skipped check of those workflows is green (D12) | MASTER-TRACKER Integration |
| Independent reviews | REVIEW-1: 19 findings, all fixed or disproved. REVIEW-2: 15 findings, all fixed, part-fixed with the rest logged, or disproved | review/ |

## 2. Still open (none blocks the test lane)

| ID | Item | Next step |
|---|---|---|
| ROB-01 | Shared code: v3/v4 liquidity_known now 1 once reserves are folded, Robinhood DECODER_VERSION 2 -> 3 (D13) | Tell the Robinhood lane owner before that lane adopts this code |
| MIG-01 | Six BNB Postgres migrations were renamed (B28); a database that already applied them under the old names would re-apply them | Check `_sqlx_migrations` on any testing or staging Postgres before deploying st-api from feat/bnb-v3 |
| G8-01 | Shared ws-server WS_CHAINS change (robinhood,bnbv3) not applied | Apply in a quiet window; it restarts the relay Robinhood uses |
| RUN-14 | Split the 13% of swaps from unregistered pools into non-venue (correct) and not-yet-discovered | One query at the head |
| RV2B-01 | One API surface may still serve discovery time as launch time | Small read-side fix |
| FAIL-06 | ClickHouse refused at start-up crash-loops (safe, loud) instead of retrying like the RPC path | Small fix |
| CI-03 | B22 outage test failed once on a transient error | Watch; fix if it repeats |

## 3. Accepted limitations

open-items/ACCEPTED_LIMITATIONS.md: AL-01 (discovered tokens: holders and lifetime totals not tracked until a backfill), AL-02 (rare relays may show as traders until classified), AL-03 (empty-registry cold start about 38 min).

## 4. Blocked or parked

| Item | Why | When it resumes |
|---|---|---|
| History backfill, rebuild from raw, hand-over to live | D4: another engineer is backfilling all BNB data | When Anand says it is complete |
| Reorg depth (RV1-17) | No reorg seen on ft-1 yet | Keep the lane running; read reorg_log |
| Merge of feat/bnb-v3 into dev and main, production rollout | Production is read-only for this program; needs review and Anand's approval | Anand approves |

## 5. How to run it

docs/architecture/bnb-v3/ (overview and runbooks) and k8s/testing/bnb/ (fold, api, enrich manifests and check.sh) on `feat/bnb-v3`. Test-cluster record: tests/FIRST_RUN_FT1.md. Task history: orchestration/logs/master.log and orchestration/status/.

## 6. Next actions

1. Anand: say when the BNB backfill is complete; then load it into `bnb_raw`, rebuild, and hand over to live (phase 6 and 10).
2. Close the six open items in section 2.
3. Promotion plan for feat/bnb-v3 (dev first, then main), with MIG-01 checked, when Anand approves.

## 7. Update 2026-11-28: history + gap + live on one database, wired to the frontend
- clickhouse-bnb holds blocks 39,000,000 .. head (683.4M trades at 13:00 IST). Integrity: no duplicate trades, contiguous blocks from 135,473,316, candles = trades, token_board = recount on 111,916 tokens, trades on both sides of every join (history|gap, copy, rounds 2-3, replay|live).
- Live: bnb-fold (namespace bnb) on Dwellir at the head, 12-24 s block-to-commit; API at https://t-hood-ft-1.trenchers.ai/bsc/pulse; frontend https://ft-1.trenchers.ai (ft-1-hood).
- Machines: 1 x E4ps_v6 (ClickHouse + fold, 291 GiB of 512 GiB); all decode/catch-up nodes deleted.
- Code: PR #5223 (gap fill, metadata fetch, decode job knobs, live manifests, runbook docs/architecture/bnb-v3/history-and-gap-fill.md).
- Open: QUOTE-01, FEAT-01, IMG-01, MON-01, LIVE-01, RAW-01, FE-01 (OPEN_ITEMS.md). Production untouched.
