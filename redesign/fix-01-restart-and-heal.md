# Fix 01: Restart and Heal

**Created:** 2026-09-24 · **Status (2026-09-25):** ALL STEPS BUILT (Phase A + Steps 0-7, 9) in six PRs, each
hosted Greptile 5/5 with task CI green; **none merged or deployed** (see "Current state" below) · **Owner:** Anand
**Decision (Anand, 2026-09-24):** fix the plan-item-4.5 problems now instead of waiting for Phase 10, and do the
**zero-downtime deploy first** ("we should not get any boot time"), then the nine steps. Recorded in `00-plan.md` §6.
**Findings addressed:** F-011, F-012, F-043, F-044, F-045, F-046, F-047, F-048 (+ open questions Q-1..Q-5) in
`FINDINGS.md`. Measurements in `TELEMETRY.md`.

---

## The problem in one table

A deploy loses data because four separate things fail at once, and later healing fails too:

| # | Failure | Evidence |
|---|---|---|
| 1 | The gap HAPPENS: the old pod dies before the new one is ready | `strategy: Recreate`, 1 replica, ~70s blackout (F-011, F-043) |
| 2 | The gap is not REPLAYED: the new pod starts at "now" | `ST_RESUME_FROM_SLOT=0` since the 09-09 outage (F-012) |
| 3 | The gap is not HEALED later | watermark frozen 35 days (F-044), catch-up always out of budget (F-047), heal breaker flapping (F-048) |
| 4 | The gap is not RECORDED | no `ingest_breaks` row for the 09-22 hole (F-043) |
| + | Live also loses ~2.2% of real trades in ordinary hours, and live and heal disagree on dust | F-045, F-046 |

**Baseline to beat (09-22 deploy of `58625438f`):** 256 slots, ~70s user-visible freeze, ~13,000 trades lost, 5 of them
ever recovered, nothing recorded.

---

## Order of work

1. **Phase A: zero-downtime deploy** (first, per Anand): stop planned deploys from creating holes at all.
2. **Steps 1–7**: make every other hole (crash, OOM, node loss, Helius drop, the everyday 2.2%) visible, healed and
   eventually prevented.
3. **Step 9**: finish studying 4.5 (dead-stream detection).

Phase A does NOT cover crashes, OOM kills or node failures: those still create holes, which is why Steps 1–7 remain.

---

## Phase A: zero-downtime deploy (old step 8, done first)

### Goal (pass/fail)
On every planned deploy: **0 slots missing**, **user-visible freeze under 5s**, **0 duplicate fills applied to the
registry**. Measured by T12 (boot gap) plus a chain comparison of the deploy window (count-only replay).

### Design: warm standby, then a clean handover

```
 time ─────────────────────────────────────────────────────────────────►
 OLD pod  [leader: Helius → registry → Redis/CH ...............] SIGTERM ─ flush ─ write H ─ release lease ─ exit

 NEW pod        start ─ hydrate ─ own Helius stream A ─ [STANDBY: apply to own registry, publish/write NOTHING] ─┐
                                                                                                                  │
                                   acquire lease ─ publish + write from slot H+1 on the SAME stream ─ [leader] ◄──┘
```

1. **Rollout surge.** `RollingUpdate` with `maxSurge: 1`, `maxUnavailable: 0`: the new pod starts while the old one
   still serves. Needs room for two indexer pods (Q-2).
2. **Standby mode.** The new pod boots, hydrates its registry, and does NOT hold the leader lease, so it publishes
   nothing to Redis and writes nothing to ClickHouse. The single-writer lease already exists (`leader.rs`, Redis lock
   with a Lua fence; publish loops already check `leader::stepped_down`).
