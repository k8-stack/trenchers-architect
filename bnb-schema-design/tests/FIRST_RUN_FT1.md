# First BNB run on ft-1

- Purpose: evidence log of the first BNB fold + API run on the testing cluster.
- Summary: fold and API running on ft-1 at 94c41de1a4 since 2026-11-26 00:32; caught up to the head at 10 rps; integrity checks pass; trade capture low until on-demand discovery (B13).
- Status: IN PROGRESS
- Owner session: main (2026-11-25)
- Last updated: 2026-11-25
- Sources: kubectl on ~/.kube/hood-testing, ns ft-1; k8s/testing/bnb/ at 94c41de1a4
- Open questions: none
- Next actions: deploy bnb-fold and bnb-api, then the data checks

## Steps and evidence

| Step | When (IST) | Evidence | Result |
|---|---|---|---|
| Schema applied (`k8s/testing/bnb/migrate.sh ft-1`) at 94c41de1a4 | 22:29 | `system.tables` in `bnb`: 25 tables, 7 views; `bnb.quote_assets` 7 rows (MEASURED) | PASS |
| Image build | 00:2x | build-images run 45660150751 success | PASS |
| Deploy bnb-fold + bnb-api (dry-run server, then apply) | 00:31 | 2 Deployments, 1 Service created | PASS |
| Schedule bnb-fold | 00:33 | node ft1evm at 97% CPU requested, pool at max size; request lowered 500m -> 80m (limit 2 CPU kept) | PASS (workaround) |
| Chain check at start | 00:32 | log: chain=bnb chain_id=56 db=bnb; lease taken | PASS |
| Blocks contiguous, once | 00:36 | 420 rows, 420 distinct, span 420 (MEASURED) | PASS |
| block_ms known | 00:36 | 420/420 | PASS |
| Trades no duplicate key | 00:36 | 66 trades, 66 distinct (block, log_index) | PASS |
| Checkpoint hash present | 00:36 | 0 empty/zero hashes | PASS |
| API liveness | 00:37 | /livez 200 | PASS |
| Catch up at 5 rps | 00:37 | lag 443 after ~3 min (2 calls/block x 2.22 blocks/s = 4.4 rps just to keep pace) | FAIL |
| Catch up at 10 rps | 00:40-00:41 | lag 79 -> 24 -> 9 over 60 s; 0 RPC WARN/ERROR in 5 min; Ready 1/1 | PASS |
| Trade capture | 00:36 | 66 trades in 420 blocks vs census ~146 per 5-block window: unknown pools ignored (RUN-01) | FAIL -> B13 |
| Roll to 9b16f3b2bf (discovery, router list v2, review fixes): stop fold, migrate 0003+0004, start | 01:25 | resumed next_window=135714385 = last stored 135714384 + 1 (no gap); hashes_held=1; registry 201 tokens / 179 pools; quote_assets still 7 rows; 7 MVs present | PASS |
| Discovery at 3 rps on the fold URL | 01:27-01:29 | 36 trades/window; 54 pools discovered; lag 237 and growing (windows wait for lookups) | FAIL (throughput) |
| Discovery on publicnode at 10 rps | 01:30-01:35 | lag 575 -> 829 peak -> 751; pools discovered 280 -> 1,058 with 3,964 calls; last minute +3.1 blocks/s vs chain 2.22; 17,505 trades in 5 min = 54/window and rising | PASS (catching up) |
| Unknown relays | 00:42 | 9 WARN 'curve trade beneficiary not on router list' in 5 min | OPEN -> router classification task |

## Data checks at the head (2026-11-26 01:50 IST, after lag fell to 138 at 01:49)

Queries: tests/bnb_checks.sql, bnb_checks2.sql, bnb_checks3.sql. Roll block (image 9b16f3b2bf): 135714385.

