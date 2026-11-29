# Robinhood Chain data platform: final report

| Field | Value |
|---|---|
| Summary | The new indexer (`evm-fold`), the new ClickHouse schema (`robinhood`, `robinhood_raw`) and the new read API run on the testing cluster with the full history rebuilt from raw data and live data on a paid RPC. Every data check passes. Nothing is in production |
| Status | COMPLETE on the testing cluster. Production rollout NOT STARTED (needs Anand) |
| Last updated | 2026-11-29 |
| Code | `TrenchersAI/solana-terminal` branch `feat/hood-v3` (green, synced with `dev`), image `ff6825071f62`; frontend `trenchers_fe` branch `hood-v3-fe` |
| Evidence | `evidence/rebuild-final-2026-11-28/` (rebuild, checks, reconcile, load tests), `evidence/rebuild-2026-11-25/RESULTS.md`, `review/REVIEW-*.md`, `MASTER-TRACKER.md` |
| Rules learned | `../DATA_ENGINEERING_RULES.md` |

Labels: MEASURED = from the cluster or a CI run. ESTIMATE = derived.

## 1. Verified (MEASURED)

| Area | Result |
|---|---|
| Rebuild from raw (history + live range) | 128 folders, blocks 0 to 125,206,299; balances, registry, prices and 408,660,584 trades in 33 min; token state with cohorts and liquidity in 10 min (32 vCPU ClickHouse, 16 vCPU workers, Premium P50 disk) |
| Trades stored vs decoded | 408,760,614 = 408,760,614 (final sample run) |
| Duplicates | 0 |
| Bars, hourly bars, trader totals | Equal to trades |
| Token state vs recount | 2,233,286 of 2,233,286 (full run, 271 skipped as moving); 500 of 500 in the final sample |
| Holders vs balances | 2,233,194 equal, 0 mismatch (full run) |
| Launch naming | `unknown` launchpad 83,114 to 66,680; new: pools-instant 60,293, long-xyz 37,947, clanker 16,154, letscash 11,540, klik 7,251; every Flap token has a launch |
| Historic cohorts | 11.7 M cohort members; sniper and bundler known for 2.23 M tokens, insider for 832,493 |
| Unknown is never zero | Unknown liquidity with a value: 558,335 to 0 (W9, W11, one-time update) |
| Routers as traders | 0 |
| Raw data in ClickHouse | `robinhood_raw` blocks 0 to 125,335,419 contiguous; the live range equals the live raw tables (blocks, logs, transactions, content hash) |
| Live | Runs on the paid RPC from block 125,206,300; contiguous, no duplicates across hand-overs, restarts and image switches; live push OFF by Anand (switch in the Secret) |
| Metadata worker | Multicall3: about 5,000 tokens a minute (was about 200) |
| Read API | 14 routes on the new database; `/board` and candles fixed; 55 of 63 sample calls 200, the 8 x 404 are dev-tokens/funding for tokens with no known creator |
| Load test (in cluster, 24 CPU ClickHouse) | 0 errors at 10, 50, 100, 200 users; 388 requests/s at 200 users; every route p99 under about 130 ms (holders, open, top-traders were 1.5 s before W10) |
| Live push (paid socket, 50 min on 2026-11-25) | about 0.3 ms socket to Redis, 0 frames dropped, 0 reconnects |
| Reviews | Four independent reviews; every finding fixed or justified in writing |
| CI | Branch build with the real ClickHouse job green after every merge batch |

## 2. Accepted or by design

| Item | Why |
|---|---|
| 12,053 curve trades unpriced (0.03%) | Their quote token had no market yet; the chain gives no price |
| 51,948 curve trades on 10 look-alike factories left unplaced | Their code differs from Pons V2 (checked with `eth_getCode`); counting them would be wrong data |
| v3/v4 liquidity shown as unknown | Open product decision DN-12 (section 4) |
| Some test ideas not written | Listed in W4/Z10 status; each needs a change to an existing test |

## 3. Not done yet

| Item | Needs |
|---|---|
| Live push 6 h reliability and recovery tests (socket drop, Redis outage) | The live push switched on (Anand switched it off 2026-11-27) |
| Production | Merge `feat/hood-v3` into `dev` then `main`, a production ClickHouse (tests ran on 25.3.8, production is 24.8: see `docs/architecture/robinhood-v3/18-rollout-runbook.md`), the alert rules wired, Anand's approval |
| Move raw data to Blob and drop `robinhood_raw` | Anand's word that the decoding is final (decision D11) |
| Disk tier P50 to P20 | Can be lowered now (about $8 a day, ESTIMATE) |

## 4. Decisions for Anand

| Id | Question | Evidence |
|---|---|---|
| DN-12 | Show v3/v4 liquidity from the pool's virtual reserves? | On sampled v3 pools the virtual reserves were 0.0003 to 191 times the tokens the pool holds; until decided the API shows unknown |
| Live push | Turn it back on to run the 6 h test? | Switch: `ST_EVM_FOLD_LIVE` in Secret `evm-fold-secrets` |
| `pulse_evm` | Drop the old 1.1 GiB database? | Comparison done: all 8.3 M old trades present in the new one |
| Rollout | Start the production plan? | `18-rollout-runbook.md` |
