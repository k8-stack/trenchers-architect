# Funding-gated bot tasks: end-to-end implementation review

Code-level review of `architect/botd-funding-gated-tasks.md` against `solana-terminal` at
`35c5c31` (origin/main, 2026-09-10). Every `file:line` below is from that commit, read in a
pinned worktree. Live numbers are from prod Prometheus and Loki on 2026-09-10 12:00 UTC.

`BE` = `crates/st-sniper/src/bot_engine.rs`, `WL` = `crates/st-sniper/src/wallet_ledger.rs`,
`FW` = `crates/st-sniper/src/funding_watcher.rs`, `EX` = `crates/st-engine/src/executor.rs`,
`RB` = `crates/st-db/src/repo_bots.rs`, `IX` = `crates/st-indexer/src/bin/st-indexerd.rs`.

Written 2026-09-10. Review only: no production code was modified.

---

## Executive Summary

**Implementation status: Fundamentally incomplete. Nothing in the proposal has been built.**

* No branch, worktree, or migration in either repo contains `run_state`, `run_reason`,
  `run_since`, `run_needed_lamports`, a Funding Router, a dormant sweep, a bootstrap read, or a
  state-aware reconcile predicate. The only `run_state` hits are an unrelated arena test.
  `origin/main` and `origin/dev` differ only by a ClickHouse migration in these crates.
* What runs in prod today is the legacy lifecycle the proposal diagnoses. Its facts check out
  against the code with a handful of corrections listed under "Architecture vs Implementation".
* **Every unfunded bot still owns a full engine task.** The funds check sits after the frame
  clone, gate scoring, watch update and `BotWatchUpdate` emission (`BE:6627-6843`); the derived
  `buys_paused` state gates manual clicks only (`BE:9589`); automatic buys are stopped by the
  ledger reservation reject and a 60 s half-open latch. Prod is at 440 tasks, 2.55 cores, 357
  `insufficient_balance` trade failures per day (168 buy, 189 sell).
* **The proposed wake signal is already dead-ended twice.** `grpc:botwallet:*` frames are written
  to `bots.observed_balance_lamports` and dropped (`wallet_balance_consumer.rs:172-204`), and
  because that write lands first, the funding watcher's "balance increased" comparison never
  fires for active bots, so `FundingEvent` is effectively unreachable for exactly the bots that
  need it (`FW:415`). Recovery for an active bot-wallet bot is the ungated 60 s ledger resync.
* **There is no hysteresis anywhere.** `reeval_buys_paused` re-derives on every 2 s tick with no
  grace, and each edge emits a Loud notification plus a WS event. Prod logs show one paper bot
  flipping paused/resumed every 2 to 10 s for minutes. The proposal's 60 s grace does not exist.
* **The transport the proposal wants to trust is lossy in five separate places**, none of them
  metered: a shared 4096-slot publish channel with a never-exported drop counter, a drain task
  that exits permanently on leader step-down, `LockVacant` silent discards, no slot ordering at
  the consumer, and no bootstrap or replay anywhere.
* **Single-writer-per-region is a manifest promise, not a code one.** There is no lease and no
  fence; the boot guard refuses only `in_memory + REPLICA_COUNT>1 + signing`, and
  `REPLICA_COUNT` defaults to 1 when unset. A second botd in a region would reconcile-spawn and
  double-trade every active bot.
* **Reconcile is correct for its current contract but brittle.** One active row whose `config`
  JSONB fails serde fails the whole region's list, which skips every sweep and also aborts boot.
* **Positions are the real P0 surface.** Below-floor positions latch for 15 min and a deposit
  does not clear the latch; an ambiguous-timeout buy is RAM-only and lost on any stop; a
  curve-phase rehydrate reprices at genesis and can fire stop-loss on its first heartbeat. Every
  one of these gets worse when dormancy multiplies stop/spawn cycles.
* **Paper bots cannot be woken by the proposal as written.** `adjust_allocation` on a bot with no
  live ledger is a silent `Ok` no-op (`BE:3461-3463`), and the 60 s paper resync is per task.
  A dormant paper bot topped up would sleep until something else spawns it.

---

## Architecture vs Implementation