| ID | Check | Result | Verdict |
|---|---|---|---|
| C1 | 0 duplicate (block, log_index) in trades | 58,721 rows, 58,721 distinct | PASS |
| C2 | candles_1m carry exactly the trade count | 58,721 = 58,721 | PASS |
| C3 | token_trader_stats buys+sells = trades | 58,721 = 58,721 | PASS |
| C4 | token_state.trades = recount from trades, every traded token | 0 mismatches of 1,708 tokens | PASS |
| C5 | No known router as trader | before roll 250 of 9,085 (old image, router list v1); after roll 0 of 50,814 | PASS on current code |
| C6 | No priced source with USD 0 | 0 bad; 8,225 unpriced (source none), 33,581 peg, 17,335 onchain | PASS |
| C7 | Unpriced candle never shows USD | before roll 211 of 1,360 (rows predate column priced_trades); after roll 0 of 10,209 | PASS on current code |
| C8 | Blocks contiguous, once | 10,700 = distinct = span | PASS |
| C9 | Venue mix vs census | pancake-v3 39% (40), pancake-v2 33% (31), infinity-cl 17% (13), uniswap-v3 7% (8), uniswap v4 0.4% (5: B13-01 unresolvable), flap 1.3%, four-meme 0.2% | PASS except v4 |
| C10 | Not-tracked rule on API for a discovered token (0x9b8e...eea1) | overview holders null, holders count null (good); holder list returns partial balance_raw (bad); overview last_price_quote 0.0 with trades present (unknown as zero, bad); high_market_cap_usd set while high_price_usd null (inconsistent) | FAIL -> B16 |

## Cold start from an EMPTY bnb database (image b702b0d429: B15 batched discovery, B16, B17; enrich worker on)

Started 02:31:29 IST 2026-11-26 after DROP DATABASE bnb + migrate (our own test db; earlier evidence kept above).

| Time | Lag (blocks) | Pools discovered | Discovery calls |
|---|---|---|---|
| 02:31 | start (empty registry) | 0 | 0 |
| 02:43 | 1,386 | 1,521 | 5,948 |
| 02:48 | 1,674 (peak) | 2,075 | 7,935 |
| 02:57 | 962 | 2,903 | 11,012 |
| 03:06 | 309 | 3,676 | 13,936 |
| 03:09 | 89 (Ready) | 3,894 | 14,778 |

Verdict: a cold start with no registry reaches the head in about 38 minutes (MEASURED). The bound is the discovery RPC budget (about 8 calls/s on publicnode, about 3.8 calls per pool), not the fold. With a backfilled registry this phase disappears. Accepted as AL-03.

## Data checks on the fresh database (03:10-03:15 IST, at the head)

Queries: tests/bnb_checks4.sql, tests/cap.sql.

| ID | Check | Result | Verdict |
|---|---|---|---|
| C1 | No duplicate trade keys | 69,183 = 69,183 distinct | PASS |
| C2 | candles_1m carry the trade count | 69,183 = 69,183 | PASS |
| C3 | trader stats carry the trade count | 69,183 = 69,183 | PASS |
| C4 | token_state.trades = recount | 0 mismatches of 1,948 tokens | PASS |
| C5 | No known router as trader | 0 of 69,183 | PASS |
| C6 | No priced source with USD 0 | 0 bad; 1,288 unpriced (none) | PASS |
| C7 | Unpriced candle never shows USD | 0 bad; 268 unpriced candles of 16,169 | PASS |
| C8 | Blocks contiguous, once | 5,540 = distinct = span | PASS |
| C9 | Capture: swap-family logs vs trades, last 100 blocks | 1,492 swap logs (Pancake v3 542, v2-style 483, Infinity CL manager 261, v4 manager 117, Uniswap v3 89) -> 1,131 trades = 76%; remainder most likely quote-quote pools (price observations, not trades) | MEASURED; quote-quote share not yet proven |

Note on the census: it estimated ~146 swaps per 5-block window as a daily average from a 1-in-60 sample; this 100-block window holds ~75 swap logs per window at 21:30 UTC. Time of day is the likely reason; a 24 h count is needed before comparing.

## C10 again (API on a discovered token, image b702b0d429) and enrich (C11)

Token: BTCB 0x7130d2a12b9bcbfae4f2634d864a1ee1ce3ead9c (discovered).