3. **Warm feed: its own Helius stream (Q-1 answered YES, 2026-09-24).** During standby it opens its own stream-A
   subscription to Helius (plan allows 100 concurrent connections; prod already runs 3). This avoids the tee and its
   frame loss (F-032). It opens stream B only after promotion, so the handover peak is 3 connections (old A+B, new A),
   exactly what prod already runs. It tracks `T` = the last slot whose BlockMeta it has fully applied.
   (Fallback if ever needed: consume the OLD pod's tee instead.)
4. **Ready only when caught up.** Readiness probe passes only when standby lag is under a few seconds, so Kubernetes
   does not stop the old pod early.
5. **Handover.** Old pod on SIGTERM: stop publishing, drain and flush the writer (bounded drain exists,
   `ST_SHUTDOWN_DRAIN_MS`), record its committed slot `H` in Redis, release the lease (let it expire today; add an
   explicit release). The new pod is already subscribed, so it keeps its stream and simply starts publishing and
   writing from the first slot after the old pod's committed `H`: frames at or below `H` were already applied to its
   own registry during standby, so ClickHouse writes start at `H + 1` (writer dedup + R12 band catch any overlap).
   No resubscribe, no `from_slot` needed on the planned path.
6. **Overlap safety.** The new pod's registry sees every frame from its own stream, so it never re-applies a fill
   (the registry has no signature dedup, F-039). Only the OUTPUTS switch at `H + 1`; ClickHouse overlap is caught by
   the writer's dedup window and the R12 band, and fan-out is gated by the leader lease.
7. **Fallbacks, all recorded.** If the standby's stream starts after the old pod's `H` (it subscribed late or dropped),
   or the old pod dies without writing `H`, the new pod writes a `restart_gap` row (Step 1) for the uncovered slots so
   Step 4 heals them.

### Before building Phase A (answer these first, no code)
| # | Question | How |
|---|---|---|
| Q-1 | ~~Can one Helius key hold two live subscriptions?~~ **YES** (F-050): prod runs 3 concurrently on one key; plan `professional_plus_5_v4` allows up to 100 | answered 2026-09-24 |
| Q-2 | ~~Does the node fit two indexer pods?~~ **ANSWERED 2026-09-24: NOT as configured** (26 GiB requests). Real use is 3–4 CPU / 13.8 GiB peak, so it fits only if requests shrink, leaving thin margin; see "Capacity" below | answered |
| A-1 | ~~Where do the ~57s of boot go?~~ **ANSWERED 2026-09-24** (deploy of 09-22, both pods' logs): SIGTERM 12:24:38.8 → live 12:25:45.7 = **66.9s** = pod swap 9.8s + standby snapshot warm-up 33.9s (registry 12.7s, ledger 21.1s) + lock 3.0s + leader-only boot 20.2s (token_card 3.7, CH window backfill 11.3, writer/reconcilers 5.2) with the Helius subscription LAST. A standby mode already exists (F-055). (F-054 was later retracted: the restart gap replay works, see R-002.) | answered |
| A-2 | ~~What does the tee lose under load?~~ No longer on the handover path (standby uses its own Helius stream after Q-1); still matters for staging/ft-1 (T10) | — |
| A-3 | ~~What do ws-server and clients see when the publisher changes?~~ **ANSWERED 2026-09-24: handled already.** Board: `board_contract.rs:452` era-takeover rule, relay holds the last good board ("Rewarming") and adopts the new epoch's ready snapshot (published ~36ms after takeover in the 09-22 log). Rooms: seq restarts at 1 per new instance (`rooms.rs:1118`); FE `room-tape.ts` reads `seq < last` as `reset` → re-baseline + one bounded rehydrate. Pulse events: epoch change → one hydrate (`gap-detector.ts`). Deploy rollover refresh exists (`resync.rs` `RolloverGate`). Handover burst is small: `ws_rooms_subscribed` max 17 in 7 days. | answered |

### Capacity (measured 2026-09-24, F-052)

| | CPU (cores) | Memory (GiB) |
|---|---|---|
| Node allocatable (D8ps_v6) | 7.82 | 30.55 |
| Indexer real: p50 / p99 / peak | 2.24 / 2.99 / 4.06 (1m) | ~11 at 4h, 13.8 peak (still growing slowly) |
| Indexer reserved today (req / lim) | 6 / 7 | 26 / 26 |
| Redis real peak | 0.19 | 2.43 (lim 3.56) |
| System daemons (req) | ~0.46 | ~0.72 |
| PSI (indexer, 7d max) | cpu-wait 1.7% | mem-wait 0 |

Two indexers during a handover on THIS node, by real use: 13.8 (old) + ~9–11 (new, first hours) + 2.4 + ~1 ≈
26–28 GiB of 30.55: fits, but with ~2–4 GiB margin and no room for the leak (F-053). By requests it does NOT fit today
(26 + 26). Options are in the chat decision of 2026-09-24 and recorded in the Log below once chosen.

**Decision (Anand, 2026-09-24): stay on the current D8ps_v6 node.** Two indexers only coexist for the few minutes of a
handover, not permanently. Measured boot profile of the new pod (deploy of 09-22 12:24, Prometheus offsets):
7.3 GiB at 0–5 min, 7.4 GiB at 0–15 min (CPU peak 2.7 cores), 8.5 GiB at 0–45 min, 11.0 GiB at ~1h45. The standby is
caught up within minutes on its own Helius stream, so the overlap is ~5–15 min:

| Overlap worst case | CPU | Memory |
|---|---|---|
| old pod at its 7-day peak | 4.1 | 13.8 |
| new pod booting (first 15 min) | 2.7 | 7.5 |
| redis + system daemons | ~0.5 | ~3.4 |
| **total vs allocatable** | **~7.3 / 7.82** | **~24.7 / 30.55** |

**New indexer spec:** CPU request **3** / limit **7** (unchanged: thread count comes from the limit);
memory request **13.5 GiB** / limit **20 GiB**. Requests for two indexers + redis + daemons = ~6.7 CPU / ~29.7 GiB,
which schedules. Safety: `maxUnavailable: 0` means an unschedulable surge pod only stalls the rollout (alert on it),
never an outage; alert at ~17 GiB working set so leak growth never reaches the overlap limit; avoid deploying at
CPU peak (CPU is the tight side, and contention only slows, 0 throttling observed in 7 days).

### Phase A spec v1 (agreed with Anand 2026-09-24)

**Pod spec** (`k8s/frankfurt/apps/st-indexerd.yaml`)
| Setting | Today | New |
|---|---|---|
| Strategy | `Recreate` | `RollingUpdate`, `maxSurge: 1`, `maxUnavailable: 0` |
| CPU request / limit | 6 / 7 | **3 / 7** (limit stays: tokio thread count derives from it) |
| Memory request / limit | 26 / 26 GiB | **13.5 / 20 GiB** |
| Readiness | process up | **caught up: standby lag < 5s** |
| terminationGracePeriodSeconds | 60 | 60 (handover needs ~10s) |
| Node | D8ps_v6 | unchanged |

**Deploy sequence**
1. New pod starts; old keeps serving.
2. New pod boots, opens its own Helius stream A, fills its registry; publishes and writes NOTHING (standby).
3. Standby lag < 5s → Ready.
4. Kubernetes SIGTERMs the old pod.
5. Old pod: stop publishing → flush writer → write last committed slot `H` to Redis → release the lease.
6. New pod: takes the lease → publishes and writes from `H + 1` → opens stream B.
7. Old pod exits.

**User-visible effect:** the ~60–70s boot now happens while the old pod still serves; users see only the handover
pause (target < 5s, estimate 1–5s, to be measured by T12). The deploy itself takes a few minutes longer (invisible).
Unplanned crashes still gap until Steps 1–5.

**Code (st-indexer)** (revised after A-1: builds on the EXISTING active-passive standby, F-055)
0. Move every leader-only boot step that does not write (token_card hydrate, ClickHouse window backfill, writer
   connect, and the stream-A subscription) INTO the standby phase, so promotion only switches outputs on (today these
   20.2s run after takeover).
1. Standby mode: stream A → registry while not leader; Redis publish, ClickHouse writes, bot signals and stream B off.
2. Handover slot `H` written to Redis on step-down; promotion starts outputs at `H + 1`.
3. Explicit lease release on shutdown (today `leader heartbeat stopped (lock will expire for standby takeover)`: up to
   30s TTL), and a short contention poll in the standby so it takes the lock within ~1s.
4. `/ready` true only when standby lag < 5s. **Requirement from A-3:** `Service st-indexerd` routes HTTP to every Ready
   pod, so the standby must already serve the Pulse HTTP API (today it starts listening only after takeover,
   12:25:40.778) before it reports Ready, or HTTP must use a separate readiness condition.
5. Fallback: if `H + 1` cannot be covered (old pod crashed, no `H`), write a `restart_gap` row.

**Measurement (built first):** T12 gap slots/seconds per deploy (target 0), handover duration (target < 5s),
rollout-stuck alert, working-set alert at 17 GiB.

**Pass criteria in prod:** 0 missing slots (today 256), pause < 5s (today ~70s), 0 double-counted fills, no OOM,
no stuck rollout. **Rollback:** strategy back to `Recreate` (one manifest line).

**Order:** A-1 + A-3 checks → T12 → standby/handover/readiness code → manifest → ft-1 ×3 deploys → staging (direct
Helius + forced crash mid-handover) → prod at a quiet hour with a chain check.

### Split into two PRs (decided while building, 2026-09-24)

Reading the code changed the build order:
- The CH restart replay already carries the new leader's registry up to the old leader's last committed slot (R-002),
  so a fresh handover slot `H` + stream at `H + 1` is enough to end the DATA loss, even under `Recreate`.
- A `RollingUpdate` needs a standby that reports Ready while not leader AND serves HTTP (A-3), and the leader-only
  boot (20.2s) moved before takeover. That is the larger, riskier change.

**PR 1 (built):** handover record + owner-checked release + fast lock poll + resume at `H + 1` (flag) + T12.
Rollout `Recreate`. Result expected: 0 missing slots per deploy, freeze still ~60s.
**PR 2 (next):** standby serves HTTP and reports Ready when warm; leader-only boot and the stream-A subscription
before takeover; `RollingUpdate` + new resources. Result expected: freeze < 5s.

PR 2 was split again while building (2026-09-24):
- **PR 2a (built):** standby Ready once warm (`/readyz`, `/healthz/started`), resources 3/7 CPU, 13.5/20 GiB.
  Keeps `Recreate`: the new 13.5Gi pod cannot fit beside the OLD 26Gi pod, so the flip must be a later apply.
  Verified safe to overlap: before leadership the standby only serves probes, runs a Helius read probe and hydrates,
  and the hydrate is read-only (`SMEMBERS`/`HSCAN`/`HGET`); snapshot writes are Lua-fenced on the leader lock.
- **PR 2a-flip (after 2a is live):** `strategy: RollingUpdate`, `maxSurge: 1`, `maxUnavailable: 0`. Expected freeze
  ~old drain (~10s) + lock poll (≤1s) + leader-only boot (~20s) ≈ 30s, vs 66.9s. HTTP is refused on the standby for
  that window (it does not serve 8082 yet).
- **PR 2b:** standby serves HTTP; leader-only boot and stream-A subscription before takeover. Freeze < 5s.
  As built (2026-09-24): the read-only registry build moved to the standby (the 15s that dominated); HTTP from the
  standby and the remaining ~5.2s of post-takeover spawns are the next change (2b-2). Expected ~8s after 2b.
- **PR 2c (added 2026-09-24, Anand): make-before-break at a slot boundary.** Freeze < 1s for PLANNED deploys.
  Builds on 2b (the standby already ingests live). The old leader writes a cutover slot `N` to Redis; it publishes
  and writes ClickHouse for slots <= N, the new leader for slots > N. Floor = ~1 slot (~400ms) + one Redis round trip.
  Not zero: two simultaneous publishers would double-publish. Crashes still cost lock TTL + boot (no old pod to
  hand over).
  Hard parts, each to be measured on ft-1 before building:
  - **ClickHouse split must be exact.** A duplicated row double-folds the MVs (mint_daily 148% inflation). The
    4 lanes run in parallel, so "slot N fully applied" needs a barrier; the BlockMeta broadcast to all lanes is the
    candidate.
  - **Registry equivalence.** The standby's registry came from snapshot + replay + live, the leader's from continuous
    ingest. Measure card divergence at cutover on ft-1; board era takeover and FE room rehydrate absorb a switch (A-3).
  - **Memory: THE blocker on this node.** Two fully hot pods at the 13.8 GiB peak = ~27.6 + ~2.7 GiB other =
    ~30.3 of 30.55 GiB allocatable. Needs a bigger node during deploys or a smaller warm registry. Decide after 2b
    measures real two-pod memory.
  - Helius: two extra streams for minutes, fine (Q-1). Tee clients: unchanged (tied to the old pod).
  Gate: start only after 2b is live and T12 shows the post-2b freeze and the overlap memory.

Bug found in PR 1 while building 2a (fixed on PR 1, commit `d15532df8`): the warm interval was stamped at the START of
a ~34s hydrate with a 30s period, so the next hydrate was due as soon as one ended and the lock was polled only between
hydrates (~17s mean wait after a release). Now the clock restarts when the hydrate ENDS, default 60s, which leaves a
quiet window longer than readiness detection + old drain (~20s).

**Phase A status 2026-09-25:** PR 1, 2a, 2a-flip and 2b are all BUILT in one PR, **#2712** (#2708/#2709/#2710 folded in).
Hosted Greptile 5/5, task CI green, not merged. 2b-2 (the ~5.2s of post-takeover spawns) and 2c are NOT built.

### Build order inside Phase A
1. **T12** boot-gap metric (Step 0) so the baseline and every attempt are measured.
2. Standby mode: subscribe stream A and apply to the registry while NOT leader, with publish and ClickHouse writes
   gated off (lease-gated publish already exists; the writer gate is new).
3. Explicit handover slot `H` (old pod's last committed slot, written to Redis on step-down) and "start outputs at
   `H + 1`" on promotion; a `restart_gap` row whenever the standby cannot cover from `H + 1`.
4. Readiness gated on standby lag; rollout strategy change in `k8s/frankfurt/apps/st-indexerd.yaml`.
5. Test: ft-1 (shared: check the deploy lock), then staging on direct Helius, then prod, each with the chain check.
   Rollback: set the strategy back to `Recreate` (one manifest line).

---

## Steps 0–7 (after Phase A)

### Step 0: Measure (T12, T17, T18)
**Status 2026-09-25: BUILT in #2724** (was st#2717; T12 is in #2712). Hosted Greptile 5/5, task CI green, not merged. T17, T18, restart-gap series; gauges -1 until read.
Boot gap slots/seconds per restart; rows each healer inserts by size bucket; watermark lag in SLOTS (never its
`updated_at`). Pass: every restart and heal is counted.

### Step 1: Never silent (F-043)
**Status 2026-09-25: BUILT in #2724** (was st#2717). restart_gap row per boot (written BEFORE its heal chunks are queued),
healed via the targeted lane and closed `resolved` only after a read-back confirms the rows; `IndexerRestartGapUnhealed`
(`for: 0s`). The earlier open risk (block walk inserting without the probe filter) is closed: the walk is probe-filtered
(`GAP_HEAL_WALK_PROBE`, default on).
At boot write a `restart_gap` `ingest_breaks` row `[last committed slot of the previous run, first live slot]`, alert
if not closed within N minutes. Zero risk.

### Step 2: One persistence rule (F-046)
**Status 2026-09-25: BUILT in #2718.** Hosted Greptile 5/5, task CI green, not merged. One rule (`store_rule.rs`) for dust + side pools + live-quarantined keys,
applied to every non-live lane at the writer; live unchanged. Cleanup prepared only (`docs/architecture/dust-cleanup-2026-09.md`),
not run: needs Anand's go, and the F-067 fix first. **Merge note:** #2714 and #2718 touch the same side-pool expression;
whichever merges second moves #2714's `legacy_raydium_label_on_canonical_pool` exemption INTO
`store_rule::pumpswap_secondary_pool_mint`, so live and heal share it.
One shared "should this trade be stored?" function used by live and every healer.
**DECIDED (Anand, 2026-09-24): drop dust everywhere.** One threshold for live and every healer, matching live's
current behaviour; the dust healers already inserted is cleaned with a one-off delete. Must land before more healing,
or every heal skews the aggregates.

### Step 3: Unfreeze the watermark (F-044)
**Status 2026-09-25: root cause found, split BUILT in #2724** (was st#2715). Hosted Greptile 5/5, task CI green, not merged. Row 1 froze because `absorb_live` only takes
<30-slot deltas on a tick that lags the sweep, and an open block-walk cursor blocks all fresh-gap planning (F-044,
F-058). Row id=2 is the new live-committed frontier (always moves; Step 5 anchors on it with a few slots of margin,
since flushes are not slot-ordered across producers). Row 1's behaviour is unchanged until Step 4's gap queue exists.
First find why it froze (Q-3). Then split it into a "live committed up to" frontier (always moves; resume uses it) and a
separate "heal cursor" (backlog). Metric T18 on slot lag.

### Step 4: Heal recent gaps first (F-043, part of F-045)
**Status 2026-09-25: BUILT in #2724** (was st#2720, with #2715/#2716). Hosted Greptile 5/5, task CI green, not merged. A chunk
counts as healed only after the writer barrier AND a `pulse.trades` read-back; refused ranges are kept (frontier or durable
open rows); the legacy cursor is converted into its holes PLUS the remaining range (partial-slot repair). Durable multi-range queue in
`pulse.ingest_breaks` (kind `gap_queue`), newest first; row 1 follows the live edge; loss floors queued; crashed-pod
restart gaps adopted; Helius-reset holes queued; replayed rows get real block time (F-067); block walk probe-filtered.
Rollbacks: `GAP_HEAL_QUEUE=0`, `GAP_HEAL_WALK_PROBE=0`. The 81 holes: one boot with
`GAP_QUEUE_BACKFILL_SCAN=1 GAP_QUEUE_BACKFILL_FROM=441617872` (idempotent; ~34k slots, ~8h) - Anand's go 2026-09-25: set in the prod manifest by #2741 (runs on the first leader boot after promotion).
**New fact 2026-09-24:** the backlog is 81 holes / ~27.6k slots (F-044), not 35 days; needs a multi-range gap queue
(F-058) and must hold absorption below unhealed live-loss floors (F-059). Block-walking all 81 holes ≈ 6.4h at the
measured walk rate.
Queue every `restart_gap` and J1 break into the existing gRPC replay healer, newest first (Helius replays ~24h only;
measured 1,500 slots in ~50s). ~~DECIDED: heal the replay window newest-first; record older gaps as closed-lost.~~ **SUPERSEDED (Anand,
2026-09-24) after Step 3 showed the backlog is 81 holes / ~27.6k slots, not 35 days: HEAL ALL 81 HOLES** through the
Step 4 gap queue, newest first, block-walked at the measured rate (~6.4h total).

### Step 5: Resume on boot for UNPLANNED restarts (F-012)
**Status 2026-09-25: BUILT in #2724** (was st#2719), flag `ST_RESUME_FROM_FRONTIER` default OFF, margin now 150 slots
(`DEFAULT_FRONTIER_MARGIN_SLOTS`). Hosted Greptile 5/5, task CI green, not merged. Anchor = coverage + 1,
exact band; real-head window guard; refused anchors never re-sent. Open before enabling: (1) does botd drop stale
signals from replayed trades (same exposure on the handover path); (2) measure the 32-slot margin against real
cross-producer flush skew; (3) after an anchored boot, mid-life reconnect bands stay non-exact (pump.fun can double
apply within one slot, inherited from the handover path).
**Merge note:** #2708 and #2715 both add `PersistFrontier::confirmed_slot`; whichever reaches dev second must drop its
copy (fixed on #2719's branch, commit 88eafee36).
Same `from_slot` mechanism as the Phase A handover, anchored on the "live committed" frontier from Step 3, guarded
against the real chain head, falling back to live edge + `restart_gap` row on refusal (the two fixes owed since 09-09).

### Step 6: The everyday 2.2% (F-045)
**Status 2026-09-25: located; fix BUILT in #2714** (Greptile 5/5, CI green, not merged). F-067 code fix (replayed rows get
real block time) is in #2724; the historic misdated rows still need re-dating (checklist). Mostly policy, not loss: healer stores PumpSwap side-pool fills and exotic-quote
LaunchLab trades live refuses; true residual ~0.04%. Real bug found and fixed: v1 graduates blacked out (F-066, st#2714).
Also F-067 (heal block_time = now()), F-068 (Helius reset holes → Step 4). Hourly recount rejected (~382 GB/day).
Locate the loss first (Q-4: T5, T17, per-venue J7 split). Then fix the cause, or recount-and-heal hourly instead of
once a day (cost: extra Helius bytes, numbers decide).

### Step 7: Healers that keep up (F-047, F-048)
**Status 2026-09-25: BUILT in #2724** (was st#2716). Hosted Greptile 5/5, task CI green, not merged. F-048: deadline cuts on Blob-cold full-history reads tripped a shared
3-failure breaker; now 10 for deadline cuts. F-047: scope walks starved by the shared budget; own 8-call budget + overdue
metric + alert. Structural follow-up: mint-ordered reads (F-071).
Find why the ClickHouse counter rebuild fails (F-048). Size catch-up's budget from its measured backlog; alert when
the backlog grows.

### Step 9: Finish 4.5 (Q-5)
**Status 2026-09-25: Q-5 answered, fix BUILT in #2713** (Greptile 5/5, CI green, not merged). Also: never-delivered
alerts for a stream dead since boot; receive loop tested on a paused clock. Nothing detected a silent-but-open stream (F-061..F-065).
#2713: 90s stream-A idle resubscribe, per-stream silence alerts (A pages at 3m), tee keepalive. Not covered: stream B
watchdog (alert only) and "BlockMeta but no transactions" (needs T5 live).
How a silently dead stream is detected and how long it can sit silent; may add a fix.

---

## Test method (every step)
ft-1 → staging (can switch to direct Helius) → prod. Each step has a pass/fail number from Step 0 and a one-flag
rollback. Every result goes into `TELEMETRY.md` "Results" and the relevant finding in `FINDINGS.md` is re-labelled.

## Log
| Date | What | Result |
|---|---|---|
| 2026-09-24 | Plan written; Phase A moved first by Anand's decision | — |
| 2026-09-24 | Q-1 answered YES from prod data + plan limits (F-050) | standby subscribes to Helius directly; tee no longer needed for handover |
| 2026-09-24 | Q-2 answered: stays on D8ps_v6 (Anand) with indexer 3/7 CPU, 13.5/20 GiB | overlap fits: ~24.7/30.55 GiB, ~7.3/7.82 CPU worst case |
| 2026-09-24 | Phase A spec v1 agreed; A-1 and A-3 started | — |
| 2026-09-24 | A-1 answered: 66.9s = 9.8 swap + 33.9 warm-up + 3.0 lock + 20.2 leader-only boot; standby mode already exists (F-055); F-054 later RETRACTED (R-002: the CH restart replay works and already carries the registry to the old pod's last committed slot) | Phase A scope shrinks: reuse standby, move 20.2s pre-promotion, release lock |
| 2026-09-24 | A-3 answered: board era-takeover, room `reset` re-baseline + rehydrate, pulse epoch hydrate all exist; burst ≤17 rooms | new requirement: standby serves HTTP before Ready. All Phase A pre-checks done |
| 2026-09-24 | **PR 1 built** (branch `feat/zero-downtime-deploy`, commit `6b0b807a2`, 7 files +388): handover record after writer drain, owner-checked lock release, standby polls 1s / warms 30s, resume at H+1 behind `ST_RESUME_FROM_HANDOVER` (default off), T12 metrics; CI running (topic `zero-downtime-deploy`) | ends deploy DATA loss once the flag is on; freeze unchanged until PR 2 |
| 2026-09-24 | PR 1 opened as **#2708** (CI run 35990106462 green); warm-interval fix pushed to it (`d15532df8`) | — |
| 2026-09-24 | **PR 2a built** (branch `feat/zero-downtime-deploy-2a`, commit `c87fbf5ba`, stacked on #2708): standby Ready when warm, resources 3/7 CPU 13.5/20 GiB, strategy still `Recreate`; CI topic `zero-downtime-deploy-2a` | flip to RollingUpdate is a separate apply |
| 2026-09-24 | 2a CI green (run 35991257078, also covers `d15532df8`); opened **#2709** (2a, base #2708) and **#2710** (flip, base #2709) | next: ft-1 test (patch strategy live), then PR 2b |
| 2026-09-24 | `ST_RESUME_FROM_HANDOVER` made **default ON** (Anand); `0/false/off/no` = kill switch. Commit `68f3dd699` on #2708, merged up into #2709/#2710 | first deploy of the build boots `absent` (old pod writes no record); every deploy after resumes at H+1 |
| 2026-09-24 | PR 2c (make-before-break, <1s) added to the plan (Anand); PR 2b started | 2c gated on 2b's measured freeze + two-pod memory |
| 2026-09-24 | Measured 09-22 from prod logs: old drain **1.2s** (SIGTERM 38.777 → writers drained 40.007), not ~10s; new leader 20.2s = token_card 3.7 + **window backfill 11.3** + spawns 5.2 (CH writer start 3.1) | 15s of the boot is read-only → moves to the standby |
| 2026-09-24 | **PR 2b built** (`feat/zero-downtime-deploy-2b`, `1bab0b43b`, stacked on #2710): standby pre-builds registry (token_card, windows, roster, replay) then tails CH; takeover replays only the delta, bounded at H (closes latent double count of rows above H); schema ensure leader-only; `ST_STANDBY_PREBOOT` default on; T12 phases standby_preboot/takeover_delta | expected freeze ~8s; next: shrink the 5.2s spawns, standby HTTP |
| 2026-09-24 | 2b CI green (run 35996788980, after a clippy needless-borrow fix); opened **#2712** (base #2710) | next: ft-1 test of the whole stack |
| 2026-09-24 | Decisions (Anand): Step 2 = drop dust everywhere (+ one-off cleanup); Step 4 = heal replay window newest-first, record older gaps as closed-lost | Steps 0/1, 3, 6, 7, 9 started in parallel (agents) |
| 2026-09-24 | Greptile review of #2706-#2712 (22 findings) all addressed + F-057 (CPMM card edges refused in a handover band) fixed; replies posted, threads left for reviewer; CI green on the full stack (run 36003197554) | standby now serves HTTP+tee before leadership; IndexerNoLeader/IndexerMultipleLeaders alerts; deploy workflow strategy guard |
| 2026-09-24 | Step 3 done: root cause (F-044), F-058/F-059/F-060 recorded, live frontier row id=2 built in **st#2715** | Step 4 = multi-range gap queue; backlog is 27.6k slots |
| 2026-09-24 | Decision (Anand): heal all 81 old holes (supersedes 'record as lost') | Step 4 starts after Steps 1 and 7 land (same files: gap_heal.rs, ingest_breaks) |
| 2026-09-24 | Step 9 done: Q-5 answered, F-061..F-065, fix in **st#2713** | 50s silent stall in prod 09-23 went unnoticed |
| 2026-09-24 | Step 6 done: F-045 re-split (policy, ~0.04% true loss), F-066..F-069, fix **st#2714** | Step 2 rule widened to side pools + exotic quotes |
| 2026-09-24 | Steps 0-1 done: **st#2717** (stacked on #2712), F-070 | Step 4 waits only on Step 7 now |
| 2026-09-24 | Step 7 done: **st#2716**, F-071..F-073 | Step 4 + Step 5 started |
| 2026-09-24 | Step 2 done: **st#2718** (dust + side pools + quarantined keys); cleanup prepared, not run | #2714/#2718 merge note recorded |
| 2026-09-24 | Step 5 done: **st#2719** (crash resume, default off) | only Step 4 still building |
| 2026-09-24 | Step 4 done: **st#2720**. **All fix-01 build steps done** (0-7, 9 + Phase A) | next: merge order below, ft-1 test, Anand's go on the 81-hole backfill + dust cleanup |
| 2026-09-24 | Consolidation (Anand: "stack some PRs into one"): #2708/#2709/#2710 folded into **#2712** (Phase A); #2715/#2716/#2717/#2719/#2720 closed with pointers and combined into **#2724** (`feat/fix01-restart-heal`, base #2712's branch); #2707 folded into #2706 | 11 PRs → 6 |
| 2026-09-24→25 | Review loop on all six: local `greptile review` + hosted Greptile + task CI, every finding fixed and replied on (no thread resolved). ~60 findings across ~8 rounds | all six **5/5**, CI green (2026-09-25 ~03:35 IST) |
| 2026-09-25 | Key behaviour settled in review (Phase A): standby Ready only while its newest trade is ≤2 min old (`STANDBY_DATA_MAX_AGE_MS`); probe-side freshness deadline; takeover tick bounded 180s + lock-only release after `stop_and_wait`; takeover delta re-reads 1,500 slots with dedup; handover slot below every loss floor (dropped, repair, shutdown-discarded), horizon per floor; tee opens on the first live frame; failed takeover read hands the gap to the healer; app alerts `for: 0s` with full-window guards | — |
| 2026-09-25 | Key behaviour settled in review (heal): a chunk is healed only after the writer barrier AND a `pulse.trades` read-back; refused ranges (queue full) go back to the frontier or are written as durable open rows; legacy cursor remainder queued for partial-slot repair; restart-gap row written before its heal | — |
| 2026-09-25 | Settled tradeoffs (Greptile flipped both ways): (a) heal judges a past PumpSwap fill by the venue live used, move timed at the reconciler's observation (#2718); (b) the migration guard applies only to venue verdicts (`verdict_read_at_gen`: reconciler + fill relabel), other writers keep the per-fact merge (#2714) | — |
| 2026-09-25 | **#2714 MERGED to dev** (Anand, merge commit `f6d2d3353`). #2718 synced with dev (dev had moved 91 commits): conflicts in `st-indexerd.rs`, `registry/mod.rs`, `snapshot.rs`, `lib.rs` resolved keeping both sides; the v1 `"raydium"` exemption moved from the live call site into `store_rule::pumpswap_secondary_pool_mint` (+ `store_rule::legacy_raydium_label_on_canonical_pool`), so live and the gap healer share it (trap (2) closed) | #2718 re-running CI + Greptile |
| 2026-09-25 | **#2718 MERGED to dev** (Anand). #2712 synced with dev (now carrying #2714 + #2718): 3 conflicts, all additive (a comment in `st-indexerd.rs` next to dev's per-run `build_request` rework; st-common.md and st-indexerd.md sections at the same spot); resume anchor checked compatible with the per-run request builder (exact band only while `last_seen_slot() < from_slot`); promtool lint + leadership tests pass | #2712 re-running CI + Greptile |
| 2026-09-25 | **#2712 MERGED to dev** (Anand). #2724 retargeted to dev and synced (dev now carries #2712, #2714, #2718): conflicts in `gap_heal.rs` (replay sink fields, the count-only recount, the targeted finish, tests) and st-indexerd.md, both sides kept. Two INTEGRATION bugs between #2718 and #2724 found and fixed in the sync: (1) the chunk read-back would wait forever for healer dust the writer's store rule refuses, so it now skips keys the writer refused (`store_rule::writer_refused_key`); (2) T17 counted rows at hand-off that the writer then refuses, so it now counts only rows the store rule stores. Alert lint + gap-queue/restart-gap/leadership promtool tests pass | #2724 re-running CI + Greptile |
| 2026-09-25 | Telemetry ledger synced (T1-T24); batch 2 (T6, T7, T13-T16) and T8 handed to another session: `telemetry-batch-2-handoff.md` | review their PRs on report-back |
| 2026-09-25 | **#2724 MERGED to dev** (Anand). #2713 synced with dev: dev's **#2697** already ships a stream-A silence watchdog (`ST_STREAM_SILENCE_TIMEOUT_MS`, 15s / 120s before the first update, `StreamStop::Stalled`, counted as a rotation failure, `st_indexer_stream_silence_stops_total`), stricter than #2713's 90s `IdleWatchdog`, so #2713's watchdog, env var and `st_indexer_stream_idle_resubscribes_total` were dropped (laser.rs = dev's). Warning alert renamed `IndexerStreamIdleResubscribed` → `IndexerStreamSilenceStopped` on dev's counter. #2713 keeps: `st_indexer_stream_enabled`, per-stream + never-delivered alerts, tee keepalive. Promtool lint (452 rules) + stream tests pass | #2713 re-running CI + Greptile |
| 2026-09-25 | **#2713 MERGED to dev** (Anand). #2706 synced with dev: conflicts in `metrics.rs`, `laser.rs`, `st-indexerd.rs` and both docs. Dev's **#2698** already measures per-lane ingest queue wait (`st_indexer_ingest_queue_wait_ms{lane}`, `LaneItem.enqueued` stamped per copy), so #2706's T1 `st_indexer_ingest_queue_dwell_seconds` and `LaneItem.enqueued_at` were dropped as duplicates; `materialize_blockmeta_telemetry()` lost its lane arg; `minimal_filters` read once (dev's). All other batch-1 series kept and their call sites checked | #2706 re-running CI + Greptile; batch-2 branch (`feat/source-telemetry-2`, other session) must merge the synced base |
| 2026-09-25 | **#2706 MERGED to dev: all six fix-01 PRs in dev.** Prod flag audit: default-ON with no manifest entry (live on promotion): `ST_RESUME_FROM_HANDOVER`, `ST_STANDBY_PREBOOT`, `GAP_HEAL_QUEUE`, `ST_LIVE_FRONTIER`, `GAP_HEAL_WALK_PROBE`, `ST_STREAM_SILENCE_TIMEOUT_MS` (15s). OFF in prod: `ST_RESUME_FROM_FRONTIER` (crash resume, opt-in), `GAP_QUEUE_BACKFILL_SCAN` (+`_FROM`, the 81-hole backfill), `ST_RESUME_FROM_SLOT=0` (pinned, stays). Prod is live `Recreate` at 26Gi; the deploy guard keeps the FIRST rollout Recreate (and it boots `absent`), zero-downtime starts from the second | dev→main promotion; then decide the two OFF flags |
| 2026-09-25 | Post-merge check of #2724/#2713/#2706 (Greptile 4/5, 4/5, 3/5; task CI red): **dev's test build broken** (E0063: #2724's F-067 LaunchLab test lacks `LlTrade::book_leg`, added by TRE-4949 on dev; test-only, release binary fine) and **F-078** (cached dust refusal could mark a gap healed over a missing trade). Both fixed in **#2740** (`fix/fix01-dev-test-build`). #2713 description rewritten to the merged state (rollback = `ST_STREAM_SILENCE_TIMEOUT_MS=0`); #2706's thread = the batch-2 PR #2737 must sync to dev (no dwell histogram, no-arg `materialize_blockmeta_telemetry`). Threads replied, none resolved | merge #2740 before dev→main |
| 2026-09-25 | Decision (Anand): **all fix-01 flags on in prod** to test live. **#2741** (`feat/fix01-prod-flags-on`) sets `ST_RESUME_FROM_FRONTIER=1`, `GAP_QUEUE_BACKFILL_SCAN=1`, `GAP_QUEUE_BACKFILL_FROM=441617872` in `k8s/frankfurt/apps/st-indexerd.yaml`; `ST_RESUME_FROM_SLOT` stays pinned `0` (old watermark resume, unfixed). This is also Anand's go for the 81-hole backfill | merge #2740 then #2741, then dev→main |
| 2026-09-25 | **#2740 MERGED** (by mistake, Greptile 0/5): dev's test build fixed, but its F-078 fix was partial (non-live lanes only; stale FIFO eviction). Complete fix in **#2742** (`fix/f078-refusal-cache`): clear on every lane's accept, hashed keys, sequence-numbered eviction, st-indexerd.md updated; #2740 threads replied | merge #2742 and #2741 before dev→main |
| 2026-09-25 | **#2742 MERGED to dev** (Greptile 5/5, task CI green). #2724/#2713/#2706 have no unreplied threads left; dev's test build green again (#2740 run) | #2741 also merged (5/5). Everything is in dev; next: dev→main |
| 2026-09-25 | Batch 2 **#2737** + T8 **#2738 MERGED to dev** (reviewed: no blockers; open follow-ups: T7 `count()` over ReplacingMergeTree without dedup inflates phantom rows; T8 stamps an exit's LANDING frame, not its first attempt, and timer exits carry a slot). Promotion PR **#2739** (dev→main) Greptile 0/5: our finding = #2741 flags lacked a stated requirement → fix-01 section added to #2739's description + thread replied; the other two findings belong to teammates (sell guard `423c42046`, lab soak check `19296ea1c`) | dev→main after teammates answer theirs |
| 2026-09-25 | Batch-2 review follow-ups built: **#2743** (`fix/telemetry-t7-t8-followups`): T7 counts `uniqExact(signature, event_index)`; T8 retried exits stamped with their first trigger; cost comment + T14 note | merge #2743 into dev before dev→main |
| 2026-09-25 | #2743 round 2 (Greptile 0/5 + task CI red): T7 dedup key widened to `(slot, signature, event_index)` (the table's replacement key); a Hold now clears T8's `first_trigger` (`end_exit_on_hold`); SQL test assertion fixed. Commits `a8b1134cb` + `85fa2d866` (docs), threads replied | **Greptile 5/5, task CI green: ready to merge** |
| 2026-09-25 | **fix-01 LIVE IN PROD** (13:11:37Z, image `3dfa8fa62`). First rollout `Recreate` as expected: ~60s / 235-slot gap, recorded and healed in 40s (09-22: 256 slots, never healed). Watermark 96 slots behind (was frozen ~7.68M). Backfill scan queued 28,406 slots (matches estimate); legacy cursor conversion queued 587,789 mostly-present slots. New findings: **F-079** (healer replays the live stream every 30s: tracker refuses >=30-slot advances), **F-080** (restart gap never confirms: counts store-rule refusals). No data damage (rollups match raw). Unrelated load: `ath_auto_repair` boot pre-flight full-scans `pulse.trades` (~88 GB per chunk), ClickHouse query time 1 → 9.7 s/s, `ClickHouseQueryTimeouts` firing | fix PRs for F-079/F-080; next deploy = first real rolling handover |
| 2026-09-25 | **Second prod deploy = first real rolling handover** (13:53Z; `kubectl set env ST_ATH_AUTO_REPAIR=0` on Anand's instruction, persisted in manifest PR **#2754**). `resumed_from_handover`, **handover gap 0 slots, restart gap 0 slots, publish pause 7.3s** (drain 3.2s, lock hand-off 0.34s, leader boot 6.9s); rollout 61s with the old leader live throughout. Deploy data loss is solved; next lever for the pause is PR 2c | F-079/F-080 fixes; PR 2c later |
| 2026-09-25 | Fixes built in **#2755** (`fix/f079-f080-healer`): F-079 queue-mode tracker adopts any forward durable advance (`absorb_live_queue`); F-080 restart gap wants only rows that land (`ReplayTally::store_refused`, `rows_landing`). Manifest PR **#2754** keeps `ST_ATH_AUTO_REPAIR=0`. The 13:12Z restart-gap row stays open until a one-off resolve (operator decision) | CI + Greptile on #2755 |
| 2026-09-25 | #2755 Greptile 3/5 (both valid): (1) a stall < 15s that resumes >30 slots ahead without reconnecting was recorded by nothing → `gap_queue::note_frame` now records an in-connection jump (`STREAM_JUMP_SLOTS` 30, both edges) as a hole, counted in `st_indexer_gap_queue_stream_jumps_total`; (2) row 1 could outrun a loss floor queued on the same tick → the queue-mode tracker adopts only while `all_durable()` and no reset/jump hole is pending. Commits `62fa9feae` + `7c4ac4552` (fmt); threads replied | round 3 below |
| 2026-09-25 | #2755 Greptile 1/5: a reconnect that rejoined BELOW the old connection's highest slot measured a later jump from the wrong baseline → the first frame of a connection now restarts it (`frame_step`, pure test 1000→975→1020); `st_indexer_gap_queue_stream_jumps_total` documented in st-common.md. Commit `3d61c971a`, thread replied | **Greptile 5/5, task CI green (run 36150173647): ready to merge** |
| 2026-09-26 | Prod deploy of main `d7ed6bd4b` (run 36235895568, 10:28Z) carrying #2741/#2743/#2754/#2755. **Baseline on the old build (last 1h):** `absorb_refused` 276/h; `gap_replay` inserts 7,247/h; `fresh_gap` resolved since 09-25: 2,543 ranges / 270,477 slots (the whole live stream replayed); **walk lane 0 results/h**, `gap_heal` RPC 0.03/s: the 112 `backfill_scan` ranges (28,406 slots) and 465 `legacy_cursor` ranges (587,789 slots) untouched since 09-25 13:12Z (walk queue 617,109 slots); CH query 1.0 s/s | compare after rollout |
| 2026-09-26 | **Deploy result (10:38Z):** rolling handover, **0 slots lost, 8.3s pause**, ATH auto-repair off. F-079 fixed (`absorb_refused` 276/h → 0; fresh-gap replay ~100% → ~3% of the stream). New: **F-088** (residual fresh gaps: sweep compares the raw tip with a durable-only row 1), **F-089** (walk lane starved: one chunk per sweep, newest first; 617k slots, 0 walked in 21h; ~5.4 days even unstarved) | fix PR for F-088/F-089 |
| 2026-09-26 | Pause breakdown measured (from the new pod's logs, t=0 = handover record): lock wait 0.89s (1s `LEADER_RETRY_MS` poll); leader-only ClickHouse work + schema ensure (130 statements) 1.87s; takeover delta 0.06s; ~60 spawns incl. the writer's SECOND schema ensure (129 statements) ~2.2s; more spawns, then the LaserStream subscription near the end and its connect ~3.4s → pause 8.33s. **Decision (Anand): get the pause under 1s.** Stage 1 = **PR 2b-2** (fast lock pickup, schema ensure off the critical path, stream + writer first) → ~1-1.5s, delegated to a parallel agent (`feat/fast-takeover-2b2`); Stage 2 = **PR 2c** (standby pre-connects the stream, slot-N cutover) → <1s, after 2b-2 is measured. F-088/F-089 fix: **#2779** (`fix/f088-f089-queue`) | CI + Greptile on #2779; 2b-2 agent running |
| 2026-09-26 | **PR 2b-2 built: #2780** (`feat/fast-takeover-2b2`, Greptile 5/5, task CI green): warm standby polls the lock every `LEADER_RETRY_FAST_MS` (100ms); the writer's duplicate schema ensure + seeds removed when this process already ensured cleanly; ~25 background lanes deferred to the first stream frame (`boot_defer.rs`, `ST_BOOT_DEFER_MAX_MS` 10s, `0` = old behaviour); holder-book seed reads in parallel; new phases `lock_wait`, `schema_ensure`, `deferred_lanes`. **Expected pause ~4s (estimate), not 1-1.5s:** the takeover schema ensure (~1.5s) must stay on the path (standby must not run DDL under the old leader's writers; after-stream is unsafe because it installs the trade-key slot pins and version floors). Next lever: split `ensure_schema` into process state vs DDL (~1.5s more); then PR 2c for <1s. F-088/F-089 PR #2779: **5/5, task CI green** after 5 rounds (Send-safe ordered prefetch, per-request start pacing, time-sliced walk, complete-only continuation, in-chunk deadline) | merge #2779 + #2780, promote, measure |
| 2026-09-26 | **Fourth prod deploy (11:47Z, #2779 + #2780):** gap 0, **pause 5,813 ms** (lock_wait 144, schema_ensure 2,900, takeover_delta 517, deferred_lanes 53); F-088 fixed (0 fresh gaps); walk lane runs but **F-090**: old-partition chunks never confirm (barrier vs old-partition lane; retries re-send). Cause found, fix **#2782** (park pending walk chunks, re-check each sweep; no forced flush) | #2782 review loop; then schema-ensure split + pre-subscribe setup for the pause |
| 2026-09-26 | **#2782 MERGED to dev** (12:38Z, at `2cbe5d62c`, Greptile 4/5): parked walk chunks, bounded re-checks (5s/sweep), cut-off checks rescheduled. Its last open finding (an expired chunk failed without a final check) is fixed in **#2784** (`fix/f090-expired-park-check`). Memory note: the prod pod grows ~8 → 12.6 GB in the first 2.5h and ~14.2 GB after ~20h (09-25 pod), close to the 13.5 GiB limit; same shape as before this work (window-tracker leak + warm-up) | #2784 review; dev→main |
| 2026-09-26 | Fifth deploy (13:34Z, promotion #2786): gap 0, pause 7,610 ms (schema_ensure 2,874, takeover_delta 2,169). **F-090 FIXED in prod** (walk failed 0, parked chunks heal, no duplicate keys). **Decision (Anand): the pause must go under 1s.** Started in parallel: step 1 = schema ensure off the takeover path (`feat/schema-off-takeover`, agent), and a code-level PR 2c design (`fix-01-pr2c-design.md`, agent) to review before building | review 2c design; step 1 PR |
| 2026-09-26 | **Step 1 = #2788** (`feat/schema-off-takeover`): measured the 2,874 ms `schema_ensure` from `system.query_log`: ~1.1 s of DDL, **1,763 ms in ONE read** (`SELECT max(ver) FROM pulse.holder_state`, the holder-book version seed), ~50 ms small reads. Fix: DDL skipped when a stored fingerprint (SHA-256 of the recorded statement sequence) AND the live object shape match (`pulse.schema_fingerprint`, migration renumbered 0117 → **0120**: 0117 is taken on `lab_dev` and `ci/transfers-live`); holder seed runs in the background, the writer waits for it; new `st_indexer_schema_ensure_total{outcome,reason}` + `holder_seed_wait` phase. Expected `schema_ensure` ~0.1-0.2 s (estimate). First deploy runs the full DDL and stores the fingerprint; the second is the first skip. Also fixes a clippy `useless_vec` that #2784 left in a gap_heal test on dev | #2788 CI + Greptile |
| 2026-09-26 | **PR 2c design reviewed** (`fix-01-pr2c-design.md`): shadow ingester + cutover at slot N (old ≤ N, new > N), Lua lock transfer, expected pause ~0.15-0.35 s (K=0) / ~0.55-0.75 s (K=1); 6 PRs 2c-0..2c-5 (~4-4.6k lines); F-092 (the pause metric misses the old drain; real freeze on 13:34Z ~9.0 s). **2c-0 (measurement: late frames T37, true freeze, lane gauge) started** (`feat/pr2c-0-measure`, agent) | 2c-0 → 24h of T37 → choose K → 2c-1.. |
| 2026-09-26 | **PR 2c design written: `fix-01-pr2c-design.md`** (agent, read-only). Standby becomes a shadow ingester (joins stream A at `C + 1` = old leader's barrier-committed slot, outputs off, holds frames above the old leader's progress); on SIGTERM the old leader proposes `N = P + 1`, publishes `<= N`, waits BlockMeta `N + K` through all lanes, then one Lua releases the lock + wakes the standby; writer ceiling N (old) / floor N (new) makes CH exact per row; old drains after the transfer. Estimate 0.15-0.35 s (K=0) / 0.55-0.75 s (K=1). New: **F-092** (pause metric misses the old drain: true freeze ~9.0 s on the 13:34Z deploy), T36-T38 proposed. Prod proof query: `writer_epoch` slot ranges at the 13:34Z boundary are disjoint (…408 / …409) | review the design; PR 2c-0 (T37 stragglers, true-freeze metric) first |
| 2026-09-26 | **PR 2c-0 built: #2790** (`feat/pr2c-0-measure`, measurement only, zero behaviour change): T37 `st_indexer_stream_late_frames_total{distance=0\|1\|2\|3_8\|gt8}` + `st_indexer_stream_tx_frames_total` at `RouterSink::deliver` (tx frames at or below the connection's highest BlockMeta; 0 = after own BlockMeta); F-092 `last_publish_ms` in the handover record (serde default) + `st_indexer_handover_freeze_ms` (new first live publish − old last publish, -1 unknown; pause_ms unchanged); LaneBarrier gauge `st_indexer_lane_blockmeta_slot{lane}`. Greptile round 1 (1/5) fixed: first publish stamped at the publish (no arming window), pulse resync excluded (`publish_control_all`), `publish_after_record_ms` logged, `st_indexer_stream_late_frame_max_distance_slots` added; **Greptile 5/5 on `fa43cc5ae`**. Task CI on the PR head (run 36251916661) is red only on the pre-existing tee `client_gone` flake (a global stop flag; the real fix is #2793). The same head merged with #2793: **task CI green** (run 36252370975) | merge #2793 then #2790; after merge + prod deploy: 24 h of T37 → choose K; read freeze_ms on the next deploy |
| 2026-09-26 | #2791 (merged at Greptile 1/5) + #2788 (open) follow-up: real cause of the tee `client_gone` flake = process-global stop flag (F-093) → **#2793** to dev; dev merged into #2788 so the clippy fix left its diff, body updated | task CI + Greptile re-run on both |
| 2026-09-26 | #2793 Greptile 4→**5/5**, task CI green (F-093 fix + fresh-server `client_gone` test). #2788: Greptile 4→**5/5** after `spawn_watched` (JoinHandle rule, CLAUDE.md) for the fingerprint store / trades_recent seed / cold compaction; task CI green except the tee flake that #2793 fixes | merge order: #2793 → dev, then dev into #2788 |
| 2026-09-26 | **#2793 merged 17:38Z, #2788 (step 1, schema off takeover) merged 17:39Z** at 5/5 head `10906efe8`; dev tree task CI green (17:51Z). #2790 (2c-0) updated with dev (`2a7dacb66`): task CI fully green, Greptile 5/5 | next: merge #2790, deploy; read `schema_ensure` + `handover_freeze_ms` (2nd deploy), 24h T37 → K |
| 2026-09-27 | **Prod deploy `ce0df48df` (run 36333906815, 16:50Z takeover) with #2788 (step 1) + #2790 (2c-0)**: pause_ms **4,076** (was 7,610), gap 0 slots, schema_ensure **1,158 ms** (was 2,874; full DDL still ran: `ran/no_record`, first boot with 0120), fingerprint `eff90843708cb7a1` stored (156 stmts), holder seed 1,170 ms OFF the critical path (`holder_seed_wait`=0), takeover_delta **101 ms** (was 2,169), leader_boot 3,865 (was 7,411); freeze_ms -1 as expected (old pod = older binary); T37 first 6 min: 4 late frames all distance 0 of 222k tx frames, max distance 0; lane skew 0; 0 ERROR lines | next deploy should log `skipped_fingerprint` and give the first real freeze_ms; T37 24h → K |
| 2026-09-28 | **K chosen = 1** from T37 (13.9 h prod: 281 distance-0 + one 865-frame distance 3-6 burst at 22:07Z; 2.9e-5 total, under p99.99) | 2c-1 build started (agent) |
| 2026-09-28 | **PR 2c-1 built: #2844** (`feat/pr2c-1-barrier`, inert, zero behaviour change): `laser::LaneBarrier` (P = min over configured lanes; handled-only, F-094) + `WriterEvent::LaneMark` from each lane worker after a handled BlockMeta; `WriterEvent::{SetCeiling, SetFloor, Mark}` + `slot_gate::SlotGate` in the writer loop (exhaustive row classifier: slot rows split at N, SlotExpected per record, state rows refused only while held, durable acks nacked; open gate = untouched); `PersistFrontier::committed_through` (C, raised by durable flushes over dequeued marks, lowered below unrepaired losses); `indexer:progress` publisher (200 ms sample, owner-checked Lua `GET lock == me` then `SET PX 10000`, Redis write OFF by default, `ST_INDEXER_PROGRESS=1` enables, ft-1 first; commit f480baac0); T39 metrics. Greptile rounds: C held below live rows parked in the old-partition lane (per partition); holder-meta source scan allows `slot_gate.rs`. C released per old partition; a shed while live rows are pending in the old lane becomes a real loss (`note_dropped`). Nothing arms the gate or reads the key until 2c-3/2c-4. **Greptile 5/5 on `ab74cc992`, task CI green (run 36393954640).** One P2 (an unrelated shed also counts as a loss) kept on purpose: conservative, dedup-safe | merge #2844 (agent did not merge); then 2c-2 |
| 2026-09-28 | #2844 (2c-1) 5/5 + task CI green at `ab74cc992` (progress write default OFF), awaiting merge. **2c-2 (shadow output mode) started** (agent), stacked on `feat/pr2c-1-barrier`, retarget to dev when #2844 merges | — |
| 2026-09-28 | **PR 2c-2 built: #2846** (`feat/pr2c-2-shadow`, base `feat/pr2c-1-barrier`, zero behaviour change: router stamps every item Live, `ST_STANDBY_SHADOW` left to 2c-3): `output_mode.rs` (thread-local `OutputMode` entered around the synchronous handler call by the lane worker and shutdown drain; `LaneItem.mode`); handler output handles swapped per call (CH to a discarded sink, frontier/rooms/chainmeta/pool-book/topology/own-fill/wt to None); handle-less sites gated (PulseSender, signals before the ordinal, launch facts, trade funnel records keys, slot-ledger note, wallet pub, quote price log, holder meta, holder tx feed, transfers arm, DBC Redis mirror, parked-fill quarantine, lane marks); parked fills carry `parked_in_shadow`; `DurableReplay::absorb_shadow_keys` folded in `replay_durable_tail`; fence identity registered at contention start. Recorded-frame test: Shadow emits 0 on writer/pulse/signals/launch/wallet/own-fill, Live emits, same trade keys, same card. T45; F-097 (deferred outputs + handle-less sinks §3.2 missed), F-098 (fence identity None on a standby). Task CI green run 36400062597 on first push. Greptile rounds: 3/5 (a Shadow-parked fill replayed silenced lost its trade key -> the drain records it; a DBC shape resolved in Shadow was never mirrored -> mirrored by the first Live resolver call), 4/5 twice (mark/cache races -> mark pending with the shape BEFORE caching, mirror after each Live read). **Greptile 5/5 on `06f57b1a7`, task CI green (run 36403812071).** Not merged | merge #2844 then #2846 (retarget to dev); then 2c-3 |
| 2026-09-28 | **PR 2c-3 built: [#2853](https://github.com/TrenchersAI/solana-terminal/pull/2853)** (`feat/pr2c-3-join`, base `feat/pr2c-2-shadow`): new flag `ST_STANDBY_SHADOW` (default off; also turns the `indexer:progress` write on). Flags off: NO statement of `async_main` moved (source-scan test pins 18 boot milestones; only pure env/constructor extractions). Flag on + offered (pre-built, helius source, processed, BlockMeta): join = CH through exactly C, stream from C+1 (bounded tails at C until `through <= C`); pre-lock `PrebuiltFramePath` (metadata/supply enrichers, DBC resolver, MC reconciler handle, REUSED by the leader at takeover) + HELD writer (`start_held_from_env`, floor u64::MAX, no DDL, no seed wait, no retention probe, no deploy-audit row) + shadow handler deps (all outputs off) + `CutoverHold` (prefix release in socket order, bounds 20k frames / 64 MiB) in `RouterSink`; the shadow router touches none of the leader's socket globals (F-101); supervisor never resubscribes; driver (250 ms horizon + Lua-fenced `indexer:shadow:<id>` heartbeat that refuses when we own the lock); readiness = Warm AND (caught up within 5 / broken / 60 s). F-095: reconcile tail at `min(C,A) - (TTL+32)` while shadowing + key-deduped fallback delta. Fallback at a deploy: teardown (lanes drained, keys folded, `through = S`, Shadow-parked fills dropped F-103, held writer stopped) then TODAY's path, stream from `max(H,S)+1`, `(H,S]` to the healer (F-102). T38 built; F-101..F-104. **Task CI green run 36428311234** on first push (`a881cc8ef`). Greptile round 1 3/5, two valid P1s: the reconcile window (150-slot overlap) could miss a row the old leader lands late → re-read the whole key-retention window `(through-1500, until]` every 15 s; the ordered shadow-lane drain at takeover was unbounded → 500 ms bound, then the budgeted drain-then-discard (Shadow discards kept out of the deploy-audit tally) with coverage treated as unknown. **Greptile 5/5 on `ce2bd1daf`, task CI green (run 36432816407).** Not merged | merge #2844 → #2846 → #2853 (retarget each to dev); then ft-1 step 1 (flags off) / step 2 (1 h shadow); then 2c-4 |
| 2026-09-28 | **PR 2c-4 built: [#2862](https://github.com/TrenchersAI/solana-terminal/pull/2862)** (`feat/pr2c-4-cutover`, base `feat/pr2c-3-join`, stacks on #2861): flag `ST_CUTOVER_2C` (default off; both pods must run it; standby beat gains `cutover`). Old leader: SIGTERM intercept in the stop task runs `cutover::run_old` before `stop_tx` (propose Lua + 3 s lock with PX override/keepalive, lane gate + `SetCeiling(N)`, ack 300 ms, barrier N+K, writer Mark, bridge quiet, `LeaderHandle::transfer_to` Lua, drain, `DRAINED_LUA` + handover record); abort keeps gate/ceiling and caps H at N (F-107). New pod: BLPOP watcher (`p:`/`t:` wake list) freezes hold at N (F-109), pre-mints the epoch, acks; `run_until_leader_with` adopts the transferred lock; takeover skips teardown + delta (synthetic handover record at N), writer floor N until `drained`, deferred lanes gated; **go-live in place** (live handlers into the shadow lanes, hold Live >N / Late <=N, socket accounting + tee at release, filter manager relayed onto the shadow subscription, fallback to today's supervisor). Effective stop for the tee (signal audit test). `ST_CUTOVER_FAULT` 6 values. T36 built. Every §2.6 row tested against a scripted world. F-105..F-110 (F-106: post-lock boot still on the freeze path, expect ~3-6 s not <1 s). Task CI: see PR | Greptile loop; retarget #2862 to dev when #2861 merges; 2c-5 (manifest flags, alerts, F-106/F-110) |
| 2026-09-28 | **#2862 merged into dev 15:21Z (merge `123b9a938`, head `ae46b2ad9`) before Greptile/CI finished.** Review follow-up **[#2864](https://github.com/TrenchersAI/solana-terminal/pull/2864)** (`fix/pr2c-4-review`): self-review vs design §2/§2.6 found and fixed: held_from contiguity rule spuriously refusing on a skipped slot (F-111), aborted-ack standby miscounted `old_died` (abort now pushes `a:<id>`), heal floor (0 → from slot 1; now max(lost_floor, C), late window 300), shadow reconcile CH read on the freeze path while acked; docs conformance table. Greptile 2/5 on `c7f253d26` (3 P1: abort left reconcile off, zero frontier suppressed the heal, late window) → fixed (reconcile gated on the ack via `reconcile_allowed`, unknown floor heals the last 1,500 slots, every late frame heals); 4/5 (reconcile race in the ack window) → `acking` marked before freeze + in-flight read cut by `wait_acked`; P2 (premature ack for old_died) → separate acking flag. **Greptile 5/5 on `9b0c32287`, task CI green (run 36447830717).** Not merged. Merged 2c-4 head `ae46b2ad9` also green (run 36442784539) | merge #2864; 2c-5 (manifest flags, alerts, F-106, F-110) |
| 2026-09-28 | 2c-1 (#2844) + 2c-2 (#2846) merged to dev 15:17Z. #2853 (2c-3) merged into an already-merged base → stranded; re-opened as **#2861** (dev merged in, one test-module conflict), merged 15:20Z before CI/Greptile; its CI later green. **#2862 (2c-4) merged 15:21Z with NO Greptile review.** Task CI on dev tip `123b9a938` (2c-1..2c-4) **green** (run 36443047431). 2c-4 self-review found 4 bugs → follow-up **#2864** (held_from contiguity rule removed, abort notifies standby, heal floor at C, no reconcile read on freeze path), looping to 5/5. All 2c behaviour flag-gated OFF (`ST_STANDBY_SHADOW`, `ST_CUTOVER_2C`) | next: #2864 5/5 → merge; 2c-5; ft-1 steps 1-4 |
| 2026-09-29 | #2864 merged 06:39Z at `f3de439fa` (dev-merge conflict with Review Autopilot's direct-to-dev 8f1982095 resolved: `late_healable` + `note_heal_floor` both kept). Its last Greptile fix (abort needs no record) landed after the merge → re-opened as **#2889**. 2c-0..2c-4 are in dev AND main (promotion a137a50ff); prod indexer still runs `ce0df48df` (2c-0 era); every 2c path flag-gated OFF | left: #2889; 2c-5 (F-106 rest of leader pre-lock = the <1 s part, F-110 migration check, manifest flags, alerts); ft-1 steps 1-4; staging; prod |
| 2026-09-29 | **PR 2c-5b built: [#2892](https://github.com/TrenchersAI/solana-terminal/pull/2892)** (`feat/pr2c-5b-rollout`, base dev, parallel to 2c-5a/F-106; touches no `async_main`/shadow/takeover code). **F-110 gate:** standby beat gains `schema` (static identity = build-time hash of `migrations/clickhouse/*` + production `persistence/clickhouse.rs`, comments/whitespace ignored, + `CH_*`/candle/PnL/CH-URL env); `pick_standby` offers only on an equal identity AND the leader's own ensure settled (`schema_settled`), else `aborted_schema` + today's path (a Verify pass on the standby rejected: it INSERTs missing slot pins). **Alerts** `st-indexerd-cutover-alerts.yaml` (prod only, warning tier; one critical w/o pager): NotTransferred per outcome (+ Loki twin, F-120), FreezeSlow >1 s / FreezeWorseThanHandover >10 s, ShadowBroken, ShadowNotJoining, LateFramesHigh >100, ShadowTradeKeysDropped, ProgressPublishFailing; promtool tests pass locally; dashboard row. **Flags** `ST_STANDBY_SHADOW`/`ST_CUTOVER_2C` listed `"0"` in ft template, staging, prod (knobs + `ST_CUTOVER_FAULT` commented in ft); nothing enabled. **Runbook** st-indexerd.md "PR 2c-5: rolling the cutover out" (enable order, one-line rollbacks, T36 reading, migration rule, ft-1 steps 1-4 with pass criteria). New F-120 (old pod's T36 never scraped: proven on `handover_total`), F-121 (ft template: Recreate/1 replica, tee, D4ps too small for two indexers; ft-1 last deployed from ws-v2 without 2c). Task CI green (run 36538111038, 8 new tests executed); local promtool lint + new test file pass. Greptile round 1 4/5 (no inline threads; harden the source hash against SQL-literal edits, test the Loki rule) → PR labelled `autopilot-working`, handed to Review Autopilot; my unpushed fix (byte-for-byte production source hash, Loki log-line contract test) parked as a patch in the agent scratchpad | Autopilot to 5/5 on #2892 (Anand says when); ft-1 prerequisites (F-121) then steps 1-4; prod waits for 2c-5a |
| 2026-09-29 | **PR 2c-5a built: [#2894](https://github.com/TrenchersAI/solana-terminal/pull/2894)** (`feat/pr2c-5a-prelock`, base dev, F-106; no new flag, needs `ST_STANDBY_SHADOW` + `ST_CUTOVER_2C`). A shadow standby builds in the background from its controller's start (`LeaderPrep`, `run_leader_prep`): the takeover schema Verify pass (reads/pins/seeds, no DDL, pin writes refused, kept only when the skip would hold; refreshed 20 min, max age 30 min), the holder-version counter seeded +2^34 above the persisted max (re-seeded at each ack, F-115), 7 Redis connections (`*_with_conn` starts), the platform PG pool, the wallet sets with their tracker running, the program-watch baselines. Its held writer probes retention so a cutover RELEASES IT IN PLACE (`SetFloor(N)`) instead of starting a second writer. After the transfer only: adopt, schema commit (spawns), starts over open connections, `SetFloor(N)`, one CPMM watch hash hydrate (Redis, measured), spawns, go-live; go-live divergence wait 500 → 20 ms and skipped-N aware (F-114), driver joined after go-live (F-116). Source-scan test classifies every await from the wake to the go-live. T36: `phase_ms{post_transfer_boot}`, `post_transfer_step_ms{step}`, `prep_ready`, `prep_part{part}`, `prep_schema_passes_total{outcome}`, `schema_ensure_total{reason="prelock"}`. Also F-113 (a shadow keyed trades without the CH slot pins; prod has the PumpSwap raw-index pin: reconcile/fallback delta could double-apply) fixed for any shadow by running the pass pre-join. F-117 (first-warm-oracle recompute at go-live) open. Flags off: prep only inside `ShadowCtl::new` after its flag; every site falls back to the original call in place (2c-3 boot-order scan unchanged). Fallback takeovers: prep task stopped and joined, everything dropped except the running wallet tracker (reused). Task CI run 1 (36539901782): tests green, clippy 3 lints → fixed; **run 2 (36541258952) green on `8897a0976`**. Greptile 2/5 (3 P1: join on attempted pass not installed pins; wallet seed could stall a takeover; early program-watch seed misses an upgrade) → fixed in `e3709776b` (join on installed pins + 30 s retry; Postgres seeds cancellable, tracker split seed/start; baselines re-read at each ack), task CI run 3 (36542889173) green; re-review 3/5 with one new P1 (with `CH_SCHEMA_FINGERPRINT_SKIP=0` the pre-lock pass returns before reading pins, so the shadow never joins). **PR then labelled `autopilot-working`: handed to Review Autopilot** | ft-1 step 3 must read `post_transfer_boot` + `handover_freeze_ms` < 1,000 ms; merge after review |
| 2026-09-29 | #2889, #2892 (2c-5b), #2894 (2c-5a, dev-merge conflict in st-indexerd.md resolved, CI green, 5/5) merged. **Anand: skip ft-1, test in prod** → **#2895** sets `ST_STANDBY_SHADOW=1`, `ST_CUTOVER_2C=1` in the prod manifest only. 1st deploy after it = today's path; 2nd = first real cutover. Risks noted: node memory (old pod leak 17.4 GB @41h on a 30.5 GiB node with redis), F-104, `ST_INGEST_SOURCE` unverified (secret) | after 2nd deploy: cutover_total, freeze_ms, phase_ms, late frames, SQL proof, rt-canary |
| 2026-09-29 | Prod deploy `0bd5c35d0` 17:58Z (flags OFF): **~38 s pulse gap, IndexerPublishStalled paged** (F-146). Old pod's lock release script failed after a 6.6 s drain (reason not logged) → no handover record → successor waited for the 30 s lock TTL, crash-resumed; 152 slots healed, no loss. #2895 (prod flags ON) merged to dev 19:47Z, not deployed | fix F-146 (log reason, retry, short PEXPIRE on failure, bound candle-repair drain) before the next prod deploy |
| 2026-09-30 | **F-146 root cause**: heartbeat shared the handle's redis-rs ConnectionManager; the 09-27 Redis restart made it reconnect ON the heartbeat's private runtime, which dies at shutdown → release ran on a dead connection. Fix **#2911**: heartbeat's own connection, release retries + fresh-connection fallback + reply-2 idempotency, reason logged, concurrent lane drain (candle repair 1 s). Task CI green incl. a real-Redis reproduction | merge #2911 BEFORE the next prod deploy (it also protects the 2c transfer) |
| 2026-09-29 | **Prod deploy `955303912` 20:44Z** (F-146 #2911 + 2c-5a + flags ON in manifest; old pod `0bd5c35d0` = today's path): release OK (drain 2 s), gap 0, **pause 3,267 ms, first real freeze_ms 3,614** (T36/F-092), schema DDL **skipped** (fingerprint match, schema_ensure 74 ms, was 1,483), leader_boot 2,972 ms, heartbeat on its own connection, new leader publishing `indexer:progress`, `cutover_enabled=1`. Shadow did not join (`no_progress`: old leader published none, expected) | NEXT prod deploy = first real cutover (both pods flagged) |
| 2026-09-29 | **Prod deploy `68466e4c8` 22:42Z = first flags-on deploy**: standby joined Shadow (22:42:34, C+1) but the old leader found `standbys=0` → `aborted_no_standby`, today's path: freeze **3,193 ms**, pause 3,002, gap 0, drain 1 s. Cause **F-152** (bounded SCAN over 360k keys). Fix branch `fix/f152-standby-index` (standby index SET) | first real cutover = the deploy after the one that ships F-152 (the OLD pod must carry the new `read_standbys`) |
| 2026-09-29 | Prod deploy `0450a8009` 23:15Z (ships F-152 #2919; old pod `68466e4c8` still SCAN build): standby joined Shadow 23:15:15, old leader `standbys=0` → `aborted_no_standby` as expected; today's path: pause 3,128 ms, freeze **4,939 ms**, gap 0, drain 2 s | NEXT deploy: old pod carries F-152 → first real cutover |
| 2026-09-30 | Prod deploy `99a7270df` 14:06Z: **F-152 works** (old leader saw `standbys=1`, standby joined Shadow 14:06:45) but **`aborted_schema`** (F-157: source-hash gate, only a visibility change in clickhouse.rs; no DDL change). Today's path: pause 3,520, freeze **8,823 ms** (F-158: 4.7 s snapshot final flush), gap 0 | fix F-157 (gate on the DDL fingerprint, not source text), then the next deploy is the first cutover |
| 2026-09-30 | **#2941 (F-157) merged to dev 14:55Z** at `2aedb105d`: cutover gate on `ddl-<fingerprint>-<shape>-<target>` (Greptile review fixes: ClickHouse target in the identity; standby advertises its KEPT fresh pre-lock pass, survives a failed refresh). Task CI green. Docs follow-up #2943 | promote + deploy: that deploy still takes today's path (old pod has the source-hash gate); the NEXT is the first cutover |
| 2026-10-01 | Prod deploy `d159c9f12` 05:08Z (ships F-157; old pod `99a7270df` = source-hash gate): standby joined Shadow 05:08:09, old leader saw `standbys=1` but `aborted_schema` (old gate, expected). Today's path: pause 3,609 ms, **freeze 4,476 ms**, gap 0, drain 3 s. Real DDL change this deploy (`ddl_changed`, full run, fingerprint `13afe636…` stored 05:08:18 → the new leader now holds its F-157 DDL identity) | NEXT deploy = first cutover, provided it ships no DDL change |
| 2026-10-01 | **FIRST REAL CUTOVER in prod** (deploy `6f9d02d15`, 15:07:46Z, N=452323336): `TRANSFERRED`/`LIVE IN PLACE`, old leader drained, nothing to heal, gap 0; SQL proof: ≤N 22,575 rows = 22,575 keys, >N 20,003 = 20,003 (no duplicates). **Freeze 1,823 ms** (pause 1,678): post_transfer_boot 1,668 ms (F-168), held_apply 5, first_publish 120. Card divergence at N 99/180 (observation) | fix F-168 (post-transfer boot) → target <1 s |
| 2026-10-01 | **F-168 fix PR [#2981](https://github.com/TrenchersAI/solana-terminal/pull/2981)** (`50624c908`, task CI green run 36884481510; MERGED to dev 15:45Z; Greptile P1 fixes in `99658d637` (CI green run 36889198695) still need a follow-up PR): boot-log timestamps put the 1,668 ms post_transfer_boot on ~12 reqwest client builds (native-tls CA-bundle load, 70-150 ms each; the held writer WAS released in place) + the post-lock program-watch seed (the ack re-read never finished). Prep now arms one shared TLS connector (`http_tls`, flags-on only) and keeps a seeded program-watch baseline (leader re-reads it 10 s after go-live, spawned). Expected post_transfer_boot ~200-300 ms, freeze ~0.5-0.7 s. New: F-169 (boot-seed card scan ~70 ms), F-170 (every flags-off boot pays ~1.5-2 s of CA loads) | open the follow-up PR for `99658d637` (re-read waits for an accepted programdata subscription; one-shot programdata update when no filter manager), then the next prod cutover reads `post_transfer_step_ms` against the budget |
| 2026-10-01 | **🎯 UNDER 1 s IN PROD** (deploy `ce850fbeb`, 16:01:42Z, N=452335367, F-168 #2981): `TRANSFERRED` → `LIVE IN PLACE`, **freeze 656 ms**, pause 289 ms, post_transfer_boot **277 ms** (fanout 78, writer 1, cpmm_watch 185, wallets 10, schema 0; prep_ready=true), 915 held frames, old leader drained, nothing to heal, gap 0. SQL proof N±300: ≤N 20,697 = 20,697 keys, >N 5,736 = 5,736 (no duplicates). Card divergence 115/180 (observation, open) | goal met; remaining: cpmm_watch 185 ms, card divergence, monitor next deploys |
| 2026-10-01 | Prod deploy `531be67ba` 18:00:27Z (#2988 in; old pod `ce850fbeb` with F-168): **TRANSFERRED / LIVE IN PLACE, freeze 463 ms** (best), pause 301, post_transfer_boot 283 (fanout 73, writer 0, cpmm_watch 204, wallets 4), gap 0, nothing to heal. SQL N±200: 13,992/13,992, 1,509/1,509 (N+1..N+20: 20/20 slots have trades, 75/slot), 5,329/5,329. Observation: `held_frames=0 held_from=0` at go-live (prior cutovers 915-1,529), data complete; card divergence 119/180 | next levers: cpmm_watch 204 ms, F-169 |
| 2026-10-01 | **F-169 fix PR [#2992](https://github.com/TrenchersAI/solana-terminal/pull/2992)** (`fix/f169-cpmm-watch-prelock`, head `ff9fcefc7`, task CI green run 36905605327 on `6c40d5732` + docs; NOT merged): cutover path only. (1) fanout: the boot-seed registry walk runs inside the seed supervisor on the blocking pool after the first live publish (bounded 2 s), AbortRemaining kept. (2) cpmm_watch: the prep reads `registry:cpmm_watch` at each ack (stream mode, read-only, cancelled by the transfer); the new leader of that proposal applies it with no Redis call; after the go-live it purges expired rows and adds rows persisted after the ack read (`added_since`). Expected `post_transfer_boot` ~10-20 ms (from 283). `first_publish` explained, not changed: 18:00Z had 0 held frames (bounded by N+1 arrival); new F-171 (registry walks on tokio workers across the go-live). |
| 2026-10-01 | Prod deploy `42b02ff1b` 19:22:22Z (F-169 #2992 live): **TRANSFERRED / LIVE IN PLACE, freeze 335 ms**, pause 203, **post_transfer_boot 19 ms** (fanout 3, writer 1, cpmm_watch 4, wallets 8), 178 held frames, CPMM after-transfer re-read added=0, nothing to heal, gap 0. SQL N±200: 15,218/15,218, 1,134/1,134 (20/20 slots, 56.7/slot), 16,098/16,098, no duplicates. Card divergence 123/180 | remaining freeze = slot arrival + first publish (~300 ms); F-171 (CPU walks on tokio workers) next lever |
| 2026-10-02 | Prod deploy `a7ea66b80` (run 37012589018, 13:22Z): indexer cutover **TRANSFERRED, freeze 164 ms** (pause 62, post_transfer_boot 11), gap 0. Run marked FAILED only on `deploy-monitoring` (Apply alert rules). `CanaryMintsStale` paged 13:35Z: **false alarm** (F-173: first canary pass on the new leader picks stale-window mints; pulse.trades continuous) | fix F-173; check the alert-rules apply failure |
| 2026-10-02 | Prod deploy `200010ba4` (run 37041554049, 17:33Z): indexer cutover 17:45:17Z **TRANSFERRED, freeze 387 ms** (pause 96, post_transfer_boot 21, cpmm_watch 11), gap 0, nothing to heal. Run FAILED again on deploy-monitoring (F-174). `IndexerPublishStalled` paged 17:45Z and stays firing: **false alarm** (F-175: 30 s threshold = 30 s scrape interval) | fix F-174 then F-175 |

## Current state and what is left (2026-09-25)

| PR | Branch | Covers | Base | State |
|---|---|---|---|---|
| **#2712** | `feat/zero-downtime-deploy-2b` | Phase A (handover record, standby pre-build + Ready-when-fresh, RollingUpdate, listeners, T12, leader alerts) | dev | **MERGED to dev 2026-09-25** |
| **#2724** | `feat/fix01-restart-heal` | Steps 0-1 (restart_gap), 3 (live frontier), 4 (gap queue), 5 (crash resume, flag off), 7 (healers) | dev (retargeted) | **MERGED to dev 2026-09-25** |
| **#2718** | `feat/fix01-one-dust-rule` | Step 2 one store rule; dust cleanup runbook (dry-run only) | dev | **MERGED to dev 2026-09-25** |
| **#2714** | `feat/fix01-live-loss` | Step 6 v1-graduate blackout fix, reconciler/migration guard | dev | **MERGED to dev 2026-09-25** |
| **#2713** | `feat/fix01-dead-stream` | Step 9 per-stream + never-delivered alerts, `st_indexer_stream_enabled`, tee keepalive, IndexerStreamSilenceStopped (its own idle watchdog dropped: dev's #2697 silence watchdog does the job) | dev | **MERGED to dev 2026-09-25** |
| **#2706** | `feat/source-telemetry` | telemetry batch 1 (T1-T5, T9-T11, T3; T1 queue wait now dev's #2698 metric) | dev | **MERGED to dev 2026-09-25** |

**What is left, in order**

1. **Merge** (Anand's call): #2712 → #2724 (retarget to dev after #2712 lands) → #2718 and #2714 → #2713 → #2706.
   Trap: #2714 vs #2718 touch the same side-pool line; whichever merges second moves the v1 `"raydium"` exemption
   into `store_rule::pumpswap_secondary_pool_mint`. Merge dev first, then main.
2. **ft-1 test** of the merged stack, with the TELEMETRY.md pass numbers: a real rolling deploy (freeze,
   `st_indexer_handover_gap_slots`, `handover_total{outcome="resumed_from_handover"}`); a forced crash with
   `ST_RESUME_FROM_FRONTIER=1` (restart gap recorded and healed ≤30m); the gap queue draining.
3. **Staging, then prod.** Record the prod numbers in TELEMETRY.md "Results" and re-label the findings.
4. **One-off operations, each needs Anand's go:** the 81-hole historic backfill (`GAP_QUEUE_BACKFILL_SCAN=1`, GO given 2026-09-25, #2741); the
   dust cleanup (only days older than 24h, per its runbook); fix F-067 (healer rows dated at insert time) before the
   cleanup's re-dating step.
5. **Follow-ups not built:** PR 2c make-before-break at slot N (<1s); F-056 flaky room orphan-sweep test; F-037
   board-publisher spin fix (after T16 measures it); telemetry batch 2 + T8 (other session).
6. **After merge:** `scripts/ci/task-ci.sh clean` for the six topics; update FINDINGS.md and this log with prod numbers.

## Open checklist (everything in this plan not yet done)

**Rollout and measurement**
- [x] #2714 merged to dev (2026-09-25).
- [x] #2718 merged to dev (2026-09-25; the v1 exemption now lives in the store rule).
- [x] #2712 merged to dev (2026-09-25).
- [x] #2724 merged to dev (2026-09-25).
- [x] #2713 merged to dev (2026-09-25).
- [x] #2706 merged to dev (2026-09-25). **All six in dev**.
- [x] #2740 merged (dev test build; F-078 partial).
- [x] #2742 merged to dev (F-078 complete; Greptile 5/5, CI green).
- [x] #2741 merged to dev (prod flags on: crash resume + 81-hole backfill; Greptile 5/5). After promotion watch `st_indexer_gap_queue_slots` drain and `frontier_resume_total` after promotion.
      Dev first, then main.
- [ ] ft-1: real rolling deploy; record freeze, `st_indexer_handover_gap_slots`, `st_indexer_handover_pause_ms`,
      `handover_total{outcome="resumed_from_handover"}`, two-pod memory at overlap.
- [ ] ft-1: forced crash with `ST_RESUME_FROM_FRONTIER=1`; restart gap recorded and `resolved` within 30 min.
- [ ] ft-1: gap queue drains (`st_indexer_gap_queue_slots` → 0, oldest age < 12h, `results_total{outcome="failed"}` ≈ 0).
      **Open unknown 2026-10-03 (prod, not a finding; from the F-089 re-verification):** the prod backlog drained (backfill_scan 112/112
      resolved, legacy 7,553 resolved + 358 written off), but IndexerGapQueueWalkStarved is firing: `st_indexer_gap_queue_slots{lane="walk"}` 835,
      oldest age 314,135 s (legacy chunk 441740751..441742250, open since 09-29 18:01Z); no walk log line after 10-02 23:49Z; earlier attempts
      requeued "every slot of the range holds Whirlpool/DLMM/CLMM fills that cannot be written yet (AwaitingPrimary)". Why the walk idles with
      no replay work is not determined. Settle: read the walk scheduler's history-hold retry path and the chunk's retry/backoff state.
      Also: holes closed by the backfill scan are missing most PumpSwap fills (F-229), so "resolved" does not mean complete.
- [ ] Staging, then prod (Phase A build-order step 5), each with the chain check; results into TELEMETRY.md "Results",
      findings re-labelled in FINDINGS.md.

**Phase A remaining builds**
- [ ] PR 2b-2: move the ~5.2s of post-takeover spawns (ClickHouse writer start, bridges) before takeover, for a freeze
      under 5s (expected ~8s after 2b).
- [ ] PR 2b-2 **#2780** (5/5, CI green): lock poll 100ms, no duplicate ensure, lanes deferred to first frame → ~4s estimated. Merge, then measure on a deploy.
- [ ] Step 1: schema ensure off the takeover path (`feat/schema-off-takeover`, in progress 2026-09-26).
- [x] PR 2c design written (`fix-01-pr2c-design.md`, 2026-09-26). - [ ] Review it, then build 2c-0..2c-5 → pause < 1s.
- [ ] PR 2c: make-before-break at slot N (< 1s). Gate: 2b-2 live and measured. Two-pod memory now measured OK: new pods run ~9 GB each (was the blocker at 13.8 GiB).
      (~30.3 of 30.55 GiB hot today, so it may need a bigger node during deploys or a smaller warm registry).

**Step 5, before turning `ST_RESUME_FROM_FRONTIER` on**
- [ ] Does botd drop stale signals from replayed trades? (same exposure on the handover path)
- [ ] Measure the 150-slot margin against real cross-producer flush skew.
- [ ] After an anchored boot, mid-life reconnect bands stay non-exact (pump.fun can double-apply within one slot).

**Note 2026-10-03 (prod re-verification of `200010ba4`):** `ST_RESUME_FROM_FRONTIER=1` is **already live in prod** (set in the prod manifest by #2741;
verified live 2026-10-03) and it has been used once: the 2026-09-29 18:01Z crash resumed from the live frontier
(`st_indexer_frontier_resume_total{outcome="resumed_from_frontier"}` 1 on pod `…twgkd`) and its 152-slot margin band was re-ingested and
confirmed (38 inserted / 9,144 present). The three checks above were NOT done before the flag went on, so they stay unticked; tracked as
OQ-S30 in FINDINGS.md ("Not yet proven, from the 2026-10-03 live-data sweep") with how to settle each.

**Step 9 gaps**
- [ ] Stream B idle watchdog (today: alert only).
- [ ] "BlockMeta flows but no transactions" detection (needs T5 live).

**One-off operations (each needs Anand's go)**
- [ ] 81-hole historic backfill: one boot with `GAP_QUEUE_BACKFILL_SCAN=1 GAP_QUEUE_BACKFILL_FROM=441617872`.
- [ ] Re-date the historic F-067 rows (healer rows dated at insert time), before the cleanup's re-dating step.
- [ ] Dust cleanup per `docs/architecture/dust-cleanup-2026-09.md` (only days older than 24h, writers fenced).

**Follow-ups outside this plan's steps**
- [ ] F-056: fix the flaky room orphan-sweep test isolation.
- [ ] F-037: fix the board-publisher spin, after T16 measures it.
- [ ] F-071: mint-ordered reads for the healers (Step 7's structural follow-up).
- [ ] Telemetry batch 2 (T6, T7, T13-T16) and T8: being built by another session; review on report-back.
- [ ] After merge: `scripts/ci/task-ci.sh clean` for zero-downtime-deploy-2b, fix01-restart-heal, fix01-one-dust-rule,
      fix01-live-loss, fix01-dead-stream, source-telemetry.