| Architecture requirement | Implemented? | Code location | Correct? | Problems |
|---|---|---|---|---|
| `run_state` / `run_reason` / `run_since` / `run_needed_lamports` columns + CHECK | **No** | none; `bots` schema `migrations/20260427000001_bots_and_admin.sql:73-120` | n/a | Only `state` (6 values, CHECK :77-80) and `observed_balance_lamports` exist. `BuysPausedInfo` is explicitly non-persisted (`types.rs:2238-2257`). |
| Dormant bots have no task | **No** | reconcile desired set `RB:498-513`; `BE:2490-2582` | n/a | `state='active' AND region=$1` only. Balance is never a spawn input (`BE:3505-3925`). |
| `blocked` state for structural failures | **No** | `SpawnBackoff` `BE:2589-2668` | n/a | 60 s to 600 s capped retry forever; 10 Privy no-key bots warn every 10 min (`failures: 97` in today's logs). |
| Funding threshold = `compute_buy_outflow_for` | **Exists (as buy gate only)** | `BE:10864-10892`; `RENT_FLOOR_LAMPORTS` `BE:1173` | Partly | Over-reserves rent floor by 60,720 lamports vs executor (`EX:1709-1711`); paper landing overhead is zeros (`BE:11741-11743`); in blocking mode the executor's own affordability gate is skipped (`EX:2461-2466, 4738-4743`). |
| Exit floor | **Exists (executor reject only)** | `EX:1666-1735`; marker `EX:1827-1830, 4798-4806` | Partly | 2,044,280 on wrapping routes, 895,880 or 5,000 on pump.fun direct; marker emitted only by the Jupiter gate; fee-ATA rent reject is never latched (`EX:2816-2832`). |
| 60 s dormancy grace / hysteresis | **No** | `reeval_buys_paused` `BE:11136-11207` runs every 2 s tick (`BE:5786-5791`) | n/a | No grace, no monotonic timer; live flapping observed. The only timers are the latch's 60 s half-open (`BE:973`) and the sell latch's 15 min (`BE:1036`). |
| Instant wake via `grpc:botwallet` | **No** | `wallet_balance_consumer.rs:145-204` | n/a | Frame is written to one column and dropped; no ledger credit, no `FundingEvent`, no spawn. |
| Redis wallet events published by indexer | **Yes** | `IX:6945-6975`; `events.rs:230` | Partly | Transactions filter (`laser.rs:885-897`), processed commitment, at-most-once, shared 4096 channel (`IX:1267-1288`), drain task can exit permanently (`IX:11146-11166`). |
| 30 s dormant sweep (`getMultipleAccounts`) | **No** | closest: `FW:54-63, 113-119` | n/a | Funding watcher polls draft/funded every 10 s per bot with `getBalance`, active/paused every 30th tick (~5 min). No batching. |
| Bootstrap sweep on (re)subscribe | **No** | `wallet_balance_consumer.rs:121-160` | n/a | Reconnect loop only; the watcher's 5-min widen is the documented safety net (`:41-43`). |
| Reconcile predicate `run_state='running'` | **No** | `RB:498-513` | n/a | See Reconcile Review. |
| Start succeeds unfunded (active + dormant) | **No** | `bot_wallet.rs:446-457`; `bots.rs:3032-3056` | n/a | `observed_balance_lamports == 0` is a 400 (`error.rs:163`); 1 lamport passes; stale value passes; Drained/Archived rows are never refreshed yet restore is gated on them. |
| Open-position handling while dormant | **No** | latch `BE:1062-1109`; rehydrate `BE:5525-5542` | n/a | Latch not cleared by deposit (`BE:5802-5824`); curve rehydrate reprices at genesis (`BE:7666-7683`); `mark_unknown` clears only on a priced held frame (`BE:6972-6980`). |
| Paper handling (allocation-driven dormancy/wake) | **No** | `BE:3454-3480`; `control.rs:448-449` | n/a | Allocation adjust is a no-op without a live ledger; no paper entry in any sweep. |
| Removal of `InsufficientBalanceLatch` | **No** | `BE:973, 986-1019`; checks `BE:6211, 6270, 6824, 7812` | n/a | Still the only automatic buy-side gate. |
| Removal of structural spawn backoff | **No** | `BE:2589-2668` | n/a | Live: 96,526 deferred spawn actions per day, 4,327 non-structural retries per day. |
| Removal of 5-min widen-to-active sweep | **No** | `FW:61, 113-119` | n/a | Still the only backstop for stream loss. |
| Observability (dormant gauge, wake latency, transitions, "funded but dormant" alert) | **No** | `metrics.rs:599-619, 708-715` | n/a | Only `bot_engine_tasks_running` (counts dead registrations too), reconcile counters, `bot_trade_failures_total`. Indexer publish drops are log-only. |

**Corrections to the architecture document's description of "today":**

1. Ledger grounding at spawn is `get_multiple_balances` (a `getMultipleAccounts` call at
   `confirmed`), not `getBalance` (`BE:3335`, `client.rs:996-1016, 735-736`). An RPC failure does
   not fail the spawn: the bot starts with `free = 0`, un-grounded (`BE:3341-3361`).
2. `FundingEvent` on "any observed increase" is true of the watcher code (`FW:415-422`) but
   unreachable for active own-wallet bots because the stream consumer already wrote the higher
   value into the column the watcher compares against.
3. "Only the FIRST refusal per bot is logged at error" applies to the Privy no-wallet path
   (`BE:1660-1682`). Reconcile itself warns on every structural attempt, once per backoff
   interval (`BE:2550-2558`).
4. `spawn_bot` starts two forwarders, not three tasks plus a main loop, and starts them before
   the task is registered (`BE:3690-3703`).
5. The restart cost figure (20 ms/bot) is consistent with the code, but boot also blocks the
   control consumer until every spawn finishes (`main.rs:382-390`).

---

## Critical Findings

### [P0] A below-exit-floor position is un-sellable for up to 15 min after the wallet is funded, and dust positions never close

What happens: when a sell fails with the `token-account rent` marker the mint is latched in
`UnroutableSellLatches` and probed once per 15 min. A deposit clears the buy latch and
re-derives `buys_paused` but never touches the sell latch.

Why: the `Funded` arm only calls `insufficient_balance.clear()` and `reeval_buys_paused`
(`BE:5802-5824`); `blocks_sell` is time-based only (`BE:1088-1093`).

Failure timeline: wallet at 0 SOL, position open; sell fails at t0 and latches; user deposits
at t0+1 min; next probe at t0+15 min. Two prod bots (`4825685e`, `8070c831`) are in this state
today at 63 consecutive failures each, one error log per 15 min.

Impact: inability to exit for up to 15 min after funding; positions below 2,044,280 lamports
of wallet SOL never close and nothing writes them off automatically.

Relevant code: `BE:1036`, `BE:1062-1109`, `BE:10552-10608`, `BE:5802-5824`, `EX:4798-4806`.

Fix: clear `unroutable_sells` entries of kind `below_exit_floor` on any ledger credit or
`Funded` input; make the dormancy wake path call the same clear. Add the scheduled dust
write-off the proposal leaves open (§6).

### [P0] An ambiguous-timeout buy lives only in RAM; any stop or restart loses the position

What happens: when the swap confirmation times out and the finalized requery is inconclusive,
the buy is committed to the ledger at full outflow and inserted into `open_positions` with
`token_amount: 0`, but `record_buy` is never called. A `stop_bot`, a respawn, or a process
restart drops it.

Why: `BE:9019-9099` (commit at `:9037`, RAM insert at `:9072-9086`, no DB write).

Impact: a landed buy the DB does not know about; tokens sit in the wallet untracked. The
proposal's running → dormant → running cycle turns a rare restart-only loss into a routine one.

Fix: persist a `pending`/`unconfirmed` position row before returning from the ambiguous arm,
and have rehydrate reconcile it against on-chain holdings.

### [P0] A curve-phase rehydrate reprices the position at genesis and can fire stop-loss on its first heartbeat

What happens: `rehydrated_pool_state` sets `mark_unknown` only for non-curve phases
(`BE:5535`). For a curve position `real_reserves = None` and empty `events` make
`derive_virtual_reserves` return the genesis constants (`BE:7666-7683`), so the first 2 s tick
prices a mid-curve entry as a deep loss (`BE:7192-7202`).

Impact: an incorrect sell on every spawn of a bot holding a curve position, before any frame
arrives. Dormancy would spawn far more often than deploys do today.

Relevant code: `BE:5525-5542`, `BE:7666-7683`, `BE:7192-7202`, `bot_decision.rs:1803-1880`.

Fix: treat a curve rehydrate as `mark_unknown` until a priced frame, or persist the last mark.

### [P0] Phantom write-off can delete a real position on RPC index lag

What happens: `InsufficientBalance{available:"0"}` on a position older than 180 s triggers
`write_off_position` (DELETE + synthetic loss leg). A lagging `getTokenAccountsByOwner` that
omits the mint combined with a failing direct ATA read yields exactly that error.

Relevant code: `BE:10611-10720` (trigger `:10642-10647`, action `:10659-10670`),
`EX:2762-2765`, `writeoff.rs:417-426`.

Fix: require two independent confirmations (or a finalized `getAccountInfo` on the ATA) before
an automatic write-off.

### [P1] No region lease or fence; single-writer is enforced only by manifests and an env default

What happens: `assert_wallet_ledger_safe` refuses only `InMemory && replica_count > 1 &&
signing_enabled` (`wallet_ledger_bootguard.rs:100-110`), `REPLICA_COUNT` defaults to 1 with a
warn when unset (`:135-156`), and the heartbeat cross-check is `error!` only
(`st-botd/src/lib.rs:243-262`). Prod is `replicas: 1` + `Recreate`
(`k8s/frankfurt/apps/st-botd.yaml:15-17`).

Impact: a second botd in a region (mis-scaled deployment, a `BOTS_IN_API=1` st-api next to
botd) reconcile-spawns every active bot in both processes and double-trades. The proposal
states "botd is the single writer per region, so there is no seq fence to race"; that is a
deployment fact, not a code property, and the Funding Router would inherit it.

Fix: fenced lease per region (the R23 work referenced in project notes is not on this commit).

### [P1] One active row with bad `config` JSON fails the region's reconcile list and aborts boot

What happens: `row_to_record` returns `Err` on serde failure (`bot_lifecycle.rs:300-302`) and
`list_active_in_region` collects into `Result<Vec<_>>` (`:761-772`). Reconcile records
`list_err` and returns (`BE:2503-2508`); `run()` returns `Err` at boot (`BE:2151`) and
`main.rs:336-338` exits.

Impact: one poisoned row = no healing for the whole region and a crash-looping botd.

Fix: map per-row errors to a skip + metric; never fail the list.

### [P1] `FundingEvent` is unreachable for active own-wallet bots; the wake proposal builds on a channel that never fires

Why: the stream consumer writes `observed_balance_lamports` within a slot
(`wallet_balance_consumer.rs:172-183`); the watcher's every-30th-tick sweep then reads
`observed > bot.observed_balance_lamports` (`FW:415`) and sees no increase.

Impact today: latch clears only via its 60 s half-open; `buys_paused` clears via the 60 s
resync + 2 s tick. Deposit → first buy possible is bounded at ~62 s for bot-wallet bots,
better than the doc's "60 s to 5 min" but only because the bot-wallet resync is ungated
(`BE:807-820`). The doc comments on both the latch and `reeval_buys_paused` still describe
the pre-cutover privy-skip world (`BE:957-970`, `BE:11130-11134`).

### [P1] No hysteresis on the funding predicate; notification and WS spam under oscillation

What happens: `reeval_buys_paused` runs at task start, every 2 s tick and on `Funded`
(`BE:5747, 5791, 5832`) with a bare `spendable < needed` predicate. Each None→Some edge emits
`BotBuysPaused` (Loud, `top_up`), each Some→None emits `BotBuysResumed`; rows are inserted
with no dedup key (`main.rs:1730-1732`, `repo_bot_notifications.rs:108-131`).

Evidence: prod bot `a2d4d270` flipped paused/resumed at 12:08:04, :08:20, :08:22, :08:24,
:11:12, :11:24, :11:26, :11:28, :11:36, :11:38, :12:42, :12:44.

Impact: with dormancy hung on this predicate, a bot near threshold would stop/spawn every few
seconds (each spawn = 3 to 4 DB reads + 1 RPC + rehydrate). The proposal's 60 s grace must be
built, monotonic, and reset by reservations and in-flight state, none of which exist.

### [P1] Pause/archive racing a spawn leaves a task trading un-flagged for up to 10 s

What happens: `spawn_bot` checks `state == Active` once (`BE:3548-3559`). If the Stop command
is consumed before the spawn takes the per-bot lock, `stop_bot` no-ops on "not running"
(`BE:3946-3950`) and the spawn then registers a task with `stopping = false`.

Recovery: next reconcile tick's `to_stop` (≤ 10 s; ≤ 20 s right after boot because the first
tick is skipped, `BE:2424`). Buys are not gated in that window.