| Field | Value | Verdict |
|---|---|---|
| holders count, holder rows balance/pct/rank | null, null; cohort_reason 10 (not tracked) | PASS (RUN-04 fixed) |
| last_price_quote | 108.79 (BTC/BNB is about 109) | PASS (RUN-05 fixed) |
| last_price_usd | null while market_cap_usd = 3.94e9 | FAIL (inconsistent) |
| high_price_usd | 63,572 (BTC trades far above this) | SUSPECT |
| decimals, supply | null, although token_meta has decimals 18, decimals_known 1, supply_known 1 | FAIL (read does not use token_meta) |
| C11 enrich | 1,171 token_meta rows settled, all decimals_known and supply_known; 1,948 tokens have trades | coverage gap |

## Live push (phase 8), first measurement (03:14-03:17 IST, image b702b0d429)

Setup: ST_EVM_FOLD_LIVE=1, ST_EVM_FOLD_WSS_URL=wss://bsc-rpc.publicnode.com, channel bnbv3:pulse:events on ft-1 redis-0.
Script: tests/live_latency_sub.py (raw RESP subscriber via port-forward; latency = receive time - frame block_time_ms).

| Measure | Value |
|---|---|
| Frames in 180 s | 17,420 (terminal_trade 4,051; bar 4,557; stats 4,064; metadata_update 4,381; cohort_update 315; new 52) |
| Latency min / p50 / p90 / p99 / max | 2.58 / 4.34 / 5.57 / 6.58 / 7.09 s |

Caveat: block_time_ms in frames is whole seconds x 1000, so these figures are 0-1 s high (average ~0.5 s). Even so the floor is ~2 s, which means the frame leaves the fold about 4-9 blocks after its block. Verdict: FAIL against L13 ("publish at once from the socket"). Investigation: B19.

## Overnight soak (2026-11-26 02:31 -> 11:16 IST, image b702b0d429, live push on)

| Check | Value (MEASURED 11:16) | Verdict |
|---|---|---|
| Blocks contiguous, once | 70,290 rows = span 70,290 (about 8.8 h at 0.45 s) | PASS |
| Trades stored | 1,214,405 | - |
| Enrich coverage (RUN-12) | 10,497 token_meta rows for 10,573 tokens; 68 traded tokens still without meta | PASS (it was a backlog) |
| Pods | bnb-fold, bnb-api, bnb-enrich 1/1, 0 restarts, 8 h | PASS |

The laptop rebooted around 11:10; the cluster lane was not affected.

## Live push after B19 (2026-11-26 11:38-11:41 IST, image 21356ce98a)

Same script (tests/live_latency_sub.py), 180 s, channel bnbv3:pulse:events. Frames now carry the header milliTimestamp.

| Measure | Before B19 (image b702b0d429) | After B19 |
|---|---|---|
| Frames in 180 s | 17,420 | 16,752 (terminal_trade 3,549; bar 3,927; stats 3,549; metadata_update 3,549; trader_update 2,178) |
| Latency min | 2.58 s | 0.21 s |
| p50 | 4.34 s | 0.47 s |
| p90 | 5.57 s | 0.78 s |
| p99 | 6.58 s | 1.40 s |
| max | 7.09 s | 1.62 s |

Verdict: PASS against the B19 target (p50 under 1 s, about one block at 0.45 s). trader_update frames show the pending-trader-then-update flow (L13).

## API re-check after the 11:36 roll (image 21356ce98a)

| Item | Result | Verdict |
|---|---|---|
| BTCB overview | decimals 18; supply 65,301; last 108.88 BNB = $60,643; market cap $3.96e9 (= supply x price); ATH $93,745 (>= last); holders null | PASS (consistent; BNB/USD not checked against an outside price) |
| /bsc/board?limit=3 | ClickHouse error 181 "Storage MergeTree doesn't support FINAL" | FAIL -> B20 |

## Phase 11 test 1: hard kill of the fold (2026-11-26)

