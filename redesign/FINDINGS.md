# Findings Ledger: Realtime / Data-Path Redesign

**Started:** 2026-09-24
**Owner:** Anand. Maintained during the redesign program (`00-plan.md`).
**Purpose:** ONE place for every defect, gap and unknown found while studying the data path.
Phase documents (`01-source.md`, ...) explain the system; this file tracks what is wrong with it.

---

## How to use this file

- **Record, do not fix.** Per `00-plan.md` §6, a finding is written here and left alone
  until Phase 10 decides what to do with it.
  **Exception (Anand, 2026-09-24):** the plan-item-4.5 findings are being fixed now under `fix-01-restart-and-heal.md`;
  their rows carry the fix PR.
- **One ID per finding, never reused.** `F-NNN`, next free number at the bottom of the table.
- **Only true findings** (Anand, 2026-09-30; `00-plan.md` §6 rule 5). A finding is a defect whose claim is verified:
  CONFIRMED (code AND production/chain) or INFERRED only where the code itself plainly shows the defect. Every such defect is
  recorded the moment it is shown; "by design", "rare" or "later" are not reasons to skip one. An observation not yet shown to be
  wrong (uninvestigated counter, a number that moved, a guessed cause, intended design) goes to the phase document's "Open
  unknowns", not here. See R-006 for the fifteen items removed on 2026-09-30.
- **Every finding carries its evidence**: `file:line` at a named commit for code, the exact query and its result for production.
- **Same turn:** FINDINGS.md, TELEMETRY.md, the phase document and the `00-plan.md` Progress line are updated together.
- **Status labels** (from `00-plan.md` §2):
  - **CONFIRMED**: read in code AND seen in production (or proven against the chain).
  - **INFERRED**: read in code or implied by data, not directly observed.
  - **UNKNOWN**: a question we could not answer, and why.
- **Severity:** `S1` users/bots get wrong data or money is at risk · `S2` silent data loss or a guarantee that
  is fiction · `S3` observability that lies or a blind spot · `S4` cost, performance, or hygiene.
- When a finding is proven wrong, mark it **RETRACTED** with the reason. Never delete it.
- **Ownership lives in Linear.** Each finding's Linear issue, assignee and state are in "Linear tracking" (near the end);
  when a finding gets an issue or changes owner, update its row there.

**Code references** are at `solana-terminal` commit **`58625438f`** (what prod `st-indexerd` runs,
verified from the live pod image on 2026-09-23 and again on 2026-09-24).
**`dev` is far ahead of prod:** on 2026-09-24 `origin/dev` (`ec2dc8c55`) differed from `58625438f` by ~7,900 lines in
`laser.rs`, the ClickHouse writer, `metrics.rs` and `daemon_metrics.rs` alone. Every finding that telemetry or a fix
touches is re-checked on `dev` first (done for F-016, F-020, F-021, F-031, F-037, F-039: all still present on dev).

---

## Summary

| ID | Sev | Status | Phase | Finding |
|---|---|---|---|---|
| F-001 | S1 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **FIXED by the confirmation gate (TRE-6086, live 2026-10-08, flagless since 2026-10-16); prod check 2026-10-23 (`1fbc17121`): T7 0 rows on each of 7 days, SQL re-check 1,548 skipped slots / 25.1 h → 0 rows; pre-2026-10-08 rows remain (issue 3 phase 5 / issue 12)** | 1 | ~370 phantom trades/day stored from forked-out (skipped) slots · **Re-observed 2026-10-03:** 100 consecutive stored slots 452,876,500-599 vs `getBlocks`: 100/100 on chain, 0 phantom; 10-min window chain 2,266 blocks (no skipped slots), ours 2,261 slots, the 5 empty ones had no trades on our venues; `ingest_breaks`/`shed_ranges` 0 rows |
| F-002 | S1 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Phantom trades reach users live, bots, candles, daily stats and trader PnL; no commitment gate anywhere |
| F-003 | S1 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Paper bots opened positions on a trade that never happened (slot 449693763) |
| F-004 | S2 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Cluster of paper-bot exits in the 10s after phantom trades (22 vs 5 baseline) |
| F-005 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL** · **re-check 2026-10-23 (botd `1fbc17121`; data = pre-cutover prod `bynujapzlohulagszxoe` frozen 10-22 10:22Z, 7 d to the freeze): DONE for frame-driven legs**: signal buys 588/588 stamped; all 74 NULL buys are manual (`rationale.manual=true`, `slot IS NULL`); sells 704/855, every NULL is a documented frame-less path (manual 83, write_off 11, timer stale_profit 30 / dead_token 9 / max_hold 1, heartbeat re-arm 17: stop_loss 9, exit_tier 6, exit_tier_final 1, dev_dump 1); chain getBlocks: 0 of 1,197/1,259 live trigger slots skipped (OQ-S33); residual = product decision on heartbeat exits (2.1 % of live sells, OQ-S34) · TRE-5278 handed to Anand 2026-10-23 (batch 04) | 1 | A live bot trade does not record which signal triggered it; fork impact on real money cannot be audited |
| F-006 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: T7 now counts phantoms in skipped slots hourly; J7 recount unchanged and still blind | 1 | J7 phantom recount is structurally blind to skipped slots |
| F-007 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | J1 slot audit reports forked slots as "missing rows" (the opposite of the truth) |
| F-008 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: gap_queue / restart_gap / some slot_missing_rows now close; phantom_finalized, recount_delta and parity kinds still 100% open | 1 | Nothing ever closes an `ingest_breaks` row: 100% `open` over 7 days |
| F-009 | S2 | UNKNOWN · **prod check 2026-10-03 (`200010ba4`): DONE**: explained: J7 recount replay/landed ~99.5% (was 67%); T17 measures live loss continuously | 1 | `recount_delta`: 6.81M expected vs 4.54M landed in 7 days, unexplained |
| F-010 | S2 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **prod check 2026-10-23 (`1fbc17121`): NOT_DONE, needs Anand**: `st_indexer_stream_provider_active`=0, no `LASERSTREAM_FALLBACK_*` on the deploy or in `trenchers-secrets`, boot WARN at 12:42:35Z; failover code is stream-A ONLY (B/T/slot-status/wallet-tracker primary-only); hand steps + Option A (Helius `ams`, same key, manifest-only) / Option B (Alchemy PAYG, new secret) in TRE-5283 comment 2026-10-23 14:06Z | 1 | No LaserStream failover provider in prod |
| F-011 | S2 | CONFIRMED · fix MERGED to dev #2712 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (RollingUpdate + handover resume; 16/16 deploys 09-25..10-02 resumed with 0 slots uncovered, `pulse.ingest_breaks` restart_gap rows); "not in prod" above is superseded | 1 | Every indexer deploy is a guaranteed ingest gap (`Recreate`, 1 replica) |
| F-012 | S2 | CONFIRMED · fix MERGED to dev #2712 (deploys) + #2724 (crashes, flag off) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: deploys resume from handover (16/16, 0 slots), crashes from the live frontier (`ST_RESUME_FROM_FRONTIER=1` live, so "flag off" above is superseded; 09-29 18:01Z crash `resumed_from_frontier`, 152-slot band healed: 38 inserted / 9,144 present). `ST_RESUME_FROM_SLOT=0` stays pinned (superseded). fix-01 Step 5 pre-checks still unchecked (open question in "Not yet proven, from the 2026-10-03 live-data sweep") | 1 | `ST_RESUME_FROM_SLOT=0` pinned in prod (resume disabled); loss per restart not yet measured |
| F-013 | S2 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: ft-1 `ST_TEE_ENDPOINT` still `http://10.224.0.100:50052` while the prod pod is now 10.224.0.101 (stale); ft-1 st-indexerd scaled to 0 (dormant); the Linear Cancel is not a fix | 1 | ft-1 consumes the prod tee through a hard-coded prod pod IP |
| F-014 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Staging (other image) and ft-1 depend on the prod tee; one prod rollout takes down all three |
| F-015 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: exposure answered: svc `st-indexerd` `loadBalancerSourceRanges` = Cloudflare IPv4 ranges only (15 CIDRs); still type LoadBalancer with public IP 4.182.101.29 | 1 | `st-indexerd` exposed on a public Azure LoadBalancer; lockdown UNKNOWN |
| F-016 | S2 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **prod re-check 2026-10-23 (`1fbc17121`): NOT_DONE, worse (a 1,067/h); needs Anand: design A/B/C in TRE-5289** | 1 | Stream A is fully re-subscribed every 2s (~43k/day); the code claims the set "never flaps" |
| F-017 | S2 | UNKNOWN · **prod check 2026-10-03 (`200010ba4`): DONE**: settled: T5 shows no swap-loss signal (gaps ≤500 ms after a filter write 1/24 vs frames 17,214/209,608) | 1 | Whether a full-replacement filter swap drops or duplicates frames |
| F-018 | S2 | INFERRED · **prod check 2026-10-03 (`200010ba4`): CANCEL** | 1→2 | DLMM (12.6M tx/day delivered) and DAMM v1 have stored zero trades since 2026-09-21 |
| F-019 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | `pulse.trades.venue` is the token's brand, not the executing program |
| F-020 | S3 | CONFIRMED · **measured 2026-09-30 (T3): 61 live out-of-order fills in 6.65h (~9/h, 8.9e-6 of 6.85M live fills), 58 of them `multi_mint` (router, lane 0)** · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Cross-lane reorder: the same token's trades can be applied out of order across two lanes (card price guarded by design; frequency unmeasured → T3) |
| F-021 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Lane 0 is a hotspot (all router/no-mint traffic pinned there) |
| F-022 | S4 | CONFIRMED · **measured in prod 2026-09-28 (T6)** · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Every transaction runs all 17 venue parsers (not 13); no program-presence gate: ~1,248 tx/s x 17 = 21.2k parser calls/s, **96.7% find nothing** (20.5k/s `empty` vs 0.7k/s `matched`) |
| F-023 | S3 | UNKNOWN · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Recurring ~500ms runtime stalls ("event loop lag: 1s tick overshot"); cause unknown |
| F-024 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): DONE**: lag now attributable (T1 p99: ingest 2,478 ms = BlockMeta delivery 1.81 s + queue wait 34.5 ms) | 1 | Ingest lag (p99 11.5s, p99.9 54s) cannot be split into Helius vs us: no socket-arrival timestamp |
| F-025 | S4 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Protobuf decode runs on one recv task per stream: the first ceiling at higher volume |
| F-026 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: mostly fixed; one test doc comment still claims every transaction is pinned to lane 0 | 1 | Stale comments claim transactions are pinned to lane 0; they are hash-routed |
| F-027 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | `trades.ingest_time` is ClickHouse batch-insert time (5s batches), unusable for ordering or latency |
| F-028 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1→5 | Paper-sell rows store a non-slot number in `bot_trades.slot` · **Re-observed 2026-10-03:** LIVE sells too: 1,432/1,432 live sells in 7 d have `slot > 1e12` (`bot_engine.rs:13128 slot: Some(sell_epoch)`), live buys 1,142/1,150 real slots (8 NULL), paper sells 224,001/224,001; chain gives the true slot (sell `24Ycqm…` landed 452,876,821). A live sell cannot be tied to its slot from Postgres, so fork/phantom audits of live exits (F-005/F-160) are blind. Fix: landed slot in `slot`, epoch in a `sell_epoch` column · **Re-observed 2026-10-03 (Lane H):** also `fee_ledger`: 21,033 of 39,326 realised bot rows have `slot > 1e10` (nanosecond stamps, e.g. 1791017505502306999 for sig `45Qfkt…`, chain slot 452,885,214), all live; `fee_ledger.slot = bot_trades.slot` on 2,579/2,587 joined rows; 14 d `bot_trades` `slot > 1e10`: 373,986 paper sells + 2,886 live sells. 10/10 fee amounts verified on chain, so no money error; slot joins on sells are impossible |
| F-029 | S2 | CONFIRMED · **FIXED in prod 2026-09-27 16:48Z** by #2804 (not ours; F3 quote-base refusal) · residual: ~837k bad rows (30d) still in `pulse.trades` · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: 0 quote-mint rows since the fix; residual corrected to **1,752,210** rows (08-01..09-27), not ~837k (that was a 30-day window); cleanup decision open | 1→2 | Trades stored with a quote asset (USDC, USDT) as their TOKEN: not one row but 30k-90k/day (PumpSwap and DAMM v2), from at least 2026-08-29 until the fix |
| F-030 | S4 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Whole-DEX subscriptions (DLMM, Whirlpool) deliver millions of tx/day we mostly discard (~29% of Helius bill) |
| F-031 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): DONE**: drop path now counted (T10 emits in prod) | 1 | Tee server drops frames silently when a sink's outbound channel is full: no log, no metric |
| F-032 | S2 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL** · **prod check 2026-10-23 (`1fbc17121`): DONE**: fixed by st#3429 (staging tee sample 25 %, 2026-10-12 13:37Z): source `channel_full` 0 for the staging consumer on all 24 prod pods for 11 days (was 3.1-4.8 M/day); the loss was sink backpressure counted at `tee/server.rs:198` (F-031), never transit; caveat: a sampled sink's gap counter is structurally 0 (`client.rs:264`), the source counter is the reading · TRE-5305 handed to Anand 2026-10-23 (batch 04) | 1 | Staging lost ≥121,568 tee frames on 09-23 while prod logged zero drops |
| F-033 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: T10 sink metrics emit from staging; no alert rule on `tee_*` metrics yet | 1 | Tee consumer gap/restart counters exist only in WARN logs; no metric, no alert |
| F-034 | S2 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | The tee has no replay: every reconnect or drop is a permanent hole in staging/ft-1 (15 + 3 reconnects in 24h) |
| F-035 | S2 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Tee per-mint sampler forwards router txs whole, producing the partial cards it exists to prevent (dormant at 100%) |
| F-036 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Divergent hand-maintained quote-mint lists (tee allowlist has no USDT; lane router has it) |
| F-037 | S3 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1→5 | Board publisher busy-spins (µs cadence WARN flood) when its shutdown watch sender is dropped |
| F-038 | S3 | UNKNOWN · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Both tee sinks (staging + ft-1) disconnected at the same instant (09-23 14:45:20) with no prod restart |
| F-039 | S2 | CONFIRMED (code, re-checked at `0450a8009`) · effect UNMEASURED: T9 cannot separate it from F-153 (F-154) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **prod check 2026-10-23 (`1fbc17121`, batch 02): NOT_DONE, latent**: T9 `live>live` 0 and `committed>live` 0 in 24 h (5 pods); issue 1's overlay (`exact_counters.rs:2290-2330`) refused 1,014 live fills as Duplicate in 24 h, all in fork-retraction hours (INFERRED: canonical fork re-inclusions, same key/different slot); `PulseEvent::Trade` (`registry/mod.rs:16455,16692,25374`) and `update_signals` (`:13751`) still unconditional; fix needs a slot-aware design (TRE-5312 → Anand) | 1→3 | The registry has no signature dedup: any duplicate delivery double-counts the card and double-emits to users and bots |
| F-040 | S2 | UNKNOWN → **largely explained 2026-09-30: cross-venue band collisions (F-153)**, 3 of 3 samples · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: band-collision cause fixed by the distinct-band cutover (pin 452000000, live since 09-29): ~36/h (was ~1,000/h); residual ~13/h live/live UNKNOWN · **prod check 2026-10-23 (`1fbc17121`): EXPLAINED / closed as benign for F-040**: 24 h live/live 0, committed/live 0; all ~3,000 drops are gap_heal fork re-inclusions of one 10-22 event (114 keys, slots 460001452-455 abandoned per finalized chain; door kept the abandoned copy, `block_walk` re-delivered the real copy ~2x/h for 18 h); 30 d live/live == fork re-inclusions within_batch day by day except 84 stream redeliveries 10-13 19Z (card suppressed 4,124); collisions 0 in 30 d. Remaining defects belong to CH issue 3 (door rule G4, fail-open gate release) and F-039 (TRE-5313 comment 2026-10-23 14:12Z, assigned Anand) | 1 | ~1,000 duplicate trade keys/hour (up to 2.4k/h) reach the writer; origin unknown, so users/bots impact unknown |
| F-041 | S3 | INFERRED · **prod check 2026-10-03 (`200010ba4`): PARTIAL** · **DONE 2026-10-23 (`1fbc17121`, 5 boots/24 h)**: window still in-process, but restart replay no longer relies on it: R12 band (armed by the handover anchor), TRE-4220 committed probe, write-log KeyFiltered replay (issue 10), daily reconcile (issue 1); T13 non-live unjudged 0 on 5 boots, probe failures 0, 0 dup keys 20261021-23, mint_daily = raw 40/40 mints in both restart windows (461,401 and 938,812 trades); residual = first post-restart batch judged by the band only, 0 rows in 5 boots (OQ-S32) · TRE-5314 handed to Anand 2026-10-23 (batch 04) | 1→4 | The writer's 15-min dedup window is process memory: wiped on restart, so post-restart heal replays can double-fold the MVs |
| F-042 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: shared bands gone, three venues on typed helpers; other venues still hand-typed literals | 1→4 | `event_index` venue bands are hand-typed literals in 5 write paths, with 2 documented shared bands |
| F-043 | S2 | **FIXED for deploys** (prod 2026-09-25 13:54Z rolling handover: 0 slots lost, 7.3s pause; crash path = F-012, untested) · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: recording+healing LIVE (18 restart_gap rows 09-25..10-02, all resolved); the 09-22 hole was closed by backfill_scan on 09-26 but holds 762 PumpSwap fills vs ~8,000 in its neighbours (see F-229) | 1 | The 09-22 deploy lost a 256-slot hole (~13,000 trades); 40h later only 5 rows exist and no break row records it |
| F-044 | S2 | CONFIRMED · fix MERGED to dev #2724 · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: `st_indexer_watermark_slots_behind` 35, `pulse.watermark` row 1 = 452,891,302 at 2026-10-03 09:20Z | 1 | The durable watermark has been frozen at slot 442,293,660 since ≤09-09 (7.68M slots, ~35 days behind) while `updated_at` refreshes every sweep |
| F-045 | S2 | CONFIRMED · re-split: mostly policy (#2718), true loss ~0.04%; v1 blackout fix #2714 · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: live still loses real trades: healers inserted ~1,200 real-size rows live never stored in ~15.6h (T17); residual cause unknown · **prod check 2026-10-23 (`1fbc17121`, batch 02): ALREADY SOLVED**: J7 full-hour recount `missing_rows=3` (hour 10-21 22:00Z, 16,835 slots) and `missing_rows=6` (hour 10-23 01:00Z, 17,130 slots, 1.03 M rows), every flagged slot re-ingested `handed=0` (rows were still buffered in the writer) → 0 real trades lost in 2 of 2 sampled hours; `j7_recount ge_0.01` 7/24 h (was 275); current pod 4 real-size heal rows / 1.24 M live rows (0.0003 %); gap-queue read-back landed 2,740 rows/24 h of which 2,133 in a deploy band (ordinary-hour ≈ 0.003 %). PumpSwap registry→stored gap (6.79 M/24 h) fully counted by T70 (dust 6.76 M, cardless 34 k). Residual = F-216/F-217, removed by st#3214 (dev 10-09) + st#3401 (dev 10-12, main 10-13 via st#3449), both in `1fbc17121`. T17 `gap_replay` 62 k/24 h is a deploy-boundary hand-off artefact (writer boot-band probe dropped 62,638 of them, T13), not loss (TRE-5318 → Anand to mark Done) | 1 | Live misses ~2.2% of real (≥0.001 SOL) trades in an ordinary hour; only J7's one random hour/day is ever healed · **Re-observed 2026-10-03:** 3 chain blocks (452,876,000-002): 2 of ~68 known-pool non-dust PumpSwap fills absent from `trades` AND `trades_unpriced` (~3%), details F-217; the Registry → Stored PumpSwap gap is 5.9 M fills/day with no reason counter |
| F-046 | S2 | CONFIRMED · fix MERGED to dev #2718 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: one store rule LIVE in prod (heal_inserted dust buckets 0 on all lanes; store_rule_refused gap_heal dust 8,685 / live_refused 3,907 / side_pool 1,421 in ~15h); historic dust cleanup not run; "not in prod" above is superseded | 1→4 | Live and heal apply different dust rules: a healed hour gains ~40% more rows (94% sub-0.001 SOL), so aggregates differ between healed and unhealed hours |
| F-047 | S3 | CONFIRMED · fix MERGED to dev #2724 · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: PARTIAL in prod: scope walks 4.1/sweep (was 0.13); `catchup_overdue_cards{scope}` 36-446 over 09-29..10-03, never 0; sweeps budget=exhausted 1,867 / left 0 on the current pod · **prod check 2026-10-23 (`1fbc17121`, 7 d, all pods): DESIGN LIMIT, bounded**: scope lane spends its full 8-call cap every sweep (22,972-23,038 calls/day = 8 x 2,876; +23k estimate exact), 4.02 walks/sweep at 1.99 calls/walk vs ~4.5 demanded; overdue scope p50 192 / p90 298 / max 793 (boot), 0 in 0.05% of 5 m samples, 2 h minimum never above 276 (alert threshold 400, never fired in 7 d); stale scope mean 665; a scope card re-walks every ~2 h 25 min instead of 2 h; visible overdue p50 7. Decision to Anand (TRE-5320 comment 2026-10-23 14:07Z): accept / `CATCHUP_SCOPE_TX_BUDGET=10` (+5.8k calls/day) / `CATCHUP_SCOPE_COOLDOWN_SECS=10800` | 1 | Chain catch-up exhausts its budget every 30s sweep; its stale backlog (~140 visible / ~1,270 scope tokens) never shrinks |
| F-048 | S3 | **FIXED, verified in prod 2026-10-23 (`1fbc17121`)**: 0 breaker opens/24h (was 39 → 9), open 0.0% of 24h (was 16.3% → 12.1%), rebuild_failures deadline 60 / refused 0 per 24h (was ~100/h); #2724 live (deadline_fail_limit=10) and the lifetime post-write read deleted by TRE-6074 (st#3548, 10-16); 7d opens only under CH overload (10-16 cutover evening, 10-20/21 issue 7/9 load), none since 10-21 01:52Z; residual 15 s cuts on the 1% sampled / rollup-fallback raw read = TRE-6074 reopened item · TRE-5321 handed to Anand 2026-10-23 (batch 04) | 1→4 | Gap heal's counter-rebuild breaker keeps opening: "ClickHouse keeps failing the raise-only counter rebuild" |
| F-049 | S3 | UNKNOWN · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | Staging's indexer is unstable: 2 crashes (exit 1) in 47 min on 09-23 and 15 tee reconnects in 24h; cause undetermined |
| F-050 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | The tee's design premise "one Helius endpoint permits exactly ONE live subscription" is false (prod runs 3 at once; plan allows 100) |
| F-051 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: 130% of plan credits with 10.6 days left in the cycle (F-178) | 1 | Helius credits over pace: 68.6M of 200M used, projected 211.8M this cycle; RPC (62M credits, 60.5M requests) is the spender, not LaserStream |
| F-052 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED (fix-01 2a): requests now 3 CPU / 13824Mi, limit 7 / 20Gi; node …vmss000005 at 47% CPU / 55% mem requested; note: request is now below the ~17 GB working set | 1 | The indexer reserves ~2x what it uses (6 CPU / 26 GiB requested vs p99 3.0 CPU / peak 13.8 GiB), which is what blocks a second pod on its node |
| F-053 | S2 | **FIXED for deploys** (prod 2026-09-25 13:54Z rolling handover: 0 slots lost, 7.3s pause; crash path = F-012, untested) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod for deploys AND crashes: 18 restarts 09-25..10-02, 16 handovers 0 slots, 1 crash `resumed_from_frontier` (152-slot band healed), 1 first-boot 235-slot gap healed ("crash path untested" above is superseded) | 1 | 10 different indexer pods in 7 days: ~10 restarts/week, each a ~13k-trade hole (F-043), so ~130k trades/week lost to restarts alone |
| F-054 | — | **RETRACTED** · **prod check 2026-10-03 (`200010ba4`): CANCEL** | 1 | ~~The boot "restart gap replay" always computes a 0-slot gap~~ Wrong: its head is ClickHouse's max stored slot, and it worked as designed (see R-002) |
| F-055 | S3 | CONFIRMED · fix MERGED to dev #2712 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: RollingUpdate maxSurge 1; 16 handover takeovers 09-25..10-02; `handover_pause_ms` 96 on the current pod | 1 | A standby/leader-election mode already exists but a deploy can never use it (`Recreate`), and the old leader lets its lock EXPIRE instead of releasing it |
| F-056 | S4 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: test-only fix (both sweeping tests take a mutex); close once CI shows no further flakes | 1 | Room-ledger orphan-sweep test is flaky: shared process-global ledger under parallel tests |
| F-057 | S3 | CONFIRMED · FIXED, MERGED to dev #2712 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: IN PROD (`200010ba4`, handover default on); not observed (no band card-edge metric) | 1 | A handover resume band refused CPMM card edges: the deploy window's CPMM trades reached ClickHouse but not the cards |
| F-058 | S2 | CONFIRMED · fix MERGED to dev #2724; historic backfill switched on for prod in #2741 · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: queue LIVE, fresh gaps healed; backfill_scan ran (112 ranges / 28,406 slots resolved) but healed holes lack most PumpSwap fills (see F-229) | 1 | While the watermark's block-walk cursor is open no fresh gap is healed: 81 holes (27,590 slots) since 08-28 |
| F-059 | S2 | CONFIRMED (code) · fix MERGED to dev #2724 · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: `loss_floor_total` queued 3 / at_or_above_watermark 0; 28 loss_floor ranges resolved | 1 | Live loss floors at or above the watermark are consumed without effect: a live drop can be stepped over, never healed |
| F-060 | S4 | INFERRED · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED by #2755 (`absorb_live_queue`, `gap_heal.rs:936`): `absorb_refused{cursor=none}` 0-0.8/h per pod over 4d (current pod 7 in 15.6h) | 1 | The sub-30-slot absorb misses routinely, causing needless small gRPC replays |
| F-061 | S2 | CONFIRMED · stream-A watchdog (#2697) + alerts (#2713) IN PROD · **prod check 2026-10-03 (`200010ba4`): PARTIAL** (A watchdog fired once 09-28 21:19Z; B alert-only) · **prod check 2026-10-23 (`1fbc17121`): SOLVED AS FILED, residual handed to st#3845**: DoD met (watchdog on by default 15 s, `stream_enabled` a/b/t=1, 5 rules loaded ok); 14 d: silence stops 0, silent-but-open stalls A 0 / B 0 / T 0; the one non-deploy silence (10-18 17:12-17:21Z, all streams) was Helius "Project is suspended", error-ended, HeliusStreamSilent fired; B still has no timer arm (`holder_stream.rs:4288`), its 60 s heartbeat-guarded watchdog is in open st#3845 | 1 | A silent-but-open LaserStream is never resubscribed (no idle watchdog on A, B or the tee); 50s silent stall in prod 09-23 |
| F-062 | S2 | CONFIRMED · fix MERGED to dev #2713 · **prod check 2026-10-03 (`200010ba4`): DONE**: #2713 IN PROD; HeliusStreamASilent loaded (health ok, pager call); not yet fired | 1 | HeliusStreamSilent sums all streams: a stream-A-only death does not page |
| F-063 | S3 | **FIXED 2026-10-24** (st#3876 live in prod; the positive case rests on the promtool tests + the 7d backtest, no live all-venues outage has occurred since) · CONFIRMED · covered by #2713's per-stream alerts (MERGED to dev) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: the "covered by #2713" status above is WRONG: HeliusStreamA/BSilent key on `helius_stream_bytes_total`, which keeps flowing when BlockMeta arrives without transactions; StIndexerdVenueFeedFlatlined third clause unchanged in prod; needs the T5-based "BlockMeta but no transactions" rule · **Fix:** [st#3876](https://github.com/TrenchersAI/solana-terminal/pull/3876) (open → dev, 2026-10-23, batch 04): new rule `HeliusStreamABlockMetaOnly` (T78; trenchers.pager.symptoms, critical, pager: call, [3m], per pod: T5 `st_indexer_blockmeta_frames_total` rising, pod carried BlockMeta 3m ago, `st_stream_a_venue_tx_total` summed over every venue flat or absent); prod backtest 7d/22 pods/20,079 steps = 0 fires after fixing a takeover false positive (10-16 19:01:30Z); third clause of StIndexerdVenueFeedFlatlined deliberately unchanged (its one-venue job); promtool check + test green; hosted Greptile check passed (0 comments; agent read 5/5 on the app, not re-read via API); lint check red from dev-wide rustfmt drift in files the PR does not touch (st#3838/3835); **merged to dev 2026-10-24 13:08:50Z (6f1b43d96, merged by Anand)**; prod apply pending (dry-run `kubectl diff --server-side` 2026-10-24 13:10Z: adds only `HeliusStreamABlockMetaOnly`, 41 lines, nothing else drifts); promotion rides st#3906; **deployed by hand 2026-10-24 ~13:20Z (PrometheusRule generation 110); rules API 13:25:09Z: `HeliusStreamABlockMetaOnly` in trenchers.pager.symptoms, health ok, state inactive, 0 fires, expression empty on prod; inputs per 3m: 851 BlockMeta frames, 122,575 venue tx** · TRE-5336 handed to Anand 2026-10-23 | 1 | StIndexerdVenueFeedFlatlined cannot fire when every venue goes silent |
| F-064 | S3 | CONFIRMED · fix MERGED to dev #2713 · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: keepalive (790116ca6, #2713) IN PROD and in the staging consumer image d64fa25bd; staging sink connected=4 / stream_error=3 through prod rollouts; silent-vanish case not yet observed | 1 | The tee consumer had no keepalive: a vanished source pod hangs it forever |
| F-065 | S3 | CONFIRMED · partly, #2713 MERGED to dev (alert only; #2697's watchdog is stream-A only) · **prod check 2026-10-03 (`200010ba4`): DONE**: HeliusStreamBSilent IN PROD (health ok); detector gap closed; auto-resubscribe of B stays open under F-061 | 1 | Stream B has no dead-stream detector except 2h ClickHouse staleness |
| F-066 | S1 | CONFIRMED · fix **IN PROD 2026-09-26 10:37Z** (#2714 via #2778); no v1 graduation since the deploy yet to measure it on · **prod check 2026-10-03 (`200010ba4`): DONE**: FIX VERIFIED IN PROD: v1 graduates 09-29..10-02 06:00Z 280/280 with post-graduation DEX trades (161,397 trades) | 1 | v1 pump.fun graduates are blacked out on their own PumpSwap pool (159/234 v1 grads had 0 live rows in 3 days) |
| F-067 | S2 | CONFIRMED · code fix MERGED to dev #2724; historic rows not re-dated · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: code fix IN PROD (`gap_replay_block_time_total` block_meta 2,653,489 / wall_clock 0); historic rows still not re-dated (≥48,407 on 09-24) | 1→4 | gRPC replay healer stamps block_time = now() for non-pump venues: healed rows land in the wrong day/candle |
| F-068 | S2 | CONFIRMED · fix MERGED to dev #2724 · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: 7 stream_reset holes queued and resolved 09-26..10-02 (largest 1,441 slots, 09-28) | 1 | Helius "deployment restart" stream resets leave whole-slot holes only the daily J7 finds |
| F-069 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1 | PumpSwap park-and-replay rescue is inert (4.3M parked, 2 replayed, 1.04B no-op retries) |
| F-070 | S4 | CONFIRMED · fix MERGED to dev #2724 (was #2717) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: `handover_gap_slots` 0 on 16/16 handovers, = restart_gap rows | 1 | T12 handover-gap gauge read the highest stream slot, so a from_slot replay could show a phantom hole |
| F-071 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1→4 | Old mints' full-history reads cannot finish (slot-ordered trades, old partitions on Blob): 405 mints never rebuilt in 24h |
| F-072 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1→4 | Rollup disagrees with raw for ~2-3% of mints, recently written or not · **Re-observed 2026-10-03 (Lane G):** `WARN rollup and raw counter rebuilds disagree; the raw tuple is applied` 4 times in 10 min; `6iAj2oyw…` rollup exactly +2 buys / +718,040,720 lamports on five consecutive rebuilds (07:46-09:04Z), others +1/+1/+1/+6 |
| F-073 | S4 | INFERRED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 1→4 | A requeued touched mint is re-stamped "written recently" every sweep |
| F-074 | S4 | CONFIRMED · resolved, #2724 MERGED to dev · **prod check 2026-10-03 (`200010ba4`): DONE**: RESOLVED (single definition `clickhouse.rs:4903` @`200010ba4`, prod image) | 1 | #2708 and #2715 both add `PersistFrontier::confirmed_slot`: merging them breaks the build |
| F-075 | S4 | CONFIRMED · fix MERGED to dev #2724 · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: density pre-scan wrote off 358 dense legacy chunks (528,347 slots), 7,553 sparse ranges (77,861 slots) walked | 1→4 | The legacy block walk spent ~99% of its work re-reading present data (45 holes / 6k slots in 676k) |
| F-076 | S2 | CONFIRMED (code) · fix MERGED to dev #2712 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): DONE**: IN PROD (#2712 in `200010ba4`); loss floors queued and healed (28 resolved) | 1 | The legacy healer re-absorbs a loss floor near the tip in the same tick it regressed for it: the loss is never healed |
| F-077 | S3 | CONFIRMED (code) · fix MERGED to dev #2714 (2026-09-25; not in prod) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: IN PROD (#2714 in `200010ba4`); T32 superseded_total 0 over 14d | 1 | A venue-reconciler verdict read before a migration could land after it and overwrite the migration's venue |
| F-078 | S3 | CONFIRMED (code) · fix MERGED to dev #2740 + #2742 (5/5; not in prod) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: IN PROD (#2740+#2742 in `200010ba4`); unobservable race | 1 | The gap queue's read-back trusted a cached dust refusal after the writer had ACCEPTED a retry of the same key: a lost accepted copy marked the range healed over a missing trade |
| F-079 | S2 | **FIXED in prod 2026-09-26** (#2755: `absorb_refused` 276/h → 0; residual = F-088) · **prod check 2026-10-03 (`200010ba4`): DONE**: `absorb_refused{cursor=none}` 7 in ~15.6h (was 276/h) | 4 | After the legacy cursor is gone, the 10s watermark tracker refuses every advance >= 30 slots (`GAP_HEAL_MIN_GAP_SLOTS`), about 10s of chain, so each 30s sweep queues the last ~110 slots as a `fresh_gap` and gRPC-replays the live stream continuously |
| F-080 | S3 | fix LIVE in prod 2026-09-26 (#2755; unverified until a non-zero restart gap heals); the 09-25 13:12Z open row needs a one-off resolve · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod: 09-25 row resolved 09-26 11:04; 09-29 crash 152-slot gap healed and confirmed (38 inserted / 9,144 present); IndexerRestartGapUnhealed not fired since 09-26 10:54 | 4 | The restart-gap heal confirmation expects every handed-off row to land, but the store rule refuses dust/side-pool/quarantined rows, so the row never confirms (`heal_unconfirmed`) and stays `open` although the data is present |
| F-081 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 2 | The decode-drift monitor watches only the 10 launchpads; PumpSwap, DAMM v1/v2, DLMM, Whirlpool and CPMM are excluded on a stale rationale, so a DEX decoder can go dark with no signal |
| F-082 | S3 | CONFIRMED · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **prod check 2026-10-23 (`1fbc17121`): routing SOLVED (st#3257 live 10-09 17:31Z, receiver `slack-thread-bridge` → `#alert-and-monitering`); 402 still open ≥ 58 d on all 3 prod pods, needs Anand's billing/retire decision (TRE-5355 → Anand)** | 1 (4.7) | X API has returned 402 Payment Required for ≥30 days: X stats frozen or absent on every card, the alert has fired all month into GlitchTip only (tier=app → Slack `null`) |
| F-083 | S3 | CONFIRMED (effect) · cause CONFIRMED in code · **fix MERGED to dev [st#2768](https://github.com/TrenchersAI/solana-terminal/pull/2768)** 2026-09-26 06:34Z (Greptile 5/5; task CI green incl. both new tests); **IN PROD 2026-09-26 10:37:52Z** (dev→main #2778, `d7ed6bd4b`): `txs_undecodable` receiving rows again (3 DBC windows / 12 txs 10:40-10:42Z; 166 older DBC windows landed at the swap, likely the old pod's shutdown drain); re-label FIXED after 24h of steady windows · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (24h criterion met): `pulse.txs_undecodable` ~2,900 windows/day 09-27..10-02, newest window 16s old at 09:19Z | 2 | The decode-drift quarantine `pulse.txs_undecodable` has received no INSERT since the 2026-09-21 22:49 deploy: its inserter is left out of the small-table force-flush, so forensic rows and parser-fix redrives never land |
| F-084 | S2 | CONFIRMED · T44 live (10 of 18 watched) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 2 | The program-upgrade watcher covers only the 10 launchpads (not PumpSwap, DAMM v1/v2, DLMM, Whirlpool, CPMM, Raydium v4/CLMM), and its CRITICAL upgrade alert is `tier: app` → Slack `null`: pump.fun's ~09-22 upgrade paged nobody |
| F-085 | S3 | CONFIRMED (data) · user impact UNKNOWN beyond candles · **T43 live: `unknown` now <0.01% of committed rows (513 in 12h, 471 of them gap_heal) vs ~1.7% when found**; `venue_model` 3.4% of live rows remains · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: unknown decimals fixed (7 rows in 12h); assumed-width `venue_model` rows still ~1.7% of live rows, brand-keyed fallback table still there | 2 | 1.7% of stored trades (2.15M rows / 7d) carry `token_decimals = 0` (unknown sentinel), often for the same mint whose other rows carry its real width; consumers fall back to a hard-coded venue→decimals table (6, or 9 for boop/daos/printr/moonit/heaven), wrong for ~8% of DAMM v2 cases · **Re-observed 2026-10-03:** 76,321 rows today (1.2% of 6,325,259) with `token_decimals_known = 0`, all `token_decimals_source = 'venue_model'` decimals 6, LaunchLab family (stonkfun 50,989; raydium_launchpad 24,513; bonk 803; bonkers 5); heaven 6 rows (dec 9); moonit 5 rows `unknown`/0 |

| F-086 | S4 | **auditability FIXED in prod 2026-09-26 10:37Z** (dev→main #2778, `d7ed6bd4b`; not our change) · residual CONFIRMED · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: auditability in prod; residual re-measured 24h: quote_trust=outside stonkfun 15,335 / 301,147 (5.1%), raydium_launchpad 1,117 / 80,941 (1.4%), bonk 620 / 5,837 (10.6%) | 2 | LaunchLab non-SOL-quote trades stored a DERIVED SOL amount with no quote mint / raw quote amount (true on `3dfa8fa62`). Since the 10:37Z deploy rows carry `quote_mint`, `quote_amount_raw`, `quote_path`, `quote_trust`. Residual: 26 of 110 foreign-quote stonkfun rows in the first hour were priced at trust `outside` (thin or no book tier) |
| F-087 | S3 | CONFIRMED (chain + prod data) · **FIX VERIFIED IN PROD via T42** (#2830; 12h to 2026-09-30 07:00Z: 0 Mayhem trades priced on the 1B constant, 475k on the 2B floor) · **prod check 2026-10-03 (`200010ba4`): DONE**: re-verified on pod …xnq7j since 10-02 17:42Z: mayhem constant 0, mayhem_floor 98,945, resolved 755,616 | 2 | pump.fun Mayhem-mode tokens mint **2B**, not 1B, but on-curve pump.fun cards default to the 1B constant: 5,220 mayhem tokens/day (44% of them, 292k trades, 35k SOL volume) show a market cap HALF the real one during their first 24h |
| F-088 | S3 | **FIXED in prod 2026-09-26 11:47Z** (#2779: `fresh_gap` 0 after deploy) · **prod check 2026-10-03 (`200010ba4`): DONE**: `fresh_gap` 5 in ~15.6h, each recovered real missing rows | 4 | After #2755 the queue-mode sweep still measures the fresh gap against the RAW live tip while row 1 can only follow the durably flushed frontier: ~1 sweep in 4 queues ~43 slots as `fresh_gap` and replays it (~3% of the stream, was ~100% under F-079) |
| F-089 | S3 | **FIXED in prod** (#2779 + F-090's #2782/#2784): the walk runs every sweep and heals old-partition ranges · **prod check 2026-10-03 (`200010ba4`): DONE**: starvation fixed, backlog drained (backfill_scan 112/112, legacy 7,553 resolved + 358 written off); last legacy chunk (835 slots) idle since 10-02 23:49Z with IndexerGapQueueWalkStarved firing: separate stall, cause not established (open unknown, `fix-01-restart-and-heal.md`) | 4 | The gap queue heals ONE chunk per 30s sweep, newest first, so any steady replay-lane work starves the walk lane entirely (0 walk results in 21h; 617,109 slots incl. the 81 backfill holes untouched since 09-25 13:12Z); measured once it ran: ~3,000 slots/h, ~8.5 days for the backlog |
| F-090 | S3 | **FIXED in prod 2026-09-26 13:34Z** (#2782 + #2784): walk failures 33/17min → 0; parked chunks confirm and heal, no duplicate keys · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: barrier part FIXED in prod (0 not-confirmed-durable failures in 3d, parked chunks heal); open: walk still re-quarantines live-quarantined dust (walk_probe reads `pulse.trades` only, `gap_heal.rs:5885` @`200010ba4`) | 4 | Queue walk chunks on ranges older than 2 days never confirm: the one-shot writer barrier answers "not durable" while the rows sit in the old-partition lane (flush at 25k rows / 300s), and every retry re-sends ~200 rows the probe still calls missing; 33 failed / 2 healed in 17 min, no duplicates written |
| F-096 | S2 | CONFIRMED (chain + code + prod data) · **FIX VERIFIED IN PROD via T40c** (#2831; 12h to 2026-09-30 07:00Z: stonkfun 46 graduates, 46 `traded_1h`, 0 `dark_1h`) · metric T40 IN PR #2845 · **prod check 2026-10-03 (`200010ba4`): DONE**: re-verified: graduations 09-29..10-02 with post-graduation trades stonkfun 282/282, raydium_launchpad 85/88, bonk 6/6; T40 `dark_1h` 0 for all three | 2 | **LaunchLab graduates go dark.** Every LaunchLab-family graduation (stonkfun, bonk, raydium_launchpad; ~190/day) migrates to a new Raydium CPMM pool that we never learn: the migrate event carries no pool, the pool is created with `InitializeWithPermission` (no parser handles it), and CPMM is not on the firehose. Only 13 of 567 graduates (2.3%) have ANY stored trade afterwards; on chain they keep trading (samples: 2,380 / 3,009 / >4,738 txs after graduation, 0 stored) |
| F-091 | S4 | CONFIRMED · brand part **fixed on dev #2831**; v1 `raydium` label unchanged · T41 live: 55 DBC graduates corrected damm_v2 → pumpswap in 12h (65 confirmed); no v1 `raydium` correction seen yet · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: brand part IN PROD (#2831; 09-29..10-02 stonkfun 282, bonk 6, raydium_launchpad 88); v1 part NOT fixed: 280/280 v1 rows still `target_dex=raydium`, kept deliberately (`wire_target_dex`, `bin/st-indexerd.rs:11099-11119` @`200010ba4`) | 2 | `pulse.graduations` labels are wrong or lossy: pump.fun `v1` rows say `target_dex = raydium` but **518 of 518** (7d, 74/day) sit on PumpSwap; every LaunchLab-family graduation is stored as venue `raydium_launchpad` (1,289 of 1,330 are stonkfun), so brand is lost. `v2` → pumpswap is right (7,292 of 7,292) |
| F-092 | S4 | CONFIRMED (prod 2026-09-26) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED (measurement, #2790 in prod): `st_indexer_handover_freeze_ms` emits, 387 ms on pod …xnq7j | 4 | `st_indexer_handover_pause_ms` understates the consumer freeze on a deploy: it starts at the old leader's handover RECORD, written after its drain, while ingest and publishing stop at SIGTERM. 13:34Z deploy: SIGTERM 13:34:33.397, record 34.781 (drain 1.38 s), new first frame 42.42: true freeze ~9.0 s vs `pause_ms=7610`. Fix (measurement): `last_publish_ms` in the handover/cutover record, T36 (`fix-01-pr2c-design.md`). **IN PR #2790** (2c-0): `st_indexer_handover_freeze_ms` |
| F-093 | S4 | **FIXED in dev 2026-09-26 17:38Z (#2793)** · **prod check 2026-10-03 (`200010ba4`): DONE**: #2793 IN PROD: `TeeService.stopping` per server, no `TEE_SERVER_STOPPING` static | 4 | The T15 stop flag that tells `shutdown` from `client_gone` in `tee_sink_disconnects_total` was a process-global static (`TEE_SERVER_STOPPING`), set when a `serve` stops and cleared only when the next `serve` starts. In prod this is harmless (one server per process). In tests, a server stopped by one test made another test's hung-up consumer count as `shutdown`: `should_count_a_consumer_that_hung_up_as_client_gone` flaked on dev CI (09-26, left 0 right 1, run 36250846376). #2791 merged a wrong explanation (subscribe race; Greptile 1/5). Fix: the flag is per server (`TeeService.stopping`), plus a regression test. Also noted: **F-090 is used twice** (walk-chunk barrier here, LaunchLab graduates by another session); refer to the LaunchLab one as F-090b until renumbered |
| F-094 | S4 | **FIXED in PR #2844** (2c-1, not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2844 merged, in `200010ba4`; "not merged" above is superseded); guarded case (Break at shutdown peek) not yet exercised in a real deploy | 4 | The 2c-0 LaneBarrier gauge (`st_indexer_lane_blockmeta_slot{lane}`) advanced on a BlockMeta the handler never processed: `note_handler_call` updated it for every BlockMeta call, including one where the stream-A handler returned `Break` from its shutdown peek before touching the frame. Harmless as a gauge; wrong as P, which 2c-4 waits on and `indexer:progress` publishes (it would claim a slot applied that was not). Fix: the barrier (and the new LaneMark) advance only when the call returned `Continue` (`laser::note_lane_progress`) |
| F-095 | S4 | **handled in PR #2853** (2c-3, `feat/pr2c-3-join`, not merged): replayed AND measured (reconcile tail while shadowing + key-deduped takeover delta at the fallback; T38 `st_indexer_shadow_reconcile_rows_total`, `st_indexer_shadow_fallback_delta_rows`) · original: OPEN (design gap for 2c-3, found building 2c-1) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: handled in prod via #2861 (re-open of #2853, in `200010ba4`), flags on since 2026-09-29. T38 (6 cutovers 10-01..02): `st_indexer_cutover_card_divergence` 99/115/119/123/121/107 of 180; `shadow_fallback_delta_rows` 35/25/27/9 on 4 fallbacks; `shadow_reconcile_rows_total` 0. Card divergence cause unknown (open question, not attributed to F-095) | 4 | C (`committed_through`, the slot a 2c standby replays ClickHouse through before streaming from `C + 1`) cannot cover **parked PumpSwap fills**: a fill whose pool is not yet known is parked (`registry/pending_fills.rs`, TTL `ST_PUMPSWAP_DEFER_TTL_SECS` 120 s) and replayed with its ORIGINAL slot when the pool is learned, possibly after the lane's LaneMark for a later slot and so after C passed it. `pulse.trades` stays exact (the leader writes the row), but a standby that joined at C never applies it: one card-level divergence per such fill (T38's card fingerprint measures it). Clamping C below the oldest parked slot would pin C ~120 s behind (community pools park constantly), so 2c-1 does not; 2c-3 should either replay the CH delta `(C_join, N]` at go-live keyed by `DurableReplay` (skips shadow-applied keys) or accept and measure the divergence |

| F-097 | S3 | **fix built in PR #2846** (2c-2, `feat/pr2c-2-shadow`, not merged; design gap found building it) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (#2846, in `200010ba4`; flags on since 09-29); `shadow_suppressed_total` by site (4d max) transfers 12,337, slot_ledger 4,027, trade 4,027, pulse 4,239, writer 1,459, lane_mark 236, launch 21, dbc_curve_mirror 1; unrouted_quarantine / quote_price_log / holder_meta / holder_tx_feed / wallet_pub 0 | 4 | The 2c design's output gating (§3.2) switches outputs by the FRAME being applied, but three handler outputs are DEFERRED past their frame and would have escaped it: (a) a PumpSwap fill parked for an unknown pool (`registry/pending_fills.rs`) is replayed from a LATER call's BlockMeta drain, so a fill parked in Shadow and replayed after go-live would write its `pulse.trades` row and publish its tape/room/wallet frames a second time (the old leader already did); (b) the live `pulse.transfers` arm buffers a slot's rows until that slot's BlockMeta, so a row buffered by a Shadow transaction could be released into the real writer by a later Live BlockMeta (only 2c-3's writer floor N would stop it); (c) an expired parked fill writes its `Unrouted` quarantine row through a process-global ClickHouse sink from whichever call drops it. §3.2's table also lists only handle-bearing `StreamAHandlerDeps` fields and misses the handle-less sinks: the quote book's `pulse.quote_price_log`, `pulse.holder_book_meta` (`holder_meta_sticky`), the holder stream's tx feed, lane marks, the slot-ledger expected-row note, the own-fill stamp and pro-trader note inside the trade funnel, and the DBC curve config's shared Redis mirror (written by a task `dbc_curve_params::enqueue` spawns). Fix: each parked fill carries `parked_in_shadow` (replay re-enters Shadow with every handle off, drop writes no row), the transfers arm buffers nothing in Shadow, and every handle-less site checks the mode (st-indexerd.md "fix-01 PR 2c-2") |
| F-098 | S4 | **fix built in PR #2846** (2c-2, latent; nothing publishes from a standby today) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2846, in `200010ba4`); latent case not observable | 4 | `leader::fence_identity()` was registered only when the lock was WON, so on a standby it is `None`, which every fenced writer reads as the single-instance path: `fanout::live_fence` publishes UNFENCED, `candle_repair`'s `lease_held` answers true. Harmless today (no standby path publishes, candle repair starts after the lock), but the identity's own doc says bridges may start pre-lock and PR 2c-3 builds the frame path and bridges pre-lock, where one early publish would have gone out with no owner check. Fix: registered when contention starts (`run_until_leader`, before the first `SET NX`) |
| F-099 | **S2** | CONFIRMED · **measured in prod (T46, 12h to 2026-09-30 07:00Z)** · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** · **FIXED LIVE by st#3155 (emit_cpi recovery, cutover slot 454906857 ≈ 2026-10-09 15:20Z) · prod check 2026-10-23 (`1fbc17121`): live loss 0 (24 h: lost 48,089 pf + 20,015 ps, recovered{lane="live"} 48,089 + 20,015, mismatch 0); history before the cutover stays `tracked_with_gaps` (TRUNCATION_REFILL=0 permanent, Anand 2026-10-16)** | 2 | pump.fun and PumpSwap trades are read ONLY from transaction logs; on log-truncated transactions the `emit_cpi!` copies show **~70k trades/day never stored**: pump.fun 30,396 lost of 75,622 in 12h (40% of the trades in its truncated transactions, 9,644 tx), PumpSwap 4,667 of 49,699 (4,188 tx). The untruncated copy sits in the same transaction |
| F-100 | S3 | CONFIRMED (near-edge operation) · cause UNKNOWN · present on dev `b9c8a31d5` · metric T47 LIVE IN PROD since 2026-09-29 20:42Z (#2903) · **corrected 2026-09-29** · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 3 | The indexer runs at ~90% of its 20 GiB limit with the card count flat at its 600k cap: working set 8.4 GB at boot → 17.3 GB at 20h (+0.18 GB/h) → **~18.2-18.3 GB, flat, from ~32h to 46h** (`memory.current` 19.43 GB = 0.905 of the limit, 1.5 points under the 0.92 hard tier). The pressure-scaled evictor holds it there: `emergency` evictions 41 → **306**. The 09-28 "~23h to the limit" was a linear extrapolation that did not hold (see section). Nothing sizes the per-mint side maps, so the growth cannot be attributed · **Re-observed 2026-10-03:** `st_indexer_memory_current_bytes` 17.09 GB, `cgroup_usage_ratio` 0.796 of 20Gi, cards 600,087 / cap 600,000 · 2026-10-03: tracker capacity measured (F-230): ~20% of growth; the rest still unattributed. |
| F-101 | S2 | **fix built in PR #2853** (2c-3, `feat/pr2c-3-join`, not merged; design gap found building it) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod via #2861 (re-open of #2853); proven on 4 prod fallback takeovers 09-29..10-01 (handover_gap_slots 0) | 4 | Design §2.3 has the shadow subscribe "through the SAME `supervise_laserstream` the leader uses, band armed with `BootBand::arm_exact`". That supervisor's router writes PROCESS-GLOBAL socket state the leader owns: the resume floor (`resume::LAST_SEEN_SLOT` / `FIRST_SEEN_SLOT`), the slot-ledger socket leg (which seals `SlotExpected` rows), the reconnect-hole detector (`gap_queue`), T1/T5/T37 socket telemetry, and the process boot band. After a fallback takeover the leader's `from_slot` planner (`resume::plan_next`) anchors on `last_seen_slot` once it is non-zero, so it would have resubscribed from the shadow's TIP and silently skipped `(H, tip]`; `first_seen_slot > 0` would release the deferred lanes at once and corrupt T12's gap; an armed band stays "ever armed" (force-heal gating), and the shadow's socket leg would have sealed expected rows for slots the old leader owns. Fix: a shadow's router (`RouterSink.hold = Some`) touches none of them, never arms the band, and never calls `observe_stream_start` (st-indexerd.md "PR 2c-3") |
| F-102 | S3 | **fix built in PR #2853** (2c-3, design gap) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod via #2861; 4 prod fallbacks logged through=S, coverage_unknown=false, gap 0 | 4 | Design §2.6's abort row resumes the stream at `max(H, A) + 1` with `A` = the shadow's lane barrier. `A` is a MIN over lanes of handled BlockMeta: frames of slots `(A, S]` (S = the last slot the hold released) may already be partly applied, so `A + 1` would apply them twice on the cards (the registry has no signature dedup). And when `S > H` (the old leader lowered `H` below a loss), `(H, S]` is on the cards but maybe not in ClickHouse. Fix: coverage = `S` (the hold releases only a PREFIX of the socket order, and the lanes drain fully before the fold), resume at `max(H, S) + 1`, `(H, S]` handed to the healer (`shadow::fallback_loss_from`) |
| F-103 | S3 | **fix built in PR #2853** (2c-3, design gap; related to F-097) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod via #2861; `shadow_parked_fills_discarded_total` 291/355/147/300 on the 4 prod fallbacks 09-29..10-01 | 4 | PumpSwap fills parked in Shadow outlive a fallback takeover: their pool-learning frame may sit in the discarded hold (`(horizon, H]`), the old leader resolves and writes the row, the takeover delta applies it from ClickHouse (its key was never captured), and a later Live frame for the pool then replays the shadow's parked copy silenced: the fill counts twice on the card. Fix: the teardown drops every Shadow-parked fill (`PendingPumpswapFills::discard_shadow_parked`; today's handover never saw those frames either), counted on `st_indexer_shadow_parked_fills_discarded_total` |
| F-104 | S3 | OPEN (risk, unmeasured) · measure on ft-1 step 2 · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: prod 09-29..10-02 (10 shadow joins, deploy-window overlaps only): `shadow_broken_total` 0, handover_gap 0; sustained dual-stream measurement still not done | 4 | A shadowing standby opens a SECOND stream-A LaserStream connection on the same Helius key (and a second handler fabric) beside the leader. The daemon's own wallet-tracking comment says two connections on one provider token trip its per-token throttle and starve both with `lagged` drops; stream B/T already add connections today, so it may be fine, but nobody measured stream A twice. It also doubles stream-A billed bytes for the overlap (prod: replicas 1 + maxSurge 1, so the deploy window; ft-1/staging with 2 replicas: continuous). With F-100 (leader at ~17 GB of a 20 GiB limit) two full registries on one 30.55 GiB node leave little room. Read on ft-1 step 2 (1 h shadow): leader T1 lag, `st_indexer_stream_resubscribes_total`, both pods' working set |
| F-105 | S3 | OPEN (approximation, measure on ft-1 step 3) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: unchanged (25 ms quiet window); consumer tape loss around N not measured on the 6 real cutovers | 4 | Design §2.4 step 6 wants each live bridge's `published_through` ordinal; no bridge has one (they publish from registry broadcasts through `LivePublishFence`). 2c-4 waits for a 25 ms quiet window of `last_live_publish_ms` (bound 200 ms). A `<= N` frame a bridge still holds after that is fenced out at the transfer: bounded consumer loss (never a double). Read: rt-canary tape loss around N on ft-1; per-bridge ordinals are 2c-5 if it shows any |
| F-106 | S2 | **fix built in PR [#2894](https://github.com/TrenchersAI/solana-terminal/pull/2894)** (2c-5a, `feat/pr2c-5a-prelock`, not merged) · freeze < 1 s to be proven on ft-1 step 3 (`post_transfer_boot`, `handover_freeze_ms`) · original: OPEN (design gap; 2c-5) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (#2894 + #2981 + #2992, in `200010ba4`); `handover_freeze_ms` 656/463/335/164/387 on the 5 cutovers 10-01 16:01Z..10-02 17:45Z | 4 | 2c-3 moved only four frame-path objects pre-lock (enrichers, DBC resolver, MC reconciler); the leader's writer, bridges, deps, snapshot task and filter manager are still built AFTER the lock. So the 2c-4 go-live in place happens after the new leader's post-lock boot (T12 `leader_boot`, 3.9 s on 09-27 incl. schema ensure 1.2 s and takeover delta, which 2c-4 skips), and frames above N wait in the hold for it. Expected freeze ~3-6 s (vs ~9 s today, F-092), not the design's 0.55-0.75 s. Fix = the rest of §3.1 (construct pre-lock, output held until Live) |
| F-107 | S2 | **fix built in PR #2862** (2c-4, design correction; not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2862, in `200010ba4`); abort-after-proposal not yet seen in a real deploy | 4 | Design §2.6 row "no ack / barrier timeout" clears the lane gate and ceiling on abort. That doubles rows: frames above N skipped during steps 2-4 lower H to <= N, and once the gate is cleared the old pod's drain applies (and writes) queued frames above them, which the successor re-delivers from H + 1. 2c-4 keeps the gate and ceiling at N on abort (the pod is shutting down anyway) and caps the handover slot at N (`abort_handover_slot`) |
| F-108 | S3 | **fix built in PR #2862** (2c-4, not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2862, in `200010ba4`); lapse case not exercised (old-side cutover ~549 ms on 10-02 17:45Z) | 4 | The 3 s cutover lock (§2.4 step 1) is undone by any heartbeat refresh (PX 30 s every 5 s), and the protocol's own bounds (ack 300 ms + barrier 2.2 s at K=1 + mark 200 + bridge 200) exceed 3 s, so the lock could lapse before the transfer. 2c-4: a heartbeat PX override (`set_lock_ttl_override(3000)`) plus an owner-checked keepalive every 500 ms while the driver waits; the abort restores the lease |
| F-109 | S2 | **fix built in PR #2862** (2c-4, not merged) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (#2862, in `200010ba4`); 6 prod cutovers held_from=N+1 (or 0 held) | 4 | During the old leader's barrier its lane barrier (P) runs past N (skipped BlockMeta above N still advance it) and `indexer:progress` publishes it, so a shadow's horizon would release frames above N in Shadow (they are the successor's Live frames). 2c-4 caps the hold's horizon at N at the ack (`CutoverHold::freeze_at`, refuses if already past N) |
| F-110 | S3 | **fix built in PR [#2892](https://github.com/TrenchersAI/solana-terminal/pull/2892)** (2c-5b, not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: fix in prod (#2892 + #2941 F-157, in `200010ba4`); 10-01 05:08Z real DDL deploy correctly aborted_schema (older gate); current gate untested on a DDL deploy | 4 | No pending-ClickHouse-migration check before offering (design §3.1 "`schema_pending=false`", outcome `aborted_schema` reserved at 0). A cutover to a binary that carries new DDL runs it (schema ensure, post-lock) while the old pod's writer still drains `<= N`. **Fix (2c-5b):** the standby advertises a static schema identity in its `indexer:shadow` beat (build-time hash of `migrations/clickhouse/*` + production `persistence/clickhouse.rs`, comments/whitespace ignored, plus its `CH_*`/candle/PnL/ClickHouse-URL env); the old leader offers only on an equal identity AND its own ensure settled, else `aborted_schema` + today's path. Not the exact Verify-vs-`pulse.schema_fingerprint` check: a Verify pass on a standby is not read-only (`resolve_pin_proposal` INSERTs a missing slot pin). Conservative: any production edit to `clickhouse.rs` costs that deploy today's freeze. Residue: hand-applied live schema drift with identical binaries is not seen. With the fix no manual `ST_CUTOVER_2C=0` is needed for a migration deploy |
| F-111 | S3 | **fix built in PR #2864** (2c-4 review follow-up; not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2864, in `200010ba4`); skipped N+1 not yet seen at a cutover | 4 | Design §2.4's offer rule `held_from <= P + 1` and the ack check `held_from <= N + 1` refuse a healthy shadow whenever the chain skipped the next slot (no frame carries a skipped slot, so the oldest held frame is N + 2): a spurious not-offered/abort on a few percent of deploys. Contiguity is already guaranteed (the shadow never resubscribes; `shadowing` + `reconnects == 0`). `held_from` kept as telemetry only |
| F-112 | S2 | CONFIRMED · T48 in prod: a live room withholding its backlog is REFUTED (`{producing,ended_silent}` = 0 of 813/24 h). **Amended 2026-10-02 (`w1-g1-design.md`):** "room not live at subscribe" is the shape, not the cause — `/terminal/{mint}/open` creates the room at first paint for known mints; the wait is an EMPTY new room until its next trade (ingest gate drops 12.8 M un-roomed trades/day). The `quiet` population is an unmeasured mix of idle tokens (benign), rooms created at open, and opens that bypass `/open` (F1b). The canary's post-rotation 100 % misses are a separate, still-unexplained mechanism (see Open unknowns) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: rt_canary_tape_rows 24h checked 1,077,945 / missing 610 (0.057%); G1 fix only proposed | 5 | **A fresh subscribe loses the first ~15-45 s of a mint's trades.** Every row the live tape lost in 27 h was lost in the first two tape checks after the canary rotated onto a new mint, never in steady state. Prod counters: `rt_canary_tape_checks_total` complete **61,739** / truncated **2,336** / skipped 270 / error 0 / **missing 85**, and `rt_canary_tape_rows_total` checked **1,269,730** / **missing 2,278** (0.179%). Truncated is NOT the source: `main.rs:702` classifies `missing` ahead of `truncated`, and the unverifiable stretch is clipped out (`window.start = vouch`, `main.rs:676-679`) before counting, so all 2,278 rows were lost inside a window the canary could verify - genuine loss, not bookkeeping. Shape: rotation logs at `:49:04` hourly, misses only ever at `:49:34` and `:49:49` (4 h sample: 17:49 and 18:49 rotations, 8 episodes, 4 of them **100% missing** - `checked:22 missing:22`, `7/7`, `12/12`, `40/40` - the 15 s-later recheck partial - `93/91`, `21/20`, `32/30`, `31/23` - then clean until the next rotation). The indexer HAS the rows (the canary compares against them); the room/tape does not deliver them to a client that has just subscribed. **INFERRED (not proven): a real user opening a token page loses the same opening seconds of tape, silently - the tape simply starts late, no error is shown.** Plausibly the same subscribe-does-not-reach-the-indexer / room-not-yet-live gap as the interest-routing findings. Measurement to settle it: a subscribe-to-first-frame histogram plus rows-delivered-vs-indexed in the first 60 s of a subscription (T48, **IN PR [st#2876](https://github.com/TrenchersAI/solana-terminal/pull/2876)**, Greptile 5/5 + CI green on `ece468b64`, 2026-09-28; awaiting code-owner approval) |
| F-113 | S3 | CONFIRMED (code; prod pin present: `pulse.ingest_pins` `pumpswap_raw_index_from_slot = 450826000`) · **fix built in PR #2894** (2c-5a, not merged) · **prod check 2026-10-03 (`200010ba4`): FIXED_UNPROVEN**: FIXED in prod (#2894, in `200010ba4`); `prep_schema_passes_total{outcome=ready}` on every prod shadow; effect on card divergence unmeasured | 4 | **A shadow standby keys trades without the ClickHouse slot pins.** The pins (`EVENT_INDEX_BAND_CUTOVER`, `PUMPSWAP_RAW_INDEX_CUTOVER`) are process-wide OnceLocks installed only by `ensure_schema`, which a standby never ran before 2c-5a (the held writer skips it). A shadow therefore numbered PumpSwap fills by their kept position (and LaunchLab / DAMM v1 by the legacy bands, if that pin is ever set) while the rows the old leader wrote use the pinned numbering. The shadow captures its applied trade keys for dedup, and both the F-095 reconcile tail (every 15 s while shadowing) and the 2c-3 fallback takeover delta dedup by key, so a PumpSwap fill whose kept and raw positions differ (a tx with an unpriced or unproven fill before a kept one) is applied TWICE on the shadow's card, and survives into the new leader's registry at a cutover (card divergence, T38). Fix: the pre-lock schema pass runs on every shadow and installs the pins; the join waits for it (`ShadowCtl::pins_resolved`). Frequency of such txs: UNKNOWN (measure: `st_indexer_cutover_card_divergence` before/after on ft-1) |
| F-114 | S3 | CONFIRMED (code) · **fix built in PR #2894** (2c-5a, not merged) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (#2894, in `200010ba4`); post_transfer_boot 20/11/27 ms on 10-01 19:22Z, 10-02 13:35Z, 17:45Z | 4 | **2c-4's go-live waited up to 500 ms on the consumer freeze for the card-divergence measurement, and always the full 500 ms when slot N was skipped.** `measure_card_divergence` ran BEFORE `hold.go_live(N)` and polled until the shadow's lane barrier reached N; a skipped N has no BlockMeta, so the barrier can pass N only on BlockMeta(N + 1), which the hold keeps above N until the go-live: a guaranteed 500 ms of freeze on every cutover at a skipped slot (a few percent of slots), for a measurement. Fix: target the top of the released prefix when it is below N, bound 20 ms (`CARD_DIVERGENCE_WAIT_MAX`) |
| F-115 | S3 | INFERRED (code) · **mitigated in PR #2894** (2c-5a, not merged) (residual when the prep's seed failed) · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: mitigated in prod (#2894, in `200010ba4`); verified on 10-02 17:45Z cutover (holder_state ver jump ~2^34, old drain rows all below); residual (failed prep seed) open | 4 | **2c-4's new leader can issue holder-book versions below the old pod's in-flight ones.** The holder counter is a plain monotonic counter seeded from the persisted `max(ver)`. On today's handover the new leader seeds after the old one drained; after a 2c-4 transfer it seeds right away while the old pod is still draining rows stamped by its own counter, so a row the old writer lands after the read can outrank (or collide with) a version the new leader stamps for the same mint, and ReplacingMergeTree keeps the wrong one. Token-card versions are epoch-composed and safe. Fix: the pre-lock seed puts the counter `PRELOCK_HOLDER_VER_MARGIN` (2^34) above the persisted max, re-seeded at the ack. Residual: a prep whose seed failed falls back to the unmargined seed |
| F-116 | S4 | CONFIRMED (code) · **fix built in PR #2894** (2c-5a, not merged) · **prod check 2026-10-03 (`200010ba4`): DONE**: FIXED in prod (#2894, in `200010ba4`) | 4 | 2c-4's go-live joined the shadow driver task BEFORE releasing the hold: a Redis call in flight in the driver (progress read or heartbeat, each bounded at seconds) sat on the consumer freeze. The driver is now stopped before and joined after `hold.go_live(N)` (once live the hold ignores the horizon the driver sets) |
| F-117 | S4 | OPEN (risk, unmeasured) · **prod check 2026-10-03 (`200010ba4`): CANCEL**: measured in prod 10-01..02: `phase_ms{held_apply}` 9/3/41/48/66/5 ms on 6 cutovers, within the 50-150 ms budget; risk did not materialize (agent verdict CANCEL; not canceled in Linear, Anand's call) | 4 | The leader's boot spawns a one-shot "first warm oracle" `recompute_all_cards()` that fires on its first 500 ms tick when SOL/USD is already known, which after a cutover is always (the shadow had the price): a full-registry recompute starts on the ingest runtime at the go-live, concurrent with the held-frame apply. Read on ft-1 step 3: `phase_ms{phase="held_apply"}` against the ~50-150 ms budget; if it overruns, defer that task behind the first live publish |
| F-120 | S3 | CONFIRMED (prod, 3 days, 5 deploys) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: reconfirmed on the 2c path 09-29..10-02: `st_indexer_cutover_total` max 0 on all 12 pods despite 6 TRANSFERRED + 4 not-offered log lines; old-side phase_ms -1 everywhere; Loki twins live (cm loki-st-indexerd-cutover-rules) | 4 | **The OLD pod's T36 counters are unobservable in Prometheus.** It counts its cutover outcome (`aborted_*`, `transferred`, `new_died`) and the old-side `st_indexer_cutover_phase_ms` seconds before it exits, and st-indexerd is scraped every 30 s, so its last increments are almost never scraped. Proof on today's path, which has the same shape: `max_over_time(st_indexer_handover_total{namespace="trenchers",outcome=~"released\|written"}[3d])` = **0 on all 5 old pods** (`6d565b8b79-7m87k`, `879d695b8-cnqsq`, `8f7554b69-phh2v`, `77d4f88b57-qt6j2`, `84db8bd9d9-sl82w`), though each wrote and released a handover. So `IndexerCutoverNotTransferred` reliably sees only the new pod's `old_died`. 2c-5b adds Loki twins on the old pod's own outcome line (`IndexerCutoverNotTransferredLog`, `IndexerCutoverNewLeaderDiedLog`) and the runbook reads old-side phases from logs. Real fix (not built): stamp the outcome and phases into the `indexer:cutover` record (already has `transfer_ms`, `drained_ms`) and have the NEW pod export them, or a `preStop`/final-scrape pause |
| F-121 | S3 | CONFIRMED (repo manifests) · blocks ft-1 steps 2-4 · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: still true at `200010ba4` (`ft-extras.yaml:307-310`, staging `st-indexerd.yaml:20-22`); bypassed: 2c validated in prod instead of ft-1 (2026-09-29 decision) | 4 | **The ft template cannot run a cutover as spawned.** `k8s/testing/tenant/ft-extras.yaml` st-indexerd is `Recreate` / replicas 1 (no standby beside a leader), its ingest is the tee by ConfigMap (a tee consumer is never offered, design §6), ft-1 was last deployed from `anand/ws-v2` (no 2c code), and the data node (D4ps_v6, ~15 GiB usable) is sized for ONE indexer: requests clickhouse 7 Gi + st-indexerd 3.5 Gi + redis 1 Gi = 11.5 Gi, a second indexer adds 3.5 Gi (15 Gi, at the ceiling; limits 5 Gi each exceed it) and a full-firehose shadow on direct Helius doubles ingest CPU (F-104). A `CH_READ_ONLY` borrower tenant never advances C, so its standby cannot join (expected from the join rule, not measured). Before ft-1 step 2: own ClickHouse, `ST_INGEST_SOURCE=helius`, strategy patched to RollingUpdate (or replicas 2), and a larger data SKU or a smaller CH request. Staging has the same Recreate / tee blockers |

- (2026-10-02, `w1-g1-design.md` §3.1) rt-canary loses every tape row for ~15-45 s after each rotation on WARM top-20 rooms. Ruled out today: subscribe rejection (`rt_canary_subscribe_total{rejected}` = 0/7 d; unsubscribes first, `main.rs:382-387`), the 10 s grace (`TAPE_SUBSCRIBE_GRACE_SECS`), ws room conflation (7 frames/24 h), burst ceiling (28 rows/7 d, partial only). Leading HYPOTHESIS, unverified: first frames after subscribe carry tape rows with EMPTY signatures (F18) so `seen` never matches ClickHouse until live frames take over. Until settled, G4 cannot be read as user-facing loss.
- (2026-10-02) What `/terminal/{mint}/open` seeds into a room it just created (tape? traders? nothing?) — decides G1.2.
- (2026-10-02) Which FE paths open a terminal WITHOUT `/open` (deep link, embedded view) — the only population F1b/G1.3 fixes.
| F-122 | S3 | CONFIRMED (prod cards vs ClickHouse, 2026-09-29) · present on dev `b9c8a31d5` (dev #2858 fixes the AGE only) · metric T49 IN PR #2915 · **prod check 2026-10-03 (`200010ba4`): PARTIAL**: T49 IN PROD; only the AGE is fixed: re-adopted cards still thin (T49 below) | 3 | **An evicted card that trades again comes back with its market history at zero, and big histories are not rebuilt.** ~4,300 PumpSwap re-adoptions/day (`st_indexer_prior_existence_total{decision="readopted"}` 8,302 in 46.5h). The card is rebuilt from ONE fill (`tx_count 0`, `total_volume_sol 0`, `ath None`); identity comes back from `pulse.token_card`, counters and ATH do not. Of 13 re-adopted 1.5-2.5h earlier: 7 already evicted again, **5 still read `tx_count = 1`** against 3,485-78,050 real trades (e.g. `CXwc…pump`: card 1 trade / 0.005 SOL, ClickHouse 78,050 / 67,964 SOL, ATH = current MC), 1 repaired (a 152-trade history). The requested trade backfill is an RPC walk capped at 60 txs (`TRADE_BACKFILL_TX_BUDGET=60`) · **Re-observed 2026-10-03:** the age facet is 2,952 active mints drifted > 1 d (p50 275 h); the identity/creator/launchpad loss on re-adoption is F-208 |
| F-123 | S3 | CONFIRMED (disagreement) · which side is right UNKNOWN · compare-only, nothing heals or alerts · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 3 | **The card's holder count disagrees with the durable holder book by more than 10% on 39% of comparisons** (`st_indexer_holder_durable_count_divergence_total`, 46.5h: agree 3,467 · within 10% 59,504 · diverged 39,749). The check exists (`holder_reconciler.rs:812-826`, visible cards only) but is a soak signal for a future PR: no alert, no repair, no record of which mints. Caveat: a card whose live count is 0 is counted as diverged (`holder_reconciler.rs:821-825`), so part of the 39% may be "no live count yet" rather than disagreement · **Re-observed 2026-10-03:** settled by F-211: the durable book is the wrong side (sum > supply on 76/200 complete books; an 8,087× stale bootstrap row) · **2026-10-26:** st#3950 (TRE-7174 phase 2) sets `HOLDER_DURABLE_TRUST=off`; the divergence counter is only recorded while the durable client exists (`holder_reconciler.rs:1589`), so this signal goes flat once st#3950 is deployed. Re-arming it, and serving from the book, is TRE-8130 (blocked by TRE-5799 / F-211) |
| F-124 | S4 | CONFIRMED (code; one size live) · present on dev `b9c8a31d5` · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 3 | **Seven registry maps have no removal path and grow for the life of the process**: `bc_pda_cache`, `pumpswap_pools`, `pumpswap_pool_orientation`, `canonical_ps_pool_cache`, `proven_pumpswap_pools`, `closed_mints`, and since prod `0bd5c35d0` (2026-09-29, F-096 fix) `cpmm_graduation_pools` (`registry/mod.rs`, inserts only). The one sized live: `pumpswap_pools` 45,097 at 20h → 55,647 at 46.5h (~+400/h). Small per entry (~100 B), so a cost, not the F-100 cause; bounded today only by restarts |
| F-125 | S3 | CONFIRMED · metric T47 LIVE IN PROD since 2026-09-29 20:42Z (#2903) · **prod check 2026-10-03 (`200010ba4`): DONE**: MEASURED / CLOSED: T47 emits in prod (pod …xnq7j): 14 side-map series, column_entries new 355,249 / final_stretch 12,948 / migrated 49,411 (paged 417,608 of 600k cap), window points 20.88M / capacity 42.73M | 3 | **The in-RAM state is almost unsized**: 3 of ~30 long-lived registry structures have a Prometheus size metric (`card_count`, `durable_known_mints`, `cards_migrated`); the three column sizes exist only in the 5s `ingest health` log line; `windows`, `signals`, the holder ledger and every side map have none. So F-100 (memory near the limit with cards flat) cannot be attributed, and the paged-set-vs-cap margin (03-state §11, A-1) is invisible to alerts |
| F-126 | S3 | CONFIRMED (code: no merge rule, no check) · frequency UNKNOWN · present on dev `b9c8a31d5` · metric T50 IN PR #2915 · **prod check 2026-10-03 (`200010ba4`): NOT_DONE**: race proven real by T50 (~54k stale-price commits in 15.6h, almost all writer=other); frequency no longer UNKNOWN | 3 | **Card fields written by several writers resolve by last commit wins, and nothing checks the result.** Every writer clones the card, mutates the clone and puts the whole card back; the commit door re-merges counters, ATH, metadata, quote, anchor, market, fees and a few badges from the stored card, but NOT the price group (price, MC, reserves, liquidity, bonding %; protected only against a CREATE rebuild), `tier2.holder_count`/`top10`, `lp_burned`, `mint_revoked`, `freeze_revoked`, `dex_paid`, `total_fees_sol`, `tradeable_liquidity_sol`. For the price group alone there are at least 5 writers (live trade, `recompute_all_cards` on every SOL/USD move over all 600k cards, `flush_window_vols`, `handle_metadata`, `set_dex_real_supply`); a stale clone lands an older price beside a newer anchor and a visible card publishes it. The code accepts this as "self-healing on the next trade"; an idle token never gets one |
| F-127 | S3 | CONFIRMED (code + metrics) · present on dev `b9c8a31d5` · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 3 | **The card's trade counters, volume and ATH are never compared with `pulse.trades`.** The only correction, `set_cumulative_counters` (`registry/mod.rs:11155`, one caller `trade_backfill.rs:4731`), is raise-only, runs only for mints a backfill was asked for, and counts nothing about the gap it closed. So a card can disagree with ClickHouse indefinitely with no signal (F-122 is one measured case: 1 vs 78,050 trades) |
| F-132 | S3 | CONFIRMED (7 of 13 sampled mints) · **prod check 2026-10-03 (`200010ba4`): NOT_DONE** | 3 | A token whose card is evicted reads back with NO market data: `GET /pulse/token/{mint}` for 7 evicted re-adoptees returned `tx_count`, `ath_market_cap_usd`, `history_complete` = null (cold card from `pulse.token_card`, which holds identity only), although `pulse.trades` holds 259-17,546 of their trades · **Re-observed 2026-10-03:** 1,098 traded mints have no card at all (F-213); 4,050 have an `unknown` identity (F-208) |
| F-139 | S3 | CONFIRMED (ClickHouse + T41) · present on dev | 3 | **About half of DBC graduates trade on PumpSwap, but `pulse.graduations` says `meteora_damm_v2` for all of them, and the durable row is never corrected.** DBC graduations, 3h to 2026-09-29 ~19:15Z: 207 with no PumpSwap pool (155,574 DAMM/other pool trades, 0 PumpSwap) vs **193 with a PumpSwap pool (250,846 PumpSwap trades, 1,120 other)**. The RAM card is re-pointed later by the venue reconciler (T41, F-091 row: 55-68 corrections `damm_v2 → pumpswap`); the ClickHouse graduation row keeps the wrong target. Phase 2's "DBC → damm_v2 98.4% correct" measured whether a DAMM v2 pool EXISTS, not where the token trades |
| F-145 | S3 | CONFIRMED (prod: index vs rebuild from the same cards) · mechanism INFERRED (code) · present on dev `7ecaf8cca` · metric T51 IN PR #2915 | 3 | **The Final Stretch column index fills with ghost entries: 99.6% of it was stale before the 09-29 deploy.** The old pod's `final_stretch_by_progress` grew 696 (1h) → 31,025 (49h, ~600/h, never falling); the new pod rebuilt it from the SAME cards with the same filing rule (phase FinalStretch, < 7 days) and got **126**. Cause in code: an index entry is keyed `(bonding %, mint)` with no mint → key map, and every move removes using the card's CURRENT %; a dust trade changes a FinalStretch card's % without re-keying (`note_dust_trade`, `registry/mod.rs:10109-10114`), so the next trade's or the graduation's remove misses and the old entry stays. Ghosts count as "paged" (never evictable) and are read by the holder reconciler's visible set; the served About-to-Migrate page dedups · **Re-observed 2026-10-03:** still present at `200010ba4` (`note_dust_trade` `registry/mod.rs:10599-10604` changes the % with no re-key); T47 `st_indexer_column_entries{column="final_stretch"}` on pod `…xnq7j`: 1,315 → 13,063 in 14h (~840/h, monotone). |
| F-146 | S2 | **ROOT CAUSE FOUND, fix in PR #2911** (task CI green; prod 2026-09-29 18:00Z deploy, `IndexerPublishStalled` paged) | 4 | A failed leader-lock release at a deploy costs ~38 s of no pulse instead of ~4-8 s. SIGTERM 18:00:00.94; the old pod's drain took 6.6 s (5 s of it waiting on the `candle repair worker` lane, aborted); then `release_with_record` returned false (`leader lock no longer ours (expired or taken) or Redis failed: no handover record written, the lock lapses by TTL`, 18:00:07.59). The lock was NOT expired (TTL 30 s, heartbeat stopped at 18:00:00.96) and was not taken (the new pod got it only at ~18:00:26 by TTL expiry), so the script itself failed: a Redis error or its 2 s timeout. **Which one is unknown: the code folds every failure into one bool and logs none of them.** **Root cause (2026-09-30):** the heartbeat shared the handle's redis-rs `ConnectionManager`; Redis restarted 09-27 21:10Z, the heartbeat's refresh saw the broken pipe first, and `ConnectionManager::reconnect` spawns the new connection (and its I/O driver) with `tokio::spawn` on the CURRENT runtime = the heartbeat's private runtime (redis 0.27.6 `aio/connection_manager.rs` `reconnect` → `Runtime::spawn`). That runtime is dropped when the heartbeat stops at shutdown, so the release 7 s later ran on a dead connection, and its single attempt failed. Every pod that saw one Redis blip was exposed; so was the 2c cutover transfer (same connection, after the heartbeat stops). The successor then read `decision=Absent`, crash-resumed from a 27 s-old live frontier, went live 18:00:39 (152 slots healed by 18:01:14, 38 rows inserted; no data loss). Redis was at 95.4% of its 2.0 GB maxmemory (noeviction) at the time, 97% now and rising ~1%/day (not proven as the cause). Fix: log the release failure reason (not_owner / redis_error / timeout); retry the script; on failure still PEXPIRE our own lock to ~1 s so the standby is not held for the full 30 s TTL; bound the shutdown lanes (candle repair) so the drain stays short. The 2c cutover path does not cover this (flags were off) |
| F-147 | S3 | CONFIRMED (prod logs + ClickHouse) · cause UNKNOWN · present on dev | 3 | **The ClickHouse counter rebuild gives up on some mints, so their card counters stay stale indefinitely.** Prod `0bd5c35d0` logs `trade backfill: counter rebuild persistently failing (history too large for the per-query memory budget); backing off exponentially; counters stay stale ... fails=3 next_retry_secs=1200` for **15 distinct mints in 2.7h** after boot. The message blames size, but the failing set includes a 1-day-old mint with 6,370 trades (`HKCX…pump`) beside 13,171 / 289,687 / 534,259 (`pulse.mint_daily`). This is the repair F-122 and F-127 depend on · **Re-observed 2026-10-03:** mechanism measured as F-179: 1,000-2,400 rebuild timeouts/day |
| F-148 | S2 | CONFIRMED (prod Redis read-only + Prometheus + code) · present on dev · **MITIGATED live 2026-09-29** (limit 5Gi in place + `maxmemory` 2600mb → 74.7%; persist PR #2916; not fixed: fix-02 steps 2-4) | 3 | **Prod Redis is 97.7% full and rising ~1.5 points/day; the registry mirror is 73% of it and the full-Redis path cannot shrink it.** `redis-0` 2026-09-29 ~20:55Z: `used_memory` 2,048,153,184 / `maxmemory` 2,097,152,000, policy **`noeviction`**; `registry:snapshot` 600,039 fields / 952 MB + `registry:ledger` 599,890 fields / 483 MB (no TTL). Errors since the Redis restart 47h earlier: `OOM` 62, `EXECABORT` 519. Weekly trend 0.80 → 0.977. When a snapshot write fails, `evicted_drain_gate` (`persistence/snapshot.rs:1257`) stops the HDEL of evicted cards by design, so a full Redis stops the only deletes that free space (staging reached this and crash-looped, per a parallel session's note). The leader lock, handover record, fence and every pub/sub channel share this Redis. The container limit is 3584Mi, but Redis enforces its own `--maxmemory 2000mb`; the gap is fork headroom for `--save 900 1` RDB snapshots · **Re-observed 2026-10-03:** Redis at 85.2% of the live 2600mb cap (2.32 GB), +1.3 pt/day since 09-29; the cap itself is live-only, see F-177 |
| F-149 | S3 | CONFIRMED (prod, one read-only command) | 3 | Prod `redis-0` has **no password on the default user**: `redis-cli -a … AUTH` answers "AUTH <password> called without any password configured for the default user". Anything that reaches the pod can read or write the registry mirror, the leader lock and the fence keys. (Out of Phase 3 scope; recorded because it was verified.) |
| F-150 | S2 | CONFIRMED (pod status) | 3 | **Prod Redis was OOM-killed on 2026-09-27 21:10:53Z** (`redis-0` container `lastState.terminated.reason=OOMKilled`, exit 137). Its 7-day peak working set was 3.72 GB against the 3584Mi (3.76 GB) limit with `maxmemory` 2000mb: the data plus the RDB fork's copy-on-write (last save 245 MB, 13 s, a save every ~4 min) plus write cache and client buffers. An OOM kill drops every key written since the last RDB save (up to 15 min), the leader lock and all pub/sub subscribers at once. Limit raised to 5Gi on 2026-09-29 (F-148) |
| F-151 | S2 | CONFIRMED (prod boot log + ClickHouse + code) · present on dev `697ffd30b` | 3 | **After every restart the ClickHouse replay drops every trade except pump.fun curve trades, so cards miss the deploy window's PumpSwap, DAMM, DBC, LaunchLab, CPMM and Orca trades.** `replay_gap_trade` (`bin/st-indexerd.rs` at `955303912`, dev `:294`) returns false when `creator` does not parse as an address, and `pulse.trades.creator` is empty for every decoder except the pump.fun curve. The 2026-09-29 20:42Z boot replayed 19,958 rows from snapshot slot 451,752,295: applied 3,617, on card 2,662, **skipped 13,679**; the same slot range in ClickHouse has 15,756 empty-`creator` rows (PumpSwap 8,543, DAMM 3,117, DBC 1,239, LaunchLab 981, CPMM 564, Orca 275, other 1,037) and 4,202 pump.fun curve rows (0 empty). The counter is logged as `skipped` beside a comment saying it "should never happen" |
| F-152 | S2 | **CONFIRMED, fix built** (`fix/f152-standby-index`; prod 2026-09-29 22:42Z, first flags-on deploy) | 4 | The old leader never finds a shadowing standby, so every 2c deploy falls back to today's handover (`aborted_no_standby`). Prod 22:42Z: the standby joined Shadow at 22:42:34 and wrote 36 heartbeats with 0 errors (`st_indexer_shadow_heartbeat_total`), yet the old leader logged `no standby ... why=NoneShadowing standbys=0` at SIGTERM (22:42:41). Cause (`cutover::read_standbys`): `SCAN MATCH indexer:shadow:* COUNT 100` for at most 16 iterations covers ~1.6k keys; prod Redis db0 holds ~360k keys, so the one beat key is found ~0.4% of the time. Harmless (safe fallback: freeze 3.2 s, gap 0) but the cutover can never run. Fix: the beat script also `SADD`s the id to `indexer:standbys` (PX 60 s, not under the `indexer:shadow:` prefix so an old SCAN leader never GETs it); `read_standbys` reads `SMEMBERS` + one GET per member and prunes members whose beat expired. Real-Redis test with 5k noise keys |
| F-153 | S2 | CONFIRMED (chain + ClickHouse + T9 + code) · fix built with a slot cutover (`event_index_band_cutover_slot` 452,000,000, pinned 2026-09-29 18:00Z) · **prod check 2026-10-03 (`9708c2e71`): FIXED from the cutover**: slot passed on 2026-09-30; LaunchLab rows in band 0 = 0 on 10-01/02/03 (486k / 366k / 123k in the new band); `st_indexer_trade_key_collisions_total` never incremented on pod `…cw9c7` · rows before it stay lost | 3 | **Shared `event_index` bands drop real trades from `pulse.trades`.** pump.fun, PumpSwap and LaunchLab all number into band 0 (and DAMM v1 shares CPMM's 14,000), so a transaction with legs on two of them gives two different trades one `(slot, signature, event_index)` key and the writer's dedup keeps only the first. T9 `live>live` counted **244 in 6.65h (~37/h)** on pod `…vvljl`; 3 of 3 sampled keys checked on chain were two distinct trades (e.g. `2vAGH3…`: PumpSwap `BuyExactQuoteIn` + LaunchLab `BuyExactIn`, only the LaunchLab row stored). The code measured ~13k such legs/day on 2026-09-23. Overturns R-001 · **Re-observed 2026-10-03:** **cutover WORKS**: today LaunchLab-family rows (stonkfun 50,051; raydium_launchpad 24,139; bonk 803; bonkers 5) all in band 26000-26002, damm_v1 248 rows in 28000-28002; 4,242 sigs carry both a pump.fun-band and a LaunchLab-band row (4,226 with ei 0 AND ei 26000 that would have collided) ≈ 12.4k recovered legs/day; unmerged duplicate keys today 0 |
| F-154 | S3 | CONFIRMED (3 of 3 samples) | 3 | **T9 mislabels band collisions as registry double-applies.** Its log says "live>live means the registry applied the fill twice", but the checked `live>live` keys were two different fills that the registry applied correctly once each; the writer dropped one. So T9 cannot separate a true double-apply (F-039) from a collision (F-153), and F-039's effect on cards is still unmeasured |
| F-155 | S4 | CONFIRMED (1 token traced) · cause UNKNOWN | 3 | **A card's rolling windows (1h/6h/24h buy, sell and volume vitals) can disagree with `pulse.trades` while its lifetime counters agree, and nothing compares them.** Traced token `FWgY…pump` (born 2026-09-29 22:01, whole history 3,860 trades): lifetime `tx_count` 3,861 = ClickHouse 3,860 + create, buys/sells/volume exact; but the 24h window (the token's whole life) reads 2,208 buys / 1,645 sells / 2,286.23 SOL vs ClickHouse 2,209 / 1,651 / 2,288.09 (7 trades, 1.86 SOL short), and the 6h window 2 buys / 3 sells / 1.34 SOL short; 1h exact. The counter rebuild (`set_cumulative_counters`, which ran for this mint at 00:13:30) repairs the lifetime counters only · **Re-observed 2026-10-03 (Lane G):** the cause listed as UNKNOWN is now found in BOTH directions: over-stated windows on idle cards = F-226 (decay sweep starvation); short windows on PumpSwap wash pairs = F-227 (windows record only the netted leg). On its own boundary the tracker is exact (`5dyyu2…` 5m 1018/768/808.54 SOL and 1h 6235/4647 match ClickHouse) |
| F-156 | S3 | INFERRED (code at `0450a8009` + dev `9da79ce2d`) · channel-full not observed on pod `…vvljl` (live `writer_send_failed` 0 of 5.94M) · **prod check 2026-10-03 (`9708c2e71`): PARTIAL**: 7-day-backfill part fixed by #3030 (not ours; refusals counted via `queue_writer_event`, `seven_day_backfill.rs:4409`); the 23 live create/graduate sites still discard the send (`bin/st-indexerd.rs:11123` ... `:19459`); T52 not built | 4 (storage) | **Token births and graduations handed to the ClickHouse writer are dropped silently when its channel is full.** 28 producer sites discard the `try_send` result (`let _ = tx.try_send(WriterEvent::Create|Graduate|Trade(..))`), including the LIVE pump.fun create and migrate handlers (`bin/st-indexerd.rs:10399`, `:10514`) and the seven-day backfill's trades (`seven_day_backfill.rs:2497`, `:3074`; `BACKFILL_7D=1` in prod). A live TRADE that fails the send is counted (`writer_send_failed`); these are not counted or logged, and the writer channel's depth has no gauge. The writer's module doc promises "every drop is counted + WARN-logged, loss is never silent" (`persistence/clickhouse.rs:16-26`). |
| F-157 | S2 | **FIXED in dev (#2941, merged 2026-09-30 14:55Z; docs #2943)** ( prod 2026-09-30 14:06Z deploy `99a7270df`) | 4 | The F-110 schema gate (#2892) refuses a cutover when the DDL did NOT change, so the cutover will almost never run. With F-152 live the old leader found the standby (`standbys=1`) but logged `not offered, schema pending (F-110)` → `aborted_schema`. The only production change to `persistence/clickhouse.rs` between the two builds was `fn trades_mint_ordered` → `pub(crate) fn` (plus tests); the new pod's own pre-lock pass logged `the takeover schema pass matched before the lock (no DDL pending)`. Cause: the identity is a build-time hash of the SOURCE text of `clickhouse.rs` (~30k lines, edited on most deploys) + migrations + CH_* env, not of the DDL. Fix: gate on the DDL itself: the standby advertises the DDL fingerprint its pre-lock Verify pass computed (2c-5a already runs it, under the pin guard) and whether it matched the stored `pulse.schema_fingerprint`; the leader offers only to a standby whose pass matched with no DDL pending |
| F-158 | S3 | CONFIRMED (same deploy) | 4 | On today's handover path the old leader's drain is dominated by the Redis registry snapshot's final flush: all owned lanes drained by 14:06:49.77 (F-146 concurrent drain works), then `snapshot task drained` only at 14:06:54.44 (~4.7 s), writer 55.12, release 55.20; freeze 8,823 ms = ~5.7 s old-side drain + ~3.5 s new-side boot. The earlier deploys drained in 1-2 s (flush size depends on dirty cards). Irrelevant once the cutover runs (the snapshot flush is off the freeze path there), but it doubles today's freeze when the cutover is refused |
| F-159 | S2 | CONFIRMED (prod `query_log` 09-25..09-30 + code `99a7270df`) | 4 (storage) | **The transfers-backfill traded-scope filter fails 100 % with Code 164.** `transfers_backfill::traded_filter_sql` (`:352-355`) inlines a `mint IN (...)` list per `creates` page; the long statement makes `clickhouse-rs` 0.13.3 POST with `readonly=1` (`query.rs:158-162`), under which the guard settings are rejected. 8,506 rejections in 7 d, 7,236 in the 20 h since 09-29 18:00, every call. Evidence `architect/evidence/clickhouse-2026-09-30-independent/query-forensics.md` §8(c), `code-trace.md` E2(14). |
| F-160 | S1 | CONFIRMED (prod `trades` 09-28/29 + `trade_key_breaks` + `ingest_breaks`) | 4 (storage) | **Both copies of a fork-replayed trade are stored and folded.** 210 same-signature / different-slot pairs (slot +6..29, second copy ingested 8 min-1.7 h later, SOL amount differs) on 09-28/29; `trade_key_breaks.fork_reinclusion` shows the writer keeps the fork-slot copy (`kept=1`) and rejects the confirmed one, which lands anyway via a heal; `phantom_finalized` 3,763 slots open since 09-10, none ever closed; named phantom signatures still present 16.5 h after the block. Refines F-001/F-002. Evidence `correctness.md` §6-7, `storage-and-data.md` §4.3. |
| F-161 | S3 | CONFIRMED (Prometheus 7 d + `system.filesystem_cache_settings`) | 4 (storage) | **The 45 GiB Blob cache is dead weight on the saturated P20.** 42.45 TB served from cache vs 10.06 TB read from Blob in 7 d but only ~22 GB written into the cache (0.7-6.6 GB/day): the background lane (≥ 98 % of Blob bytes) sets `read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`, and the interactive lane reads 0.05 % of Blob bytes. The cache is 99.9 % full of data nobody re-reads while the disk it lives on runs at 65 %/87 % busy. Evidence `infra.md` §3, `storage-and-data.md` §1.4. |
| F-162 | S2 | CONFIRMED (code `99a7270df` + manifest) | 4 (storage) | **The live ClickHouse insert has no timeout, the writer stop arm abandons its channel, and the grace period is half what the code assumes.** No HTTP/socket timeout on the live insert client (`persistence/clickhouse.rs:1598-1601`); `stop.changed()` is first in the biased select and the final arm never drains `rx` (`:18152-18156`), so queued events at stop are lost uncounted; `terminationGracePeriodSeconds: 60` (`st-indexerd.yaml:47`) vs the 120 s the drain budget assumes (`:1619`); no `preStop`. Complements F-156 (full-channel drops: 5.70 M rows / 7 d by the indexer's own counters). Evidence `code-trace.md` A2.5-A2.7, `infra.md` §4. |
| F-163 | S3 | CONFIRMED (code `99a7270df` + `system.events`) | 4 (storage) | **The insert dedup token is a content hash, so it cannot make a replay idempotent.** Every trades/transfers INSERT sets `insert_deduplication_token = tb2:<sha256(batch)>:<n>` + `deduplicate_blocks_in_dependent_materialized_views=1` (`clickhouse.rs:7364-7437`, `:17233-17236`); a batch re-sealed after a restart has a new hash and is folded again into every AMT target (mechanism of F-041); the ~20 small-table inserters carry no token. `DuplicatedInsertedBlocks` = 38 in 35 days. Evidence `code-trace.md` A2.5, `storage-and-data.md` §1.7. |
| F-164 | S3 | CONFIRMED (Prometheus 7 d + raw cross-checks) | 4 (storage) | **42 % of rollup answers are refused although the folds are exact.** `st_indexer_rollup_answer_total` 7 d: ok 716,926 / gate_closed 314,865 / zero_flag_off 204,702; the refused calls fall back to the raw counter shape (35 % of SELECT CPU). Meanwhile `mint_daily` matches raw on 15/15 mints x 10 fields and its 09-29 `sum(trades)` equals the raw row count exactly; `trader_pnl_daily` 5/5 bit-exact; `candles_1m` = `candles_1s` on 9,724/9,724 buckets. Evidence `infra.md` §4, `correctness.md` §1-4. |
| F-165 | S2 | CONFIRMED (prod ledgers + raw recompute) | 4 (storage) | **No candle day since 2026-08-26 is trusted or seeded, and history is a patchwork of eight formulas.** `candle_day_trust` and `candles_1m_backfill_ledger` end 08-26, `mint_daily_backfill_ledger` ends 08-13; `candle_repair_queue` 13,078 queued (99 % `attempts=0`), 1,479 failed, 85 done; buckets folded before the 09-29 18:00:27 `MODIFY QUERY` store pumpswap close = pre-trade price and pump.fun open = post-trade price (0.002-0.5 % off); counts/volumes exact. Evidence `correctness.md` §2, §12. |
| F-166 | S3 | CONFIRMED (prod `query_log` per hour, 09-24..09-30) | 4 (storage) | **The 09-28 01:00 → 09-29 18:00 UTC SELECT p95 plateau (432-791 ms) was a query-text swap, not the candle deletes.** The bounded counter/exec-fee pair (h1980…/h11405…) was replaced by an unbounded pair (h9599…/h4173…: 17-19 M rows, ~225 parts per call) at 09-28 01:00 and came back at 09-29 18:00; p95 fell within the hour. Lightweight deletes ran at the same rate before, during and after (20-50/h from 09-27 07:00) with no p95 effect; mutations 200-290/h in every regime. Evidence `query-forensics.md` Part 7. |
| F-167 | S3 | CONFIRMED (prod `system.part_log` + `system.parts` 2026-09-30 19:28 UTC, re-verification of the review; `architect/evidence/clickhouse-2026-10-01-final/verify-review-prod.md` §c) | 4 (storage) | **The candle lightweight-delete repairs rewrite every candle partition every minute and keep both rungs at 2x parts.** The per-(mint, day) `DELETE ... WHERE mint IN (...)` mutations touch all 28 active `candles_1s`/`candles_1m` partitions each minute (37.8 k + 10.0 k `MutatePart` events/day) and leave as many inactive as active parts (18 GiB of hard-linked copies) until `old_parts_lifetime` expires. Consequence: repair by partition swap, never by `DELETE` (final architecture §J). |

F-159 status update 2026-10-01: the Code-164 storm stopped on prod at 2026-09-30 14:06:42 UTC (0 since); fix commit `506617379` (2026-09-29 18:31 UTC) is at `99a7270df` (`transfers_backfill.rs:352-355` sends the guards as URL options). The mechanism wording ("guard settings rejected") describes the pre-fix statement; 24.8 accepts URL settings under `readonly = 1`. Re-verification: `evidence/clickhouse-2026-10-01-final/verify-review-code.md`.

| F-168 | S2 | **FIXED in prod 2026-10-01 16:01Z: freeze 656 ms** (from 1,823; post_transfer_boot 277 ms). Greptile P1 follow-up (programdata coverage before the re-read) in **#2988**. FIX MERGED to dev via [#2981](https://github.com/TrenchersAI/solana-terminal/pull/2981) (`50624c908`, merged 2026-10-01 15:45Z by k8-stack, before Greptile reviewed; Greptile then raised 2 P1s on the program-watch re-read, fixed in `99658d637` on `fix/f168-post-transfer-boot`, task CI green run 36889198695, NOT yet in dev: needs a follow-up PR); was CONFIRMED (prod 2026-10-01 15:07Z, FIRST real cutover) | 4 | The first planned cutover ran (`LIVE IN PLACE`, gap 0, no duplicate keys around N) but froze **1,823 ms**, not <1 s: `post_transfer_boot` = **1,668 ms** of it (steps: wallets 687, writer 532, fanout 221, cpmm_watch 213, rest 12, schema 0); wake 2, held_apply 5, first_publish 120. (a) The prep logged `ready=true` pre-lock but `prep_ready=false` at the transfer: at the ACK the prep marks `program_watch_seeded=false` and re-reads the holder seed (CH) then the program-watch RPC baselines; the transfer lands ~K slots later, so the re-read never finishes and `take_leader_prep` stops it (part `program_watch` = 0, the other five = 1). (b) Even the parts that WERE prepped cost hundreds of ms after the transfer (wallets 687 ms with `prep_part{wallets}=1`; writer 532 ms), so the post-transfer steps are not the 'adopt only' path 2c-5a intended. Fix target: post_transfer_boot < ~300 ms (move the ack re-read before the ack or make it non-blocking; find why the reused writer/wallets/fanout still cost) **Root cause of (b), from the new pod's boot-log timestamps:** every `reqwest` client build loads the system CA bundle into a fresh OpenSSL context (native-tls is the backend: helius-laserstream enables `default-tls`), 70-150 ms each, synchronously; `image cache sweeper: starting` → `image push: ARMED` (one build, nothing else) reads 140-150 ms on every prod boot. ~12 builds sit on the post-transfer path (image push; DAS + pool quote-price lanes; oracle watchdog x2; J8 phantom audit; holder-book, stonkfun, cohort, trade-backfill x2, burn ledger). The held writer WAS released in place. **Fix #2981:** (a) the prep keeps a seeded program-watch baseline (no flip at the ack; failed reads retry every 60 s pre-ack); the leader re-reads it in a spawned task (50624c908: 10 s after the boot; 99658d637: once a subscription carrying programdata is accepted, bounded 60 s) (`observe` keeps the newest header: no regression, no window); (b) the prep arms ONE native-tls connector (`http_tls::arm`) and all 73 production client builds in st-indexer go through `http_tls::builder()/client()` (`use_preconfigured_tls`; unarmed = plain reqwest, flags-off identical). Expected: post_transfer_boot ~200-300 ms (fanout ~75, writer ~25, cpmm_watch ~50, wallets ~80, rest ~12), freeze ~0.5-0.7 s. Verify on the next prod cutover (`post_transfer_step_ms`, `prep_part{part="http_tls"}`). |
| F-169 | S3 |  **FIXED in prod 2026-10-01 19:22Z** (#2992; post_transfer_boot 283 → 19 ms, freeze 335 ms) CONFIRMED (prod boot logs, every boot 09-29..10-01); **fix built [#2992](https://github.com/TrenchersAI/solana-terminal/pull/2992)** (cutover path only: the scan runs inside the seed supervisor on the blocking pool after the first live publish, AbortRemaining kept; non-cutover boots unchanged; not merged) | 4 | **The boot-seed card scan is on the leader's boot path, ~70 ms.** `pool_topology::spawn_boot_seeds(registry.quote_asset_card_mints())` iterates the whole registry (~600k cards) synchronously in `async_main` before spawning: `pool topology writer running` → `latency telemetry running` reads 66-77 ms on every prod boot (15:07:45.981 → 46.057 on the cutover). After F-168 it is the largest remaining piece of the `fanout` step. Fix: compute the list inside the supervisor task (`spawn_blocking`), keeping `AbortRemaining` semantics. Not in #2981 |
| F-170 | S3 | CONFIRMED (prod boot logs; code) | 4 | **Every st-indexerd boot (not only a cutover) pays ~1.5-2 s of CA-bundle loads.** Same mechanism as F-168 (b): each `reqwest::Client` build loads the system CA bundle (native-tls/OpenSSL 3), 70-150 ms on the prod node; ~20+ clients are built in sequence on the takeover/boot path (e.g. `consistency jobs armed` → `token_card writer armed` 120-200 ms, `holder-book snapshots` → `cohort backfill` 250-320 ms on every boot). #2981 shares one connector only when the cutover prep arms it (flags on); a flags-off boot still pays it. Fix candidate: arm `http_tls` at process start unconditionally (semantically identical clients) once #2981 has soaked. Also: the 2c-5a await scan is blind to synchronous costs like this (#2981 adds a bare-client guard) |
| F-171 | S3 | CONFIRMED (prod logs, both 10-01 cutovers; mechanism inferred) | 4 | **CPU-bound registry walks run synchronously on tokio workers across a cutover's go-live.** The post-transfer boot spawns tasks whose first act is a whole-registry walk on a worker: the paired re-price index (`paired_reprice::run` → `rebuild_paired_index`, ~175-200 ms) and the Discover ranker's `search index initial build` (`discover::start_discover_ranker` → `rebuild_search_index`, 621-671 ms, ending AFTER the go-live: 43.184 / 27.845). Evidence: the `cpmm_watch` step's only await (the CPMM hash read, 3 HSCAN pages) finished 1.4 ms / 9 ms after `paired re-price lane started` on both cutovers (27.3734 → 27.3749, 42.7374 → 42.7466), so the boot task was parked behind the walk; the same walks overlap the first frames above N (6 workers, 3-CPU limit), a likely part of `first_publish` (120-353 ms). #2992 removes the await (no yield), not the walks. Fix candidate: run both walks via `spawn_blocking` (or after the first live publish on a cutover); measure `first_publish` before/after || F-172 | S3 | CONFIRMED (prod, 2026-10-02 13:35Z pager `CanaryMintsStale`) · mechanism HYPOTHESIS | 1 | **`CanaryMintsStale` pages on a healthy pipeline after an indexer deploy — a false positive, and it has rung 43 times in 7 days.** Fired 13:35Z claiming "every canary mint silent in pulse.trades for 149s" (peak 177 s at 13:36, back to 5 s at 13:37). The write path never stalled: `pulse.trades` is continuous across 13:28-13:41 by **both** `block_time` (6,000-8,000 rows / 30 s, ~590 distinct mints) **and** `ingest_time`, with `avg(ingest_time - block_time)` steady at **2.4-3.1 s and max 7 s throughout** — no gap, no catch-up burst, no elevated lag. So no row was lost or even delayed. The trigger was a **deploy**: pod `st-indexerd-b6c668664-vvrsj` started 13:32:53Z (image `a7ea66b8`, 0 restarts), ~2 min before the page, and it cleared ~5 min after boot. The alert's own text asserts the selection cannot be at fault ("these mints trade several times a second each, so all of them falling silent together is the pipeline, not the market") and the companion count condition only checks that 20 mints were PICKED, never that they are CURRENTLY active. HYPOTHESIS (not proven): `canary_mints` (`consistency_jobs.rs:1067`) ranks board pages by `windows.buy_count_5m + sell_count_5m`, so for up to ~5 min after a restart it can rank on pre-restart activity and pick mints that have since gone quiet; it then truthfully observes "no recent rows for these 20" and wrongly reports a pipeline stall. The ~5 min self-resolution matches the 5 min window length, but that the snapshot hydrate restores window points is UNVERIFIED (`masked_at` masks reads older than the window, `card_vitals_tests.rs:366`). Cost: 43 pager calls in 7 d, 4 unacknowledged — alert fatigue on the one canary that would catch a real write-path stall |

| F-173 | S3 | CONFIRMED (prod 2026-10-02 13:35Z, `CanaryMintsStale` paged at 13:35Z / 19:05 IST) | 4 | False page right after a planned cutover: the new leader's FIRST J8 canary pass (armed with the consistency jobs at 13:35:23Z, runs at once) read the min staleness of the top-20 canaries as 149 s, then 177 s, then 5 s on the next pass (13:37:55Z). pulse.trades had NO gap: 3-4k unique rows every 15 s straight through 13:31-13:42Z, all 15 s buckets present. The cutover itself was clean (freeze 164 ms, gap 0, nothing to heal). Cause (consistency_jobs.rs `canary_mints`): the set is the 20 busiest cards by the in-RAM `buy_count_5m+sell_count_5m`; on a just-promoted shadow those windows still hold what the shadow replayed, so the set includes mints that did not trade in the last minutes, and the probe's `max(block_time)` for them is old. The same shape on 10-01 05:08Z (gauge 90→778 s). Fix: delay the first canary pass after a leader takeover until the 5-minute windows reflect live activity (e.g. 5 min), or select canaries by ClickHouse `max(block_time)` recency instead of in-RAM windows; optionally gate the alert on the leader's uptime **Fix:** fix in st#3029 (open → dev): canaries limited to mints this pod applied a trade for in the last 60 s (`last_trade_at`); the first-revision 5-min warm-up was dropped as a blind spot |
| F-174 | S2 | CONFIRMED (prod deploy run 37012589018, 2026-10-02 13:39Z) | 4 | Prod alert rules can no longer be updated: `deploy-monitoring` → "Apply alert rules" fails with `The PrometheusRule "trenchers-app-alerts" is invalid: metadata.annotations: Too long: may not be more than 262144 bytes`. `k8s/frankfurt/monitoring/monitoring-alerts.yaml` is now 523 KB (339 rules); client-side `kubectl apply` stores the whole object in the `last-applied-configuration` annotation, capped at 256 KiB. Live has 328 rules: 12 new alerts in the repo are NOT in prod (HeliusStagingAltFleetSpend, HeliusStagingStreamSpend, and 10 Mcp* alerts), and `ClickHouseQueryTimeouts` is live but no longer in the repo. Every later deploy fails the same way, and no later alert edit reaches prod. Fix: apply that file with `kubectl apply --server-side` (no annotation; needs `--force-conflicts` once to take ownership), or split it into several PrometheusRule objects under 256 KiB each **Fix:** fix in st#3029 (open → dev): deploy step uses kubectl apply --server-side --force-conflicts (server dry-run on prod: serverside-applied; client-side: Too long) · **Re-observed 2026-10-03:** repo 321 alerts vs prod 310 (repo-only 12, prod-only 1 `ClickHouseQueryTimeouts`, expr changed 1 `IndexerPublishStalled`); `PrometheusOperatorRejectedResources` firing since 08-23 (`monitoring/clickhouse-backup` rejected: secret `ch-backup-api-auth` not found) and `ClickHouseBackupTargetAbsent` since 09-29; `system.backups` still 0 rows |
| F-175 | S2 | CONFIRMED (prod 2026-10-02 17:45Z, `IndexerPublishStalled` paged 23:15 IST and stays firing) | 4 | `IndexerPublishStalled` fires with no stall: expr `(time() - max by (namespace)(st_indexer_last_publish_timestamp_seconds > 0)) > 30`, `for: 0s`, but the gauge is scraped every 30 s (ServiceMonitor st-indexerd) and rules evaluate every 30 s. So the measured age is a 0-30 s sawtooth plus the gauge's own lag at scrape (`timestamp(g) - g` = 1.7 s on pod 7b946786cb-xnq7j vs 0.5 s on the previous pod): it peaks at ~31.7 s just before every scrape, and when the eval phase lands in that window the alert fires on EVERY evaluation. Verified at 2 s resolution 17:50:47-17:51:47Z: 25,27,29,31,3,5... while the room bridge logged published frames every ~3 s and the cutover was clean (freeze 387 ms, gap 0). The same false-fire ran continuously 2026-09-30 19:31Z → 10-01 11:35Z (16 h). A real stall therefore cannot be told from a phase accident. Fix: measure the age AT the scrape, `max by (namespace)(timestamp(g > 0) - (g > 0)) > 30`, so scrape skew is not counted (a dead /metrics endpoint is covered by the target-down alert), or keep the expr and raise the threshold to 30 + scrape interval. NB: blocked from reaching prod by F-174 until the alert-rules apply is fixed **Fix:** fix in st#3029 (open → dev): new pod gauge `st_indexer_publish_gap_max_seconds` (max gap since last scrape + open gap, -1 off the lock); rule `max by (namespace)(…) > 30`; the scrape-time age of rev 1 missed 30-60 s gaps between scrapes · **Re-observed 2026-10-03:** `IndexerPublishStalled` firing since 2026-10-02 17:46:18Z (14.7 h) while the publish gauge is 5 s old; the fixed rule cannot be applied before the indexer promotion (F-180 c) |
| F-176 | S2 | CONFIRMED (prod ClickHouse 2026-10-03 + public RPC `getBlockTime`; code at `origin/dev` 3bdeb575c) | 2 | **Every non-PumpSwap live trade is stamped with the PREVIOUS slot's block time, so ~27% of slots carry rows one second early and 1s/1m candles open one second before the chain (user-visible vs Axiom).** Mechanism: the tx arm resolves `block_time_dt` from `SlotTimeCache::resolve_with_provenance(slot)` at tx receipt (`st-indexerd.rs:10602`); a slot's transactions always arrive BEFORE its own BlockMeta, so the nearest anchor is slot-1 (or -2) and the interpolation `(delta*400)/1000` is 0 for delta<3 (`slot_time.rs`), i.e. the row gets slot-1's second. PumpSwap rows are immune because they use the event's on-chain `timestamp` (`apply_routed_pumpswap_fill`, `st-indexerd.rs:3368`); pump.fun, LaunchLab, Meteora, Raydium, Orca, stonkfun and every other venue write `block_time_dt` (`pumpfun.rs:66/98/142` `block_time: ctx.block_time`; ~20 sites in st-indexerd.rs). Evidence: 25 PRESSURE (`8WRu…Horbj`, stonkfun) slots checked against RPC: 21 equal, 4 one second early, 0 late; in those 4 slots the PumpSwap rows of the SAME slot carry the correct second. Sample of 2,991 slots in 452,800,000-452,860,000 holding both lanes: 797 (26.6%) have the non-PumpSwap rows 1 s earlier than the PumpSwap rows, 2,193 equal, 1 later (never 2 s). Expected rate given ~2.5 slots/s is ~40% of slots; 26.6% is the observable floor. Effect: `candles_1s`/`candles_1m` (`toStartOfSecond(block_time)`) and the live bar place the trade one second early ~40% of the time (minute bars only at a minute boundary); `ingest_time - block_time` lag metrics read ~0.4 s high; day partitions can split a slot at midnight. Fix: pump.fun's decoded `PumpFunTradeEvent.timestamp` (`pump_fun_event.rs:144`) is already parsed and unused — use it like PumpSwap does; for venues with no event clock, stamp from BlockMeta(slot) when it lands (the live `pulse.transfers` arm already does exactly this, `transfers_live::PendingRows`), or at minimum carry the resolved time as `(slot, anchor)` and rewrite it on BlockMeta arrival. **Ticket:** [TRE-5771](https://linear.app/trenchersai/issue/TRE-5771) (Engineering, High, Bug), **assigned to Anand** 2026-10-03; live re-check 07:50Z 8/8 fresh slots: PumpSwap = chain, every other venue 1 s early. **Fix built st#3037** (2026-10-03, branch `anand/tre-5771-block-time-from-blockmeta`; REDESIGNED the same day at Anand's request: no hold. Stream A subscribes to the Clock sysvar account; the router records each slot's `unix_timestamp` (= its block time) into a per-slot store before lane dispatch, pump event clocks and BlockMeta feed the same store, and every live row takes its slot's exact time at receipt with no wait; NOT merged or deployed). Re-label FIXED only from the two-lane prod query (`other_early = 0`) plus `st_indexer_slot_clock_checks_total{verdict="mismatch"} = 0` and `source="estimate"` ≈ 0 |
| F-177 | S2 | CONFIRMED (prod 2026-10-03 08:20Z: `kubectl get sts redis`, `redis-cli INFO memory`; re-checked by the orchestrator) | 3 | **Prod Redis restarts into a cap smaller than its own dataset: the StatefulSet still carries `--maxmemory 2000mb`, live is `CONFIG SET 2600mb`, and the dataset is 2.29 GB with `noeviction`.** `kubectl get sts redis -o jsonpath='{.spec.template.spec.containers[0].args}'` → `["--appendonly","no","--save","900 1","--maxmemory","2000mb","--maxmemory-policy","noeviction"]`, `updateStrategy=RollingUpdate`; `redis-cli INFO memory` → `used_memory 2,323,846,992`, `used_memory_dataset 2,287,250,126`, `maxmemory 2,726,297,600` (2600mb, live only), policy `noeviction`; 85.2% of the live cap, +1.3 pt/day since F-148's 74.7% on 09-29. Repo `k8s/frankfurt/data/redis.yaml:171-172` says `2600mb` on both origin/dev and origin/main (#2916 merged 09-29 22:30Z) but was never applied; `redis.yaml` is in `EXCLUDE_BASENAMES` of `.github/workflows/k8s-drift-check.yml`, so the drift gate cannot see it (F-186). The failure already happened once: `increase(redis_commands_rejected_calls_total[1h])` ≈ 3,100 rejected commands in the hour of the 2026-09-27 21:10Z OOM restart (evalsha 1,159, setex 786, get 616, del 264). All 368,235 keys carry TTLs (avg 18 d), so the set does not shrink below 2000mb on its own. Impact: the next restart (OOM, node event, a `kubectl apply` of any redis.yaml change, since the strategy is RollingUpdate) loads the 2.2 GB RDB into a 2000mb cap and refuses EVERY write (registry mirror, `bots:events` bus, leader lock) until someone repeats `CONFIG SET`. Fix: apply the repo manifest in a planned window (it restarts the pod), remove `redis.yaml` from the drift exclusion or add a live-CONFIG-vs-manifest check |
| F-178 | S2 | CONFIRMED (prod Prometheus 2026-10-03 08:34Z, re-checked by the orchestrator) | 1 | **Helius plan credits are exhausted: 259.97 M used of a 200 M limit (130%) with 11 days left in the cycle; the burn-rate alert has fired unactioned for 4 days.** `helius_credits_used=259,965,979`, `helius_credits_limit=200,000,000`, `helius_credits_remaining=0`, `helius_credits_cycle_end_seconds=1791936000` (2026-10-14 00:00Z); per product this cycle: rpc 128.3 M, laserstreamGrpc 102.7 M, das 27.7 M, enhancedApi 1.1 M. `HeliusCreditsCritical` (pager=push), `HeliusCreditsLow`, `HeliusCreditsEarlyWarning` all firing; `RpcCreditBurnRateCeiling` (>3 M/day) firing since 2026-09-29 19:05Z. Ingest is still live (publish age 5 s), so Helius is billing overage rather than cutting off. F-051 (09-25) projected 211.8 M; actual is 260 M at day 19. Impact: every credit to 10-14 is overage spend; if Helius enforces the cap, LaserStream, the only ingest source (F-010), stops. Whether Helius hard-caps or bills overage is UNKNOWN (T55). Fix: confirm plan/overage terms with Helius today; act on the RPC share (128 M, F-051 named the unmetered ~1.75 M/day) |
| F-179 | S2 | CONFIRMED (prod `system.query_log` 7 d, 2026-10-03) · as F-147's cause INFERRED | 4 | **The ClickHouse counter rebuild times out 1,000-2,400 times a day; each timeout is one mint whose card counters are not rebuilt (the mechanism behind F-147).** `system.query_log` 24 h: `exception_code=159` (TIMEOUT_EXCEEDED), user `trenchers`, client `clickhouse-rs/0.13.3`: 3,076 rows; the query is `SELECT toUInt64(count()) AS tx_count, toUInt64(countIf(side='buy')) AS buy_count, … FROM pulse.trades` = `rebuild_counters_sql_bounded` (`crates/st-indexer/src/trade_backfill.rs:4117-4140` at 3bdeb575c; `max_execution_time` from `:1653-1674`, default 5 s; deadlines seen 5, 10, 11, 12, 13, 15, 60 s). Per day by client address (= that day's indexer pod): 09-27 1,532 · 09-28 2,090 · 09-29 1,880 · 09-30 1,586+1,241 · 10-01 1,139+654 · 10-02 2,424 · 10-03 (8 h) 1,033. A second shape `SELECT toUInt64(min(slot)), toUInt64(max(slot)), count() FROM pulse.trades WHERE mint = …` (`trade_backfill.rs:2345`, `max_threads=1`, 5 s) adds 138-605/day. `system.errors` TIMEOUT_EXCEEDED 81,414 since the 38-day server start; `ClickHouseTimeoutsHigh` (>300/6 h) firing since 2026-09-22 21:33Z (11 days). Also 24 h: TOO_MANY_ROWS 50, TOO_MANY_BYTES 25 (ATH read guards), NETWORK_ERROR 6,311 cumulative (server writing to a client that gave up). Fix: attribute per mint (query_log `query` literal) and join to F-147's stale-counter list (T74); bound the read with the lifecycle bound `RawBound` already models, or route to the rollup once the Confirmed gate lands · **Re-observed 2026-10-03 (Lane G):** `WARN trade backfill: counter rebuild query failed mint=72ghv9CE… Timeout exceeded: elapsed 60.01 s` at 09:21:33 (mint on the board); `counter rebuild persistently failing (history too large for the per-query memory budget) mint=6iAj2oyw… fails=3 next_retry_secs=1200` at 08:04:54 · T30 agrees: 2,129 unfinished rebuilds in 15.7h on `…xnq7j` (2026-10-03). |
| F-180 | S3 | CONFIRMED (prod Prometheus series vs `monitoring-alerts.yaml`, 2026-10-03) | 4 | **Alert rules in prod reference metrics that do not exist, so their coverage is fiction.** (a) `otelcol_exporter_sent_spans_total`, `otelcol_receiver_accepted_spans_total`, `otelcol_receiver_refused_spans_total`: absent; the collector (`otel/opentelemetry-collector-contrib:0.160.0`) exports `otelcol_exporter_sent_spans`, `otelcol_receiver_accepted_spans`, `otelcol_receiver_refused_spans`, `otelcol_exporter_send_failed_spans` (no `_total`). `OtelCollectorRefusingSpans` is inert; `OtelCollectorMetricsMissing` fires permanently since 2026-09-29 18:20Z for this reason. (b) `ai_budget_usd`: `AiBudget30PercentLeft`, `AiBudgetNearlyExhausted`, `AiSpendTrackingStalled` inert because `crates/st-ai/src/st_ai/obs/metrics.py:26-29` never registers the gauge when `ANTHROPIC_BUDGET_USD` is unset, and prod `deploy/st-ai` has no such env (no BUDGET key in `trenchers-secrets` except `HOLDER_BUDGET_PER_SWEEP`), while the Foundry bill runs $2.4k/month. (c) the repo's fixed `IndexerPublishStalled` (`st_indexer_publish_gap_max_seconds`, F-175 fix) matches no prod series: the metric exists only on origin/dev (`daemon_metrics.rs:146`), not on origin/main `200010ba4` that prod runs; applying the rule before the indexer promotion makes the critical `call` pager inert. UNPROVEN (T54): `helius_rpc_429_total`, `bot_buy_blocking_ungrounded_fallback_total`, `st_api_order_fact_steps_total` are absent too, but they are lazy counters (`st-common/src/metrics.rs:14803`, `:654`, `metrics_rev5.rs:870`), so absence may mean never incremented. Fix: rename the otelcol rules (or enable the collector's `_total` normalisation); set `ANTHROPIC_BUDGET_USD`; land the F-175 rule with the indexer promotion; render lazy counters at zero (TELEMETRY rule 2) · **Prod check 2026-10-23 14:00Z (batch 03, image `1fbc17121`):** live rules 48 PrometheusRules, 1,439 metric refs, 72 refs / 32 rules name a series that does not exist. (a) CONFIRMED and costly: `_total` names still live; `OtelCollectorMetricsMissing` 20,129/20,159 firing samples in 7 d; collector refused 287 M spans, enqueue_failed 44.6 M + send_failed 7.2 M to otlp/tempo, sent to otlp/tempo 0 (tempo-0 CrashLoopBackOff 2,472 restarts) with no page; second defect: the Dropping rule's `__name__=~` regex over both failure counters errors "vector cannot contain metrics with the same labelset" once the names are right. (b) CONFIRMED: `ANTHROPIC_BUDGET_USD` absent from deploy/st-ai env and trenchers-secrets keys; user AI spend ~$230/30 d (tuner $443). (c) ALREADY SOLVED: `st_indexer_publish_gap_max_seconds` live in prod (`daemon_metrics.rs:1704`), rule is the F-175 form, no IndexerPublishStalled in 7 d. OQ-S4 RESOLVED: lazy, not misnamed (`st_api_order_fact_steps_total` 6 series seen in 30 d, none now; the other two never); 18 alert-referenced lazy names in all; 5 `clickhouse_backup_*` third-party absent. **Fix:** st#3882 (open → dev, hosted Greptile Confidence 5/5 on a772144ece at 16:1xZ after one P2 round; thread left open for Anand to resolve): otelcol rename + union, promtool test (5/7 scenarios fail before), T54 check in ci.yml; needs Anand: `ANTHROPIC_BUDGET_USD` (spend decision); lazy counters at zero = design note on TRE-5791 (per service). Open unknowns (not findings): tempo-0 CrashLoopBackOff 2,472 restarts/37 d with 0 spans sent to otlp/tempo in 7 d; otel-collector refusing 287 M of 339 M inbound spans (memory_limiter); both will show as OtelCollectorDroppingSpans/RefusingSpans FIRING once st#3882 is applied |
| F-181 | S3 | CONFIRMED (prod `kubectl`, Prometheus, previous-container logs, 2026-10-03) | 4 | **Tempo is OOM-killed about 8 times a day; every trace that spans a kill is lost, and nothing pages.** `tempo-0` RESTARTS 109, `lastState.terminated.reason=OOMKilled` exit 137, last 2026-10-01 20:01:44Z; `increase(kube_pod_container_status_restarts_total{pod="tempo-0"}[7d])=57`; limits `memory: 2Gi` with `-mem-ballast-size-mbs=1024`. Previous-container log: `TRACE_TOO_LARGE max=5000000 … totalSize=121342693` (a 121 MB trace), `max size of trace exceeded … discarded_span_count=3751`. Collector: `otelcol_exporter_send_failed_spans{exporter="otlp/tempo"}` 59,507 + 1,768 cumulative. No alert fires (each run lasts hours, so `KubePodCrashLooping` never matches). Producer of the 100 MB+ trace ids UNKNOWN (T56; likely a long-lived indexer task span reusing one trace id). Fix: cap per-trace size at the collector, find and split the long-lived span, raise Tempo to 4Gi or drop the 1 GiB ballast; alert on `increase(restarts[6h]) > 0` for tempo |
| F-182 | S3 | CONFIRMED (prod kubelet volume stats + `system.disks` + rules, 2026-10-03; re-measured 2026-10-23: ~8-12 days to full, alert firing) | 4 | **The ClickHouse local disk fills in ~40-50 days and the only disk alert fires at 15% free, about 13 days before the full-disk deadlock.** `kubelet_volume_stats_used_bytes{pvc="clickhouse-data-clickhouse-0"}`: 220.5 GB (09-19) → 290.6 GB (10-03) = 5.0 GB/day; last 7 d 254.9 → 290.6 (6.2 GB/day by `delta[7d]/7`). `system.disks`: default 503.65 GiB, 233.01 GiB free (53.7% used), `keep_free_space=0`; 48.3 GB of it is the Blob cache (F-161). Only disk rule in `monitoring-alerts.yaml`: `PersistentVolumeAlmostFull` at `< 0.15` (~77 GB = ~13 days). `trades` TTL is `TO VOLUME 'cold'` only (oldest partition 20240820); `mint_daily`, `holder_state` (9.73 GiB), `cohorts` (2.47 GiB), `creates`, `token_card` have no TTL. At the current rate the P20 fills around 2026-11-12..22; the full-disk deadlock recipe then applies. Fix: `predict_linear(kubelet_volume_stats_available_bytes[7d], 14*86400) < 0` alert; drop the Blob cache (F-161) for ~9 days of headroom; TTLs on the un-aged tables **Prod check 2026-10-23 14:01Z (batch 01 session 9c49bbbb): 66.58 GiB free of 503.65 GiB (13.2 %), used +5.44 GiB/day (7 d), +8.87 (14 d); `predict_linear(available[7d],14d)` = -56.4 GiB, fill ≈ 2026-11-01 (8.4 d) to 11-04 (12.2 d); `PersistentVolumeAlmostFull` FIRING since 2026-10-22 09:21Z (warning, Slack+email; the <10 % voice page `ProductionFilesystemImminentFull` is ~2-3 d away). The sawtooth is two `pulse.trades` TTL moves to Blob (27.81 GiB 10-21, 13.22 GiB 10-23) against 5-8 GiB/day growth. Blob cache 45.0 GiB; no-TTL tables 97 GiB (raw_tx 45.3, holder_state 16.7, wallet_tx 13.5, legs 10.4, cohorts 7.4); system.* logs 24.7 GiB. dev already has <10 %/<8 % critical level rules and `ClickHouseDiskFull24h` (1 d slope, <32 GiB) but no 14-day forecast; the kubelet label is `persistentvolumeclaim=`, not `pvc=`.** **Fix:** st#3872 (open → dev; `ClickHouseDiskFull14d`, T78, Greptile 5/5, promtool green; Rust checks red only from dev's duplicate 0179 migration, st#3868). Levers (ii) cache drop 45 GiB, (iii) TTLs 97 GiB, and the PVC P20→P30 expand (+500 GiB, online) are decisions for Anand with GiB each in TRE-5796 |
| F-183 | S4 | CONFIRMED (prod `system.part_log` / `system.mutations` 24 h, 2026-10-03) | 4 | **`txs_undecodable` (14.6 MiB) is rewritten 144,162 times a day, 45 GiB of I/O on the saturated disk.** `part_log` 24 h: `txs_undecodable MutatePart c=144,162, bytes=45.25 GiB, duration 1,157 s`; `system.mutations`: 50 × `UPDATE redriven_at = now64(3), redrive_outcome = 'still_undecodable' WHERE (venue = …)` in 20 min (~2.5 ALTER UPDATE/min, each rewriting all ~40 parts); query_log 15 min: 61 `Alter` queries by user `trenchers`. Fix: insert a new row (ReplacingMergeTree dedups) instead of ALTER UPDATE in the redrive loop, or batch per sweep. (F-167 re-observed in the same read: candles_1s 920 GiB/day, candles_1m 323 GiB/day of lightweight-delete rewrites; MutatePart 1.24 TiB/day total) |
| F-184 | S4 | CONFIRMED (prod `system.parts` / `part_log`, 2026-10-03) | 4 | **The transfers backfill writes into 39-day-old partitions that TTL moves to Blob within seconds, where they are never merged: 357 active parts in one partition.** `system.parts`: transfers/20260825 357 parts (1.30 GiB, 13.1 M rows) on `disk_name=blob`, 20260827 301 parts; `ClickHouseAsyncMetrics_MaxPartCountForPartition=357`. `part_log` 24 h for 20260825: NewPart 14 (disk default), MovePart 14 (to blob, last 07:53:58Z), MergeParts 0. TTL `block_time + 30d TO VOLUME 'cold'`; `parts_to_delay_insert=1000`, `parts_to_throw_insert=3000`. Fix: exclude >30 d partitions from the backfill or allow merges on the cold volume; disappears with the single local tier · **Prod check 2026-10-23 14:00Z (batch 03, `1fbc17121`):** NOT FIXED, growing: 20260825 **565 parts** (1.32 GiB, 13.29 M rows, 558 level-0) on blob, 20260827 348; MaxPartCountForPartition 565 (502 on 10-16, ~10/day); table 3,437 parts / 49.08 GiB, 3,410 on blob (3,153 <100K rows); backfill window 0825-0927 = 1,738 parts (51 %) for 7 % of rows. part_log: 83-121 NewPart/day into >30 d partitions (10-17..10-22), 20260825 +55 parts/1,517 rows since 10-17, 0 merges; writer lane unchanged since 10-03 (25,000 rows or 2 h, `clickhouse.rs:1242/:1611/:1719`). Backfill job armed, 7,057 capped open, ends ~11-03 (ESTIMATE). Cost: query_log 24 h on pulse.transfers 24.99 TiB (cohort_rederive 24.36 TiB = issue 5/9 §7; holder flows 991 q / 497.5 GiB at avg 2,091 parts, 10.16 M rows per call, ~half of them these frozen parts). **Owned by CH issue 9** `tables/transfers-rebuild-plan.md` §2-§3 (month partitions, merge before cold via ingest_time TTL + min_age_to_force_merge), paused by Anand. Linear comment 10-23 14:09Z with options (A wait, B interim MOVE PARTITION to volume `default` + OPTIMIZE FINAL); assigned to Anand (TRE-5800 In Progress). Found while working (Open unknown, not a finding yet): 28 young partitions (09-24..10-21, ~115 M rows, ~10 GiB) moved to blob before their TTL by hot-disk pressure (`move_factor=0.1`, default disk near 50.4 GiB on 10-20..10-22), 20261021 frozen at 87 parts |
| F-185 | S4 | CONFIRMED (prod `system.parts`, 2026-10-03) | 4 | **A `candles_1s` part expired 9 days ago cannot be dropped because the F-167 lightweight deletes re-mutate it every minute.** candles_1s/20260825: 1 part, 53 rows, `delete_ttl_info_max=2026-09-24 23:46:32`, `modification_time=2026-10-03 08:11:43` (same minute as every other candles_1s partition). TTL `ts + 30d`, `ttl_only_drop_parts=1`, `merge_with_ttl_timeout=14400`. Side effect of F-167; goes away with it |
| F-186 | S3 | CONFIRMED (GitHub Actions runs + workflow file, 2026-10-03) | 4 | **The k8s drift gate is red on every run and excludes the data StatefulSets, so the one drift that matters (F-177) is structurally invisible.** `gh run list -w k8s-drift-check.yml`: 22 of the last 25 runs (10-02/10-03) `failure`, the rest `cancelled`; run 37107592603 step "Reconcile manifests against the live cluster" `FAIL=1` on ConfigMaps glitchtip-bridge / alert-linear-bridge / azure-alert-bridge and PrometheusRule `clickhouse-program-alerts`. `.github/workflows/k8s-drift-check.yml` `EXCLUDE_BASENAMES: clickhouse.yaml clickhouse-lab.yaml clickhouse-static-pv.yaml postgres-statefulset.yaml redis.yaml st-labd.yaml st-mcpd.yaml`. A permanently red gate is ignored. Fix: clear the four known diffs (F-174's fix clears part), then make the gate blocking; add a read-only live-vs-manifest report for the excluded StatefulSets |
| F-187 | S4 | CONFIRMED (ops MCP 2026-10-03) | 4 | **The ops MCP still targets the deleted `trenchers-staging` AKS cluster; every multi-cluster tool returns an error for it.** `ops_overview`, `infra_storage`, `infra_workloads` → `getaddrinfo ENOTFOUND trenchers--trenchers-stagin-9f6c9d-f69o28kx.hcp.eastus.azmk8s.io`. Staging workloads live in namespace `staging` of the prod cluster. Fix: drop the context from the ops server config and point the staging views at the `staging` namespace |
| F-188 | S4 | CONFIRMED (prod Prometheus 2026-10-03) | 4 | **promtail dropped 1,414 log lines in 24 h; Loki was OOM-killed once (2026-09-30 14:13Z) and sits at 70.8% of its 1Gi limit.** `sum(increase(promtail_dropped_entries_total[24h]))=1414.5`. Logs are the only record for several findings (F-099, F-173); dropped lines are unrecoverable. Fix: find the drop reason label, raise Loki's limit or ingestion rate limits **Prod re-check 2026-10-23 13:57Z (TRE-5808, batch 02 session 46c1c024):** 24h drops = 0; 7d = 108 (`ingester_error`, staging node only). Cause CONFIRMED: Loki 400 `max entry size '262144' bytes exceeded` on staging st-indexerd lines of 268-888KB (292 batches 09-26..10-20 in the promtail-mgss7 log; the 10-03 window = 13 batches ≈ 1,414); promtail drops the whole batch on any non-429 4xx under the generic `ingester_error` reason. Not a rate limit (`rate_limited`=0, push 429/5xx=0) and not Loki memory (OOMs coincided with 0 drops). One other drop: promtail-pq2p4 26,587 on 10-10 = `too_far_behind` replay after a lab-node reboot (positions on tmpfs), duplicates not loss, 0 since 10-12. **Fix:** st#3871 (open → dev) `loki.limits_config.max_line_size_truncate: true`; apply = Anand `helm upgrade loki --version 7.0.0 -f k8s/frankfurt/monitoring/loki-values.yaml`; hosted Greptile 5/5, no unresolved findings (14:25Z); lint job red = pre-existing `cargo fmt` failure on dev 4ba124d98. Loki memory: 749 MiB now (73.1 %), 30d peak 987.5 MiB (96.4 %) on 10-21, last OOM 10-04T07:35Z (query-driven); limit raise 1Gi→2Gi needs no node/spend, Anand's call, not in the PR. |
| F-189 | S2 | CONFIRMED (prod Prometheus + Loki + code, 2026-10-03; fact loss UNPROVEN, T58) | 3 | **st-botd's `bots:events` publisher lags ~26 M events a day; every lag owes a `user_resync` to EVERY online user (~one per connection every 4 s), and the frontend answers each with a full REST rehydrate (~1.1 M `/portfolio/holdings` calls/day, ~80% of st-api traffic).** `sum(increase(botd_events_lagged_total[24h]))` = 26.34 M (7 d 143.2 M) of ~84.9 M per-user events/day (`bot_events_by_type_total`: bot_watch_update 81.78 M, bot_position_tick 3.00 M, bot_log 62.6k, bot_trade_opened/closed 25.4k each, bot_error 12.7k) → ~31% dropped at the broadcast receiver. Loki `{app="st-botd"} |~ "lagged"`: `bots:events publisher lagged skipped=103/105/5/1` several times a minute. Code (`origin/dev` 46072eb9a): `crates/st-botd/src/events.rs:998-1003` on `RecvError::Lagged(n)` → `owe_present_users()` (`:1055-1063`) owes every present user reason `lagged` (`bot_user_facts_owed_total{reason="lagged"}` 6.17 M/24 h; `bot_user_facts_burned_total{outcome="ok"}` 419.8k/24 h); st-ws-server turns each burn into `SequencedItem::Burned` (`crates/st-ws-server/src/redis_bridge.rs:1857-1867`) → `ws_useq_anomaly_total{kind="burned"}` 420,990 → `ws_user_resync_total` 442,063/24 h on 14-27 connections. FE (`trenchers_fe` 9d8408e1b): `src/lib/ws.ts:2855-2860` dispatches `user_resync`; `src/lib/user-resync.ts:45-53` invalidates portfolio (holdings/portfolio/realized/onchain), trades, orders, trackers and bumps the bot list; `src/stores/bot-notification-store.ts:673-675` re-reads notifications; no debounce (the throttle in `use-ws-resume.ts` covers `onResume` only). REST 24 h: `/portfolio/holdings` 1,129,184, `/bots/notifications` 422,265, `/bots` 292,224, `/bots/{id}/positions` 108,242, `/bots/{id}` 100,130. Zero before 2026-09-21 14:00Z (`ws_useq_anomaly_total` 0 → 1.5/s at 09-21 14:25Z, peak 10.5/s 09-27). Impact: every open tab refetches its whole account several times a minute; the repair signal is saturated so a REAL lost fact is indistinguishable; whether `bot_trade_opened/closed/bot_error` are among the 26 M dropped events is unproven (no pre-broadcast counter, T58). Fix: do not owe a burn on `Lagged` when the lost events were state ticks (facts on a separate non-lossy channel; keep `bot_watch_update` 946/s out of the facts broadcast); FE debounce `user_resync` (10 s) and refetch only the lane's keys; alert on `rate(ws_useq_anomaly_total{kind="burned"}) > 0.1/s` |
| F-190 | S2 | CONFIRMED (prod Postgres + Loki + code, 2026-10-03; re-checked by the orchestrator) | — | **A paper bot configured with a 0.0001 SOL buy records zero-token buys and then fails every sell: 71,311 `insufficient_balance` sell failures in 7 days from one bot.** `bot_trade_failures` 7 d, `reason='insufficient_balance'`: bot `eeda447f…` side=sell paper=true 71,311 rows, 1,342 mints, 09-26 → today (~10k/day); bot `sol_buy_amount_lamports = 100000`. `bot_trades` 7 d for it: 1,340 buys ALL `token_amount = 0` (`sol_amount` 100000), 1,342 sells `token_amount = 0, sol_amount = 0`; `bot_positions`: 3 open, all `token_amount = 0`. Validator only requires `> 0` (`crates/st-common/src/validation.rs:94-95`). Loki `{app="st-botd"} |= "ERROR"` 6 h: 72 of 79 lines are `sell executor error … insufficient balance: need N, have N` for this bot (`bot_engine.rs:13457-13481` escalates after `SELL_FAIL_ERROR_THRESHOLD`). Impact: ~180 fictional trades/day with 0 tokens and 0 PnL, a bot that looks busy, sells retried every tick, ERROR-log and Jupiter spam. Fix: minimum `sol_buy_amount_lamports` (or reject a paper fill yielding 0 tokens and refund); never retry a sell of a zero-token position · **Re-observed 2026-10-03:** the 1,340 zero-token buys were each written off (1,340 `write_off` sells, Σ −0.134 paper SOL); 3 transient zero-token positions existed at check |
| F-191 | S2 | CONFIRMED (prod Postgres + Loki, 2026-10-03; cause INFERRED from code) | — | **Two live bots have stayed `running` for 12-16 days with a balance below one buy plus fees; every buy fails `insufficient_balance` (~250/day each) and the user never sees the unfunded state.** `bot_trade_failures` 7 d, side=buy paper=false reason=insufficient_balance: bot `39534c3a…` 1,778 rows (1,771 mints), bot `2071ed42…` 1,562 rows (1,168 mints), both `state=active, run_state=running`; `bots.observed_balance` 3,602,755 / 6,502,388 lamports vs `sol_buy_amount_lamports` 1,000,000, `observed_at` 2026-09-18 01:21Z / 2026-09-21 13:52Z (12-16 days stale), `allocated_lamports = 0`. Loki 6 h: `buy executor returned a not-landed error; refunding reservations … insufficient balance` at ERROR. Dormancy sleeps an idle unfunded live bot "at one buy plus the floor" (`bot_engine.rs:29503`), but these balances sit above that threshold while the executor's `need` (buy + fee/rent) exceeds them. Impact: the bot shows running and never buys; the dormancy guarantee is not honoured. Fix: dormancy threshold = the executor's `need`; flip to dormant/unfunded after N consecutive insufficient-balance buys; refresh `observed_balance` |
| F-192 | S1 | CONFIRMED (prod `trade_audit` + PostHog + code, 2026-10-03; re-checked by the orchestrator) · cause INFERRED | — | **Manual swaps for Privy-wallet users intermittently fail with "Something went wrong" because the per-pod in-memory `privy_wallet_mapping` has no entry: 103 consecutive failures for one user on 09-26, recurring.** `trade_audit` `outcome='failed', error_kind='NotFound', error_detail LIKE 'record not found: privy_wallet_mapping%'`: 09-21 6 (1 user), 09-24 1, 09-26 103 (1 user), 09-27 5 (another user). PostHog 7 d `trade:fail` reason `internal` 112 (3 users; 103 on 09-26), no `stage` property → the execute path (`routes/trades.rs:1084-1107`). The same user had 80 successes on 09-26 and 53 on 10-01, so the mapping is transiently absent. Code: `crates/st-signing/src/privy.rs:1035-1043` `lookup()` reads a process-local DashMap and returns `AppError::NotFound{entity:"privy_wallet_mapping"}`, rendered as "Something went wrong — please try again." (`st-common/src/error.rs:488`); 2 st-api pods, so a warm map on one pod does not help a request routed to the other. Impact: a user retried ~100 times in a day and could not trade; the error is labelled `internal` so nothing points at the wallet layer. Fix: fall back to DB/Privy on a map miss, warm the map on login, label the error `wallet_not_ready`; T60 per-pod miss counter |
| F-193 | S2 | CONFIRMED (prod Postgres + Loki + alerts, 2026-10-03) · cause HYPOTHESIS (T61) | — | **Auto-tune is not running: 96 of 162 enabled tuners are due and only 7 ran in 7 days; st-ai tuner turns fail `bad_request` and 8 Tuner alerts fire fleet-wide.** `bot_tuners` joined to active funded bots: enabled & due (`trades_since_last_run >= trades_per_run`) = 96, ran in 24 h = 5, ran in 7 d = 7; enabled & not due = 66 (45 ran in 24 h). Loki `{app="st-ai"} |= "ERROR"` 6 h: 102 × `tuner tuner_research turn failed … outcome=bad_request`, plus `POST /internal/tuner/research 502 Bad Gateway`. Firing since 10-02 17:44Z: `TunerFailing` × 6 models (claude-haiku-4-5 90 consecutive, glm-5p3 91, glm-5p2 87, kimi-k3 60, gpt-5.6-sol 4, sonnet-4-5 5), `TunerFailingFleetWide`, `TunerLabCycleFailed`, `TunerOwnerBudgetStarving`. Support chats 09-27, 10-01, 10-02: "review due but not completed" (1 user, 3 turns). Impact: the promised review never happens. The provider 400 body is not logged (only `outcome=bad_request`), so the cause is unproven. Fix: log the 400 body; alert on due-but-unrun tuners (T61) |
| F-194 | S2 | CONFIRMED (prod Prometheus + Loki + code, 2026-10-03; re-checked 2026-10-23: still open, cause moved to ClickHouse, needs Anand) | — | **`/internal/ai/market/guardrails` returns 503 on every probe (642 in 24 h): `ST_AI_CH_RO_PASSWORD` is unset on prod st-api, so the AI free-form market-query tool is permanently withheld.** `increase(http_requests_total{path="/internal/ai/market/guardrails",status="503"}[24h])` = 642.7 (the only 5xx path besides 2 × 502). Loki `{app="st-api"} |= "guardrail"`: every hit `WARN guardrail probe refused: ST_AI_CH_RO_PASSWORD is not set` (~every 2-5 min, both pods). Code: `routes/internal_ai.rs:3559-3566` → `market_role_unconfigured()` → 503; `router.rs:646-648` offers the query tool only after this reports bound. Impact: AI chat cannot answer free-form market-data questions in prod; the feature is silently off. Fix: set the secret (hand step for Anand) or stop probing when the role is known-unconfigured **Prod check 2026-10-23 (`1fbc17121`, batch 01 session 9c49bbbb): needs Anand: 503 = 272.4/24 h (18.2/h) at 2026-10-23 14:00Z. `ST_AI_CH_RO_PASSWORD` is now IN prod `trenchers-secrets` (SOPS `k8s/frankfurt/secrets/secrets.enc.yaml`, prakhar `e400fab8e` 2026-10-13; the "not set" WARN has 0 prod hits in 7 d) but prod `clickhouse-0` has no `st_ai_ro` user, no `st_ai_sql` profile, no `ST_AI_CH_RO_PASSWORD` env and no `users.d/st-ai.xml` mount (manifest `k8s/frankfurt/data/clickhouse.yaml` lines 1179-1385 / 1487-1502 / 1568-1569 merged, never applied; that file is hand-applied only), so every probe now fails `Code: 516 st_ai_ro: Authentication failed` → `Unverifiable` → 503 (`internal_ai.rs:3663-3668`), ~210-260/day since 10-17. Fix = SQL role on the running server, no restart (the 2026-10-13 tracker-users precedent `scripts/clickhouse/wt-ch-users.sh`, commit `1430e85a4`): a PR for `scripts/clickhouse/st-ai-ch-user.sh` + manifest cleanup on Anand's go, staging first (staging has the SQL user but its secret lacks the key: 22 × 503/24 h, the inverse gap), then the prod run by Anand; st-api needs no restart. "Stop probing" alternative rejected (~270 probes/day, negligible; the probe is what proves the fix). Hand steps on TRE-5819.** |
| F-195 | S4 | CONFIRMED (PostHog + Prometheus 7 d / 24 h, 2026-10-03) | — | **Live trade funnel: 325 `trade:fail` vs 217 `trade:execute` in 7 days; 201 failures are `insufficient_balance` at `prepare`/`client_signed` from 12 users, because the UI lets a user submit more than balance plus fees.** PostHog 7 d: `trade:fail` 325 (insufficient_balance 201 / 12 users, internal 112 / 3 users = F-192, validation 12 / 4), `trade:execute` 217 (buy 138, sell 79); `/trade/swap/prepare` 400 = 93.1 of 642 calls in 24 h (14.5%). Fix: FE pre-validates balance including fees before `prepare`; split user-side shortfall from fee shortfall in the reason |
| F-196 | S1 | CONFIRMED (prod ClickHouse + chain `getTransaction` + code, 2026-10-03; re-run by the orchestrator: 62 fills / 2 h) | 2 | **PumpSwap fills larger than about half the pool are priced WITHOUT the pool's virtual quote reserve, printing false crash wicks (up to -98.6%) on the chart and the tape.** Code (`origin/dev` 3bdeb575c): `parsers/pump_swap.rs:280` `V_CROSS_CHECK_BAND = (0.5, 2.0)`; `:454-476` `effective_quote_reserve()` drops V whenever the fill's EXECUTED average ratio `quote_amount/base_amount` is outside 0.5-2.0× of spot `(Q+V)/B`; any fill with price impact >2× fails this by construction. `bin/st-indexerd.rs:28008` (`eff_quote = e.effective_quote_reserve()`), `:28055-28057` (`vetted_v = eff_quote - pool_quote_reserve` → row `virtual_sol_reserves`); `candles_1s_mv` prices PumpSwap rows on `(real_sol + virtual_sol ± sol)/(real_tok ∓ tok)`, so a row with `virtual_sol_reserves = 0` is low by `S/(S+V)`. Data (2 h, `ohlc_main = 1`, window `PARTITION BY mint, pool ORDER BY slot, tx_index, event_index ROWS UNBOUNDED`): rows with `virtual_sol_reserves = 0` whose neighbours both carry V: sells 28 (28 mints, median trade = 76% of pool, `post/next_pre` median 0.823, p10 0.80), buys 34 (34 mints, median trade 2.46× pool, `post/next_pre` 0.93); the lane's 6 h read: 106 buys + 79 sells, sell p10 0.093, min 0.014. Chain: `4zWNzT8Luxfk7PgyWysqMfmPxpQFyZ7xmzgfKAYGpump` pool `Gmv25XDY…` slot 452,874,526 sig `2dABL9x3…`: pool WSOL vault delta −676,733,650,024 = 678.09 SOL gross − 0.2% LP fee; constant product WITHOUT V gives 663.0 SOL, WITH V = 17.5845 SOL gives 678.09 → only the V-inclusive math reproduces the chain, so the `vsr = 0` row is wrong (same on `EDm7RKU…` sig `37xMwXCt…`, 632.53 SOL). Chart: of the 78 unvetted sells, 21 `candles_1m` bars (27%) have `low` exactly equal to the unvetted post price; median `next_pre/bar_low` 3.95×, max 20,952×. Impact: every pool-sized PumpSwap fill (graduation snipes, dumps) prints a bar whose low (sells) or open (buys) is 7-98% below the real price, the tape shows the same number, and the API bridge (F-199) then rewrites the next open to hide the step; ~185 rows / 6 h on ~184 mints, exactly the moments traders watch. Fix: vet V against the constant-product value implied by the fill itself (`V_impl = out·(T+ΔT)/ΔT − S`, accept within a few % of the decoded tail) or against the pool's previously accepted V (a per-pool constant); reprice affected rows · **Round 2 (2026-10-03 ~09:05Z):** SCOPE NARROWED. OQ-S9 REFUTED: the 708 all-zero-V pools (29.7% of active PumpSwap pools, 32.8% of rows in 1 h) are truly V-less: 3 sells checked on chain reproduce the WSOL vault delta with plain constant product `S·ΔT/(T+ΔT)` (ratios 0.9998 / 0.9980 / 1.0000 = LP fee), solved V ≈ 0, and the pool accounts' `virtual_quote_reserves` at `Pool[245..253]` (`st-engine/src/pumpswap.rs:342`) are 0. The defect is only the V > 0 pools whose pool-sized fill fails the 0.5-2.0× band (the 62 rows / 2 h measured). OQ-S10 CONFIRMED: the live card price uses the SAME vet (`registry/mod.rs:18371` `eff_quote_raw = e.effective_quote_reserve()`, `:18454-18475`, committed `:18560`), so the card and the row move to the V-less value together: no disagreement, but both low by (Q+V)/Q on that fill |
| F-197 | S2 | CONFIRMED (prod ClickHouse 2026-10-03; re-run by the orchestrator) · consumer impact INFERRED (code) | 4 | **`mint_price_summary.ath_high` disagrees with the served candles for 785 of 6,597 active mints: 66 above (12 of them the u64::MAX/1e18 sentinel 18.446744073709553), 719 below.** Query: active = mints in `candles_1m` last hour; `max(ath_high)` vs `max(high)` over `candles_1m`: `6597 | above×1.001 66 | above×10 10 | below×0.999 719 | sentinel 12` (lane read 1 h earlier: 6,614 / 65 / 9 / 740). Above: `XsfCC9VL4DamVGNgdJpfLXB3sBVa158Gbx8sh7NzmTk` ath 4,101.91 vs candle max 0.04977 (82,415×). Below: all 719 have `candles_1m` older than `candles_1s` (TTL 30 d vs 365 d; summary rows start 2026-08-08), median candle-max/ath 2.5×, max 1.34 M× (`4NGbC4RR…bonk`). The summary never retracts (`foreign_quote_repair.rs:695`); `mint_price_summary_mv` is `max(high)` over `candles_1s` INSERTS, so it survives later lightweight deletes (F-167 repairs). Consumer: `ath_candle_floor.rs:27-36` raises the card peak (`TokenState::ath_price_sol`, drawn as the chart's ATH line via `ath_market_cap_usd`, FE `terminal-chart-ath-line-controller.tsx:19-35`), raise-only. Impact: for poisoned mints the ATH line sits orders of magnitude above any candle; for mints older than the summary the floor is useless (candles above the ATH line, the symptom the floor lane was built to fix). Fix: rebuild the summary from `candles_1m` (365 d) with a finite/sane-high guard; make candle repairs retract it |
| F-198 | S2 | CONFIRMED (code + docs + `quote_price_log`, 2026-10-03) | 4 | **The USD / market-cap chart converts the WHOLE history with ONE current SOL/USD rate, so every historical USD bar is off by SOL's move since that bar (up to ~7% over the 30-day window).** `trenchers_fe` `src/lib/tradingview/pulse-candles.ts:401-423` `terminalCandleToTvBar(c, solUsd, …)` multiplies every leg by one `solUsd`; `docs/terminal-chart.md:2444` "A series converts at one rate and one supply", `:2622` "the most correct answer is a per-candle historical rate … a follow-up"; backend stamps `current_sol_usd` (`http_server.rs:1052-1053`). `quote_price_log` (sol_usd > 0): 2026-09-26..10-03 min 116.39 / max 124.88 (7.3%); 10-02 alone 117.28-123.69 (5.5%). Documented as a follow-up, never filed. Fix: serve a per-bucket `sol_usd` with the candles (`quote_price_log` is 5-min dense, 289/289 buckets in 24 h) and convert per bar |
| F-199 | S3 | CONFIRMED (prod data + Prometheus + code, 2026-10-03) | 4 | **The API bridge rewrites 3% of adjacent 1m bar opens (and widens high/low) and its counter cannot say why; a systematic 0.1-0.5% pre/post mismatch on Raydium CPMM is one cause, F-196 another.** `room_bars.rs:267` `BRIDGE_TOLERANCE_REL = 1e-3`, `:300-322` `bridge_series`. Last hour, all mints, `candles_1m` with `lagInFrame(close)`: 19,746 adjacent pairs, 598 would bridge (3.0%), 271 >1%, 14 >10%, 495 mints. Prometheus 6 h: `st_indexer_candle_bridged_total{surface="api"}` 96,194 vs `st_indexer_candle_reads_total` 76,881 (>1 bridged bar per read). Same-pool consecutive-pair breaks >0.1% (30 min): Raydium CPMM 15.2% (samples 0.9988-1.0053, fee-side accounting), launchpad 12.4%, stonkfun 9.7%, pump.fun venue 1,734 of 155,386 (1,283 same-slot, all `virtual_sol_reserves` flipping 17,584,505,288 ↔ 0 = F-196). Impact: steps from F-196 and missing trades are smoothed over; the FE sees only `bridged: true`. Fix: label the counter by cause (same-pool price-basis change vs gap, T69); fix the CPMM pre/post fee basis |
| F-200 | S3 | CONFIRMED (prod Postgres + code, 2026-10-03; re-run by the orchestrator) | — | **The Rewards win rate counts the FINAL LEG's PnL, not the round trip: 12.3% of winning live round trips (60 of 487 in 7 d) and 17.9% of paper ones (9,550 of 53,535) are booked as losses.** `BotTradeClosed` is emitted on the leg that takes the position flat (`crates/st-sniper/src/bot_engine.rs:13286`) and carries both `pnl_lamports` (leg) and `position_pnl_lamports` (round trip; `st-common/src/types.rs:3336-3352`); `trade_hooks.rs:561-577` records the win as `pnl_lamports > 0` → `repo_bot_points.rs:38-63` `bot_points.trades_won/trades_total` → `win_rate` → consistency multiplier (`trade_hooks.rs:502-526`). Query: closing sells 7 d joined to bots: live `rt_won 487, rt_won_leg_lost 60, rt_lost_leg_won 0`; paper `53,535 / 9,550 / 0` (a laddered exit's last slice is the loser). Lifetime: 285 of 414 bots updated in 7 d disagree (`eaa4d2…`: points 1,369 wins vs 2,680 by stamps). Fix: `position_pnl_lamports.unwrap_or(pnl_lamports) > 0` in `on_bot_trade_closed`; one-off recount of `bot_points` |
| F-201 | S3 | CONFIRMED re-observed; tracked as [TRE-3437](https://linear.app/trenchersai/issue/TRE-3437) (High, Backlog since 2026-09-11, no state change) | — | **`GET /bots/{id}/stats` win/loss counts sell LEGS, not round trips, and that figure reaches the arena, the AI and the MCP.** `repo_bots.rs:4744-4760` doc admits it; SQL `COUNT(*) FILTER (WHERE pnl_lamports > 0)` ~`:4790`. 30 d live bots with ≥20 sells: `8c0835…` leg win 51.5% (211/410) vs round-trip 33.9% (87/257); `7fb094…` 55.4% vs 39.9%; `130d2a…` 63.8% vs 47.6%. The FE KPI strip reconstructs round trips itself (`use-bot-metrics.ts:150-195`), so the dashboard is right while `st-mcp/src/tools/bots.rs:418-533`, arena and AI read the leg figure. Fix: the TRE-3437 flip after a `position_pnl_lamports` backfill |
| F-202 | S2 | CONFIRMED (prod schema via `pg_constraint`, re-run by the orchestrator; data + code by the lane, 2026-10-03) | — | **Hard-deleting a bot cascades away its trades, the platform fee ledger, points and tx attempts, and leaves notifications pointing at a bot that no longer exists.** `pg_constraint` on `bots`: `bot_trades`, `fee_ledger`, `bot_points`, `bot_tx_attempts`, `bot_positions`, `bot_trade_failures`, `bot_withdrawals`, `bot_sweeps`, `bot_tuners`, `tuner_runs` are `ON DELETE CASCADE`; only `rakeback_accruals`/`rakeback_claims` are `SET NULL`, `bot_wallets`/`bot_funding`/arena tables `RESTRICT`. Route `DELETE /bots/{id}` (`routes/bots.rs:4063-4107`) requires only not-running + wallet retired ("every other dependent table cascades by schema"). Data: of the latest 100k `bot_notifications`, 179 rows belong to 2 bot ids with no `bots` row, both deleted ~2026-10-03: `0d7d4a…` 75 buy + 74 sell notifications (Σ sell 4.197 SOL, Σ pnl −0.894 SOL, 42 "Buy didn't land" warns ⇒ live), `b37bde…` 398 buys of 0.1 SOL + 397 sells (Σ pnl −1.071 SOL); both `has_trades = false`. Impact: the user's lifetime realized PnL silently loses the deleted bot's results (portfolio reads `bot_trades`), fee revenue / rakeback basis loses rows, notification deep links 404. Fix: tombstone (`state = 'deleted'`) instead of DELETE, or `SET NULL` on `fee_ledger.bot_id` and refuse delete while `bot_trades` exist; FE hides notifications whose bot is gone · **Re-observed 2026-10-03 (Lane H):** the money is measurable: **4,865 `rakeback_accruals` (`source = 'bot'`) whose `fee_ledger` row no longer exists** (`bot_id` NULL via SET NULL): fee 6,137,331,062 lamports, accrued 3,027,865,399, 9 users, 08-07..10-03; Σ confirmed `treasury_sweeps` 34,092,314,307 − Σ realised SOL `fee_ledger` 27,953,812,892 = 6,138,501,415 ≈ the orphaned fees (Δ 1,170,353): the fee ledger is missing exactly the deleted bots' fees (~6.14 SOL). `bot_points` cascades too: 2 users (`7b0e5d0b…` 27,734 gold, `16c7709c…` 15,924) have `user_volume_daily` but no bots/trades/fee rows; user `390b8c45…` trading_gold 5.38 M vs Σ `bot_points` 387k with 132 orphaned accruals |
| F-203 | S4 | CONFIRMED effect (chain vs DB, 2026-10-03) · cause INFERRED (T63) | — | **Failed-but-landed bot transactions are never charged: `bot_tx_attempts.cost_lamports` is 0 on all 2,740 resolved attempts in 7 d while the chain charged 15,000 lamports each.** Wallet `F2irst…` (bot `7fb094…`): 10 attempts landed with `InstructionError Custom 6042/6001/6003`, payer delta −15,000 lamports each (150,000 total); all 10 present in `bot_tx_attempts` with `cost_lamports = 0`, resolved. `tx_cost_resolver.rs:215-250` `classify()` would `Charge(15_000)` on `Some(-15000)`, so `wallet_sol_delta_lamports` must be returning `None` until the OLD cutoff writes them off as Free (`client.rs:2286-2291` fail-safe). The free balance and reconciliation subtract Σ `cost_lamports` (`repo_bots.rs:1528-1542`), so they read ~0.00015 SOL high per failure. Fix: find why the delta is None (RPC shape vs parser); T63 counts settles at 0 past the cutoff · **Round 2 (2026-10-03 ~09:05Z):** cause CONFIRMED, hypothesis refuted: not a None on failed txs but SIGN LOSS. `st-solana/src/client.rs:929` returns `i64::try_from((post - pre).abs())` (documented "always ≥ 0"), while `st-botd/src/tx_cost_resolver.rs:71` charges only on `Some(delta) if delta < 0`; every readable attempt is therefore `Free`. Loki 6 h: 100/100 `tx-cost resolver: attempts settled` lines carry `charged_lamports=0` (119 settled); PG 7 d: 2,754 attempts, 0 with cost > 0, 157 without a `bot_trades` row (the reverted set) all settled at 0. The other caller `bot_engine.rs:15735` wants the magnitude, so the fix is a signed variant for the resolver, not a global sign flip. T63 no longer needed |
| F-204 | S3 | CONFIRMED (prod Postgres + ClickHouse `mint_daily`, 2026-10-03) | — | **Live bots, including archived ones, hold open positions on tokens that no longer trade: 260 of 328 old-position mints had 0 trades in 7 days, carrying 276 open positions, 33 of them live (oldest 2026-07-27).** 328 mints whose newest `bot_positions.opened_at` is >7 d old; `pulse.mint_daily`: 181 last traded 8-30 d ago, 79 >30 d. Live positions older than 30 d: 29 on 12 ARCHIVED bots (Σ `sol_cost` 1.508 SOL) + 2 on dormant active bots (0.030 SOL). The write-off path exists (`repo_bots.rs:3832`, reason `write_off`) but ran only for paper in 7 d (1,340 rows, 1 bot = F-190). Impact: deployed-SOL and open-position views carry dead tokens at cost basis forever; archived bots still "hold". Fix: write-off sweep for positions whose mint has no trade in N days or whose bot is archived · **Re-observed 2026-10-03 (Lane H):** 92 open positions (33 users, 9.65 SOL cost basis) untouched > 30 d |
| F-205 | S3 | CONFIRMED (prod Postgres, 2026-10-03) · cause INFERRED | — | **Seven users exist twice under the same e-mail with two different Privy ids; three pairs own bots on both accounts.** `SELECT lower(email), count(*) FROM users GROUP BY 1 HAVING count(*) > 1` → 7 pairs, all with a `privy_did` on both rows (distinct), 3 pairs with bots on both, 0 pairs trading on both in 7 d. `users_privy_did_key` prevents DID duplicates; nothing dedupes e-mail. Impact: the same person sees an empty account on one login path. Fix: unique on `lower(email)` with a merge procedure, or Privy linked-account resolution at login |
| F-206 | S4 | CONFIRMED (prod Postgres, lane read 2026-10-03; the orchestrator's re-run hit the 5 s proxy limit) | — | **806 of the latest 100k `bot_notifications` reference a `bot_id` that is not in `bots`: 627 use the nil UUID `00000000-…` (kinds `balance`, `funds`, ~50 users; writer not located in code) and 179 belong to the two deleted bots of F-202.** Reader `repo_bot_notifications.rs:189` does no join, so clients receive them and their deep links 404. Fix: a user-level notification shape instead of the nil bot id; join or filter on read · **Round 2 (2026-10-03 ~09:05Z):** cause CONFIRMED (OQ-S14): st-api's notification writer `bot_id_of` (`crates/st-api/src/main.rs:68-82`) matches only BotTradeOpened/Closed, BotBuyRejected, BotBuyClamped, BotConfigUpdated, BotError and falls back to `Uuid::nil()`; `TradingEvent::BotBuysPaused`/`BotBuysResumed` DO carry `bot_id` (`st-common/src/types.rs:3463-3466`, `:3480-3482`) but are not in the match. PG 24 h, `bot_id = nil`: funds/paper_spent 235, balance/NULL 217, balance/low_balance 42 = exactly the three variants. Fix: add the two variants to `bot_id_of` |
| F-207 | S4 | CONFIRMED (prod Postgres, 2026-10-03) | — | **`bot_engine_heartbeat` is never pruned: 247 instance rows, 1 live (`last_seen` 6 s).** Fix: delete rows older than N hours on heartbeat |
| F-208 | S2 | CONFIRMED (prod ClickHouse version history + code, 2026-10-03; counts re-run by the orchestrator) | 3 | **Re-adopting an evicted card rewrites its identity: name/symbol/image/creator are lost, the launchpad is relabelled and `created_at`/`graduated_at` reset.** Active = mints with a trade in 24 h (89,805; 88,707 carded). `token_card` all versions: latest row nameless while an earlier row was named: **1,175**; latest `identity_src = 'unknown'`: **4,050 (4.6%)** (all `name = ''`; pump.fun 2,554 of which 1,338 have a named `pulse.creates` row and 924 a named earlier card version; stonkfun 1,049, 909 with a named creates row); `argMax(created_at) > min(created_at) + 1 d`: **2,952** (drift p50 275 h, p90 692 h). Example `27NyeDQRmd5XoW11y8pbeaYbBYLZtuzCoxHCCc68fcmB`: ver 2026-09-14 `RandyCoin`/`RNDY`, image, `identity_src = stream` → ver 2026-09-25 18:15 `name = ''`, `identity_src = unknown`, `created_at` reset 09-14 → 09-25. Creator: active pump.fun GRADUATED cards 15,025: `creator = ''` while `creates.creator != ''` on **4,339 (29%)**, `image_url = ''` with `uri != ''` on 4,982 (33%) (on-curve: 0 of 641); re-adoption constructors write `creator: String::new()` (`registry/mod.rs:4329`, `:4447`), `repair_creator` (`:19747`) is reached only from `creator_repair.rs:1337`. `graduated_at = epoch` on **4,557 of 15,021 (30%)** active pump.fun graduates (`token_card.rs:831-834` writes 0 when `migration_anchored = false`); `graduated_at < created_at` on 357. Launchpad flips across versions: **384** (`pump.fun → pumpswap_native` 89 graduates, e.g. `C5xph2yL…pump`: graduate 09-13, re-adopted 09-22 as `pumpswap_native` creator dropped, 09-25 nameless + age reset, 09-27 named again but still `pumpswap_native`; `meteora_damm_v2_native → raydium_clmm_native` 45 with `graduated` 0→1). `registry_metadata.rs` caps retries (`IDENTITY_SWEEP_MAX_ATTEMPTS = 40`, `IMAGE_FETCH_MAX_ATTEMPTS = 10`); nothing consults `pulse.creates` or the previous card row on re-adoption. Impact: "unknown" name and no logo on 4.6% of traded tokens (half had a known identity), no dev on 29% of traded pump.fun graduates, wrong age/platform badge (`token-detail-page.tsx:215`), graduation state flips (`terminal-token.ts:571 is_migrated = migrated_at > 0`). Extends F-122 (history/age) and F-132 (evicted card reads back empty); F-126's last-write-wins is the mechanism. Fix: re-adoption seeds identity/creator/created_at/launchpad from durable sources (`pulse.creates`, last card row); `unknown` must never replace a named identity; one-off repair from `pulse.creates` · **All-rows extent, 2026-10-03:** `pulse.token_card FINAL` with `creator = ''` whose `pulse.creates` row has a creator: ~35,900 (pump.fun/create 33,631, last created 09-19; pump.fun/stream 104, 29 in the last 7 d; pumpswap_native 698+25). Example `HF8KWCEc…Aapump` (`Cheesecake`, graduate 08-27) rewritten 2026-10-03 05:04Z still with `creator = ''`. The creates identity rung reads name/symbol/uri only (`identity_ch.rs:256-266` at `200010ba4`), so it cannot heal the creator. |
| F-209 | S2 | CONFIRMED (chain + code + prod ClickHouse, 2026-10-03) | 3 | **About 2,400 traded pump.fun cards still show the fee-sharing recipient as the creator; the learn-once fix stops new cases but nothing repairs old ones.** `token_card FINAL` ⋈ `creates FINAL`, active pump.fun, `card.creator != '' AND card.creator != creates.creator`: 1,458 on-curve + 926 graduated = **2,384 (3.4%)**. Chain: mint `46vjpxudPhmNwSaBQL2aX2goqrBndL1afQJnYJcCi585`, create sig `aX1U957…`: CreateV2 accounts[5] (signer) = `Dw7ebSAp…` = `creates.creator`; the card's `BspzXraE…` is not among the CreateV2 accounts (same tx logs `CreateFeeSharingConfig`) → it is the TradeEvent fee recipient. By create day: 09-24 3,927/24,242 … 09-29 3,849/43,344 mismatched; 09-30 5/49,330; 10-01 1; 10-02 1; 10-03 0 → fix `b6a73ea75` (`registry/mod.rs:31077-31105`) live since ~09-30, but `repair_creator` refuses known→known (`:19758-19760`). Impact: wrong dev wallet, dev-sold and dev% for those tokens. Fix: one-shot ClickHouse-driven repair: pump.fun cards where `creator != creates.creator` take the CREATE's |
| F-210 | S1 | CONFIRMED (prod `holder_snapshots` vs chain `getTokenAccountsByOwner`, 2 of 2 checked, 2026-10-03) · served path INFERRED (code) | 3 | **The served holder top-10% for cold-but-traded tokens is days stale and wrong on chain: 1,129 active mints report a top holder of exactly 793,100,000,000,000 (a full pump.fun curve) written AFTER graduation; the two checked on chain hold 0.5% and 0.** Newest `holder_snapshots` row per active mint (3 d): `source = 'largest'` for 1,455 mints (1,239 graduated pump.fun); 1,102 have top10 > 75% (avg 85.4%); **1,129 have `top_balances[1] = 793,100,000,000,000`**, 1,128 of those rows written after graduation; age p50 56 h, p90 343 h. Chain now: `C3YGv1EB…` (mint `F4wW1G…`, served 79.31% / top10 98.25%) holds 4,961,540,013,649 raw = 0.5%; `8xa4h392…` (mint `2qeud9…`, served 79.31% / 99.31%) account closed, 0. The last `gpa` rows for the same mints agree with the stale value (avg 94.1%): both lanes stopped refreshing once the card left the visible set (`holder_reconciler` trues up VISIBLE tokens, `st-indexerd.rs:25064`); `holder_snapshot_read.rs:282 newest_row_sql` serves the newest row with no age gate. Impact: holder concentration shown to users and used by bot safety filters is wrong by 80+ points on ~1,100 traded tokens. Fix: age-gate the served snapshot (mark stale / re-read on demand); refresh by "traded in 24 h", not only "visible" (T68) · **Round 2 (2026-10-03 ~09:05Z):** mechanism CORRECTED (OQ-S16a refuted): the 793.1 M rows were RIGHT at write time, not copied stale. For 3 mints the only snapshots (2/2/1 rows) were written 8-23 s after graduation, when one wallet had bought the whole curve (one `buy` of 793,100,000,000,000 raw for 85.0 SOL at the graduation block); 8-9 s later that wallet distributed everything by SPL transfers (mint `2DWfLx5K…`: 214 txs at slots 452,885,197-201, balance now 0), which `trades` never sees. The defect is therefore "no refresh after the first snapshot once the card leaves the visible set", and the top holder shown is a bundler who has already dumped. Severity unchanged |
| F-211 | S2 | CONFIRMED (prod `holder_state` vs chain, 2026-10-03) · settles F-123: the durable book is the wrong side | 3 | **The durable holder book sums to more than the supply on 38% of books marked complete; one bootstrap row is 8,087× the chain balance.** 200 random active mints with `holder_book_meta.complete = 1`: `sum(balance_raw) > supply × 1.01` on **76/200**, > 1.10 on 41, > 1.5 on 10, ratio p99 1.84; `|recount − holders_est| > 10%` on 101/200, recount > 1.5× est on 38. Mint `Bz4GE2tHtkKBjHD4PWPLQMZ8H1oqNyHhz6ot4dbnGayB` (complete, holders_est 211): book owner `FhVo3mqL…` = 936,826,198,606,738 (`source = bootstrap`, slot 452,874,678, written 08:07:34Z today) vs chain `getTokenAccountsByOwner` = 115,852,781,708; the second-largest `HLnpSz9h…` 741,697,003,266,621 matches chain. Same-mint `gpa` snapshot top10 = 24%; the book would give 93.7%. Fix: bootstrap rows must be superseded by the walk (ver ordering); sum-vs-supply invariant on `complete = 1` books (alert + demote to incomplete, T67) · **2026-10-26:** blocks TRE-8130 (flip `HOLDER_DURABLE_TRUST` to `on`). The shadow verdict counted 62% of books `trusted` (7 d to 10-25), which F-211 shows does not mean correct; nothing may be served from the book before this is fixed · **Re-checked 2026-10-26** (TRE-8130, 200 complete + supply-resolved books touched in 7 d): sum > supply × 1.01 on **14/200** (was 76), > 1.10 on 3, > 1.50 on 2, < 0.50 on 1, ratio p99 1.18; `abs(owners − holders_est) > 10 %` on **136/200** (was 101); a `source = bootstrap` row is still the live row for 26 % of balances (162/200 mints). Better, not fixed; stays OPEN |
| F-212 | S3 | CONFIRMED (chain `getTokenSupply`, 2026-10-03) · latent | 3 | **`holder_book_meta.supply_raw` is 1000× low for 128 traded 9-decimal tokens.** Card vs book supply, active, both resolved (47,571 compared): card/book in [900, 1100] on **128**, all `decimals = 9`, none `complete = 1`; 2 the other way. Chain: `DQhnnyvnFxY7QfcfGd4d42KnicaKFkwCbNE4GNe3hWM1` = 999,975,850,866,817,744 (card ✓, book 999,975,850,866,817 ✗); `7MsJCvDi…` 49,360,435,049,152,981 (card ✓, book 49,277,512,602,900 ✗). `effective_supply_raw` (`holder_state_reader.rs:494`) prefers the registry when resolved, so the impact is confined to cold reads. Separately UNPROVEN (OQ-S13): 6 `meteora_damm_v2_native` recompute snapshots show dev% > top10% (e.g. `5HZHyEci…` dev 80.0% vs top10 6.6%); hypothesis "creator" = pool funder, dev% = LP share |
| F-213 | S2 | CONFIRMED (prod ClickHouse 2026-10-03; count re-run by the orchestrator) · user effect INFERRED (F-132 behaviour) | 3 | **1,098 mints traded in the last 24 h have no `token_card` row at all, 48 of them with ≥20 trades in 7 days.** `DISTINCT mint FROM trades (24 h) NOT IN token_card` = **1,098** of 89,805 (lane read: 1,102; 1,040 venue pump.fun, 3,878 trades, 1,559 SOL; 1,014 born < 24 h, trades/7 d p50 1). `GG5hbrs4HjiXTC3og7NKPabTXVtkzZsM6MnPAH8Ypump`: 505 curve trades, 175 traders, 234 SOL in 25 h, no `creates` row, no card. Impact: a real, actively traded token has no card, so its page reads back empty (F-132). Fix: card creation from the first trade when no create was seen; T65 gauge |
| F-214 | S4 | CONFIRMED (chain `getAccountInfo` on 24 cards, 2026-10-03) · scale INFERRED | 3 | **Card supply is stale on burning Token-2022 graduates: market cap overstated up to 6.4% in the sample.** 24 random active resolved cards: decimals 24/24 match; supply 11/24 exact, **13 differ, all card > chain** (burns), e.g. `2EUKLvNQ…mine` card 994,846,517,613,896 vs chain 930,963,652,732,019 (−6.4%), `4uhfc15k…` −5.4%, `8kAXCxnD…` −5.2%; 10 of 13 are Token-2022 pump.fun/DBC graduates. The refresh lane re-resolves VISIBLE cards only (`registry_supply.rs`, `SUPPLY_REFRESH_SECS`). `8TtNinSACtBZSaExfFv7Z4qmumUqqSgaY6BgrTvKVNAG` (stonkfun) `supply_resolved = 0` while chain = 1e15. Card vs `holder_book_meta` supply differ > 1% on 3,960 of 13,864 (28.6%) active pump.fun graduates. Fix: refresh supply on trade for Token-2022 mints, not only when visible |
| F-215 | S3 | CONFIRMED (prod ClickHouse, 2026-10-03) | 3 | **`token_card.graduated` and `pulse.graduations` disagree in both directions.** Active: pump.fun `graduated = 1` with no `graduations` row **4,517** (4,516 with `graduated_at = epoch`; only 84 have a `creates` row; `graduations` horizon starts 2026-06-12 → pre-history re-adoptees, ties to F-208). AMM natives marked `graduated = 1`, `graduated_at = epoch`, no row: orca_native 180/184, raydium_clmm_native 152/165, raydium_cpmm_native 131/132, dlmm 86/92 (`graduated := phase == Migrated`, `token_card.rs:829`). Reverse, `graduations` row but card `graduated = 0`: stonkfun **35** (F-096 residual), `meteora_damm_v2_native` **45** (DBC graduates adopted as DAMM natives, cf. F-139). `graduated_at` vs the graduation row > 60 s: 37 pump.fun, 14 DBC. Fix: one graduation truth (the `graduations` row) feeding the card; natives never `graduated = 1` |
| F-216 | S2 | CONFIRMED (chain `getTransaction` vs prod `pulse.trades`, 2026-10-03; statistics re-run by the orchestrator) · mechanism UNKNOWN (T70) | 2 | **PumpSwap transactions with three or more fills lose every fill after the second: a 4-wallet sell bundle is stored as 2 sells, and the maximum `event_index` over a million PumpSwap signatures is 2.** Chain: `dGkm9Gy1zSkYTam6CnBb24n4EL5qcFAQr1CRK4KgTEA3uUdcWk5A6ZvotZyKW8x5EDQQ8pXLxaiG4S5Y7dy99tU` (slot 452,861,145, version 1, `err null`): 4 top-level `pAMM…` `Sell` instructions by 4 users (`5Ajqq…`, `6zuya…`, `9vfkf…`, `HAfSS…`), 419,851,773,425 raw each; pool quote vault −131,106,813 lamports (= 4 × ~32.8 M); 4 `SellEvent` `Program data:` lines, log not truncated. Stored: `WHERE slot = 452861145 AND signature = 'dGkm…'` → **2 rows**, `event_index` 0 and 1, traders `5Ajqq…`/`6zuya…`, 32,869,980 / 32,812,065 lamports; `trades_unpriced` for the sig: 0 rows. Statistics (slots 452,840,000-452,880,000, 1,029,624 PumpSwap sigs): rows/sig = 2 on 28,575, ≥ 3 on **1**, `max(event_index) = 2`; the lane's wider read (2,995,814 sigs): 141,072 with 2 rows (128,956 with 2 distinct traders), 3 sigs with 3 rows (all ONE trader), 0 with ≥ 4, 0 with ≥ 3 distinct traders. Other venues do not show the ceiling: pump.fun curve `sell` up to 5 rows/sig, `damm_v2_buy` up to 13. Not attribution (`st_indexer_log_event_refused_total{venue="pumpswap"}` 0 in 24 h), not the writer (`decode_funnel{venue="pumpswap"}` writer_sent 10,364,461 → stored 10,363,724, refused 0, send_failed 0), not deferral (`deferred_parked_by_scope_total{scope="in_scope"}` 2). Code read end to end with no cap found: `parsers/log_attribution.rs:643-720` pushes every own event; `number_live_pumpswap_fills` `st-indexerd.rs:4898-4922`; the per-fill loop `:21083-21330` iterates all fills; writer key `(signature, event_index)` `persistence/clickhouse.rs:52, :2076`. Remaining drop exits are inside `apply_routed_pumpswap_fill` (`if !outcome.counted { return false }` ~`:2800`) ← `TokenRegistry::handle_pumpswap_trade_outcome` `registry/mod.rs:18306` with NOT_APPLIED at `:18313` (pool unrouted), `:18316` (cardless), `:18320` (empty reserve), `:18557` (stale dust), `counted: false` `:18644` (dust), `:18951` (commit refused by `commit_card_inner`, incl. `state_obs::is_stale_price_commit`). HYPOTHESIS: the 3rd+ same-slot same-card fill is refused as a stale commit. Impact: exactly the sniper/bundler sells users and bots watch are missing from the tape, volume, holder PnL and sell counters. Fix: label and count every NOT_APPLIED / `counted: false` exit (T70); store the `pulse.trades` row before the card commit so a refused card update never drops the trade |
| F-217 | S2 | CONFIRMED (chain `getBlock` ×3 vs prod, 2026-10-03) · re-observes F-045 with a new fact: no quarantine row either | 2 | **Known-pool, non-dust PumpSwap fills vanish from BOTH `trades` and `trades_unpriced` (~3% of real fills in the sample), and 5.9 M PumpSwap fills a day leave the funnel between Registry and Stored with no reason counter.** Chain `getBlock` 452,876,000-002: 147 succeeded txs with PumpSwap Buy/Sell events (156 events); stored: 65 sigs / 66 rows. Of the 82 absent: 57 SOL-quoted dust (< 1 M lamports; dust line at sol_usd 119.39 = $0.10 = 837,600 lamports, `store_rule.rs:120-146`) = by design (F-046); 28 foreign-quoted / unknown mint = by design; **6 SOL-quoted ≥ 0.001 SOL on known mints**: `QWaypxZu…` slot 452,876,002 buy 616,888,085 lamports, pool `FTdiBm…` (`9tGLr5…pump`, 2,071 stored rows on this pool 452,874,897-452,876,592; direct top-level pAMM tx, 32 log lines, not truncated) and `5bmb83R6…` slot 452,876,000 sell 42,656,832 lamports, pool `26Su4T…` (`AV2y…`, 29,121 stored rows): **0 rows in `trades`, 0 in `trades_unpriced`**; the other 3 are the F-218 pool. Funnel 24 h `decode_funnel_total{venue="pumpswap"}`: parsed 19,807,677 → registry 16,270,015 → stored 10,363,724; dust-drop counters for ALL venues ≈ 1.61 M (`unpriced_quarantined_total{reason="dust"}` 1,330,288), so ≥ 4 M PumpSwap fills/day leave Registry → Stored uncounted (INFERRED). Impact: tape, volume and PnL miss real fills on hot tokens; only J7's random hour heals (F-045). Fix: as F-216 (reason labels on every NOT_APPLIED exit, store before commit) |
| F-218 | S2 | CONFIRMED (prod counters + chain example, 2026-10-03; counters re-run by the orchestrator) · 'foreign' scope semantics = design question | 2 | **The PumpSwap deferred-fill park/replay is effectively dead: 7 replays out of 1,091,174 parked fills; a re-adopted pump.fun graduate loses its first ~100 s of fills (24.5 SOL in the example).** `st_indexer_pumpswap_deferred_parked_by_scope_total{scope="foreign"}` 1,091,174, `{scope="in_scope"}` 2; `deferred_dropped_total{reason="ttl"}` 633,252, `{reason="pool_cap"}` 455,566, `{reason="global_cap"}` 0; `deferred_replayed_total` **7**; `deferred_promoted_total` 4 (process lifetime). Caps: `ST_PUMPSWAP_DEFER_POOL_CAP` default 256, TTL 120 s (`registry/pending_fills.rs:176-213`). Example: mint `vSVrJJk6M4a6fHFKFmRNy4YG6cePDSx7aCgeZnjpump` pool `CeWCrRX7…`: chain fills at slots 452,876,000/001/002 of 8.73, 4.31, 11.44 SOL (sigs `5jXa5V…`, `5Lap6Y…`, `4RnVzy…`) absent from `trades` and `trades_unpriced`; the first stored row for the pool is slot 452,876,244 (08:13:50Z), ~98 s later (< the 120 s TTL), yet nothing was replayed; 547 rows stored for the mint afterwards. Why the pool was unrouted for a pump.fun graduate is OQ-S20 (evicted card, F-122/F-132, vs never adopted). Fix: instrument why `park(|| mint_for_pool(pool).is_some(), …)` never fires replay (pool_cap eviction on hot pools? route learned under a different pool key?); replay from ClickHouse/RPC on adoption instead of memory (T71) |
| F-219 | S4 | CONFIRMED (prod `system.errors` + `system.query_log` + code, round 2, 2026-10-03) | 4 | **The candles backfill ledger INSERT puts `toDateTime(<unix>)` inside a VALUES tuple, so every write trips ClickHouse's Values fast-path exception (9,134 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` in `system.errors`) before succeeding on the expression path; it drowns real parse errors in that counter.** `candle_backfill.rs:2024-2034` `ledger_insert_sql`: `INSERT INTO pulse.candles_1m_backfill_ledger (day, state, rows, done_at, seed_version, source_watermark) VALUES ({day}, '{state}', {rows}, toDateTime({version}), {seed_version}, {source_watermark})`, executed `:2050-2080`. `system.errors` last message `expected ',' before: 'toDateTime(1790963380), 3, 22484490)'` = version 1790963380 (2026-10-02 17:49:40Z), seed_version 3, watermark 22484490; `query_log` at that second: the INSERT finished with `exception_code 0` (the field is re-parsed as an expression under `input_format_values_interpret_expressions = 1`). 1,428 such INSERTs 09-27..10-02 ≈ 250/day × 38 days uptime ≈ 9,134. No data loss. Fix: emit `done_at` as a `'YYYY-MM-DD hh:mm:ss'` literal or use a bound insert |
| F-220 | S2 | CONFIRMED (prod Postgres + chain + code, 2026-10-03; re-run by the orchestrator) | — | **A rakeback claim stuck in `pending` blocks that user's claims forever: nothing reconciles `pending` rows, and a partial unique index allows one in-flight claim per user.** `rakeback_claims WHERE status IN ('pending','sent')` → 1 row: id 610, user `f6c9cff5…`, 252,574 lamports, `signature NULL`, created 2026-09-23 22:10:33Z (10 days). The user's total accrued is 252,574, so claimable is now 0 and the one claim ever made hangs. Chain: the destination has 0 signatures (never existed; a 252,574-lamport transfer there fails the rent-exempt minimum). Code: `routes/gamification.rs:964` `insert_pending` → `payer.send_sol` → `mark_confirmed`/`mark_sent`/`mark_failed` only when `send_sol` returns; `rakeback_sweep.rs:165` `reconcile_claims_once` reads `list_sent_before` = `WHERE status = 'sent' AND signature IS NOT NULL` (`repo_rakeback_claims.rs:285-296`), so a `pending` row is never touched; `idx_rakeback_claims_one_inflight` (partial unique on pending/sent) makes every later claim return "A claim is already in progress" (`gamification.rs:978`). 84 other `failed` rows prove the normal path reaches `mark_failed`; this handler was cancelled/timed out between insert and result. Impact: the user can never claim again; the rewards page shows an in-progress claim for 10 days. Fix: reconciler arm for `pending` older than N min with `signature IS NULL` → `failed`; timeout around `send_sol`; reject destinations below rent-exempt (F-221 b) |
| F-221 | S2 | CONFIRMED (prod Postgres + chain, 2026-10-03; counts re-run by the orchestrator) | — | **The rakeback payout float ran dry on 2026-09-28 and 9 claims failed with a raw treasury-balance error shown to users; 38 older claims failed on the destination's rent minimum.** `rakeback_claims` `status = 'failed' AND failure_reason LIKE 'insufficient balance%'` → **45 rows / 11 users**, 08-25..09-28; on 09-28 21:51:10-22:03:24Z: 9 failures `insufficient balance: need the swap amount + network fee, have 1,176,435 lamports in your trading wallet 6T9pikWU…` for claims of 775,877 (user `87a1347c…`, 8 retries in 25 s, confirmed next morning 09-29 08:21Z) and 932,799 lamports (user `e5235e9a…`, never re-claimed). The payer `6T9pikWU…` is also `treasury_sweeps.destination_address` for all 32 shards; balance now 1,241,219,592 lamports. The pre-check (`gamification.rs`: `need = claimable + PAYOUT_FEE_BUFFER_LAMPORTS; float < need → "temporarily unavailable"`) passed (1,176,435 ≥ 780,877) while the sender refused (needs the rent reserve too), so the user got a hard `TransactionFailed`. (b) 38 failed claims up to 08-24 with `Transaction results in an account (1) with insufficient funds for rent` (146,732-845,619 lamports): payout to an empty destination below the 890,880-lamport rent minimum; no rent guard in the claim path. What drained the payout wallet to 0.0012 SOL on 09-28 is OQ-S21. Fix: pre-check = amount + fee + rent reserve; alert on float < max single claimable; rent guard on the destination |
| F-222 | S3 | CONFIRMED (prod Postgres vs chain `getTransaction`, 12 of 12 rows, 2026-10-03) | — | **The `wallet_deposits` ledger misstates SOL movement: it ignores transaction fees and every credit that is not a `system transfer`.** 12 most recent rows vs the wallet's pre/post balance on chain: 6/6 deposits exact; 6/6 withdrawals off by exactly 5,000 lamports (the fee), e.g. −262,615,850 recorded vs −262,620,850 on chain. Row sig `2YC4UvJP…`: recorded `withdrawal −40,776` to `gasRUww…` (Privy gas sponsor); on chain the wallet's delta is **+1,473,064** (an spl-token `closeAccount` rent refund of 1,513,840 ignored). `deposit_ledger.rs` `extract_sol_movement` sums only `program == "system"` and `type in (transfer, transferWithSeed)`. `wallet_deposits WHERE counterparty LIKE 'gasRUww%'` → 962 withdrawal rows, −97,913,170 lamports, 13 wallets. Consumer: the ops "Privy → Assets & Deposits" page (`routes/admin_privy.rs:358-387`), not a user page. Fix: use the wallet's fee-inclusive pre/post delta per tx; keep the instruction parse only for the counterparty |
| F-223 | S3 | INFERRED (design limit, data confirmed, 2026-10-03) | — | **Manual-trade positions realise $0 PnL on tokens sold that were never bought on the platform: the proceeds disappear from realized PnL.** `user_positions`: 612 rows, 84 with `total_sold_tokens > total_bought_tokens`; 30 (user, mint) pairs with `total_bought = 0` and sells: 31 sells, **6.132 SOL of proceeds**, 14 users, all `realized_pnl_usd = 0`. Example user `d98dc0e2…`: sold 4,500,000 `Gx92ZFAT…` on 10-03 (0.0946 SOL) with no buy in `trades` or `trade_audit`; sold 2,500,000 `DFQHUegJ…` on 09-27, one day BEFORE its first recorded buy. Code `repo_positions.rs:112-117` `realizable = qty.min(pos.amount)`, amount clamped at 0. 54 further oversold positions WITH buys (e.g. 88,416 extra tokens on `Hos282xm…`) have an unknown source (OQ-S22). Impact: `/portfolio/positions` realized PnL understated; the sell shows as a zero-PnL event. Fix: mark basis-unknown rows (`null`) or fold external inflows (transfers, bot withdrawals to the main wallet) as zero-cost lots and say so |
| F-224 | S3 | CONFIRMED (prod Postgres, 2026-10-03) | — | **Wrapped SOL bought with USDC is recorded as a token position with an average cost of 1.00-1.67 SOL per SOL and is never priced.** `trades WHERE token_mint = 'So111…'` → 19 buys, USDC quote, 10 users, 07-14..09-22, 2.41 WSOL. 4 open `user_positions` rows on `So111…`: avg_cost (SOL units) 1.00788 / 1.66535 / 1.01180 / 1.00007, held 0.84 / 0.165 / 0.137 / 0.020 SOL; these are exactly the 4 users with open positions whose aggregate snapshot is $0 in the last 2 h (the SOL "token" is not priced). Fix: treat SOL/WSOL as quote on both legs; exclude from positions |
| F-225 | S3 | CONFIRMED (code + data, 2026-10-03) | — | **Realized PnL in USD on `/portfolio/positions` is re-priced at today's SOL/USD, so a closed trade's dollar PnL drifts every day with no trade.** `routes/portfolio.rs:2840-2845` `realized_pnl_usd = sol_amount_to_usd(row.realized_pnl_usd, sol_usd)`; the ledger (`user_positions.*_usd`) is SOL-denominated by design (`trade_service.rs:1155-1170`); `trades.price_usd` is NULL on 1,687/1,957 buys and 682/847 sells, so no fill-time USD exists to use. The SOL fold itself is exact (`Hos282xm…` recomputed from 17 trades = stored to 12 digits). Fix: persist `price_usd` at fill and keep a USD realized column |
| F-226 | S1 | CONFIRMED (served cards via `GET /pulse/token/{mint}` vs prod ClickHouse at the same instant, 2026-10-03 09:04:37Z; code re-read by the orchestrator) · cause INFERRED: decay-sweep starvation (T75) | 3 | **Idle cards serve frozen 5m windows for minutes: the board shows hundreds or thousands of "5m buys/sells/volume" on tokens that stopped trading; repaint came 11-16 minutes after the last trade.** 225 distinct board cards (7 lists: `/discover/{trending,top,surging,early}`, `/pulse/{new,final_stretch,migrated}`) at T0 = 1791018277 vs `SELECT mint, countIf(side='buy'), countIf(side='sell'), sum(sol_amount_lamports)/1e9 FROM pulse.trades WHERE block_time > T0−300 AND block_time <= T0 AND mint IN (<225>) GROUP BY mint`: 16 cards over-state 5m by > 10%; of 31 cards idle > 60 s with a non-zero served 5m, 8 are over. Served vs ClickHouse 5m buys/sells: `EAMWBvTL…` 1/1603 (36.3 SOL) vs 1/1 (0.025 SOL), idle 214 s; `2cRz3jdU…` 403/538 vs 19/38, idle 288 s; `EJEiTDEd…` 466/609 vs 119/142; `493Xhg9e…` 536/633 vs 178/202; `4DxuH1Np…` 840/92 vs 574/66; `BiGNPBWP…` 1462/157 vs 1186/134 (idle 76 s). Re-fetch at 09:19:20: `last_updated` 09:15:18-09:15:20 on four of those cards idle since 08:59-09:03. Code (`origin/dev`): `bin/st-indexerd.rs:26538-26544` runs `decay_quiet_windows(now, 256)` every 3rd 5 s tick (budget 256 repaints / 15 s); `registry/mod.rs:22805+` skips any mint with `latest_t() >= now − 60` (a designed freeze up to 60 s); `window_ring.rs:382` `due_at` orders oldest-due across all six windows (1m/5m/30m/1h/6h/24h), so a card that just went idle queues behind every older 1h/6h/24h boundary; `masked_at` zeroes a window only after its whole span has passed, so a 5m window is frozen from 60 s to 300 s idle and a 1h window up to an hour. The code comment dated 2026-09-27 records the same symptom ("88 of 137 idle board cards…"); it is still present. No sweep metric exists (Prometheus has no `decay|repaint|due` series; Loki 0 lines in 60 min). Impact: board cells, the token header and the discover score read 5m activity that ended minutes ago. This is F-155's OVER-stated direction with a mechanism. Fix: compute windows at serialisation time (`advance_to(now)` on a copy, or a per-window `masked_at`) so no served window depends on the sweep; else sweep 1m/5m boundaries in their own lane with their own budget and export due-set size and oldest age · **Re-measured 2026-10-03 13:20:16Z (T0 1791033616, prod `9708c2e71`, pod up since 12:49:39Z; TRE-5830 Phase 1):** same 7 lists via `pulse-production.trenchers.ai`, 221 distinct cards, same query: **15 over-state 5m by > 10%**; of 26 cards idle > 60 s with a non-zero served 5m, 11 are over. **12 of the 15 equal ClickHouse EXACTLY over (last_trade − 300, last_trade]** (the window frozen at the last trade): `JBGs29QD…` served 663/859 (240.485 SOL) = CH own-window 663/859, vs CH (T0−300, T0] 70/89 (25.048 SOL), idle 199 s; `EdFoHhCw…` 896/1070 vs 448/559, idle 174 s; `2U9H5MKT…` 51/31 vs 0/1, idle 288 s; two of the 12 are idle < 60 s (`AWtWLi5T…` 55 s, `CwBWEd3W…` 20 s), i.e. the designed 60 s skip. The other 3 (`ZTPMXEDD…` +2 buys, `5RwHdFaF…` +11 buys, `FTQZZ7qF…` +6 buys vs their own window) are a different gap, not this finding. Due-set inflow vs budget (INFERRED, T75 would prove): `uniqExact(mint)` over the six 15 s bands at T0−{86400,21600,3600,1800,300,60} = **1,346 mints cross a window boundary per 15 s vs a budget of 256 repaints per 15 s**. The sweep commits outside `commit_card`, so no existing series counts its work (`st_indexer_commit_stale_price_total{writer="window_flush"}` only). The Discover ranker reads `tracker.agg` without advancing it (`registry/mod.rs:26574`, dev `446f5376b`), so the score reads the same frozen windows. Line refs at dev `446f5376b`: sweep call `st-indexerd.rs:26598`, `decay_quiet_windows` `registry/mod.rs:23091`, 60 s skip `:23131`, `masked_at` `:2015`. Check: `fixing-linear-50/f226/` (baseline data inside) |
| F-227 | S3 | CONFIRMED (code + served card vs ClickHouse, 2026-10-03; wash-pair share re-run by the orchestrator) | 3 | **On the PumpSwap path the rolling windows record only the netted (counted) leg while the lifetime counters count every leg, so one card shows half the 5m trades and 1/20 of the volume the tape shows, and a counter rebuild flips the basis.** Code: the PumpSwap handler increments `buy_count`/`sell_count`/`tx_count` for every fill (`registry/mod.rs:18805-18812` region) but `:18918-18921` records the window only `if counts_toward_volume { tracker.record_priced(e.timestamp, counted_vol, …) }`. Data, `5cxi11LLqodSPGyni985WoARm6nGccnYoeMag21NWMAH` (PEXRA) at T0: lifetime buys/sells card 1327/1268 = ClickHouse 1327/1268; 5m buys/sells card 259/216 vs ClickHouse 465/447; 5m volume card 451 SOL vs 9,315 SOL; lifetime volume card 1,255 SOL vs 25,840 SOL. 3 h re-run: 3,227 of 3,445 signatures carry both a `pumpswap_buy` and a `pumpswap_sell` (wash pairs of ~10 SOL by different wallets), 6,673 legs, 67,021 SOL gross. The token sits on Trending and Surging with `volume_5m_usd` $53.8k against ~$1.1 M gross. `set_cumulative_counters` (`mod.rs:13286`) overwrites the displayed total with the gross ClickHouse sum, so after a rebuild the same card would jump to ~25.8k SOL. Volume netting is documented design; the count mismatch and the flip are not. This is F-155's SHORT direction. Fix: one population per surface (every leg in window counts, net only the volume; or a separate counted series); persist the counted notional in `pulse.trades` so rebuilds cannot flip the basis |
| F-228 | S3 | CONFIRMED (served card + Redis mirror vs ClickHouse, three back-to-back reads, 2026-10-03 09:28Z) · cause INFERRED: lost update in the card commit path (T76) | 3 | **Displayed lifetime counters lose increments on busy cards: `tx_count` falls below `buy_count + sell_count + 1` and below the card's own counted tally.** `5dyyu2XW…`, three reads: served tx 17,938, buys 10,203, sells 7,737 = 3 below buys + sells + 1 on all three; the live-only counted tally in the `registry:snapshot` mirror is tx 17,956 (buys 10,212, sells 7,743), 17 ABOVE the displayed count though it can only count a subset. No rebuild log for the mint in 180 min. T0 cross-check: ClickHouse (`block_time <= 09:04:36 AND slot <= 452887696`) 6,235 / 4,647 / 10,882 vs card `buy_count` 6,233, `tx_count` 10,881, while the card's own 1h window reads 6,235 / 4,647. `HNjB6ivN…` (idle): card `buy_count` 2,365 vs ClickHouse 2,366, its 1h window 2,366; `6iAj2oyw…`: card tx 71,136 vs 71,151 ClickHouse rows at the same `last_slot`. Board-wide at T0: 5 of 225 cards violate `tx == buys + sells + 1` (deltas −1..−3); 2 of 225 have a 24h window above lifetime. The counted pair is max-merged at the commit door; the displayed counters apparently are not. F-127 class with a new invariant signature. Impact: Txns/Buys/Sells cells drift below truth and disagree with each other (0.02-0.1% today, monotone). Fix: merge displayed counters at the commit door the way `counted` is merged; add the two violation counters |
| F-229 | S2 | CONFIRMED (prod ClickHouse, 2026-10-03 prod re-verification, `200010ba4`) · cause UNKNOWN | 4 (storage) | **Historic holes closed by the backfill-scan walk are missing ~90-95% of their PumpSwap fills.** The 09-22 deploy hole 449378063..449378317 (F-043) reads `resolved` (backfill_scan, healed 09-26) but holds 762 PumpSwap fills vs 8,093 / 8,367 in the neighbouring windows (36 of 43 busy PumpSwap mints have 0 rows in it); the 09-09 outage hole: 3.7 PumpSwap fills/slot vs 82.4 / 61.4. Holes healed within minutes are complete. So the 112 backfill_scan ranges (28,406 slots) read healed while most of their PumpSwap trades are absent. Affects F-043, F-058 |
| F-230 | S4 | CONFIRMED (code + prod T47, 2026-10-03) | 3 | **Window trackers keep memory they no longer use, and it grows for the life of the pod.** `WindowTracker.dq` is popped but never shrunk; on pod `…xnq7j` tracker points stayed flat at 20.9M for 12h while reserved capacity rose 29.8M → 42.9M points (+420 MB); ~410 MB unused at 15.7h, ~20% of F-100's growth. Supersedes retired F-128's observation |
| F-231 | S3 | CONFIRMED (prod Prometheus `helius_credits_estimated_total`, 7 d to 2026-10-26) · cost, not correctness | 3 | **The durable holder book's writer spends ~491 K Helius credits/day (12 % of all Helius spend) to maintain a book nothing serves.** Lane `holder_book`: `getProgramAccountsV2` 335,538 calls/day (`holder_book.rs:528`, full-book snapshot every 1,800 s per visible mint) + `getSlot` 155,558/day (`holder_stream.rs:4956`); all lanes 4,119,072 credits/day. The read side serves nothing: `holder_durable_dev_filled_total` 0, `HOLDER_DURABLE_TRUST` goes `off` with st#3950. The lane the book was to retire, `holder_reconciler` · `getTokenAccountsByOwner`, is **167 calls/day** (issue text: ~162 K/day on 2026-08-07); the `!is_holder_tracked` guard (`holder_reconciler.rs:742-752`) already removed it. Remaining retireable: `holder_reconciler` gPA 45,171/day (holder count). Consequence: serving dev% from the book (TRE-8130) saves 0.004 % of spend; the book's value rests on holder COUNT under ledger v2 (TRE-7850 / TRE-7894). Design and numbers: `clickhouse-optimization/solving/tre-8130-durable-trust.md` |
| F-232 | S2 | CONFIRMED (prod, 7,853 changed rows on 2026-10-20) · **FIXED + PROVEN 2026-10-30** (st#4097 + st#4100 + fe#10472, image `6256886c3`) | 3 | **The stored funder of a busy wallet (> ~2,000 signatures) was a later fee payer, not its funder, and it drifted over time.** Shown in Top Traders and the creator intel. Fix: proven/unknown/not_found status, final links never re-walked, a capped walk is shown as "unknown". Proof: proven-wallet funder changes 0/day (I14-M06), unknown rows carry no funder in the live API (I14-M11). Issue 14, TRE-7536 |
| F-233 | S3 | CONFIRMED (prod, 53 % of rows written on 2026-10-20) · **PARTIAL** | 3 | **Restarts drop all but 50 K of ~3.65 M known funders, so known wallets are walked again.** Since st#4097 a final link is read back by one batched lookup per sweep and never re-walked; unproven and self-paid wallets are still re-walked after a restart (walked_none 19.6 K/day on 10-30). Self-paid persistence is building in issue 14 phase 3 follow-ups |
| F-234 | S3 | CONFIRMED (code + prod) · **FIXED 2026-10-29** (st#4097) | 3 | **Creator walks bypassed the funder cache and re-walked every 6 h and after each restart, writing nothing.** Creators now go through the batched lookup; legacy pair-only rows without `first_tx_at` were re-walked once (I14-M02, 3,315 on day 1) |
| F-235 | S4 | CONFIRMED (code) · OPEN, removal building (issue 14 follow-ups PR) | 3 | **`dev_funded_subset` has no caller** (dead code in the insider graph) |
| F-236 | S4 | CONFIRMED (code) · **FIXED 2026-10-29** (st#4097) | 3 | **No metrics for cache hits vs walks, no-op walks, or walks per mint by reason.** Added `st_indexer_insider_wallet_walks_total{role,outcome}`, `st_indexer_insider_link_lookup_total{outcome}`, `st_indexer_insider_mint_walks_total{reason,born}` |
Next free ID: **F-237** (F-232..F-236 filed 2026-10-31 by issue 14 / TRE-7536, insider graph N1-N5; F-231 filed 2026-10-26 by TRE-8130, durable book writer cost; F-229..F-230 filed 2026-10-03 by the prod re-verification apply: F-229 backfill-healed holes missing PumpSwap fills, F-230 window-tracker capacity; F-128..F-138 except F-132 stay retired by R-006 and are never re-used; F-226..F-228 filed 2026-10-03 by the sweep, Lane G realtime vs stored; F-220..F-225 filed 2026-10-03 by the sweep, Lane H user money numbers; F-219 filed 2026-10-03 by round 2; F-216..F-218 filed 2026-10-03 by the sweep, Lane B trades integrity; F-196..F-215 filed 2026-10-03 by the sweep, Lanes A candles/prices, C token cards, D platform Postgres; F-189..F-195 filed 2026-10-03 by the sweep, Lane E user-facing/API; F-177..F-188 filed 2026-10-03 by the live-data sweep, Lane F infra/CH/Redis; F-176 filed 2026-10-03: non-PumpSwap trades stamped with the previous slot's block time; F-171 filed 2026-10-01 by the F-169 fix, #2992; F-169..F-170 filed 2026-10-01 by the F-168 fix, #2981; F-113..F-117 used by PR 2c-5a; F-118..F-119 still reserved for it; F-159..F-166 filed 2026-09-30 by the independent ClickHouse review; F-167 filed 2026-10-01 by the final-architecture re-verification).

**Renumbered 2026-09-28:** two sessions assigned F-090 on 2026-09-26. The heal-walk finding (old-partition chunks) keeps F-090; the LaunchLab-graduates-go-dark finding became **F-096**. PR st#2845 and the T40 metric docs say F-096.

**Renumbered 2026-09-25:** two sessions assigned F-079/F-080 in parallel. The healer findings (st#2755) keep F-079/F-080; the X-API finding became **F-082** and the undecodable-quarantine finding **F-083**. PR bodies and commit messages of st#2753/st#2756 that say "F-080" for T33 mean F-083.

**Fix status (fix-01, 2026-09-25).** "fix built #NNNN" = built in that PR, hosted Greptile 5/5 and CI green, **not merged
or deployed**. A finding is re-labelled FIXED only from production numbers (ledger rule 5 in `TELEMETRY.md`). The PRs,
merge order and open checklist are in `fix-01-restart-and-heal.md`.

---

## Phase 1: Source (studied 2026-09-23 → 2026-09-24)

### F-001 · ~370 phantom trades/day from forked-out slots · S1 · CONFIRMED

**What.** Stream A subscribes at `Processed` commitment (boot log 2026-09-22 12:25:45:
`pump.fun subscription commitment ... commitment=Processed`; default at `laser.rs:724`). At that level
Helius streams blocks that the network later abandons. We store their trades as real and never remove them.

**Evidence (worked example).** Slots 449729712–715 (one leader's 4-slot window) plus 716–717:
- Public RPC `getBlocks(449729705, 449729725)` → `[...710, 711, 718, 719...]`; 712–717 absent.
- `getBlock(449729718).parentSlot = 449729711`. The canonical chain skips 712–717.
- `pulse.trades` holds 31 rows in 712–715 (14/7/7/3 per slot). None of their signatures appear in any
  later slot (join on `(signature, event_index)` over 718–800 → 0 matches).

**Evidence (24h rate).** Public RPC `getBlocks` over 449606846..449822846 (216,001 slots, fetched in 10k chunks)
→ 215,867 confirmed, **134 skipped (0.06%)**. Then:
```sql
SELECT count(), uniqExact(slot), uniqExact(mint), sum(sol_amount_lamports)/1e9, groupUniqArray(venue)
FROM pulse.trades WHERE slot IN (<134 skipped slots>)
-- → 370 trades, 19 slots, 163 mints, 423.94 SOL,
--   venues meteora_damm_v2, meteora_dbc, pump.fun, stonkfun, raydium_launchpad
```
Re-inclusion check: 0 of 370 appear in any other slot → pure phantoms.

**Impact.** Small share (~0.003% of ~12M trades/day) but permanent: `ReplacingMergeTree` cannot dedupe a
unique wrong row. On a young token one fake trade sets a wrong last price, candle, ATH or volume.
See F-002 and F-003 for where it propagates.

**Why nobody saw it.** F-006 (the phantom check cannot see it) and F-007 (the audit reports the opposite).

---

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T7 reading ~09:20Z: 790 + 246 phantom rows across the two indexer pods that ran in the last 24h (per-pod counter delta); fix not started.

**Prod check 2026-10-23 (`1fbc17121`, verdict FIXED by TRE-6086, batch 01 session 9c49bbbb):** the ClickHouse writer's first door is the confirmation gate (`persistence/clickhouse.rs:24021-24052`), always on (`confirmed_gate.rs:171-173` → `ST_SLOT_STATUS=1` in prod; flags removed st#3547, 2026-10-16), while Stream A still subscribes at Processed (`laser.rs:1079`, boot log 12:42:35Z): the gate, not the commitment, is the fix. T7 `increase(st_indexer_phantom_skipped_slot_rows_total[1d])` = 0 on 10-17..10-23 (audit ok windows 256-262/day, every 5 min since st#3145); gate `dropped_abandoned` trade rows 16,978 / 7 d (≈2,425/day). One-off re-check: public `getBlocks` (finalized) over slots 460,033,738..460,459,738 (426,001 slots, 2026-10-22 12:22:41Z → 10-23 13:27:19Z, ~212 ms/slot) → 1,548 skipped (0.36 %); `pulse.trades` rows in those slots (partitions 20261022/23, slot-bounded) = 0 (0 slots, 0 mints, 0 keys), read 2026-10-24 09:18Z/09:44Z; the same bounds without the IN hold 21.1 M rows. Residuals: rows stored before 2026-10-08 are not removed (issue 3 phase 5 / issue 12, Anand's call); counted fail-open writes `released_cap` 84,385 + `released_rpc_failed` 563 trade rows / 7 d in two writer-boot bursts (10-22 12:28Z, 10-23 08:53Z), none of them phantom per T7 and `phantom_exposure_total{surface="ch_row"}` = 0 (I3-T01, deferred 2026-10-09). The DoD gauge wording ("0, not -1, for 7 days") cannot hold under rollouts (gauge is -1 for the first minutes after each of 22 pod starts); the counter and `max_over_time` are the right reads. TRE-5274 assigned to Anand 2026-10-24.

### F-002 · Phantom trades reach users, bots and history · S1 · CONFIRMED (code)

**What.** One registry apply performs every side effect synchronously at ingest time, with no commitment check:
`crates/st-indexer/src/registry/mod.rs` ~8995–9050:
- `commit_card(...)` → token card price, mcap, volume in RAM;
- `self.fanout.send(PulseEvent::Trade{..})` → `pulse:events` → ws-server → **users, live**;
- `self.update_signals(..)` → `signals:trades` → st-botd → **bots**;
- the `ch_tx` writer → `pulse.trades`, which feeds these materialized views (`system.tables`, 2026-09-24):
  `candles_1s_mv` → `candles_1s` (charts), `mint_daily_mv` → `mint_daily` (daily stats),
  `trader_pnl_daily_mv` → `trader_pnl_daily` (the fake trade's "trader" is credited PnL).
  `candles_1m_mv` does not read `trades` directly; that it cascades from `candles_1s` is INFERRED.

**Not observed directly:** live WS frames are not stored, so the exact frames users saw cannot be shown.
The path is proven from code.

---

### F-003 · Paper bots entered on a trade that never happened · S1 · CONFIRMED

**Evidence.**
```sql
-- platform_production
SELECT ... FROM bot_trades bt JOIN bots b ON b.id = bt.bot_id
WHERE bt.mint = ANY(<163 phantom mints>) AND bt.created_at BETWEEN '2026-09-23 11:40' AND '19:40'
  AND bt.slot = ANY(<134 skipped slots>)
-- → 2 rows: slot 449693763 (skipped), mint AXgokPBh9FUkMLPEFXrUuK2SDqZ5eeHapAvD5rPbpump,
--   side buy, reason entry_gates_passed, paper_mode true, 0.1 SOL each,
--   created 2026-09-23 11:45:46.136 / .138, sigs paper-buy:804d… / paper-buy:de02…
--   rationale: buys 77, sells 12, unique_traders 66, bc_pct 66.25, holder_count 60
```
A paper buy records the slot of the signal it reacted to, and that slot is not on the chain.
The gate inputs in `rationale` were computed on a registry state that included the phantom trades.
**Paper only: no real money moved in this instance.**

---

### F-004 · Paper exits cluster right after phantom trades · S2 · INFERRED

**Evidence.** For each (phantom mint, phantom block_time), count bot trades on that mint in [t, t+10s] vs [t−10s, t]:
- **after: 22** (1 live, 21 paper). **before: 5** (1 live, 4 paper).
- The excess is paper exits: `stop_loss` ×9, `trailing_stop` ×3, `bc_drop` ×3, `ath_drawdown` ×1 (2.004 SOL),
  `liquidity_drop` ×1, `exit_tier` ×2.
- `9CcbKHUonSCzVkhHij3uy8zJEsTCfqXBHFMQMcj5pump` @ 19:31:38: **7 different paper bots `stop_loss` at exactly
  +6.9s**, each pnl −4,732,253 lamports.
- **Live:** 1 before, 1 after. The one "after" row is a live `exit_tier` sell on AXgok… at +2.9s,
  +31,697,729 lamports, sig `61KUHP7AW3BmGv…`. It may or may not have been phantom-triggered (see F-005).

**Why INFERRED:** timing correlation with a baseline, not a per-trade causal link.

---

### F-005 · Live bot trades do not record their trigger · S3 · CONFIRMED

`bot_trades.slot` holds the slot of the bot's **own** transaction for live trades, not the slot of the signal
that caused it (schema read 2026-09-24; live rows carry real tx slots, paper buys carry the signal slot).
So whether a phantom trade ever moved real money **cannot be determined** from stored data.
Needed: a `trigger_slot` / `trigger_signature` on every bot decision.

---

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** T8 (7d): live buys 1,149/1,157 and live sells 1,205/1,444 carry `trigger_slot`; NULL on 8 entry_gates_passed buys, 6 stop_loss, 3 dev_dump, 4 exit_tier(+final) plus manual/timer exits.

**Re-check 2026-10-23 (TRE-5278, batch 04 session 39c472f5; botd `1fbc17121` = origin/dev for `crates/st-sniper/src/bot_engine.rs`; data = pre-cutover prod `bynujapzlohulagszxoe`, read-only since 10-22 10:22Z, window 10-15 10:22Z..10-22 10:22Z, the Supabase MCP still points there): DONE as designed for frame-driven legs.** Live buys 662: 588 signal buys 588/588 stamped, 74 NULL = manual buys (`rationale->>'manual'='true'` and `slot IS NULL`, `bot_engine.rs:17846 TriggerRef::NONE`). Live sells 855: 704 stamped; NULL = manual 83/85 (:17453), write_off 11/11, stale_profit 30/30 and dead_token 9/9 (timer rules that only fire on the 2 s heartbeat, `reeval_positions` :13055/:13254), max_hold_time 1/2, and 17 heartbeat re-arms of price rules (stop_loss 9/391, exit_tier 6/182, exit_tier_final 1/65, dev_dump 1/2; 5 of the 9 stop_loss at hold_secs 0-1). trailing_stop 42, bc_drop 25, momentum_reversal 5, ath_drawdown 4, liquidity_drop 2: 0 NULL. `trigger_slot` and `trigger_signature` are always NULL together. The 10-03 "8 NULL entry_gates_passed buys" were this same manual population (same 8 `slot IS NULL` rows as F-028). `PoolState` (`bot_decision.rs:51`) carries no last-frame slot/signature, so a heartbeat exit cannot name a frame today. T7 join (DoD 3) run against the chain: finalized `getBlocks` covers 1,197/1,259 live trigger slots, **0 are skipped slots**; 62 slots in 459,864,162..459,996,873 unchecked (public RPC timeouts; OQ-S33). Open product question (OQ-S34): should heartbeat exits (18/855 = 2.1 % of live sells) stamp the last APPLIED frame instead of NULL (new `PoolState` fields; changes T8's meaning; `bot_engine.rs` currently held by st#3793/3639/3634/3651/3598). Linear TRE-5278 comment 429ba30d.

### F-006 · J7 phantom recount cannot see skipped slots · S3 · CONFIRMED

`crates/st-indexer/src/recount.rs`, `fold_phantoms` (~line 395): *"Only slots the replay actually DELIVERED
are judged. A slot absent from `counted` proves nothing."* A finalized replay never delivers a skipped slot,
so every phantom in a skipped slot (F-001) is skipped by the checker built to find phantoms.
The module doc (`recount.rs:~55`) says the slot-status purge is gated on this phantom rate:
*"only a materially nonzero rate justifies building it"*. The gating measurement cannot see the main case.
J7 does run: 1,415 `phantom_finalized` breaks in 7 days (those are phantoms inside delivered slots).

---

### F-007 · J1 slot audit reads forked slots backwards · S3 · CONFIRMED (for the examined slots)

```sql
SELECT * FROM pulse.ingest_breaks WHERE slot_to >= 449729600 AND slot_from <= 449729800
-- slot_missing_rows 449729712 expected 23 landed 14 ; 713: 23/7 ; 714: 25/7 ; 715: 21/3
-- detail "J1 slot audit: expected_txs=91 expected_rows=23 committed_rows=14 ..." status open
```
The audit says rows are missing. In truth the slots never existed, and the rows we hold are the fake ones.
The overall share of fork noise in the 105k open `slot_missing_rows` is **UNKNOWN**.

---

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T26 ~09:20Z, 24h: 9 J1-missing slots chain-skipped vs 50 produced.

### F-008 · `ingest_breaks` rows are never closed · S3 · CONFIRMED

```sql
SELECT kind, count(), countIf(status='open') FROM pulse.ingest_breaks
WHERE detected_at > now() - INTERVAL 7 DAY GROUP BY kind
-- slot_missing_rows 105,356 / 105,356 open
-- phantom_finalized   1,415 /   1,415 open
-- recount_delta         469 /     469 open
-- pg_pulse_parity        11 /      11 open ; candle_fold_parity 7/7 ; deploy_discard 1/1
```
`status` looks like a workflow but nothing moves it. A reader cannot tell healed from unhealed.

---

**Addendum 2026-09-24:** `restart_gap` (st#2717) is the first break kind with a close path: rewritten `resolved` after a
clean heal. The healer itself never reads `pulse.ingest_breaks`; the targeted queue is fed in-process only.

**Addendum (st#2720):** `gap_queue` rows also have a close path (`resolved`, or operator `written_off`).

**Update 2026-09-25 (re-measured).** `SELECT kind, status, count() FROM pulse.ingest_breaks FINAL GROUP BY kind, status`: 126,555 `slot_missing_rows`, 2,893 `phantom_finalized`, 545 `recount_delta`, 32 `pg_pulse_parity`, 13 `candle_fold_parity`, 1 `deploy_discard`, **all `open`**, oldest 2026-09-09. Continuous measurement: T27 (built, batch 3).

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** T27: slot_missing_rows 141,760 open / 3,980 resolved / 3,795 written_off; phantom_finalized 4,337 open / 0 resolved; recount_delta 1,351 open / 0 resolved.

### F-009 · `recount_delta` magnitude unexplained · S2 · UNKNOWN → largely explained by F-046 + F-045

Same query as F-008: `recount_delta` expected 6,809,520 vs landed 4,540,742 (7 days, 469 breaks), a 67% ratio.
**2026-09-24:** the J7 re-ingest of one hour shows the same ~60–67% ratio, and the gap is mostly dust the live path
does not store (F-046) plus ~2% real live loss (F-045). Kept open until T17 separates the two continuously.

---

**Note 2026-09-24:** `recount_delta` still counts dust as loss: J7's count-only lane does not apply the store rule yet
(follow-up to st#2718).

**Prod check 2026-10-03 (`200010ba4`, verdict DONE):** recount_delta replay/landed 209,058 / 208,109 (10-02), ratio ~99.5% (was 67%); T17 24h: gap_replay 1,629, block_walk 580, j7_recount 291 healed rows.

### F-010 · No stream failover provider · S2 · CONFIRMED

Code supports a fallback (`laser.rs:560`, `LASERSTREAM_FALLBACK_ENDPOINT` + `_API_KEY`). Prod boot log
2026-09-22 12:25:45: `WARN stream-A has a SINGLE provider; set LASERSTREAM_FALLBACK_ENDPOINT + LASERSTREAM_FALLBACK_API_KEY to arm failover`.
Endpoint in use: `https://laserstream-mainnet-fra.helius-rpc.com` (boot log 12:24:48). A Helius Frankfurt
problem stops prod, staging and ft-1 together (F-014).

**Prod check 2026-10-23 (batch 03, `1fbc17121`):** NOT_DONE. `st_indexer_stream_provider_active{namespace="trenchers"}`=0 at 14:00Z, `max_over_time[30d]`=0; `st_indexer_stream_provider_failovers_total` absent (never materialised). Deploy env has no `LASERSTREAM_FALLBACK_*`; `trenchers-secrets` has no such key. Mechanism verified (`laser.rs:835-860` arming, `:568-610` rotation after 3 unhealthy runs, `:4951` one connection at a time so an idle fallback costs 0 credits, resume via `resume::plan_next` <= 1,500 slots). Covers stream A only. Stream-A volume 377 GB/day = the failover's spend while on a Helius region (2 credits/0.1 MB, helius.dev/docs/billing/credits). Needs Anand: vendor/spend decision + manifest (+ secret for Alchemy). Not testable on staging/ft-1 (both tee consumers). Found while working (Open unknowns, not findings yet): failovers counter not present at zero from boot (`metrics.rs:18530`); no alert on `provider_active > 0`; streams B/T/slot-status/gap_heal/wallet-tracker have no failover path and `docs/architecture/st-indexerd.md` does not say so; unverified: one Helius key valid across regions, Alchemy per-byte price.

---

### F-011 · Every deploy is a guaranteed ingest gap · S2 · CONFIRMED (blackout length not yet measured)

`kubectl get deploy st-indexerd` → `strategy: Recreate`, `replicas: 1`, `terminationGracePeriodSeconds: 60`.
The old pod dies before the new one starts. The last boot took 12:24:48 → 12:25:45 (~57s) just to reach
tee/ingest-ready, before any catch-up. Full blackout per deploy is still to be measured (plan 4.5; memory says 60–90s).

---

### F-012 · Resume-from-slot disabled in prod · S2 · CONFIRMED

Live env `ST_RESUME_FROM_SLOT=0` (deployment spec). Code: `resume.rs:160`; kill-switch semantics documented at
`st-indexerd.rs:~12900` ("Resume is ARMED by default; `ST_RESUME_FROM_SLOT=0` is the kill switch"). Every restart
subscribes at the live edge, and the hole is left to the block-walk healers. What is lost per restart: plan 4.5.

---

**Update 2026-09-24 (fix-01 Step 5, st#2719):** crash resume BUILT behind `ST_RESUME_FROM_FRONTIER` (default OFF);
`ST_RESUME_FROM_SLOT=0` stays pinned. Anchor = registry coverage (`DurableReplay::through`) + 1 with an EXACT band, gated
on a fresh `pulse.watermark` id=2 frontier (≤5 min) and a replay width measured against the REAL chain head (`getSlot`
processed, ≤1,500 slots). The frontier−margin band is healed via the restart_gap row, not replayed (pump.fun/PumpSwap
never consult `admit_card_edge`, so an overlapping band would double-count). Both fixes owed since 09-09 are in: the
real-head guard, and a refused `from_slot` is never re-sent (`LiveEdge(Refused)`, hole recorded). Not deployed.

### F-013 · ft-1 tee endpoint is a hard-coded prod pod IP · S2 · CONFIRMED

`kubectl --context trenchers-testing -n ft-1 get cm indexer-ingest` → `ST_INGEST_SOURCE=tee`,
`ST_TEE_ENDPOINT=http://10.224.0.100:50052`. Prod pod `st-indexerd-6f58dbd6f6-ljsmx` IP is `10.224.0.100` today
only because it was patched after the last rollout. The next prod rollout silently cuts ft-1 off.

---

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** ft-1 `ST_TEE_ENDPOINT` still `http://10.224.0.100:50052` while the prod pod IP is 10.224.0.101 (stale); ft-1 st-indexerd scaled to 0.

### F-014 · Non-prod environments hang off the prod tee · S3 · CONFIRMED (blast radius INFERRED)

- Prod: `ST_TEE_ENABLE=true`, `ST_TEE_BIND_ADDR=0.0.0.0:50052`, svc `st-indexerd-tee` (ClusterIP :50052).
- Staging: `ST_INGEST_SOURCE=dynamic`, resolved `tee` (log 2026-09-23 08:42:53), endpoint
  `http://st-indexerd-tee.trenchers:50052`, image `4d8d5419` ≠ prod `58625438`, a cross-version wire dependency.
- ft-1: F-013. Staging and ft-1 also serve their own tees (chain prod → staging → …).
One prod indexer restart interrupts all three environments at once.

---

### F-015 · Indexer on a public LoadBalancer · S4 · CONFIRMED (exposure UNKNOWN)

svc `st-indexerd`: `LoadBalancer`, external IP `4.182.101.29`, `80 → 8082`, no
`azure-load-balancer-internal` annotation. Whether NSG / Cloudflare origin lockdown blocks it: not probed.

---

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** Exposure answered: svc `st-indexerd` `loadBalancerSourceRanges` = Cloudflare IPv4 ranges only (15 CIDRs); still type LoadBalancer with public IP 4.182.101.29.

### F-016 · Stream A re-subscribes every 2 seconds · S2 · CONFIRMED

The filter manager (`st-indexerd.rs:~14868`) sends a full-replacement `SubscribeRequest` whenever any dynamic
set changes. The quote-mint set (`quote_prices.rs:735`, `wanted_sorted`) changes almost every tick
(logged `quote_mints=33..42`; gauge `quote_price_subscribed_assets=54`), because demand decay drops entries at
zero and re-adds them on the next trade. The doc comment on that function claims a stable set that "never flaps".
Loki, 2026-09-23 13:43:53 → 13:49:49: **178 `LaserStream filter update written` in 356s = every 2.0s ≈ 43k/day.**

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T11 ~09:20Z: stream a 517 filter writes/h (~every 7s), stream b 1,210/h, 0 failed.

**Prod check 2026-10-23 (`1fbc17121`, batch 02 session 46c1c024, verdict NOT_DONE, worse):** T11 13:58Z: stream a **1,067 writes/h** (one per 3.4 s, 57 % of 2 s ticks; 19,722/24h), b 1,354/h, failed 0; Loki 151 writes in 10 min, median gap 2.004 s. The trigger is the quote-mint set (INFERRED: `pools=647 tracked_wallets=4689 bot_wallets=397 quote_mints=256 retired=0 resubscribed=false write_failed=false` on every write line; no CPMM/wallet transitions in 30 min). The mechanism has moved since 09-23: the set is pinned at the cap (`quote_price_subscribed_assets` 256 min/max/avg 1h) with 473-913 wanted (`quote_price_wanted_assets`), so the sticky-at-0 rule (st#2728, `quote_prices.rs:2826-2850`) never wins a slot; a mint is removed from `wanted` when priced (`:4880-4899`, `:5377-5380`), loses its slot, expires after `ttl()` 300 s (`:254`) with no renewal (DAS `backed_off` 75,574/h vs `resolved` 12,881/h), is re-wanted on the next trade (`quote_price_demand_kick_total{cause="rewant_priced"}` 15,770/h = 4.4/s) and at demand ≥1 displaces the weakest incumbent (`:2855`, `:3074`). The "never flaps" comment (`:2778`) is still false. T5: 1,453 gaps / 406,332 frames; ≤500 ms after a write 7.9 % of gaps vs 11.5 % of frames (F-017 unchanged). **Needs Anand:** every change at the cut line is a real-demand displacement, so the fix is a design choice: A re-rank a full set at most every 30 s (expect ≤120/h; newcomers wait ≤30 s for a slot), B cap 256→1024 (expect ~400-565/h; stream-volume spend), C retain demand on pricing (breaks the DAS work-queue contract `:4881`). Recommendation A; handed over in TRE-5289. Found on the way: priced quote assets outside the 256 lose their only renewal path and blink out every 300 s (15.7k/h re-wants); one pod (`npzd2`) produced 12,938 of the 19,722 writes and 1,379 of the 1,453 gaps in 24 h.

### F-017 · Filter-swap safety unknown · S2 · UNKNOWN

Nothing measures whether a full-replacement swap drops or duplicates frames. Proposed measurement:
BlockMeta slot continuity around each write (telemetry proposal #5).

---

**Prod check 2026-10-03 (`200010ba4`, verdict DONE):** T5: 97 BlockMeta gaps / 209,609 frames (~15h); gaps ≤500 ms after a filter write 1/24 vs frames 17,214/209,608: no swap-loss signal.

### F-018 · DLMM / DAMM v1 delivered but not stored · S2 · INFERRED → Phase 2

Prometheus `increase(st_stream_a_venue_tx_total[24h])`: meteora_dlmm **12.59M**, meteora_damm_v1 0.40M.
`pulse.trades` daily counts: DLMM 281/53/351/44/0/527/**0/0** (09-16 → 09-23), last trade 2026-09-21 22:44:08;
DAMM v1 and `meteora_damm_v2_native` also 0 since 09-22. The deliveries are mostly swaps for untracked tokens,
discarded by design, but whether the discard is correct is a decode/adoption question.

**Update 2026-09-25 (Phase 2), proven against the chain.** DLMM stores zero BY DESIGN, not by a decode fault or a deploy regression (see R-003). (1) DLMM has always stored only 1-2 mints at a time: 351 / 44 / 0 / 527 rows/day on 09-18..09-21, 09-20 already 0 all day before the 09-21 deploy. (2) Store rule `st-indexerd.rs:8629-8651` @58625438f: a DLMM fill is stored only if the mint is a card AND the venue reconciler set `migration_target_dex == "meteora_dlmm"`. (3) Every parsed DLMM fill is accounted for, 24h: `venue_fill_refused_total{venue="meteora_dlmm_native"}` secondary_pool 1,005,305 + unknown_mint 479,470; `st_indexer_ingest_dust_dropped_total{venue="meteora_dlmm"}` 172,563; stored 0. So ~1.66M of 14.15M delivered txs carried a DLMM swap our parser extracted. (4) Chain: public RPC `getSignaturesForAddress(LBUZ…)` slots 450,320,889-899 = 758 successful txs; `pulse.trades` in those slots has 0 DLMM rows and 0 of a 40-signature random sample under any venue; 9 fetched txs = 7 non-invocations by one bot account set (`5g9PWc…pump`) + 2 liquidity-management txs, 0 swaps. Remaining open question (not a decode bug): whether refusing `secondary_pool` fills is the right product policy. Status stays S2 only if that policy is wrong; otherwise S4 (paying for ~14M/day of mostly irrelevant deliveries, F-030).

---

### F-019 · `trades.venue` is a brand, not a program · S3 · CONFIRMED

`ix_name` × `venue` over the last hour: `pumpswap_buy/sell` stored as venue `pump.fun`; LaunchLab
`buy_exact_in` as `stonkfun`, `bonk`, `bonkers`, `raydium_launchpad`; DBC as `meteora_dbc`, `moonshot`,
`bags`, `jupiter_studio`. Any venue comparison must use `ix_name` or `pool`. (Same root as the
`target_dex` defect in the handoff: a field that looks parsed but means something else.)

---

### F-020 · Cross-lane ordering hole · S2 · INFERRED

Router (`laser.rs:1447`, `route_update`): single-mint tx → lane `FNV(mint) % 4`; multi-mint (router) tx →
lane 0; no-mint → lane 0. A token's plain trades and its router trades can therefore be applied on
different lanes, out of order. Live split: single_mint 481 tx/s, multi_mint 129 tx/s (20%), no_mint 27 tx/s.
**Free test (2026-09-24), inconclusive:** ordering inversions visible across ClickHouse write batches:
0 in 1h (480,927 rows), 7 in 24h. 5 of the 7 were the forked slots of F-001, not lane effects. 2 were single
PumpSwap mints (slots 449767770–775 and 449770855–857), which fit a lane reorder or the PumpSwap deferral queue.
The test is weak by construction (F-027).

**Update 2026-09-24 (code read on dev `ec2dc8c55`):** the registry was built to tolerate this (the "2026-08-28
reorder audit"). An older fill is COUNTED (additive aggregates are order-free) but never reprices the card and never
moves the anchors: `update_with_trade`'s `newer` gate (`registry/mod.rs:~21518`, the whole pricing section sits
under it) and the PumpSwap path's `reprice_ok` (G2, `registry/mod.rs:~11646`). So "a price that briefly moves
backwards on the card" is guarded. Still exposed: the order of live `PulseEvent::Trade` frames users see, bot signal
order, and anything not behind those two gates. Severity lowered S2 → S3 until T3 shows a rate.
Measurement: T3 (`st_indexer_registry_out_of_order_fills_total{path,source,route}`), branch
`feat/registry-order-telemetry`.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T3 24h rate: live out-of-order fills multi_mint ~393/day, single_mint ~303/day.

### F-021 · Lane 0 hotspot · S4 · CONFIRMED

Lane 0 ≈ 98 (hash share) + 129 (multi) + 27 (none) ≈ **254 tx/s** vs lanes 1–3 at 153 / 146 / 84.
`max_over_time(st_indexer_ingest_queue_depth_lane[24h])`: lane0 **291**, lanes 1–3: 29 / 25 / 43. Queue cap 4096,
0 saturations in 24h: not a problem today, but the first lane to saturate.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** 24h max queue depth: lane0 614, lanes 1-3 31/23/20.

### F-022 · All 13 parsers run on every transaction · S4 · CONFIRMED

The stream-A handler (`st-indexerd.rs` 3055 → ~5520) calls pump.fun/PumpSwap, LaunchLab (3980), DBC (4165),
Boop (4464), Sugar (4555), Send (4641), tren.ch (4739), Moonit (4840), Heaven (4932), DAMM, Whirlpool (5337),
CPMM (5410), DLMM (5515) unconditionally. Parsers do not early-exit on program absence
(e.g. `parsers/meteora_dlmm.rs:406` walks every instruction). Cost today: handler busy **0.36 cores** for
**652 frames/s**. A program-id → parser dispatch would also stop one parser misreading another venue's tx.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T6 1h: empty 8,946/s vs matched 353/s (96.2% empty).

### F-023 · Recurring ~500ms runtime stalls · S3 · UNKNOWN (cause)

Loki: `WARN event loop lag: 1s tick overshot (runtime saturated/pinned?) lag_ms=505..586`, roughly every
10–90 min on 2026-09-23. The handler is synchronous CPU work on the 6 tokio ingest threads
(`runtime.rs`, `split_worker_threads`: CPU limit 7 → 6 ingest + 1 read), which is one candidate cause. Unproven.

### F-024 · Lag cannot be attributed · S3 · CONFIRMED

`st_indexer_ingest_lag_ms` = `now − block_time` at the handler (`latency.rs` header, call site
`st-indexerd.rs:3110`). Last hour p50 **1.4s**, p99 **11.5s**, p99.9 **54s**. Our queues account for < 0.5s
(depth ≤ 291 at ~650/s). No timestamp is taken at socket arrival, so Helius delay vs ours cannot be separated.

**Prod check 2026-10-03 (`200010ba4`, verdict DONE):** T1 1h p99: ingest lag 2,478 ms, BlockMeta delivery lag 1.81 s, queue wait 34.5 ms.

### F-025 · Single decode task per stream · S4 · INFERRED

tonic decompress + protobuf decode happen on the one recv task (`laser.rs:2107`, `run_stream_once`). Fine at
~5 MB/s today; the only stream-A stage that cannot spread across lanes.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T14: recv busy a 0.0044 s/s, b 0.0011 s/s (decode excluded).

### F-026 · Stale routing comments · S4 · CONFIRMED

The routing table above `route_update` (`laser.rs:~1430`) and the supervisor comment (`laser.rs:~2305`) say
transactions are pinned to lane 0. Since 2026-08-29 `ST_INGEST_TX_ROUTING` defaults to `on`
(`laser.rs:1312`) and single-mint transactions are hash-routed.

### F-027 · `ingest_time` is batch-insert time · S3 · CONFIRMED

`pulse.trades.ingest_time` is `MATERIALIZED now64(3)` (`persistence/clickhouse.rs`, e.g. :5066, :16415): stamped by
ClickHouse per INSERT. All four lanes share one writer that flushes ≤ every 5s (`CH_WRITER_MAX_BATCH_AGE_MS=5000`),
so every row in a batch shares one value. It cannot measure per-trade latency or ordering.

### F-028 · `bot_trades.slot` holds non-slots for paper sells · S3 · CONFIRMED → Phase 5/bots

Paper sell rows carry values like `1790191243095898999` (a timestamp-like number, not a Solana slot), while paper
buys carry the real signal slot and live rows the tx slot. One column, three meanings.

### F-029 · pump.fun trade with USDC as mint · S2 · CONFIRMED → Phase 2

A phantom-slot row in `pulse.trades` has `mint = EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` (USDC),
venue `pump.fun`, sell, 0.089 SOL, block_time 2026-09-23 18:30:25. A parse/quote-orientation question.

**Phase 2 update 2026-09-28 (measured on prod).** Not one row: a steady class.
- Rows with a quote asset as `mint` (USDC `EPjF…`, USDT `Es9v…`), last 30 days: **835,859 USDC + 1,711 USDT**
  (≈516k SOL of notional "volume"), from 2026-08-29 (the window start; older data not scanned). Per day on
  09-23..09-27: 49k / 87k / 82k / 37k / 29k, labelled `pump.fun` (i.e. PumpSwap fills, brand label, F-019) and
  `meteora_damm_v2`.
- **Cause (decoder):** AMM fills whose BASE side was itself a quote asset (a SOL/USDC-style pool, arbitrage flow
  through PumpSwap and DAMM v2 pools) were stored with that asset as the token.
- **Fixed by #2804** (merged to dev 2026-09-26 22:12Z, not ours: "F3", refuse quote-asset base fills, plus F1
  PumpSwap trader = event `user`), in prod with the 2026-09-27 16:48:49Z indexer start (`ce0df48df`, promotion
  #2823). Last bad row 16:49:58 (16 rows during the pod swap), **0 since**; T28
  `st_indexer_trade_mint_is_quote_total` reads 0 per hour. The refusal now fires ~330k times/day
  (`st_indexer_quote_base_fill_refused_total`, 24h: DLMM 151k, Raydium CLMM 94k, DAMM v2 30k, PumpSwap 24k,
  Whirlpool 21k, CPMM 7k, DAMM v1 2k, Raydium v4 2k): expected, SOL/USDC flow is real.
- **Residual:** the ~837k pre-fix rows stay in `pulse.trades` and in every aggregate built from it (volume totals,
  trader stats, rollups). Deleting or excluding them is a data-cleanup decision (not taken here).

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Residual corrected: `SELECT count() FROM pulse.trades WHERE block_time >= '2026-08-01' AND block_time < '2026-10-04' AND mint IN ('EPjF…Dt1v', 'Es9v…NYB')` = **1,752,210** rows (last 2026-09-27 16:49:58), not ~837k (that figure was a 30-day window). Still 0 rows since the fix (09-28..10-03); T28 reads 0 on the live pod.

### F-030 · Paying for firehoses we discard · S4 · INFERRED

Stream A ≈ 5.0 MB/s. Per-venue deliveries (24h): PumpSwap 34.6M, DLMM 12.6M, DAMM v2 7.0M, Whirlpool 4.6M, while
stored Whirlpool trades are ~9k/day. The code comment (`laser.rs:767`) measures stream A at ~29% of the Helius
bill (2026-07-29). Coverage vs cost is a product decision, recorded here for Phase 10.

---

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** 24h deliveries pumpswap 37.7M, dlmm 12.6M, damm_v2 7.3M, whirlpool 3.19M; stored whirlpool 302,452/day (was ~9k).

### 4.3 The tee (studied 2026-09-24)

How it works: the prod indexer's recv task calls `tee.tap(&update)` (`laser.rs:~2200`) right after decode. `tap`
(`tee/mod.rs`) stamps a source-wide `seq` and pushes an `Arc` into a `tokio::broadcast` ring of 16,384
(`TEE_CAPACITY`). Each sink gets a drain task (`tee/server.rs`, `subscribe`) that samples, prost-encodes and
`try_send`s into a per-sink mpsc of 8,192 (`OUTBOUND_CHANNEL`). The wire frame (`proto/tee.proto`) is
`{payload = raw SubscribeUpdate bytes, t0, t_src_send, seq}`. The sink (`tee/client.rs`) decodes, detects
`seq` gaps and resets, and drives the same handler as the direct LaserStream path.

### F-031 · Tee drops frames silently on a full outbound channel · S3 · CONFIRMED

`tee/server.rs`, drain task: `if out_tx.try_send(Ok(frame)).is_err() { if out_tx.is_closed() { break; } }`.
A FULL channel drops the frame with no log and no counter. The comment beside it claims a slow sink "will also
start Lagging", but the drain task keeps pulling from the broadcast at full speed and discards at the channel,
so `RecvError::Lagged` (the only logged drop) never fires. Proof: F-032.

**Prod check 2026-10-03 (`200010ba4`, verdict DONE):** T10: `tee_frames_dropped_total{consumer=staging-indexer,reason=channel_full}` 7d per-pod max up to 457,632; lagged 0.

### F-032 · Staging lost ≥121,568 frames in one day, invisible at the source · S2 · CONFIRMED

- Staging Loki (2026-09-23): `WARN tee: SEQ GAP ... missed=880 total_gap=121411 ... seq=76503899` and onward;
  latest `total_gap=121568` at 21:39:15 (counter since the sink process started; 152 gap WARNs in 40 min alone,
  41,204 frames).
- Prod Loki, same 24h: `|~ "tee: sink lagged"` → **0 lines**.
So the loss happened on the silent path (F-031) or in transit, and the source reports nothing.
Staging holds ~0.4%+ fewer frames than prod, spread across all tokens, with no replay (F-034).

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Staging still loses tee frames: sink seq gaps up to 47,910 per pod (7d); source now counts channel_full up to 457,632 per prod pod.

**Prod check 2026-10-23 (`1fbc17121`, verdict DONE; TRE-5305, batch 04 session 39c472f5, read 13:59-14:10Z):** T10 source side: `sum(increase(tee_frames_dropped_total{namespace="trenchers",consumer="staging-indexer"}[24h]))` = 0 (channel_full and lagged); 7 d per-pod max 0 on all 24 prod pods; daily `channel_full` 10-06..10-12 = 110,694 / 371,789 / 134,369 / 3,101,740 / 3,616,200 / 4,826,330 / 2,183,704 (5.3 to 10.5 % of tapped frames), then 0 every day from 10-13. Last drop 2026-10-12 12:45..13:15Z; st#3429 (staging `ST_TEE_SAMPLE_BPS=2500`) merged 13:37Z. Staging `tee_sink_seq_gap_frames_total` tracked the source series day by day (10-09: 3,104,801 vs 3,101,740) and is 0 since 10-13, so every lost frame was a `channel_full` drop at `tee/server.rs:180/198` (F-031); nothing was lost in transit. Cause: sustained sink deficit (36 to 56 frames/s for whole days at 100 %, staging at its 10 Gi limit), not a burst; a bigger outbound channel (8,192 today, `ST_TEE_OUTBOUND_CHANNEL`) only delays the first drop by buffer/deficit (~2.5 to 4 min per 8,192 frames) and costs ~7 to 21 KB per frame on the prod indexer (F-100). Fixed by sampling; no code or manifest change. Caveat: a sampled sink does not count forward seq jumps (`client.rs:264`, `&& !sampled`), so the sink gap series is structurally 0 from 10-12; the source counter is the only loss reading (OQ-S31). Restart holes (1 to 6 source restarts/day on staging) are F-034. Note for Anand: staging now receives 25 % of frames by design (F-035, batch 07); the unaccounted loss is what this finding closes.

### F-033 · Tee sink loss is log-only · S3 · CONFIRMED

`tee/client.rs`: `total_gap` and `restarts` are local variables surfaced only through `warn!`. No Prometheus
series, and staging has no metrics at all (memory: staging dropped from observability). The code comment itself
says the sink "silently diverges from the source".

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** `tee_sink_seq_gap_frames_total` emits from staging (scraped); no alert rule on `tee_*` metrics.

### F-034 · No replay on the tee; every disconnect is a permanent hole · S2 · CONFIRMED

`tee/client.rs` comment: *"The tee has NO replay, so lost frames are gone until the registry re-adopts each token
from a later trade."* A tee consumer logs `resume: not applicable` (`st-indexerd.rs:~12795`).
Prod Loki, 24h (09-22 22:28 → 09-23 22:28): 15 `sink drain task ended` / `sink subscribed` cycles for
`staging-indexer` and 3 for `ft-1`; typical gap 1.5–2 min each (e.g. 16:37:58 → 16:39:48, 19:30:49 → 19:32:16).
Every one is a window staging/ft-1 never receive.

### F-035 · Sampler breaks mint coherence on router txs · S2 · INFERRED (dormant)

`tee/mod.rs`, `forward_for_mints`: forward iff ANY non-allowlisted mint is in the subset. A router tx touching
mint A (in) and mint B (out) is forwarded whole, so the sink builds B from its router trades only. That is exactly
what the module says must never happen (*"a card built from a fraction of a mint's trades is silently corrupt"*).
Dormant: staging and ft-1 run `ST_TEE_SAMPLE_BPS=10000` (100%). It fires the day anyone samples.

### F-036 · Divergent quote-mint lists · S4 · CONFIRMED

`tee/mod.rs` `ALLOWLIST_MINTS_B58` = WSOL, USDC, USD1. `laser.rs:1294` `ROUTER_QUOTE_SKIP` = WSOL, USDC, **USDT**,
USD1. `quote_prices` keeps a third, demand-driven set. The same concept is hand-maintained in several places and
has already drifted.

### F-037 · Board publisher busy-spin on a dropped shutdown sender · S3 · INFERRED (code + staging logs)

`board_publisher.rs` `run_loop` (~1745): `select! { _ = shutdown.changed() => { if *shutdown.borrow() { return; } } _ = interval.tick() => {} }`.
When the watch sender is dropped, `changed()` returns `Err` immediately on every poll; the value is not `true`, so
the loop runs its body with no wait. In that state `on_term` → `on_epoch` refuses the same term, `reset(0)`s,
and refuses again next pass (`board_publisher.rs:~948`). Staging's crashed container (exit 1, 2026-09-23 22:14:08)
ended with the refusal WARN every ~2µs. Same code in prod (`58625438f`). Also: even without the spin, a refused
term re-logs that WARN once per window forever.

### F-038 · Simultaneous sink disconnect with no source restart · S3 · UNKNOWN

Prod Loki 2026-09-23 14:45:20.05 / .24: `sink drain task ended` for both `staging-indexer` and `ft-1`, and both
re-subscribed in the same second. The prod pod did not restart (age 24h+). Cause not determined.

---

### 4.4 Duplicates (studied 2026-09-24)

Where dedup happens: only at the ClickHouse writer. `persistence/clickhouse.rs` ~11030–11100: `RecentTradeKeys`
remembers `trade_key_hash(signature, event_index)` for 15 min (cap 400k) and DROPS a repeat before insert, so the
additive MVs fold once; the table's `ReplacingMergeTree ORDER BY (slot, signature, event_index)` is the backstop.

**Storage is clean (CONFIRMED):**
```sql
SELECT count(), uniqExact(slot,signature,event_index), uniqExact(signature,event_index)
FROM pulse.trades WHERE slot > top - 216000
-- 11,748,541 / 11,748,541 / 11,748,541 → 0 same-key dupes, 0 same trade at two slots (24h)
```

### F-039 · The registry has no signature dedup · S2 · CONFIRMED (code)

`st-indexerd.rs:9939` *"the in-RAM card has no signature dedup and a dual run would double-count V/TX/F"*;
`st-indexerd.rs:11408` *"`registry.handle_trade` has no signature dedup"*. The PumpSwap path guards an OLDER fill
from REPRICING (`registry/mod.rs:~8490`) but still COUNTS it, and every applied fill emits `PulseEvent::Trade`
and a bot signal (F-002). The writer's dedup sits after the registry, so it protects storage only.

**Prod check 2026-10-23 (`1fbc17121`, batch 02 session 46c1c024, verdict NOT_DONE, latent):** T9 `sort_desc(sum by (scope,kept_lane,dropped_lane) (increase(st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"}[24h])))` = committed>gap_heal 2,541, live>gap_heal 458, **live>live 0, committed>live 0** (13:57Z, 5 pods / 4 rollouts in the window): no same-block redelivery reached the writer. CH issue 1's exact card (prod since `a015b61d0`) offers every live fill to a `(signature,event_index)` overlay (`registry/mod.rs:16420`, `:16547`, `:25299` → `exact_counters.rs:3764-3800`, `:2290-2330`) and re-projects only the five counters (`exact_project` `:18834`, `apply_value` `exact_counters.rs:3898`); the outcome is discarded, so windows, holders, price/last_slot, ATH, retraction books, `PulseEvent::Trade` (`:16455`, `:16692`, `:25374`) and the bot signal (`update_signals` `:13751`, emit `:13833`) still apply/emit a duplicate twice. `st_indexer_card_counters_duplicates_suppressed_total{source="live"}` = 1,014/24 h, only in hours with fork orphan slots (24) and live retractions (1,673 fills), ~0.4-0.6 of the retracted count; writer key door `fork_reinclusion` 2,504. INFERRED: these are canonical fork copies (same key, different slot), not redeliveries. A dedup on that outcome would drop ~1,000 real trades/day from screens (the slot-keyed retraction `retract_slot` `exact_counters.rs:3445` / `live_retract_note` would then remove the only applied copy). Fix needs a slot-aware design (slot in `Card.resolved`, 512/card; `Observe` same-key-different-slot outcome; claim before the fold as `count_dust_fill` `registry/mod.rs:15784` does); options B/C on TRE-5312, handed to Anand. Shadow suppressions `st_indexer_shadow_suppressed_total{site="trade"}` 7,448 on the new pod are the 2c-3 standby shadow during the rollout, not a dedup. Found on the way: `st_indexer_card_counters_retracted_total{reason="writer_dropped"}` 1,105,833/24 h (U-16 in 03-state.md).

### F-040 · ~1,000 duplicate keys/hour of unknown origin · S2 · UNKNOWN

`st_indexer_trade_duplicate_keys_total` since pod start (~34h, 2026-09-24 07:51): `within_batch` **34,200**,
`across_batches` **372**. Hourly `within_batch` rose from ~60–125/h (09-23 morning) to 457 (13:51), 723 (14:51),
then **1,370–2,430/h** from 17:51, ~500–1,300/h overnight. Not flat, not tracking Solana volume.
`across_batches` spikes line up with the fork event (58 at 14:51 after the 14:24 skipped slots, F-001).
Two explanations, and they cannot be told apart from current data:
- **real duplicate deliveries** → each was applied twice by the registry (F-039): users saw it twice, bots got two
  signals, card volume/tx double-counted;
- **key collisions between different trades** → the writer silently dropped a real trade.
Checked and ruled out as the main cause: cross-venue band collisions (F-042): transactions mixing band-sharing
venues ARE stored intact (93 pump.fun+LaunchLab, 15 PumpSwap+LaunchLab in 24h).
The writer's own comment (`persistence/clickhouse.rs`, `retain_first_keys`, dev) names a third, benign source:
*"two writers delivering the same (signature, event_index) into ONE flush (the live tail plus a catch-up at the
tip, a restart-gap replay plus the first live slots)"*. Healer copies touch ClickHouse only, so that source would not
double-serve users. It would also explain the ramp through the day, if catch-up activity ramps.
Measurement built: T9 (`st_indexer_trade_duplicate_lane_pairs_total{scope,kept_lane,dropped_lane}`, PR st#2706):
`live`/`live` = registry applied twice; `live`/`catch_up` etc. = storage-only overlap.

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Re-observed (pod …xnq7j, 15.6h, `200010ba4`): duplicate keys ~36/h (435 in 12h) after the band cutover (pin 452000000, 2026-09-29); lane pairs live/live within_batch 202, live/committed 71, gap_heal/committed 260; residual live/live origin still UNKNOWN.

**Prod check 2026-10-23 (`1fbc17121`, pod …8gqbb, batch 03, verdict EXPLAINED):** `sum by (scope,kept_lane,dropped_lane) (increase(st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"}[24h]))` @14:00Z: committed>gap_heal 2,542, live>gap_heal 458, live>live 0, committed>live 0; 7 d: live>live 106 = `st_indexer_trade_fork_reinclusions_total{scope="within_batch"}` 106, all in 2026-10-22 12:00-13:00Z. Ledger `pulse.trade_key_breaks` 10-22 fork_reinclusion: 114 keys, kept slots 460001452-455, dropped 460001456-460012897, kept=lower in 3,087/3,108. Chain (public RPC finalized): 460001452-455 skipped; 4/4 sampled kept signatures landed at the higher slot. 97 phantom rows remain in `pulse.trades` at 460001452-455 (ingest 12:27:54Z, a 2 h live backlog the gate released: live released_rpc 906,894 / released_cap 75,449 / released_rpc_failed 567 in that hour). Per day 30 d, live>live == fork within_batch (10-05 5/5, 10-06 541/541, 10-07 1,120/1,120, 10-08 188/188, 10-22 106/106); exception 10-13 19Z: 84 SameTrade live redeliveries with stream late frames 13,310 and card duplicates_suppressed 4,124 that hour (F-039 scope). `st_indexer_trade_key_collisions_total` never sampled in 30 d. F-040's question is answered; no fix under F-040. Open defects routed: issue 3 (G4 door keeps abandoned copy on fail-open release, `apply_trade_key_door` clickhouse.rs:20774-20845 at prod; block_walk re-heal loop against pinned door; 97 stored phantoms + missing real copies for 10-22) and TRE-5312/F-039 (WS/bot side of redeliveries). Open unknowns (not findings): the 10-22 10:21-10:31Z deploy hole was replayed through the LIVE lane 2 h late and released in one burst, cause of the delay not investigated; O4 observer `st_indexer_trade_key_door_fork_total` left all 3,108 fork pairs `undecided` although the kept slots were finalized-skipped; on 10-13 19Z the card suppressed 4,124 duplicate fills but the door saw only 84, where the rest were dropped is unknown; `block_walk` re-healed the same 82 keys ~2x/h for 18 h (bounded, wasteful).

### F-041 · Dedup memory is lost on every restart · S3 · INFERRED

`RecentTradeKeys` is an in-process `HashMap` (no persistence). After a restart, a healer replaying pre-restart
slots (gap_heal / chain_catchup, their purpose after every deploy, F-011/F-012) meets an empty window and inserts
rows the table already has. ReplacingMergeTree merges the table copy away eventually, but the additive MVs
(`candles_1s`, `mint_daily`, `trader_pnl_daily`) have already folded it twice. Matches the ft-1 observation
recorded in memory (`mint_daily` 148% inflation from re-inserting writers). Not yet measured on prod (Phase 4).

**Phase 4 reading (2026-09-30, pod `…vvljl`, `0450a8009`, ~7.6h since boot):** T13 `st_indexer_heal_rows_unjudged_total` = 0 in every
lane and reason (incl. `before_first_flush`); the probes caught 166 replayed rows (`already_in_table` catch_up/boot_band 123,
catch_up/old_partition 43); `st_indexer_ch_dedup_probe_failures_total` 0. `pulse.trades` partitions 20260928-30 hold 0 unmerged
duplicate keys (`count() - uniqExact(slot, signature, event_index)` = 0 on 20.2M / 18.2M / 5.3M rows). 7 days of
`system.query_log`: every INSERT into `trades` came from the writer with a dedup token (lanes live, mixed, gap_heal, restart_replay,
catch_up; 0 errors); the two other `INSERT INTO pulse.trades` in the code are tests. So the mechanism is real, but on this pod the
filters held. Remaining exposure: a committed-frontier probe failure is fail-OPEN (rows inserted, cells sent to the repair ledger,
`clickhouse.rs:16445-16485`). Not closed: one pod, one boot.

**Note on the 2026-10-03 re-verification (Phase 4, read on `9708c2e71`, pod `…cw9c7`, ~1.2 h).** The re-verification row reads
`live/before_first_flush` (1,291 on `200010ba4`) as "dedup memory still lost on restart". By T13's own reading rule (TELEMETRY.md T13:
"read it with `lane!=\"live\"`") that cell counts the live TAIL in the batches before the first flush, not replayed rows. On
`9708c2e71`: unjudged `live/before_first_flush` 945, every non-live cell 0; already_in_table catch_up/committed 12,
catch_up/old_partition 31; probe failures 0; `trades` 20261001-03 hold 0 unmerged duplicate keys (20.6M / 21.2M / 10.9M rows).

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Re-observed (pod …xnq7j, 15.6h): heal_rows_unjudged 0 in every heal lane; live/before_first_flush 1,291; dedup_probe_failures 0.

**Batch 04 re-check 2026-10-23 (TRE-5314, session 39c472f5; pod `st-indexerd-c4b764d49-8gqbb`, `1fbc17121`, up 12:39:47Z, read 13:59-14:08Z; 5 boots in 24 h).** Verdict DONE in effect. `RecentTradeKeys` is still an in-process `HashMap` (`clickhouse.rs:20037`, `Default` at `:20875`), but no restart path relies on it: the boot band is armed on every takeover by the handover anchor even with `ST_RESUME_FROM_SLOT=0` (`st-indexerd.rs:29519-29524`; resume starts at the previous leader's last committed slot + 1), the committed-frontier probe judges every row at or below the flushed frontier (`:21143-21235`, fail-open hands cells to repair BEFORE the insert), the write log replays an exited writer's trades records KeyFiltered and fail-closed (`ch_wal.rs:2451-2612`; today's boot adopted 1 record, `shed_ranges`, no trades record unacked), and issue 1's daily reconcile rewrites any disagreeing `mint_daily` cell. T13: every non-live `unjudged` cell 0 on all 5 boots; `live/before_first_flush` 0 on this pod, 701/933 on two 10-22 boots (live tail above the band); `already_in_table` 24 h gap_heal/boot_band 62,638, catch_up/committed 86; probe failures 0. `pulse.trades` 20261021/22/23: 0 unmerged duplicate keys (22.1M / 20.9M / 10.2M rows). `mint_daily` vs canonical raw: 40/40 mints exact for today's restart window (461,401 = 461,401, day not yet reconciled) and 40/40 for the three 10-22 restarts (938,812 = 938,812); `query_log` 12:20-13:30Z: every trades INSERT from the writer with a token, 0 errors; `DuplicatedInsertedBlocks` 0 in 3.16 d uptime. Residual exposure (not shown, OQ-S32): the first post-restart batch is judged by the band only (`flushed_max_slot == 0`, `:21160`); 0 rows in 5 boots; fix if ever > 0 = arm the committed filter from the boot watermark. Linear comment `65d3f5a3`.

### F-042 · Hand-copied `event_index` bands · S4 · CONFIRMED

`venue.rs:205` `EVENT_INDEX_BANDS` is the registry (with a non-overlap test), but every write path types the
offsets as literals: live handler, `gap_heal.rs:1785–1944`, `trade_backfill.rs:5562–6050`,
`seven_day_backfill.rs:2598–3725`, `chain_catchup.rs:800–997`. Two bands are documented shares
(pump.fun + LaunchLab at 0, CPMM + DAMM v1 at 14,000), and PumpSwap is numbered into band 0 (`events.len() + i`,
`st-indexerd.rs:3676`) without its own entry. If one path ever disagrees with another for the same venue, a healed
trade and its live copy get different keys and are both kept. Latent; no live collision found.

---

### 4.5 Restart and reconnect (studied 2026-09-24)

### F-043 · The last deploy's hole was never healed or recorded · S2 · CONFIRMED

Deploy of `58625438f`, 2026-09-22 ~12:24 UTC. `pulse.trades` per 15s (block_time): ~2,500–3,500 before and after;
12:24:30 → 1,235; 12:24:45 → 1; 12:25:00 → 1; 12:25:15 and 12:25:30 → 0; 12:25:45 → 2,916.
```sql
last live slot before = 449378062, first after = 449378318 → gap 256 slots
rows in (449378062, 449378318) today = 5   ; rows/slot just before = 50.8  → ~13,000 trades missing
pulse.ingest_breaks for 449377900..449378500 → only 10 slot_missing_rows breaks for 449377926..449377996, nothing for the hole
```
Blackout ≈ 65–75s (matches the 60–90s estimate). Cause: `Recreate` + resume disabled (F-011, F-012); nothing heals it
(F-044, F-047) and nothing records it (J1 only audits slots that reached the socket; no "restart gap" break is written).

**Recording + healing BUILT, not deployed (Steps 0-1, st#2717, 2026-09-24).** Every leader boot writes a `restart_gap`
row to `pulse.ingest_breaks` over [prev committed + 1, first stream slot − 1] (zero-width and `resolved` when resumed at
H+1), queued into the targeted re-ingest lane (R12 probe-filtered) in 1,500-slot chunks, and rewritten `resolved` after
a clean drain; open rows older than 30m alert (`IndexerRestartGapUnhealed`). Stays CONFIRMED until a prod boot shows a
row. Re-queuing rows left by crashed pods is Step 4.

**Addendum (st#2720):** open `restart_gap` rows left by crashed pods are adopted by the gap queue and closed.

### F-044 · Frozen watermark with a live-looking timestamp · S2 · CONFIRMED

```sql
SELECT * FROM pulse.watermark FINAL
-- last_slot 442293660, heal_from 441595112, heal_to 442293660, updated_at 2026-09-24 08:37:00
-- live head 449976591 → 7,682,931 slots (~854 h, ~35 days) behind
```
The same `last_slot` as recorded in the 2026-09-09 resume-outage note (memory `prod-resume-from-slot-outage`), so it
has not moved in ≥15 days, while `updated_at` is rewritten every sweep: the freshness stamp says alive, the value is
frozen. This watermark is the resume anchor (why resume had to be killed) and the heal cursor.

**Root cause found 2026-09-24 (Step 3, st#2715), CONFIRMED from code, consistent with prod.** Only two things move
`last_slot` (`gap_heal.rs` on dev `ec2dc8c55`): (1) `absorb_live` (~L728) takes a live advance only under
`GAP_HEAL_MIN_GAP_SLOTS` = 30, on a 10s tracker tick that shares one `select!` loop with the sweep (~L4776-4860), while
the chain makes ~27.3 slots/10s (100,000 slots in 10h10m of `pulse.trades` block_time), so one late tick puts it out of
reach; (2) heals, but while a block-walk cursor is open `classify_gap` (~L679-681) returns `Large(cursor)` before any
fresh-gap or `Unreplayable` check, so `last_slot` sits at `heal_to` until the walk ends, and `persist_if_changed`
(~L2690) rewrites the row every sweep as `heal_from` moves (the live-looking `updated_at`). Prod: `heal_from` rose
440,118,148 → 441,614,272 from 09-10 to 09-24 (~106k slots/day, `deriv` 1.11-1.32 slots/s), so the healer is not
wedged; the walk should end ~09-30/10-01 and the freeze recurs at the next `Large` capture. `IngestWatermarkLagSustained`
has been FIRING (warning) unnoticed; `st_indexer_watermark_lag_slots` = 7,741,214. Refuted: dropped-floor regression,
min over a dead lane, a separate heal-cursor row. The fix is a multi-range gap queue (Step 4), not a bigger absorb window.
Split built in st#2715: `pulse.watermark` row id=2 = the live-committed frontier (always moves), plus
`st_indexer_live_frontier_slots_behind`, `st_indexer_watermark_absorb_refused_total{cursor}`,
`st_indexer_watermark_loss_floor_total{outcome}`.

**The "35-day backlog" is ~27.6k slots, not 7.7M (CONFIRMED).** Per-day slot coverage above 442,293,660 is
99.4-99.95% (dips 08-28 95.17%, 09-02 97.33%, 09-09 96.92%). Hole scan: 81 runs of ≥60 empty slots totalling 27,590
slots (+24 runs of 20-59, 816 slots); largest 442429363..442438628 (9,266, 08-28), 443664095..443669369 (~5.3k,
09-02), 445616991..445622650 (~5.7k, 09-09 outage), and the 09-22 deploy hole 449378090..449378317.

**Fix BUILT (st#2720, 2026-09-24):** gap queue; row 1 now means "ingested or durably queued" and follows the live edge
(fresh gaps queued, the legacy cursor converted by a hole scan and cleared; `GAP_HEAL_QUEUE=0` = rollback). Stays
CONFIRMED until a prod boot shows `st_indexer_watermark_slots_behind` < ~100.

### F-045 · Live loses ~2.2% of real trades in an ordinary hour · S2 · CONFIRMED

J7 targeted re-ingest, 2026-09-24 05:06–05:12 (`gap heal: targeted re-ingest drained ... reason="j7_recount"`), six
1,500-slot chunks each inserting 40k–66k rows beside 73k–90k pre-existing. Chunk 449665123..449666622 split by writer:
```
size bucket        live     heal_inserted
< 0.0001 SOL        443        5,176
0.0001–0.0005     3,799       25,148
0.0005–0.001        942        2,566
0.001–0.01        6,640          466
>= 0.01 SOL      74,245        1,616
```
1,616 + 466 = 2,082 real-size trades live never stored in ~10 minutes with no deploy or reconnect: ~2.2% of real
trades. `recount.rs` estimated this "upstream residual" at ~1.3%; it is measured now. J7 re-ingests one random hour
a day, so ~23 of 24 hours keep the loss. Where live loses them (Helius delivery, filter swaps F-016, tee-like drops,
parser gaps) is UNKNOWN; T5/T17 will split it.

**Re-split 2026-09-24 (Step 6): mostly POLICY, not loss.** The table above counted PumpSwap heal rows only. Over the
whole J7 hour (slots 449656123..449669848; heal = ingested 09-24 05:00-05:20, live = ingested before 09-23 12:00, since
prod `pulse.trades` has no `lane` column) there are 23,439 real-size heal rows (3.1%): 18,195 PumpSwap fills live
REFUSES as side pools by design (`venue_fill_refused_total{venue="pumpswap_native",cause="secondary_pool"}` = 1.67M/day;
~1,531 of them are v1 graduates' own pools, F-066); 4,320 LaunchLab trades live quarantined as `exotic_quote`; 401 in 14
whole slots lost to three Helius "deployment restart" disconnects (F-068); and a residual of ~305/h (**~0.04%**), cause
UNKNOWN (T5/T17). No heal row is in a skipped slot; the mint-in-filter-set hypothesis is out (the whole PumpSwap program
is subscribed). Hourly recount rejected on cost: ~382 GB/day of stream bytes (~4.5M credits/day) for ~0.04%.

**ALREADY SOLVED on prod, 2026-10-23 (batch 02 session 46c1c024, image `1fbc171217aa6ea28a11244f22b63db86a13ede7`, read 13:57Z).** The DoD metric: J7's count-only recount of a full random hour found `missing_rows=3` (10-22 05:11Z, hour 2026-10-21 22:00Z, 16,835 slots) and `missing_rows=6` (10-23 05:06Z, hour 2026-10-23 01:00Z, 17,130 slots, 1,030,819 rows); all nine targeted re-ingests drained `handed=0 landed_new=0` after a first refusal `writer barrier … not confirmed durable (still buffered)`, i.e. the rows were in the writer's buffer, not lost: 0 real trades missing in 2 of 2 hours (≤ 0.0006 %). 24 h T17 real-size by lane: gap_replay 62,424, block_walk 4,720, restart_gap 3,032, j7_recount 7 vs 20,137,369 live rows (`st_indexer_decode_funnel_total{stage="stored"}`); of the gap_replay rows 62,638 were dropped by the writer's boot-band probe (T13 `gap_heal/boot_band`) and the gap queue's read-back landed 2,740 rows in total (2,133 in the 08:16Z deploy band, 459 in one loss_floor range; ordinary-hour ≈ 600/day = 0.003 %). Current pod (booted 12:39Z, no deploy artefact): 4 real-size heal rows / 1,240,168 live rows = 0.0003 %. PumpSwap funnel 24 h: parsed 18,770,626 → registry 16,479,534 → stored 9,687,500; registry − stored 6,792,034 = T70 dust 6,764,954 + cardless 34,097 + stale_dust 240 (commit_refused, unrouted, empty_reserve 0): the F-217 uncounted gap is gone. Cause of the residual = F-216/F-217, removed by st#3214 (merged dev 2026-10-09 10:27Z) and st#3401 (merged dev 2026-10-12 23:09Z, main 2026-10-13 via st#3449), both ancestors of `1fbc17121` (attribution to #3214 INFERRED from timing per Sahil's TRE-5810 note; the prod numbers are measured). **T17 reads wrong after a deploy (measurement, not loss):** it counts at hand-off (`gap_heal.rs:4967`, `:5124`, `:6385`; lane at `:8218`) before the writer's boot-band probe (`persistence/clickhouse.rs:2363-2430`). At boot the deploy-boundary force-heal queues the watermark→tip band as a fresh gap while stream A re-delivers the same band under the armed boot-band filter (`gap=747`, 08:23:16Z); the replay hands ~37k rows, the writer barrier is "not answered", the chunk retries three times and every attempt is counted (pod 7qtp9 08:24/08:27/08:32Z +20.7k ×3 = 62,033 vs 62,579 boot-band drops; pod npzd2 10-22 10:27Z 40.7k ×3 = 95,804 vs 89,296). Read `T17 − T13{lane="gap_heal",filter="boot_band"}` or the gap queue's `landed_new` for F-045. Found on the way (U-17..U-19 in 03-state.md): block-walk retry loop re-walks two chunks every ~30 min (~3.9k T17 block_walk rows/day); J7 flags still-buffered rows as `missing_rows`; `restart gap monitor: watermark read failed … TOO_MANY_SIMULTANEOUS_QUERIES (56/56)` at boot 08:20:58Z.

### F-046 · Live and heal disagree on dust · S2 · CONFIRMED

Same chunk: heal-inserted rows have median 0.00024 SOL and 94% are under 0.001 SOL (32,890 of 34,972); live rows
have median 0.257 SOL and 6% under 0.001. Live does store some dust, so this is a policy mismatch between writers,
not a clean threshold. Effect: a healed hour carries ~40% more rows (mostly dust) than its neighbours, and every
additive MV (`candles_1s` trade counts, `mint_daily`, `trader_pnl_daily`) inherits the discontinuity. It also makes
J7's `recount_delta` (F-009) read as massive loss when most of it is dust.
**Beyond dust (Step 6, 2026-09-24):** the healer also stores PumpSwap side-pool fills live refuses by design and LaunchLab
trades in unpriceable quotes live quarantines, with a `sol_amount` whose correctness is UNKNOWN (4,320 real-size rows in
the J7 hour). The Step 2 persistence rule must cover side pools and exotic quotes too.

**FIXED IN CODE (st#2718, not deployed), 2026-09-24.** The mismatch covers three classes: dust, PumpSwap side pools,
and keys live quarantined (`exotic_quote` etc.). One rule now covers all three (`store_rule.rs`: `is_dust`,
`pumpswap_secondary_pool_mint`, `writer_verdict` at the writer for every non-live lane, plus J7 probing
`pulse.trades_unpriced`); live's decisions are unchanged (registry delegates; pinned table test). Live's dust rule:
under `WASH_MIN_TRADE_USD` ($0.10) at current SOL/USD, or under 0.0006 SOL when the oracle is cold; platform wallets
exempt. Prod dry-run: 26.4M late dust rows since 08-07; 131k live-quarantined `exotic_quote` rows (~90% real-size) and
~374k live-dust rows re-stored by healers on 09-17..23; ~459k side-pool rows by proxy. Cleanup PREPARED, not run:
`docs/architecture/dust-cleanup-2026-09.md`. Blockers: `trader_pnl_daily` 202609 rebuildable only as a whole month; no
`candles_1m` rebuild for days before 08-25; F-067 misdated rows need re-dating first.

### F-047 · Chain catch-up never catches up · S3 · CONFIRMED

Loki, every 30s on 2026-09-24: `chain catch-up sweep done ... walked=1..10 ... stale_visible=125..153
stale_scope=1257..1313 budget_left=0`. The budget is spent every sweep and the stale backlog is flat, not shrinking.

**Cause located 2026-09-24 (Step 7) · fix st#2716.** Live env has no `CATCHUP_*` overrides (defaults: 10 calls/sweep,
sweep 30s, scope 8 walks/sweep, 2h cooldown). Loki 09-24 11:35-12:57, 164 sweeps: `budget_left=0` in 163; visible
walks 4.0/sweep vs 4.2 needed (126 cards, keeps up); scope walks 0.13/sweep vs 5.4 needed (1,299 cards) = 2.4% of
cadence, because scope only gets what visible leaves. Lane spend ~31.8k calls/day, exactly the cap. "stale" is demand,
not missing data. Fix: separate `CATCHUP_SCOPE_TX_BUDGET=8` (0 = rollback, worst case +23k calls/day ≈ 0.35% of plan),
`st_indexer_catchup_overdue_cards{set}`, alert StIndexerdCatchupScopeBacklogNotDraining.

**Prod check 2026-10-23 (`1fbc17121`, 7 d, batch 03).** The fix is in prod (code byte-identical to dev; deploy has no CATCHUP_* override; boot line scope_tx_budget=8, scope_cooldown_s=7200). Scope lane: 2,873-2,879 sweeps/day all budget=exhausted, 22,972-23,038 calls/day (= 8 x sweeps, the cap), 11,146-12,035 walks/day (4.02/sweep, 1.99 calls/walk). Visible: 28,863-30,361 calls/day, 4.6 walks/sweep. Overdue scope (namespace-combined, 7 d @5 m): p10 115 / p50 192 / p90 298 / max 793 / mean 212, at 0 in 0.05% of samples; stale scope mean 665 (max 905). The 2 h minimum of overdue scope (the alert's input) peaked at 276; StIndexerdCatchupScopeBacklogNotDraining is loaded and never fired in 7 d. Demand at the 2 h cooldown is ~4.5 walks/sweep (~9 calls) vs 4 funded, so the queue settles at ~190 = ~24 min extra wait beyond the 2 h cooldown (Little's law); the 793 max is boot recovery (in-memory cooldown map; 22 pods in 7 d; drains to plateau in ~60 min). Overdue is bounded by the stale set and the cooldown, not unbounded. No code defect. Not FIXED by the metric's pass condition ("trends to 0"), but the design cap is met exactly; options to Anand: (A) accept, (B) `CATCHUP_SCOPE_TX_BUDGET=10` (+5.8k calls/day, ~0.09% of plan), (C) `CATCHUP_SCOPE_COOLDOWN_SECS=10800`. Alert threshold 400 re-derived from the week and kept. Open unknowns (not findings): `catchup_sweeps_total{budget="exhausted"}` is ~100% by construction once the scope lane is cap-bound (`chain_catchup.rs:4572`), only the sweep log separates the lanes; the in-memory cooldown map re-walks the whole ~650-card stale scope set for ~60 min after every restart (no extra credits, only delay).

### F-048 · Gap-heal counter-rebuild breaker flapping · S3 · FIXED

Loki: `gap heal: counter-rebuild breaker OPEN: ClickHouse keeps failing the raise-only counter rebuild ...
pause_secs=300 fail_limit=3` (08:36:21) and `... breaker closed` (08:19:35). Why the rebuild fails: Phase 4.

**CONFIRMED 2026-09-24 (Step 7) · fix st#2716.** 39 opens in 24h, open 16% of the day
(`avg_over_time(st_indexer_gap_heal_rebuild_breaker_open[24h])` = 0.163). Of this lane's reads (system.query_log, 24h)
805 finished / 531 failed; 512 of the failures are Code 159 deadline cuts at the 15s budget, 19 are Code 241. Cause: the
post-write full-history verification (`CH_SHADOW_VERIFY_POST_WRITE=1`, `LIMIT 1 BY` over `pulse.trades WHERE mint=?`,
median ~19M rows / ~2 GiB) reaches Blob cold partitions in 74% of reads, which fail 78% (local-only 34%); 405 mints
never landed a rebuild. A deadline cut counted like a ClickHouse error toward the shared 3-failure streak. Fix: deadline
cuts need 10 consecutive failures, refusals still 3 (`GAP_HEAL_REBUILD_DEADLINE_FAIL_LIMIT=3` = rollback); replay
predicts ~3 opens/day. The verification is kept (it catches real inflation: post-write 380 disagree / 21,190 agree).

**FIXED, verified in prod 2026-10-23 14:08Z (`1fbc17121`, pod `st-indexerd-c4b764d49-8gqbb`, TRE-5321, batch 04 session 39c472f5).** `changes(st_indexer_gap_heal_rebuild_breaker_open[24h])` = 0, `avg_over_time(...[24h])` = 0.0; Loki `counter-rebuild breaker OPEN` 0 in 24h; `st_indexer_gap_heal_rebuild_failures_total` deadline 60 / refused 0 per 24h; `rebuilds_skipped_total{reason="breaker"}` 0; `shape=counters_rebuild` 285 finished / 106 Code 159 / 0 Code 241 in 24h. 7d: 19 opens, all inside two ClickHouse-overload episodes (10-16 17:57-20:55Z, 8 refused during the exact-counters cutover/rollback; 10-20 18:23 to 10-21 01:52Z, 9 deadline while cohort_rederive 13.8 TB + ath_candle_floor 4.6 TB ran), none since. #2724 is live (boot line `deadline_fail_limit=10 refusal_fail_limit=3`); the full-history post-write verification named as the cause no longer exists in the prod commit (`ch_bounds.rs:144` deletion note; TRE-6074 off 10-12, deleted 10-16). Remaining 15 s cuts come from the 1% sampled rollup_vs_raw check and the rollup-unavailable raw fallback, tracked as TRE-6074's reopened residual. Side observation, not a finding yet (code-inferred, prod-consistent, not fixed here): `trade_backfill::rebuild_counters_inner` returns `false` fast for `RebuildNeed::Defer` and the `CH_ROLLUP_ERROR_NO_RAW` path, and `gap_heal::run_rebuild_batch` (~`gap_heal.rs:1600-1612`) counts any fast `false` as `refused` toward the breaker; explains the 8 refused opens on 10-16 with 0 CH exceptions; dormant since 10-17. Old worktree `st-wt-ch-backoff` (anand/ch-gapheal-rebuild-backoff, never a PR, not in dev) is abandoned and superseded; cleanup is Anand's.

### F-049 · Staging indexer instability · S3 · UNKNOWN

`kubectl -n staging get pod -l app=st-indexerd` (2026-09-23 ~22:28): pod age 47m, `RESTARTS 2`, last state
`terminated exitCode 1 reason Error` at 22:14:08. The crashed container's last lines were the board-publisher spin
(F-037). Prod Loki shows 15 `staging-indexer` tee subscribe/drain cycles in 24h (F-034). Staging runs a different
image (`4d8d5419`) deployed from `lab_dev` (memory: tuner-lab ClickHouse in staging), so part of this may be that
branch's own churn. Why it exits 1: not determined. It matters because staging is the soak gate for prod.

### F-050 · The tee's "one subscription" premise is false · S4 · CONFIRMED

`tee/mod.rs` module doc: *"A single Helius LaserStream endpoint permits exactly ONE live subscription."* Evidence against:
- Code: stream A (`laser.rs`), stream B (`holder_stream.rs:2908`) and the gap-heal/J7 replay (`gap_heal.rs:3307–3315`)
  all build their connection from the same `HELIUS_API_KEY` (`HeliusConfig::from_env()` → `laserstream_config()`).
- Prod, 2026-09-24 04:50–05:18: `increase(helius_stream_bytes_total[28m])` = stream a 7,357 MB, b 407 MB, replay
  16,192 MB concurrently, with `increase(st_indexer_stream_resubscribes_total[28m])` = 0.
- Plan: `helius_usage` → `professional_plus_5_v4`; Helius docs: Professional plans get up to 100 concurrent gRPC
  connections (Business: 10) — https://www.helius.dev/docs/faqs/laserstream
Consequence: the tee exists for a constraint that does not exist (it still saves bytes/credits). It also unblocks
fix-01 Phase A: the standby pod can subscribe to Helius directly.

### F-051 · Helius credits over pace · S4 · CONFIRMED

`helius_usage` 2026-09-24 09:29: creditsUsed 68,621,810 of 200,000,000 (34.3%) at 32.4% of the cycle; projected
211,811,411; `overPace: true`, ~18 days to exhaustion vs 19.6 left. Split: rpc 62.0M credits (60.5M requests),
das 6.0M, laserstreamGrpc 0 credits (5.4 TB transferred). Any fix that adds replay/RPC (fix-01 Steps 4–6) must be
costed against this.

### F-052 · Indexer over-reserved on its node · S4 · CONFIRMED

Node `aks-dataarm8-40553639-vmss000005`, Standard_D8ps_v6 (ARM, 8 vCPU / 32 GiB), allocatable 7.82 CPU / 30.55 GiB;
requests 85% CPU / 94% memory (indexer 6 CPU / 26 GiB req, 7 / 26 lim; redis 0.255 / 2 GiB req).
Measured (Prometheus, 7 days, `namespace="trenchers"`): indexer CPU p50 2.24, p99 2.99, max 5m 3.62, max 1m 4.06 cores,
CFS throttling 0; working set peak 13.8 GiB (RSS 13.4), 0 OOM; PSI cpu-waiting avg 0.6% / max 1.7%, memory 0,
io ~0. Node: CPU avg 2.65 / max 4.12 cores; MemAvailable min 13.96 GiB. Redis: peak 2.43 GiB, 0.19 CPU.
Trap: the indexer sizes its tokio threads from the CPU LIMIT (`runtime.rs`), so lower the request, not the limit.

### F-053 · Restarts are frequent, so deploy holes add up · S2 · CONFIRMED

`container_memory_working_set_bytes` by pod, 7 days: 10 distinct `st-indexerd` pod names (09-17 → 09-24). Each start
opens a hole like F-043 (~256 slots, ~13k trades), so on the order of 130k trades/week are lost to restarts, and none
are recorded or healed (F-043, F-044). Memory per pod: ~11 GiB within 4h of boot, then +0.06 → +0.015 GiB/h and
flattening; no pod lived long enough to show a later peak than 13.8 GiB.

### F-054 · RETRACTED 2026-09-24 (see R-002)

### F-055 · Existing standby mode unused by deploys · S3 · CONFIRMED

New pod 12:24:48.631: `contending for leadership (active-passive HA)`, `leader: standby — another instance holds the
lock; warming from snapshot`; 12:25:25.510 `leader: ACQUIRED leadership (P1-6 fencing epoch minted) epoch=1048601`.
Old pod 12:24:38.816: `leader heartbeat stopped (lock will expire for standby takeover)` (lock `indexer:leader`,
ttl 30s, refresh 5s). So active-passive HA with fencing exists, but `strategy: Recreate` removes the old pod before the
new one starts, and the lock is left to expire rather than released. Everything the leader does after acquiring
(token_card hydrate 3.7s, ClickHouse window backfill 11.3s, writer and reconcilers 5.2s, THEN the LaserStream
subscription at 12:25:45.689, `boot_ms=57063`) happens after takeover.
Also seen: the old pod's final `txs_undecodable` flush failed with ClickHouse `SOCKET_TIMEOUT` (30s) at 12:24:39.

### F-056 · Room-ledger orphan-sweep test is flaky (shared process-global ledger) · S4 · CONFIRMED

`terminal::rooms::tests::the_orphan_sweep_reclaims_a_snapshot_with_no_room` (`crates/st-indexer/src/terminal/rooms.rs:3129`)
failed at :3156 ("a snapshot whose room is still live must be left alone") in task-CI run 35993592530 (2026-09-24),
on a stack that does not touch `terminal/`; it passed in runs 35990106462 and 35991257078 on identical `rooms.rs`.
Cause (code): `room_ledger` is process-global and `cargo test` runs tests in parallel. Any other test's `RoomManager`
that sweeps twice sees `LiveLedgerMint` with no room of ITS OWN and reclaims it. The test comment already notes the
sweep spans the global ledger for the return count but not for the deletions. Product impact: none (one manager per
process in prod). Effect: random red CI on unrelated PRs. Not fixed here (rule 2).

### F-058 · A frozen watermark blocks every fresh-gap heal · S2 · CONFIRMED

While the block-walk cursor is open, `classify_gap` returns the cursor before planning any new gap (F-044), so no fresh
hole is healed: 81 holes of ≥60 slots (27,590 slots, including the 09-22 deploy hole, F-043) accumulated since 08-28
and none was healed. Needs the multi-range gap queue (fix-01 Step 4).

**Fix BUILT (st#2720):** multi-range durable queue in `pulse.ingest_breaks` (kind `gap_queue`, ≤1,500-slot rows), newest
first, replay lane within ~16.7h of the tip, probe-filtered block walk beyond; fresh gaps planned while old ranges heal.
Historic holes via `GAP_QUEUE_BACKFILL_SCAN=1` (one-shot, idempotent, NOT yet run; ~34k slots, ~8h).

### F-059 · Live loss floors are consumed without effect at or above the watermark · S2 · CONFIRMED (code), frequency UNKNOWN

The gap-heal tracker's `take_dropped` is take-and-clear and only acts when `floor - 1 < last_slot`. With a healthy
tracker a live drop is newer than the last absorbed tip, so it regresses nothing and the next absorption can step over
it with no heal; while row 1 is frozen, every live drop is discarded this way. There was no metric for it;
`st_indexer_watermark_loss_floor_total{outcome="at_or_above_watermark"}` (st#2715) now counts it. Fix with Step 4: hold
absorption below an unhealed floor.

**Fix BUILT (st#2720):** a live loss floor queues `[floor, min(tip, floor+50k)]` instead of being stepped over
(`watermark_loss_floor_total{outcome="queued"}`).

### F-060 · The sub-30-slot absorb misses routinely, causing needless small replays · S4 · INFERRED

With no cursor open, each late 10s tick leaves a ~30-40-slot delta the next sweep replays although live already
ingested it: dedup-safe, but wasted gRPC replay bytes. `st_indexer_watermark_absorb_refused_total{cursor="none"}`
(st#2715) will measure it.

### F-061 · A silent-but-open LaserStream is never resubscribed · S2 · CONFIRMED (code + 09-23 prod stall)

helius-laserstream 0.4.1: HTTP/2 keepalive 30s/5s (`client.rs:304-306`) catches a dead TCP peer, not a server that
holds the connection open and sends nothing; the gRPC ping (`client.rs:158-171`) never checks the pong. `run_stream_once`
(stream A), `holder_stream.rs:3483-3530` (stream B) and the tee client had no idle arm. Prod 2026-09-23 14:59:10-14:59:58
UTC: 9 consecutive `ingest health events_5s=0` lines and zero `helius_stream_bytes_total` rate on a and b, workers idle
(queue ≤1000, no saturation), no error or reconnect log, self-recovered with a 50s backlog; nothing alerted. Once in 14
days (`count_over_time(...==0)[14d:30s]` = 1 per stream). Fix: stream-A silence watchdog from st#2697 (15s; #2713's own 90s idle resubscribe was dropped in its dev sync as superseded;
`ST_STREAM_SILENCE_TIMEOUT_MS`, 120s before the first update, `0` = off). Stream B: alert only (a reconnect re-bootstraps ~800 mints).

**Prod check 2026-10-23 (`1fbc17121`, pod `…8gqbb`, 13:59-14:05Z, batch 01 session 9c49bbbb):** DoD met: the deploy env sets no `ST_STREAM_SILENCE_TIMEOUT_MS`, so `laser.rs:613/745` gives 15 s and the boot line reads `silence_timeout_ms=15000 first_update_grace_ms=120000`; `st_indexer_stream_enabled` a=1 b=1 t=1 (stream T is new since 10-03); `IndexerStreamSilenceStopped`, `HeliusStreamA/BSilent`, `HeliusStreamA/BNeverDelivered` loaded, health ok. 14 d: `increase(st_indexer_stream_silence_stops_total[14d])` = 0 on all 38 pods; zero-byte 30 s samples a=27 b=17 t=17, every episode but one within 10 min of one of 37 pod starts; the one event (10-18 17:12:30-17:21:30Z, a/b/t together, pod up) was Helius `"Project is suspended"` on every connection: 13 error-ended runs, 0 silence stops, HeliusStreamSilent fired 17:14:39-17:20:39Z (glitchtip + slack-thread bridges delivered; azure voice unverified), HeliusStreamASilent one evaluation 17:21:09Z. Stream B's reconnect re-bootstrapped all 800 mints in ~5 min (+733 bootstraps, +1,560 gPAv2, +730 getSlot). B still has no timer arm (`holder_stream.rs:4288-4381`, same on dev 4ba124d98); `HeliusStreamBSilent` routes tier app critical, no pager (Slack only). Open st#3845 (TRE-7723) adds a 60 s stream-B watchdog with an `hs_beat` slot heartbeat and `st_indexer_stream_silence_stops_total{stream}`. Residual handed over to Anand: take st#3845 (option 3 of the design on TRE-5334); on landing fix the two rule texts (`HeliusStreamBSilent` "no idle watchdog", `IndexerStreamSilenceStopped` "Stream A") and the T19 label set. Stream T (`transfers_live.rs:1279`) also has no idle arm, outside this filing.

### F-062 · HeliusStreamSilent sums all streams, so a stream-A-only death does not page · S2 · CONFIRMED

`monitoring-alerts.yaml` HeliusStreamSilent sums a+b, so B's traffic hides a dead A; IndexerPublishStalled stays green
because holder and repaint frames keep publishing (publish age ≤30s through the 09-23 stall). st#2713 adds
`HeliusStreamASilent` (pages at 3m) and `HeliusStreamBSilent` (critical, no page).

### F-063 · StIndexerdVenueFeedFlatlined cannot fire when every venue goes silent · S3 · CONFIRMED (rule text)

Its third clause requires some venue to still be above zero (`monitoring-alerts.yaml` ~L515), so the all-venues case
(e.g. BlockMeta flowing, no transactions after a bad filter swap, F-016) is left to StIndexerdStalled (10m, Slack) and
CanaryMintsStale (~7m). A "BlockMeta but no transactions" watchdog needs T5 live first; not built.

**Build 2026-10-23 (prod `1fbc17121`; TRE-5336, batch 04 session 39c472f5).** Live rule set re-read via `/api/v1/rules` 13:59Z: third clause unchanged (`and on (namespace) (sum by (namespace) (increase(st_stream_a_venue_tx_total{namespace="trenchers",venue!~"raydium_v4"}[2h])) > 0)`), HeliusStreamA/BSilent key on bytes, so today the all-venues case is caught only by CanaryMintsStale (~7m) and StIndexerdStalled (10m, Loki, no pager label). T5 is live (`st_indexer_blockmeta_frames_total` 4.77/s, `st_stream_a_venue_tx_total` 160,914 per 3m over 12 venue labels; 24h minima per 3m: 222 BlockMeta frames vs 17,557 venue tx). [st#3876](https://github.com/TrenchersAI/solana-terminal/pull/3876) adds `HeliusStreamABlockMetaOnly` (critical, pager: call, same route as HeliusStreamASilent, T78): per pod, `increase(st_indexer_blockmeta_frames_total[3m]) > 0`, `st_indexer_blockmeta_frames_total offset 3m > 0`, and `sum(increase(st_stream_a_venue_tx_total[3m])) == 0` with a zero fallback only while the pod has no venue sample in the window. The guards exist because the BlockMeta counter is materialized at 0 from process start while venue series appear with the first attributed tx: a first draft read a leader's first live scrape (BlockMeta 0→196, one venue sample) as zero and would have paged on every takeover (2026-10-16 19:01:30Z, pod `…-72fj4`). Final expression true at 0 of 20,079 eligible 30s steps over 7d. promtool tests in `k8s/frankfurt/monitoring/tests/stream_blockmeta_only_alerts_test.yaml` (fail on origin/dev, pass on the branch) incl. the 26h all-venues case where StIndexerdVenueFeedFlatlined stays silent; disjoint from the byte rules (dead socket → BlockMeta flat → `> 0` fails). Docs: `docs/architecture/st-indexerd.md` "Not covered" paragraph. Checks at hand-off: promtool green; hosted Greptile check passed, 3 files, 0 comments (agent read Confidence 5/5 on app.greptile.com and pre-push CLI; the orchestrator could not re-read the score via the API, gate runs cancelled/superseded); lint red on `cargo fmt` drift in `daemon_metrics.rs`, `counters_reconcile/tests.rs`, `holder_ledger.rs`, none touched by the PR (dev-wide, st#3838/3835 open). Closes once merged, promoted, the manifest applied by hand, and the rule shows in `/api/v1/rules` with health ok. **Closed 2026-10-24:** merged to dev 13:08:50Z (6f1b43d96), manifest applied by hand ~13:20Z (server-side, field manager deploy-frankfurt, generation 109 → 110, dry-run had shown only this rule), rules API 13:25:09Z health ok / inactive / 0 fires, expression empty on prod (851 BlockMeta frames and 122,575 venue tx per 3m at that moment). Promotion to main rides st#3906. Found on the way, not fixed here: StIndexerdStalled is critical with NO pager label, so the slowest fallback never calls anyone (OQ-S35).

### F-064 · The tee consumer had no HTTP/2 keepalive: a vanished source hangs it forever · S3 · CONFIRMED (code)

`tee/client.rs:145-150`: no keepalive, no idle timer. A source pod IP that disappears leaves the sink waiting with no log.
Matches ft-1's "ingest dies on every prod indexer rollout" (hard-coded prod pod IP, F-013) - that link INFERRED. st#2713
adds a 30s/10s keepalive so the existing reconnect loop takes over.

### F-065 · Stream B has no dead-stream detector except 2h ClickHouse staleness warnings · S3 · CONFIRMED

No idle arm in `holder_stream.rs`; only ClickHouseTableStaleHolderSnapshots/State (>2h, Slack). st#2713 adds
`HeliusStreamBSilent` (alert only).

### F-066 · v1 pump.fun graduates are blacked out on their own PumpSwap pool · S1 · CONFIRMED · fix st#2714

The v1 migrate writer stamps `migration_target_dex="raydium"` (`st-indexerd.rs:3461-3463` @58625438f) and
`handle_migration` puts it on the card (`registry/mod.rs:5818`); `apply_routed_pumpswap_fill` (`:673-676`, `:971-990`)
then refuses the token's own canonical migration pool as a side pool: no price, tape, bot signal or ClickHouse row. The
identity heal in `handle_pumpswap_trade` (`registry/mod.rs:8789`) never runs because the gate refuses first. Over 3 days
159 of 234 v1 graduates had ZERO live PumpSwap rows vs 0 of 3,103 v2 graduates (8 vs 4,216 rows per graduate); public
RPC confirms the migrate's account[9] is the canonical PDA and the pools kept trading for hours. Dev stops new labels
(`live_target_dex`) but snapshot restore brings old ones back, and the gate is unchanged on dev (`st-indexerd.rs:831`).
st#2714 exempts exactly a "raydium" label on a pump.fun/moon.it card on its canonical migration pool.

### F-067 · The gRPC replay healer stamps `block_time = now()` for every non-pump venue · S2 · CONFIRMED

`gap_heal.rs:3229` (venue lanes: `Utc::now()`) and `:3457` (LaunchLab, `block_time_secs=0` → now) @58625438f. In the J7
hour 100% of healed DAMM v2 (43,245), LaunchLab (4,705), DBC (443), bags and moonshot rows carry the heal time (09-24),
not 09-23: wrong day partition, wrong candle / `mint_daily` bucket, and since `pulse.trades` is partitioned by
`block_time` the ReplacingMergeTree can never collapse them against a correct copy. The comment "heals only
minutes-recent gaps" is false for J7.

**Scale (Step 2 dry-run):** ~362k misdated healer rows over 09-17..23 (lower bound); 43,004 of 43,958 "on-time dust"
rows on 09-24 are DAMM v2 rows from 09-23 slots. Makes "ingest lag < 1h" unusable to identify healer rows for non-pump
venues. Code fix in Step 4; re-dating tool does not exist yet.

**Fix BUILT (st#2720):** replay rows take their slot's BlockMeta time (`ReplayTimeBuffer`; nearest BlockMeta ±400ms/slot;
wall clock only with no BlockMeta at all), counted by `st_indexer_gap_replay_block_time_total{source}`. Rows ALREADY
written with the heal time are not corrected (cleanup doc).

**Phase 4 reading (2026-09-30):** the fix is in prod: partitions 20260926-30 hold 0 rows whose slot lies > 5,000 slots before the
day's 0.1% slot quantile; 20260924 holds 7,501 and 20260925 1,634 (DAMM v2, LaunchLab, DBC, bags only). Of 3,702 such rows checked
(slots 449,656,123-449,657,482, stamped 09-24 05:03-05:04), **0** also exist on their true day (09-21..23): they are stored once,
under the wrong day, not twice.

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Reading 2026-10-03: `SELECT venue, count() FROM pulse.trades WHERE block_time >= '2026-09-24' AND block_time < '2026-09-25' AND slot < 449850000 GROUP BY venue` → **48,407** rows (DAMM v2 43,245, LaunchLab 4,705, DBC 443, bags 12, moonshot 2), all from 09-23 slots; the 09-30 quantile test (7,501) undercounts because these rows pull the day's 0.1% slot quantile down to 449,661,909. `st_indexer_gap_replay_block_time_total` block_meta 2,653,489 / wall_clock 0.

### F-068 · Helius-initiated stream resets leave whole-slot holes only the daily J7 finds · S2 · CONFIRMED

Loki 09-23 09:46:38 / 09:48:57 / 09:50:07: `stream-A TERMINAL error ... "connection has been closed due to a deployment
restart. Please reconnect from last handled slot"`; three resubscribes in 4 minutes left 14 slots with zero live rows
(994 trades). J1 wrote no break; the only record is J7's `recount_delta`. Step 4 material (queue reconnect holes).

**Fix BUILT (st#2720):** a socket-level reconnect detector queues `[last seen, first new]` as `stream_reset` (J1 not used:
its ~105k open rows/week are mostly policy differences).

### F-069 · PumpSwap park-and-replay rescue is effectively inert · S3 · CONFIRMED (metrics), impact INFERRED low

Prod pod: parked 4,285,843 (in_scope 1), replayed 2, promoted 2, dropped ttl 3,003,915, pool_cap 1,279,162, hint_retries
1.04B. Parks are almost all out-of-scope pools that expire; the retry scan does a billion no-op retries.

### F-070 · T12's handover gap gauge could report a phantom hole · S4 · CONFIRMED (code) · fixed st#2717

The T12 watcher (st#2708) sampled `resume::last_seen_slot()` (the HIGHEST slot seen) ~100ms after the first frame, so a
`from_slot` replay could already have run past its start and report a hole that is not there. st#2717 adds a
lowest-slot `FIRST_SEEN_SLOT` and the gauge reads it.

### F-071 · Old mints' full-history reads cannot finish while trades are slot-ordered and old partitions sit on Blob · S3 · CONFIRMED

53% of Blob-touching rebuild reads fail even at the 60s trade_backfill budget; 405 mints never landed a rebuild in 24h;
~1.1 TiB/day of failed reads in the gap-heal lane (system.query_log). Structural fix = a mint-ordered read path
(`CH_TRADES_MINT_ORDERED`, off in prod). See the CH storage review memory.

### F-072 · The rollup disagrees with raw for ~2-3% of mints, recently written or not · S3 · CONFIRMED

`rollup_vs_raw` over 3 days: post-write 380 of 21,570, sampled 17 of 591. The post-write verification is therefore
catching OLDER inflation too, not only the latest write's (links F-041, mint_daily inflation memory).

**Update 2026-09-25 (measured, T31 = existing `st_indexer_rollup_shadow_total`).** 24h in prod: `rollup_vs_raw` 7,422 agree / **105 disagree (1.4%)** / 114 error. Query: `sum by (check, outcome) (increase(st_indexer_rollup_shadow_total{namespace="trenchers"}[24h]))`. Lower than the 2-3% first recorded; still non-zero.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** Re-observed: rollup_vs_raw 15h agree 7,611 / disagree 283 (3.6%) / error 200 (pod …xnq7j).

### F-073 · A requeued touched mint is re-stamped "written recently" every sweep · S4 · INFERRED (code)

`HealState::note_touched` calls `note_mint_written(now)` on the requeue path too, so a mint the breaker or budget keeps
skipping is post-write verified indefinitely instead of for its 1h window. Not changed.

### F-074 · The #2708 and #2715 branches both add `PersistFrontier::confirmed_slot` · S4 · CONFIRMED · fixed on #2719/#2720

Combining them fails to compile (E0592). Fixed on the stacked #2719/#2720 branches; whichever of #2708/#2715 reaches dev
second must drop its copy.

### F-075 · The legacy block walk spent ~99% of its work re-reading data already present · S4 · CONFIRMED

The frozen cursor's remaining range (676k slots) held only 45 holes / 5,998 missing slots (prod hole scan, 2026-09-24),
so the ~1.2 slots/s walk was almost entirely re-reading existing blocks. The gap queue walks only the holes.

### F-057 · Boot band refuses CPMM card edges even when the replay is new · S3 · CONFIRMED (code) · FIXED in #2708

`resume::admit_card_edge` refuses every card edge inside the boot band (`resume.rs`, "In-band frames are refused"),
and exactly two call sites use it: Pyth price frames and CPMM trades (`st-indexerd.rs`, the `cpmm_trades_handler`
arm). The rule was written for the WATERMARK resume, whose band overlaps fills the ClickHouse restart replay already
applied. Under the fix-01 HANDOVER resume the registry holds exactly `H` and the stream starts at `H + 1`, so the band
carries only new fills: refusing them wrote the deploy window's CPMM trades to ClickHouse but never to the cards.
Pump.fun/PumpSwap/other venues never checked the gate, so they were applied (correctly under handover, and as double
counts under the old watermark resume, which is pinned off). Fix: `BootBand::arm_exact` for the handover anchor admits
card edges; any other band still refuses. Found while fixing Greptile's #2708 review, not flagged by it.

---

### F-076 · The legacy healer re-absorbs a loss floor near the tip in the same tick · S2 · CONFIRMED (code) · fix built #2712

`gap_heal.rs`, the 10s tracker arm (on `dev`): it takes the persist frontier's loss floor (`take_dropped`) and
regresses `last_slot` to just below it, then, in the SAME tick, `absorb_live` advances `last_slot` straight to the live
tip whenever the tip is within `GAP_HEAL_MIN_GAP_SLOTS` (30). A loss within 30 slots of the tip was therefore regressed
for and absorbed back before any sweep ran; nothing replayed it, and the next tick cleared the repair floor, so a
handover could even be recorded above the missing trade. Example: loss at slot 999, watermark 1,000, tip 1,010.
Found by the Greptile review of #2712. Fix: `HealState::loss_heal_until` blocks absorption and makes the sweep
bypass the jitter floor until a heal has carried the watermark past the loss (`should_heal_a_regressed_loss_near_the_tip_before_absorbing_again`).

### F-077 · A reconciler verdict read before a migration could overwrite it · S3 · CONFIRMED (code) · fix built #2714

`venue_reconciler.rs` resolves a card's venue from chain (seconds of RPC), then `set_active_dex` commits it. A
migration landing between the read and the commit was overwritten by the stale verdict (wrong DEX label and
pricing venue until the next reconciler pass). The same shape exists for a PumpSwap fill that relabels a v1 card.
Found by the Greptile review of #2714. Fix: a per-card `migration_gen`, bumped by every migration and never
rewound on commit; venue verdicts carry the generation they read (`verdict_read_at_gen`) and the commit door keeps the
stored market when a migration has landed since, under the entry lock.

### F-078 · A cached dust refusal could mark a gap healed over a missing trade · S3 · CONFIRMED (code) · fix MERGED to dev #2740 + #2742

Integration of #2718 (the writer's store rule) with #2724 (the gap queue's chunk read-back), made in the #2724 dev sync:
the read-back skips keys the writer refused as dust (`store_rule::writer_refused_key`), since those never land. The
writer only ever ADDED keys to that cache. SOL/USD moves, so a heal retry of a row once refused can be ACCEPTED; if
that accepted copy is then lost before ClickHouse (a shed or failed flush), the stale refusal made its absence read as
"by design" and the range was marked healed with the trade missing. Found by Greptile on the synced #2724 (after
merge). First fix (#2740, merged by mistake at Greptile 0/5): the writer clears the key on accept, but only for
non-live lanes. Its review found two gaps: a key a healer refused can be ACCEPTED again on live or restart replay (the
read-back is lane-blind), and an accept left a stale FIFO entry whose eviction dropped a later re-refusal. Complete
fix #2742: `note_accepted` on every lane (keys a 64-bit hash, so no per-row allocation) and sequence-numbered FIFO
eviction.


### 4.7 Other sources (studied 2026-09-25)

Study file: `01-source-4.7-other-sources.md`. Code at `58625438f` unless stated.

### F-082 · X API dead for ≥30 days; the alert fires into GlitchTip only · S3 · CONFIRMED (was F-079, renumbered 2026-09-25)

**What.** Both X API callers (indexer `registry_x_stats` lane `indexer_x_stats`, st-api `x_poller` lane
`api_x_tracker`) get `HTTP 402 Payment Required` (X plan billing/credits exhausted). The shared breaker
(`st-common/src/x_breaker.rs:11-13, 35-36`) opens for 24h, re-probes once a day, gets 402 again, re-opens.

**Evidence.**
- `min_over_time(max(x_api_breaker_open{namespace="trenchers",lane="indexer_x_stats"})[30d:1h])` → **1** (open at
  every hourly sample for 30 days). Same 7-day minimum = 1 on every st-api and indexer pod that existed that week.
- Loki: `x-api breaker OPEN: X API returned 402 Payment Required` at 2026-09-23 12:27:48Z / 13:17:40Z and 2026-09-24
  12:27:45Z (indexer) / 12:27:48Z / 13:17:40Z (st-api), each one second after "cooldown elapsed; resuming calls".
- `ALERTS{alertname="XApiBreakerOpen"}` firing on 3 prod + 2 staging series at 2026-09-25 08:01Z.
- Routing at `58625438f` (`k8s/frankfurt/monitoring/monitoring-values.yaml:190-191, 326-327`): every alert goes to
  `glitchtip-bridge` (continue), then `tier = "app"` → receiver `null`. The rule is `tier: app`, so it reaches one
  deduplicated GlitchTip issue and no Slack channel or phone. (Live Alertmanager assumed to match the repo: INFERRED.)

**User effect (INFERRED from code).** On failure the sweep writes nothing (`registry_x_stats.rs:203-205`; write only on
success at `:240-243` → `registry/mod.rs:11111-11117`). Tokens first seen during the outage show no X followers; tokens
that had a count before it keep a ≥30-day-old number. The field carries no age, so a stale count looks current. Not
measurable from storage: card X stats are not in ClickHouse (`system.columns` `%twitter_follow%` → 0 rows).

**Class.** Observability that exists but reaches nobody: the gauge, the WARN and the alert all work.

**On `origin/dev` (`e92c03ec1`):** yes. `registry_x_stats.rs` and `x_breaker.rs` unchanged; alert unchanged
(`monitoring-alerts.yaml:1316-1319`, still `tier: app`). The cause is billing, not code.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** Re-observed 09:17Z: `x_api_breaker_open` = 1 on all 3 prod series (2 st-api, 1 indexer); routing unchanged at `200010ba4`.

**Prod check 2026-10-23 (`1fbc171217aa6ea28a11244f22b63db86a13ede7`, 13:57-14:05Z, batch 02 session 46c1c024):**
- Routing: SOLVED live. st#3257 (`4e4f0cb62`, TRE-6292) points `tier = "app"` at `slack-thread-bridge`; applied 2026-10-09 17:31Z (bridge start). Live Alertmanager v0.33.0 `config.original` matches `origin/dev`/`origin/main` `monitoring-values.yaml` route for route; `/api/v2/alerts` for `XApiBreakerOpen` prod instances → receivers `ops-webhook, glitchtip-bridge, slack-thread-bridge` (staging → `null` by design). Bridge log 10-17 09:24:52Z "XApiBreakerOpen: thread hit 500 replies". The 09-25 INFERRED `null` is retired. Rule unchanged (`monitoring-alerts.yaml:1763-1769`, `tier: app`, `severity: warning`); no PR needed.
- 402: still open. `max by (lane,pod) (x_api_breaker_open{namespace="trenchers"})` = 1 on st-api-c98d88c84-4v7jh, st-api-c98d88c84-kgfrv (`api_x_tracker`), st-indexerd-c4b764d49-8gqbb (`indexer_x_stats`); `min_over_time(max by (lane)(…)[7d:1h])` = `[30d:1h]` = `[60d:1h]` = 1 both lanes (retention floor 2026-10-05 12:00Z → 18 d of hourly samples, all 1). With the 09-25 and 10-03 readings: open continuously ≥ 58 d (since ≤ 08-26); first 402 storm 2026-07-30 (`x_breaker.rs` header). Loki last 3 prod `x-api breaker OPEN` lines 10-23 12:42:50Z / 12:42:36Z / 12:39:50Z, all 402; 30 lines in 7 d (one per pod start). No age field for `twitter_followers` anywhere (backend `st-bus/src/events.rs:722`, FE `token-list-row.tsx:2045-2102`); `handle_x_stats` (`registry/mod.rs:31236`) bumps only the card's generic `last_updated`.
- Verdict: NOT_DONE on the 402 (needs Anand: restore X billing, or retire the feature and hide stale counts); DONE on routing. Handed to Anand via TRE-5355. Found on the way: the alert repeats into one Slack thread (500 replies 10-09..10-17; `repeat_interval: 4h` + a fresh fire per new pod per deploy); Prometheus retention floor 2026-10-05 means `[30d:…]` subqueries cover less than they say.


## Phase 2: Decode (studied 2026-09-25)

Study file: `02-decode.md`. Code at `58625438f` unless stated; `origin/dev` = `7ed0a7c42`.

### F-083 · The decode-drift quarantine stopped landing at the 2026-09-21 deploy · S3 · CONFIRMED (effect), INFERRED (cause) (was F-080, renumbered 2026-09-25)

**What.** When a coverage-tracked venue's parser decodes nothing for a tx, the daemon logs a WARN every 60s and sends
one `UndecodableWindow` row per venue to `pulse.txs_undecodable` (`src/bin/st-indexerd.rs:12205-12275`). That row is
the forensic record (signatures, discriminators) and the input of the redrive that re-decodes a window after a parser
fix (`redrive_outcome`). Since the 2026-09-21 22:49:19Z deploy, no row has landed.

**Evidence.**
- `SELECT max(window_start), count() FROM pulse.txs_undecodable` → newest **2026-09-21 22:48:46**, 859 rows total;
  newest active part modified 22:51:50.
- `system.query_log` for `INSERT INTO%txs_undecodable%` over 4 days: last `QueryFinish` 2026-09-21 22:49:15. None since.
- The windows are still produced: 57 coverage WARNs in the last 30 min (`kubectl logs deploy/st-indexerd --since=30m`),
  and `st_indexer_coverage_unparsed_txs_total` rose 8,722 (pump.fun) + 3,632 (DBC) + 367 (LaunchLab) in 24h.
- No `txs_undecodable write/commit failed` and no quarantine-send WARN in 6h of logs: rows are not failing, they are
  not being sent to ClickHouse.

**Cause (INFERRED from code).** With `CH_SMALL_TABLE_BATCHING=1` (prod env) every small inserter is built with
`period = None` (`persistence/clickhouse.rs:12295-12300`), so a per-event `commit()` only sends at the row cap
(`CH_WRITER_BATCH_SIZE`, default 5,000, `:750`). The writer relies on `force_flush_small_tables!` (`:12381-12545`) to
flush sparse tables on a cadence. `undecodable_inserter` is the ONE small inserter missing from it (18 inserters, 17
flushed). Rows therefore sit buffered in memory. Not yet explained: ~2 windows/min over 3 days exceeds 5,000, so the
cap should have tripped once (the secret may set a larger batch size; UNKNOWN).

**Impact.** The quarantine and its redrive, the mechanism meant to recover trades after a parser fix, are inert. The
drift counters and WARNs still work.

**On `origin/dev` (`7ed0a7c42`): still present.** Dev drains it at shutdown (`clickhouse.rs:15493`, pinned by a test at
`:17715-17745`) but its `force_flush_small_tables!` still omits `undecodable_inserter` (it now flushes the new
`undecoded_programs_inserter`).

**Fix (2026-09-26, Anand opened it): [st#2768](https://github.com/TrenchersAI/solana-terminal/pull/2768)**, branch `fix/f083-undecodable-force-flush`. A hand-written `force_commit()` for `undecodable_inserter` inside `force_flush_small_tables!`, mirroring `programs_undecoded` (unregistered table, so not `force_others!`); updates the T33 series; a failed force commit abandons the inserter (counted in `stats.flush_errors`). Pinned by `txs_undecodable_is_force_flushed_without_stamping_the_registry`. Pass criteria after deploy: `st_indexer_undecodable_last_commit_timestamp_seconds` moves within a flush cadence of a coverage WARN, `st_indexer_undecodable_buffered_rows` ~0, `max(window_start)` in `pulse.txs_undecodable` advances. Not re-labelled FIXED until those prod numbers exist.

### F-081 · The decode-drift monitor excludes every DEX venue on a stale rationale · S3 · CONFIRMED

**What.** `src/coverage.rs:53-72` tracks 10 programs: pump.fun, LaunchLab, DBC, boop, sugar, moonit, heaven,
send ×2, trench. Its stated reason for excluding DEX venues (`:32-34`): "DAMM-v2, CPMM ... are priced from pool STATE,
not per-instruction decoded, so a 'touched but unparsed' signal there is meaningless." That is no longer true: DAMM v2
is decoded per instruction (`st-indexerd.rs:5165` `parse_damm_v2_tx`; 2,076,961 `damm_v2_buy/sell` rows stored in 24h).
PumpSwap (9,355,984 rows/24h, the largest stored venue), DLMM, DAMM v1 and Whirlpool are not mentioned at all. The
module's header (`:5-7`) still lists a 9-program subscription that omits them.

**Evidence.** `st_indexer_coverage_unparsed_txs_total` and `st_indexer_coverage_config_admin_txs_total` have exactly
10 venue series in prod (queried 2026-09-25). DLMM has delivered 14.15M tx/day and stored 0 since 2026-09-21 (F-018)
with no coverage signal of any kind.

**Class.** Observability that lies by omission: "no drift WARN" reads as "decoders fine" for the venues that carry
most of the volume.

**On `origin/dev` (`7ed0a7c42`): still present.** `coverage.rs` `TRACKED` still lists the same 10 programs.

### F-079 · The healer replays the live stream every 30s (watermark tracker refuses normal advances) · S2 · CONFIRMED (prod 2026-09-25) · fix open #2755

First prod deploy of fix-01 (2026-09-25 13:12Z). `st_indexer_watermark_absorb_refused_total{cursor="none"}` = 16 in the
first ~6 min: the 10s tracker (`gap_heal.rs` `absorb_live`) only adopts a live advance strictly below
`GAP_HEAL_MIN_GAP_SLOTS` (30), and 10s of chain is ~25-29 slots plus writer-flush jumps in the durable frontier, so about
half the ticks refuse; once one refuses, the gap only grows. The next sweep then queues `(row1, tip]` (~110 slots) as a
`fresh_gap` and the replay lane re-streams it: `gap queue: range healed ... source="fresh_gap" inserted=~3,300
preexisting=~5,500` every 30s. Before #2724 the open legacy cursor masked this (the plan even expected
`absorb_refused{cursor="open"}` ~1 per tick). Damage check: raw `pulse.trades` has no duplicate keys in the healed span,
and `candles_1s` trade counts equal raw counts minute by minute (ratio 1.000), so no rollup inflation; the healer's
"inserted" is mostly rows the writer then drops as duplicates of live's. Cost: a continuous second replay subscription,
writer and ClickHouse probe load, and a misleading T17 `gap_replay` figure. Fix: in queue mode absorb any advance the
live frontier (row 2) covers with no loss floor pending, or make the threshold scale with the tick.

### F-080 · A healed restart gap never confirms: the check counts store-rule refusals as missing · S3 · CONFIRMED (prod 2026-09-25) · fix open #2755

The restart gap `450362445..450362679` (235 slots) was healed 40s after live resumed (`targeted re-ingest drained ...
inserted=20250 preexisting=34`), but the confirmation wanted 20,284 rows and `pulse.trades` holds 13,951 for the range:
the rest are rows the writer's store rule refused (dust, side pool, live-quarantined). `restart gap: healed rows not
confirmed in ClickHouse; the row stays open` and the row is never retried, so `IndexerRestartGapUnhealed` fires 30 min
later over data that is present. Same class as F-078 (#2724's chunk read-back, fixed by skipping
`store_rule::writer_refused_key`); the restart-gap path needs the same exclusion.


### F-084 · The upgrade watcher is blind to the DEX venues, and its critical alert reaches no one · S2 · CONFIRMED

**What.** `program_watch.rs` (prod `3dfa8fa62`) subscribes to each watched program's PROGRAMDATA account (rewritten
on every upgrade, stamping `last_deployed_slot`), so an upgrade is detected the moment it lands, with no polling.
Two gaps make it ineffective:

1. **Coverage.** It watches the same 10 launchpads as the decode-coverage monitor (F-081): `st_indexer_program_deployed_slot`
   has exactly 10 venue series (boop, heaven, meteora_dbc, moonit, pump_fun, raydium_launchpad, send_dex,
   send_launchpad, sugar, trench). PumpSwap (the largest stored venue), DAMM v1/v2, DLMM, Whirlpool, CPMM, Raydium v4 and
   CLMM are not watched: their upgrades are invisible until data is already lost, and (F-081) not even then.
2. **Routing.** `StIndexerdVenueProgramUpgraded` is `severity: critical, tier: app` (`monitoring-alerts.yaml:692-696` at
   `3dfa8fa62`); `tier = "app"` routes to receiver `null` (same routing as F-082), so it reaches GlitchTip only.

**Evidence.** `increase(st_indexer_program_upgrades_total{namespace="trenchers"}[30d])` → `pump_fun` **1**, all others 0;
`st_indexer_program_deployed_slot{venue="pump_fun"}` = 449,734,335 (~2026-09-22). The watcher saw the upgrade; no Slack or
phone route carried it.

**On `origin/dev`:** to re-check when the fix plan starts. Plan: "Decoder-drift fix plan" section below (PROPOSED, not started).



### F-085 · Unknown-decimals rows and a hard-coded decimals fallback · S3 · CONFIRMED (data), user impact UNKNOWN beyond candles

Prod code `3dfa8fa62`. `DecimalsSource` (`writer.rs:465-487`): `mint_account` = the mint's own width from the tx's
token balances (ground truth); `program_invariant` (pump.fun 6); `venue_model` = "AN ASSUMPTION"; `unknown` = the
`token_decimals = 0` sentinel written by paths that do not know (heal, catch-up, backfills).

**Evidence.**
- Per decoder, last hour: LaunchLab `buy/sell_exact_in` 100% not `mint_account` (`venue_model` / `unknown`); PumpSwap 0.4-1.4% unknown.
- LaunchLab assumption checked against the chain: 30 random LaunchLab mints, public RPC `getTokenSupply` → **30/30 are 6**
  (matches the assumed 6); 7/7 mints with a `mint_account` row agree. The assumption holds in sample.
- `token_decimals = 0` rows: **2,149,025 of 125,202,966 (1.7%) in 7 days**; PumpSwap 1.77M, DAMM v2 231k, LaunchLab 60k,
  pump.fun curve 60k, DBC 25k. They land late (LaunchLab: p50 65 s after block vs 3 s for live rows): catch-up / heal lanes.
- Same mint, mixed widths: e.g. `zinc155BS4mSPk8GXQj4R5hkVDQXcW253pTYq5SGyfi` (a 9-decimal token) has 702 rows at 9 and
  54 at 0 (2 days).
- Fallback: candle MVs (migrations 0031/0101) use `if(token_decimals = 0, if(venue IN ('boop','daos_fun','printr','moonit','heaven'), 9, 6), token_decimals)`,
  keyed on the BRAND label (F-019); 0101's own comment says moon.it's width "is not proven". Checked against ground
  truth (2 days, mints with a `mint_account` row): PumpSwap 6 is right for all but 13 rows; **DAMM v2 6 is wrong for 263 of
  ~3,000 rows (246 are 9-decimal, 17 other)**.

**User impact.** Candles: NOT affected in the checked case (R-004): `candles_1m` for `zinc155…` 05:05-05:15 on 09-25 read
0.00261 SOL, consistent with its 9-decimal trade at 04:57 (0.00280), not the 1000x-low 0.0000026 a fallback-6 price would
give. Other consumers that read `token_decimals` directly (trade tape / API, `trade_rollup` token volume, wallet tracking)
are UNKNOWN until Phases 4/8.

**Class.** A guess that looks like data: a sentinel plus a brand-keyed constant table, with the real width available in
the same mint's other rows.

**LaunchLab update 2026-09-26 (whole chain).** Every LaunchLab pool on chain has `base_decimals = 6` (`getProgramAccounts`
+ `memcmp` byte 18 for widths 0-5, 7-18 → 0 pools; positive and negative controls pass). The program nevertheless lets the
creator choose the width (`MintParams.decimals`), and our decoder ignores it, so the `venue_model` 6 is correct today by
convention, not by construction.

### F-086 · LaunchLab non-SOL-quote trades store a derived SOL amount that cannot be audited · S4 · CONFIRMED (code + one chain case)

Prod code `3dfa8fa62`. `parsers/launchlab.rs` `classify_quote` (`:333`) and `pair_trades` (`:688-830`): WSOL quote →
parsed; USD stablecoin quote → SOL amount DERIVED through the SOL/USD oracle; any other quote → DERIVED through the
`QuotePriceBook` USD price ÷ SOL/USD; a quote with no book price → the trade goes to `trades_unpriced` (not stored as a
trade); a non-credible fee → replaced by the brand's modelled bps (a guess). The stored `TradeRecord` carries neither the
quote mint nor the raw quote amount.

**Evidence.** Pool `D39dYHz7…` (mint `Ekoc2LMk…`, brand stonkfun), quote `A7bdiYdS5GjqGFtxf17ppRHtDKPkkRqbKtR27dxvQXaS`
(8 decimals). One trade recomputed against the chain: stored `sol_amount_lamports` 1,073,368 vs 1,077,130 on the route's
own SOL leg (0.35% apart). Because the raw quote amount is dropped, this could only be checked from the chain, never from
our own data.

**Class.** A guess that looks like data: an oracle-dependent conversion stored in the same column as parsed amounts, with
no marker saying which it is. Small today (foreign-quote LaunchLab volume is a niche); grows with every non-SOL quote.

**Measurement.** TELEMETRY map: count trades per quote-conversion path (`wsol` / `stable` / `book` / `unpriced`), NOT built.

**Update 2026-09-26 11:0xZ (same day).** The above was read on prod code `3dfa8fa62`. Prod was promoted at 10:27Z
(#2778) and the indexer restarted 10:37:52Z on `d7ed6bd4b`, which writes the quote leg on every foreign-quote row
(`writer.rs` `QuoteLegRecord`; trust labels `writer.rs:807-831`). Measured on rows ingested after 10:38:30Z: stonkfun 110
of 127 rows carry a quote leg (the 17 without are WSOL-quoted), trust `corroborated` 75, `outside` 26, `deep_pool` 9;
LaunchLab-brand 5 rows, all WSOL. The pre-deploy rows (e.g. mint `Ekoc2LMkoXPLPHhhkqUdg5WTgHQuTgThamgT2dnM9mRK`, quote
`A7bdiYdS…`) stay without a leg. **Auditability: FIXED for new rows.** Residual: `outside` = the book had no trusted tier
for that quote at that moment (`Some(Thin) | None`), so ~24% of foreign-quote rows carry a SOL amount from an untrusted
price; now visible per row and countable with `countIf(quote_trust = 'outside')`.

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** Residual re-measured (24h): `quote_trust='outside'` = stonkfun 15,335 of 301,147 legged rows (5.1%), raydium_launchpad 1,117 of 80,941 (1.4%), bonk 620 of 5,837 (10.6%).

### F-087 · Mayhem-mode pump.fun tokens show half their market cap · S3 · CONFIRMED (chain + prod data)

Prod code `3dfa8fa62`. Market cap = price × SOL/USD × `mc_supply_denominator` (`registry/mod.rs:22483`): the resolved
`dex_real_supply` if present, else the curve model's constant, 1B for pump.fun. `registry_supply.rs:6-18` keeps on-curve
pump.fun OFF the supply enricher on purpose because pump.fun "always mints exactly 1B". **That is no longer true:** a
Mayhem-mode token mints 2B (the extra 1B goes to pump.fun's mayhem agent, which burns what it has not sold after 24h).

**Evidence (2026-09-26).**
- Mayhem share, last 24h (`pulse.trades.is_mayhem`): **12,062 of 69,335 pump.fun mints (17%)**, 994k of 13.9M trades (7%).
- Their cards (`token_card FINAL`): 5,967 + 223 resolved at exactly 2B; **5,220 unresolved** (`supply_resolved = 0`,
  so the MC uses the 1B fallback); ~460 resolved at other values (post-burn).
- Chain: 3 of the newest unresolved mayhem mints (`FeYoMy93…`, `CFqAPXGR…`, `BqWEWCU9…`) → `getTokenSupply` = **2,000,000,000**
  each. Their shown MC is therefore 2x low.
- Weight of the unresolved group: **5,220 mints, 292k trades, 35,158 SOL volume per day** (median 20 trades per mint). The
  resolved group is busier (6,659 mints, 701k trades, median 45), so the resolution seems to follow activity; what resolves
  them (reconciler backstop vs visibility) is UNKNOWN.
- This also explains the earlier "69% of resolved pump.fun cards are not 1B, median 2B": resolved pump.fun cards are
  mostly mayhem tokens.
- After the burn the resolved 2B goes stale (e.g. `3s59i25w…` card 2B, chain 1.029B; `8ubud9QY…` card 2B, chain 1.005B),
  but almost no one trades then: last 6h, 34 such cards older than 30h with 51 trades. Minor next to the first-24h gap.

**User impact.** Every surface that reads the card's market cap: pulse cards, token page, MC filters/sorts. Bot MC
filters read the same field: UNKNOWN until Phase 5/6 confirms the exact field bots read.

**Class.** A hard-coded invariant ("pump.fun = 1B") that the venue changed; the code comment still states it as fact.
The decoder already reads `is_mayhem` per trade, so the correct denominator (2B while mayhem) is known at decode time.

**Measurement.** Measurable now with the query in `02-decode.md` §4.4. Proposed gauge in TELEMETRY map, NOT built.

### F-096 · LaunchLab-family graduates go dark on their CPMM pool (was F-090, renumbered 2026-09-28) · S2 · CONFIRMED (chain + code + prod data)

Prod code `d7ed6bd4b` (promoted 2026-09-26 10:37Z).

**What happens.** A LaunchLab token (brands stonkfun, bonk, raydium_launchpad) that fills its curve migrates with
`MigrateToCpswap`, which creates a Raydium CPMM pool through `InitializeWithPermission`. Three facts combine:
1. The LaunchLab migrate event has no pool (`parsers/launchlab.rs:210` `LlMigrate { mint, target_dex }`), and the handler
   passes `pool: None` (`st-indexerd.rs` launchlab migrate arm, ~7353).
2. CPMM is not on the live firehose (`laser.rs:940-945`); CPMM trades arrive only for pools in the CPMM watch set, whose
   only writer is the CPMM-NATIVE adoption arm (`CpmmNativePoller::track`, `st-indexerd.rs:21350`, one call site ~13011),
   i.e. tokens BORN on CPMM, found via the create-pool fee receiver.
3. No code in the repo handles `InitializeWithPermission` (grep: 0 hits), so the migration's pool init is not adopted
   either.

**Evidence (prod, 2026-09-26).**
- `pulse.graduations` 7d: 1,330 LaunchLab-family graduations; `pulse.pools` has a CPMM pool for only 74 of them; 596 have
  no pool of any kind.
- Graduations 4d→1d ago, DEX trades stored at/after graduation: **LaunchLab 13 of 567 (2.3%), 158 trades** vs pump.fun v2
  3,070/3,070 (100%), DBC 9,862/10,461 (94.3%), pump.fun v1 116/199 (58.3%, pre-#2714).
- 5 random LaunchLab graduates: last stored trade = graduation second, nothing after.
- Chain (public RPC `getSignaturesForAddress` on the mint): `4fDYyuYc…` 2,380 successful txs after graduation,
  `B8RKZ65q…` 3,009, `DJrY9mfD…` >4,738 (page cap); sampled txs invoke Raydium CPMM. Graduation txs `58Crc33V…`,
  `2uBTD1fD…`: programs LaunchLab → Raydium CPMM, instructions `MigrateToCpswap`, `InitializeWithPermission`,
  `LockCpLiquidity`.

**User impact.** The graduated LaunchLab tokens (the successful ones, ~190/day) freeze at their graduation price: no
price, chart, tape, holders or bot signals after the moment they become most tradable. stonkfun is the 4th-busiest
venue by trades.

**Class.** Coverage never built for a migration target (the handoff's "tokens go stale after graduation", which holds
for this family only).

**Measurement.** Check (SQL) now: graduations joined to post-graduation DEX trades by venue (query in `02-decode.md` §5).
Proposed metric in TELEMETRY map.

### F-091 · Graduation rows carry a guessed destination and lose the brand · S4 · CONFIRMED

- pump.fun `v1` rows: `target_dex = "raydium"` from the version (`grad.version.wire_target_dex()`, `st-indexerd.rs`
  ~6516). 7d: **518 of 518** such mints have a PumpSwap pool (`pulse.pools`), 0 a Raydium one. 74/day (handoff: ~49/day).
  #2714 (F-066) works around the label downstream (exempts the canonical PumpSwap pool while the reconciler has not
  confirmed "raydium"); the stored row stays wrong for any reader of `pulse.graduations`.
- pump.fun `v2` → `pumpswap`: 7,292 of 7,292 correct. The handoff's "~27/day v2 wrong" is not reproduced.
- LaunchLab arm hard-codes `venue = "raydium_launchpad"` (~7359): of 1,330 rows, 1,289 are stonkfun cards and 20 bonk.
  Its `target_dex = raydium_cpmm` is right (chain-checked, `MigrateToCpswap`).
- DBC → `meteora_damm_v2`: 23,653 of 24,027 mints have a DAMM v2 pool; 342 no pool, 4 DLMM only. The extra PumpSwap pools
  seen on 13,471 DBC graduates are real (pool owner = PumpSwap program, 2 checked), not a mislabel.

### F-099 · Log-only trade decoding loses events past a log truncation · S3 · CONFIRMED (code + counter), loss count UNKNOWN

Prod code `ce0df48df` (2026-09-27).

**Mechanism (code).** The node that records a transaction caps its log output (agave `LOG_MESSAGES_BYTES_LIMIT`,
10,000 bytes by default) and appends `Log truncated`; lines past the cap are dropped
(`parsers/log_attribution.rs:60-80` documents the rule). pump.fun and PumpSwap TRADES are decoded only from
`Program data:` log lines (`parser/src/pump_fun/events.rs:120` `extract_trade_event_from_log`;
`parsers/pump_swap.rs` "the Buy/Sell TRADE extractor keeps the log channel"). Both programs ALSO emit each event
through an `emit_cpi!` self-CPI inner instruction, which is not subject to the log cap; the trade paths never read
it (only the fee-collect parsers do, `pump_fun_collect.rs`, `pump_swap.rs:1202`). The parser's own comment:
"events after that point are simply absent" (`parser/src/ingest.rs:230`).

**Frequency (prod counter, 24h to 2026-09-28 ~09:30Z).** `st_indexer_log_truncated_total` (transactions whose log
was cut while the venue's frame was open or before it ran): **pump_fun 33,168 · pumpswap 34,834 · launchlab 753**,
boop 0. Context: ~14M pump.fun-labelled trades/day, so at most ~0.5% of transactions, concentrated in large
multi-leg (bot/router) transactions.

**Not reproducible from public RPC.** 9,797 transactions from 8 recent blocks via `api.mainnet-beta.solana.com`:
0 truncated logs (614 involve pump.fun/PumpSwap). Those nodes record full logs; the truncation is a property of the
node our stream reads from, so it cannot be checked outside our source.

**MEASURED 2026-09-30 (T46 live in prod since 2026-09-29 17:58Z, 12h window to ~07:00Z).**
`st_indexer_log_truncated_events_total`: pump_fun `cpi` 75,622 vs `log` 45,225 → **30,396 trades lost**;
pumpswap `cpi` 49,699 vs `log` 45,032 → **4,667 lost**. `st_indexer_log_truncated_lossy_txs_total`: pump_fun 9,644,
pumpswap 4,188 transactions lost at least one trade. ≈ **70k trades/day**, ~0.4% of pump.fun-labelled volume but
concentrated in large multi-buy (bundle / bot) transactions, which are exactly the ones cohort and sniper
analytics care about. Severity raised S3 → S2. Fix direction: read trades from the `emit_cpi!` inner-instruction
channel (already trusted for fee claims), at least as a fallback on truncated transactions.

**Was unknown before T46.** How many TRADES are lost: a truncated transaction may have logged its trade before the cut.
The counter bounds it at ~68k transactions/day. Measurement T46 (per truncated transaction: trade events in the `emit_cpi!` inner instructions vs events decoded
from the log) built in PR st#2849 (2026-09-28).

**Class.** A single-channel decoder where a second, complete channel exists in the same transaction.

**Side facts from this check (not findings).** Mainnet now carries v1 transactions (72 of 947 in block 451273388,
8%); every RPC call site already asks for them (`st_common::tx_version::MAX_SUPPORTED_TRANSACTION_VERSION = 1`
since 2026-09-15, compile-time floor), so nothing is lost there.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** Re-observed (15h to 09:18Z, T46): pump_fun cpi 75,572 vs log 44,991 (30,581 lost); pumpswap cpi 313,433 vs log 179,588 (133,845 lost), PumpSwap loss ~29x the 09-30 reading.

**Prod check 2026-10-23 (`1fbc17121`, verdict FIXED on the live lane, batch 01 session 9c49bbbb):** fixed by st#3155 "recover log-truncated pump.fun and PumpSwap trades from their emit_cpi copies" (merged 2026-10-08 22:35Z; CH program issue 2 X9), active from cutover slot 454906857 (~2026-10-09 15:20Z; `st_indexer_truncation_recovery_from_slot` = 454906857). Live arm `st-indexerd.rs:12446-12470` runs `CpiRecovery` (`crates/st-indexer-parsers/src/parsers/cpi_recovery.rs:526,609,639,215`) right after the T46 tally: on a succeeded transaction past the cutover whose log was cut (or a payload refused), the log events are content-aligned to the venue's `emit_cpi!` copies and the CPI list, numbered by execution position, is what every downstream consumer and the writer see; gap heal, chain catch-up and trade backfill apply the same rule. Prod 24 h to 2026-10-23 13:59Z: T46 pump_fun cpi 123,229 / log 75,140 (48,089 lost by the log channel), pumpswap cpi 145,155 / log 125,140 (20,015 lost); `st_indexer_truncated_trades_recovered_total{lane="live"}` pump_fun 48,089, pumpswap 20,015; `st_indexer_truncated_recovery_mismatch_total` 0 on every venue x lane; per day for 12 days (10-11..10-23) lost − recovered within ±7. **T46 semantics:** `log`/`cpi`/`lossy_txs` are tallied BEFORE recovery (`log_attribution.rs:421`), so `lossy_txs` (24,530 pf + 16,633 ps / 24 h) measures the log channel and never reads ~0; zero loss is proven by `recovered{lane="live"} = cpi − log` with `mismatch = 0`. **Residual (by decision, not a defect):** history before the cutover is not backfilled: the `TRUNCATION_REFILL` lane wrote ~1.23 M pf + 7.14 M ps events for 10-03..10-09 (10-12..10-16) and was switched OFF permanently by Anand 2026-10-16 (no Helius spend; prod env `TRUNCATION_REFILL=0`); 09-18..10-09 stays `tracked_with_gaps`. LaunchLab (125 trades/day lost in 24 h) is counted, not recovered; not this finding. No CH source-channel column exists, so no table-side cross-check. TRE-5372 assigned to Anand (Done is Anand's call).

### Decoder-drift fix plan (F-081, F-084, F-082 routing) · PROPOSED 2026-09-26 · NOT STARTED (Anand: "we will come later")

Goal: know when a venue program changes, ideally before it lands, and know continuously whether our parser still
decodes it correctly. Built on what exists: `program_watch.rs` (programdata-account upgrade edge, IDL writes, authority
changes) and the T25 decode funnel, both of which cover too little or alert no one today.

| Layer | What | Why | Size |
|---|---|---|---|
| 0 · Route alerts | Upgrade / IDL-write / authority / coverage alerts get a delivering route (infra Slack or a decoder channel; the critical upgrade alert pages) instead of `tier: app` → `null` | Every layer below is useless while its alerts reach no one (F-082, F-084) | ~1 day |
| 1 · Know it changed (at landing) | Extend `program_watch` from 10 launchpads to every decoded program: PumpSwap, DAMM v1/v2, DLMM, Whirlpool, CPMM, Raydium v4, CLMM | One account subscription per program; the loader stamps `last_deployed_slot` on every upgrade | days |
| 2 · Know it is coming (before landing) | (a) watch upgrade BUFFER accounts written by each program's upgrade authority (new bytecode is uploaded before the upgrade tx); (b) watch Squads proposals where the authority is a multisig; (c) poll venue SDK/IDL releases daily; (d) auto-diff an on-chain IDL write against a stored snapshot; (e) devnet deployments only where a venue actually deploys there first (not reliable in general; per-venue check needed) | Minutes to days of warning | needs per-venue research (authorities, Squads, devnet) |
| 3 · Know the parser still works (continuous) | T25 `parsed / delivered` ratio alert per venue vs its own baseline; extend "invoked but decoded nothing" (F-081) to all venues, plus failed `Program data:` event parses for log-decoded venues; per-program instruction-discriminator census (a never-seen discriminator = new code path) | Catches silent decode loss even with no upgrade alert | T25 merged; rest days |
| 4 · Prove numbers are right | Hourly balance-delta oracle: sample N trades per venue, check parsed SOL/token amounts against the trader's pre/post balance deltas (venue-independent); golden real-tx fixtures per venue in CI | Catches the "decodes but reads wrong offsets" failure that looks fine | days |
| 5 · Response | On upgrade alert, auto-replay the program's last N txs through the parser (decode + balance-match rate before vs after the upgrade slot); undecodable windows already quarantined (F-083 fix); fix parser, redrive, add the new tx as a fixture | Turns an alert into a measured decision | days |

Order: 0 → 1 → 3 → 4 (balance oracle) → 2 → 5. Plan file to be written as `fix-02-decoder-drift.md` when Anand starts it.

### F-088 · Residual fresh-gap replay: the sweep compares the raw tip with a durable-only row 1 · S3 · CONFIRMED (prod 2026-09-26)

After #2755 (F-079) the 10s tracker refuses nothing (`st_indexer_watermark_absorb_refused_total` 0), but it adopts
`effective_live` = the live tip CLAMPED to the persist frontier, while the sweep's fresh-gap arm measures `heal_tip -
last_slot` against the RAW tip. The difference is up to one tick (~27 slots) plus the writer's flush lag, so about one
sweep in four still crosses `GAP_HEAL_MIN_GAP_SLOTS` (30) and queues ~43 slots as `fresh_gap` (prod 10:38-10:45Z: 3 in
~13 sweeps, gaps 42-44), replayed from Helius. ~3% of the stream instead of ~100%, harmless to data, but it also keeps the
replay lane busy (F-089). Fix: in queue mode the fresh-gap arm measures against the same durable frontier and adopts it
itself when absorbing is allowed; a fresh gap is queued only when adoption is blocked (a hole pending / not durable).

### F-089 · The walk lane never runs while replay work exists; 617k slots queued, 0 healed in 21h · S3 · CONFIRMED (prod 2026-09-26)

`queue_plan_and_heal` heals ONE chunk per sweep and `GapQueue::pick` takes the eligible item with the highest slot. Under
F-079/F-088 there was a new replay-lane item nearly every sweep, so the walk lane (older ranges: the 81 historic holes
from the backfill scan, 28,406 slots, and the 587,789-slot legacy-cursor remainder) got no turn: `results_total{lane="walk"}`
0 over 21h, `gap_heal` RPC 0.03/s, rows untouched since 09-25 13:12Z. Even unstarved, one 40-slot walk chunk
(`GAP_HEAL_BLOCK_BUDGET`) per 30s sweep needs ~5.4 days for 617k slots. Fix: give each lane its own chunk per sweep
(a walk chunk every sweep regardless of replay work), and size the walk budget for the backlog; the legacy remainder is
mostly-present partial-slot repair, so its cost is ~1 `getBlock` per slot.

### F-090 · Old-partition walk chunks never confirm (barrier vs the old-partition lane) · S3 · CONFIRMED (prod 2026-09-26)

After #2779 the queue walk lane runs every sweep, but on the backfill-scan holes (all older than
`OLD_PARTITION_MIN_AGE_DAYS` = 2) 33 chunks failed and 2 healed in 17 min (pod `st-indexerd-84db8bd9d9-sl82w`,
11:48-12:04Z), every failure `writer barrier for N rows not confirmed durable`. The writer routes rows for partitions
>= 2 days old to the old-partition lane, which flushes only at 25k rows or 300s (`OLD_FLUSH_MIN_ROWS`,
`OLD_FLUSH_MAX_AGE`) to avoid tiny parts; `WriterEvent::TradeFlush` answers `ready=false` while any named row is still
pending there, and `writer_durable` asks once, so the chunk fails and backs off. The retries do not converge: the same
ranges are retried every ~3-4 min and each retry re-sends ~200 rows the committed-key probe still reports missing
(e.g. 449378123..449378186 on the 09-22 partition: 197/198 rows at 11:48, 11:55, 12:04), although the old lane DID
write parts into that partition (12:00:16). Verified no damage: that range holds 1,369 rows = 1,369 distinct
`(slot, signature, event_index)` keys. Cost: ~2 `getBlock`/s re-fetching the same blocks, and the 81 historic holes
stay open. **Cause (established):** the barrier design. Any walk chunk with one storable old-partition row is ALWAYS pending
right after its send (the old lane holds it until 25k rows / 300s), so it fails; the retry re-fetches every block and
its committed-key probe cannot see the rows still buffered from the previous attempt, so it re-sends them and is pending
again. It heals only by luck. The flushes did land (`system.part_log` NewPart for 20260922 since 11:46: 7, 443, 177, 5
rows) and the re-sent copies were collapsed at seal (`st_indexer_heal_rows_already_in_table_total{filter="old_partition"}`
~3 in 25 min), so nothing doubled. The ~200 rows that reappear every attempt are DUST: `pulse.trades_unpriced` holds
195/194 `reason='dust'` rows written at the 11:55/12:04 attempts (818 quarantine rows for 624 distinct keys); the walk
probe reads only `pulse.trades`, so each re-walk re-quarantines the dust (they never block the barrier: refused keys
never enter the old lane). Not a key mismatch: count = uniqExact(key) = 1,369. **Fix #2782:** a pending walk chunk is
PARKED (`HealState.parked`, `GapQueue::note_parked`, up to 64) instead of failed; every sweep re-asks the same keys
read-only (barrier, then read-back) and heals it once durable, fails it after 2h15m, nothing re-fetched; no forced
flush, so no extra old-partition parts. Open: the walk still re-quarantines live-quarantined dust (the replay lane
filters `quarantined_trade_keys`; the walk does not).

---
### F-176 · Non-PumpSwap live trades are stamped with the previous slot's block time (candles one second early) · S2 · CONFIRMED

**Report (2026-10-03):** the same 1 s candle shows at 09:53:52 on Trenchers and 09:53:53 on Axiom for PRESSURE
(`8WRuTwhnn2VjWD4ZzL5qsxwDMif2f6gcS5BAHdrHorbj`, stonkfun).

**Data.** 25 PRESSURE trade slots (`slot % 97 = 0`, 00:54-01:14Z) checked with public RPC `getBlockTime`: 21 equal, **4 one second
early** (452,780,383 / 452,780,868 / 452,781,644 / 452,781,838), 0 late. In each of those 4 slots `pulse.trades` holds TWO
`block_time` values: the `pumpswap_buy/sell` rows carry the chain's second, every other venue's rows (pump.fun `buy/sell`,
`damm_v2_*`, `dbc_*`, `cpmm_*`, `orca_*`, `dlmm_*`, stonkfun `buy_exact_in`) carry the second before. Sample of 2,991 slots in
452,800,000-452,860,000 with both lanes present: non-PumpSwap rows earlier than PumpSwap rows in **797 (26.6%)**, equal in 2,193,
later in 1; the difference is never more than 1 s. Slots with a single lane cannot show the split, so 26.6% is a floor; with ~2.5
slots per second the true rate is ~40% of slots.

**Mechanism** (`origin/dev` 3bdeb575c; prod image `200010ba48`). The tx arm computes `block_time_dt` once per transaction from
`ts_cache.resolve_with_provenance(slot)` (`bin/st-indexerd.rs:10602`). Yellowstone delivers a slot's transactions before that slot's
BlockMeta, so at that moment the cache's nearest anchor is slot-1 (or slot-2) and `SlotTimeCache::resolve_unix_with_provenance`
adds `(slot_delta * 400) / 1000 = 0` (`slot_time.rs`): the row is stamped with the PREVIOUS slot's block time. Whenever the chain's
second ticks between slot-1 and slot, the row is one second early. Every venue except PumpSwap writes this value
(`parser/pumpfun.rs:66/98/142` `block_time: ctx.block_time`; ~20 `block_time: block_time_dt` sites in st-indexerd.rs).
PumpSwap is immune: `apply_routed_pumpswap_fill` writes `DateTime::from_timestamp(ev.timestamp, 0)` (`st-indexerd.rs:3368`), the
Clock timestamp the program put in its own event.

**Effect.** `candles_1s_mv` keys bars by `toStartOfSecond(block_time)`, and the live bar uses the same value, so a 1 s bar opens one
second before the chain for ~40% of slots (1 m bars only when the slip crosses a minute). `ingest_time - block_time` reads ~0.4 s
too high on average. A slot straddling midnight can split across two day partitions (one lane each).

**Fix.** (1) pump.fun: `PumpFunTradeEvent.timestamp` (`parsers/pump_fun_event.rs:144`) is already decoded and unused; use it like
PumpSwap does. (2) Venues without an event clock (Meteora, Raydium, Orca, LaunchLab, stonkfun, ...): stamp from BlockMeta(slot)
when it arrives, the way the live `pulse.transfers` arm already does (`transfers_live::PendingRows`, "a slot's rows with THIS
exact block time, never an interpolated one"); the writer's per-slot batching makes a ~400 ms hold cheap. Verify after: the
two-lane split above goes to 0, and a 25-slot RPC spot check is 25/25.

**Live re-check (2026-10-03 07:50Z, rows ingested ≤ 2 min earlier).** The 8 most recent slots in `pulse.trades` whose PumpSwap and
other-venue rows disagree (452,871,039 … 452,871,066), checked against public RPC `getBlockTime`: **8/8 PumpSwap = chain, 8/8 other
venues exactly 1 s early** (`buy`/`sell`, `damm_v2_*`, `dbc_*`, `cpmm_*`, `clmm_sell`, `orca_sell`, `raydium_sell`, `buy_exact_in`).
The live chart tick carries the same value (`terminal/room_feed.rs:151,163` `ts: rec.block_time.timestamp()`).

**Ticket:** [TRE-5771](https://linear.app/trenchersai/issue/TRE-5771) · Engineering · High · Bug · **assigned to Anand** (2026-10-03).
Branch name from Linear: `anand/tre-5771-indexer-stamps-every-non-pumpswap-trade-with-the-previous`.

**Fix built (2026-10-03): [st#3037](https://github.com/TrenchersAI/solana-terminal/pull/3037)** on branch
`anand/tre-5771-block-time-from-blockmeta` → dev; not merged, not deployed. **Redesigned the same day (Anand: no added latency, not
even a ms):** the first revision held non-pump rows ~400 ms for BlockMeta; that hold is removed. A slot's block time IS the Clock
sysvar's `unix_timestamp` in its bank (what `getBlockTime` serves and what PumpSwap / pump.fun events carry), and the Clock account
is written when the bank is created, before the slot's transactions. Stream A now subscribes to the Clock account
(`laser::SLOT_CLOCK_FILTER_NAME`, ~2.5 frames/s, ~900 Helius credits/day), the router records each frame into a per-slot store
(`trade_block_time`) before queuing it to a lane (window `2 x ST_INGEST_QUEUE_CAP + 512` slots, so a resume replay cannot outrun
it), and pump event clocks and BlockMeta feed the same store. The tx arm takes the slot's exact time from the store first; the
trade choke point (`settle`) re-checks an estimated row before any consumer reads it; only a slot no source reached keeps the
estimate, counted. pump.fun curve rows use the event's own timestamp. Telemetry T53. **Premise to verify after deploy:** the Clock
frame precedes the slot's trades (`source="estimate"` ≈ 0) and equals the block time
(`st_indexer_slot_clock_checks_total{verdict="mismatch"}` = 0). Then the two-lane query above over 30 min reads `other_early = 0`
and a 25-slot RPC spot check is 25/25. Status stays CONFIRMED until those prod numbers are in.

## Phase 3: State (studied 2026-09-28)

Code at prod `ce0df48df` (pod `st-indexerd-6d565b8b79-7m87k`, started 2026-09-27 16:48:49Z); `origin/dev` = `b9c8a31d5`.
Paths under `crates/st-indexer/src/`.

### F-100 · Indexer runs at ~90% of its memory limit with the card count pinned at its cap · S3 (was S2) · CONFIRMED, cause UNKNOWN

**What.** The card store is held at `CARD_STORE_MAX` = 600,000 (`registry/mod.rs:4706`; `st_indexer_card_count` 600,010-600,037
every hour of the pod's life; the boot hydrate lands at the cap). Memory still climbs steadily:

| Query (prod, 2026-09-28 ~13:09Z) | Result |
|---|---|
| `container_memory_working_set_bytes{namespace="trenchers",container="st-indexerd"}` every 4h | 8.41 (17:09, boot) → 14.91 → 15.45 → 15.96 → 17.11 → **17.27 GB** |
| `deriv(container_memory_working_set_bytes{...}[12h]) * 3600` | **+0.182 GB/h** |
| `st_indexer_memory_current_bytes` (cgroup `memory.current`) | 18.45 GB |
| pod `resources.limits.memory` | **20Gi** (21.47 GB); request 13824Mi |
| `st_indexer_card_evictions_total` | budget 54,418 · cold 71 · **emergency 41** |

**Correction 2026-09-29 (same pod, 46.5h, 0 restarts).** The 09-28 line here said "~23h to the limit", from a straight-line
extrapolation of +0.18 GB/h. It did not hold. `container_memory_working_set_bytes` every 2h from 09-28 09:20Z: 17.11 → 17.29 (13:20)
→ 17.59 → 17.88 → 18.10 (23:20) → 18.16 → 18.18 → 18.12 → 18.20 → 18.28 → 18.24 → 18.25 → **18.27 GB (09-29 15:20Z)**: about
+0.08 GB/h for 10h, then flat for 16h. `st_indexer_memory_current_bytes` 19.43 GB = **0.905 of 20 GiB**, inside the P1-4 **mid**
tier (`memory_budget.rs:57-59`: 0.75 / 0.85 / 0.92; mid = cold TTL 3600s → 900s) and 1.5 points under **hard** (TTL 300s).
`st_indexer_card_evictions_total`: budget 54,418 → 126,489, cold 71 → 71, **emergency 41 → 306**. So memory is being held by the
cgroup-edge backstop, the path the code documents as "the budget failed to keep the store off the cgroup edge"
(`registry/mod.rs:4815-4819`), not by the card budget. The 20 GiB limit is lower than the 26 GiB the 2026-09-23 memory note
assumed (fix-01 2a lowered it). What stays open: what grows 8.4 → 18 GB while the card count is flat, and whether a busier day
pushes the ratio past 0.92 (TTL 300s, off-page cards evicted after 5 min idle) or to an OOM. Deploys reset it.

**Why the cause is UNKNOWN.** The card count cannot be it (flat). Candidates read in code, none measured:
- **Window trackers** (`windows: DashMap<String, WindowTracker>`, `registry/mod.rs:4152`). A tracker leaves only with its card
  (`drop_cards_and_queue_hdel`, `:23272-23281`) or as an idle ORPHAN (`evict_window_trackers_at`, `:8079-8119`, filter
  `!by_mint.contains_key`). Each holds up to 24h of `Pt`s in a `VecDeque` that is popped (`window_ring.rs:215` `advance_to`,
  `record_priced`) but **never `shrink_to_fit`**, so a card keeps the capacity of its busiest 24h for its whole life. About 381k
  cards sit on a column and are never evicted (`03-state.md` §1).
- **Six maps with no removal path** in `registry/mod.rs`: `bc_pda_cache` (insert `:7022`, one entry per mint the holder path
  touches), `pumpswap_pools` (45,097 routed pools after 20h, per the ingest-health log), `pumpswap_pool_orientation`,
  `canonical_ps_pool_cache`, `proven_pumpswap_pools`, `closed_mints`. Each is small per entry (~100 B), so tens of MB per
  day, not 4 GB. Unlikely to be the main cause.
- The 2026-09-23 jemalloc profile on ft-1 (memory note, not re-verified) put 38% of retained growth in `windows`.

**From outside:** nothing. No alert covers memory growth below the limit. An OOM would be a crash restart: the handover
path is skipped, so this is the crash path (F-012 / fix-01 Step 5) with its ingest hole.

**dev (`b9c8a31d5`):** present. Same cap (`registry/mod.rs:5023`), same orphan-only tracker filter (`:8436`), no `shrink_to`
in `window_ring.rs`.

**Measurement:** T47.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T47 reading (pod …xnq7j, 15.6h): window_tracker_points 20.88M vs capacity 42.73M (2.05x), windows 116,068, bc_pda_cache 653,287; memory_current 17.18 GB; emergency evictions 4. Tracker capacity is now its own finding (F-230): ~20% of the growth; the rest still unattributed.


### F-122 · Re-adopted cards come back with market history at zero; big histories are never rebuilt · S3 · CONFIRMED

**Mechanism (code, `ce0df48df`).** The budget evictor drops ~2,700 cards/h (F-100 section). When an evicted pump.fun graduate trades
again on PumpSwap, the adoption arm builds a fresh card from that one fill (`registry/mod.rs:~14586-14705`: `created_at` and
`migrated_at` = the fill, `tx_count: 0`, `total_volume_sol: 0.0`, `ath_market_cap_usd: None`) and files it in the migrated
column. It then (a) sends a `Readoption` durable image through the sticky merge, which restores IDENTITY from `pulse.token_card`
(`restore_from_durable_image`, `:13955`: name, birth, creator, launchpad, graduation instant), and (b) asks for a cohort backfill
and a trade backfill (`:14735-14748`). `pulse.token_card` holds identity, not market data (`token_card.rs` module doc: "no per-trade
trigger"), so nothing restores counters, volume or ATH. The trade backfill is an RPC walk bounded by `TRADE_BACKFILL_TX_BUDGET=60`
and `TRADE_BACKFILL_MAX_INFLIGHT=1` (live deploy env).

**Prod (2026-09-29, pod `…7m87k`).**
- Rate: `sum by (lane,decision,prior) (st_indexer_prior_existence_total{namespace="trenchers"})` → `pumpswap/readopted` evicted 4,513 +
  durable 3,789 = **8,302 in 46.5h** (~4,300/day).
- Sample: 149 `adopted pump.fun graduate from live PumpSwap fill` log lines with `prior="evicted"` in 4h; 13 taken from 12:55-13:56Z,
  each card read at ~15:25Z from the indexer (`GET /pulse/token/{mint}` via `kubectl port-forward svc/st-indexerd`), compared with
  `SELECT mint, count(), sum(sol_amount_lamports)/1e9 FROM pulse.trades WHERE mint IN (...) GROUP BY mint`:

| Outcome | n | Example (card vs ClickHouse) |
|---|---|---|
| Evicted again within ~2.5h (each came back for one fill) | 7 | `4mxp…pump` (11,820 trades), `Go5F…pump` (17,546), `VrjW…pump` (12,864) |
| Still resident, `tx_count = 1` | 5 | `CXwc…pump` 1 / 0.005 SOL vs **78,050 / 67,964 SOL**; `FJxX…HwN7` 1 / 0.29 vs 19,742 / 13,149; `7m8r…pump` 1 / 0.003 vs 10,015 / 18,408; `8FMc…pump` 1 / 0.10 vs 11,410 / 8,361; `Gfs8…pump` 1 / 0.16 vs 27 / 3.3 |
| Repaired | 1 | `DToz…pump` 153 vs 152 (small history) |

- A fresh one, `HF8KWCEc…Aapump` (re-adopted 15:20:41Z): at +2.5 min and +4 min the card read `tx_count 1`, `total_volume_sol 0.00096`,
  `ath_market_cap_usd 2,327.5 = market_cap_usd`, against 10,440 trades / 4,288 SOL in `pulse.trades`. Its dates were already
  corrected (`created_at` 08-27 07:10:03, `migrated_at` 08-27 07:28:10). `creator`/`image_url` empty on the card AND in
  `pulse.token_card` (an upstream gap, not a failed restore).

**From outside.** A once-large graduate shows a handful of trades, near-zero volume and an ATH equal to its current market cap. Nothing
flags it: the card is internally consistent. It only shows against ClickHouse.

**Also:** the churn itself. 7 of 13 re-adopted cards were evicted again within ~2.5h; each round trip costs a durable image write,
backfill requests and a `Migrated` pulse event, and hands `evict_over_budget` the same mint again.

**dev (`b9c8a31d5`).** Present. #2858 (`fix/adopted-token-true-age`) corrects the adopted card's AGE; the adoption constructors
still open at `tx_count: 0` (5 sites in dev `registry/mod.rs`) and no restore of counters/ATH was found in `ce0df48df..origin/dev`.

**Open:** why the ClickHouse history rebuild (T30: done 102,261 · deadline 3,375 · failed 6,428 since boot) did not repair these five
in 2.5h: never requested for a re-adoption, or requested and timed out (F-071). Measurement: T49.

**Prod check 2026-10-03 (`200010ba4`, verdict PARTIAL):** T49 first reading (09:17Z, pod …xnq7j, ~15.6h): `readopted_card_outcome` pumpswap repaired_1h 474 · still_thin_1h 1,718 · evicted_before_1h 380 · live_only_1h 68; `history_rebuild` not_requested 2,162 · requested 615 · done 602 · deadline 3 · failed 10. Answers the Open question: most re-adoptions never request a rebuild.

### F-123 · Card holder count vs durable holder book: 39% differ by more than 10% · S3 · CONFIRMED (disagreement), truth UNKNOWN

`holder_reconciler.rs:812-826` compares each VISIBLE card's `tier2.holder_count` (the live ledger, from `post_token_balances`) with the
trusted durable book's `owners` for the same mint (`pulse.holder_book`, gPA snapshot every `DEFAULT_SNAPSHOT_SECS` 1800 s,
`holder_book.rs:46`). Prod, 46.5h: `sum by (bucket) (st_indexer_holder_durable_count_divergence_total{namespace="trenchers"})` →
agree 3,467 · within_10pct 59,504 · **diverged 39,749 (38.7%)**. A card with `live = 0` counts as diverged. The comment calls it "the
COMPARE half of compare-and-heal ... the evidence a later hydration PR needs". Today nothing heals, alerts or names the mints, so which
number users should believe is UNKNOWN (to be checked against the chain for one mint in `03-state.md` §8).


### F-124 · Seven registry maps are never evicted (six at ce0df48df, plus `cpmm_graduation_pools` from 0bd5c35d0) · S4 · CONFIRMED (code)

At `ce0df48df`, a grep of every mutation of each field in `registry/mod.rs` finds inserts and no `remove` / `retain` / `clear` for:
`bc_pda_cache` (insert `:7022`, one entry per mint the holder path touches), `pumpswap_pools` (`:10179`, `:14717`),
`pumpswap_pool_orientation`, `canonical_ps_pool_cache` (its doc `:4304`: "never evicted"), `proven_pumpswap_pools` (`:4309`: "never
evicted"), `closed_mints` (permanent tombstones by design). Every other per-mint side map leaves with its card
(`drop_cards_and_queue_hdel`, `:23187`). Live: `pumpswap_pools` in the `ingest health` line = 45,097 (09-28 13:08Z, pod age 20h)
→ 55,647 (09-29 15:23Z, 46.5h), ~+400/h. At ~100 B an entry this is tens of MB per day: a cost and a hygiene gap, not the cause of
F-100. Bounded in practice only by pod restarts. **dev (`b9c8a31d5`):** unchanged (the one `closed_mints` "remove" match is a doc
comment, dev `:12469`). Measurement: T47 (`st_indexer_registry_side_map_entries{map}`).

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T47 reading (pod …xnq7j, 15.6h): bc_pda_cache 653,287, pumpswap_pools 41,572, orientation 38,800, canonical 16,325, proven 14,340, closed_mints 2.

### F-125 · The in-RAM state has almost no size telemetry · S3 · CONFIRMED

`count by (__name__) ({namespace="trenchers", __name__=~"st_indexer_(registry|card|cards|window|holder|pumpswap_pool|durable|...).*"})`
(2026-09-28) shows size gauges only for `st_indexer_card_count`, `st_indexer_card_store_max`, `st_indexer_durable_known_mints` and
`st_indexer_cards_migrated`. The column sizes (`new`, `final_stretch`, `migrated`) and `pumpswap_pools` / `holders_tracked` appear only in
the 5s `INFO ingest health` log line; `windows` (the leading F-100 suspect), `signals`, the holder ledger internals, `paired_by_quote`,
`uncarded_fill_slots`, `birth_pools`, `evicted_markets` and the F-124 maps have nothing. Consequences: F-100 cannot be attributed;
the margin between the never-evictable paged set and `CARD_STORE_MAX` (381k → 397k of 600k in 26h, with `final_stretch` 12,092 →
28,775) cannot be alerted on. Measurement: T47, IN PR #2903.


### F-126 · Multi-writer card fields resolve by last commit wins with no check · S3 · CONFIRMED (code), frequency UNKNOWN

**Mechanism.** Every card writer clones `Arc<TokenState>`, mutates the clone and commits the whole card (`commit_card_inner`,
`registry/mod.rs:11827`). The door's own doc (`:11484-11527`) names the loss class and protects only some groups from a stale
clone: max-merge (counters, volume, global fees, ATH), additive (`counted`), revision-keyed (metadata, quote/paired, anchor trio,
pool fee, windows, KOL, bundler, dev-clear), one-way (creator, declared supply, decimals, graduation proof), the three-way market
merge (`merge_market`, `:5410`), and fences (pool fee off-market, insider %, ATH reset). Full table: `03-state.md` §2.1.

**Unprotected, last commit wins:**
- **Price group**: `price_sol`, `price_usd`, `market_cap_usd`, the four reserves, `liquidity_sol/usd`, `bonding_curve_pct`,
  `dex_real_supply`, `price_observed`, OnCurve/FinalStretch `phase`. Kept from the stored card ONLY when the incoming clone has no
  trade anchor, i.e. a CREATE rebuild (`keep_price_group`, `:11921-11924`, applied `:12258-12290`). An anchored stale clone gets
  its anchor corrected (`keep_anchor`, `:11893`, `:12184`) but its older price lands beside it.
- `tier2.holder_count` / `top10`, `lp_burned`, `mint_revoked`, `freeze_revoked`, `dex_paid*`, `total_fees_sol`,
  `total_volume_usd`, `tradeable_liquidity_sol`, `twitter_*`, `history_complete`, `seen_create`.

**Writers of the price group that clone outside the entry guard and commit later:** live trade apply; `recompute_all_cards`
(`:17686`: every SOL/USD move, all 600k cards, `get → clone → recompute_price_group → commit_card`, and a `PulseEvent::Trade` for
visible cards); `flush_window_vols` (`:8518`); `handle_metadata` (`:19771`); `set_dex_real_supply` (`:20329`). A trade on the same
mint between one of these `get`s and its commit is overwritten in the price group until the next trade.

**Why the frequency is UNKNOWN.** The window is microseconds per card, so it is likely rare, but nothing counts a door commit
where the stored anchor was ahead and the price group was not kept (T50). Nothing compares the card's price with its last stored
trade either.

**From outside.** A price, market cap or bonding % that steps back to an older value, with a later "last trade" time; on a
visible card also a `Trade` frame carrying it. For a token that trades again it corrects within one trade; for an idle one it stays.

**dev (`b9c8a31d5`).** Door unchanged in shape. #2888 (`feat/card-price-main-pool`, 9324145af and follow-ups) changes how the card
price is chosen (from the candle's main pool); whether the stale-clone path survives it must be re-read against dev.

**Prod check 2026-10-03 (`200010ba4`, verdict NOT_DONE):** T50 reading (pod …xnq7j, 15.6h): commit_stale_price writer=other 53,843, trade 35, metadata 3, reconciler 1, others 0; frequency no longer UNKNOWN; next: identify the "other" writer.

### F-127 · Card counters, volume and ATH are never compared with ClickHouse · S3 · CONFIRMED

The card's `tx_count` / `buy_count` / `sell_count` / `total_volume_sol` / `ath_market_cap_usd` are folded live and restored from the
Redis snapshot on boot; `pulse.trades` holds every stored fill. The only path that brings the two together is
`set_cumulative_counters` (`registry/mod.rs:11155`): RAISE-ONLY ("applied only when the rebuilt `tx` strictly exceeds the live
`tx_count`"), with one production caller (`trade_backfill.rs:4731`), so it runs only for mints the trade-backfill lane was asked to
rebuild, and it returns a bool that no metric records. A grep for a counter / divergence metric around it (`raised`,
`counter_rebuild`, `record_counter_rebuild`) in `st-indexer` and `st-common` finds none. Consequences: a card that is LOW (F-122,
re-adoption) is fixed only if a backfill is requested and succeeds; a card that is HIGH (F-039, registry double-apply) is never
lowered by this path; and the size of either gap is invisible. ATH has no ClickHouse check at all.


### F-132 · An evicted token is served with no market data · S3 · CONFIRMED (7 mints)

In the F-122 sample, 7 of 13 re-adopted mints had been evicted again by ~15:25Z on 2026-09-29. `GET /pulse/token/{mint}` for each
(via `kubectl port-forward svc/st-indexerd`) returned `tx_count`, `ath_market_cap_usd` and `history_complete` as null: the cold card
built from `pulse.token_card`, which holds identity only (`token_card.rs` module doc: no per-trade trigger). `pulse.trades` holds
259-17,546 trades for these mints (e.g. `Go5F…pump` 17,546, `VrjW…pump` 12,864, `4mxp…pump` 11,820).

### F-139 · Half of DBC graduates trade on PumpSwap; the graduation row says DAMM v2 · S3 · CONFIRMED (2026-09-29, prod `0bd5c35d0`)

**Prod moved** during this sub-topic: `st-indexerd-57467d445b-twgkd`, image `0bd5c35d0`, started 2026-09-29 17:58:40Z (266 commits after
`ce0df48df`; contains #2830, #2831, #2845, #2858, #2888). Lines below are at `0bd5c35d0`.

F-139 query (3h window):
```sql
WITH g AS (SELECT mint, venue FROM pulse.graduations FINAL WHERE block_time >= now() - INTERVAL 3 HOUR AND target_dex = 'meteora_damm_v2'),
     p AS (SELECT mint, groupUniqArray(venue) venues FROM pulse.pools WHERE mint IN (SELECT mint FROM g) GROUP BY mint),
     t AS (SELECT mint, countIf(ix_name LIKE 'pumpswap%') ps_rows, countIf(ix_name NOT LIKE 'pumpswap%' AND pool != '') other_pool_rows
           FROM pulse.trades WHERE block_time >= now() - INTERVAL 3 HOUR AND mint IN (SELECT mint FROM g) GROUP BY mint)
SELECT g.venue, has(p.venues,'pumpswap') has_ps_pool, count() grads, sum(t.ps_rows), sum(t.other_pool_rows)
FROM g LEFT JOIN p USING mint LEFT JOIN t USING mint GROUP BY 1,2
-- meteora_dbc/0: 207 grads, 0 / 155,574 · meteora_dbc/1: 193 grads, 250,846 / 1,120 · bags/1: 3 · jupiter_studio/1: 3, /0: 1
```
The venue reconciler's rule (`venue_reconciler.rs` module doc): the program owning the largest of the top-3 token accounts is the venue.
Served `/pulse/migrated?limit=200` at ~19:15Z: `meteora_dbc → meteora_damm_v2` 56, `meteora_dbc → pumpswap` 49 (so the RAM card is
often already corrected). Whether the PumpSwap pool of these DBC graduates is a DBC-factory seeded pool (WSOL base) or a later
market move is not established.



### F-145 · Final Stretch index ghosts: 31,025 entries for 126 cards · S3 · CONFIRMED (prod), mechanism INFERRED (code)

**Evidence (prod).** `final_stretch=` in the 5s `INFO ingest health` line (Loki), old pod `st-indexerd-6d565b8b79-7m87k` (boot
2026-09-27 16:48Z), sampled at :50 every 6h: 696 (09-27 17:50) → 5,109 → 8,267 → 10,855 → 13,954 → 19,414 → 22,843 → 25,759 →
29,088 (09-29 15:50) → **31,025 (09-29 18:00:00, last line before the handover)**. New pod `st-indexerd-57467d445b-twgkd` (image
`0bd5c35d0`, boot 17:58:40Z) after hydrating the same cards: **126** (18:05:41), 150 (18:08), 193 (18:12), 244 (18:18), ~1,900
(19:20), ~2,000 (19:40), i.e. growing again at a similar rate. `restore` (`registry/mod.rs:25330-25385` at `0bd5c35d0`) files a
card into this index iff its phase is FinalStretch and it is < 7 days old, the same rule as live filing, so the rebuild counts the
cards that belong there. The ~30,900 difference is entries whose card is not (or no longer) FinalStretch.

**Mechanism (code, `0bd5c35d0`; identical on dev `7ecaf8cca`).** `IdxByPct = BTreeMap<(OrderedFloat<f64>, String), String>`
(`:4302`). A move removes `(old %, mint)` where old % is read from the CARD (`handle_trade` `:10499-10503`; `handle_migration`
`:11110`). `note_dust_trade` (`:10109-10114`) updates `bonding_curve_pct` on a FinalStretch card (unless it crosses 75) and commits
without touching the index. Then the next counted trade removes `(new %, mint)`, misses, and inserts another key; a graduation removes
`(new %, mint)` and leaves the old key under a now-Migrated card. Nothing rebuilds or checks the index while the pod lives; the
7-day age-out (`evict_stale_from_pages`, `:22369`) removes an entry only by the card's `created_at`. (Other writers that move the %
without a re-key, e.g. `recompute_price_group` `:27139`, would do the same; dust is the frequent one.)

**Consequences.** (1) Every ghost's mint counts as paged in `collect_coldest_offpage`, so its card can never be budget- or
cold-evicted (inflates the unevictable set, 03-state §11 A-1). (2) `page_final_stretch` (holder reconciler's visible FinalStretch
column, `holder_reconciler.rs:615`) reads the index with no phase filter. (3) The only size signal (`final_stretch=` in the log)
reports ~250x the real column. User-visible impact on the served "About to Migrate" page: none found (it dedups and ranks all
non-migrated cards).

**Answers** 03-state open unknown U-1 (final_stretch 12k → 29k).


### F-147 · Counter rebuild gives up on some mints; counters stay stale · S3 · CONFIRMED, cause UNKNOWN

Loki, pod `st-indexerd-57467d445b-twgkd` (prod `0bd5c35d0`), 2026-09-29 17:58Z → 20:36Z:
`{namespace="trenchers", pod="st-indexerd-57467d445b-twgkd"} |= "counter rebuild persistently failing"` → 15 lines, 15 distinct mints
(e.g. `9t5L6Y7z…pump`, `HKCXqFux…pump`, `CbcyNo7m…pKoU`, `5UUH9RTD…hgH2`), each `fails=3 next_retry_secs=1200`. The line's own text:
"counters stay stale until a chunked rebuild or a higher CH_QUERY_MEM_BYTES lets it fit".
Sizes from `SELECT mint, sum(trades), min(day) FROM pulse.mint_daily WHERE mint IN (...) GROUP BY mint`: `CbcyNo7m…` 534,259
(from 09-25), `5UUH9RTD…` 289,687 (from 2025-07-22), `9t5L6Y7z…` 13,171 (from 07-19), **`HKCXqFux…` 6,370 (from 09-29)**. So the
failure is not explained by history size alone; the cause is not established here (a full-history read of one mint on the
slot-ordered `pulse.trades` also timed out at 30 s from the ops MCP, consistent with F-071, not proven to be the cause).
Effect: these cards keep live-only counters; together with F-122 (re-adoption starts at zero) and F-127 (raise-only, silent), a
large or active token can show far fewer trades than it has, with no signal. Settles 03-state U-4 in part.


### F-148 · Prod Redis 97.7% full, registry mirror 73% of it, cannot shrink when full · S2 · CONFIRMED

Read-only commands on `redis-0` (`kubectl exec redis-0 -c redis -- redis-cli ...`), 2026-09-29 ~20:55Z:
`CONFIG GET maxmemory-policy` → `noeviction`; `INFO memory` → `used_memory:2048153184`, `maxmemory:2097152000`, peak 1.96G,
fragmentation 1.06; `TYPE/HLEN/MEMORY USAGE ... SAMPLES 50/TTL registry:snapshot` → hash, 600,039, 951,746,042 B, -1;
`registry:ledger` → 599,890, 482,733,748 B; `HGETALL registry:meta` → `last_snapshot_slot 451755067`, `last_snapshot_at 1790715270`;
`INFO errorstats` → `OOM` 62, `EXECABORT` 519, `LOADING` 3,054 (Redis restarted 47h earlier); `DBSIZE` 367,096.
Trend `redis_memory_used_bytes / redis_memory_max_bytes {namespace="trenchers"}` at 12h steps: 0.80 (09-22 → 09-25 08:55),
0.87 (09-25 20:55, a step at that day's deploy), 0.87, 0.90, 0.90, 0.92, 0.93, 0.94, 0.95, **0.977** (09-29 20:55).
Code: the snapshot holds one gzipped `TokenStateSnapshot` per card for ALL 600k cards (`persistence/snapshot.rs` module doc),
not only paged or warm ones; when the last flush failed, `evicted_drain_gate` returns `SkipWarn`/`SkipQuiet` and the evicted-mint
HDEL drain does not run (`:1257-1263`, used at `:1520`), deliberately (it will not delete the durable copy while writes fail).
In a `noeviction` Redis at its limit, the HDELs are what would free space, so the state is self-sustaining; the current pod
(`…rrbsn`, 15 min old) shows 0 flush failures, the previous one 9 (`states`). Pod spec (`kubectl get pod redis-0`): container limit `memory: 3584Mi`, request 2Gi; args `--appendonly no --save 900 1 --maxmemory 2000mb --maxmemory-policy noeviction`. So Redis refuses writes at 2000 MB whatever the container allows; the remaining ~1.5 GiB is where a BGSAVE fork's copy-on-write lands (worst case ~2x the dataset). Consequence when it fills: every write to this
Redis fails, including the leader lock, the handover record (fix-01), the fence and pub/sub (the handoff recorded that a full
Redis refuses SUBSCRIBE on staging). The staging instance hit this and crash-looped (parallel session memory note, 2026-09-29).


### F-151 · The restart replay skips every trade with an empty `creator` (all venues but the pump.fun curve) · S2 · CONFIRMED

**Code** (prod `955303912`; same on dev `697ffd30b`, `bin/st-indexerd.rs:294-301`):
```rust
fn replay_gap_trade(registry: &TokenRegistry, t: &TradeRecord) -> bool {
    let (Ok(mint), Ok(trader), Ok(creator)) = (
        Mint::from_base58(&t.mint), Owner::from_base58(&t.trader), Owner::from_base58(&t.creator),
    ) else { return false; };
```
`replay_durable_window` counts a `false` as `skipped` with the comment "Unparseable address bytes should never happen (we wrote them
base58 ourselves) - skip". Phase 2 (`02-decode.md` §2) established that `creator` is filled only by the pump.fun curve decoder and
is `''` for every other decoder; `Owner::from_base58("")` fails. `replay_durable_window` is the body of both the boot replay
(snapshot slot → head) and the standby tail / takeover replay (`replay_durable_tail`), so the whole window between the Redis snapshot
slot and the handover slot is affected on every deploy, and on a crash-resume boot.

**Prod, boot of `st-indexerd-76d995cf98-rrbsn` (2026-09-29):**
`20:42:23 registry snapshot hydrated ... restored=600124 ... elapsed_ms=16159`, `20:42:50 ledger ... books_restored=599934`,
`20:43:15 restart gap replay ... after_slot=451752295 head=451752560 gap_slots=265`,
`ClickHouse restart-backfill replayed missed trades ... total=19958 applied=3617 already_applied=0 already_on_card=2662 skipped=13679`.
ClickHouse, same range: `SELECT count(), countIf(creator = ''), countIf(trader = '') FROM pulse.trades WHERE slot > 451752295 AND
slot <= 451752560` → 19,958 / **15,756** / 0; by path: PumpSwap 8,543 (all empty), pump.fun curve 4,202 (0 empty), DAMM 3,117, DBC
1,239, LaunchLab 981, CPMM 564, Orca 275, other 1,037 (all empty). Every skipped row is an empty-`creator` row (13,679 ≤ 15,756;
the rest were taken by the earlier `already_on_card` check).

**Effect.** The cards of every non-pump.fun-curve token miss the trades between the snapshot slot and the handover slot (on this
deploy 451,752,295 → 451,752,813, ~518 slots, ~3.5 min): counters, volume, windows, and price/reserves until the token's next trade.
The counter rebuild is raise-only and per requested mint (F-127), and gives up on some (F-147), so the loss is not reliably repaired.

**From outside.** Nothing flags it: the log line reports it as `skipped`, the card is internally consistent, and `pulse.trades`
holds every row, so the store and the cards silently disagree after each deploy.


### F-153 · Shared event_index bands drop real trades; T9's "duplicates" are these collisions · S2 · CONFIRMED

**Prod, pod `st-indexerd-6c7c7f4898-vvljl` (image `0450a8009`, up 2026-09-29 23:13Z), 6.65h:**
`sum by (scope,kept_lane,dropped_lane) (st_indexer_trade_duplicate_lane_pairs_total{namespace="trenchers"})` → only
`within_batch live>live` = 244. Samples (`ClickHouse: duplicate trade key sample`, ≤ 1/min, 05:14-05:42Z): every one is a PumpSwap
or LaunchLab fill (`pumpswap_buy`, `pumpswap_sell`, `sell_exact_in`).
**Three checked end to end** (ClickHouse for the stored row, public RPC `getTransaction` for the chain):

| Signature | Chain (programs invoked) | Stored in `pulse.trades` | Dropped by the writer |
|---|---|---|---|
| `2vAGH3NqiNpY…` slot 451,873,386 | PumpSwap `BuyExactQuoteIn` + LaunchLab `BuyExactIn` | `buy_exact_in` @0 | the PumpSwap buy (T9 sample `ix=pumpswap_buy`) |
| `5iZyXJsSKxbC…` slot 451,872,376 | PumpSwap `Sell` + LaunchLab `BuyExactIn` | `buy_exact_in` @0 | the PumpSwap sell |
| `3qef2d6HKh3G…` slot 451,870,605 | LaunchLab `SellExactIn` + DLMM `Swap2` + pump.fun `BuyExactQuoteInV2` | `buy` @0, `dlmm_sell` @18000 | the LaunchLab sell |

**Mechanism** (`venue.rs` at `0450a8009`, :262-335): `EVENT_INDEX_BANDS` puts pump.fun at 0 and PumpSwap "at `events.len() + i`
right after them"; LaunchLab and DAMM v1 USED to write pump.fun's 0 and CPMM's 14,000 (`LEGACY_EVENT_INDEX_BANDS`). The code's own
comment: "a multi-hop route with a leg on each ... gave two different real trades ONE key, and one of them was lost ... measured on
prod 2026-09-23 at about 13k legs a day". The fix (own bands `launchlab` 26,000 and `damm_v1` 28,000) applies only from
`event_index_band_cutover_slot`, pinned in `pulse.ingest_pins` at **452,000,000** (2026-09-29 18:00:27Z); live slot ~451,874,000 at
the time of writing, so ~14h away. Per hour over 30h, every LaunchLab row is still band 0, 0 in the new band.

**What is lost.** The registry applied both fills (they are different trades), so cards are right; `pulse.trades` (and every MV,
candle, PnL and history read built on it) is missing one leg per collision. A heal replay rebuilds the same key, so it cannot bring
the lost leg back. Rows before the cutover stay lost. Re-measure after slot 452,000,000: T9 `live>live` should fall to ~0.

**Consequences for other entries.** R-001 (retracted 2026-09-24: "venues sharing a band collide") was wrong: they do. F-040's
"~1,000 duplicate keys/hour of unknown origin" is, at least in the checked samples, this collision. F-154: T9's reading of
`live>live` as "the registry applied the fill twice" is wrong for these.

### F-230 · Window trackers keep memory they no longer use, and it grows for the life of the pod · S4 · CONFIRMED (code + prod T47)

**Filed 2026-10-03** from the prod re-verification of retired F-128 (W.json); **supersedes retired F-128's observation** (F-128 was removed by
R-006 on 2026-09-30 and its ID stays retired). Answers `03-state.md` §10 U-7.

**Code (`200010ba4`).** `WindowTracker.dq` (`window_ring.rs:128-130`) is popped (`:199`, `:232`) but never shrunk, so each tracker keeps the
capacity of its busiest 24h for as long as its card lives (32 B per point, `:304`).

**Production.** Pod `st-indexerd-7b946786cb-xnq7j` (image `200010ba4`, up 2026-10-02 17:42:46Z), 2026-10-02 21:25Z → 10-03 09:25Z:
`st_indexer_window_tracker_points` flat at ~20.9M (20,866,105 at 09:25Z) while `st_indexer_window_tracker_capacity_points` rose 29.8M → 42.9M
(42,875,840 at 09:25Z, +13.1M points × 32 B ≈ +420 MB in 12h) and `st_indexer_memory_current_bytes` rose 15.12 → 17.19 GB (+2.07 GB).
capacity/points starts at ~1.44 (normal `VecDeque` growth slack) on every pod and climbs: `vvljl` 1.43 → 1.82 in 12h, `rjwxs` 1.45 → 1.97 in 12h,
`dvhm9` 1.44 → 2.04 in 15h, `xnq7j` 1.44 → 2.05 in 15h (4 pods since 09-29). The excess over 1.44 is ~12.8M points ≈ **410 MB at 15.7h**.

**Effect.** Explains ~20% of F-100's memory growth over the same period, not all of it (the rest is still unattributed).

**Fix direction (not built).** `shrink_to` when `len < capacity/4` on the pop path (or on the 60 s T47 walk); success = capacity/points stays near
1.44 for a pod's life. **Measurement:** T47.

## Phase 4: Storage (studied 2026-09-30)

Code at prod `0450a8009` (all backend pods, read 2026-09-30); `origin/dev` = `9da79ce2d`. Phase document: `04-storage.md`.

### F-156 · Create, graduation and 7-day-backfill rows are dropped silently on a full writer channel · S3 · INFERRED (code)

**Code (`0450a8009`).** 28 producer sites send to the ClickHouse writer with `let _ = tx.try_send(WriterEvent::...)` and discard
the result: 22 in `bin/st-indexerd.rs` (the live pump.fun create at `:10399` and migrate at `:10514`, plus the other venues'
create/graduate handlers `:11365` ... `:18496`) and 5 in `seven_day_backfill.rs` (`:2322` Create, `:2405`/`:3637` Graduate, `:2497`/`:3074`
Trade). The writer channel is bounded (`channel_capacity: 100_000`, `persistence/clickhouse.rs:162`). A live TRADE send is checked and
counted (`bin/st-indexerd.rs:256`, T25 `writer_send_failed`); these are not, and there is no gauge of the writer channel's depth
(`count by (__name__) ({namespace="trenchers", __name__=~"st_indexer_.*(channel|queue_depth|writer_queue|backlog).*"})` has only
ingest, repair, backfill and image queues). The module doc says the opposite: "every drop is counted + WARN-logged, loss is never
silent" (`persistence/clickhouse.rs:16-26`).

**Production.** Not observed: on pod `st-indexerd-6c7c7f4898-vvljl` (up 2026-09-29 23:13Z) the same channel took 5,942,014 live trade
sends with 0 `writer_send_failed` (`sum by (stage) (st_indexer_decode_funnel_total{namespace="trenchers"})`, 2026-09-30 ~07:05Z).
`BACKFILL_7D=1` (`BACKFILL_7D_PROGRAMS=trench`) is set on the prod deployment, so the backfill sites are live code.

**Prod check 2026-10-03 (`9708c2e71`, 852 commits after `0450a8009`).** PARTIAL. The seven-day backfill now sends through
`queue_writer_event` (`seven_day_backfill.rs:4409`), which counts a refused send (#3030, `80f6ea02e`, not ours). The live sites are
unchanged: 23 `let _ = tx.try_send(WriterEvent::Create|Graduate(..))` in `bin/st-indexerd.rs` (`:11123` pump.fun create, `:11238`
migrate, ... `:19459`), and the module doc still says "loss is never silent" (`persistence/clickhouse.rs:26`). Not observed: pod
`st-indexerd-7dd66499b7-cw9c7` `writer_send_failed` 0 of 1,032,472 sent. T52 not built.

**Effect if it happens.** A token's `pulse.creates` row or `pulse.graduations` row is missing with nothing recorded; the persist
frontier is not regressed, so no healer is told. Present on dev `9da79ce2d` (`seven_day_backfill.rs:2555`, `:3147`).


### F-159 … F-166 · filed by the independent ClickHouse review (2026-09-30)

Full evidence for each (SQL, windows, `file:line` at `99a7270df`) is in `architect/evidence/clickhouse-2026-09-30-independent/` and the review
`architect/clickhouse-production-architecture-independent-review-2026-09-30.md` (§7 for F-159/F-166, §19-20 for F-160/F-164/F-165, §11 for F-161,
§8/§21 for F-162/F-163). Summary lines are in the table above; the review's §24 records which of these change the design of record
(Confirmed-slot gating at ingest for F-160, sequence-based durable tokens for F-163, retiring the gate as the default read path for F-164,
versioned formulas + partition-swap repair for F-165, retiring the Blob cache with the single local tier for F-161, preStop drain + insert
timeouts for F-162).

### F-229 · Historic holes closed by the backfill-scan walk are missing ~90-95% of their PumpSwap fills · S2 · CONFIRMED (prod data), cause UNKNOWN

**Filed 2026-10-03** by the prod re-verification sweep (verdicts on F-043 and F-058 against prod `200010ba4`; `clickhouse-client --readonly 1`
on `clickhouse-0`, ~09:17-09:25Z).

**Production.** The 09-22 deploy hole 449378063..449378317 (F-043) is marked `resolved` via `backfill_scan` (healed 2026-09-26 10:46-13:45 by
the walk lane) and now holds 5,537 rows in 255/255 slots: 21.7 rows/slot vs 44.3 (253 slots before) and 52.6 (257 slots after). By `ix_name`:
`pumpswap_buy`+`pumpswap_sell` **762** in the hole vs **8,093** before / **8,367** after; pump.fun buy+sell 1,939 vs 1,735 / 2,513 (complete).
Of 43 PumpSwap mints with ≥20 fills both before and after, **36 have zero rows in the hole** (e.g. `25Ui4SuQYFVPqXiozAQuvfCTxJQ4MLi93PtpZpXmTY3C`
743 before / 0 / 564 after). Same shape in the 09-09 outage hole 445616991..445622650 (`backfill_scan`): PumpSwap 3.7 fills/slot vs 82.4 before /
61.4 after; pump.fun bonding 10.6 vs 15.1 / 15.8. Not seen where the gap was healed within minutes: 09-25 restart gap 450362445..450362679
PumpSwap 33.9/slot vs 23.2 / 26.1; 09-29 crash gap 451715857..451716008 31.9 vs 45 / 22.6.

**Query.**
```sql
SELECT multiIf(slot <= 449378062, 'before', slot >= 449378318, 'after', 'hole') AS w, ix_name, count()
FROM pulse.trades
WHERE block_time >= '2026-09-22 12:15:00' AND block_time < '2026-09-22 12:35:00'
  AND slot BETWEEN 449377806 AND 449378574
GROUP BY w, ix_name
```

**Effect.** The 112 `backfill_scan` ranges (28,406 slots) in `pulse.ingest_breaks` read `resolved` while most of their PumpSwap trades are still
absent (~7,300 trades in the 09-22 hole alone), so candles, stats and trader history built on `pulse.trades` stay short for those windows and
nothing records it.

**Cause: not established.** The walk runs days after the slot; the store rule's side-pool check uses the current registry
(`mint_for_pool` / `migration_target_dex`, `store_rule.rs:395` at `200010ba4`), but whether that or decoding drops these fills is UNKNOWN.
Affects F-043 and F-058 (both PARTIAL in the 2026-10-03 re-verification).

## Prod re-verification 2026-10-03 (every finding vs prod `200010ba4`)

**Method.** Read-only, 2026-10-03 ~09:15-09:30Z. Prod ran `200010ba4` for st-indexerd, st-api, st-ws-server and st-botd. Each finding was checked three ways: the code at the prod commit, the live flags/manifests, and live metrics (Prometheus) or ClickHouse (`clickhouse-client --readonly 1` on `clickhouse-0`). **DONE needs all three**: the fix in the prod code, switched on, and a production reading showing the defect gone. FIXED_UNPROVEN = in prod and on, but the guarded case has not happened or cannot be observed. PARTIAL = part fixed, part still open. CANCEL = the agent thinks the finding should be closed without a fix (recorded only; Anand chose not to cancel anything in Linear). NOT_A_DEFECT applies to the retired F-128..F-138 items only. Per-finding verdicts are also appended to each Summary row ("prod check 2026-10-03"); readings are in the finding sections and in TELEMETRY.md "Results 2026-10-03 prod re-verification sweep". After this check 39 Linear issues were closed as Done with evidence (every DONE below, plus F-129). New from this check: F-229, F-230, OQ-S29, OQ-S30. Retired IDs F-128..F-138 (except F-132) were removed by R-006 and are never re-used. Totals (136 findings): DONE 39, PARTIAL 24, FIXED_UNPROVEN 13, NOT_DONE 53, CANCEL 3, NOT_A_DEFECT 4.

| Finding | Verdict | Confidence | One-line evidence |
|---|---|---|---|
| F-001 | NOT_DONE | high | Still open. Prod still subscribes at Processed commitment and the hourly T7 audit keeps finding stored trades in slots the chain skipped (hundreds per day). · 2026-10-23: FIXED by the confirmation gate (TRE-6086); T7 0/day for 7 days |
| F-002 | NOT_DONE | high | Still open. Phantom trades are still stored (F-001) and nothing between ingest and users, bots, candles or PnL checks commitment. |
| F-003 | NOT_DONE | medium | Still open. The cause (phantom trades reaching the bot signal stream) is unchanged, so paper bots can still open on a trade that never happened. |
| F-004 | NOT_DONE | medium | Still open. Paper exits can still react to phantom trades since phantoms still reach bots; not re-measured. |
| F-005 | PARTIAL → DONE for frame-driven legs (2026-10-23) | high | Re-checked 2026-10-23: every bot decision made on a market frame records its trigger (signal buys 588/588, all frame-path sells). The remaining blanks are decisions with no frame: manual buys and closes, write-offs, timer exits, and the 2 s heartbeat re-arm of stop/tier rules (2.1 % of live sells; product decision OQ-S34). Chain check: no live trade was triggered in a skipped slot (1,197/1,259 slots checked). |
| F-006 | PARTIAL | high | The missing measurement now exists (the T7 audit counts phantoms in skipped slots every hour), but J7's phantom recount is unchanged and still cannot see them. |
| F-007 | NOT_DONE | high | Still open. A metric now tells skipped from real holes, but the J1 audit still files skipped (forked) slots as missing rows (9 in the last 24h). |
| F-008 | PARTIAL | high | Partly fixed. Some kinds now close (gap_queue, restart_gap, and some slot_missing_rows get resolved or written off), but phantom_finalized, recount_delta and the parity kinds are still 100% open. |
| F-009 | DONE | medium | The unexplained gap is gone: J7's replay vs landed rows now match within about 0.5%, and T17 continuously measures how much live misses (a few thousand rows a day across heal lanes). |
| F-010 | NOT_DONE → option A chosen 2026-10-25, PR st#3943 (ams fallback region, same key) | high | Still open. Prod boots with a single LaserStream provider and logs the warning on every start. |
| F-011 | DONE | high | Deploys no longer black out ingest. Since 2026-09-25 every one of 16 production deploys resumed from the drained leader's handover with 0 slots uncovered (pause ~0.1s on the latest), recorded as resolved restart_gap rows. |
| F-012 | DONE | medium | Restarts no longer start at the live edge. Deploys resume from the handover record and crashes resume from the live frontier (ST_RESUME_FROM_FRONTIER=1 in prod); the one crash since (09-29 18:01) resumed this way and its 152-slot margin band was re-ingested and confirmed within the boot. |
| F-013 | NOT_DONE | high | Still present in config: ft-1 points at a hard-coded prod pod IP that is already stale (prod pod is now .101). ft-1's indexer is scaled to 0, so it is dormant; the Linear Cancel is a product call, not a fix. |
| F-014 | NOT_DONE | high | Still open. Staging still consumes the prod tee, on a different image (d64fa25 vs prod 200010ba4), so a prod indexer restart still cuts staging. |
| F-015 | NOT_DONE | medium | Still a public LoadBalancer, but the exposure question is now answered: the service only accepts Cloudflare IP ranges. Low severity; leave open or downgrade. |
| F-016 | NOT_DONE | high | Still open. Stream A is still fully re-subscribed about every 7 seconds (517 per hour), and stream B about every 3 seconds. **10-23 (`1fbc17121`): still NOT_DONE and worse, a 1,067/h; design A/B/C handed to Anand (TRE-5289).** |
| F-017 | DONE | medium | The measurement now exists and emits. On the current pod, gaps are not concentrated after filter swaps (4% of gaps vs 8% of frames within 500ms), so swaps do not appear to drop frames. |
| F-018 | CANCEL | medium | Proven by design in Phase 2 (R-003): DLMM deliveries are refused by the store rule, not lost. The leftover cost question lives in F-030. (Agent verdict only; Anand chose not to cancel in Linear.) |
| F-019 | NOT_DONE | high | Still open. trades.venue still holds the brand (PumpSwap fills labelled pump.fun) and there is no program column. |
| F-020 | NOT_DONE | high | Still open. About 700 live fills a day are still applied out of order (393 router, 303 single-mint). |
| F-021 | NOT_DONE | high | Still open. Lane 0 queue peaked at 614 in 24h vs 20-31 on the other lanes. |
| F-022 | NOT_DONE | high | Still open. 96% of parser calls still find nothing. |
| F-023 | NOT_DONE | high | Still open. The ~500-750ms runtime stalls still happen several times a day. |
| F-024 | DONE | medium | Lag can now be split: of a ~2.5s p99, ~1.8s is Helius delivery to our socket and ~35ms is our queues. The socket-arrival measurement the finding asked for exists and emits. |
| F-025 | NOT_DONE | medium | Unchanged by design, low risk: the receive task is under 1% busy (decode time not included). Could be downgraded or closed as a non-issue. |
| F-026 | PARTIAL | high | Mostly fixed: the routing table and supervisor comments now describe hash routing. One test's doc comment still claims every transaction is pinned to lane 0. |
| F-027 | NOT_DONE | high | Still open. trades.ingest_time is still the ClickHouse insert time. |
| F-028 | NOT_DONE | high | Still open. Sell rows (live and paper) still store a timestamp-like number in bot_trades.slot. |
| F-029 | PARTIAL | high | New trades are no longer stored with USDC/USDT as the token: zero such rows since 2026-09-27 16:49:58 and the T28 counter reads 0 on the live pod. But about 1.75M bad rows from before the fix (since at least 08-01) are still in pulse.trades and inflate volume, trader stats and rollups; the cleanup decision is open. |
| F-030 | NOT_DONE | high | Still open (product decision). Deliveries unchanged: 12.6M DLMM and 3.2M Whirlpool txs/day; Whirlpool storage is now ~302k/day (was ~9k). |
| F-031 | DONE | medium | Fixed as stated: the silent drop path is now counted and the counter emits in prod (hundreds of thousands of full-channel drops to staging on some pods). The drops themselves are by design. |
| F-032 | PARTIAL → DONE (2026-10-23, `1fbc17121`) | high | Fixed by st#3429 (staging samples the tee at 25 % since 2026-10-12): prod drops 0 frames for staging on every pod for 11 days (was 3.1 to 4.8 M/day); the loss was sink backpressure counted at the source (F-031). The sink gap counter is blind under sampling (client.rs:264); the source counter is the reading. |
| F-033 | PARTIAL | high | Metric done: staging is scraped and the sink gap/restart counters emit. No alert exists yet, which the finding's summary also asks for. |
| F-034 | NOT_DONE | high | Still open. The tee still has no replay; every staging reconnect is a permanent hole. |
| F-035 | NOT_DONE | medium | Still open but dormant: the sampler logic is unchanged, and nobody samples today (100%). |
| F-036 | NOT_DONE | high | The tee allowlist still has no USDT while the lane router's skip list has it; both lists are still hand-maintained literals at 200010ba4. Not fixed. |
| F-037 | NOT_DONE | high | The board publisher loop still runs its body with no wait when the shutdown sender is dropped; only a counter (T16) was added. The busy-spin path is unchanged at 200010ba4. |
| F-038 | NOT_DONE | medium | An investigation item with an unknown cause; nothing was built for it. Sink drains still happen (5 in 24h, staging only), so it cannot be called fixed. |
| F-039 | NOT_DONE | high | The in-RAM registry still has no signature dedup; the writer's dedup protects storage only. Live/live duplicate keys still occur (~13 per hour on the current pod), so any true duplicate delivery is still counted twice on the card and sent to users and bots. **10-23 (`1fbc17121`): still NOT_DONE in code but latent: T9 live>live 0 in 24 h; issue 1's overlay dedups only the five exact counters; emit paths unconditional; slot-aware design B/C handed to Anand (TRE-5312).** |
| F-040 | EXPLAINED (2026-10-23; TRE-5313 Done 2026-10-25) | medium | The band-collision cause was fixed by the distinct-band cutover (live since 2026-09-29), and duplicate keys fell from ~1,000/h to ~36/h. A residual ~13/h of live/live duplicates remains unexplained, so the finding is only partly closed. |
| F-041 | PARTIAL → DONE 2026-10-23 (batch 04) | medium | The ClickHouse probes now catch replayed heal rows, so the main post-restart double-fold path is guarded and held on this pod. But the dedup memory is still lost on restart, 1,291 live rows were unjudged before the first flush, and a probe failure still inserts unfiltered. 2026-10-23: closed by R12 band + TRE-4220 probe + issue 10 write log + issue 1 reconcile; 5 boots, 0 non-live unjudged, 0 dup keys, mint_daily = raw in both restart windows. |
| F-042 | PARTIAL | high | The two shared bands are gone and three venues now go through typed helpers. The other venues' offsets are still hand-typed literals in the live, heal, backfill, 7-day and catch-up paths, which is the core of this finding. |
| F-043 | PARTIAL | high | Every restart since 09-25 now writes a restart_gap row and heals it (18 rows, all resolved). But the 09-22 deploy hole this finding is about was closed by the historic backfill walk with most of its PumpSwap trades still absent (762 vs ~8,000 in the neighbouring windows), so the data loss is only partly repaired. See F-229. |
| F-044 | DONE | high | The durable watermark now follows the live edge: 35 slots behind (was 7.7M slots frozen since 09-09), and both pulse.watermark rows advance every tick. |
| F-045 | DONE | high | Live no longer loses real trades in an ordinary hour: J7's full-hour recount found 0 missing rows in 2 of 2 sampled hours (10-21 22:00Z, 10-23 01:00Z), the current pod shows 4 real-size healed rows per 1.24 M live rows (0.0003 %), and the PumpSwap registry→stored gap is fully counted by T70. The residual was F-216/F-217, fixed by st#3214 + st#3401 (prod `1fbc17121`, verified 2026-10-23 by batch 02). T17's gap_replay lane over-counts at deploy boundaries (rows the writer then drops); read it net of T13 boot-band drops. |
| F-046 | PARTIAL | high | Healers now apply live's store rule: no dust-sized rows are inserted by any heal lane, and dust, side-pool and live-quarantined rows are refused at the writer. The historic healed hours still carry the extra dust; the prepared cleanup was never run. |
| F-047 | PARTIAL (design cap; option A accepted, TRE-5320 Done 2026-10-25) | medium | The scope set is no longer starved: it gets ~4 walks per sweep instead of 0.13, and its overdue backlog is bounded (36-446, ~250 now) rather than flat at ~1,300. But every sweep still exhausts its budget and the overdue set never empties, so catch-up still does not fully catch up. |
| F-048 | FIXED (2026-10-23, `1fbc17121`) | high | 0 breaker opens in 24h (was 39 → 9), open 0% of the time (was 16% → 12%), 60 deadline-cut rebuilds per day (was ~100/h). The full-history post-write read was deleted by TRE-6074 (10-16); 7d opens occur only under ClickHouse overload. |
| F-049 | NOT_DONE | low | Staging is currently stable (0 restarts in 20h, 5 tee drains in 24h), but the cause of the 09-23 crashes was never found and no fix was made. Leave open or re-scope. |
| F-050 | NOT_DONE | high | The false 'one subscription per endpoint' premise is still in the tee module doc at 200010ba4. Nothing changed. |
| F-051 | NOT_DONE | high | Worse than when found: Helius credits are at 130% of the plan with 10.6 days left in the cycle. Not fixed; F-178 tracks the escalation. |
| F-052 | DONE | medium | The indexer's request was cut from 6 CPU / 26 GiB to 3 CPU / 13.5 GiB, so the over-reservation that blocked a second pod on its node is gone (node now 47% CPU / 55% memory requested). Fixed by the fix-01 2a resource change. |
| F-053 | DONE | medium | Restarts no longer add up to lost trades: all 18 restarts since 09-25 are recorded, 16 deploys lost 0 slots and the one crash resumed from the live frontier and healed its band. The restart rate itself is unchanged (~2/day) but no longer costs data. |
| F-054 | CANCEL | high | This finding was retracted on 2026-09-24 (R-002): the restart gap replay works as designed, because its head is ClickHouse's highest stored slot. The issue should be canceled, not marked done. (Agent verdict only; Anand chose not to cancel in Linear.) |
| F-055 | DONE | high | Deploys now use the standby mode: the new pod starts as a warm standby next to the old leader, which releases its lock with a handover record. 16 deploys resumed this way; the latest pause was 96 ms. |
| F-056 | FIXED_UNPROVEN | medium | Both tests that sweep the process-global room ledger now take turns under a mutex, which removes the race that made the test flaky. It is a test-only fix with no production signal; close once CI shows no further flakes. |
| F-057 | FIXED_UNPROVEN | medium | The fix (an exact boot band that admits card edges after a handover) is in production and used on every deploy, but there is no metric or check showing CPMM trades in the deploy window now reach the cards. |
| F-058 | PARTIAL | high | Fresh holes are now planned and healed while older ranges are worked (thousands of resolved queue rows; watermark at the tip). The historic holes were all marked healed by the backfill scan, yet the two checked still lack ~90-95% of their PumpSwap trades, so the historic part is not really repaired. See F-229. |
| F-059 | DONE | high | Live loss floors are no longer stepped over: each is queued and replayed (28 such ranges healed since 09-25, the latest at 09:00 today with 130 recovered rows), and the 'consumed without effect' counter is 0. |
| F-060 | DONE | medium | The sub-30-slot absorb no longer misses routinely: queue mode adopts any covered forward advance, and refusals dropped from about one every 20 s to under one per hour on recent pods. |
| F-061 | PARTIAL | high | Stream A now has a 15s silence watchdog that is on in prod and has already fired once (2026-09-28 21:19Z), ending the silent run and resubscribing. Stream B still has no watchdog and is only alerted on, so a silent-but-open holder stream stays stuck until someone restarts the pod. · 2026-10-23: no new stalls in 14 d on A/B/T; B watchdog in open st#3845 |
| F-062 | DONE | medium | A separate stream-A alert (HeliusStreamASilent) that pages after 3 minutes of stream-A silence while stream B still flows is loaded and evaluating healthily in prod Prometheus. So a stream-A-only death no longer hides behind stream B's traffic. |
| F-063 | NOT_DONE | high | The venue-flatline alert still requires at least one venue to be flowing, so it cannot fire when every venue goes silent. The new per-stream alerts do not cover this because they watch bytes, and BlockMeta bytes keep flowing in that failure. Fix built 2026-10-23: st#3876 (HeliusStreamABlockMetaOnly, T78), not yet merged or applied to prod. |
| F-064 | FIXED_UNPROVEN | medium | The tee consumer now has a 30s/10s HTTP/2 keepalive, so a source that disappears silently should turn into a transport error and a reconnect instead of a forever hang. The staging consumer runs this code and has reconnected through prod rollouts, but the specific silent-vanish case has not happened since the fix. |
| F-065 | DONE | medium | Stream B now has a 3-minute dead-stream alert (HeliusStreamBSilent) loaded and evaluating in prod, instead of only the 2-hour ClickHouse staleness warnings. Automatic recovery of stream B is still missing, but that is the open part of F-061. |
| F-066 | DONE | high | v1 pump.fun graduates now keep trading on their PumpSwap pool in our data: 280 of 280 v1 graduates from 09-29 to 10-02 have DEX trades after graduation (161k trades), against 58% before the fix. The blackout is gone. |
| F-067 | PARTIAL | high | New replayed rows now get their real block time (2.65M rows from BlockMeta, 0 from the wall clock). Rows written before the fix keep the heal time; e.g. |
| F-068 | DONE | medium | Stream resets that skip slots are now detected and queued for heal instead of waiting for J7: 7 such holes (up to 1,441 slots) were queued and healed since 09-26. |
| F-069 | NOT_DONE | high | PumpSwap park-and-replay still replays almost nothing (8 replays on the current pod against about a million parked fills). Not fixed; F-218 re-measured it today. |
| F-070 | DONE | high | The handover gap gauge now uses the lowest slot seen, and on all 16 production handovers it read 0, agreeing with the recorded restart gaps; no phantom holes. |
| F-071 | NOT_DONE | high | The structural fix (mint-ordered trades) is still switched off in prod (CH_TRADES_MINT_ORDERED=0), and full-history rebuilds still time out daily. Not fixed. |
| F-072 | NOT_DONE | high | The rollup still disagrees with raw trades for about 3.6% of checked mints in the last 15h (283 of 7,894). Not fixed. |
| F-073 | NOT_DONE | high | Requeued mints are still re-stamped 'written recently' on every sweep, because the requeue path still goes through note_touched. Unchanged. |
| F-074 | DONE | high | The build conflict between the two branches is resolved: production code has a single PersistFrontier::confirmed_slot and builds. |
| F-075 | DONE | medium | The legacy block walk no longer re-reads present data: dense chunks are written off by a density pre-scan and only sparse slots are walked (528k slots skipped, 78k sparse slots healed). |
| F-076 | DONE | medium | A live loss near the tip is no longer absorbed away: loss floors block absorption until healed, and in production every loss floor (28 since 09-25) was queued and healed, recovering rows. |
| F-077 | FIXED_UNPROVEN | medium | The generation guard against a stale venue verdict overwriting a migration is in production, but its counter has stayed at zero for 14 days, so there is no live evidence either way. |
| F-078 | FIXED_UNPROVEN | medium | The fix that clears a cached dust refusal when the same row is later accepted (on every lane) is in production. The race is rare and has no counter, so it cannot be shown to be gone. |
| F-079 | DONE | high | The healer no longer replays the live stream: 7 refused absorbs in ~15h (was ~276/hour) and only 5 small fresh-gap replays, each recovering real missing rows. |
| F-080 | DONE | high | Healed restart gaps now confirm: the stuck 235-slot row from 09-25 resolved on 09-26, and the non-zero 152-slot gap from the 09-29 crash healed and confirmed in the same boot; the unhealed-gap alert has not fired since. |
| F-081 | NOT_DONE | high | The decode-drift monitor still covers only the 10 launchpads; PumpSwap, DAMM, DLMM, Whirlpool and CPMM have no signal. The Decoder-drift fix plan was never started. |
| F-082 | NOT_DONE | high | The X API breaker is still open on all three prod pods, so X stats are still frozen or missing, and the alert still goes nowhere but GlitchTip. Not fixed. **10-23 update:** routing fixed by st#3257 (live 10-09, Slack `#alert-and-monitering`); the 402 is still open on all 3 prod pods (≥ 58 d), decision with Anand. |
| F-083 | DONE | high | The decode-drift quarantine is landing again: pulse.txs_undecodable gets about 2,900 windows a day, steady for a week, and its newest row was 16 seconds old when checked. The forensic record and parser-fix redrive input work again. |
| F-084 | NOT_DONE | high | The upgrade watcher still covers only 10 of 18 decoded programs (no DEX venue), and its critical alert is still routed to the null receiver. Only the T44 measurement was added. |
| F-085 | PARTIAL | medium | Rows with unknown decimals dropped from 1.7% to almost none (7 in 12h). But the assumed-width rows (venue_model, mostly LaunchLab family) are still ~1.7% of live rows and the brand-keyed fallback table is still there, so only half the finding is closed. |
| F-086 | PARTIAL | medium | LaunchLab foreign-quote trades are now auditable: each row carries the quote mint, raw quote amount, conversion path and a trust label. The residual the finding records is still there: about 17k rows a day (5% of stonkfun foreign-quote rows) carry a SOL amount derived from an untrusted price. |
| F-087 | DONE | medium | Mayhem-mode pump.fun trades no longer price their market cap on the 1B constant: since the last indexer start, 0 Mayhem trades used the constant, 99k used the 2B floor and 756k a resolved supply. Mayhem cards are also now swept by the supply enricher, so post-burn supply is re-read. |
| F-088 | DONE | high | The residual fresh-gap replay is gone: 5 fresh gaps in ~15h instead of roughly one every two minutes, and those 5 recovered rows live had actually missed. |
| F-089 | DONE | medium | The walk lane now runs alongside replay work and drained its backlog (all 81 historic holes and the legacy remainder processed). One last 835-slot chunk is stuck on fills that cannot be priced yet and the walk-starved alert is firing for that, which is a separate cause. |
| F-090 | PARTIAL | medium | Old-partition walk chunks now park until durable instead of failing; no 'not confirmed durable' failures in 3 days. The walk still does not skip keys live already quarantined, so re-walks can re-write quarantine rows; that part of the finding is open. |
| F-091 | PARTIAL | high | The brand part is fixed: LaunchLab-family graduations are now stored as stonkfun, bonk or raydium_launchpad. The v1 pump.fun destination is still stored as 'raydium' for every v1 graduation (280 in 3.25 days), although they all migrate to PumpSwap; the code keeps that label on purpose. |
| F-092 | DONE | high | The deploy freeze is now measured from the old leader's last publish (st_indexer_handover_freeze_ms), which is what the finding asked for. The current pod's handover reports a 387 ms freeze. |
| F-093 | DONE | medium | The tee stop flag is now per server instead of a process-wide static, with a regression test, so one test's stopped server can no longer mislabel another test's disconnect. This was a test-only flake with no production impact; the code is in prod. |
| F-094 | FIXED_UNPROVEN | medium | The lane barrier now advances only on a BlockMeta the handler actually processed (#2844, in prod). P is used for N on every cutover and all 6 prod cutovers split ClickHouse exactly at N, but the Break-at-shutdown case the finding describes has not occurred, so the guard itself is unexercised. |
| F-095 | FIXED_UNPROVEN | medium | The replay paths are in prod and on (via #2861, the re-open of #2853), and logs show the reconcile tail and the key-deduped fallback delta ran with no double-apply. The case it guards (a parked fill landing behind C) has not been isolated, and the cutover card-divergence measure is high and unexplained, so it is not proven. |
| F-096 | DONE | high | LaunchLab-family graduates now keep trading on their CPMM pool in our data: 282 of 282 stonkfun, 85 of 88 raydium_launchpad and 6 of 6 bonk graduates from 09-29 to 10-02 have trades after graduation, against 2.3% before. The live outcome counter shows 0 dark graduates for these launchpads since the last restart. |
| F-097 | DONE | medium | Shadow output gating for deferred outputs and handle-less sinks is in prod and on. Counters show the transfers buffer, slot ledger, lane marks, launch facts and DBC mirror were suppressed in Shadow, and 6 cutovers left no duplicate trade rows. |
| F-098 | FIXED_UNPROVEN | medium | The fencing identity is now registered when lock contention starts, so a standby is not treated as an unfenced single instance (#2846, in prod). Nothing in prod can show the guarded case happening, so it stays unproven. |
| F-099 | NOT_DONE | high | Still losing trades on log-truncated transactions: about 164k trades in the last 15h (31k pump.fun, 134k PumpSwap), more than the ~70k/day first measured. Not fixed. |
| F-100 | NOT_DONE | high | Memory is still high with cards pinned at 600k; T47 now sizes the maps but no fix or attribution has been made. Window trackers hold twice the capacity they use (42.7M vs 20.9M points), a lead worth recording. |
| F-101 | DONE | medium | The shadow's router no longer touches the leader's process-global socket state. Four real fallback takeovers after a running shadow resumed with handover gap 0 and restart gap 0, which is exactly the path that used to skip slots. |
| F-102 | DONE | medium | On a fallback the shadow's coverage is now the released prefix S and the stream resumes at max(H,S)+1. All four real fallbacks logged through = released with coverage known and resumed with zero gap. |
| F-103 | DONE | high | Shadow-parked PumpSwap fills are dropped at a fallback teardown so they cannot be replayed a second time. The counter shows the drop ran on all four real fallbacks (147-355 fills each). |
| F-104 | NOT_DONE | medium | Still an open risk: nothing changed and the asked-for measurement was never run (ft-1 was skipped). Ten short prod overlaps since 09-29 showed no broken shadows or gaps, which lowers but does not close the risk for a long-running shadow. |
| F-105 | NOT_DONE | high | Unchanged: the old leader still waits for a 25 ms quiet window instead of per-bridge ordinals, and nobody has measured consumer tape loss around N in the six real cutovers. |
| F-106 | DONE | high | The new leader's boot is now built before the lock, so the consumer freeze at a planned deploy is under 1 second: the last five prod cutovers froze 164-656 ms with post-transfer boot 11-284 ms (it was 3-9 s). |
| F-107 | FIXED_UNPROVEN | medium | An aborted cutover now keeps the lane gate and ceiling at N and caps the handover slot at N (#2862, in prod, on). No cutover has aborted after proposing since then, so the fix is untested live. |
| F-108 | FIXED_UNPROVEN | medium | The heartbeat no longer resets the 3 s cutover lock and a keepalive holds it while the old leader waits (#2862, in prod, on). Real cutovers finished in about 0.5 s, so the lapse case has not come up. |
| F-109 | DONE | medium | The shadow's hold is frozen at N when it acks, so frames above N are not applied in Shadow. On every real cutover the first held frame was exactly N+1 and ClickHouse split cleanly at N. |
| F-110 | FIXED_UNPROVEN | medium | Cutovers are refused when the standby's ClickHouse schema identity differs. The original gate correctly blocked the real migration deploy on 10-01, but the gate in prod now is the reworked DDL-fingerprint version, which no DDL deploy has tested yet. |
| F-111 | FIXED_UNPROVEN | medium | A skipped next slot no longer makes the old leader refuse a healthy shadow (#2864, in prod). None of the six real cutovers landed on a skipped slot, so the case is untested live. |
| F-112 | NOT_DONE | high | The canary still finds rows a new subscriber never receives (610 in 24h). T48 refuted one cause and the 10-02 amendment points at empty new rooms, but the G1 fix is only proposed. |
| F-113 | FIXED_UNPROVEN | medium | A shadow now installs the ClickHouse slot pins before it joins, so it keys trades the same way as the leader (#2894, in prod, on; prep pass 'ready' on every shadow). Whether this removed any card divergence is unknown: the divergence measure is still high and not broken down. |
| F-114 | DONE | medium | The card-divergence measurement on the go-live path is capped at 20 ms and aware of a skipped slot N (#2894, in prod). Real cutovers spent 11-27 ms in the whole post-transfer boot, so the old 500 ms wait is gone. |
| F-115 | PARTIAL | high | The new leader's holder-book versions now start 2^34 above the persisted maximum, and on the last cutover its versions were all far above the old pod's draining rows. The fallback when the pre-lock seed fails still uses the old unmargined seed. |
| F-116 | DONE | medium | The shadow driver is now joined after the hold goes live, so a Redis call in flight there no longer delays consumers (#2894, in prod). Every real cutover runs this order, and freezes are 164-656 ms. |
| F-117 | CANCEL | medium | The risk was that a full-card recompute at go-live would slow the held-frame apply. Six real cutovers measured held_apply at 3-66 ms, inside the 50-150 ms budget the finding set, so the risk did not materialize and no change is needed. (Agent verdict only; Anand chose not to cancel in Linear.) |
| F-120 | NOT_DONE | high | Still true on the real 2c path: in 10 cutover attempts no old pod's outcome counter or old-side phase timing ever reached Prometheus. The Loki-based alerts are deployed as a workaround, but the metric fix was not built. |
| F-121 | NOT_DONE | high | Unchanged: the ft tenant template and staging are still single-replica Recreate deployments on the tee, so they cannot run a 2c cutover. The team bypassed this by testing in prod, so it no longer blocks rollout, but the environments are still unable to test it. |
| F-122 | PARTIAL | high | Only the age of re-adopted cards was fixed. Re-adopted cards still come back with their trade count, volume and ATH at about zero: in the last ~15.6h, 1,718 re-adopted cards were still thin an hour later against 474 repaired, and 2,162 never had a history rebuild requested. |
| F-123 | NOT_DONE | high | Card holder counts still differ from the durable holder book by more than 10% on about a third of comparisons, and F-211 found the durable book is the bad side. Nothing heals it. |
| F-124 | NOT_DONE | high | The seven side maps still only grow; T47 now shows their sizes (bc_pda_cache already 653k after 15.6h, above the card count). Not fixed. |
| F-125 | DONE | medium | The in-RAM state now has size gauges for every structure the finding listed (side maps, columns, window trackers), and they emit in prod. The finding asked for this measurement (T47); an alert on the paged-set margin is a possible follow-up. |
| F-126 | NOT_DONE | high | T50 now proves the race is real: about 54k commits in 15.6h landed an older price beside a newer anchor, almost all from the 'other' writer. The fields are still last-commit-wins, so not fixed. |
| F-127 | NOT_DONE | high | Card counters, volume and ATH are still never checked against ClickHouse; the one correction remains raise-only and only runs for mints that get a backfill. Not fixed. |
| F-128 | NOT_DONE | high | (removed by R-006, kept in Linear Todo) Real defect, now measured. Live tracker points have been flat for 12h, but the memory reserved for them keeps growing, because a tracker's queue is emptied but never shrunk. Now filed as F-230. |
| F-129 | DONE | high | (removed by R-006; Linear issue closed Done 2026-10-03) Settled. The 10 snapshot write failures on the 09-27 pod were Redis refusing writes because it was full (logged 2026-09-28 02:40Z). |
| F-130 | NOT_A_DEFECT | medium | (removed by R-006, kept in Linear Todo) Not a defect. The counter now has labels and documented meaning: it counts real changes to a token's supply after it was first resolved, and the card's supply and market cap follow the new value. |
| F-131 | NOT_DONE | high | (removed by R-006, kept in Linear Todo) Still happening, and it is a real defect, but it is F-145 (Final Stretch index ghosts), not a separate problem. The column index grows by about 840 entries an hour on the current pod (13,063 after 15.7h) because a dust trade changes a card's bonding % without moving its index entry. Appended to F-145. |
| F-132 | NOT_DONE | high | An evicted token's page still reads back with no market data, and evictions/re-adoptions continue at about 2,450 per 15h. Not fixed. |
| F-133 | NOT_A_DEFECT | medium | (removed by R-006, kept in Linear Todo) The bucketing is as described and still in prod, but it is not a defect: it is a caveat on a compare-only soak metric that drives no alert, repair or user-facing value, and the caveat is already written into F-123. |
| F-134 | NOT_DONE | high | (removed by R-006, kept in Linear Todo) Still happening and a real defect, but it is already recorded: this counter only counts the ClickHouse counter rebuild, so its 'deadline' and 'failed' outcomes are the timeouts F-179 measured and the stale counters F-147 describes. About 8% of rebuilds (~3,250 a day) still do not finish. Appended to F-179. |
| F-135 | PARTIAL | high | (removed by R-006, kept in Linear Todo) Mostly fixed: TELEMETRY.md's T30 row was corrected on 09-29 to the real labels (done, deadline, failed). Two documentation errors remain: the same row names a duration histogram that was never built, and the F-071 line in the measurement map still shows the old labels. |
| F-136 | NOT_DONE | high | (removed by R-006, kept in Linear Todo) Still happening and a real defect, but it is the same bug as F-208 (re-adopting an evicted card loses its creator/image). The example token was rewritten today still without a creator, while pulse.creates holds it. Appended to F-208. |
| F-137 | NOT_A_DEFECT | high | (removed by R-006, kept in Linear Todo) Not a defect. An old graduate cannot appear at the top of the Graduated column: the page read keeps only index keys that match the card's current graduation time, and the user column shows only proven graduations, so a re-adopted card keyed at its re-adoption time is filtered out once its true date is restored. |
| F-138 | NOT_A_DEFECT | high | (removed by R-006, kept in Linear Todo) Not a defect. The comment's wording is loose, but it is not wrong in a way that matters: an 'emergency' prune does mean the card budget alone did not keep the process below the memory pressure line, whatever filled the memory. |

## Linear tracking (who owns each finding)

Every finding F-001..F-138 has one Linear issue in team Engineering (label `realtime-redesign`, plus its `severity:*` label),
created 2026-09-29 in sprint 11 (2026-09-28 → 2026-10-12), cc Anand and Prakhar. Title format: `F-NNN · <finding title>`.
Priority was set from severity (S1 Urgent, S2 High, S3 Medium, S4 Low); findings already fixed in prod and the retracted
F-054 were set to Low. **Assignee and state below were read from Linear on 2026-10-03** and drift as people work: Linear
is the source of truth for ownership, this table is a snapshot. When a finding gets an issue or changes owner, update its row.

**Snapshot 2026-10-03 (updated after the live-prod verification sweep):** 136 issues, all assigned to **Sahil Gill**: **39 Done**, 96 Todo, 1 Canceled (F-013, canceled by someone else before the sweep; the sweep found its stale hard-coded ft-1 tee IP still present, so it is not fixed). Each Done issue was verified against prod `200010ba4` (fix in the code, switched on, live data clean) and carries the evidence as a comment. F-011 moved Canceled → Done. The ten findings removed by R-006 (F-128..F-138 except F-132) stay in Todo on Anand's instruction; of those, F-129 was settled and closed as Done.

**2026-10-03 (sweep):** F-177..F-200, F-202..F-228 (51 issues, TRE-5783..TRE-5835) created and assigned to Sahil Gill in sprint 11, label `realtime-redesign` + `severity:*`. **Priority here is the FIX ORDER by user-facing impact, not the severity label:** Urgent = users see wrong data or cannot trade (F-192, F-196, F-210, F-226); High = a user or bot sees a wrong number/state or money records are lost; Medium = internal correctness/availability/observability risk; Low = cost/hygiene. Tiers, fix clusters and order: `2026-10-03-sweep-triage.md`. F-176 = TRE-5771 (Anand, PR st#3037); F-201 = pre-existing TRE-3437.

**No Linear issue yet:** F-139, F-145, F-146, F-147, F-148, F-149, F-150, F-151, F-152, F-153, F-154, F-155, F-156, F-157, F-158, F-159, F-160, F-161, F-162, F-163, F-164, F-165, F-166, F-167, F-168, F-169, F-170, F-171, F-173, F-174, F-175

**Added 2026-10-03 after the re-verification:** F-229 and F-230 (new findings) and OQ-S29 / OQ-S30 (open questions from the sweep, ticketed so they get settled) were filed in Linear, assigned to Sahil, sprint 11. F-099's issue (TRE-5372) got the 2026-10-03 reading as a comment. The Helius-credits observation was deliberately not ticketed (Anand, 2026-10-03; it is tracked as F-178).

| Finding | Linear | Assignee | State |
|---|---|---|---|
| F-001 | [TRE-5274](https://linear.app/trenchersai/issue/TRE-5274) | Anand (assigned 2026-10-24, already solved by TRE-6086) | In Progress, Done recommended |
| F-002 | [TRE-5275](https://linear.app/trenchersai/issue/TRE-5275) | Sahil Gill | Todo |
| F-003 | [TRE-5276](https://linear.app/trenchersai/issue/TRE-5276) | Sahil Gill | Todo |
| F-004 | [TRE-5277](https://linear.app/trenchersai/issue/TRE-5277) | Sahil Gill | Todo |
| F-005 | [TRE-5278](https://linear.app/trenchersai/issue/TRE-5278) | Anand (handed 2026-10-23, done for frame-driven legs; heartbeat decision) |  Done (2026-10-24, closed by Anand) |
| F-006 | [TRE-5279](https://linear.app/trenchersai/issue/TRE-5279) | Sahil Gill | Todo |
| F-007 | [TRE-5280](https://linear.app/trenchersai/issue/TRE-5280) | Sahil Gill | Todo |
| F-008 | [TRE-5281](https://linear.app/trenchersai/issue/TRE-5281) | Sahil Gill | Todo |
| F-009 | [TRE-5282](https://linear.app/trenchersai/issue/TRE-5282) | Sahil Gill | Done |
| F-010 | [TRE-5283](https://linear.app/trenchersai/issue/TRE-5283) | anand chaudhary | In Progress (PR st#3943) |
| F-011 | [TRE-5284](https://linear.app/trenchersai/issue/TRE-5284) | Sahil Gill | Done |
| F-012 | [TRE-5285](https://linear.app/trenchersai/issue/TRE-5285) | Sahil Gill | Done |
| F-013 | [TRE-5286](https://linear.app/trenchersai/issue/TRE-5286) | Sahil Gill | Canceled |
| F-014 | [TRE-5287](https://linear.app/trenchersai/issue/TRE-5287) | Sahil Gill | Todo |
| F-015 | [TRE-5288](https://linear.app/trenchersai/issue/TRE-5288) | Sahil Gill | Todo |
| F-016 | [TRE-5289](https://linear.app/trenchersai/issue/TRE-5289) | Anand (handed 2026-10-23 by batch 02: design A/B/C, recommend A) | In Progress |
| F-017 | [TRE-5290](https://linear.app/trenchersai/issue/TRE-5290) | Sahil Gill | Done |
| F-018 | [TRE-5291](https://linear.app/trenchersai/issue/TRE-5291) | Sahil Gill | Todo |
| F-019 | [TRE-5292](https://linear.app/trenchersai/issue/TRE-5292) | Sahil Gill | Todo |
| F-020 | [TRE-5293](https://linear.app/trenchersai/issue/TRE-5293) | Sahil Gill | Todo |
| F-021 | [TRE-5294](https://linear.app/trenchersai/issue/TRE-5294) | Sahil Gill | Todo |
| F-022 | [TRE-5295](https://linear.app/trenchersai/issue/TRE-5295) | Sahil Gill | Todo |
| F-023 | [TRE-5296](https://linear.app/trenchersai/issue/TRE-5296) | Sahil Gill | Todo |
| F-024 | [TRE-5297](https://linear.app/trenchersai/issue/TRE-5297) | Sahil Gill | Done |
| F-025 | [TRE-5298](https://linear.app/trenchersai/issue/TRE-5298) | Sahil Gill | Todo |
| F-026 | [TRE-5299](https://linear.app/trenchersai/issue/TRE-5299) | Sahil Gill | Todo |
| F-027 | [TRE-5300](https://linear.app/trenchersai/issue/TRE-5300) | Sahil Gill | Todo |
| F-028 | [TRE-5301](https://linear.app/trenchersai/issue/TRE-5301) | Sahil Gill | Todo |
| F-029 | [TRE-5302](https://linear.app/trenchersai/issue/TRE-5302) | Sahil Gill | Todo |
| F-030 | [TRE-5303](https://linear.app/trenchersai/issue/TRE-5303) | Sahil Gill | Todo |
| F-031 | [TRE-5304](https://linear.app/trenchersai/issue/TRE-5304) | Sahil Gill | Done |
| F-032 | [TRE-5305](https://linear.app/trenchersai/issue/TRE-5305) | Anand (handed 2026-10-23, already solved) |  Done (2026-10-24, closed by Anand) |
| F-033 | [TRE-5306](https://linear.app/trenchersai/issue/TRE-5306) | Sahil Gill | Todo |
| F-034 | [TRE-5307](https://linear.app/trenchersai/issue/TRE-5307) | Sahil Gill | Todo |
| F-035 | [TRE-5308](https://linear.app/trenchersai/issue/TRE-5308) | Sahil Gill | Todo |
| F-036 | [TRE-5309](https://linear.app/trenchersai/issue/TRE-5309) | Sahil Gill | Todo |
| F-037 | [TRE-5310](https://linear.app/trenchersai/issue/TRE-5310) | Sahil Gill | Todo |
| F-038 | [TRE-5311](https://linear.app/trenchersai/issue/TRE-5311) | Sahil Gill | Todo |
| F-039 | [TRE-5312](https://linear.app/trenchersai/issue/TRE-5312) | Anand (handed 2026-10-23 by batch 02: slot-aware dedup design B/C) | In Progress |
| F-040 | [TRE-5313](https://linear.app/trenchersai/issue/TRE-5313) | anand chaudhary | Done 2026-10-25 |
| F-041 | [TRE-5314](https://linear.app/trenchersai/issue/TRE-5314) | Anand (handed 2026-10-23, already solved) |  Done (2026-10-24, closed by Anand) |
| F-042 | [TRE-5315](https://linear.app/trenchersai/issue/TRE-5315) | Sahil Gill | Todo |
| F-043 | [TRE-5316](https://linear.app/trenchersai/issue/TRE-5316) | Sahil Gill | Todo |
| F-044 | [TRE-5317](https://linear.app/trenchersai/issue/TRE-5317) | Sahil Gill | Done |
| F-045 | [TRE-5318](https://linear.app/trenchersai/issue/TRE-5318) | Anand (handed 2026-10-23 by batch 02: already solved, awaiting Done) | In Progress |
| F-046 | [TRE-5319](https://linear.app/trenchersai/issue/TRE-5319) | Sahil Gill | Todo |
| F-047 | [TRE-5320](https://linear.app/trenchersai/issue/TRE-5320) | anand chaudhary | Done 2026-10-25 |
| F-048 | [TRE-5321](https://linear.app/trenchersai/issue/TRE-5321) | Anand (handed 2026-10-23, already solved) |  Done (2026-10-24, closed by Anand) |
| F-049 | [TRE-5322](https://linear.app/trenchersai/issue/TRE-5322) | Sahil Gill | Todo |
| F-050 | [TRE-5323](https://linear.app/trenchersai/issue/TRE-5323) | Sahil Gill | Todo |
| F-051 | [TRE-5324](https://linear.app/trenchersai/issue/TRE-5324) | Sahil Gill | Todo |
| F-052 | [TRE-5325](https://linear.app/trenchersai/issue/TRE-5325) | Sahil Gill | Done |
| F-053 | [TRE-5326](https://linear.app/trenchersai/issue/TRE-5326) | Sahil Gill | Done |
| F-054 | [TRE-5327](https://linear.app/trenchersai/issue/TRE-5327) | Sahil Gill | Todo |
| F-055 | [TRE-5328](https://linear.app/trenchersai/issue/TRE-5328) | Sahil Gill | Done |
| F-056 | [TRE-5329](https://linear.app/trenchersai/issue/TRE-5329) | Sahil Gill | Todo |
| F-057 | [TRE-5330](https://linear.app/trenchersai/issue/TRE-5330) | Sahil Gill | Todo |
| F-058 | [TRE-5331](https://linear.app/trenchersai/issue/TRE-5331) | Sahil Gill | Todo |
| F-059 | [TRE-5332](https://linear.app/trenchersai/issue/TRE-5332) | Sahil Gill | Done |
| F-060 | [TRE-5333](https://linear.app/trenchersai/issue/TRE-5333) | Sahil Gill | Done |
| F-061 | [TRE-5334](https://linear.app/trenchersai/issue/TRE-5334) | Anand (assigned 2026-10-23: solved as filed, B residual in st#3845) | In Progress |
| F-062 | [TRE-5335](https://linear.app/trenchersai/issue/TRE-5335) | Sahil Gill | Done |
| F-063 | [TRE-5336](https://linear.app/trenchersai/issue/TRE-5336) | Anand (handed 2026-10-23; PR st#3876 merged to dev 2026-10-24 13:08:50Z (6f1b43d96, merged by Anand); deployed by hand 2026-10-24 ~13:20Z, rule health ok 13:25Z, 0 fires; FIXED) |  Done (2026-10-24, closed by Anand) |
| F-064 | [TRE-5337](https://linear.app/trenchersai/issue/TRE-5337) | Sahil Gill | Todo |
| F-065 | [TRE-5338](https://linear.app/trenchersai/issue/TRE-5338) | Sahil Gill | Done |
| F-066 | [TRE-5339](https://linear.app/trenchersai/issue/TRE-5339) | Sahil Gill | Done |
| F-067 | [TRE-5340](https://linear.app/trenchersai/issue/TRE-5340) | Sahil Gill | Todo |
| F-068 | [TRE-5341](https://linear.app/trenchersai/issue/TRE-5341) | Sahil Gill | Done |
| F-069 | [TRE-5342](https://linear.app/trenchersai/issue/TRE-5342) | Sahil Gill | Todo |
| F-070 | [TRE-5343](https://linear.app/trenchersai/issue/TRE-5343) | Sahil Gill | Done |
| F-071 | [TRE-5344](https://linear.app/trenchersai/issue/TRE-5344) | Sahil Gill | Todo |
| F-072 | [TRE-5345](https://linear.app/trenchersai/issue/TRE-5345) | Sahil Gill | Todo |
| F-073 | [TRE-5346](https://linear.app/trenchersai/issue/TRE-5346) | Sahil Gill | Todo |
| F-074 | [TRE-5347](https://linear.app/trenchersai/issue/TRE-5347) | Sahil Gill | Done |
| F-075 | [TRE-5348](https://linear.app/trenchersai/issue/TRE-5348) | Sahil Gill | Done |
| F-076 | [TRE-5349](https://linear.app/trenchersai/issue/TRE-5349) | Sahil Gill | Done |
| F-077 | [TRE-5350](https://linear.app/trenchersai/issue/TRE-5350) | Sahil Gill | Todo |
| F-078 | [TRE-5351](https://linear.app/trenchersai/issue/TRE-5351) | Sahil Gill | Todo |
| F-079 | [TRE-5352](https://linear.app/trenchersai/issue/TRE-5352) | Sahil Gill | Done |
| F-080 | [TRE-5353](https://linear.app/trenchersai/issue/TRE-5353) | Sahil Gill | Done |
| F-081 | [TRE-5354](https://linear.app/trenchersai/issue/TRE-5354) | Sahil Gill | Todo |
| F-082 | [TRE-5355](https://linear.app/trenchersai/issue/TRE-5355) | Anand (handed 2026-10-23 by batch 02: routing solved, 402 = billing decision) | In Progress |
| F-083 | [TRE-5356](https://linear.app/trenchersai/issue/TRE-5356) | Sahil Gill | Done |
| F-084 | [TRE-5357](https://linear.app/trenchersai/issue/TRE-5357) | Sahil Gill | Todo |
| F-085 | [TRE-5358](https://linear.app/trenchersai/issue/TRE-5358) | Sahil Gill | Todo |
| F-086 | [TRE-5359](https://linear.app/trenchersai/issue/TRE-5359) | Sahil Gill | Todo |
| F-087 | [TRE-5360](https://linear.app/trenchersai/issue/TRE-5360) | Sahil Gill | Done |
| F-088 | [TRE-5361](https://linear.app/trenchersai/issue/TRE-5361) | Sahil Gill | Done |
| F-089 | [TRE-5362](https://linear.app/trenchersai/issue/TRE-5362) | Sahil Gill | Done |
| F-090 | [TRE-5363](https://linear.app/trenchersai/issue/TRE-5363) | Sahil Gill | Todo |
| F-091 | [TRE-5364](https://linear.app/trenchersai/issue/TRE-5364) | Sahil Gill | Todo |
| F-092 | [TRE-5365](https://linear.app/trenchersai/issue/TRE-5365) | Sahil Gill | Done |
| F-093 | [TRE-5366](https://linear.app/trenchersai/issue/TRE-5366) | Sahil Gill | Done |
| F-094 | [TRE-5367](https://linear.app/trenchersai/issue/TRE-5367) | Sahil Gill | Todo |
| F-095 | [TRE-5368](https://linear.app/trenchersai/issue/TRE-5368) | Sahil Gill | Todo |
| F-096 | [TRE-5369](https://linear.app/trenchersai/issue/TRE-5369) | Sahil Gill | Done |
| F-097 | [TRE-5370](https://linear.app/trenchersai/issue/TRE-5370) | Sahil Gill | Done |
| F-098 | [TRE-5371](https://linear.app/trenchersai/issue/TRE-5371) | Sahil Gill | Todo |
| F-099 | [TRE-5372](https://linear.app/trenchersai/issue/TRE-5372) | Anand (assigned 2026-10-23, already solved by st#3155) | In Progress, Done recommended |
| F-100 | [TRE-5373](https://linear.app/trenchersai/issue/TRE-5373) | Sahil Gill | Todo |
| F-101 | [TRE-5374](https://linear.app/trenchersai/issue/TRE-5374) | Sahil Gill | Done |
| F-102 | [TRE-5375](https://linear.app/trenchersai/issue/TRE-5375) | Sahil Gill | Done |
| F-103 | [TRE-5376](https://linear.app/trenchersai/issue/TRE-5376) | Sahil Gill | Done |
| F-104 | [TRE-5377](https://linear.app/trenchersai/issue/TRE-5377) | Sahil Gill | Todo |
| F-105 | [TRE-5378](https://linear.app/trenchersai/issue/TRE-5378) | Sahil Gill | Todo |
| F-106 | [TRE-5379](https://linear.app/trenchersai/issue/TRE-5379) | Sahil Gill | Done |
| F-107 | [TRE-5380](https://linear.app/trenchersai/issue/TRE-5380) | Sahil Gill | Todo |
| F-108 | [TRE-5381](https://linear.app/trenchersai/issue/TRE-5381) | Sahil Gill | Todo |
| F-109 | [TRE-5382](https://linear.app/trenchersai/issue/TRE-5382) | Sahil Gill | Done |
| F-110 | [TRE-5383](https://linear.app/trenchersai/issue/TRE-5383) | Sahil Gill | Todo |
| F-111 | [TRE-5384](https://linear.app/trenchersai/issue/TRE-5384) | Sahil Gill | Todo |
| F-112 | [TRE-5385](https://linear.app/trenchersai/issue/TRE-5385) | Sahil Gill | Todo |
| F-113 | [TRE-5386](https://linear.app/trenchersai/issue/TRE-5386) | Sahil Gill | Todo |
| F-114 | [TRE-5387](https://linear.app/trenchersai/issue/TRE-5387) | Sahil Gill | Done |
| F-115 | [TRE-5388](https://linear.app/trenchersai/issue/TRE-5388) | Sahil Gill | Todo |
| F-116 | [TRE-5389](https://linear.app/trenchersai/issue/TRE-5389) | Sahil Gill | Done |
| F-117 | [TRE-5390](https://linear.app/trenchersai/issue/TRE-5390) | Sahil Gill | Todo |
| F-120 | [TRE-5391](https://linear.app/trenchersai/issue/TRE-5391) | Sahil Gill | Todo |
| F-121 | [TRE-5392](https://linear.app/trenchersai/issue/TRE-5392) | Sahil Gill | Todo |
| F-122 | [TRE-5393](https://linear.app/trenchersai/issue/TRE-5393) | Sahil Gill | Todo |
| F-123 | [TRE-5394](https://linear.app/trenchersai/issue/TRE-5394) | Sahil Gill | Todo |
| F-124 | [TRE-5395](https://linear.app/trenchersai/issue/TRE-5395) | Sahil Gill | Todo |
| F-125 | [TRE-5396](https://linear.app/trenchersai/issue/TRE-5396) | Sahil Gill | Done |
| F-126 | [TRE-5397](https://linear.app/trenchersai/issue/TRE-5397) | Sahil Gill | Todo |
| F-127 | [TRE-5398](https://linear.app/trenchersai/issue/TRE-5398) | Sahil Gill | Todo |
| F-128 | [TRE-5399](https://linear.app/trenchersai/issue/TRE-5399) | Sahil Gill | Todo |
| F-129 | [TRE-5400](https://linear.app/trenchersai/issue/TRE-5400) | Sahil Gill | Done |
| F-130 | [TRE-5401](https://linear.app/trenchersai/issue/TRE-5401) | Sahil Gill | Todo |
| F-131 | [TRE-5402](https://linear.app/trenchersai/issue/TRE-5402) | Sahil Gill | Todo |
| F-132 | [TRE-5403](https://linear.app/trenchersai/issue/TRE-5403) | Sahil Gill | Todo |
| F-133 | [TRE-5404](https://linear.app/trenchersai/issue/TRE-5404) | Sahil Gill | Todo |
| F-134 | [TRE-5405](https://linear.app/trenchersai/issue/TRE-5405) | Sahil Gill | Todo |
| F-135 | [TRE-5406](https://linear.app/trenchersai/issue/TRE-5406) | Sahil Gill | Todo |
| F-136 | [TRE-5407](https://linear.app/trenchersai/issue/TRE-5407) | Sahil Gill | Todo |
| F-137 | [TRE-5408](https://linear.app/trenchersai/issue/TRE-5408) | Sahil Gill | Todo |
| F-138 | [TRE-5409](https://linear.app/trenchersai/issue/TRE-5409) | Sahil Gill | Todo |
| F-229 | [TRE-5778](https://linear.app/trenchersai/issue/TRE-5778) | Sahil Gill | Todo |
| F-230 | [TRE-5779](https://linear.app/trenchersai/issue/TRE-5779) | Sahil Gill | Todo |
| OQ-S29 (open question, not a finding) | [TRE-5780](https://linear.app/trenchersai/issue/TRE-5780) | Sahil Gill | Todo |
| OQ-S30 (open question, not a finding) | [TRE-5781](https://linear.app/trenchersai/issue/TRE-5781) | Sahil Gill | Todo |
| F-176 | [TRE-5771](https://linear.app/trenchersai/issue/TRE-5771) | anand chaudhary | In Progress (created 2026-10-03, High, label Bug); fix PR [st#3037](https://github.com/TrenchersAI/solana-terminal/pull/3037) open → dev (redesigned to the Clock-sysvar slot clock, no hold), Greptile 5/5 + gate green on `470608646`, awaiting code-owner review |
| F-201 | [TRE-3437](https://linear.app/trenchersai/issue/TRE-3437) | (pre-existing issue, 2026-09-11) | Backlog |
| F-177 | [TRE-5783](https://linear.app/trenchersai/issue/TRE-5783/f-177-prod-redis-restarts-into-a-cap-smaller-than-its-own-dataset-the) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-178 | [TRE-5785](https://linear.app/trenchersai/issue/TRE-5785/f-178-helius-plan-credits-are-exhausted-25997-m-used-of-a-200-m-limit) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-179 | [TRE-5787](https://linear.app/trenchersai/issue/TRE-5787/f-179-the-clickhouse-counter-rebuild-times-out-1000-2400-times-a-day) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-180 | [TRE-5791](https://linear.app/trenchersai/issue/TRE-5791/f-180-alert-rules-in-prod-reference-metrics-that-do-not-exist-so-their) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-181 | [TRE-5793](https://linear.app/trenchersai/issue/TRE-5793/f-181-tempo-is-oom-killed-about-8-times-a-day-every-trace-that-spans-a) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-182 | [TRE-5796](https://linear.app/trenchersai/issue/TRE-5796/f-182-the-clickhouse-local-disk-fills-in-40-50-days-and-the-only-disk) | Anand (assigned 2026-10-23: st#3872 open, disk levers to decide) | In Progress (Medium, created 2026-10-03, sprint 11; st#3872 open 2026-10-23) |
| F-183 | [TRE-5797](https://linear.app/trenchersai/issue/TRE-5797/f-183-txs-undecodable-146-mib-is-rewritten-144162-times-a-day-45-gib) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-184 | [TRE-5800](https://linear.app/trenchersai/issue/TRE-5800/f-184-the-transfers-backfill-writes-into-39-day-old-partitions-that) | anand chaudhary | Done 2026-10-25 (owned by CH issue 9) (Low, created 2026-10-03, sprint 11) |
| F-185 | [TRE-5802](https://linear.app/trenchersai/issue/TRE-5802/f-185-a-candles-1s-part-expired-9-days-ago-cannot-be-dropped-because) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-186 | [TRE-5804](https://linear.app/trenchersai/issue/TRE-5804/f-186-the-k8s-drift-gate-is-red-on-every-run-and-excludes-the-data) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-187 | [TRE-5805](https://linear.app/trenchersai/issue/TRE-5805/f-187-the-ops-mcp-still-targets-the-deleted-trenchers-staging-aks) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-188 | [TRE-5808](https://linear.app/trenchersai/issue/TRE-5808/f-188-promtail-dropped-1414-log-lines-in-24-h-loki-was-oom-killed-once) | Anand (handed 2026-10-23 by batch 02: st#3871 open → dev, apply = helm hand step) | In Progress (Low, sprint 11) |
| F-189 | [TRE-5809](https://linear.app/trenchersai/issue/TRE-5809/f-189-st-botds-botsevents-publisher-lags-26-m-events-a-day-every-lag) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-190 | [TRE-5811](https://linear.app/trenchersai/issue/TRE-5811/f-190-a-paper-bot-configured-with-a-00001-sol-buy-records-zero-token) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-191 | [TRE-5813](https://linear.app/trenchersai/issue/TRE-5813/f-191-two-live-bots-have-stayed-running-for-12-16-days-with-a-balance) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-192 | [TRE-5815](https://linear.app/trenchersai/issue/TRE-5815/f-192-manual-swaps-for-privy-wallet-users-intermittently-fail-with) | Sahil Gill | Todo (Urgent, created 2026-10-03, sprint 11) |
| F-193 | [TRE-5817](https://linear.app/trenchersai/issue/TRE-5817/f-193-auto-tune-is-not-running-96-of-162-enabled-tuners-are-due-and) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-194 | [TRE-5819](https://linear.app/trenchersai/issue/TRE-5819/f-194-internalaimarketguardrails-returns-503-on-every-probe-642-in-24) | Anand (assigned 2026-10-23: needs hand step, CH `st_ai_ro` role) | In Progress (High, created 2026-10-03, sprint 11) |
| F-195 | [TRE-5820](https://linear.app/trenchersai/issue/TRE-5820/f-195-live-trade-funnel-325-tradefail-vs-217-tradeexecute-in-7-days) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-196 | [TRE-5824](https://linear.app/trenchersai/issue/TRE-5824/f-196-pumpswap-fills-larger-than-about-half-the-pool-are-priced) | Sahil Gill | Todo (Urgent, created 2026-10-03, sprint 11) |
| F-197 | [TRE-5826](https://linear.app/trenchersai/issue/TRE-5826/f-197-mint-price-summaryath-high-disagrees-with-the-served-candles-for) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-198 | [TRE-5828](https://linear.app/trenchersai/issue/TRE-5828/f-198-the-usd-market-cap-chart-converts-the-whole-history-with-one) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-199 | [TRE-5829](https://linear.app/trenchersai/issue/TRE-5829/f-199-the-api-bridge-rewrites-3percent-of-adjacent-1m-bar-opens-and) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-200 | [TRE-5832](https://linear.app/trenchersai/issue/TRE-5832/f-200-the-rewards-win-rate-counts-the-final-legs-pnl-not-the-round) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-202 | [TRE-5834](https://linear.app/trenchersai/issue/TRE-5834/f-202-hard-deleting-a-bot-cascades-away-its-trades-the-platform-fee) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-203 | [TRE-5835](https://linear.app/trenchersai/issue/TRE-5835/f-203-failed-but-landed-bot-transactions-are-never-charged-bot-tx) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-204 | [TRE-5784](https://linear.app/trenchersai/issue/TRE-5784/f-204-live-bots-including-archived-ones-hold-open-positions-on-tokens) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-205 | [TRE-5786](https://linear.app/trenchersai/issue/TRE-5786/f-205-seven-users-exist-twice-under-the-same-e-mail-with-two-different) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-206 | [TRE-5788](https://linear.app/trenchersai/issue/TRE-5788/f-206-806-of-the-latest-100k-bot-notifications-reference-a-bot-id-that) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-207 | [TRE-5789](https://linear.app/trenchersai/issue/TRE-5789/f-207-bot-engine-heartbeat-is-never-pruned-247-instance-rows-1-live) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-208 | [TRE-5790](https://linear.app/trenchersai/issue/TRE-5790/f-208-re-adopting-an-evicted-card-rewrites-its-identity) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-209 | [TRE-5795](https://linear.app/trenchersai/issue/TRE-5795/f-209-about-2400-traded-pumpfun-cards-still-show-the-fee-sharing) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-210 | [TRE-5798](https://linear.app/trenchersai/issue/TRE-5798/f-210-the-served-holder-top-10percent-for-cold-but-traded-tokens-is) | Sahil Gill | Todo (Urgent, created 2026-10-03, sprint 11) |
| F-211 | [TRE-5799](https://linear.app/trenchersai/issue/TRE-5799/f-211-the-durable-holder-book-sums-to-more-than-the-supply-on) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-212 | [TRE-5801](https://linear.app/trenchersai/issue/TRE-5801/f-212-holder-book-metasupply-raw-is-1000-low-for-128-traded-9-decimal) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-213 | [TRE-5803](https://linear.app/trenchersai/issue/TRE-5803/f-213-1098-mints-traded-in-the-last-24-h-have-no-token-card-row-at-all) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-214 | [TRE-5806](https://linear.app/trenchersai/issue/TRE-5806/f-214-card-supply-is-stale-on-burning-token-2022-graduates-market-cap) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-215 | [TRE-5807](https://linear.app/trenchersai/issue/TRE-5807/f-215-token-cardgraduated-and-pulsegraduations-disagree-in-both) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-216 | [TRE-5810](https://linear.app/trenchersai/issue/TRE-5810/f-216-pumpswap-transactions-with-three-or-more-fills-lose-every-fill) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-217 | [TRE-5812](https://linear.app/trenchersai/issue/TRE-5812/f-217-known-pool-non-dust-pumpswap-fills-vanish-from-both-trades-and) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-218 | [TRE-5814](https://linear.app/trenchersai/issue/TRE-5814/f-218-the-pumpswap-deferred-fill-parkreplay-is-effectively-dead-7) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-219 | [TRE-5816](https://linear.app/trenchersai/issue/TRE-5816/f-219-the-candles-backfill-ledger-insert-puts-todatetimeunix-inside-a) | Sahil Gill | Todo (Low, created 2026-10-03, sprint 11) |
| F-220 | [TRE-5818](https://linear.app/trenchersai/issue/TRE-5818/f-220-a-rakeback-claim-stuck-in-pending-blocks-that-users-claims) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-221 | [TRE-5821](https://linear.app/trenchersai/issue/TRE-5821/f-221-the-rakeback-payout-float-ran-dry-on-2026-09-28-and-9-claims) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-222 | [TRE-5822](https://linear.app/trenchersai/issue/TRE-5822/f-222-the-wallet-deposits-ledger-misstates-sol-movement-it-ignores) | Sahil Gill | Todo (Medium, created 2026-10-03, sprint 11) |
| F-223 | [TRE-5823](https://linear.app/trenchersai/issue/TRE-5823/f-223-manual-trade-positions-realise-dollar0-pnl-on-tokens-sold-that) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-224 | [TRE-5825](https://linear.app/trenchersai/issue/TRE-5825/f-224-wrapped-sol-bought-with-usdc-is-recorded-as-a-token-position) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-225 | [TRE-5827](https://linear.app/trenchersai/issue/TRE-5827/f-225-realized-pnl-in-usd-on-portfoliopositions-is-re-priced-at-todays) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-226 | [TRE-5830](https://linear.app/trenchersai/issue/TRE-5830/f-226-idle-cards-serve-frozen-5m-windows-for-minutes-the-board-shows) | Sahil Gill | Todo (Urgent, created 2026-10-03, sprint 11) |
| F-227 | [TRE-5831](https://linear.app/trenchersai/issue/TRE-5831/f-227-on-the-pumpswap-path-the-rolling-windows-record-only-the-netted) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |
| F-228 | [TRE-5833](https://linear.app/trenchersai/issue/TRE-5833/f-228-displayed-lifetime-counters-lose-increments-on-busy-cards-tx) | Sahil Gill | Todo (High, created 2026-10-03, sprint 11) |

---

### F-232 … F-236 · filed by issue 14, insider graph (TRE-7536), 2026-10-31

Found 2026-10-20 by the issue 14 research (`clickhouse-optimization/solving/14-insider-graph.md` §8, N1-N5; evidence in
`clickhouse-optimization/solving/evidence/14-insider-graph/`). Filed after Anand's go on 2026-10-31. F-232 (drifting funder of busy wallets,
S2) is fixed and proven in prod; F-234 and F-236 are fixed; F-233 is partial; F-235 is dead-code removal in the follow-ups PR. Fix PRs:
st#4097 (phase 1), st#4100 (phase 2), trenchers_fe#10472 ("unknown" in the UI). Readings: `solving/solved-todo-later.md` rows I14-M01..M11.

## Retracted hypotheses (never became findings; kept so nobody re-derives them)

### R-001 · "Venues sharing an `event_index` band collide and the writer silently drops a real trade" · RETRACTED 2026-09-24 · **RETRACTION OVERTURNED 2026-09-30: they do collide, see F-153**

Reasoned from parser code: several parsers number events from 0, and the dedup key is `(signature, event_index)`.
Wrong: `venue.rs:205` `EVENT_INDEX_BANDS` offsets each venue (DAMM v2 rows are stored at 12,000, not 0), and stored
data shows mixed-venue transactions in band-sharing venues intact (93 pump.fun+LaunchLab and 15 PumpSwap+LaunchLab
signatures with both rows, 24h). What survives is the hygiene risk recorded as F-042.

### R-002 · "The restart gap replay is blind (head = registry's own slot)" · RETRACTED 2026-09-24

Recorded briefly as F-054 from the boot log line `restart gap replay ... after_slot=449378062 head=449378062
gap_slots=0`. Reading the code (`persistence/clickhouse.rs` `stream_trades_after`, dev `ec2dc8c55`) shows `head` is a
probe of ClickHouse's max stored trade slot, and `after_slot` the registry snapshot slot. Both were 449,378,062 because
the old pod flushed everything up to that slot before exiting, so there was truly nothing in ClickHouse to replay. The
replay works as designed; it simply cannot recover rows that never reached ClickHouse (that hole is F-043/F-044).
Useful for fix-01: this replay already carries a new leader's registry from its snapshot slot up to the old pod's
last committed slot; only the stream resuming at `H + 1` is missing.


### R-003 · "The 2026-09-21 22:49 deploy broke DLMM storage" · RETRACTED 2026-09-25

Raised in Phase 2 because DLMM's last stored row (22:44) and `txs_undecodable`'s last row (22:48) both end at the
22:49:19Z deploy. Wrong for DLMM: 2026-09-20 had 0 DLMM rows all day BEFORE the deploy, DLMM only ever stored 1-2
tracked mints at a time, and every parsed DLMM fill in the last 24h is counted as refused or dust (see F-018 update).
The timing matched by coincidence. It still holds for `txs_undecodable` (F-083), which is a separate mechanism.


### R-004 · "Unknown-decimals rows put 1000x-wrong prices on the chart" · RETRACTED 2026-09-26

Reasoned from F-085: a 9-decimal DAMM v2 token's `token_decimals = 0` rows priced with the fallback 6 compute to
0.0000026 SOL vs the real ~0.0027. Wrong for candles: `pulse.candles_1m` for `zinc155…` over the same minutes stores
0.00261-0.00265 SOL, consistent with its correctly labelled trades. The candle MV prices those rows from another basis,
not from the fallback width. F-085 stands at the data level; other consumers are unverified.

---

### R-006 · Fifteen Phase 3 items removed from the findings list · RETRACTED 2026-09-30 (Anand: "only write true findings")

F-128, F-129, F-130, F-131, F-133, F-134, F-135, F-136, F-137, F-138, F-140, F-141, F-142, F-143, F-144 were written on 2026-09-29
from observations whose claim was not shown to be a defect: code facts presented as causes (F-128), counters never investigated
(F-129, F-130, F-134), an observation with no defect shown (F-131), a caveat of another finding (F-133, folded into F-123), a ledger
typo already corrected (F-135), a single unverified mint (F-136), guesses (F-137, F-143), comment wording (F-138), a hypothesis
with 0 of 600 cases found (F-140), intended design documented in the code (F-141, F-142), and a field not shown to matter (F-144).
The open questions among them are kept in `03-state.md` §10 (open unknowns). **These IDs are retired and never reused.** The
pre-removal file is saved at the session scratchpad `FINDINGS.before-retract.md`.

- (2026-10-02, reliability plan W3.1) `pulse.candle_repair_queue`: of 13,596 rows in state `done`, **13,378 have `attempts = 0`**; 1,799 `failed` (days 09-22..09-30), 993 `queued` (all day 20261002). UNKNOWN whether `done` with no attempt means "verified clean" or "skipped". Read the state machine before calling it a defect.
- (2026-10-02, reliability plan W1.0) F24 "pre-warm inert at cap" NOT re-verified today (grep inconclusive); re-read `plan_prewarm` before W1 design.
- (2026-10-02) G4 `rt_canary_tape_rows_total{missing}` doubled 09-28 → 10-02 (0.18 % → 0.37 % / 24 h, 3,687 of 1,001,506). Cause unknown; first cut = correlate with deploys (W2.1).
## Open questions (not findings yet; each blocks a decision)

| # | Question | Why it matters | How to answer |
|---|---|---|---|
| Q-1 | ~~Can one Helius key hold TWO live LaserStream subscriptions at once?~~ **ANSWERED 2026-09-24: YES** (see F-050) | A warm-standby deploy depends on it | Answered from prod data + plan, no test needed |
| Q-2 | Does node `aks-dataarm8-…005` have room for two 26 GiB indexer pods? | A surge rollout needs both pods up together | `kubectl describe node` allocatable vs requests |
| Q-3 | Why did `pulse.watermark.last_slot` freeze at 442,293,660 while `updated_at` keeps moving? | Any replacement cursor must not freeze the same way (F-044) | Read the gap-heal cursor code on dev + its logs |
| Q-4 | Where does live lose the ~2.2% of real trades (F-045): Helius delivery, filter swaps (F-016), parser gaps, dropped queues? | Decides which fix removes the residual | T5 + T17 once live; per-venue split of J7 inserts **(ANSWERED for the bulk 2026-09-24: F-045 re-split; residual ~0.04% still UNKNOWN)** |
| Q-5 | How is a silently dead LaserStream noticed, and how long can one sit silent? | **ANSWERED 2026-09-24 (Step 9, st#2713):** before #2713 nothing detected a silent-but-open stream (SDK h2 keepalive 30s/5s only catches a dead transport; its gRPC ping never checks the pong; A, B and the tee had no idle timer), so recovery waited on the server, possibly forever. An A-only silence paged only via CanaryMintsStale (~7 min, INFERRED). Prod: one ~50s silence on both streams 09-23 14:59Z, unlogged, unalerted, self-recovered (1 in 14 days). See F-061..F-065 | #2713: 90s stream-A idle resubscribe, per-stream silence alerts, tee keepalive |

### R-005 · "stonkfun has zero graduation detection" (handoff) · RETRACTED 2026-09-26

Detection works: 1,289 stonkfun graduations in 7 days are in `pulse.graduations`, stored under venue `raydium_launchpad`
(the LaunchLab arm hard-codes it; F-091). What IS missing is everything after graduation (F-096).

---

### Not yet proven, from the 2026-10-03 live-data sweep (each has a measurement in TELEMETRY.md)

- **OQ-S1** Do the ~26 M/day events dropped by the st-botd publisher lag (F-189) include FACTS (`bot_trade_opened/closed`, `bot_error`) or only state ticks? No pre-broadcast counter exists → T58.
- **OQ-S2** `POST /bots/{id}/start` is refused 4 times in 5 (24 h: 422 = 82, 400 = 13, 200 = 22; PostHog `bot:start` 155/7 d). Real users (audit `action=start`), but the 422 body is not logged, so it is unknown whether these are legitimate refusals or a bug → T59. **→ SETTLED 2026-10-03 (round 2):** CONFIRMED, NOT a defect: all 82 × 422 in 24 h are `MissingRequired` from `enforce_required_start` (`routes/bots.rs:3734`, `:328-341`; `bots_create_rejected_total{reason="start_incomplete_config"}` = 82.17 = the 422 count): the no-defaults acknowledgement gate on bots created half-configured. The 19 × 400 (`AppError::Validation`: wallet not ready / no SOL / bad expected-state / invalid archived→restore) have no reason split; T59 kept for the 400s only.
- **OQ-S3** 9,134 `CANNOT_PARSE_INPUT_ASSERTION_FAILED` errors in ClickHouse `system.errors` (last 2026-10-02 17:49:40Z, text `expected ',' before: 'toDateTime(1790963380), 3, 22484490)'`) with no matching `query_log` row for any user in 7 d: the writer/session is unidentifiable from outside → T74. **→ SETTLED 2026-10-03 (round 2):** CONFIRMED, benign: writer = `candle_backfill.rs:2024-2034` `ledger_insert_sql` (`… done_at …) VALUES (…, toDateTime({version}), …)`); ClickHouse's Values fast path throws CANNOT_PARSE_INPUT_ASSERTION_FAILED on the function call, counts it in `system.errors`, then re-parses the field as an expression (`input_format_values_interpret_expressions = 1`), so the INSERT succeeds (query_log: QueryFinish, exception_code 0 at 17:49:40). 1,428 ledger INSERTs 09-27..10-02 ≈ 250/day × 38 days ≈ 9,134. Filed as F-219 (S4).
- **OQ-S4** `helius_rpc_429_total`, `bot_buy_blocking_ungrounded_fallback_total`, `st_api_order_fact_steps_total` are absent from prod Prometheus; lazy counters, so absence may mean never incremented, or the alerts on them (`HeliusRpc429Elevated`, `RealtimeFactPersistFailures`) are inert (F-180) → T54.
- **OQ-S5** Does Helius hard-cap at 100% of plan credits or bill overage, and at what rate (F-178)? → T55 (check with Helius).
- **OQ-S6** Which producer emits the 100 MB+ Tempo traces that OOM-kill it (F-181)? → T56.
- **OQ-S7** Were the owners of the F-190/F-191 bots notified (`bot_notifications`)? Every query hit the ops proxy's 5 s limit (likely no `bot_id` index); unverified.
- **OQ-S8** Three support complaints not yet verifiable against data: "last trade didn't execute though it went over 1.25x" (09-27), "23 completed positions vs 628 completed trades" (09-26), AI paper funding "Is it done / Nothing" (10-02); a 10-01 complaint quotes `POST /bots/{id}/wallet/sweep` shown to an end user (string absent from fe and st-api, likely st-ai prose).
- **OQ-S9** 232 PumpSwap pools (9,599 sells in 1 h) have `virtual_sol_reserves = 0` on EVERY row ("pre-tail payloads", `pump_swap.rs:2659`). If those pools carry V on chain, all their prices are low by V/S. One chain check settles it → T62. **→ SETTLED 2026-10-03 (round 2):** REFUTED. All-zero-V pools are truly V-less (3/3 chain checks reproduce the vault delta with plain constant product; pool account V field = 0). F-196 narrowed to V > 0 pools failing the band.
- **OQ-S10** Whether the live card price (`registry::handle_pumpswap_trade`, comment at `st-indexerd.rs:28005-28007` "same math") shares the F-196 vet and therefore the same wrong price on pool-sized fills; not read. **→ SETTLED 2026-10-03 (round 2):** CONFIRMED. Card price and ClickHouse row share `effective_quote_reserve()`; see F-196.
- **OQ-S11** Raydium CPMM pre/post 0.1-0.5% systematic mismatch (F-199): which side carries the fee basis.
- **OQ-S12** 19 bots have `allocated_lamports < 0` (17 paper, min −176.19 SOL on an active running paper bot `8022c6…` with spend limit 10 SOL; 2 live archived, −0.792 / −0.0097 SOL). Writers `repo_bots.rs:2392` / `:2827` add deltas guarded by free balance, not allocation, so withdrawing realized profit drives it negative. Intended semantics unknown; whether the per-user paper pool is inflated → T64.
- **OQ-S13** 6 `meteora_damm_v2_native` snapshots with dev% > top10% (F-212): is "creator" the pool funder, so dev% is the LP share? → T66.
- **OQ-S14** Who writes the 627 nil-UUID `bot_id` notifications (F-206)? Not found under `Uuid::nil()`. **→ SETTLED 2026-10-03 (round 2):** CONFIRMED. Writer = `bot_id_of` nil fallback for BotBuysPaused/BotBuysResumed; see F-206.
- **OQ-S15** How many bots were hard-deleted historically (F-202)? No tombstone exists to count; whether `b37bde…` was live (fee ledger loss) or paper.
- **OQ-S16** Whether the F-210 `largest` snapshot rows were wrong at write time or only went stale (no historical chain read); whether archived bots' open positions (F-204) are surfaced in portfolio / deployed-SOL caps (`bot_deployed_sol` view, `bot_reconciliation.rs:304`); `/portfolio` `user_positions` (596 rows, USD avg cost) not yet reconciled against `bot_trades`; ipfs.io availability from the indexer's egress IP (the sweep's HEAD sample was rate-limited 24/40). **→ SETTLED 2026-10-03 (round 2):** PARTLY: the F-210 'copied stale' reading is REFUTED (rows right at write time; see F-210 corrected mechanism). The archived-bots / `user_positions` / ipfs.io parts stay open.
- **OQ-S17** Which NOT_APPLIED / `counted: false` exit in `handle_pumpswap_trade_outcome` drops the 3rd+ fill of a PumpSwap bundle (F-216) and the ~3% of single known-pool fills (F-217)? Candidates: `is_stale_price_commit` in `commit_card_inner`, stale dust (`:18557`). No reason-labelled counter exists → T70.
- **OQ-S18** `post_price_sol = 0` on 100% of pump.fun curve rows (1,144,413 today) and `pre_price_sol = 0` on 69% (793,173); raydium_clmm pre = 0 on 47-63%; damm_v1 both 0 on all 248 rows (`st-indexerd.rs:15020 curve_ohlc`, test `:41852` asserts post == 0). The candle MV recomputes from reserves, so the chart is unaffected; which OTHER readers (`candle_backfill.rs:5389-5418` selects both) depend on them is unknown. If any, S3.
- **OQ-S19** `pumpswap_sell` has 42,222 more rows than signatures today vs 629 for `pumpswap_buy`; sample shows same-trader sell+buy arbitrage pairs, not duplicates; not investigated further.
- **OQ-S20** Why pool `CeWCrR…` (`vSVrJJ…pump`, a pump.fun graduate) was unrouted at slot 452,876,000 (F-218): evicted card (F-122/F-132) vs never adopted; `evicted_markets` not checked.
- **OQ-S21** What drains the rakeback payout / treasury wallet `6T9pikWU…` (0.0012 SOL at 2026-09-28 22:03Z, 1.24 SOL now), and does `record_rakeback_float` have an alert (F-221)? Why did claim 610 hang (pod restart vs RPC hang vs client disconnect cancelling the handler; F-220)? No server log checked.
- **OQ-S22** 54 oversold `user_positions` WITH buys (e.g. 88,416 extra tokens sold on `Hos282xm…`): source of the extra tokens (transfer in vs unrecorded fill) unknown (F-223).
- **OQ-S23** Portfolio snapshots value token positions only (`portfolio_snapshot.rs value_positions` sums `amount × price`, no SOL balance): 45,069 of 90,141 `wallet = 'all'` rows in 7 d are $0, 65 of 138 snapshotted users all-zero. Whether the FE labels this series "portfolio value" (then wrong for SOL holders) is unchecked → T72.
- **OQ-S24** Points totals cannot be re-derived: no per-trade points log; 106 users have Σ `bot_points` ≠ `trading_gold` (manual points + cascaded rows mixed); leaderboard ordering/ties (Redis sorted set) unchecked.
- **OQ-S25** `WARN rollup and raw counter rebuilds disagree; the raw tuple is applied` fired 4 times in 10 min; for `6iAj2oyw…` the rollup is exactly +2 buys / +718,040,720 lamports on five consecutive rebuilds (07:46-09:04), others +1/+1/+1/+6 (`XsueG8Bt…`): `mint_daily` carries extra rows. **→ This is F-072 re-observed** (rollup disagrees with raw for ~2-3% of mints); annotated there.
- **OQ-S26** DAMM v2 card price differs from the last trade's `post_price_sol` on rugged pools at the same last trade (`EknU…` 7.15e-12 vs 5.37e-12 = 33%; `7a2f…` 5%); `last_slot` ahead of `last_trade_at` on `HNjB…` (09:03:43 vs slot ~09:04:28). Not traced.
- **OQ-S27** Whether bot signals (`SignalsStateCore`) read the same frozen card windows as F-226 (then bots act on stale 5m activity); whether `top10_pct` 99.72 on `4wLQLmne…` (205 holders, 1,213 SOL liquidity, 137 traders) that keeps it off every board (`HARD_TOP10_MAX_PCT` 90, `discover.rs:168`) counts the pool vault as a holder (F-210/F-211 lane).
- **OQ-S28** Not done in this sweep: live room `trades`/`stats` WebSocket frames vs stored rows (only `ws_room_seq_gap_total` = 0 and `st_indexer_room_bar_rejected_total` = 27 were read); the st-api `/tokens/*` layer on `api.trenchers.ai` (no DNS from the investigation host); whether the prod image carries the 2026-09-27 oldest-due sweep change.
- **OQ-S29** (added 2026-10-03 by the prod re-verification of F-095 / F-113) Token cards differ between the old and the new pod at every planned cutover: 99-123 of 180 sampled cards (`st_indexer_cutover_card_divergence` 99/115/119/123/121/107 on the 6 transferred cutovers 2026-10-01..02, prod `200010ba4`). Cause unknown: not attributed to F-095 (replay paths ran, no double-apply) or F-113 (slot pins installed before join); nothing is shown wrong yet, since the sample may compare cards that are still moving at N. Settle: at the next cutover dump the sampled cards field by field on both pods at N and diff them (which fields, by how much, and whether they converge by N+k) → T38.
- **OQ-S30** (added 2026-10-03 by the prod re-verification of F-012) Crash resume (`ST_RESUME_FROM_FRONTIER=1`) is switched on in prod (one crash so far, 2026-09-29 18:01Z, resumed from the frontier and its 152-slot band healed), but the three `fix-01-restart-and-heal.md` checks under "Step 5, before turning ST_RESUME_FROM_FRONTIER on" were never done. (1) Does botd drop stale signals from replayed trades (same exposure on the handover path)? Settle: read botd's signal intake for a slot/age guard and replay one band on a test env while watching bot entries. (2) Is the 150-slot margin enough against real cross-producer flush skew? Settle: measure the spread between producers' committed slots at each frontier write over a week (T20/T21) and compare with 150. (3) After an anchored boot, do mid-life reconnect bands stay non-exact (pump.fun can double-apply within one slot)? Settle: after the next crash, count duplicate keys and card double-applies inside the margin band (T9, T13).
- **OQ-S31** (added 2026-10-23 by batch 04, F-032/T10) Staging's `tee_sink_seq_gap_frames_total` cannot detect loss while `ST_TEE_SAMPLE_BPS<10000`: the client suppresses forward-jump counting for a sampled sink (`tee/client.rs:264`, `&& !sampled`) because the server's `seq` is source-wide (`tee/server.rs:160-175` NOTE). Not a finding today: the source has exactly two drop paths and both are counted (`tee_frames_dropped_total{consumer,reason}`). Settles with the wire change the server NOTE names (per-sink seq or a `sampled` flag) or by reading only the source counter for sampled sinks.
- **OQ-S32** (added 2026-10-23 by batch 04, F-041/T13) The first post-restart trades batch is judged by the boot band only (`flushed_max_slot == 0` → `before_first_flush`, `persistence/clickhouse.rs:21160`); a catch_up row in that batch would go in unjudged and be caught only by issue 1's daily reconcile. 0 rows over 5 boots (T13 `unjudged{lane!="live",reason="before_first_flush"}`). Settles: read T13 after each future boot; if > 0, arm the committed filter from the boot watermark instead of the first flush.
- **OQ-S33** (added 2026-10-23 by batch 04, F-005/T8) 62 live `bot_trades.trigger_slot`s in 459,864,162..459,996,873 (10-21 ~20:00Z..10-22 10:22Z) were not checked against skipped slots (public RPC `getBlocks` timed out 7 times); the other 1,197 of 1,259 are all non-skipped. Settles: re-run the T7 join against ClickHouse `ingest_breaks` / slot audit once the ops MCP read-only token is fixed, or against the chain again.
- **OQ-S34** (added 2026-10-23 by batch 04, F-005/T8; product decision for Anand) Heartbeat exits (18 of 855 live sells, 2.1 %: stop_loss/exit_tier/dev_dump re-armed on the 2 s heartbeat, plus the heartbeat-only timers stale_profit/dead_token/max_hold_time) record no trigger because `PoolState` (`bot_decision.rs:51`) keeps no last-frame slot/signature. Options: keep NULL as designed (T8 means "the frame that fired"), or add last-applied-frame fields and stamp them (changes T8's meaning; `bot_engine.rs` is held by st#3793/3639/3634/3651/3598 today).
- **OQ-S35** (added 2026-10-23 by batch 04, found while building F-063) `StIndexerdStalled` (Loki, events_5s=0 across 10m, "Pulse feed is dead") is severity critical with NO `pager` label, so the slowest all-dead fallback never calls anyone; `tier: app` routes to Slack/ops only. Not a verified defect yet (may be intended since CanaryMintsStale pages at ~7m); settles by reading the routing intent with Anand. **2026-10-24: Anand chose to page.** PR [st#3919](https://github.com/TrenchersAI/solana-terminal/pull/3919) → dev adds `pager: call` to `StIndexerdStalled` (`k8s/frankfurt/monitoring/loki-alerts.yaml`, comment states the one-extra-call trade-off) + the `MONITORING.md` row; label only, no expression change; pre-push Greptile 5/5; label `no-regression-test` (no LogQL test harness). **Merged to dev 2026-10-25 02:56:22Z (c07338d61) by Anand; branch + worktree removed; apply pending.** Applies via deploy-frankfurt's `kubectl apply -f k8s/frankfurt/monitoring/loki-alerts.yaml` or by hand; verify the live `loki-alert-rules` ConfigMap carries the label. Also: `StIndexerdVenueFeedFlatlined`'s doc comment (~L640 of `monitoring-alerts.yaml`) still says it is the only venue watch; `ALERTS.md` lists neither rule.

## Carried over from the handoff (found 2026-09-21 → 09-23, NOT re-verified in this program yet)

Source: `HANDOFF.md` §5. Each keeps its handoff wording until a phase re-checks it and gives it an F-ID.

| Handoff finding | Class | Phase to verify |
|---|---|---|
| ~~`target_dex` is guessed from the instruction version; ~49/day `v1` labelled raydium actually PumpSwap, ~27/day `v2` wrong~~ → **F-091** (v1 part confirmed at 74/day; v2 part not reproduced) | drifted logic | 2 |
| ~~stonkfun has zero graduation detection~~ → **R-005** (retracted; detection works) | coverage never built | 2 |
| ~~Tokens go permanently stale after graduation~~ → **F-096** for the LaunchLab family only (2.3% have post-graduation trades); pump.fun v2 100%, DBC 94.3% | coverage never built | 2 |
| Decimals often guessed (`token_decimals_known = 0`, source `unknown`) | drifted logic | 2 |
| Room cap 2,000 pinned at 100% for > 1 week; ~113 evictions/hour; 1,002 tokens trade per 5 min | configuration | 5 |
| Viewer refcount has no callers: "never evict a watched room" is fiction | fiction guarantee | 5 |
| WS subscriptions never reach the indexer; interest only via HTTP with a 600s TTL (indexer saw 29 viewed tokens) | fiction guarantee | 5/7 |
| Pre-warm inert at cap (`plan_prewarm` returns empty once full) | drifted logic | 5 |
| One token page fed by three independent transports (REST candles 2s, WS room, WS price) | design | 8 |
| `rt_subscriber_connected` reports the connection, not the subscription | lying observability | 6 |
| Client room-stall telemetry reads 0 while tokens are visibly stale | lying observability | 8 |
| 8 of 20 Redis channels carry zero traffic | unknown | 6 |
| Staging Redis `maxmemory` fix reverts on restart until st#2629 is applied by hand | configuration | ops |

---

## Access limitations hit during research (not findings; they limit what could be proven)

- Reading key **names** in secret `trenchers-secrets` (prod) was blocked by the permission classifier, so env
  values that come only from that secret were taken from boot logs instead.
- `kubectl exec` into the prod indexer (to list OS threads) was blocked, so thread counts come from code
  (`runtime.rs`) applied to the pod's CPU limit, not observation.
- Live WS frames are not stored anywhere, so what users saw can be proven from code only.

---

- **2026-10-03:** GlitchTip (owner of frontend exceptions since 09-18, when PostHog `capture_exceptions` was turned off, fe `src/lib/analytics.ts:341-345`) could not be read: no API token on disk and `kubectl exec glitchtip-pg-0 psql` is outside the read-only permission set. Top FE exception messages/pages are therefore NOT covered by the sweep. Hand step for Anand: a GlitchTip read token or a one-off psql export.

## Proposed telemetry (answers the UNKNOWN / INFERRED items; pending Anand's decision on rule #1)

> **Superseded (2026-09-25):** the telemetry catalogue now lives in `TELEMETRY.md` (T1–T24, with status per PR).
> Batch 2 (T6, T7, T13–T16) and T8 are being built from `telemetry-batch-2-handoff.md`. The list below is kept as history.

| # | Metric | Settles |
|---|---|---|
| T1 | Socket-arrival timestamp → `helius_delivery_ms`, `queue_dwell_ms`, per-lane `handler_ms` | F-024 |
| T2 | Handler busy seconds labelled by lane | F-021 |
| T3 | Per-mint ordering oracle → `mint_order_inversions_total` | F-020 |
| T4 | Slow-handler log (> 50ms: signature, lane, parser) + tokio runtime metrics | F-023 |
| T5 | BlockMeta slot-continuity counter, split "within 5s of a filter write" vs other | F-017 |
| T6 | Parsers invoked vs parsers matched per tx | F-022 |
| T7 | Skipped-slot audit: `getBlocks` vs stored slots → `phantom_skipped_slot_rows_total` | F-001, F-006 |
| T8 | `trigger_slot` / `trigger_signature` on every bot decision | F-005 |
| T9 | Duplicate-key sampler: `ix_name`, venue, lane and slot of the first N duplicate keys per hour, and whether the registry applied both | F-040, F-039 |
| T10 | Tee drops as counters on both ends: server `tee_frames_dropped_total{consumer,reason}`, sink `tee_seq_gap_frames_total` | F-031, F-033 |

Rules: measurement only (no behaviour change, atomics only on the hot path), and every series exists at zero
from boot so "no data" can never read as "healthy".