Relevant code: `BE:3539-3559`, `BE:3946-3950`, `routes/bots.rs:3167-3200`.

### [P1] Start gate reads a DB snapshot that can be minutes to forever stale, and passes on 1 lamport

What happens: `enforce_go_live_balance` compares `observed_balance_lamports == 0`
(`bot_wallet.rs:453`) from the request's `lifecycle.get()`. Writers: watcher every 10 s for
draft/funded, ~5 min for active/paused, never for drained/archived or legacy privy
(`FW:113-119, 340-346`); the stream consumer; the dashboard read-through.

Scenarios: 0 → 400; 1 lamport → passes, bot spawns, ledger grounds at 1, buys paused forever
with a 60 s-cadence "would reject"; below threshold → same; stale-high after a withdrawal →
passes; wallet funded seconds ago with no writer fired → 400.

### [P1] Redis publish path drops silently in four places and the only counter is never exported

* Shared 4096-slot `try_send` channel with all wallet lanes; `wallet_pub_dropped` is an
  `AtomicU64` never read into Prometheus (`IX:1267-1288`, `:9439-9440`).
* Drain task exits for the process lifetime on `stepped_down()` or `FencedOut`
  (`IX:11146-11166`); nothing respawns it.
* `LockVacant` silently discards while the leader key is absent (`IX:11167-11169`).
* Consumer ignores `slot`; last-write-wins (`wallet_balance_consumer.rs:145-149`,
  `events.rs:202-210`).
* No replay: prod pins `ST_RESUME_FROM_SLOT=0` (`k8s/frankfurt/apps/st-indexerd.yaml:193-207`).

Impact for the proposal: the "one slot" wake has no floor other than the sweep, and the sweep
does not exist yet.

### [P1] Paper wake path does not exist and the proposal's "in-process, instant" claim is wrong as written

`adjust_paper_allocation_in` returns `Ok(())` when the bot has no live ledger
(`BE:3461-3463`). The 60 s paper resync iterates running tasks only (`BE:836-856`). A dormant
paper bot that is topped up sleeps until something else spawns it.

Fix: the `AdjustAllocation` handler must call `spawn_bot` when the target is dormant, and the
dormant sweep must include paper bots using `free_balance_lamports` (`RB:1261-1285`).

### [P1] Orphaned reservations are never recovered; on the Redis backend they survive restarts

`resync` subtracts every inflight entry, `Open` included (`WL:626-634`, `RESYNC_LUA`
`WL:1131-1156`); the reaper counts and never refunds (`WL:649-657`); `ReservationToken::drop`
is inert (`WL:179-197`). The ticker comment claiming orphans are "RECOVERED" (`BE:2333-2340`)
is wrong. In-memory ledgers reset only when the user's last task stops. Direction: starvation,
not overspend. Under dormancy, a starved ledger reads as "unfunded" and would put a funded bot
to sleep.

### [P1] Structural refusals never terminate; live bots with no delegated wallet burn a warn every 10 min forever

10 active Privy bots with no `bot_wallets` row hit `has no encrypted_secret_key`
(`BE:4443-4448`) → structural → 600 s cap (`BE:2589-2668`). `failures: 97` today. The
proposal's `blocked` state is the fix; today nothing surfaces these to the user.

---

## Reliability / Failure Matrix

| Dependency | Failure | Immediate behavior | Retry | Fallback | Worst case | Recovery | Unintended spend? | Permanently dormant? | Running unfunded? | Duplicate tasks? | Lost positions? |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Redis (pub/sub) | outage / blip | `wallet_balance_consumer` stream ends, reconnect 1→30 s (`:121-160`); `bots:events` and `botcmd` also degrade | yes | funding watcher 5-min widen; reconcile 10 s heals commands | frames lost for the outage; `observed_balance` stale | watcher sweep, dashboard read-through | no | n/a today (would be for proposal without sweep) | yes, unchanged (tasks keep running) | no | no |
| Redis (ledger backend) | outage | `RESERVE_LUA` errors → `LedgerReject::Backend`, buy refused (`BE:8133-8137`) | per buy | none | no buys | Redis back | no | n/a | n/a | no | no |
| Redis (leader key) | key expires | publisher `LockVacant` discards (`IX:11167-11169`); if epoch lost, drain task exits forever (`IX:11146-11151`) | none for drain task | watcher poll | balance frames dead until indexer restart | restart st-indexerd | no | proposal: yes without sweep | n/a | no | no |
| LaserStream | disconnect | supervisor rebuilds request (`laser.rs:2290-2298`), resumes at live edge | yes | watcher poll | deposits during gap unseen on stream | watcher | no | see above | n/a | no | no |
| Helius RPC `getMultipleAccounts` (spawn grounding) | error | spawn succeeds with `free=0` un-grounded (`BE:3341-3361`) | 60 s resync (`BE:807-820`) | executor's own `getBalance` when headroom `None` (`BE:1442-1449`) | funded bot refuses buys for ≤60 s, may bell "underfunded" | resync | no | proposal: a wake could immediately re-sleep | no | no | no |
| Helius RPC (resync ticker) | error | whole tick skipped (`BE:703-718`) | 60 s | none | ledger stale for N×60 s | next good tick | no (stale-low starves, stale-high caught by simulation `EX:1585-1592`) | n/a | n/a | no | no |
| Helius RPC (`getBalance` in watcher) | error | per-bot skip (`FW:287-294`) | 10 s / 5 min | stream | `observed_balance` stale | next tick | no | n/a | n/a | no | no |
| Postgres | outage | reconcile `list_err` skips tick (`BE:2503-2508`); spawn `NotFound`/`Database` retried each tick; consumer drops frames | 10 s | none | no healing; tasks keep running | DB back | no | n/a | yes | no | persistence failure after a landed sell keeps position (`BE:10399-10420`) |
| Postgres | one bad `config` row | list fails region-wide; boot fails | every tick / crash loop | none | region has no healing / no botd | repair row | no | n/a | yes | no | no |
| botd process | crash | all tasks gone; boot re-lists and serially respawns (`BE:2450-2458`) | n/a | reconcile | ambiguous-timeout buys lost (`BE:9019-9099`); floors reset; Redis orphans persist | restart | no | n/a | n/a | no | **yes** (RAM-only positions) |
| st-indexerd | restart / failover | new leader seeds registry from DB (`IX:11279-11309`); no balance replay | n/a | watcher | deposits in gap unseen on stream | watcher | no | see above | n/a | no | no |
| Privy delegation | wallet not delegated | `resolve_privy_signer` `None` → `Validation` → structural backoff (`BE:1651-1682`, `:4443-4448`) | 60→600 s | none | warn forever, user never told | human | no | n/a (never spawns) | no | no | no |
| Key management (keystore) | unseal error | `App(..)` variant not verifiable; if not `Validation` it is retried every 10 s | 10 s | none | warn every tick | human | no | n/a | no | no | no |
| Config | invalid trading params | `InvalidConfig` → structural backoff | 60→600 s | none | warn every backoff | human | no | n/a | no | no | no |
| Config | serde-invalid JSON | see Postgres bad row | | | region outage | human | | | | | |