| Step | Evidence | Verdict |
|---|---|---|
| Baseline 11:58:20 | blocks 75,840 contiguous; trades 1,341,142 distinct; candles and trader stats = trades | PASS |
| Force-delete pod 11:58:24 (image 21356ce98a) | new pod took the lease, resumed next_window=135798610 with hashes_held=1 | - |
| After restart | NO window committed for 22+ min; no "window in doubt" line; head socket healthy (3,332 headers, 0 reconnects); health said halted:false stalled:false; lag frozen at 143 | FAIL (FAIL-01, FAIL-02) |
| Plain restart, same image | stops again at next_window=135798610, 0 commits in 4 min | FAIL (deterministic, not caused by the kill) |
| Same window on image b702b0d429 (last night) | "window in doubt ... rows=539" within 4 s, then window 135798610 committed (102 trades) | PASS -> regression in commits after b702b0d429 |

Saved log of the hung pod: tests/hang_after_kill_2026-11-26.log. Lane left on b702b0d429 until B21 lands.

## Phase 11 test 1 again, on image 43595b2c22 (B21 fix)

| Step | Evidence | Verdict |
|---|---|---|
| Roll to 43595b2c22 (13:10) | resumed next_window=135808425; window in doubt settled (1,855 balance rows); window committed ~2 s after start (127 trades) | PASS |
| Baseline 13:11:43 | blocks 85,715 contiguous; trades 1,571,013 distinct; candles and trader stats = trades | PASS |
| Force-delete the fold pod | first window committed 32 s after the kill (includes pod start) | PASS |
| After 13:12:48 | blocks 85,770 = distinct = span; trades 1,572,350 distinct; candles and trader stats = trades | PASS |

## Phase 11 test 2: RPC outage (2026-11-26, image 43595b2c22)

| Step | Evidence | Verdict |
|---|---|---|
| 13:13:03 point ST_EVM_FOLD_HTTP_URL at https://rpc-outage-test.invalid | the env change restarts the pod (Recreate) | - |
| During the outage | pod in CrashLoopBackOff, 47 restarts in 3 h 40 min; each start logs `ERROR evm-fold stopped error=eth_chainId at startup ... error sending request` | PARTIAL: fails loudly and safely (no writes, no bad data), but a start-up RPC error exits instead of retrying with backoff; the mid-run stall path was NOT exercised because changing the URL restarts the pod |
| Outage length | 3 h 41 min (planned 2 min; the operator session went idle; operator error) | - |
| 16:54:11 restore the real URL | first window committed 14 s later; resumed next_window=135808595 = where it stopped; hashes_held=1 | PASS |
| Backlog at restore | head 135838170: about 29,600 blocks (3.7 h) to catch up | catch-up rate being measured |

## RUN-10: what happens to every v2/v3 swap log (2026-11-26 ~17:00 IST, 150 blocks, query tests/run10.sql)

| Outcome | Logs | Share |
|---|---|---|
| Became a trade | 2,463 | 61.9% |
| Quote-quote pool (WBNB/USDT style, no traded token; price observation only) | 990 | 24.9% |
| Pool not registered (non-venue factory, rejected, unresolvable, or not yet discovered) | 527 | 13.2% |
| Registered pool, no trade | 1 | <0.1% |

Sample taken while the fold was catching up after the RPC outage. Quote-quote is confirmed as the main reason (by design). The 13% unregistered share is re-checked at the head (RUN-14).

## Catch-up speed after the 3.7 h outage (2026-11-26)

| RPC cap (bsc-dataseed) | Fold speed | Net gain vs chain (2.22 blocks/s) | Backlog clear time | RPC errors |
|---|---|---|---|---|
| 10 calls/s, batch 5 (16:56-17:07) | 3.55 blocks/s | 1.33 blocks/s | ~6 h | none seen |
| 16 calls/s, batch 8 (17:09-17:14) | 4.6 blocks/s | ~2.4 blocks/s | ~3.2 h | 0 WARN/ERROR from RPC in 6 min (only 44 AL-02 router warnings) |

## Phase 11 test 3: Redis unreachable for the fold (2026-11-26, image 43595b2c22)

