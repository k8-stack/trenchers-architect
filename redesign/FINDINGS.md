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

**Code references** are at `solana-terminal` commit **`58625438f`** (what prod `st-indexerd` runs,
verified from the live pod image on 2026-09-23 and again on 2026-09-24).
**`dev` is far ahead of prod:** on 2026-09-24 `origin/dev` (`ec2dc8c55`) differed from `58625438f` by ~7,900 lines in
`laser.rs`, the ClickHouse writer, `metrics.rs` and `daemon_metrics.rs` alone. Every finding that telemetry or a fix
touches is re-checked on `dev` first (done for F-016, F-020, F-021, F-031, F-037, F-039: all still present on dev).

---

## Summary

| ID | Sev | Status | Phase | Finding |
|---|---|---|---|---|
| F-001 | S1 | CONFIRMED | 1 | ~370 phantom trades/day stored from forked-out (skipped) slots |
| F-002 | S1 | CONFIRMED | 1 | Phantom trades reach users live, bots, candles, daily stats and trader PnL; no commitment gate anywhere |
| F-003 | S1 | CONFIRMED | 1 | Paper bots opened positions on a trade that never happened (slot 449693763) |
| F-004 | S2 | INFERRED | 1 | Cluster of paper-bot exits in the 10s after phantom trades (22 vs 5 baseline) |
| F-005 | S3 | CONFIRMED | 1 | A live bot trade does not record which signal triggered it; fork impact on real money cannot be audited |
| F-006 | S3 | CONFIRMED | 1 | J7 phantom recount is structurally blind to skipped slots |
| F-007 | S3 | CONFIRMED | 1 | J1 slot audit reports forked slots as "missing rows" (the opposite of the truth) |
| F-008 | S3 | CONFIRMED | 1 | Nothing ever closes an `ingest_breaks` row: 100% `open` over 7 days |
| F-009 | S2 | UNKNOWN | 1 | `recount_delta`: 6.81M expected vs 4.54M landed in 7 days, unexplained |
| F-010 | S2 | CONFIRMED | 1 | No LaserStream failover provider in prod |
| F-011 | S2 | CONFIRMED · fix MERGED to dev #2712 (2026-09-25; not in prod) | 1 | Every indexer deploy is a guaranteed ingest gap (`Recreate`, 1 replica) |
| F-012 | S2 | CONFIRMED · fix MERGED to dev #2712 (deploys) + #2724 (crashes, flag off) | 1 | `ST_RESUME_FROM_SLOT=0` pinned in prod (resume disabled); loss per restart not yet measured |
| F-013 | S2 | CONFIRMED | 1 | ft-1 consumes the prod tee through a hard-coded prod pod IP |
| F-014 | S3 | CONFIRMED | 1 | Staging (other image) and ft-1 depend on the prod tee; one prod rollout takes down all three |
| F-015 | S4 | CONFIRMED | 1 | `st-indexerd` exposed on a public Azure LoadBalancer; lockdown UNKNOWN |
| F-016 | S2 | CONFIRMED | 1 | Stream A is fully re-subscribed every 2s (~43k/day); the code claims the set "never flaps" |
| F-017 | S2 | UNKNOWN | 1 | Whether a full-replacement filter swap drops or duplicates frames |
| F-018 | S2 | INFERRED | 1→2 | DLMM (12.6M tx/day delivered) and DAMM v1 have stored zero trades since 2026-09-21 |
| F-019 | S3 | CONFIRMED | 1 | `pulse.trades.venue` is the token's brand, not the executing program |
| F-020 | S3 | CONFIRMED · **measured 2026-09-30 (T3): 61 live out-of-order fills in 6.65h (~9/h, 8.9e-6 of 6.85M live fills), 58 of them `multi_mint` (router, lane 0)** | 1 | Cross-lane reorder: the same token's trades can be applied out of order across two lanes (card price guarded by design; frequency unmeasured → T3) |
| F-021 | S4 | CONFIRMED | 1 | Lane 0 is a hotspot (all router/no-mint traffic pinned there) |
| F-022 | S4 | CONFIRMED · **measured in prod 2026-09-28 (T6)** | 1 | Every transaction runs all 17 venue parsers (not 13); no program-presence gate: ~1,248 tx/s x 17 = 21.2k parser calls/s, **96.7% find nothing** (20.5k/s `empty` vs 0.7k/s `matched`) |
| F-023 | S3 | UNKNOWN | 1 | Recurring ~500ms runtime stalls ("event loop lag: 1s tick overshot"); cause unknown |
| F-024 | S3 | CONFIRMED | 1 | Ingest lag (p99 11.5s, p99.9 54s) cannot be split into Helius vs us: no socket-arrival timestamp |
| F-025 | S4 | INFERRED | 1 | Protobuf decode runs on one recv task per stream: the first ceiling at higher volume |
| F-026 | S4 | CONFIRMED | 1 | Stale comments claim transactions are pinned to lane 0; they are hash-routed |
| F-027 | S3 | CONFIRMED | 1 | `trades.ingest_time` is ClickHouse batch-insert time (5s batches), unusable for ordering or latency |
| F-028 | S3 | CONFIRMED | 1→5 | Paper-sell rows store a non-slot number in `bot_trades.slot` |
| F-029 | S2 | CONFIRMED · **FIXED in prod 2026-09-27 16:48Z** by #2804 (not ours; F3 quote-base refusal) · residual: ~837k bad rows (30d) still in `pulse.trades` | 1→2 | Trades stored with a quote asset (USDC, USDT) as their TOKEN: not one row but 30k-90k/day (PumpSwap and DAMM v2), from at least 2026-08-29 until the fix |
| F-030 | S4 | INFERRED | 1 | Whole-DEX subscriptions (DLMM, Whirlpool) deliver millions of tx/day we mostly discard (~29% of Helius bill) |
| F-031 | S3 | CONFIRMED | 1 | Tee server drops frames silently when a sink's outbound channel is full: no log, no metric |
| F-032 | S2 | CONFIRMED | 1 | Staging lost ≥121,568 tee frames on 09-23 while prod logged zero drops |
| F-033 | S3 | CONFIRMED | 1 | Tee consumer gap/restart counters exist only in WARN logs; no metric, no alert |
| F-034 | S2 | CONFIRMED | 1 | The tee has no replay: every reconnect or drop is a permanent hole in staging/ft-1 (15 + 3 reconnects in 24h) |
| F-035 | S2 | INFERRED | 1 | Tee per-mint sampler forwards router txs whole, producing the partial cards it exists to prevent (dormant at 100%) |
| F-036 | S4 | CONFIRMED | 1 | Divergent hand-maintained quote-mint lists (tee allowlist has no USDT; lane router has it) |
| F-037 | S3 | INFERRED | 1→5 | Board publisher busy-spins (µs cadence WARN flood) when its shutdown watch sender is dropped |
| F-038 | S3 | UNKNOWN | 1 | Both tee sinks (staging + ft-1) disconnected at the same instant (09-23 14:45:20) with no prod restart |
| F-039 | S2 | CONFIRMED (code, re-checked at `0450a8009`) · effect UNMEASURED: T9 cannot separate it from F-153 (F-154) | 1→3 | The registry has no signature dedup: any duplicate delivery double-counts the card and double-emits to users and bots |
| F-040 | S2 | UNKNOWN → **largely explained 2026-09-30: cross-venue band collisions (F-153)**, 3 of 3 samples | 1 | ~1,000 duplicate trade keys/hour (up to 2.4k/h) reach the writer; origin unknown, so users/bots impact unknown |
| F-041 | S3 | INFERRED | 1→4 | The writer's 15-min dedup window is process memory: wiped on restart, so post-restart heal replays can double-fold the MVs |
| F-042 | S4 | CONFIRMED | 1→4 | `event_index` venue bands are hand-typed literals in 5 write paths, with 2 documented shared bands |
| F-043 | S2 | **FIXED for deploys** (prod 2026-09-25 13:54Z rolling handover: 0 slots lost, 7.3s pause; crash path = F-012, untested) | 1 | The 09-22 deploy lost a 256-slot hole (~13,000 trades); 40h later only 5 rows exist and no break row records it |
| F-044 | S2 | CONFIRMED · fix MERGED to dev #2724 | 1 | The durable watermark has been frozen at slot 442,293,660 since ≤09-09 (7.68M slots, ~35 days behind) while `updated_at` refreshes every sweep |
| F-045 | S2 | CONFIRMED · re-split: mostly policy (#2718), true loss ~0.04%; v1 blackout fix #2714 | 1 | Live misses ~2.2% of real (≥0.001 SOL) trades in an ordinary hour; only J7's one random hour/day is ever healed |
| F-046 | S2 | CONFIRMED · fix MERGED to dev #2718 (2026-09-25; not in prod) | 1→4 | Live and heal apply different dust rules: a healed hour gains ~40% more rows (94% sub-0.001 SOL), so aggregates differ between healed and unhealed hours |
| F-047 | S3 | CONFIRMED · fix MERGED to dev #2724 | 1 | Chain catch-up exhausts its budget every 30s sweep; its stale backlog (~140 visible / ~1,270 scope tokens) never shrinks |
| F-048 | S3 | UNKNOWN → cause found · fix MERGED to dev #2724 | 1→4 | Gap heal's counter-rebuild breaker keeps opening: "ClickHouse keeps failing the raise-only counter rebuild" |
| F-049 | S3 | UNKNOWN | 1 | Staging's indexer is unstable: 2 crashes (exit 1) in 47 min on 09-23 and 15 tee reconnects in 24h; cause undetermined |
| F-050 | S4 | CONFIRMED | 1 | The tee's design premise "one Helius endpoint permits exactly ONE live subscription" is false (prod runs 3 at once; plan allows 100) |
| F-051 | S4 | CONFIRMED | 1 | Helius credits over pace: 68.6M of 200M used, projected 211.8M this cycle; RPC (62M credits, 60.5M requests) is the spender, not LaserStream |
| F-052 | S4 | CONFIRMED | 1 | The indexer reserves ~2x what it uses (6 CPU / 26 GiB requested vs p99 3.0 CPU / peak 13.8 GiB), which is what blocks a second pod on its node |
| F-053 | S2 | **FIXED for deploys** (prod 2026-09-25 13:54Z rolling handover: 0 slots lost, 7.3s pause; crash path = F-012, untested) | 1 | 10 different indexer pods in 7 days: ~10 restarts/week, each a ~13k-trade hole (F-043), so ~130k trades/week lost to restarts alone |
| F-054 | — | **RETRACTED** | 1 | ~~The boot "restart gap replay" always computes a 0-slot gap~~ Wrong: its head is ClickHouse's max stored slot, and it worked as designed (see R-002) |
| F-055 | S3 | CONFIRMED · fix MERGED to dev #2712 (2026-09-25; not in prod) | 1 | A standby/leader-election mode already exists but a deploy can never use it (`Recreate`), and the old leader lets its lock EXPIRE instead of releasing it |
| F-056 | S4 | CONFIRMED | 1 | Room-ledger orphan-sweep test is flaky: shared process-global ledger under parallel tests |
| F-057 | S3 | CONFIRMED · FIXED, MERGED to dev #2712 (2026-09-25; not in prod) | 1 | A handover resume band refused CPMM card edges: the deploy window's CPMM trades reached ClickHouse but not the cards |
| F-058 | S2 | CONFIRMED · fix MERGED to dev #2724; historic backfill switched on for prod in #2741 | 1 | While the watermark's block-walk cursor is open no fresh gap is healed: 81 holes (27,590 slots) since 08-28 |
| F-059 | S2 | CONFIRMED (code) · fix MERGED to dev #2724 | 1 | Live loss floors at or above the watermark are consumed without effect: a live drop can be stepped over, never healed |
| F-060 | S4 | INFERRED | 1 | The sub-30-slot absorb misses routinely, causing needless small gRPC replays |
| F-061 | S2 | CONFIRMED · stream-A watchdog (#2697) + alerts (#2713) MERGED to dev (not in prod) | 1 | A silent-but-open LaserStream is never resubscribed (no idle watchdog on A, B or the tee); 50s silent stall in prod 09-23 |
| F-062 | S2 | CONFIRMED · fix MERGED to dev #2713 | 1 | HeliusStreamSilent sums all streams: a stream-A-only death does not page |
| F-063 | S3 | CONFIRMED · covered by #2713's per-stream alerts (MERGED to dev) | 1 | StIndexerdVenueFeedFlatlined cannot fire when every venue goes silent |
| F-064 | S3 | CONFIRMED · fix MERGED to dev #2713 | 1 | The tee consumer had no keepalive: a vanished source pod hangs it forever |
| F-065 | S3 | CONFIRMED · partly, #2713 MERGED to dev (alert only; #2697's watchdog is stream-A only) | 1 | Stream B has no dead-stream detector except 2h ClickHouse staleness |
| F-066 | S1 | CONFIRMED · fix **IN PROD 2026-09-26 10:37Z** (#2714 via #2778); no v1 graduation since the deploy yet to measure it on | 1 | v1 pump.fun graduates are blacked out on their own PumpSwap pool (159/234 v1 grads had 0 live rows in 3 days) |
| F-067 | S2 | CONFIRMED · code fix MERGED to dev #2724; historic rows not re-dated | 1→4 | gRPC replay healer stamps block_time = now() for non-pump venues: healed rows land in the wrong day/candle |
| F-068 | S2 | CONFIRMED · fix MERGED to dev #2724 | 1 | Helius "deployment restart" stream resets leave whole-slot holes only the daily J7 finds |
| F-069 | S3 | CONFIRMED | 1 | PumpSwap park-and-replay rescue is inert (4.3M parked, 2 replayed, 1.04B no-op retries) |
| F-070 | S4 | CONFIRMED · fix MERGED to dev #2724 (was #2717) | 1 | T12 handover-gap gauge read the highest stream slot, so a from_slot replay could show a phantom hole |
| F-071 | S3 | CONFIRMED | 1→4 | Old mints' full-history reads cannot finish (slot-ordered trades, old partitions on Blob): 405 mints never rebuilt in 24h |
| F-072 | S3 | CONFIRMED | 1→4 | Rollup disagrees with raw for ~2-3% of mints, recently written or not |
| F-073 | S4 | INFERRED | 1→4 | A requeued touched mint is re-stamped "written recently" every sweep |
| F-074 | S4 | CONFIRMED · resolved, #2724 MERGED to dev | 1 | #2708 and #2715 both add `PersistFrontier::confirmed_slot`: merging them breaks the build |
| F-075 | S4 | CONFIRMED · fix MERGED to dev #2724 | 1→4 | The legacy block walk spent ~99% of its work re-reading present data (45 holes / 6k slots in 676k) |
| F-076 | S2 | CONFIRMED (code) · fix MERGED to dev #2712 (2026-09-25; not in prod) | 1 | The legacy healer re-absorbs a loss floor near the tip in the same tick it regressed for it: the loss is never healed |
| F-077 | S3 | CONFIRMED (code) · fix MERGED to dev #2714 (2026-09-25; not in prod) | 1 | A venue-reconciler verdict read before a migration could land after it and overwrite the migration's venue |
| F-078 | S3 | CONFIRMED (code) · fix MERGED to dev #2740 + #2742 (5/5; not in prod) | 1 | The gap queue's read-back trusted a cached dust refusal after the writer had ACCEPTED a retry of the same key: a lost accepted copy marked the range healed over a missing trade |
| F-079 | S2 | **FIXED in prod 2026-09-26** (#2755: `absorb_refused` 276/h → 0; residual = F-088) | 4 | After the legacy cursor is gone, the 10s watermark tracker refuses every advance >= 30 slots (`GAP_HEAL_MIN_GAP_SLOTS`), about 10s of chain, so each 30s sweep queues the last ~110 slots as a `fresh_gap` and gRPC-replays the live stream continuously |
| F-080 | S3 | fix LIVE in prod 2026-09-26 (#2755; unverified until a non-zero restart gap heals); the 09-25 13:12Z open row needs a one-off resolve | 4 | The restart-gap heal confirmation expects every handed-off row to land, but the store rule refuses dust/side-pool/quarantined rows, so the row never confirms (`heal_unconfirmed`) and stays `open` although the data is present |
| F-081 | S3 | CONFIRMED | 2 | The decode-drift monitor watches only the 10 launchpads; PumpSwap, DAMM v1/v2, DLMM, Whirlpool and CPMM are excluded on a stale rationale, so a DEX decoder can go dark with no signal |
| F-082 | S3 | CONFIRMED | 1 (4.7) | X API has returned 402 Payment Required for ≥30 days: X stats frozen or absent on every card, the alert has fired all month into GlitchTip only (tier=app → Slack `null`) |
| F-083 | S3 | CONFIRMED (effect) · cause CONFIRMED in code · **fix MERGED to dev [st#2768](https://github.com/TrenchersAI/solana-terminal/pull/2768)** 2026-09-26 06:34Z (Greptile 5/5; task CI green incl. both new tests); **IN PROD 2026-09-26 10:37:52Z** (dev→main #2778, `d7ed6bd4b`): `txs_undecodable` receiving rows again (3 DBC windows / 12 txs 10:40-10:42Z; 166 older DBC windows landed at the swap, likely the old pod's shutdown drain); re-label FIXED after 24h of steady windows | 2 | The decode-drift quarantine `pulse.txs_undecodable` has received no INSERT since the 2026-09-21 22:49 deploy: its inserter is left out of the small-table force-flush, so forensic rows and parser-fix redrives never land |
| F-084 | S2 | CONFIRMED · T44 live (10 of 18 watched) | 2 | The program-upgrade watcher covers only the 10 launchpads (not PumpSwap, DAMM v1/v2, DLMM, Whirlpool, CPMM, Raydium v4/CLMM), and its CRITICAL upgrade alert is `tier: app` → Slack `null`: pump.fun's ~09-22 upgrade paged nobody |
| F-085 | S3 | CONFIRMED (data) · user impact UNKNOWN beyond candles · **T43 live: `unknown` now <0.01% of committed rows (513 in 12h, 471 of them gap_heal) vs ~1.7% when found**; `venue_model` 3.4% of live rows remains | 2 | 1.7% of stored trades (2.15M rows / 7d) carry `token_decimals = 0` (unknown sentinel), often for the same mint whose other rows carry its real width; consumers fall back to a hard-coded venue→decimals table (6, or 9 for boop/daos/printr/moonit/heaven), wrong for ~8% of DAMM v2 cases |

| F-086 | S4 | **auditability FIXED in prod 2026-09-26 10:37Z** (dev→main #2778, `d7ed6bd4b`; not our change) · residual CONFIRMED | 2 | LaunchLab non-SOL-quote trades stored a DERIVED SOL amount with no quote mint / raw quote amount (true on `3dfa8fa62`). Since the 10:37Z deploy rows carry `quote_mint`, `quote_amount_raw`, `quote_path`, `quote_trust`. Residual: 26 of 110 foreign-quote stonkfun rows in the first hour were priced at trust `outside` (thin or no book tier) |
| F-087 | S3 | CONFIRMED (chain + prod data) · **FIX VERIFIED IN PROD via T42** (#2830; 12h to 2026-09-30 07:00Z: 0 Mayhem trades priced on the 1B constant, 475k on the 2B floor) | 2 | pump.fun Mayhem-mode tokens mint **2B**, not 1B, but on-curve pump.fun cards default to the 1B constant: 5,220 mayhem tokens/day (44% of them, 292k trades, 35k SOL volume) show a market cap HALF the real one during their first 24h |
| F-088 | S3 | **FIXED in prod 2026-09-26 11:47Z** (#2779: `fresh_gap` 0 after deploy) | 4 | After #2755 the queue-mode sweep still measures the fresh gap against the RAW live tip while row 1 can only follow the durably flushed frontier: ~1 sweep in 4 queues ~43 slots as `fresh_gap` and replays it (~3% of the stream, was ~100% under F-079) |
| F-089 | S3 | **FIXED in prod** (#2779 + F-090's #2782/#2784): the walk runs every sweep and heals old-partition ranges | 4 | The gap queue heals ONE chunk per 30s sweep, newest first, so any steady replay-lane work starves the walk lane entirely (0 walk results in 21h; 617,109 slots incl. the 81 backfill holes untouched since 09-25 13:12Z); measured once it ran: ~3,000 slots/h, ~8.5 days for the backlog |
| F-090 | S3 | **FIXED in prod 2026-09-26 13:34Z** (#2782 + #2784): walk failures 33/17min → 0; parked chunks confirm and heal, no duplicate keys | 4 | Queue walk chunks on ranges older than 2 days never confirm: the one-shot writer barrier answers "not durable" while the rows sit in the old-partition lane (flush at 25k rows / 300s), and every retry re-sends ~200 rows the probe still calls missing; 33 failed / 2 healed in 17 min, no duplicates written |
| F-096 | S2 | CONFIRMED (chain + code + prod data) · **FIX VERIFIED IN PROD via T40c** (#2831; 12h to 2026-09-30 07:00Z: stonkfun 46 graduates, 46 `traded_1h`, 0 `dark_1h`) · metric T40 IN PR #2845 | 2 | **LaunchLab graduates go dark.** Every LaunchLab-family graduation (stonkfun, bonk, raydium_launchpad; ~190/day) migrates to a new Raydium CPMM pool that we never learn: the migrate event carries no pool, the pool is created with `InitializeWithPermission` (no parser handles it), and CPMM is not on the firehose. Only 13 of 567 graduates (2.3%) have ANY stored trade afterwards; on chain they keep trading (samples: 2,380 / 3,009 / >4,738 txs after graduation, 0 stored) |
| F-091 | S4 | CONFIRMED · brand part **fixed on dev #2831**; v1 `raydium` label unchanged · T41 live: 55 DBC graduates corrected damm_v2 → pumpswap in 12h (65 confirmed); no v1 `raydium` correction seen yet | 2 | `pulse.graduations` labels are wrong or lossy: pump.fun `v1` rows say `target_dex = raydium` but **518 of 518** (7d, 74/day) sit on PumpSwap; every LaunchLab-family graduation is stored as venue `raydium_launchpad` (1,289 of 1,330 are stonkfun), so brand is lost. `v2` → pumpswap is right (7,292 of 7,292) |
| F-092 | S4 | CONFIRMED (prod 2026-09-26) | 4 | `st_indexer_handover_pause_ms` understates the consumer freeze on a deploy: it starts at the old leader's handover RECORD, written after its drain, while ingest and publishing stop at SIGTERM. 13:34Z deploy: SIGTERM 13:34:33.397, record 34.781 (drain 1.38 s), new first frame 42.42: true freeze ~9.0 s vs `pause_ms=7610`. Fix (measurement): `last_publish_ms` in the handover/cutover record, T36 (`fix-01-pr2c-design.md`). **IN PR #2790** (2c-0): `st_indexer_handover_freeze_ms` |
| F-093 | S4 | **FIXED in dev 2026-09-26 17:38Z (#2793)** | 4 | The T15 stop flag that tells `shutdown` from `client_gone` in `tee_sink_disconnects_total` was a process-global static (`TEE_SERVER_STOPPING`), set when a `serve` stops and cleared only when the next `serve` starts. In prod this is harmless (one server per process). In tests, a server stopped by one test made another test's hung-up consumer count as `shutdown`: `should_count_a_consumer_that_hung_up_as_client_gone` flaked on dev CI (09-26, left 0 right 1, run 36250846376). #2791 merged a wrong explanation (subscribe race; Greptile 1/5). Fix: the flag is per server (`TeeService.stopping`), plus a regression test. Also noted: **F-090 is used twice** (walk-chunk barrier here, LaunchLab graduates by another session); refer to the LaunchLab one as F-090b until renumbered |
| F-094 | S4 | **FIXED in PR #2844** (2c-1, not merged) | 4 | The 2c-0 LaneBarrier gauge (`st_indexer_lane_blockmeta_slot{lane}`) advanced on a BlockMeta the handler never processed: `note_handler_call` updated it for every BlockMeta call, including one where the stream-A handler returned `Break` from its shutdown peek before touching the frame. Harmless as a gauge; wrong as P, which 2c-4 waits on and `indexer:progress` publishes (it would claim a slot applied that was not). Fix: the barrier (and the new LaneMark) advance only when the call returned `Continue` (`laser::note_lane_progress`) |
| F-095 | S4 | **handled in PR #2853** (2c-3, `feat/pr2c-3-join`, not merged): replayed AND measured (reconcile tail while shadowing + key-deduped takeover delta at the fallback; T38 `st_indexer_shadow_reconcile_rows_total`, `st_indexer_shadow_fallback_delta_rows`) · original: OPEN (design gap for 2c-3, found building 2c-1) | 4 | C (`committed_through`, the slot a 2c standby replays ClickHouse through before streaming from `C + 1`) cannot cover **parked PumpSwap fills**: a fill whose pool is not yet known is parked (`registry/pending_fills.rs`, TTL `ST_PUMPSWAP_DEFER_TTL_SECS` 120 s) and replayed with its ORIGINAL slot when the pool is learned, possibly after the lane's LaneMark for a later slot and so after C passed it. `pulse.trades` stays exact (the leader writes the row), but a standby that joined at C never applies it: one card-level divergence per such fill (T38's card fingerprint measures it). Clamping C below the oldest parked slot would pin C ~120 s behind (community pools park constantly), so 2c-1 does not; 2c-3 should either replay the CH delta `(C_join, N]` at go-live keyed by `DurableReplay` (skips shadow-applied keys) or accept and measure the divergence |

| F-097 | S3 | **fix built in PR #2846** (2c-2, `feat/pr2c-2-shadow`, not merged; design gap found building it) | 4 | The 2c design's output gating (§3.2) switches outputs by the FRAME being applied, but three handler outputs are DEFERRED past their frame and would have escaped it: (a) a PumpSwap fill parked for an unknown pool (`registry/pending_fills.rs`) is replayed from a LATER call's BlockMeta drain, so a fill parked in Shadow and replayed after go-live would write its `pulse.trades` row and publish its tape/room/wallet frames a second time (the old leader already did); (b) the live `pulse.transfers` arm buffers a slot's rows until that slot's BlockMeta, so a row buffered by a Shadow transaction could be released into the real writer by a later Live BlockMeta (only 2c-3's writer floor N would stop it); (c) an expired parked fill writes its `Unrouted` quarantine row through a process-global ClickHouse sink from whichever call drops it. §3.2's table also lists only handle-bearing `StreamAHandlerDeps` fields and misses the handle-less sinks: the quote book's `pulse.quote_price_log`, `pulse.holder_book_meta` (`holder_meta_sticky`), the holder stream's tx feed, lane marks, the slot-ledger expected-row note, the own-fill stamp and pro-trader note inside the trade funnel, and the DBC curve config's shared Redis mirror (written by a task `dbc_curve_params::enqueue` spawns). Fix: each parked fill carries `parked_in_shadow` (replay re-enters Shadow with every handle off, drop writes no row), the transfers arm buffers nothing in Shadow, and every handle-less site checks the mode (st-indexerd.md "fix-01 PR 2c-2") |
| F-098 | S4 | **fix built in PR #2846** (2c-2, latent; nothing publishes from a standby today) | 4 | `leader::fence_identity()` was registered only when the lock was WON, so on a standby it is `None`, which every fenced writer reads as the single-instance path: `fanout::live_fence` publishes UNFENCED, `candle_repair`'s `lease_held` answers true. Harmless today (no standby path publishes, candle repair starts after the lock), but the identity's own doc says bridges may start pre-lock and PR 2c-3 builds the frame path and bridges pre-lock, where one early publish would have gone out with no owner check. Fix: registered when contention starts (`run_until_leader`, before the first `SET NX`) |
| F-099 | **S2** | CONFIRMED · **measured in prod (T46, 12h to 2026-09-30 07:00Z)** | 2 | pump.fun and PumpSwap trades are read ONLY from transaction logs; on log-truncated transactions the `emit_cpi!` copies show **~70k trades/day never stored**: pump.fun 30,396 lost of 75,622 in 12h (40% of the trades in its truncated transactions, 9,644 tx), PumpSwap 4,667 of 49,699 (4,188 tx). The untruncated copy sits in the same transaction |
| F-100 | S3 | CONFIRMED (near-edge operation) · cause UNKNOWN · present on dev `b9c8a31d5` · metric T47 LIVE IN PROD since 2026-09-29 20:42Z (#2903) · **corrected 2026-09-29** | 3 | The indexer runs at ~90% of its 20 GiB limit with the card count flat at its 600k cap: working set 8.4 GB at boot → 17.3 GB at 20h (+0.18 GB/h) → **~18.2-18.3 GB, flat, from ~32h to 46h** (`memory.current` 19.43 GB = 0.905 of the limit, 1.5 points under the 0.92 hard tier). The pressure-scaled evictor holds it there: `emergency` evictions 41 → **306**. The 09-28 "~23h to the limit" was a linear extrapolation that did not hold (see section). Nothing sizes the per-mint side maps, so the growth cannot be attributed |
| F-101 | S2 | **fix built in PR #2853** (2c-3, `feat/pr2c-3-join`, not merged; design gap found building it) | 4 | Design §2.3 has the shadow subscribe "through the SAME `supervise_laserstream` the leader uses, band armed with `BootBand::arm_exact`". That supervisor's router writes PROCESS-GLOBAL socket state the leader owns: the resume floor (`resume::LAST_SEEN_SLOT` / `FIRST_SEEN_SLOT`), the slot-ledger socket leg (which seals `SlotExpected` rows), the reconnect-hole detector (`gap_queue`), T1/T5/T37 socket telemetry, and the process boot band. After a fallback takeover the leader's `from_slot` planner (`resume::plan_next`) anchors on `last_seen_slot` once it is non-zero, so it would have resubscribed from the shadow's TIP and silently skipped `(H, tip]`; `first_seen_slot > 0` would release the deferred lanes at once and corrupt T12's gap; an armed band stays "ever armed" (force-heal gating), and the shadow's socket leg would have sealed expected rows for slots the old leader owns. Fix: a shadow's router (`RouterSink.hold = Some`) touches none of them, never arms the band, and never calls `observe_stream_start` (st-indexerd.md "PR 2c-3") |
| F-102 | S3 | **fix built in PR #2853** (2c-3, design gap) | 4 | Design §2.6's abort row resumes the stream at `max(H, A) + 1` with `A` = the shadow's lane barrier. `A` is a MIN over lanes of handled BlockMeta: frames of slots `(A, S]` (S = the last slot the hold released) may already be partly applied, so `A + 1` would apply them twice on the cards (the registry has no signature dedup). And when `S > H` (the old leader lowered `H` below a loss), `(H, S]` is on the cards but maybe not in ClickHouse. Fix: coverage = `S` (the hold releases only a PREFIX of the socket order, and the lanes drain fully before the fold), resume at `max(H, S) + 1`, `(H, S]` handed to the healer (`shadow::fallback_loss_from`) |
| F-103 | S3 | **fix built in PR #2853** (2c-3, design gap; related to F-097) | 4 | PumpSwap fills parked in Shadow outlive a fallback takeover: their pool-learning frame may sit in the discarded hold (`(horizon, H]`), the old leader resolves and writes the row, the takeover delta applies it from ClickHouse (its key was never captured), and a later Live frame for the pool then replays the shadow's parked copy silenced: the fill counts twice on the card. Fix: the teardown drops every Shadow-parked fill (`PendingPumpswapFills::discard_shadow_parked`; today's handover never saw those frames either), counted on `st_indexer_shadow_parked_fills_discarded_total` |
| F-104 | S3 | OPEN (risk, unmeasured) · measure on ft-1 step 2 | 4 | A shadowing standby opens a SECOND stream-A LaserStream connection on the same Helius key (and a second handler fabric) beside the leader. The daemon's own wallet-tracking comment says two connections on one provider token trip its per-token throttle and starve both with `lagged` drops; stream B/T already add connections today, so it may be fine, but nobody measured stream A twice. It also doubles stream-A billed bytes for the overlap (prod: replicas 1 + maxSurge 1, so the deploy window; ft-1/staging with 2 replicas: continuous). With F-100 (leader at ~17 GB of a 20 GiB limit) two full registries on one 30.55 GiB node leave little room. Read on ft-1 step 2 (1 h shadow): leader T1 lag, `st_indexer_stream_resubscribes_total`, both pods' working set |
| F-105 | S3 | OPEN (approximation, measure on ft-1 step 3) | 4 | Design §2.4 step 6 wants each live bridge's `published_through` ordinal; no bridge has one (they publish from registry broadcasts through `LivePublishFence`). 2c-4 waits for a 25 ms quiet window of `last_live_publish_ms` (bound 200 ms). A `<= N` frame a bridge still holds after that is fenced out at the transfer: bounded consumer loss (never a double). Read: rt-canary tape loss around N on ft-1; per-bridge ordinals are 2c-5 if it shows any |
| F-106 | S2 | **fix built in PR [#2894](https://github.com/TrenchersAI/solana-terminal/pull/2894)** (2c-5a, `feat/pr2c-5a-prelock`, not merged) · freeze < 1 s to be proven on ft-1 step 3 (`post_transfer_boot`, `handover_freeze_ms`) · original: OPEN (design gap; 2c-5) | 4 | 2c-3 moved only four frame-path objects pre-lock (enrichers, DBC resolver, MC reconciler); the leader's writer, bridges, deps, snapshot task and filter manager are still built AFTER the lock. So the 2c-4 go-live in place happens after the new leader's post-lock boot (T12 `leader_boot`, 3.9 s on 09-27 incl. schema ensure 1.2 s and takeover delta, which 2c-4 skips), and frames above N wait in the hold for it. Expected freeze ~3-6 s (vs ~9 s today, F-092), not the design's 0.55-0.75 s. Fix = the rest of §3.1 (construct pre-lock, output held until Live) |
| F-107 | S2 | **fix built in PR #2862** (2c-4, design correction; not merged) | 4 | Design §2.6 row "no ack / barrier timeout" clears the lane gate and ceiling on abort. That doubles rows: frames above N skipped during steps 2-4 lower H to <= N, and once the gate is cleared the old pod's drain applies (and writes) queued frames above them, which the successor re-delivers from H + 1. 2c-4 keeps the gate and ceiling at N on abort (the pod is shutting down anyway) and caps the handover slot at N (`abort_handover_slot`) |
| F-108 | S3 | **fix built in PR #2862** (2c-4, not merged) | 4 | The 3 s cutover lock (§2.4 step 1) is undone by any heartbeat refresh (PX 30 s every 5 s), and the protocol's own bounds (ack 300 ms + barrier 2.2 s at K=1 + mark 200 + bridge 200) exceed 3 s, so the lock could lapse before the transfer. 2c-4: a heartbeat PX override (`set_lock_ttl_override(3000)`) plus an owner-checked keepalive every 500 ms while the driver waits; the abort restores the lease |
| F-109 | S2 | **fix built in PR #2862** (2c-4, not merged) | 4 | During the old leader's barrier its lane barrier (P) runs past N (skipped BlockMeta above N still advance it) and `indexer:progress` publishes it, so a shadow's horizon would release frames above N in Shadow (they are the successor's Live frames). 2c-4 caps the hold's horizon at N at the ack (`CutoverHold::freeze_at`, refuses if already past N) |
| F-110 | S3 | **fix built in PR [#2892](https://github.com/TrenchersAI/solana-terminal/pull/2892)** (2c-5b, not merged) | 4 | No pending-ClickHouse-migration check before offering (design §3.1 "`schema_pending=false`", outcome `aborted_schema` reserved at 0). A cutover to a binary that carries new DDL runs it (schema ensure, post-lock) while the old pod's writer still drains `<= N`. **Fix (2c-5b):** the standby advertises a static schema identity in its `indexer:shadow` beat (build-time hash of `migrations/clickhouse/*` + production `persistence/clickhouse.rs`, comments/whitespace ignored, plus its `CH_*`/candle/PnL/ClickHouse-URL env); the old leader offers only on an equal identity AND its own ensure settled, else `aborted_schema` + today's path. Not the exact Verify-vs-`pulse.schema_fingerprint` check: a Verify pass on a standby is not read-only (`resolve_pin_proposal` INSERTs a missing slot pin). Conservative: any production edit to `clickhouse.rs` costs that deploy today's freeze. Residue: hand-applied live schema drift with identical binaries is not seen. With the fix no manual `ST_CUTOVER_2C=0` is needed for a migration deploy |
| F-111 | S3 | **fix built in PR #2864** (2c-4 review follow-up; not merged) | 4 | Design §2.4's offer rule `held_from <= P + 1` and the ack check `held_from <= N + 1` refuse a healthy shadow whenever the chain skipped the next slot (no frame carries a skipped slot, so the oldest held frame is N + 2): a spurious not-offered/abort on a few percent of deploys. Contiguity is already guaranteed (the shadow never resubscribes; `shadowing` + `reconnects == 0`). `held_from` kept as telemetry only |
| F-112 | S2 | CONFIRMED (prod, rt-canary `st-rt-canary-6b44665dd5-tmxcz`, 27 h) | 5 | **A fresh subscribe loses the first ~15-45 s of a mint's trades.** Every row the live tape lost in 27 h was lost in the first two tape checks after the canary rotated onto a new mint, never in steady state. Prod counters: `rt_canary_tape_checks_total` complete **61,739** / truncated **2,336** / skipped 270 / error 0 / **missing 85**, and `rt_canary_tape_rows_total` checked **1,269,730** / **missing 2,278** (0.179%). Truncated is NOT the source: `main.rs:702` classifies `missing` ahead of `truncated`, and the unverifiable stretch is clipped out (`window.start = vouch`, `main.rs:676-679`) before counting, so all 2,278 rows were lost inside a window the canary could verify - genuine loss, not bookkeeping. Shape: rotation logs at `:49:04` hourly, misses only ever at `:49:34` and `:49:49` (4 h sample: 17:49 and 18:49 rotations, 8 episodes, 4 of them **100% missing** - `checked:22 missing:22`, `7/7`, `12/12`, `40/40` - the 15 s-later recheck partial - `93/91`, `21/20`, `32/30`, `31/23` - then clean until the next rotation). The indexer HAS the rows (the canary compares against them); the room/tape does not deliver them to a client that has just subscribed. **INFERRED (not proven): a real user opening a token page loses the same opening seconds of tape, silently - the tape simply starts late, no error is shown.** Plausibly the same subscribe-does-not-reach-the-indexer / room-not-yet-live gap as the interest-routing findings. Measurement to settle it: a subscribe-to-first-frame histogram plus rows-delivered-vs-indexed in the first 60 s of a subscription (T48, **IN PR [st#2876](https://github.com/TrenchersAI/solana-terminal/pull/2876)**, Greptile 5/5 + CI green on `ece468b64`, 2026-09-28; awaiting code-owner approval) |
| F-113 | S3 | CONFIRMED (code; prod pin present: `pulse.ingest_pins` `pumpswap_raw_index_from_slot = 450826000`) · **fix built in PR #2894** (2c-5a, not merged) | 4 | **A shadow standby keys trades without the ClickHouse slot pins.** The pins (`EVENT_INDEX_BAND_CUTOVER`, `PUMPSWAP_RAW_INDEX_CUTOVER`) are process-wide OnceLocks installed only by `ensure_schema`, which a standby never ran before 2c-5a (the held writer skips it). A shadow therefore numbered PumpSwap fills by their kept position (and LaunchLab / DAMM v1 by the legacy bands, if that pin is ever set) while the rows the old leader wrote use the pinned numbering. The shadow captures its applied trade keys for dedup, and both the F-095 reconcile tail (every 15 s while shadowing) and the 2c-3 fallback takeover delta dedup by key, so a PumpSwap fill whose kept and raw positions differ (a tx with an unpriced or unproven fill before a kept one) is applied TWICE on the shadow's card, and survives into the new leader's registry at a cutover (card divergence, T38). Fix: the pre-lock schema pass runs on every shadow and installs the pins; the join waits for it (`ShadowCtl::pins_resolved`). Frequency of such txs: UNKNOWN (measure: `st_indexer_cutover_card_divergence` before/after on ft-1) |
| F-114 | S3 | CONFIRMED (code) · **fix built in PR #2894** (2c-5a, not merged) | 4 | **2c-4's go-live waited up to 500 ms on the consumer freeze for the card-divergence measurement, and always the full 500 ms when slot N was skipped.** `measure_card_divergence` ran BEFORE `hold.go_live(N)` and polled until the shadow's lane barrier reached N; a skipped N has no BlockMeta, so the barrier can pass N only on BlockMeta(N + 1), which the hold keeps above N until the go-live: a guaranteed 500 ms of freeze on every cutover at a skipped slot (a few percent of slots), for a measurement. Fix: target the top of the released prefix when it is below N, bound 20 ms (`CARD_DIVERGENCE_WAIT_MAX`) |
| F-115 | S3 | INFERRED (code) · **mitigated in PR #2894** (2c-5a, not merged) (residual when the prep's seed failed) | 4 | **2c-4's new leader can issue holder-book versions below the old pod's in-flight ones.** The holder counter is a plain monotonic counter seeded from the persisted `max(ver)`. On today's handover the new leader seeds after the old one drained; after a 2c-4 transfer it seeds right away while the old pod is still draining rows stamped by its own counter, so a row the old writer lands after the read can outrank (or collide with) a version the new leader stamps for the same mint, and ReplacingMergeTree keeps the wrong one. Token-card versions are epoch-composed and safe. Fix: the pre-lock seed puts the counter `PRELOCK_HOLDER_VER_MARGIN` (2^34) above the persisted max, re-seeded at the ack. Residual: a prep whose seed failed falls back to the unmargined seed |
| F-116 | S4 | CONFIRMED (code) · **fix built in PR #2894** (2c-5a, not merged) | 4 | 2c-4's go-live joined the shadow driver task BEFORE releasing the hold: a Redis call in flight in the driver (progress read or heartbeat, each bounded at seconds) sat on the consumer freeze. The driver is now stopped before and joined after `hold.go_live(N)` (once live the hold ignores the horizon the driver sets) |
| F-117 | S4 | OPEN (risk, unmeasured) | 4 | The leader's boot spawns a one-shot "first warm oracle" `recompute_all_cards()` that fires on its first 500 ms tick when SOL/USD is already known, which after a cutover is always (the shadow had the price): a full-registry recompute starts on the ingest runtime at the go-live, concurrent with the held-frame apply. Read on ft-1 step 3: `phase_ms{phase="held_apply"}` against the ~50-150 ms budget; if it overruns, defer that task behind the first live publish |
| F-120 | S3 | CONFIRMED (prod, 3 days, 5 deploys) | 4 | **The OLD pod's T36 counters are unobservable in Prometheus.** It counts its cutover outcome (`aborted_*`, `transferred`, `new_died`) and the old-side `st_indexer_cutover_phase_ms` seconds before it exits, and st-indexerd is scraped every 30 s, so its last increments are almost never scraped. Proof on today's path, which has the same shape: `max_over_time(st_indexer_handover_total{namespace="trenchers",outcome=~"released\|written"}[3d])` = **0 on all 5 old pods** (`6d565b8b79-7m87k`, `879d695b8-cnqsq`, `8f7554b69-phh2v`, `77d4f88b57-qt6j2`, `84db8bd9d9-sl82w`), though each wrote and released a handover. So `IndexerCutoverNotTransferred` reliably sees only the new pod's `old_died`. 2c-5b adds Loki twins on the old pod's own outcome line (`IndexerCutoverNotTransferredLog`, `IndexerCutoverNewLeaderDiedLog`) and the runbook reads old-side phases from logs. Real fix (not built): stamp the outcome and phases into the `indexer:cutover` record (already has `transfer_ms`, `drained_ms`) and have the NEW pod export them, or a `preStop`/final-scrape pause |
| F-121 | S3 | CONFIRMED (repo manifests) · blocks ft-1 steps 2-4 | 4 | **The ft template cannot run a cutover as spawned.** `k8s/testing/tenant/ft-extras.yaml` st-indexerd is `Recreate` / replicas 1 (no standby beside a leader), its ingest is the tee by ConfigMap (a tee consumer is never offered, design §6), ft-1 was last deployed from `anand/ws-v2` (no 2c code), and the data node (D4ps_v6, ~15 GiB usable) is sized for ONE indexer: requests clickhouse 7 Gi + st-indexerd 3.5 Gi + redis 1 Gi = 11.5 Gi, a second indexer adds 3.5 Gi (15 Gi, at the ceiling; limits 5 Gi each exceed it) and a full-firehose shadow on direct Helius doubles ingest CPU (F-104). A `CH_READ_ONLY` borrower tenant never advances C, so its standby cannot join (expected from the join rule, not measured). Before ft-1 step 2: own ClickHouse, `ST_INGEST_SOURCE=helius`, strategy patched to RollingUpdate (or replicas 2), and a larger data SKU or a smaller CH request. Staging has the same Recreate / tee blockers |

| F-122 | S3 | CONFIRMED (prod cards vs ClickHouse, 2026-09-29) · present on dev `b9c8a31d5` (dev #2858 fixes the AGE only) · metric T49 IN PR #2915 | 3 | **An evicted card that trades again comes back with its market history at zero, and big histories are not rebuilt.** ~4,300 PumpSwap re-adoptions/day (`st_indexer_prior_existence_total{decision="readopted"}` 8,302 in 46.5h). The card is rebuilt from ONE fill (`tx_count 0`, `total_volume_sol 0`, `ath None`); identity comes back from `pulse.token_card`, counters and ATH do not. Of 13 re-adopted 1.5-2.5h earlier: 7 already evicted again, **5 still read `tx_count = 1`** against 3,485-78,050 real trades (e.g. `CXwc…pump`: card 1 trade / 0.005 SOL, ClickHouse 78,050 / 67,964 SOL, ATH = current MC), 1 repaired (a 152-trade history). The requested trade backfill is an RPC walk capped at 60 txs (`TRADE_BACKFILL_TX_BUDGET=60`) |
| F-123 | S3 | CONFIRMED (disagreement) · which side is right UNKNOWN · compare-only, nothing heals or alerts | 3 | **The card's holder count disagrees with the durable holder book by more than 10% on 39% of comparisons** (`st_indexer_holder_durable_count_divergence_total`, 46.5h: agree 3,467 · within 10% 59,504 · diverged 39,749). The check exists (`holder_reconciler.rs:812-826`, visible cards only) but is a soak signal for a future PR: no alert, no repair, no record of which mints. Caveat: a card whose live count is 0 is counted as diverged (`holder_reconciler.rs:821-825`), so part of the 39% may be "no live count yet" rather than disagreement |
| F-124 | S4 | CONFIRMED (code; one size live) · present on dev `b9c8a31d5` | 3 | **Seven registry maps have no removal path and grow for the life of the process**: `bc_pda_cache`, `pumpswap_pools`, `pumpswap_pool_orientation`, `canonical_ps_pool_cache`, `proven_pumpswap_pools`, `closed_mints`, and since prod `0bd5c35d0` (2026-09-29, F-096 fix) `cpmm_graduation_pools` (`registry/mod.rs`, inserts only). The one sized live: `pumpswap_pools` 45,097 at 20h → 55,647 at 46.5h (~+400/h). Small per entry (~100 B), so a cost, not the F-100 cause; bounded today only by restarts |
| F-125 | S3 | CONFIRMED · metric T47 LIVE IN PROD since 2026-09-29 20:42Z (#2903) | 3 | **The in-RAM state is almost unsized**: 3 of ~30 long-lived registry structures have a Prometheus size metric (`card_count`, `durable_known_mints`, `cards_migrated`); the three column sizes exist only in the 5s `ingest health` log line; `windows`, `signals`, the holder ledger and every side map have none. So F-100 (memory near the limit with cards flat) cannot be attributed, and the paged-set-vs-cap margin (03-state §11, A-1) is invisible to alerts |
| F-126 | S3 | CONFIRMED (code: no merge rule, no check) · frequency UNKNOWN · present on dev `b9c8a31d5` · metric T50 IN PR #2915 | 3 | **Card fields written by several writers resolve by last commit wins, and nothing checks the result.** Every writer clones the card, mutates the clone and puts the whole card back; the commit door re-merges counters, ATH, metadata, quote, anchor, market, fees and a few badges from the stored card, but NOT the price group (price, MC, reserves, liquidity, bonding %; protected only against a CREATE rebuild), `tier2.holder_count`/`top10`, `lp_burned`, `mint_revoked`, `freeze_revoked`, `dex_paid`, `total_fees_sol`, `tradeable_liquidity_sol`. For the price group alone there are at least 5 writers (live trade, `recompute_all_cards` on every SOL/USD move over all 600k cards, `flush_window_vols`, `handle_metadata`, `set_dex_real_supply`); a stale clone lands an older price beside a newer anchor and a visible card publishes it. The code accepts this as "self-healing on the next trade"; an idle token never gets one |
| F-127 | S3 | CONFIRMED (code + metrics) · present on dev `b9c8a31d5` | 3 | **The card's trade counters, volume and ATH are never compared with `pulse.trades`.** The only correction, `set_cumulative_counters` (`registry/mod.rs:11155`, one caller `trade_backfill.rs:4731`), is raise-only, runs only for mints a backfill was asked for, and counts nothing about the gap it closed. So a card can disagree with ClickHouse indefinitely with no signal (F-122 is one measured case: 1 vs 78,050 trades) |
| F-132 | S3 | CONFIRMED (7 of 13 sampled mints) | 3 | A token whose card is evicted reads back with NO market data: `GET /pulse/token/{mint}` for 7 evicted re-adoptees returned `tx_count`, `ath_market_cap_usd`, `history_complete` = null (cold card from `pulse.token_card`, which holds identity only), although `pulse.trades` holds 259-17,546 of their trades |
| F-139 | S3 | CONFIRMED (ClickHouse + T41) · present on dev | 3 | **About half of DBC graduates trade on PumpSwap, but `pulse.graduations` says `meteora_damm_v2` for all of them, and the durable row is never corrected.** DBC graduations, 3h to 2026-09-29 ~19:15Z: 207 with no PumpSwap pool (155,574 DAMM/other pool trades, 0 PumpSwap) vs **193 with a PumpSwap pool (250,846 PumpSwap trades, 1,120 other)**. The RAM card is re-pointed later by the venue reconciler (T41, F-091 row: 55-68 corrections `damm_v2 → pumpswap`); the ClickHouse graduation row keeps the wrong target. Phase 2's "DBC → damm_v2 98.4% correct" measured whether a DAMM v2 pool EXISTS, not where the token trades |
| F-145 | S3 | CONFIRMED (prod: index vs rebuild from the same cards) · mechanism INFERRED (code) · present on dev `7ecaf8cca` · metric T51 IN PR #2915 | 3 | **The Final Stretch column index fills with ghost entries: 99.6% of it was stale before the 09-29 deploy.** The old pod's `final_stretch_by_progress` grew 696 (1h) → 31,025 (49h, ~600/h, never falling); the new pod rebuilt it from the SAME cards with the same filing rule (phase FinalStretch, < 7 days) and got **126**. Cause in code: an index entry is keyed `(bonding %, mint)` with no mint → key map, and every move removes using the card's CURRENT %; a dust trade changes a FinalStretch card's % without re-keying (`note_dust_trade`, `registry/mod.rs:10109-10114`), so the next trade's or the graduation's remove misses and the old entry stays. Ghosts count as "paged" (never evictable) and are read by the holder reconciler's visible set; the served About-to-Migrate page dedups |
| F-146 | S2 | **ROOT CAUSE FOUND, fix in PR #2911** (task CI green; prod 2026-09-29 18:00Z deploy, `IndexerPublishStalled` paged) | 4 | A failed leader-lock release at a deploy costs ~38 s of no pulse instead of ~4-8 s. SIGTERM 18:00:00.94; the old pod's drain took 6.6 s (5 s of it waiting on the `candle repair worker` lane, aborted); then `release_with_record` returned false (`leader lock no longer ours (expired or taken) or Redis failed: no handover record written, the lock lapses by TTL`, 18:00:07.59). The lock was NOT expired (TTL 30 s, heartbeat stopped at 18:00:00.96) and was not taken (the new pod got it only at ~18:00:26 by TTL expiry), so the script itself failed: a Redis error or its 2 s timeout. **Which one is unknown: the code folds every failure into one bool and logs none of them.** **Root cause (2026-09-30):** the heartbeat shared the handle's redis-rs `ConnectionManager`; Redis restarted 09-27 21:10Z, the heartbeat's refresh saw the broken pipe first, and `ConnectionManager::reconnect` spawns the new connection (and its I/O driver) with `tokio::spawn` on the CURRENT runtime = the heartbeat's private runtime (redis 0.27.6 `aio/connection_manager.rs` `reconnect` → `Runtime::spawn`). That runtime is dropped when the heartbeat stops at shutdown, so the release 7 s later ran on a dead connection, and its single attempt failed. Every pod that saw one Redis blip was exposed; so was the 2c cutover transfer (same connection, after the heartbeat stops). The successor then read `decision=Absent`, crash-resumed from a 27 s-old live frontier, went live 18:00:39 (152 slots healed by 18:01:14, 38 rows inserted; no data loss). Redis was at 95.4% of its 2.0 GB maxmemory (noeviction) at the time, 97% now and rising ~1%/day (not proven as the cause). Fix: log the release failure reason (not_owner / redis_error / timeout); retry the script; on failure still PEXPIRE our own lock to ~1 s so the standby is not held for the full 30 s TTL; bound the shutdown lanes (candle repair) so the drain stays short. The 2c cutover path does not cover this (flags were off) |
| F-147 | S3 | CONFIRMED (prod logs + ClickHouse) · cause UNKNOWN · present on dev | 3 | **The ClickHouse counter rebuild gives up on some mints, so their card counters stay stale indefinitely.** Prod `0bd5c35d0` logs `trade backfill: counter rebuild persistently failing (history too large for the per-query memory budget); backing off exponentially; counters stay stale ... fails=3 next_retry_secs=1200` for **15 distinct mints in 2.7h** after boot. The message blames size, but the failing set includes a 1-day-old mint with 6,370 trades (`HKCX…pump`) beside 13,171 / 289,687 / 534,259 (`pulse.mint_daily`). This is the repair F-122 and F-127 depend on |
| F-148 | S2 | CONFIRMED (prod Redis read-only + Prometheus + code) · present on dev · **MITIGATED live 2026-09-29** (limit 5Gi in place + `maxmemory` 2600mb → 74.7%; persist PR #2916; not fixed: fix-02 steps 2-4) | 3 | **Prod Redis is 97.7% full and rising ~1.5 points/day; the registry mirror is 73% of it and the full-Redis path cannot shrink it.** `redis-0` 2026-09-29 ~20:55Z: `used_memory` 2,048,153,184 / `maxmemory` 2,097,152,000, policy **`noeviction`**; `registry:snapshot` 600,039 fields / 952 MB + `registry:ledger` 599,890 fields / 483 MB (no TTL). Errors since the Redis restart 47h earlier: `OOM` 62, `EXECABORT` 519. Weekly trend 0.80 → 0.977. When a snapshot write fails, `evicted_drain_gate` (`persistence/snapshot.rs:1257`) stops the HDEL of evicted cards by design, so a full Redis stops the only deletes that free space (staging reached this and crash-looped, per a parallel session's note). The leader lock, handover record, fence and every pub/sub channel share this Redis. The container limit is 3584Mi, but Redis enforces its own `--maxmemory 2000mb`; the gap is fork headroom for `--save 900 1` RDB snapshots |
| F-149 | S3 | CONFIRMED (prod, one read-only command) | 3 | Prod `redis-0` has **no password on the default user**: `redis-cli -a … AUTH` answers "AUTH <password> called without any password configured for the default user". Anything that reaches the pod can read or write the registry mirror, the leader lock and the fence keys. (Out of Phase 3 scope; recorded because it was verified.) |
| F-150 | S2 | CONFIRMED (pod status) | 3 | **Prod Redis was OOM-killed on 2026-09-27 21:10:53Z** (`redis-0` container `lastState.terminated.reason=OOMKilled`, exit 137). Its 7-day peak working set was 3.72 GB against the 3584Mi (3.76 GB) limit with `maxmemory` 2000mb: the data plus the RDB fork's copy-on-write (last save 245 MB, 13 s, a save every ~4 min) plus write cache and client buffers. An OOM kill drops every key written since the last RDB save (up to 15 min), the leader lock and all pub/sub subscribers at once. Limit raised to 5Gi on 2026-09-29 (F-148) |
| F-151 | S2 | CONFIRMED (prod boot log + ClickHouse + code) · present on dev `697ffd30b` | 3 | **After every restart the ClickHouse replay drops every trade except pump.fun curve trades, so cards miss the deploy window's PumpSwap, DAMM, DBC, LaunchLab, CPMM and Orca trades.** `replay_gap_trade` (`bin/st-indexerd.rs` at `955303912`, dev `:294`) returns false when `creator` does not parse as an address, and `pulse.trades.creator` is empty for every decoder except the pump.fun curve. The 2026-09-29 20:42Z boot replayed 19,958 rows from snapshot slot 451,752,295: applied 3,617, on card 2,662, **skipped 13,679**; the same slot range in ClickHouse has 15,756 empty-`creator` rows (PumpSwap 8,543, DAMM 3,117, DBC 1,239, LaunchLab 981, CPMM 564, Orca 275, other 1,037) and 4,202 pump.fun curve rows (0 empty). The counter is logged as `skipped` beside a comment saying it "should never happen" |
| F-152 | S2 | **CONFIRMED, fix built** (`fix/f152-standby-index`; prod 2026-09-29 22:42Z, first flags-on deploy) | 4 | The old leader never finds a shadowing standby, so every 2c deploy falls back to today's handover (`aborted_no_standby`). Prod 22:42Z: the standby joined Shadow at 22:42:34 and wrote 36 heartbeats with 0 errors (`st_indexer_shadow_heartbeat_total`), yet the old leader logged `no standby ... why=NoneShadowing standbys=0` at SIGTERM (22:42:41). Cause (`cutover::read_standbys`): `SCAN MATCH indexer:shadow:* COUNT 100` for at most 16 iterations covers ~1.6k keys; prod Redis db0 holds ~360k keys, so the one beat key is found ~0.4% of the time. Harmless (safe fallback: freeze 3.2 s, gap 0) but the cutover can never run. Fix: the beat script also `SADD`s the id to `indexer:standbys` (PX 60 s, not under the `indexer:shadow:` prefix so an old SCAN leader never GETs it); `read_standbys` reads `SMEMBERS` + one GET per member and prunes members whose beat expired. Real-Redis test with 5k noise keys |
| F-153 | S2 | CONFIRMED (chain + ClickHouse + T9 + code) · fix built with a slot cutover (`event_index_band_cutover_slot` 452,000,000, pinned 2026-09-29 18:00Z, not yet reached) · rows before it stay lost | 3 | **Shared `event_index` bands drop real trades from `pulse.trades`.** pump.fun, PumpSwap and LaunchLab all number into band 0 (and DAMM v1 shares CPMM's 14,000), so a transaction with legs on two of them gives two different trades one `(slot, signature, event_index)` key and the writer's dedup keeps only the first. T9 `live>live` counted **244 in 6.65h (~37/h)** on pod `…vvljl`; 3 of 3 sampled keys checked on chain were two distinct trades (e.g. `2vAGH3…`: PumpSwap `BuyExactQuoteIn` + LaunchLab `BuyExactIn`, only the LaunchLab row stored). The code measured ~13k such legs/day on 2026-09-23. Overturns R-001 |
| F-154 | S3 | CONFIRMED (3 of 3 samples) | 3 | **T9 mislabels band collisions as registry double-applies.** Its log says "live>live means the registry applied the fill twice", but the checked `live>live` keys were two different fills that the registry applied correctly once each; the writer dropped one. So T9 cannot separate a true double-apply (F-039) from a collision (F-153), and F-039's effect on cards is still unmeasured |
| F-155 | S4 | CONFIRMED (1 token traced) · cause UNKNOWN | 3 | **A card's rolling windows (1h/6h/24h buy, sell and volume vitals) can disagree with `pulse.trades` while its lifetime counters agree, and nothing compares them.** Traced token `FWgY…pump` (born 2026-09-29 22:01, whole history 3,860 trades): lifetime `tx_count` 3,861 = ClickHouse 3,860 + create, buys/sells/volume exact; but the 24h window (the token's whole life) reads 2,208 buys / 1,645 sells / 2,286.23 SOL vs ClickHouse 2,209 / 1,651 / 2,288.09 (7 trades, 1.86 SOL short), and the 6h window 2 buys / 3 sells / 1.34 SOL short; 1h exact. The counter rebuild (`set_cumulative_counters`, which ran for this mint at 00:13:30) repairs the lifetime counters only |
| F-156 | S3 | INFERRED (code at `0450a8009` + dev `9da79ce2d`) · channel-full not observed on pod `…vvljl` (live `writer_send_failed` 0 of 5.94M) | 4 (storage) | **Token births and graduations handed to the ClickHouse writer are dropped silently when its channel is full.** 28 producer sites discard the `try_send` result (`let _ = tx.try_send(WriterEvent::Create|Graduate|Trade(..))`), including the LIVE pump.fun create and migrate handlers (`bin/st-indexerd.rs:10399`, `:10514`) and the seven-day backfill's trades (`seven_day_backfill.rs:2497`, `:3074`; `BACKFILL_7D=1` in prod). A live TRADE that fails the send is counted (`writer_send_failed`); these are not counted or logged, and the writer channel's depth has no gauge. The writer's module doc promises "every drop is counted + WARN-logged, loss is never silent" (`persistence/clickhouse.rs:16-26`). |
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

Next free ID: **F-168** (F-113..F-117 used by PR 2c-5a; F-118..F-119 still reserved for it; F-159..F-166 filed 2026-09-30 by the independent ClickHouse review; F-167 filed 2026-10-01 by the final-architecture re-verification).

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

### F-009 · `recount_delta` magnitude unexplained · S2 · UNKNOWN → largely explained by F-046 + F-045

Same query as F-008: `recount_delta` expected 6,809,520 vs landed 4,540,742 (7 days, 469 breaks), a 67% ratio.
**2026-09-24:** the J7 re-ingest of one hour shows the same ~60–67% ratio, and the gap is mostly dust the live path
does not store (F-046) plus ~2% real live loss (F-045). Kept open until T17 separates the two continuously.

---

**Note 2026-09-24:** `recount_delta` still counts dust as loss: J7's count-only lane does not apply the store rule yet
(follow-up to st#2718).

### F-010 · No stream failover provider · S2 · CONFIRMED

Code supports a fallback (`laser.rs:560`, `LASERSTREAM_FALLBACK_ENDPOINT` + `_API_KEY`). Prod boot log
2026-09-22 12:25:45: `WARN stream-A has a SINGLE provider; set LASERSTREAM_FALLBACK_ENDPOINT + LASERSTREAM_FALLBACK_API_KEY to arm failover`.
Endpoint in use: `https://laserstream-mainnet-fra.helius-rpc.com` (boot log 12:24:48). A Helius Frankfurt
problem stops prod, staging and ft-1 together (F-014).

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

### F-016 · Stream A re-subscribes every 2 seconds · S2 · CONFIRMED

The filter manager (`st-indexerd.rs:~14868`) sends a full-replacement `SubscribeRequest` whenever any dynamic
set changes. The quote-mint set (`quote_prices.rs:735`, `wanted_sorted`) changes almost every tick
(logged `quote_mints=33..42`; gauge `quote_price_subscribed_assets=54`), because demand decay drops entries at
zero and re-adds them on the next trade. The doc comment on that function claims a stable set that "never flaps".
Loki, 2026-09-23 13:43:53 → 13:49:49: **178 `LaserStream filter update written` in 356s = every 2.0s ≈ 43k/day.**

### F-017 · Filter-swap safety unknown · S2 · UNKNOWN

Nothing measures whether a full-replacement swap drops or duplicates frames. Proposed measurement:
BlockMeta slot continuity around each write (telemetry proposal #5).

---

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

### F-021 · Lane 0 hotspot · S4 · CONFIRMED

Lane 0 ≈ 98 (hash share) + 129 (multi) + 27 (none) ≈ **254 tx/s** vs lanes 1–3 at 153 / 146 / 84.
`max_over_time(st_indexer_ingest_queue_depth_lane[24h])`: lane0 **291**, lanes 1–3: 29 / 25 / 43. Queue cap 4096,
0 saturations in 24h: not a problem today, but the first lane to saturate.

### F-022 · All 13 parsers run on every transaction · S4 · CONFIRMED

The stream-A handler (`st-indexerd.rs` 3055 → ~5520) calls pump.fun/PumpSwap, LaunchLab (3980), DBC (4165),
Boop (4464), Sugar (4555), Send (4641), tren.ch (4739), Moonit (4840), Heaven (4932), DAMM, Whirlpool (5337),
CPMM (5410), DLMM (5515) unconditionally. Parsers do not early-exit on program absence
(e.g. `parsers/meteora_dlmm.rs:406` walks every instruction). Cost today: handler busy **0.36 cores** for
**652 frames/s**. A program-id → parser dispatch would also stop one parser misreading another venue's tx.

### F-023 · Recurring ~500ms runtime stalls · S3 · UNKNOWN (cause)

Loki: `WARN event loop lag: 1s tick overshot (runtime saturated/pinned?) lag_ms=505..586`, roughly every
10–90 min on 2026-09-23. The handler is synchronous CPU work on the 6 tokio ingest threads
(`runtime.rs`, `split_worker_threads`: CPU limit 7 → 6 ingest + 1 read), which is one candidate cause. Unproven.

### F-024 · Lag cannot be attributed · S3 · CONFIRMED

`st_indexer_ingest_lag_ms` = `now − block_time` at the handler (`latency.rs` header, call site
`st-indexerd.rs:3110`). Last hour p50 **1.4s**, p99 **11.5s**, p99.9 **54s**. Our queues account for < 0.5s
(depth ≤ 291 at ~650/s). No timestamp is taken at socket arrival, so Helius delay vs ours cannot be separated.

### F-025 · Single decode task per stream · S4 · INFERRED

tonic decompress + protobuf decode happen on the one recv task (`laser.rs:2107`, `run_stream_once`). Fine at
~5 MB/s today; the only stream-A stage that cannot spread across lanes.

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

### F-030 · Paying for firehoses we discard · S4 · INFERRED

Stream A ≈ 5.0 MB/s. Per-venue deliveries (24h): PumpSwap 34.6M, DLMM 12.6M, DAMM v2 7.0M, Whirlpool 4.6M, while
stored Whirlpool trades are ~9k/day. The code comment (`laser.rs:767`) measures stream A at ~29% of the Helius
bill (2026-07-29). Coverage vs cost is a product decision, recorded here for Phase 10.

---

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

### F-032 · Staging lost ≥121,568 frames in one day, invisible at the source · S2 · CONFIRMED

- Staging Loki (2026-09-23): `WARN tee: SEQ GAP ... missed=880 total_gap=121411 ... seq=76503899` and onward;
  latest `total_gap=121568` at 21:39:15 (counter since the sink process started; 152 gap WARNs in 40 min alone,
  41,204 frames).
- Prod Loki, same 24h: `|~ "tee: sink lagged"` → **0 lines**.
So the loss happened on the silent path (F-031) or in transit, and the source reports nothing.
Staging holds ~0.4%+ fewer frames than prod, spread across all tokens, with no replay (F-034).

### F-033 · Tee sink loss is log-only · S3 · CONFIRMED

`tee/client.rs`: `total_gap` and `restarts` are local variables surfaced only through `warn!`. No Prometheus
series, and staging has no metrics at all (memory: staging dropped from observability). The code comment itself
says the sink "silently diverges from the source".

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

### F-048 · Gap-heal counter-rebuild breaker flapping · S3 · UNKNOWN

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

### F-062 · HeliusStreamSilent sums all streams, so a stream-A-only death does not page · S2 · CONFIRMED

`monitoring-alerts.yaml` HeliusStreamSilent sums a+b, so B's traffic hides a dead A; IndexerPublishStalled stays green
because holder and repaint frames keep publishing (publish age ≤30s through the 09-23 stall). st#2713 adds
`HeliusStreamASilent` (pages at 3m) and `HeliusStreamBSilent` (critical, no page).

### F-063 · StIndexerdVenueFeedFlatlined cannot fire when every venue goes silent · S3 · CONFIRMED (rule text)

Its third clause requires some venue to still be above zero (`monitoring-alerts.yaml` ~L515), so the all-venues case
(e.g. BlockMeta flowing, no transactions after a bad filter swap, F-016) is left to StIndexerdStalled (10m, Slack) and
CanaryMintsStale (~7m). A "BlockMeta but no transactions" watchdog needs T5 live first; not built.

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

**Effect if it happens.** A token's `pulse.creates` row or `pulse.graduations` row is missing with nothing recorded; the persist
frontier is not regressed, so no healer is told. Present on dev `9da79ce2d` (`seven_day_backfill.rs:2555`, `:3147`).


### F-159 … F-166 · filed by the independent ClickHouse review (2026-09-30)

Full evidence for each (SQL, windows, `file:line` at `99a7270df`) is in `architect/evidence/clickhouse-2026-09-30-independent/` and the review
`architect/clickhouse-production-architecture-independent-review-2026-09-30.md` (§7 for F-159/F-166, §19-20 for F-160/F-164/F-165, §11 for F-161,
§8/§21 for F-162/F-163). Summary lines are in the table above; the review's §24 records which of these change the design of record
(Confirmed-slot gating at ingest for F-160, sequence-based durable tokens for F-163, retiring the gate as the default read path for F-164,
versioned formulas + partition-swap repair for F-165, retiring the Blob cache with the single local tier for F-161, preStop drain + insert
timeouts for F-162).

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
