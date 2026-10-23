# st-botd funding-gated bot tasks (dormant bots)

Diagnosis + design proposal for **why unfunded bots run at full cost in st-botd**, and a
lifecycle where a bot task exists only while its wallet can pay for the next action, and
wakes within one slot of a deposit. No code has been written; this records the logic
walk over `solana-terminal` at `35c5c31` (main, 2026-09-10) and the live numbers.

Status: **BUILDING — Phase 0 + Phase 2 code in prod; prod switch still in shadow (2026-09-18).**
Owner: Anand. Written 2026-09-10; reconciled the same day against the independent code
review `botd-funding-gated-tasks-review.md` (§8). Progress against §8.5:

| Phase | Ships as | State (2026-09-18) |
|---|---|---|
| 0. Safety | solana-terminal PR #2107 → dev 2026-09-16 | **In prod** (main image `c7c2fcd`) |
| 1. Shadow | PR #2174 (`BOT_DORMANCY_PAPER=shadow` on prod) | **Prod is here.** Census since the 2026-09-17 17:54 UTC restart: 359 would-sleep paper tasks of 501 |
| 2. Paper | PR #2174 code + follow-up PR #2360 (paused-dormant fix, dashboard, alert) | Code in prod (#2174) / in dev (#2360). Switch flip to `on`: PR pending, see §9 |
| 3. Live, no positions | `BOT_DORMANCY_LIVE` | MERGED (#2375, in main); prod `on` since 2026-09-21 09:23 UTC (cluster flip, pinned by manifest PR), staging `on` |
| 4. Live, with positions | `BOT_DORMANCY_LIVE_POSITIONS` | MERGED (#2375, in main); prod `shadow` (census = 2 bots, not yet checked), staging `on` |
| 5. Cleanup | `blocked` run_state, backoff deletion, blocked alert | PR #2385 open, stacked on #2375; see §9 |

Shareable version: https://claude.ai/code/artifact/102ceb3f-8380-45c8-9fee-3aaa3c422a4b
Companions in the code repo: `crates/st-sniper/src/bot_engine.rs` (engine),
`crates/st-botd/src/*` (daemon), `crates/st-sniper/src/{funding_watcher,wallet_balance_consumer,wallet_ledger}.rs`,
`crates/st-indexer/src/laser.rs` (bot-wallet stream filter), `docs/architecture/st-sniper.md`,
`docs/architecture/st-botd.md`.

## 0. The numbers this has to be sized against (prod, 2026-09-10 07:00–09:30 UTC)

| Metric | Value | Source |
|---|---|---|
| Engine tasks running | **438** (42 live + 396 paper) | `bot_engine_tasks_running` |
| Live bots that cannot fund one buy right now | **30 / 42** (22 with 0 SOL, 8 under buy size + rent) | on-chain `getMultipleAccounts` over every delegated bot wallet |
| Frame clones into bot mailboxes | **62.7k/s** (143 signals/s × 438 tasks) | `signals_dispatched_total` × tasks |
| `bot_watch_update` published | **6,500/s**, 309/s shed on `queue_full` | `bot_events_by_type_total`, `botd_events_dropped_total` |
| botd CPU / memory | **2.5 cores, 1.7 GiB** → ≈5.7 mcores + 4 MB per task | cAdvisor |
| Trade failures `insufficient_balance` | **15 / hour** | `bot_trade_failures_total` |
| Time for an ACTIVE bot to notice a deposit | **60 s (ledger) to 5 min (funding watcher)** | see §1.4 |
| Deposit shape, last 14 days | 6–26 deposits/day, median 0.01–0.16 SOL, min 0.0003 SOL | `bot_funding` |

Two of the 22 empty-wallet bots hold an open position they cannot sell (cannot pay rent):
`4825685e` "big boy" (user prak, dead token, 0.0073 SOL position) and `8070c831` "Zamani".
Separately, 10 active Privy bots have **no `bot_wallets` row at all** (pre-cutover rows,
owner never delegated) and are refused by reconcile every sweep; two more were archived today.

## 1. What exists today (the diagnosis)

### 1.1 The lifecycle has no idea of "unfunded"

`bots.state` ∈ {Draft, Funded, Active, Paused, Drained, Archived}
(`crates/st-common/src/types.rs:927`). Every one of them encodes **user intent**. Nothing
persisted says whether the engine can act on the bot.

The closest thing is `buys_paused`, a derived, non-persisted flag: "the wallet cannot fund
even ONE configured buy right now, so the engine's buy side is idle while the bot keeps
watching and keeps managing/selling open positions. NOT a bots.state — nothing is
persisted" (`types.rs:2238-2257`). It is display-only; it suppresses nothing on the feed side.

`Paused` is not a reduced mode either: `stop_bot` tears the task down (`bot_engine.rs:3938-3990`),
which is why a paused bot cannot even sell its open positions, the documented open gap at
`docs/architecture/st-sniper.md:105-113` ("Fixing it means deciding what pause MEANS (most
likely: keep the task alive in a sell-only mode rather than tearing it down)").

The old agents-lane "sell-only freeze" (decommission Phase 2) was a single early return
inside `try_buy`; the task still consumed the whole firehose (`bot_engine.rs:7839-7846`).
Deleted in Phase 4 (#1165). `MigrationPhase::Freeze` is per-mint, not per-task
(`bot_engine.rs:7595`). There is no idle / park / dormant / sell-only task mode anywhere.

### 1.2 Reconcile spawns every active row, blindly

Every 10 s (`RECONCILE_CADENCE`, `bot_engine.rs:330`) botd runs
`FROM bots WHERE state = 'active' AND region = $1` (`crates/st-db/src/repo_bots.rs:498-512`):
no paper/live split, no ORDER BY, no LIMIT. `plan_reconcile` is a pure set-diff of DB rows
vs running task ids (`bot_engine.rs:2679-2690`).

`spawn_bot` (`bot_engine.rs:3505-3875`) checks DB state == Active, region, live entitlement,
unseals the key, grounds a wallet ledger with ONE `getBalance`, resolves the owner name, and
starts three tokio tasks (main loop, dispatch forwarder, funding forwarder). **Balance is
never a spawn input.**

A structurally broken row (`InvalidConfig` / `Validation`, e.g. "has no
encrypted_secret_key") is retried on a 60 s → 600 s capped backoff forever with the warn
"the row will not fix itself: repair it (key, config) or archive the bot"
(`bot_engine.rs:2555-2575`). Only the FIRST refusal per bot is logged at error
(`bot_engine.rs:1651-1672`), which is why 2 of 10 broken bots showed in the logs.

### 1.3 What one task costs, funded or not

Per `signals:trades` frame, per task (`spawn_dispatch_forwarder`, `bot_engine.rs:4877-4936`):
a deep clone into a 256-slot mailbox (`:4890`), then in `handle_signals_event`
(`bot_engine.rs:6650-6771`): `evaluate_buy_signals` scores every gate, `migration_entry_qualifies`,
`pool_state_for_sell` seeds `pool_states`, the candidacy prefilter, `tally_gates` (DashMap
upsert per gate per frame), `watch.update` (cap 30, expiry 90 s, LRU sort on every over-cap
update, `bot_engine.rs:6445-6511`), `TradingEvent::BotWatchUpdate` (250 ms per-mint throttle)
and a `watch_snapshots` write ≤1/s.

**The funds check runs after all of that.** `bot_engine.rs:6821-6826`: "Buy gates:
out-of-funds short-circuit FIRST… None of these suppress the watch emission above — only
the actual buy." So an empty-wallet bot produces exactly the load of a trading one.

Paper bots are per-BOT tasks on the same path (only the executor and the ledger differ,
`bot_engine.rs:3585-3591`, `:3287-3313`). They are 396 of the 438 tasks.

Heartbeat: 2 s `POSITION_REEVAL_INTERVAL` (`bot_engine.rs:174`) runs `pool_states.retain`,
`reeval_positions` (no-op on an empty map) and `reeval_buys_paused` (pure in-RAM ledger read).

Restart: all tasks respawn serially from `list_active_in_region` in DB row order
(`bot_engine.rs:2445-2453`); measured **447 bots in 8.9 s ≈ 20 ms/bot**.

### 1.4 Three balance truths, one of them already instant

| Source | Cadence | Who reads it |
|---|---|---|
| **Wallet ledger** (`WalletLedgerStore`): free = on-chain − outstanding reservations. Grounded at spawn by `getBalance` (`bot_engine.rs:3327-3341`), resynced every **60 s** (`WALLET_LEDGER_RESYNC_CADENCE`, `bot_engine.rs:227`, batched `get_multiple_balances`) | 60 s | The buy gate `reeval_buys_paused` (`bot_engine.rs:11136-11216`). The ONLY source the engine spends against. |
| **Funding watcher** poll (`funding_watcher.rs:298`), `DEFAULT_POLL_INTERVAL = 10s` (`:54`), states `draft,funded` per tick, widened to `active,paused` every 30th tick (`:60`, `:107-113`) | 10 s / **≈5 min for active** | Draft→Funded auto-promote; emits the in-process `FundingEvent` on any observed increase (`:419-427`), whose sole consumer clears `InsufficientBalanceLatch` + calls `reeval_buys_paused` (`bot_engine.rs:5810-5829`) |
| **LaserStream** `grpc:botwallet:{pubkey}` — st-indexerd publishes `BusEvent::WalletSolBalance { pubkey, lamports, slot }` straight off `meta.post_balances` (`crates/st-indexer/src/bin/st-indexerd.rs:6946-6975`, channel `crates/st-bus/src/events.rs:230`) | **≈1 slot** | ONE consumer, `wallet_balance_consumer.rs` in botd (`:74` psubscribe `grpc:botwallet:*`). It writes `bots.observed_balance_lamports` (`:174-177`) **and stops**. No ledger credit, no FundingEvent, no wake. |

Facts about the stream that matter for the design:

* Bot wallets ride stream-A's **transactions** filter (`account_include`, `laser.rs:888`,
  `vote=false, failed=false`, commitment `processed`). A plain user deposit signed by
  someone else lists the recipient as a writable key, so it matches and delivers the
  recipient's absolute post-tx lamports. Not delivered: failed txs, and balance changes
  with no tx (rent rewards) which would need an accounts filter.
* The set is seeded from Postgres `list_own_wallet_addresses` (`repo_bots.rs:647-658`,
  states created/delegated/sweeping) and **re-read every 60 s** (`st-indexerd.rs:11331-11363`);
  the filter manager pushes within 2 s of a change. No live add channel ("There is no
  `bot_wallets:control` equivalent", `st-indexerd.rs:11237-11242`). Delegation → on filter
  ≤ ~62 s. Cap shared with tracked wallets, 50,000.
* Transport is at-most-once pub/sub through a 4096-slot bounded channel with a drop counter
  (`st-indexerd.rs:1268-1288`) and the leader fence. The consumer does **no bootstrap read**
  on (re)subscribe. The funding watcher's own doc names this: "The streamed WalletSolBalance
  path is deliberately lossy… a wallet that goes quiet right after the dropped frame never
  gets a next event" (`funding_watcher.rs:99-107`).
* `crates/st-ws-server/src/redis_bridge.rs:1120-1129` explicitly drops `WalletSolBalance`
  from the WS fan-out. st-api has no consumer.

The only "wake" today is `InsufficientBalanceLatch`'s **60 s half-open retry**
(`bot_engine.rs:973`), added because "on 2026-07-27 that gap left every live bot dead for
hours with spendable SOL" (`bot_engine.rs:957-971`). Its comment about the funding watcher
early-returning for privy bots is stale: per-bot-wallet privy bots ARE polled
(`funding_watcher.rs:381-425`); only legacy no-row privy bots and paper are skipped.

### 1.5 Activation is barely gated

`transition_handler` (`crates/st-api/src/routes/bots.rs:2943`) → `enforce_go_live_wallet`
(needs a `delegated` `bot_wallets` row, `bot_wallet.rs:382-402`) → `enforce_go_live_balance`
(`bot_wallet.rs:446-458`): `observed_balance_lamports == 0` ⇒ 400. One lamport passes, a
stale-high value passes, and for an active/paused bot the value can be 5 min old. No
on-chain read, no minimum. The in-code history note: it "used to force-promote
Draft → Funded → Active on 'Start Bot' with NO balance check at all — the old comment called
this 'a formality'" (`bot_wallet.rs:431-436`).

### 1.6 Positions whose wallet has no SOL

Exit floor = base fee + `TOKEN_ACCOUNT_RENT_LAMPORTS` (2,039,280) + payer reserve, computed in
`plan_native_overhead` (`crates/st-engine/src/executor.rs:1666-1735`); "exactly 2_044_280" on
the wrapping route. Below it the sell is rejected with the `"token-account rent"` marker and
the mint is latched `below_exit_floor` on `UnroutableSellLatches`, **one probe per 15 min**
(`bot_engine.rs:1029`, `:10556-10604`); the position stays open forever. The 2 s heartbeat
still logs `time-exit fired` every tick (it is a decision log, `log_time_exit`,
`bot_engine.rs:7558`). Nothing automatic ever writes a dust position off: the only auto
write-off is the phantom-position reconcile (provable on-chain zero, `:10618-10660`). The
user-facing endpoint is `POST /bots/{id}/positions/{mint}/write-off` (`writeoff.rs:849`),
owner-only, refuses if Jupiter still quotes a route.

Held positions are priced off the RETAINED `pool_states` entry on the heartbeat
(`reeval_positions`, `bot_engine.rs:7145-7295`); a task can hold and exit positions without
new frames, but the mark goes stale and a restart-rehydrated post-curve position stays
`mark_unknown` until a frame arrives (`:5525-5542`, `:7186-7193`).

### 1.7 Diagnosis in one line

Funding is treated as a property the task checks right before spending, not as a condition
for the task to exist. Every other cost (feed, gates, watch set, events, retries) is paid
unconditionally, and the one signal that could wake a bot instantly already arrives in botd
and is thrown away after a column write.

## 2. The proposal

### 2.1 Two axes instead of one

Keep `bots.state` exactly as it is (user intent). Add a second, **engine-owned** axis that
answers "can the engine act", persisted on the row so it survives restarts and is visible
to the API and the UI:

| `run_state` | Meaning | Task? |
|---|---|---|
| `running` | Wallet covers at least one full buy (size + fees + rent floor). | Full task, as today |
| `dormant` | Cannot fund the cheapest actionable transaction. Wallet is on the wake list. `run_reason` ∈ {`unfunded`, `paper_spent`}. | **None.** No feed, no events, no retries. |
| `blocked` | Structural: no delegated wallet, bad config, missing key. Needs a human. | None. Replaces the 600 s backoff. |
| (stopped) | Derived from `bots.state` ≠ active (paused / archived / drained). | None. Unchanged. |

Columns: `run_state`, `run_reason`, `run_since`, `run_needed_lamports` (+ CHECK). The last
one lets the UI say "deposit 0.052 SOL more to resume" and lets the wake router decide
without recomputing config.

Blast radius: paused and dormant are different columns, badges and code paths. A bug in
dormancy can never pause a bot the user wanted running; a user pause never touches the
funding machinery.

### 2.2 Thresholds, with hysteresis

Reuse the existing math as the single definition of "one buy": `compute_buy_outflow_for` =
buy size + platform fee + priority fee + tip + `RENT_FLOOR_LAMPORTS` (5,000 + 2,100,000,
`bot_engine.rs:1173`), compared against `ledger.free − ledger.floor` exactly as
`reeval_buys_paused` does today. The exit floor (≈2,044,280 lamports) is the other number.

| Bot has | Goes dormant when | Wakes when |
|---|---|---|
| No open positions | free − floor < one buy, sustained for the grace period, nothing reserved or in flight | on-chain lamports ≥ one buy |
| Open positions | on-chain lamports < exit floor (cannot even sell), same grace | lamports ≥ exit floor; buys re-enable at ≥ one buy as today |
| Paper mode | paper free < one buy | paper allocation adjusted upward (in-process, instant) |

Grace ≈ 60 s before sleeping, **none** before waking. Sleeping is cheap to delay and
expensive to get wrong; waking is the opposite. A dust deposit that does not cross the
threshold does not wake the bot; it updates `run_needed_lamports` and the notification copy.

A dormant bot with open positions keeps them in the DB untouched. On wake the existing
rehydrate path restores them with `mark_unknown` until the first frame, which is what
happens on every deploy today. The position is not at risk while dormant because below the
exit floor it could not have been sold anyway. This follows the rule "no balance, nothing
runs".

### 2.3 The wake path: one slot, no polling

```mermaid
sequenceDiagram
    participant U as User wallet
    participant H as Helius LaserStream
    participant I as st-indexerd
    participant R as Redis
    participant F as botd · Funding Router
    participant E as botd · BotEngine
    U->>H: SOL transfer to bot wallet (any signer)
    H->>I: tx frame, processed, post_balances
    I->>R: PUBLISH grpc:botwallet:{pubkey} {lamports, slot}
    R->>F: psubscribe grpc:botwallet:*
    F->>F: wallet → bot map; lamports ≥ run_needed?
    F->>E: handle.spawn_bot(bot_id) in-process
    E->>E: getBalance (confirmed) grounds the ledger
    E->>R: run_state=running, BotResumed event
```

The **Funding Router** is `wallet_balance_consumer` with a second job. It keeps an in-RAM
map wallet → (bot, threshold), refreshed from the same 60 s reseed the indexer uses plus a
push on delegation. On a frame for a dormant bot whose lamports cross the threshold it calls
`spawn_bot` directly. botd is the single writer per region, so there is no `botcmd` round
trip, no `seq` fence to race, no reconcile tick to wait for. Deposit → trading is bounded by
LaserStream latency + the ≈20 ms spawn.

The same frame should also feed a **running** bot: forward it as a `FundingEvent` and a
ledger `resync(lamports)` so buys resume on the next 2 s tick instead of the 60 s re-ground.
That closes the 07-27 class of incident and lets the 60 s half-open latch be deleted.

### 2.4 Why processed commitment is safe

The stream can roll back on a fork. The design spends nothing on the streamed number: it
only decides to START a task; the task grounds its ledger with a confirmed `getBalance`
before any buy can be reserved (`bot_engine.rs:3327`). If the confirmed read disagrees the
bot fails the threshold and returns to dormant within the grace period. Worst case is one
wasted spawn (≈20 ms).

### 2.5 The backstop: batched reconcile, not per-bot polling

Pub/sub is at-most-once and the consumer has no bootstrap read, so a deposit during a botd
restart or reconnect window is lost on the stream. Two cheap guards:

* **Dormant sweep.** Every 30 s one `getMultipleAccounts` over all dormant wallets (100 per
  call). Any wallet over its threshold is woken. Replaces the funding watcher's 5-min
  widen-to-active sweep for these bots; hard upper bound 30 s even with the stream down.
* **Bootstrap on subscribe.** When the router (re)connects, run the sweep once immediately.

Failure direction is deliberate: if the router breaks, bots stay dormant a little longer and
the sweep catches them. Nothing here can make a bot spend money it does not have.

### 2.6 Going dormant

The running task already re-derives the buys-paused predicate on every 2 s tick from the
ledger. Add the dormancy decision to the same tick: threshold failed for the whole grace
window, no open reservations, no in-flight signature. Then, in order:

1. persist `run_state=dormant`, `run_reason`, `run_since`, `run_needed_lamports`;
2. emit ONE notification (reuse `insufficient_balance`, action `top_up`, with the exact
   shortfall; `types.rs:4278-4286`);
3. hand the wallet to the router's wake map;
4. stop the task through the existing `stop_bot` path.

Persist first, so a crash mid-transition leaves a row the reconcile treats as dormant, not
as a task to respawn.

### 2.7 Reconcile becomes state-aware

Desired set: `state = 'active' AND run_state = 'running'`. Dormant and blocked rows are not
candidates, so the 10 s loop stops fighting the router. A slower reconciler owns the other
two transitions: dormant → running via the sweep (§2.5), blocked → running when a human
repairs the row (reconcile sees the wallet delegated and clears the block). The 600 s
exponential backoff and its log spam go away.

### 2.8 Activation

Let "Start" always succeed. If the wallet cannot fund a buy the bot becomes active +
dormant immediately and the UI shows "Waiting for SOL — deposit ≥ 0.052 SOL to start
trading". When the deposit lands it starts by itself. Better than today's 400, removes the
stale-balance loophole, and makes first-run identical to every later top-up.

### 2.9 State machine

```mermaid
stateDiagram-v2
    direction LR
    [*] --> stopped : bots.state ≠ active
    stopped --> running : Start, wallet ≥ one buy
    stopped --> dormant : Start, wallet below threshold
    stopped --> blocked : Start, no delegated wallet / bad row
    running --> dormant : below threshold for 60 s, nothing in flight
    dormant --> running : grpc:botwallet frame ≥ threshold, or 30 s sweep
    blocked --> running : row repaired, wallet delegated
    running --> stopped : Pause / Archive
    dormant --> stopped : Pause / Archive
    blocked --> stopped : Archive
```

Only `running` owns a task. The other three are rows in a table and, for dormant, an entry
in the router's wake map.

## 3. What it buys, on today's numbers

| Metric | Today | Expected | Why |
|---|---|---|---|
| Engine tasks | 438 | ≈ 60–120 | 30/42 live bots dormant; most paper bots have spent their allocation |
| Frame clones / s | 62,700 | ≈ 9,000–17,000 | proportional to tasks |
| `bot_watch_update` / s | 6,500 | ≈ 1,000–2,000 | only funded bots watch; also shrinks st-ws-server + Redis fan-out |
| botd CPU | 2.5 cores | ≈ 0.6–1.0 | ≈5.7 mcores per task |
| `insufficient_balance` trade failures | 15 / h | 0 | dormant bots do not attempt trades |
| Deposit → first buy possible | 60 s – 5 min | ≈ 1–3 s | stream-driven wake + ledger resync |

Expected is a range because paper-bot funding was not audited wallet by wallet; the shadow
week (§5) replaces it with a measurement.

## 4. Reuse versus build

**Reused as-is:** `compute_buy_outflow_for` + exit floor as the two thresholds;
`spawn_bot` / `stop_bot` as the on/off switch; the reconcile set-diff; the indexer's
bot-wallet publish and 60 s reseed; the `insufficient_balance` notification + `top_up`
action; `BotdStatusDoc` and `GET /bots` for surfacing the field.

**Extended:** `wallet_balance_consumer` gains the wake map and the spawn call;
`reeval_buys_paused` gains the dormancy decision; the funding watcher becomes the batched
dormant sweep; reconcile's candidate query gains one predicate.

**New:** four columns on `bots` + CHECK; the router's wallet → bot map; a bootstrap read on
subscribe; metrics `botd_dormant_bots{reason}`, wake-latency histogram (frame slot → task
start), transition counters; ONE alert: a dormant bot whose on-chain balance has been over
its threshold for > 2 min (the only failure mode that hides).

**Removed:** `InsufficientBalanceLatch` and its 60 s probe; the structural spawn backoff;
the 5-min widen-to-active funding sweep for live bots.

## 5. Rollout

1. **Shadow.** Compute and persist `run_state` but do not act on it. One week of "would be
   dormant" gives the real task count and catches threshold mistakes at zero risk.
2. **Paper first.** Enable dormancy for paper bots: no money, biggest share of tasks, wake
   is in-process.
3. **Live bots without positions.** Wake path live on stream + sweep. Measure
   deposit-to-running latency against the target.
4. **Live bots with positions.** Last, because it touches exits. Exit-floor threshold and
   the rehydrate path get their own soak.
5. **Cleanup.** Delete the latch and the backoff, retire the widened funding sweep, update
   the activation gate.

One flag with a per-mode split; every step reverts by flipping it. Reverting leaves rows
marked dormant; the old reconcile query ignores the column and respawns them (today's
behaviour).

## 6. Decisions still open

* **Middle tier or not.** A bot that can pay rent but not a buy could run a reduced task
  keeping position marks fresh without the candidate pipeline (per-task interest filter in
  the dispatcher). The stated rule is "no balance, nothing runs"; this proposal follows it
  and treats the middle tier as a later option.
* **Dust positions.** A position worth less than the exit floor never closes and nothing
  writes it off automatically. Dormancy hides the noise, not the row. A scheduled write-off
  after N days below the floor is a separate small decision.
* **What paused should mean.** The reduced-mode machinery would also let a paused bot sell
  its positions, closing the `st-sniper.md:105` gap. Same code, different trigger, separate
  decision.
* **Delegation push.** A newly delegated wallet reaches the indexer's filter within 60 s. A
  control-channel push would make first funding after delegation instant too. Nice to have.

## 8. Review reconciliation (2026-09-10)

An independent code-level review (`botd-funding-gated-tasks-review.md`) checked v1 against
`35c5c31`. Every claim spot-checked here was correct. This section records what changed.

### 8.1 Corrections to §1 (the diagnosis of today)

* **The `FundingEvent` path is dead, not slow.** The stream consumer writes
  `observed_balance_lamports` within a slot; the funding watcher's sweep then compares
  `observed > bot.observed_balance_lamports` (`funding_watcher.rs:415`) and sees no increase.
  For active per-wallet bots the event never fires. The only recovery is the ungated 60 s
  ledger resync, so deposit → buys re-enabled is ≈62 s today, not "60 s to 5 min".
* Spawn grounding is `get_multiple_balances` (confirmed), not `getBalance`, and an RPC error
  does **not** fail the spawn: the task starts with `free = 0`, un-grounded
  (`bot_engine.rs:3341-3361`).
* The exit floor is route-dependent: 2,044,280 on wrapping routes, 895,880 or 5,000 on
  pump.fun direct (`executor.rs:1666-1735`). The ledger's `RENT_FLOOR_LAMPORTS` (2,105,000)
  is 60,720 lamports stricter than the executor's.
* Single-writer-per-region is a manifest promise: the boot guard refuses only
  `in_memory + REPLICA_COUNT>1 + signing` (`wallet_ledger_bootguard.rs:100-110`); there is
  no lease or fence on this commit.
* `spawn_bot` starts two forwarders plus the main loop (not three forwarders), before the
  task is registered. Reconcile warns on every structural attempt once per backoff, not once.

### 8.2 Position-safety findings the proposal must not multiply

All four exist today and get worse when running → dormant → running becomes routine:

1. A `below_exit_floor` sell latch is never cleared by a deposit; a funded wallet stays unable
   to exit for up to 15 min (`bot_engine.rs:5802-5824`, `:1062-1109`). Two prod bots today.
2. An ambiguous-timeout buy is committed to the ledger and inserted into `open_positions`
   with `token_amount: 0` but never persisted (`bot_engine.rs:9019-9099`); any stop loses it.
3. A curve-phase rehydrate sets `mark_unknown = false` and reprices at genesis reserves,
   so the first 2 s heartbeat can fire stop-loss before any frame (`:5535`, `:7666-7683`).
4. Phantom write-off (`InsufficientBalance{available:"0"}` on a position > 180 s) can delete a
   real position on RPC index lag (`:10642-10670`).

### 8.3 Design changes accepted into v2

| # | Change | Why |
|---|---|---|
| 1 | `spawn_bot` re-reads `run_state` under the per-bot lock, exactly as it re-reads `state` (`bot_engine.rs:3539-3559`) | reconcile snapshot vs a task that just persisted `dormant` |
| 2 | Router applies a slot-monotonic guard per wallet before acting on a frame | out-of-order frames leave the balance stale-high (`wallet_balance_consumer.rs:145-149`) |
| 3 | Paper wake goes through the `AdjustAllocation` handler: if the target is dormant, spawn; the dormant sweep includes paper bots via `free_balance_lamports` (`repo_bots.rs:1261-1285`) | `adjust_paper_allocation_in` is a silent `Ok` when no live ledger exists (`bot_engine.rs:3461-3463`) |
| 4 | New wake outcome **`hold_ungrounded`**: if spawn grounding fails, the task stays up with buys refused and re-grounds on the 60 s resync; it does NOT count toward the dormancy grace | otherwise a wake during an RPC blip loops spawn/sleep every ~90 s |
| 5 | Exit floor comes from `plan_native_overhead` for the position's route, not a constant; the buy threshold stays `compute_buy_outflow_for` with the 60,720-lamport gap documented | §8.1 |
| 6 | Grace timer is monotonic and reset by any open reservation, sell claim, in-flight signature or `Funded` input; an un-grounded ledger never satisfies the sleep predicate | orphaned reservations starve `free` (`wallet_ledger.rs:626-657`) and would put a funded bot to sleep |
| 7 | The wake path also clears `below_exit_floor` sell latches, and a running bot's `Funded` input does the same | §8.2 item 1 |
| 8 | Reconcile and boot spawn with bounded concurrency (≈8 in flight) | serial spawn stalls the sweep on a wake burst (`bot_engine.rs:2535-2577`) |
| 9 | Reconcile's list maps per-row serde failures to skip + metric instead of failing the region (`bot_lifecycle.rs:761-772`) | one bad `config` row currently aborts boot and every sweep |
| 10 | Export the indexer's `wallet_pub_dropped` counter and fail the indexer health check when the wallet drain task exits (`st-indexerd.rs:11146-11166`) | the stream's five loss points are unmetered today |
| 11 | `state` and `run_state` are ANDed everywhere; pausing or archiving a dormant bot clears the router entry | scenario W/Y in the review |

### 8.4 Deferred or declined, with reasons

* **Fenced region lease.** Real gap, but orthogonal: dormancy adds no second process. Parallel
  track. Interim: make the heartbeat cross-check refuse to boot instead of `error!`.
* **Middle tier** (rent but no buy): still an open decision; the reviewer's Phase 4 item, not a
  precondition.
* **Reviewer's Phase 1 as a blanket gate.** Items 1-5 gate live bots with positions; only the
  curve-rehydrate fix (item 3) gates the paper step, because paper bots hold paper positions
  that would fire fake stop-losses.

### 8.5 Rollout, revised

0. **Safety.** §8.2 items 1-4 plus §8.3 items 9-10. Ships on its own; useful even if dormancy
   never lands (two live bots are stuck on item 1 today).
1. **Shadow.** Persist `run_state`, act on nothing, one week.
2. **Paper.** Dormancy on, wake via `AdjustAllocation` + sweep. Requires §8.2 item 3.
3. **Live, no positions.** Stream wake + sweep + bootstrap; measure wake latency.
4. **Live, with positions.** Requires all of phase 0.
5. **Cleanup.** Delete `InsufficientBalanceLatch`, `SpawnBackoff`, the widen-to-active sweep,
   `ledger_drift.rs`; fix the stale doc comments at `bot_engine.rs:957-970`, `:11130-11134`,
   `:2333-2340`, `:2470-2473`; add the "dormant but funded > 2 min" alert.

### 8.6 Phase 0 execution (PR #2107, 2026-09-10)

All five safety items are implemented, tested and open for review on
`fix/bot-funding-safety-phase0` → `dev`. Nothing in Phases 1-5 has started.

| Item | Commit | What changed |
|---|---|---|
| Below-floor latch cleared by funding (§8.2 item 1) | `f0daf735b` | Latches now carry a KIND; a rise in the ledger's spendable figure on the 2s tick clears only the money-condition ones. Uses the ledger rather than `FundingEvent` precisely because §8.1 proved that event never fires for a per-bot wallet. |
| Curve rehydrate is unpriced (§8.2 item 3) | `feb5abb6e` | `mark_unknown` is now unconditional at rehydrate. Two existing tests that used a price exit as a vehicle were moved to the price-free max-hold sweep — they only ever passed by trusting the genesis mark. |
| Region availability (§8.3 item 9) | `ff344f201`, `346a35acd` | Undecodable rows are skipped, not propagated, with `bot_row_undecodable_total{region}`. The follow-up commit is a REVIEW CATCH: the skip also removed the bot from reconcile's desired set, and the stop set is `live \ desired`, so a row going bad while its bot ran read as an orphan and got the task killed. Skipped ids are now excluded from both sides of the plan. |
| Phantom write-off second witness (§8.2 item 4) | `c10345b02` | A single on-chain zero no longer qualifies at any age; the run must persist across a 60s window, and any non-zero read resets it. The witness rides the per-mint exit tally. |
| Ambiguous-timeout buy persisted (§8.2 item 2) | `a26054dcd` | New `record_unconfirmed_position` writes the position row alone (never a fabricated `bot_trades` row). Best-effort, paper-exempt. |

Not in this PR, still open from §8.3: the slot-monotonic guard and wake map
(items 1-2, 7 — they belong with the router in Phase 3), paper wake (item 3),
`hold_ungrounded` (item 4), executor-derived exit floor (item 5), monotonic
grace (item 6), bounded spawn concurrency (item 8), and the indexer metering
(item 10). Those land with the phases that need them.

Two live bots (`4825685e` prak, `8070c831` zamanibeta) are stuck on the item-1
bug right now, which is why Phase 0 ships ahead of everything else.


> **2026-09-21 — switches removed.** Every phase is promoted, so the three `BOT_DORMANCY_*` switches, the `shadow` mode, the census metric and the `flag_off` wake trigger are deleted (solana-terminal `feat/dormancy-always-on`, TRE-4487). Dormancy is unconditional for paper and live bots (with and without positions) wherever the engine reconciles; the only "off" is topology (an engine without reconcile never sleeps a bot). The positions rule goes live in prod with that deploy (census 2). Rollback = the previous build, not a flag.

## 9. Build log (2026-09-18)

What shipped after Phase 0, against §8.5. Linear: TRE-3247 (phase 0), TRE-4438
(phase 2 follow-up), TRE-4487 (phases 3-4).

| Phase | PR | Switch / state | Notes |
|---|---|---|---|
| 2. Paper | #2174 (code, in prod), #2360 (paused-dormant fix + dashboard + alert, dev) | `BOT_DORMANCY_PAPER`: staging `on`; prod `shadow` → **`on` via #2371** | Prod census 359 of 361 buys-paused paper bots after the 09-17 restart; FE #4913 renders `engine_dormant` on main |
| 3. Live, no positions | PR #2375 (TRE-4487), stacked on #2371 | `BOT_DORMANCY_LIVE`: staging `on`; prod `on` since 2026-09-21 (census 52, 43 slept in the first tick, tasks 220 -> 177, funded-but-dormant 0; first stream wake on prod: bot `hi` of abhi2007, 45 ms after the deposit frame) | reason `unfunded`; wake threshold = one buy + the ledger floor (on-chain), so the woken task's buys actually resume; sleep write conditional on `observed_balance_lamports`; stream wake through the existing bot-wallet balance consumer + slot guard + detached spawn + latency histogram; sweep does a batched `getBalance` over dormant wallets (100/call) with DB fallback; bootstrap sweep on every (re)subscribe |
| 4. Live, with positions | PR #2375 | `BOT_DORMANCY_LIVE_POSITIONS` (capped by the live switch): staging `on`; prod `shadow` | reason `below_exit_floor`; threshold = the cheapest exit floor among its positions (5,000 on-curve, 2,044,280 after — `plan_native_overhead` by route), so a bot that can still sell anything stays; positions rehydrate on wake |
| 5. Cleanup | PR #2385 (TRE-4497, stacked on #2375) | `blocked` run_state + retry + `BotdBlockedBots`; `SpawnBackoff` and `ledger_drift.rs` deleted | `InsufficientBalanceLatch` and the widen sweep kept, see below |

**Promotion of each live switch** (prod): compare the dashboard's "Would-sleep
census by reason" (`botd_dormancy_shadow_total{reason}`) with the candidate set
of that kind — live bots logged `buys paused` with `low_balance` and no
positions (44 of 48 on 09-17) for `unfunded`; live bots holding positions that
tripped `sell_below_exit_floor` for `below_exit_floor` — then set that switch
to `on`. Rollback per switch is `off`. Staging never exercises the stream wake
(its indexer pins `BOTWALLET_SOURCE=off`); only prod does.

**New alerts:** `BotdDormantBotFundedNotWoken` (§4's one alert): dormant bots
the sweep found funded, non-zero for 3m; `BotdBlockedBots` (phase 5): blocked
bots standing for an hour.

**Review corrections folded into #2375 (2026-09-18):** the with-positions
rule follows the executor's non-monotonic rent-reserve band (a native exit
is refused below 5,000 lamports AND inside [890,880, 895,880)), so the
threshold is "the cheapest next-landing balance among its positions", not one
floor per route; the heartbeat carries `dormant_reasons` and the bots API an
additive `engine_dormant_reason` (`paper_spent` | `unfunded` |
`below_exit_floor`), read from the same snapshot as the task, and
trenchers_fe #5860 words the badge and AI copy by it ("add SOL to sell" for a
bot holding positions); the bot-wallet balance consumer drops frames older
than the wallet's last seen slot before the write-through and the wake.

**Decided against, with reasons:**

* Resyncing a RUNNING bot's ledger from a stream frame (§2.3, second half):
  a processed-commitment number would then gate a real buy, which §2.4 only
  argues is safe for STARTING a task. The 60s confirmed resync stays; the
  below-floor latch clear from #2107 already answers a top-up on the next 2s
  tick.
* Retiring the funding watcher's widen-to-active sweep (§4 "Removed"): it is
  what keeps `observed_balance_lamports` fresh for RUNNING bots when a stream
  frame drops, and the live sleep write now reads that column. Cheap (one
  poll per 5 min) and load-bearing; kept.

**Phase 5 as built:** `blocked` run_state replaces the 600s structural-refusal
backoff (10 key-less Privy bots retried every backoff on 09-17): reconcile
parks the row with the refusal as `run_reason`, the user-intent trigger and a
ten-minute retry in the sweep loop clear it, `botd_blocked_bots` +
`BotdBlockedBots` (1h) make it an ops queue. `SpawnBackoff` and the unwired
`ledger_drift.rs` are deleted. Kept, with reasons: `InsufficientBalanceLatch`
(113 references; it still gates buy attempts of an AWAKE bot holding positions
below one buy, which dormancy does not cover, and its clear paths were fixed
by #2107), and the funding watcher's widen-to-active sweep (above).

**Review corrections folded into #2385 (2026-09-18):** `mark_blocked` is
fenced on the `config_version` the refused spawn was planned against (an
owner's repair racing the refusal is never overwritten); a blocked bot is
visible to clients as `engine_blocked` + `engine_blocked_reason`
(`missing_key` | `invalid_config` | `refused`; heartbeat `blocked_bots`,
trenchers_fe #5889 renders "Can't start" instead of "Starting…"); the blocked
retry counts completed cadence sweeps only, so it never fires at boot or on a
stream reconnect. #2371 and #2375 merged to dev on 09-18; #2385 is 5/5.

**Still open (§2.8 and §6):** a Start on an unfunded wallet lands
active+dormant instead of a 400; the middle tier, the dust write-off and
paused-can-sell.

## 7. Method

Five read-only code walks over `crates/st-sniper`, `st-botd`, `st-indexer`, `st-api`,
`st-db` and `docs/architecture` at `35c5c31`, plus live Prometheus, ClickHouse and Postgres
reads on 2026-09-10. Every `file:line` above is from that commit.