---

## State Machine Review

### User state (`bots.state`)

Values: `Draft, Funded, Active, Paused, Drained, Archived` (`types.rs:927-943`; DB CHECK
`20260427000001:77-80`). Edges (`bot_lifecycle.rs:230-269`): Draft→{Funded, Archived};
Funded→{Active, Drained, Archived}; Active→{Paused, Drained, Archived}; Paused→{Active,
Drained, Archived}; Drained→Archived; Archived→{Active, Draft}; identity allowed. No
Draft→Active edge (Start promotes through Funded first, `bots.rs:3064-3068`).

The transition write is read-check-write with no `WHERE state=` and no version
(`RB:662-683`); only `restore_admit` is atomic (`RB:1905-1925`). Nothing in st-api sets
`Drained` (`withdraw_to_main` inside st-sniper not traced).

### Engine state (what actually exists)

There is no persisted engine state. The runtime axis is a union of four in-RAM things:

* task registered and `!is_finished` (`BE:4253-4259`),
* `InsufficientBalanceLatch` per task (`BE:986-1019`),
* `buys_paused_snapshots` per bot (`BE:2059`, display only),
* `UnroutableSellLatches` per (bot, mint) (`BE:1062-1109`).

```text
                     ┌──────────── bots.state != active ────────────┐
                     │                                              │
 [no task] ──reconcile/botcmd Start (state=active)──▶ [task: full feed]
     ▲   ▲                                            │      │      │
     │   │ structural refusal: backoff 60→600s,       │      │      └─ executor InsufficientBalance
     │   │ retried forever (no terminal state)         │      │           → latch 60 s half-open
     │   │                                             │      │           (buys only, feed continues)
     │   └── stop_bot (Pause/Archive/reconcile orphan) ◀┘      │
     │                                                        └─ ledger free−floor < outflow
     └── task panic → dead registration → respawn                → buys_paused (manual clicks only)
```

Actual transition table (today):

| Current | Event | Code path | Result | Matches proposal? |
|---|---|---|---|---|
| Active + task | balance below one buy | `reeval_buys_paused` `BE:11136` (2 s) | `buys_paused` set, Loud bell, **task continues, full feed** | ❌ no dormancy |
| Active + task | executor insufficient | `BE:8983` | latch 60 s; auto-buys skipped; sells continue | ❌ |
| Active + task (paused buys) | deposit | ledger resync ≤60 s (`BE:807-820`) → tick clears | buys resume ≤62 s; bell | ❌ not one slot |
| Active + task (paused buys) | dust deposit | same | numbers refreshed silently (`BE:11191-11196`) | ✅ |
| Active + no task (structural) | wallet delegated | next backoff expiry ≤600 s (`BE:2534-2538`) | spawn | ❌ should be ≤ one reconcile |
| Active + no task (structural) | 60 s..600 s | `SpawnBackoff` | warn, retry | ❌ should be `blocked` |
| Paused + task | Pause | `bots.rs:3188-3200` → `stop_bot` `BE:3938` | task exits; cannot sell positions (`BE:5808-5811`) | ✅ (unchanged) |
| Active + task | Archive | 409 if positions (`bots.rs:3020-3031`) else stop + sweep | stopped | ✅ |
| Active + task | botd restart | boot re-list, serial spawn (`BE:2450-2458`) | respawn, rehydrate | ✅ |
| Active + task | task panic | `running_bot_ids` filters `is_finished` → `to_spawn` | respawn under lock (`BE:3130-3145`), exit cleanup skipped | ✅ (floor leaks) |
| Active + task | DB row deleted | not possible while Active (`bots.rs:3335`) | n/a | n/a |
| Paused + task | (should not exist) | reconcile `to_stop` ≤10 s | stopped | ✅ |

Missing transitions the proposal requires: running→dormant, dormant→running (stream or
sweep), any→blocked, blocked→running, dormant→stopped, and "Start below threshold → dormant".
None exist. Invalid combination that exists today: `state=active` with no task for 600 s
stretches and no user-visible reason.

---

## Reconcile Review

* **Cadence:** 10 s (`BE:330`), `MissedTickBehavior::Delay`, first tick skipped (`BE:2424`),
  enabled only in botd (`st-botd/src/lib.rs:312`). Boot rehydrate is a separate serial pass.
* **Query:** `SELECT … FROM bots WHERE state = 'active' AND region = $1` (`RB:498-513`). No
  paper/live split, no balance, no `bot_wallets` join, no ORDER BY, no LIMIT. Indexed by
  `idx_bots_region_state` (`20260427000001:120`).
* **Desired set:** every Active row in the region. **Does not check** `run_state` (absent),
  balance, live vs paper (decided inside spawn from `paper_mode`, `BE:3591`), or dormant vs
  blocked (both absent).
* **Live set:** `tasks` DashMap filtered by `!join.is_finished()` (`BE:4253-4259`). A dead
  registration counts as missing; `bot_engine_tasks_running` counts `tasks.len()` and is
  therefore over-reported by dead entries (`metrics.rs:708-715`, `BE:3143, 4000`).
* **Plan:** pure set diff (`BE:2702-2715`), HashSet order, serial `spawn_bot` then serial
  `stop_bot` (`BE:2535-2577`); one slow spawn stalls the sweep.
* **Idempotency:** per-bot `tokio::Mutex` via `lifecycle_locks` (`BE:3099-3104`), early
  `task_is_live` no-op (`BE:3534-3537`), `register_task_if_absent` prunes dead entries and
  aborts a racing duplicate (`BE:3130-3145`, `BE:3870-3896`). Two in-process callers cannot
  double-spawn (`BE:28963-29010` test). **Cross-process is not covered** (no lease).
* **Spawn/stop ordering vs API:** st-api writes the FSM first, then XADDs the command
  (`bots.rs:3167-3200`); botd consumer fences by `seq` in RAM (`control.rs:339-358`), ACKs on
  Ok and Err (`:752-757`). The doc's claim that a Stop "commits paused under the lock" is not
  how production works (`BE:2470-2473` vs `bots.rs:3167-3179`); correctness relies on
  write-before-publish plus reconcile.
* **Races:**
  * reconcile vs stop: Stop consumed before spawn locks → un-flagged task for ≤10 s (P1 above).
  * reconcile vs a future Funding Router: both would call `spawn_bot` in-process → serialized
    by the lock; the second sees the live task. Safe. But today's reconcile would **respawn a
    dormant row every 10 s** because it ignores any funding column; the predicate change in
    the proposal is mandatory before dormancy can exist at all.
  * task decides dormant → persists → reconcile reads old snapshot → spawns: prevented only if
    `spawn_bot` re-reads `run_state` under the lock the same way it re-reads `state`. Today it
    re-reads `state` only (`BE:3539-3559`).
  * bot deleted mid-sweep: `NotFound` is non-structural, retried once, then leaves the set.
* **Restart:** boot list once (`BE:2151`), fails the process on error; serial spawn; control
  consumer starts after (`main.rs:382-390`); reconcile first sweep ≥20 s later; backoff state
  is loop-local so structural bots are retried immediately at boot (`BE:2420`).
* **Two botd instances:** each reconciles the full active set; only manifests prevent it.
* **Region ownership / fencing:** none in code. Heartbeat is write-only
  (`repo_engine_heartbeat.rs:36-56`).
* **Redis delayed:** irrelevant to reconcile (DB-driven); botcmd lag is healed by the sweep.
* **Deposit/withdrawal adjacent to a tick:** irrelevant today (balance not an input); under
  the proposal the reconcile must never spawn from a stale `run_state` snapshot without
  re-reading it under the lock.
* **Live numbers (24 h):** 96,526 `spawn/deferred`, 4,327 `spawn/err` (non-structural retries
  every 10 s), 17 `spawn/ok`. The `err` set is not visible in Loki at 30 min lookback; classify
  by adding the error string to the metric label set.

---

## Funding / Balance Review