| Step | Evidence | Verdict |
|---|---|---|
| 17:16:07 REDIS_URL on bnb-fold set to redis://redis-outage-test.invalid:6379 (our fold only; shared redis-0 untouched) | pod restarted | - |
| During (3 min) | 134 windows committed in 170 s; no crash; 0 restarts | PASS: commits do not depend on Redis |
| During | NO WARN/ERROR about Redis in the fold log (only AL-02 router warnings) | FAIL-05: a Redis outage is invisible in logs |
| 17:19:23 restore | operator error: `kubectl set env REDIS_URL-` removed the secret-backed variable too; the fold then logged "ST_EVM_FOLD_LIVE is on but ... publishes NOTHING missing=REDIS_URL" (correct, loud) | - |
| 17:21 re-add REDIS_URL from secret trenchers-secrets | "live publisher connected"; bnbv3:pulse:events 1,870 lines in 5 s | PASS |
| Integrity after | blocks 91,545 = distinct = span; trades 1,708,954 distinct; candles and trader stats = trades | PASS |

## Phase 11 test 4: ClickHouse writes refused (2026-11-26, image 43595b2c22)

| Step | Evidence | Verdict |
|---|---|---|
| Baseline 17:27:41 | blocks 93,305; trades 1,749,861; all four checks PASS | PASS |
| 17:27:45 ST_EVM_CH_PASSWORD on bnb-fold set to a wrong value (our deployment only; shared ClickHouse untouched) | pod restarts | - |
| During (3 min) | CrashLoopBackOff, 4 restarts; one clear ERROR "ClickHouse query failed (403 Forbidden): Code 516 Authentication failed"; nothing written | PASS (fails loud and safe); same start-up exit pattern as FAIL-03 |
| 17:30:50 `kubectl rollout undo` | ST_EVM_CH_PASSWORD back to secretKeyRef evm-clickhouse (exact previous spec) | PASS |
| Recovery | first window committed 7 s after the undo | PASS |
| After 17:31:28 | blocks 93,370 = distinct = span; trades 1,751,151 distinct; candles and trader stats = trades | PASS |

Not exercised: ClickHouse failing while the process is already running (changing the setting restarts the pod). The fold's window retry and dedup tokens are covered by the ClickHouse CI tests (B05A, B21, B22).

## Final image fbe9232e97 on ft-1 (2026-11-26 22:25 IST; B22, RV2A-D)

| Check | Result | Verdict |
|---|---|---|
| Restart | first window 13 s after the roll; resumed at next_window 135882265 (head 135882287: caught up); live publisher connected | PASS |
| Integrity | blocks 159,610 = distinct = span; trades 3,165,513 distinct; candles and trader stats = trades | PASS |
| USD sources, last 2,000 blocks | peg 24,357; onchain 13,950; none 1,976 (5%) | PASS (unpriced stays unknown) |
| /bsc/board | answers rows (RUN-13) | PASS |
| BTCB overview | decimals 18; supply 65,301; last $60,540; market cap $3.95e9; holders null; launch_block null (discovered) | PASS |
| BTCB high_price_usd | $468,331 (7.7x price): set by a v3-fork BTCB/WBNB pool 0xfda4...14a5 at 846 BNB/BTCB (real ~110) in block 135861114; next highs from a thin BUSD pancake-v3 pool (0x3694...1523) at $93,745 | FAIL (RUN-15) |

## Re-tests on the final image fbe9232e97 (22:28-22:40 IST)

| Test | Evidence | Verdict |
|---|---|---|
| RPC outage again (B22) | 2.5 min with an unreachable URL: 0 restarts, livez 200, readyz 503; WARN "node cannot be reached for eth_chainId at startup; not ready, trying again" with backoff up to 60 s; rollout undo -> first commit 8 s; integrity: blocks 160,375 = distinct = span, trades 3,181,174 distinct, candles and trader stats = trades | PASS (FAIL-03 verified) |
| Clock check | laptop NTP-synced (matches google/cloudflare); chain head milliTimestamp is ~0.46 s AHEAD of wall clock, so laptop-measured latency reads ~0.4 s low | note |
| Duplicate live trades (tests/live_dup_sub.py, 90 s) | 3,623 terminal_trade frames = 3,623 unique trades; 0 duplicates | PASS |
| Live latency (first seen) | p50 -0.41 s (skew), p90 3.20 s, p99 5.16 s; morning (B19) was p90 0.78 / p99 1.40 | FAIL: tail regressed (LIVE-03) |
| Live stage metrics | block-to-socket average 0.23 s for logs (9,894), 0.13 s for heads; evm_live_frames_late_total 1,506 of 7,912 trade frames (19%); dropped / taken back / duplicate / gaps all 0 | the delay is inside the fold, not the node |