| Source | Cadence | Commitment | Consumer | Authoritative for |
|---|---|---|---|---|
| Wallet ledger `free` (running counter, `WL:417-454`) | grounded at spawn (`BE:3329-3336`), resync 60 s (`BE:749-825`), mutated by reserve/commit/release/credit | confirmed | `try_buy` reservation (`BE:8134`), `reeval_buys_paused` (`BE:11146`), executor headroom (`BE:1442-1449`) | **buying** (only source spent against) |
| `bots.observed_balance_lamports` | stream ≈1 slot; watcher 10 s (draft/funded) / ~5 min (active/paused) / never (drained/archived, legacy privy, paper) | processed (stream) / confirmed (watcher) | Start gate (`bot_wallet.rs:453`), dashboard | **activation**, display |
| LaserStream `post_balances` | ≈1 slot | processed | `wallet_balance_consumer` → column only | nothing else |
| Executor `getBalance` at sell time | per sell | confirmed | exit-floor gate (`EX:1666-1735`); skipped for buys in blocking mode | **selling** |
| Paper `free_balance_lamports` (`RB:1261-1285`) | spawn seed, 60 s resync (`BE:836-856`), botcmd adjust | DB | paper ledger | paper buying |

Inconsistencies:

* **Funded vs unfunded disagreement:** ledger says unfunded (orphaned reservation, ungrounded
  spawn, stale-low resync, rent floor debited until resync `BE:8583`) while the column and chain
  say funded. Direction: bot refuses to buy. Reverse case: Redis `free()` cache hint stale-high
  (`WL:1838-1852`) while executor gate is skipped (`EX:2461-2466`); simulation is the last
  defence.
* **Threshold mismatch:** ledger buy threshold uses `RENT_FLOOR_LAMPORTS = 2,105,000`
  (`BE:1173`); executor uses `5,000 + 2,039,280 + reserve` (`EX:1709-1711`). Ledger is
  60,720 lamports stricter. Paper `landing_overhead` is zero (`BE:11741-11743`), so a paper
  bot's threshold omits priority fee and tip.
* **"Exactly at threshold":** `spendable < needed` pauses; `spendable == needed` allows the buy
  and `reserve` admits at `free >= need + floor` (`WL:522-531`). Consistent.
* **Balance ≥ threshold but tx fails:** dynamic rail tip above the planned minimum; post-gate
  priority bump ≤9,999 lamports on Jupiter sells (`EX:4815-4819`); fee-ATA rent 2,039,280 when
  the treasury ATA is missing (`EX:2816-2832`); sim-only failures with the executor gate
  skipped.
* **Balance < threshold but tx would succeed:** ledger's extra 60,720 lamports; rent floor still
  debited for an open buy until resync; ungrounded ledger (`free=0`) on a funded wallet.
* **Rounding/overflow:** all `u64` with `saturating_add`, fee as `u128` floor division
  (`BE:10877-10880`). No f64. i64 conversion at the consumer only (`:172-181`).
* **Wallet rent-exempt minimum (890,880):** reserved only when the wallet already holds it
  (`EX:1704-1708`); a sub-rent wallet may be spent down to 5,000 on pump.fun.

---

## Wake Path Review

```text
SOL transfer (any signer)
  │ ok: recipient is a writable key → matches account_include        laser.rs:885-897
  │ FAIL: wallet not in filter (delegated <~64 s ago; >50k cap; not privy/live;
  │       no bot_wallets row)                                          IX:11238-11239, 11701-11745
  ▼
Helius LaserStream frame, processed, vote=false failed=false
  │ FAIL: stream down / reconnect gap → no replay (ST_RESUME_FROM_SLOT=0)
  ▼
st-indexerd: post_balances[idx] → send_wallet_pub                    IX:6945-6975
  │ FAIL: 4096-slot shared channel full → dropped, counter never exported   IX:1267-1288
  │ FAIL: drain task exited (step-down / fenced) → all frames dropped forever IX:11146-11166
  │ FAIL: LockVacant → silently discarded                              IX:11167-11169
  ▼
Redis PUBLISH grpc:botwallet:{pubkey}                                  live_fence.rs:68-78
  │ FAIL: at-most-once; consumer disconnected → lost
  ▼
botd wallet_balance_consumer (psubscribe, 512 buffer)                 wallet_balance_consumer.rs:74
  │ FAIL: DB error → frame dropped; slot ignored → older frame can overwrite
  ▼
UPDATE bots.observed_balance_lamports                                  RB:981-1002
  ▼
[END]  no wallet→bot map, no threshold, no spawn, no ledger credit, no FundingEvent
```

Today's actual wake for a running bot: ledger resync tick ≤60 s (`BE:807-820`) → next 2 s
tick clears `buys_paused`; latch clears on its own 60 s half-open. For a bot with no task
(structural) nothing wakes it but the backoff expiry. For a Draft bot: watcher 10 s poll →
`Funded` → (Start) → spawn.

Fallbacks per failure: filter miss and every stream/Redis loss → funding watcher 5-min widen
(writes the column only) and the 60 s ledger resync (the only thing that actually re-enables
buys). Nothing bootstraps on subscribe.

---

## Dormancy Path Review

Nothing implements running → dormant. The closest existing path is running → buys paused:

```text
2 s tick → reeval_positions → reeval_buys_paused              BE:5751-5791
  spendable = free − floor < outflow ?                          BE:11146-11149
    yes, prev None → DashMap insert, emit_log, BotBuysPaused    BE:11162-11189   (Loud bell, top_up)
    yes, prev Some → silent numbers update
    no,  prev Some → remove, BotBuysResumed
  task continues: feed, gates, watch, WS, sells, manual clicks refused
```

Ordering gaps relative to the proposal's required sequence:

* No grace timer, no reservation check, no in-flight check.
* No persistence step exists; a crash leaves nothing to reconcile from.
* If dormancy were wired to `stop_bot` today: `stop_bot` removes the task from the map before
  the task observes `Stop` (`BE:3946-3961`), does not await the join (`BE:4001-4003`), and the
  task finishes an inline swap before checking `should_stop` (`BE:5795-5801`). A fill is not
  lost by a stop, but an ambiguous-timeout buy is (RAM-only, P0 above). Reservations are
  settled by the in-flight buy itself; the per-user ledger `Arc` is dropped if this was the
  user's last task (`BE:3978-3990`), so an in-flight reservation on a shared ledger is
  orphaned by the drop and re-grounded on the next spawn (conservative).
* Crash windows for the proposed ordering: persist dormant then crash → reconcile (with the
  new predicate) leaves it dormant, sweep wakes it: safe. Stop task then crash before persist
  → reconcile respawns: safe. Notification sent then DB rollback → user told "sleeping" while
  the bot runs: cosmetic. Router registration failure after persist → sweep is the only wake.

---

## Adversarial Scenarios

Expected = the proposal. Actual = code at 35c5c31. Severity is for enabling the proposal on
top of this code unchanged.

**A. Deposit exactly at threshold.** Ledger admits at `free >= need + floor`; `spendable ==
needed` is not paused. Actual: buy allowed after the ≤60 s resync. Failure: none. P3 latency.
`WL:522-531`, `BE:11150`.

**B. Deposit one lamport below.** Stays paused; numbers refresh silently. The proposal says
update `run_needed_lamports`; today only `BuysPausedInfo` numbers change. Correct. `BE:11191`.

**C. Deposit then immediate withdrawal.** Stream: two frames; consumer last-write-wins with no
slot guard, so a delayed higher frame can leave the column stale-high (`wallet_balance_consumer.rs:145-149`).
Ledger: resync reads the net confirmed balance. Actual: correct spend decisions, wrong
dashboard/Start gate. P2. Proposal risk: a router waking on the stale-high frame spawns, the
confirmed ground disagrees, bot re-sleeps after grace (one wasted spawn, as the doc predicts).

**D. Withdrawal during buy.** Reserve taken (`BE:8134`), executor gate skipped (headroom
`Some`), withdrawal lands, simulation rejects (`EX:1585-1592`), `release` (`BE:8944-8953`),
latch trips, `BotError insufficient_balance` bell. Actual: no loss. P2 (bell per attempt).