## Final image e0cf8f2495 (B23, B24) on ft-1, 23:13-23:25 IST

| Check | Result | Verdict |
|---|---|---|
| Roll + migration 0007 | price_eligible column present; 7 MVs; first commit 14 s; lag 9 at the end | PASS |
| Integrity | blocks 166,780 = distinct = span; trades 3,290,814 distinct; candles and trader stats = trades | PASS |
| Live duplicates (180 s) | 5,774 frames = 5,774 unique | PASS |
| Live latency | p50 0.40 s, p90 4.04 s, p99 5.36 s; late 1,205 of 5,825 trade frames (20.7%) | FAIL (B24 did not remove the tail) |
| Which trades are late (tests/live_late_sample.py, 60 s: 694 late of 2,615) | always-late tokens trade on flap (667), pancake-infinity-cl (320), uniswap v4 (40); always-on-time tokens on pancake-v3 (1,983), pancake-v2 (987), uniswap-v3 (281) | cause: the live path decodes only v2/v3-style swaps from the socket (B19); curve and pool-manager venues go out only at reconcile -> B25 |
| BTCB high_price_usd | still $468,331 | FAIL: B23 stops new thin-pool prints but did not recompute stored highs -> B26 |
| Board | 5 rows | PASS |

## Final image c8c8e00022 (B25, B26) on ft-1, 2026-11-27 00:01-00:08 IST

| Check | Result | Verdict |
|---|---|---|
| Roll | first commit 10 s; lag 4 at the end | PASS |
| Live latency (180 s, first seen) | p50 0.32 s, p90 0.63 s, p99 1.23 s; 5,033 frames = 5,033 unique trades | PASS |
| Late trade frames (metrics delta) | 38 late of 5,067 trade frames = 0.75% (was 20.7%) | PASS (LIVE-03 fixed by B25) |
| Integrity | blocks 173,010 = distinct = span; trades 3,384,277 distinct; candles and trader stats = trades | PASS |
| BTCB high | high_price_usd still $468,331; high_market_cap_usd $30.6e9: B26 falls back to the stored high when no trade qualifies | FAIL -> B27 |

## Why BTCB has no qualifying market (2026-11-27 00:26, query from status/B27.json)

token_state for BTCB: liquidity_market = pancake-v3 BTCB/WBNB pool 0x62edaf2a...013b (19,619 trades), liquidity_quote_raw 207,231e18 WBNB (far above the USD 10,000 floor), liquidity_known = 0, graduation_market none. Trades by market: USDT pool 0x247f5188...f442 20,640, the WBNB pool 19,619, USDT pool 0x46cf1cf8...a7c4 10,492. Cause: the liquidity value is read but the known flag stays 0 for this v3 pool, so no BTCB trade is price-eligible and after B27 its highs read null (safe, but a deep token should have highs) -> B28.

## Final image 5010e2153e (B27, B28) on ft-1, 2026-11-27 01:00-01:08 IST

| Check | Result | Verdict |
|---|---|---|
| Roll | first commit 14 s | PASS |
| BTCB token_state | liquidity_known 1 (v3 liquidity market) | PASS (RUN-16) |
| BTCB eligible trades, last 500 blocks | 42 eligible of 96 (the rest are thin pools) | PASS |
| BTCB overview | last $60,666.60; high $61,430.92 (>= last); market cap $3.96e9; high market cap $4.01e9 | PASS (RUN-15: was $468,331 / $30.6e9) |
| Integrity | blocks 180,760 = distinct = span; trades 3,507,374 distinct; candles and trader stats = trades | PASS |
| Live (120 s) | p50 0.32 s, p90 0.56 s, p99 1.01 s; 4,560 frames = 4,560 unique | PASS |

## Final green image be2a219b76 (B28 + FIX10; integration run 45892027530) on ft-1, 2026-11-27 02:48-02:56 IST

| Check | Result | Verdict |
|---|---|---|
| Roll | 3 pods 1/1; first commit 14 s | PASS |
| Integrity | blocks 195,010 = distinct = span; trades 3,690,134 distinct; candles and trader stats = trades (3,690,196, queried a moment later) | PASS |
| Health | lag 4, halted false, stalled false | PASS |
| BTCB | last $60,860; high $61,431; market cap $3.97e9; holders null | PASS |
| Board | 5 rows | PASS |
| Live (120 s) | p50 0.29 s, p90 0.67 s, p99 1.28 s; 3,184 frames = 3,184 unique | PASS |

## BNB raw history load into clickhouse-bnb (2026-11-27, D14)

| Step | Result | Evidence |
|---|---|---|
| Capacity | node pool ft1chbnb, 1 x Standard_E64ps_v6 (63.26 vCPU, 502 GiB allocatable); clickhouse-bnb 25.3.8 in ns bnb, 2 TiB Premium SSD | evidence/raw-load/clickhouse-bnb.yaml |
| Blob access | named collection bnb_blob (container read+list SAS, expires 2026-12-08), mounted from Secret bnb-blob-nc | read of bsc/v1/pools/meta.json |
| State files | 8,668 fetched by clickhouse-bnb in 15 s; 25 truncated in Blob, 27 stale (BLOB-01) | - |
| Job list | built from the 54 manifests (swaps excluded): 24,660 jobs, 264 zero-row parts skipped; expected = doc totals EXACTLY: 2,571,060,559 logs, 1,352,947,623 tx, 599,314,604 blocks | evidence/raw-load/jobs.tsv(.gz), jobs.tsv.expected.json |
| Loader | 8 shard Jobs x 12 parallel INSERTs, dedup token per job, ledger bnb_raw.loaded, restartPolicy Never | evidence/raw-load/loader.sh, loader-job-*.yaml |
| Throughput | ~2.3M rows/s, Blob-read bound (~175 MB/s); node CPU 1-8% | LOAD-01 |
| Load result (13:09:45-13:43) | 8 shard Jobs Complete, 0 FAILED, 0 retries; ledger 24,660 folders unique; rows = expected for every folder: logs 2,571,060,559, tx 1,352,947,623, blocks 599,314,604 (= doc exactly); about 33 min | bnb_raw.loaded |
| Dedup (OPTIMIZE FINAL per partition, 13:45-14:16; logs partitions 7, 8, 11 re-run) | after merge: transactions 700,380,150 = distinct keys (640,256,045 rich rows kept), blocks 91,680,468 = distinct; logs FINAL 2,566,718,542 = distinct (about 4.3M cross-pass repeats removed, doc 8.3); 261 GiB -> 194 GiB | queries in this section |
| Seed boundaries (doc 3.2, 8.6), 97 chunks | poolswaps rows at or past seed.to: 0; poolswaps_g* rows below seed.to: 0 | evidence/raw-load/seedcheck.sql |
| Right-size (14:26-14:58) | data copied 2 TiB -> 512 GiB disk (18,729 files = 18,729; 275.41 GB vs 275.41 GB, 3.5 MB directory metadata difference); clickhouse-bnb on pool ft1chbnbsm (1 x Standard_D2ps_v6, 2 vCPU, 8 GB, Base's small settings); counts on the small node: logs 2,566,718,542, tx 700,380,150, blocks 91,680,468, ledger 24,660 / 4,523,322,786 = before; disk 191G used of 503G; 2 TiB PVC and E64 pool ft1chbnb deleted | evidence/raw-load/clickhouse-bnb.small.yaml, disk-copy.yaml |