**E. Withdrawal during sell.** Sells take no reservation (`BE:9997-10000`); executor gate
runs at sell time; if below floor → marker → 15-min latch. Deposit does not clear it. P0
(above).

**F. Redis message lost.** Today: column stale until watcher 5-min sweep; buys unaffected
(ledger resync). Proposal: dormant bot sleeps until the sweep, which does not exist. P1.

**G. Redis duplicate message.** Consumer UPDATE has `IS DISTINCT FROM` (`RB:990-994`); no
task effect. Proposal: router must be idempotent; `spawn_bot` is (lock + `task_is_live`).
Safe.

**H. Redis out-of-order.** 1 SOL, 0.05, 1 SOL arriving as 1, 1, 0.05 → column ends at 0.05.
No slot guard. P2 today; P1 under a router that trusts the last frame.

**I. botd restart during deposit.** Consumer not subscribed → frame lost; boot spawn grounds
the ledger with a confirmed read (`BE:3329-3336`), so the running bot sees the deposit
anyway. Actual: correct. Proposal: a dormant row would need the bootstrap sweep. P1 without it.

**J. Indexer restart.** Registry reseeds from DB (`IX:11279-11309`), stream resumes at live
edge, no replay. Frames in the gap lost. Same fallback story as F.

**K. RPC outage during wake.** Spawn grounding fails → `free=0` un-grounded; every buy refused
until a good resync (`BE:3341-3361`). Proposal: a fresh wake immediately fails its threshold
and would go back to dormant after grace; sweep re-wakes on the next RPC success; loop of
spawn/sleep every ~90 s while RPC is bad. P2 (needs "grounding failed" to hold, not sleep).

**L. RPC outage during dormancy decision.** Resync skips the tick (`BE:703-718`), ledger
holds its last value; reservations still subtract. Direction: stale-low → sleep a funded bot
(P1 for the proposal); stale-high → simulation catches.

**M. Reconcile races wake.** Both in-process through `spawn_bot`; per-bot lock serializes;
second sees live task. Safe (`BE:3512-3537`, `BE:3870-3896`). But reconcile must read
`run_state` under the lock or it will respawn a bot the task just put to sleep.

**N. Reconcile races stop.** Un-flagged task for ≤10 s (P1 above).

**O. Duplicate spawn.** In-process: prevented. Cross-process: not prevented (no lease). P1.

**P. Missing delegated wallet.** `resolve_privy_signer` `None` → Validation → 60→600 s backoff
forever, error once then debug (`BE:1651-1682`). User sees "Active", bot never runs, no
notification. P1 (proposal's `blocked`).

**Q. Delegation arrives.** Indexer filter ≤~64 s (`IX:11321-11340, 11839`); reconcile retries
at the backoff expiry (≤600 s); a `Start` from the API spawns at once through the command
path, which skips the backoff (`control.rs:243`). P2.

**R. Wallet mapping stale.** No map exists in botd; the consumer joins `bot_wallets` per
frame (`RB:248-255, 981-1002`), so it is never stale, but a wallet in `retired` state or with
no row is a silent 0-row no-op (`:185-191`). Proposal's in-RAM map must handle create,
delegate, retire, and bot delete; today's schema gives 1:1 (`20260803000002:19-25`).

**S. Active bot, open position, insufficient balance.** Task runs full feed, sells fail every
probe (15 min), one error log per probe, `time-exit fired` INFO every 2 s if reason is
DeadToken/StaleProfit (`BE:7255-7263, 7567-7585`). Two prod bots today. P0 for exit, P3 for
noise.

**T. Balance between exit floor and buy threshold.** Buys paused (display) and refused by the
ledger; sells allowed; feed at full cost. Proposal keeps the task (correct per §2.2). Today
correct except cost.

**U. Paper allocation insufficient.** `PaperSpent` flapping at 2 s with bells (live evidence).
No latch (`BE:8302-8320` bells `funds` once per task life on a ledger reject). P1 noise; P3
cost.

**V. Paper allocation increases.** botcmd `adjust_allocation` credits a live ledger
(`BE:3454-3480`); dropped command healed by 60 s resync. Works today because the task exists.
Proposal: no-op on a dormant bot (P1 above).

**W. Bot paused while dormant.** Today: Pause on a bot with no task → `stop_bot` no-op, FSM
paused. Proposal: `run_state` must be cleared or ignored for non-active rows; reconcile
predicate must AND both. Design gap, not a code bug yet.

**X. Bot archived while waking.** Archive → 409 if positions; else FSM archived then Stop
command; if the wake spawn holds the lock, stop waits and removes it; if the Stop was consumed
first, un-flagged task ≤10 s (N). P1.

**Y. Bot deleted while dormant.** Delete refuses Active rows (`bots.rs:3335`) and requires a
retired wallet (`repo_bot_wallets.rs:427-487`). Under the proposal a dormant bot is still
Active, so delete is refused until paused. Consistent; the router map must drop the entry on
archive/delete.

**Z. DB updated but crash before task transition.** Today the only DB-then-runtime pair is
FSM write then botcmd XADD; a crash between them is healed by reconcile in ≤10 s. Proposal:
persist-first is the right order; reconcile with the new predicate converges. Safe if the
predicate is implemented; unsafe (respawn loop) if it is not.

---

## Performance Review

Live baseline (2026-09-10 12:00 UTC, prod): 440 engine tasks (41 live owners running), 2.55
cores, signals rate 117/s → ≈51k frame clones/s, `botd_events_dropped_total` 21.9M
cumulative, `botd_events_lagged_total` 164.6M cumulative.

What an unfunded bot still pays per frame, all before any funds check (`BE:4891-4893`,
`BE:6650-6806`): full `SignalsEvent` deep clone into the 256-slot mailbox; `FrameKey` string
clones and dedup; `evaluate_buy_signals`; `migration_entry_qualifies`; `pool_states` clone
insert; candidacy; `tally_gates` DashMap upserts; `watch.update` retain + LRU sort past 30;
`BotWatchUpdate` publish (250 ms/mint throttle); `watch_snapshots` clone ≤1/s. Then
`entry_trigger`, then `blocks_buy()` (`BE:6824`). Heartbeat every 2 s: `pool_states.retain`,
trade-clock carry write, `reeval_buys_paused` (`BE:5751-5791`). `buys_paused` suppresses
none of it; the latch suppresses only `handle_new_token` state allocation (`BE:6211`).

So the proposal's premise holds: dormancy is the only lever that removes the clone, the gate
scoring, the watch set, the events, the 2 s heartbeat and ~4 MB per task. Nothing in the
current code gives a partial reduction.

Hidden work the proposal would add: per wake 3 to 4 DB reads + 1 `getMultipleAccounts` +
rehydrate (`BE:3539, 3612, 3824, 4431, 4437`, `BE:5619`); a 30 s `getMultipleAccounts` over
all dormant wallets (≤100 per call, throttled background class `client.rs:996-1016`), at ~400
dormant wallets that is 4 calls per 30 s, negligible; reconcile and boot remain serial with no
pacing (`BE:2535-2577`, `BE:2450-2458`), so a burst of wakes stalls the sweep.

---

## Observability Gaps

Present: `bot_engine_tasks_running` (over-counts dead registrations), `botd_running_bots`,
`botd_reconcile_actions_total{action,result}`, `botd_reconcile_sweeps_total`,
`bot_trade_failures_total{side,reason}`, `bot_sell_unroutable_latched_total`,
`wallet_ledger_resync_drift_lamports`, `bot_live_not_entitled_total`, `botd_events_*`.

Missing (all called for by the proposal or needed to operate it):

* dormant / blocked gauges by reason; transition counters; wake-latency histogram.
* `bot_privy_no_wallet_refused_total` registration site not located; structural-refusal set
  size not exported (only derivable from `spawn/deferred` rate).
* indexer: bot-wallet frames published, `wallet_pub_dropped`, filter-update drops, registry
  size vs cap, drain-task alive.
* consumer: write-throughs, 0-row no-ops, DB errors, out-of-order frames.
* ledger: orphaned-reservation count as a gauge (reaper counts but only logs), ungrounded
  ledger count, blocking-mode ledger rejects are not counted as `insufficient_balance`
  (`BE:8160` vs `BE:8908`), so the failure dashboard under-counts refusals.
* the alert "dormant bot with on-chain balance over threshold for > 2 min": **not
  implemented**, and nothing today would detect its analogue (a bot with `buys_paused` set
  while the chain shows funds; `ledger_drift.rs` exists but is dead code, `st-botd/src/lib.rs:52`).
* Loki: `list_err` sweeps and `spawn/err` reasons need the error string as a label to be
  triaged; reconcile `warn!` per structural attempt is the only trace of 10 permanently
  broken bots.

---

## Recommended Fix Plan

### Phase 1: Safety (before any dormancy code)

1. Clear `below_exit_floor` latches on ledger credit / `Funded` (`BE:5802-5824`).
2. Persist ambiguous-timeout buys as pending rows; reconcile on rehydrate (`BE:9019-9099`).
3. Mark curve rehydrates `mark_unknown` until a priced frame (`BE:5535`, `BE:7666-7683`).
4. Require a finalized ATA read before automatic phantom write-off (`BE:10642-10670`).
5. Fix reconcile's per-row serde failure to skip + metric (`bot_lifecycle.rs:761-772`).
6. Fenced region lease, or at minimum make the heartbeat cross-check refuse to boot.

### Phase 2: Correctness (the proposal's core)

7. Migration: `run_state`, `run_reason`, `run_since`, `run_needed_lamports` with CHECKs
   (`running ⇒ reason NULL`, `dormant ⇒ needed NOT NULL`), backfill `running`.
8. Reconcile predicate `state='active' AND run_state='running'`; `spawn_bot` re-reads
   `run_state` under the lock exactly as it re-reads `state` (`BE:3539-3559`).
9. Dormancy decision on the 2 s tick with a monotonic 60 s grace, reset by any reservation,
   sell claim, or `Funded` input; persist first, bell once, then `stop_bot`. Reuse
   `compute_buy_outflow_for`; use the executor's `plan_native_overhead` for the exit floor,
   not a constant.
10. `blocked` state for `Validation`/`InvalidConfig` refusals with a user-facing notification;
    reconcile clears it when `bot_wallets.state='delegated'`.
11. Start: always succeed; write `dormant` when below threshold; drop the
    `observed_balance == 0` gate.
12. Paper: sweep by `free_balance_lamports`; `AdjustAllocation` spawns when dormant.

### Phase 3: Reliability (the wake path)

13. Funding Router in `wallet_balance_consumer`: in-RAM wallet→(bot, threshold) map seeded
    from `list_own_wallet_addresses`, refreshed on the 60 s reseed and on delegation; slot
    monotonic guard; on frame ≥ threshold call `spawn_bot`; on frame for a running bot forward
    `FundingEvent` + `ledger.resync(lamports)`.
14. Dormant sweep every 30 s over all dormant wallets (`get_multiple_balances`), plus once on
    every (re)subscribe.
15. Export `wallet_pub_dropped`; respawn the drain task or fail the indexer health check when
    it exits; add a bot-wallet control channel so delegation is instant.
16. Refund orphaned `Open` reservations older than TTL in the reaper (Redis backend).

### Phase 4: Performance

17. Reconcile and boot: bounded concurrency (e.g. 8 spawns in flight) so a wake burst does not
    stall the sweep.
18. Optional middle tier (task without candidate pipeline) for bots between exit floor and buy
    threshold, per the doc's open decision.

### Phase 5: Cleanup

19. Delete `InsufficientBalanceLatch` and its half-open; delete `SpawnBackoff`; retire the
    watcher's widen-to-active sweep; delete `ledger_drift.rs`; fix the stale doc comments at
    `BE:957-970`, `BE:11130-11134`, `BE:2333-2340`, `BE:2470-2473`.
20. Alert: `run_state=dormant` and on-chain balance ≥ `run_needed_lamports` for > 2 min.

---

## Final Verdict

1. **Can an unfunded bot still consume a full engine task?** YES. `BE:4891-4893`,
   `BE:6650-6843`; funds gate at `BE:6824` after all frame work; prod 440 tasks.
2. **Can an unfunded bot still spend?** PARTIALLY. Auto-buys are refused by the ledger
   (`BE:8134`, `WL:522-531`) and the latch; a stale-high Redis `free()` cache with the
   executor gate skipped (`EX:2461-2466`) leaves simulation as the last check; sells can drain
   a sub-rent wallet to 5,000 lamports by design (`EX:1704-1708`).
3. **Can a funded dormant bot fail to wake?** There is no dormant state. The analogue (buys
   paused with funds on chain) recovers via the 60 s resync; structural no-task bots wait up
   to 600 s (`BE:2594`). Under the proposal as written: YES for paper (`BE:3461-3463`) and
   YES for live during any stream loss until the sweep exists.
4. **Can two paths spawn the same bot?** NO in-process (`BE:3512-3537`, `BE:3870-3896`); YES
   across processes (no lease, `wallet_ledger_bootguard.rs:100-110`).
5. **Can reconcile fight the Funding Router?** Not today (no router). With the router but
   without the predicate change: YES, every 10 s (`RB:498-513`).
6. **Can a bot get permanently stuck?** YES: structural refusal loops forever with no user
   signal (`BE:2589-2668`, `BE:4443-4448`); orphaned Redis reservations starve a ledger until
   manual cleanup (`WL:626-634, 649-657`); dust positions never close.
7. **Can a bot with an open position become unable to exit?** YES. Below exit floor, 15-min
   probes, deposit does not clear (`BE:1036`, `BE:5802-5824`); two prod bots today.
8. **Can Redis failure cause a permanent missed wake?** Today NO (ledger resync is RPC).
   Under the proposal without the sweep and bootstrap: YES (`IX:11146-11166`,
   `wallet_balance_consumer.rs:121-160`).
9. **Can restart leave DB and runtime state inconsistent?** YES: ambiguous-timeout buys are
   RAM-only (`BE:9019-9099`); dead-registered tasks skip exit cleanup (`BE:5950-6016`); a
   spawn racing a Stop trades un-flagged for ≤10 s (`BE:3548-3559`, `BE:3946-3950`).
10. **Is the implementation safe to enable for live bots?** NO. There is no implementation to
    enable. The pre-conditions in Phase 1 are needed before any dormancy code is safe on live
    bots with positions; the proposal's paper-first rollout is the right order but needs item
    12 first.

---

# Addendum: review of v2 (§8 "Review reconciliation")

Re-checked 2026-09-10 against the same commit `35c5c31`. Verdict on the reconciliation
itself, then what v2 still needs.

## Verdict

**§8 is accurate.** Every claim in §8.1 and §8.2 that I re-verified holds against the code,
including the two I had not previously stated as sharply as v2 does (the `FundingEvent` path
is dead rather than slow, and the exit floor is route-dependent). All four position-safety
findings are carried over with correct line references, and §8.4 declines exactly two things
with sound reasons. The §8.4 scoping call is more precise than my own Phase 1: it is correct
that only the curve-rehydrate fix gates the paper step, because the paper executor never
returns `InsufficientBalance`, never times out, and never trips the sell latch, so
§8.2 items 1, 2 and 4 cannot fire on a paper bot. Paper positions do go through the same
`load_open_positions` + `rehydrated_pool_state` path, so item 3 genuinely does gate paper.

**Two structural problems remain**: the v1 body was not revised in place, and one accepted
change (§8.3 item 5) is under-specified in a direction that is unsafe.

## A1. The corrections live only in §8; §0, §1.4, §2.2 and §3 still carry the superseded text

§8 opens with "This section records what changed", and nothing upstream was edited. An
implementer reading §1 and §2 in order builds the wrong thing:

| Section | Still says | Superseded by |
|---|---|---|
| §0 table | "Time for an ACTIVE bot to notice a deposit: 60 s (ledger) to 5 min (funding watcher)" | §8.1: ≈62 s; the watcher leg never fires |
| §1.4 table | ledger "Grounded at spawn by `getBalance`" | §8.1: `get_multiple_balances`, and an RPC error does not fail the spawn |
| §1.4 table | funding watcher "emits the in-process `FundingEvent` on any observed increase" | §8.1: dead for active per-wallet bots |
| §2.2 | "The exit floor (≈2,044,280 lamports) is the other number" | §8.3 item 5: route-dependent |
| §2.2 | "On wake the existing rehydrate path restores them with `mark_unknown` until the first frame" | §8.2 item 3: false for curve positions, `mark_unknown = false` |
| §2.2 table | paper "Wakes when paper allocation adjusted upward (in-process, instant)" | §8.3 item 3: silent `Ok` no-op today |
| §3 table | "Deposit → first buy possible: 60 s – 5 min → ≈1–3 s" | §8.1: the baseline is ≈62 s |

The §2.2 case is the one that matters. Its safety argument for dormant bots with open
positions is *"the position is not at risk while dormant because below the exit floor it
could not have been sold anyway"*, and that argument is built on the `mark_unknown` claim
that §8.2 item 3 disproves. The conclusion may still hold under a corrected threshold, but
the stated reasoning no longer supports it and should be rewritten, not just annotated.

Recommendation: fold §8.1 into §1 and §8.3 into §2, leaving §8 as a changelog with pointers.
A design doc that contradicts itself across seven sections is a defect in the artifact.

## A2. [P0 for v2] §8.3 item 5 picks the exit floor in the unsafe direction

Item 5 says the exit floor "comes from `plan_native_overhead` for the position's route". Two
problems.

**The route is not knowable when the decision is made.** `fronts_token_account_rent` is a
call-site constant chosen inside the executor once a venue is selected: Jupiter passes `true`
(`EX:4756-4759`), pump.fun `sell_v2` passes `false` (`EX:6124-6127`), PumpSwap passes `true`
(`EX:7131-7134`). The dormancy decision runs on the 2 s heartbeat with no quote in hand, so
it has no route.

**The safe fallback is the minimum floor, not the maximum.** For a *sleep* decision the
threshold must be the lowest floor any available route needs, because sleeping a bot that
could still have exited is exactly the P0 failure this design must not create. Worked
example, wallet at 1,000,000 lamports holding a bonding-curve position:

| Rule | Threshold | Decision | Reality |
|---|---|---|---|
| max / wrapping route | 2,044,280 | sleeps | pump.fun `sell_v2` needed 895,880 (`EX:1704-1711`) — the sell would have landed. Position stranded until a deposit. |
| min / actual cheapest | 895,880 | stays awake | correct |

The rent-exempt reserve makes it sharper still: `reserve = 0` when `native_free < 890,880`
(`EX:1704-1708`), so for an already-sub-rent wallet the pump.fun floor is just 5,000 lamports.

The engine can do better than a blanket minimum, because `migration_state` is persisted on
`bot_positions` and read by rehydrate. Proposed rule:

* position still on the curve ⇒ pump.fun direct is available ⇒ floor = 895,880, or 5,000 when
  the wallet is already below the rent-exempt minimum;
* position post-migration ⇒ wrapping routes only ⇒ floor = 2,044,280;
* bot holds several positions ⇒ take the **minimum** across them, so one post-migration
  position cannot sleep a bot that could still exit a curve position.

Consequence to state plainly in §2.2: under the correct rule a bot holding positions sleeps
only at a near-empty wallet. That is the right answer, and it means phase 4 of the rollout
buys less than §3 implies for this cohort.

## A3. [P1 for v2] The `run_state` write needs a compare-and-swap; the existing pattern is a blind UPDATE

§8.3 item 1 has `spawn_bot` re-read `run_state` under the per-bot lock. Necessary, not
sufficient, because the wake path must *write* `run_state = running` and the sleep path
writes `dormant`, and those two writers race across processes and tasks.

The pattern the new column will be copied from has no guard at all:
`update_state` is `UPDATE bots SET state = $1 WHERE id = $2` (`RB:662-683`), no `WHERE
state =`, no version. Replicating that for `run_state` gives a lost-update window:

```text
t0  router reads dormant, decides wake
t1  sleeping task's transaction writes run_state=dormant   (it was mid-flight)
t2  router writes run_state=running, calls spawn_bot
t3  spawn_bot re-reads under the lock → sees ... which value?
```

Make both writes conditional: the sleep write as `WHERE run_state = 'running' AND run_since
= <value read>`, the wake write as `WHERE run_state = 'dormant'`, and have each caller act
only on `rows_affected == 1`. A lost race then converges within one 30 s sweep instead of
leaving a funded bot dormant with no scheduled retry.

## A4. [P1 for v2] Wake and sleep read different balance sources, which can flap

The sweep and the router wake on **on-chain lamports**; the sleep predicate is **ledger
`free − floor`**. Any persistent divergence between them is an infinite loop: sweep wakes,
task grounds, ledger still says unfunded, grace expires, sleeps, sweep wakes again, roughly
every 90 s.

Scope: this is safe for the current dominant cohort and unsafe for the other one.

* **Per-bot wallet bots are immune.** Spawn constructs a *fresh* `InMemoryWalletLedger::
  for_user(user_id, 0)` and grounds it (`BE:3316-3336`), so orphaned reservations die at
  every spawn.
* **The legacy shared per-user ledger is not.** It is get-or-insert per `user_id`
  (`BE:3373-3400`) and, on the Redis backend, `walletinflight` survives process restarts,
  while nothing ever refunds an orphaned `Open` entry (`WL:626-634`, `:649-657`). A user
  whose ledger is starved by an orphan would flap every bot on it.

§8.3 item 6 covers the un-grounded case but not the grounded-and-diverged case. Two
additions: require the woken task to re-ground successfully *and* agree with the wake
observation before the grace timer can start, and add a flap counter. Note that the alert
both documents specify, "dormant but funded for more than 2 minutes", cannot see a flapping
bot, because it is never continuously dormant for two minutes.

## A5. [P2] "Emit ONE notification" is one per transition, and transitions are unbounded

§2.6 step 2 is unchanged in v2. `bot_notifications` inserts have no conflict key
(`repo_bot_notifications.rs:108-131`, and `main.rs:1730` says so), so each sleep emits a
Loud `insufficient_balance` bell. The 60 s grace reduces the rate but does not bound it: a
wallet oscillating around the threshold, or the A4 flap, produces one Loud bell per cycle.
Add a per-bot cooldown, or key the notification on `(bot_id, run_reason, run_since)` so a
re-sleep inside a window updates rather than re-bells.

## A6. Smaller items §8 does not cover

* **§8.3 item 7 is half-redundant.** `UnroutableSellLatches` is a task-local variable, so a
  dormant → running wake already starts with an empty latch map. The fix is only needed on
  the *running* bot's `Funded` path. Worth noting that dormancy therefore improves today's
  stuck-position case by itself: the two prod bots stuck at 63 consecutive sell failures
  would clear their latch on wake.
* **The pause/archive vs spawn race widens.** `spawn_bot` checks `state` once and a `Stop`
  consumed before registration is a no-op (`BE:3548-3559`, `BE:3946-3950`), leaving an
  un-flagged task for up to 10 s. v2 adds the router as a third spawn driver. §8.3 item 11
  ANDs the two columns but does not close this window.
* **The success metric over-counts.** `bot_engine_tasks_running` is set from `tasks.len()`
  (`BE:3143`, `BE:4000`), which includes dead-but-registered entries. It is the headline
  number for proving the whole project, so it should move to the `is_finished`-filtered count
  before the shadow week establishes a baseline.
* **§8.5 phase 2 cites "§8.2 item 3" while §8.3 item 3 is a different change.** Both are
  load-bearing for the paper step. Renumber or name them.

## Revised bottom line

v2 is a materially better document than v1 and the reconciliation is honest: it accepted the
findings that mattered, declined two with defensible reasons, and added a safety phase 0 that
is worth shipping on its own. Before implementation starts it needs the §8.1/§8.3 corrections
folded into §1 and §2, the exit-floor rule in §8.3 item 5 inverted to the minimum-floor
formulation in A2, and the compare-and-swap in A3. A2 is the one that would otherwise ship a
new way to strand a position.
