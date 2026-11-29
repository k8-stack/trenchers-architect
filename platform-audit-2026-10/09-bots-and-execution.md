# 09 — Bots and trade execution (the execution plane)

Status: DRAFT · 2026-10-29 · stream 09 · Sources: backend `st-wt-audit-main` @ `d0dc05d9a` (prod runs `5a5c9f8a6`; the diff between them touches st-botd only in the OPS probe server, see §14); live telemetry 2026-10-22 18:00Z to 2026-10-29 18:08Z (cluster `franktrench-production`, namespace `trenchers`); raw outputs in `evidence/09-execution/`.

Short paths used below: `B` = `crates/st-sniper/src/bot_engine.rs` (70,612 lines), `E` = `crates/st-engine/src/executor.rs` (38,952), `C` = `crates/st-botd/src/control.rs`, `R` = `crates/st-db/src/repo_bots.rs`, `T` = `crates/st-engine/src/trade_service.rs`, `SC` = `crates/st-solana/src/client.rs`. All `path:line` cites are `@ d0dc05d9a`.

Prior work reused (not redone): `architect/botd-scaling/` (traced at `e761296ac`, 2026-10-26: 02, 02b, 03, 04, SUMMARY), `architect/db-pool-timeout-sell-path-diagnosis.md`, memories `botd-startup-probe-crashloop`, `supabase-pooler-gate-stats-hotfix`, `botd-signals-lag-exit-only-fix`, `paired-route-leftover-archive-stuck`, `botdf4-cpu-incident-and-pager-gaps`. Where a prior claim was re-checked at `d0dc05d9a`, the text says "re-verified"; where it was not, it says "per botd-scaling, not re-traced".

## Summary

1. **The `PersistTradeFailed` alert firing at 17:48Z is a paper-trading event, not a live-money event.** Every one of the 62-plus lines carries `paper=true` and a synthetic signature (`paper-buy:`, `paper-sell:`); the error is `pool timed out while waiting for an open connection`. A Loki query for the same message with a non-`paper-` signature returns 0 lines for 2026-10-28 18:01Z to 2026-10-29 18:01Z. [Verified: `evidence/09-execution/logs-excerpts.txt`]. The alert text ("a bot trade EXECUTED on-chain") is false for these lines, but the code path is shared with live, so the same pool collapse would produce the same state for a live trade (PA-09-01, PA-09-02).
2. **Root cause of the 17:48Z burst is Postgres-pool starvation inside st-botd, shared by 577 bot tasks.** Pool size 20; per-minute minimum idle fell to 0 at 17:51Z (and at 15:32Z in the 30-minute samples). Eight or more paper bots persisted the same signal (same slot) at 17:48:03Z and all hit `PoolTimedOut`. [Verified for the pool dip; the stampede mechanism is [Inferred]].
3. **Single replica is enforced by the manifest alone.** `REPLICA_COUNT` is unset in prod (boot log 12:10Z), the wallet ledger is `in_memory`, and the heartbeat cross-check only warns. [Verified: boot log; B:2782 region; `st-botd/src/lib.rs:258-275`]. Two replicas would double-run every bot (botd-scaling M1, not re-traced).
4. **The buy path can still double-buy after blockhash expiry.** `signature_status_searched` maps HTTP error, non-2xx and parse failure to `NotFound` (SC:2550-2610), and the buy resign loop treats `NotFound` as proof of not-landed and re-signs with a new signature, up to 3 times (E:6909, E:7093-7232). Sells were fixed (same-signature recovery, E:21235). [Verified in code; frequency [Unknown]].
5. **Landed-but-unpersisted live trades have no reconciler.** `record_buy` and `record_sell` are three auto-commit statements, no transaction (B:25192-25365). A failed persist leaves a RAM position and a committed-pending wallet reservation; after a restart nothing rebuilds it. The alert only fires; recovery is manual. 0 live occurrences in the last 24h; 7-day live count [Unknown] (Loki timed out).
6. **A manual-trade persist failure has no alert at all.** `T:1219-1229` logs `trade recorded on-chain but DB insert failed — reconciliation needed` at WARN; the `PersistTradeFailed` regex is `executed on-chain but persistence failed`, so it does not match (PA-09-08).
7. **Restarts are frequent and each one is a drain-versus-confirm race.** 22 distinct st-botd pods exported metrics in 7 days (about 21 restarts, includes the 10-29 crash loop). Drain budget is 5 s + 30 s inside a 40 s grace, while one confirm window is 30 s with no shutdown check (E:4871, E:7036-7048; `st-botd/src/lib.rs:621-637`).
8. **The 10-29 startup crash loop is fixed in code on main but the live cluster and main manifest now disagree.** Live probe: `/healthz`, failureThreshold 120 (kubectl-patched). Main manifest: `/startupz`, which the running image `5a5c9f8a6` does not serve (`git show 5a5c9f8a6:crates/st-botd/src/http.rs` has 0 matches). Applying the manifest without the new image, or rolling the image back after it, would restart the loop (PA-09-12).
9. **Insufficient-fee handling has a buy-side breaker but no sell-side one.** One live bot was at 330 consecutive sell failures (`insufficient balance: need 1, have 0`) at 18:02Z, retrying about every 0.5 to 2 s. Sell insufficient-balance failures were 1,492 in 7 days, the largest failure class (PA-09-11).
10. **Facts to users are pub/sub only.** `BOTS_FACTS_STREAM` is commented out in the prod manifest, so bell rows, points and PostHog side effects that st-api derives from `bots:events:critical` are lost if st-api is down or reconnecting at that instant (PA-09-14).

## Scope and method

In scope: st-botd (the only process that runs the bot engine in prod), st-sniper (engine, decisions, ledgers, dormancy, funding), st-engine executor and landing rails, st-signing (Privy), st-db repos (bots, positions, fees, claims, tx attempts), the st-api manual-trade routes (`routes/trades.rs`, `swap_idempotency.rs`) and the user-facing outputs `bots:events` and `bots:facts`. Out of scope: the indexer (docs 02 to 04) and the WebSocket delivery (doc 08), except where botd consumes or feeds them.

Method: read the pinned source; check each prior-audit claim against `d0dc05d9a` by `grep`/`sed`; pull 7-day Prometheus series and Loki excerpts, read-only. Nothing was compiled or run. Roughly 25 production reads succeeded; a few later reads (Redis `XLEN`/`XINFO` through `kubectl exec`, `bot_events_publish_total`, `botd_events_dropped_total`) were refused by the session's permission classifier and are listed under "Measurements not available".

Telemetry caveats that change how numbers read:

- `increase()` over 7 days across 22 pods undercounts the first sample of every new series and extrapolates at resets. For a small counter, read the per-pod counter directly (done for `bot_trade_persist_failed_total`).
- Most `bot_*` trade metrics are **live only** by design (`docs/architecture/st-botd.md` "Prometheus metrics — LIVE ONLY"), but `bot_trade_persist_failed_total` is incremented from the shared persist arm and so also counts paper (B:15960 region, B:19842). The two are not comparable.
- Any window including 2026-10-29 17:40Z onward is an incident window (README). The 7-day series below are mostly outside it.

## 1. The execution plane

```mermaid
flowchart LR
  IDX["st-indexerd<br/>frame stamper"] -->|"PUBLISH signals:trades (pub/sub, no replay)"| DISP
  IDX -->|"XADD signals:frames (mirror, not read by botd)"| SF[("signals:frames stream")]
  subgraph BOTD["st-botd pod (1 replica, Recreate)"]
    DISP["signals dispatcher<br/>B:8615-8760"] -->|"broadcast 4096"| FWD["per-bot forwarder<br/>B:8801"]
    FWD -->|"mpsc 256"| TASK["bot task (577 running)<br/>run_bot_task B:10667"]
    CTRL["botcmd consumer<br/>C:892-1105"] -->|"mpsc 16 manual / 256 input"| TASK
    REC["reconcile 10 s<br/>B:3305"] --> TASK
    TASK --> LED["wallet ledger<br/>in_memory (RAM)"]
    TASK --> ADM["admission<br/>Redis Lua coord:adm"]
    TASK --> EXE["executor (st-engine)<br/>quote, build, sign, submit, confirm"]
    TASK --> PST["persist: bot_trades, bot_positions,<br/>fee_ledger, bot_sell_claims, bot_tx_attempts"]
    TASK --> EVQ["event lanes<br/>bulk 4096 / critical 4096"]
  end
  API["st-api<br/>routes: bots, trades"] -->|"XADD botcmd:us-east"| CTRL
  API -->|"manual swap: in-process executor"| EXE
  API --> IDEM[("Redis swap:idem:*")]
  EXE -->|"signMessage 10 s timeout"| PRIVY["Privy"]
  EXE -->|"race: Jito / Helius Sender / keyed RPC"| RAILS["landing rails"]
  RAILS --> SOL[("Solana")]
  EXE -->|"getSignatureStatuses"| RPC["RPC (Helius)"]
  PST --> PG[("Supabase Postgres via pooler<br/>pool 20")]
  ADM --> RDS[("Redis")]
  EVQ -->|"PUBLISH bots:events:{user} + :critical"| RDS
  EVQ -.->|"XADD bots:facts (flag OFF in prod)"| RDS
  RDS --> WS["st-ws-server / st-api side-effects"]
  TXR["tx_cost_resolver"] -.->|"settles cost from bot_tx_attempts"| PG
```

Legend: solid = verified in code or live telemetry; dashed = inferred or disabled. Paper bots use the same task, the same persist arm and the same pool; only the executor differs (§12).

### 1.1 Process facts (all [Verified])

| Fact | Value | Evidence |
|---|---|---|
| Replicas / strategy | 1 / Recreate, grace 40 s | live `kubectl get deploy` 2026-10-29 18:00Z; `k8s/frankfurt/apps/st-botd.yaml:15-28` |
| Resources | requests 6 CPU / 4 Gi, limits 8 CPU / 8 Gi, node pool botdf8 | same |
| Image | `5a5c9f8a6` | same |
| Tasks | `bot_engine_tasks_running` 577; `botd_running_bots{mode=live}` 10; open positions 1,826; dormant live: unfunded 62, below_exit_floor 6, pnl_limit 1 | prom 18:00Z |
| CPU (sum, 5 m rate, 12 h steps) | 1.5 to 4.4 cores; 4.44 at 18:02Z | `evidence/09-execution/prom-7d-...txt` |
| Memory working set | 1.38 GiB (10-22) rising to 3.6 GiB (10-26 on) and 4.37 GiB at 18:02Z vs 4 Gi request | same |
| Pod churn | 22 distinct pods in 7 days | same |
| Wallet ledger | `in_memory`, `replica_count=1` (REPLICA_COUNT unset), `signing_enabled=false` | boot log 12:10:19Z |
| Contention tracker | `redis` | boot log 12:10:19Z |

Observation: 10 live bots versus 567 paper-or-dormant bots means most task CPU, most persist traffic and most pool pressure are paper. Live correctness depends on infrastructure that paper load can starve (PA-09-02).

## 2. Signal consumption

### 2.1 Path

1. The indexer publishes each stamped frame to the pub/sub channel `signals:trades` (`st-common/src/redis_keys.rs:308`) and mirrors it into the stream `signals:frames` (`redis_keys.rs:327`). **botd subscribes to the pub/sub channel only** (`spawn_signals_dispatcher`, B:8615-8680; channel constant B:8745-8747). `signals:frames` is consumed by lab/replay tooling, not by the bot engine [Verified by grep: no `signals:frames` reference in `crates/st-botd` or `crates/st-sniper/src`].
2. `dispatch_signals_payload` (B:8689-8760) per frame: parse; `last_price.observe_seq(ev.seq)` for gap detection; drop if the engine cannot execute the launchpad (`engine_can_execute`, counted in `signals_dispatcher_dropped_total`); record data-quality verdict and last price; drop if no running bot wants the launchpad/mint (`launchpad_interest.fleet_wants`); `signals_dispatched_total++`; `broadcast::send` (capacity `DISPATCH_BROADCAST_CAPACITY` = 4096, B:180).
3. One forwarder per bot (B:8801-8830) moves frames from the broadcast to the task's `mpsc` (`TASK_INPUT_BUFFER` = 256, B:185). `Lagged(n)` is logged and the frames are lost (B:8825-8830).
4. The task dedups on `FrameKey` (the fill identity: slot, trade leg, last signature; B:11618-11640, `DEDUP_MAX_ENTRIES` 256, B:220) then runs `handle_signals_event` inline (B:11383-11415).

### 2.2 What the "live fence" guarantees

The only continuity mechanism is the **ordinal check on the shared last-price board**: the indexer stamps a dense `seq`; a gap clears the board (`observe_seq`, last_price.rs), and a reconnect of the subscription clears the board and the data-quality verdicts (B:8664-8680, metric `bot_last_price_board_cleared_total{reason="reconnect"}`). Consequences, all [Verified in code]:

- The fence protects **manual buys priced from the board** (`manual_buy_state`): no price is handed out if no frame of any mint arrived for `FEED_SILENCE_MAX` = 5 s, nor for a price whose continuity cannot be proven for more than `UNVERIFIED_MAX_AGE` = 90 s (last_price.rs:92-97).
- It does **not** gate automatic entries or exits. Frame age (`FrameStamps.emit_ms`) is measurement only: the comment on `SignalsFrame.stamps` says "never read by a decision" (B:8890-8895), and `observe_frame_lag` only feeds two histograms (B:11608-11616).
- A frame lost on the wire (pub/sub, no replay) or dropped on `Lagged` is not detected by the bot task. A lost **entry** frame is a missed trade (acceptable). A lost **exit** frame is bounded by the 2 s re-evaluation tick (`POSITION_REEVAL_INTERVAL`, B:199, B:10941), which re-runs exit rules on the held position's last known state even with no new frame.
- A duplicated frame (indexer replay after a LaserStream reconnect re-emits the same fill) is dropped by the per-task `FrameKey` dedup, which is in RAM and bounded to 256 entries per bot (oldest 25% pruned, B:11748-11760). A duplicate arriving after eviction would be re-evaluated; the rebuy guard, the admission slot and the unique index `(bot_id, mint, side, slot)` are the downstream backstops.

### 2.3 Stale-price handling

| Situation | Behaviour | Evidence |
|---|---|---|
| Task busy in a swap (inline `try_buy`/`try_sell`, up to confirm + recovery windows) | Frames queue in the 256 mailbox; forwarder blocks on `send().await`; the broadcast (4096) then lags and frames are dropped. When the task resumes it processes the **queued, now-old** frames in order before newer ones; no age filter | B:8821, B:11383; no age gate found in `handle_signals_event` path [Inferred from absence] |
| Mint quiet for 2 to 3 s | Task prunes its own price for non-held mints every 2 s; a held mint keeps its last state and is re-evaluated by the 2 s tick | B:18070-18075 comment, B:10941 |
| Manual buy, no own price | Priced from the shared board if the frame is within the retention window (600 s default) and continuity proven; else `manual_buy_no_price` refusal; or held up to `MANUAL_BUY_PRICE_WAIT` and never past the click's 30 s age | last_price.rs:79, B:3938-3965, B:18060-18110 |
| Feed stall | Board refuses prices after 5 s without any frame | last_price.rs:97 |
| Reconnect | Board and quality verdicts cleared; data-quality latch stays | B:8664-8680 |

Measured freshness (24 h window ending 18:02Z): frame age p50 31.6 ms (1 h), p99 246 ms; slot lag p99 1.05 slots. Signal rate: 69.3 M frames accepted in 7 days, 63 to 175 per second across 12-hour steps. [Verified: prom]

Landing delay is the large term: `botd_trade_landed_slot_delta` p50 4.6 slots and **p95 77.5 slots** (about 31 s at 400 ms/slot); `bot_live_buy_trigger_to_land_slots` p95 53.6 slots. [Verified: prom, 24 h]. A buy that lands 50 to 77 slots after its trigger has been decided on a price that is 20 to 30 s old. Slippage limits are the only protection; no pre-submit "is the trigger still fresh" check exists in the path read (PA-09-09).

### 2.4 Missed or duplicated signal: net effect

| Event | Consequence | Correctness impact |
|---|---|---|
| Frame missed (lag, reconnect) | Missed entry or later exit evaluation | Opportunity loss; exits bounded by 2 s tick; no money inconsistency |
| Frame duplicated (indexer replay) | Dropped by FrameKey if still in the 256-entry window | None normally; rebuy guard and unique index behind it |
| Same frame to N bots | N independent buys (by design); the 17:48Z log shows 9 paper bots on one slot | Concentration, not a bug |

## 3. The command stream (`botcmd:{region}`)

Producer: st-api XADDs `ControlCommand` JSON to `botcmd:us-east` (docs `st-botd.md` §8.1). Consumer: `spawn_control_consumer` (C:892).

| Property | Behaviour | Evidence |
|---|---|---|
| Group / consumer name | group `botd`; consumer `{region}-{pid}`; `pid` is 1 in a container, so every replica would share one name | C:903 |
| Read loop | one sequential loop: XPENDING gauge, then `XAUTOCLAIM` (min-idle 0, count 64), then `XREADGROUP` block 5 s count 64; each entry is applied **inline** before the next | C:974-1045, C:79-93 |
| ACK | after the apply returns, **Ok or Err**, and for bad frames; a failed `spawn_bot` is not redelivered; the 10 s DB reconcile is the healer | C:20-38, C:1053-1105 |
| Group creation | `XGROUP CREATE ... $ MKSTREAM`; commands added before the group existed are not read | C:959-971 |
| Ordering fence | per-bot `last_applied_seq`, RAM, advanced by spawn/stop only; `seq` is the publisher's wall-clock micros | C:20-30, C:553-600 |
| Freshness | manual open/close, paper `adjust_allocation`, `set_position_hold` are dropped when older than `MANUAL_COMMAND_MAX_AGE_SECS` = 30 s and **do not** advance the fence; spawn/stop/archive are not age-gated | C:98-118, B:3965 |
| Manual lane in the engine | `manual_tx` mpsc of 16 per bot, separate from the 256 input mailbox; engine re-checks the 30 s age when the task reads it and bounds the held buy's wait | B:186, B:3925-3965, B:11225-11275 |
| Duplicate manual buy | `HandledManualBuys` (RAM, 4,096 keys, time-pruned) keyed on bot, mint, `client_attempt_id`, publish time: a second copy is dropped without an answer | B:3988, B:4030-4075, B:11253 |
| "Buy anyway" | claimed in Redis (`CLAIM_LUA`, key `coord:forced:{mint}`, 10 min TTL) so a second delivery is a `Duplicate` whatever happened to the first | coordinator.rs:621-640 |
| Sell command | admission inserts the durable `bot_sell_claims` row under a 5 s budget so a stuck INSERT cannot block the shared reader | C:114, C:593-598 |

Measured (7 days, namespace `trenchers`): 13,394 applied_ok, 44 applied_err, `expired` shows 0 by `increase` but a live `expired` series exists on the current pod, so 0 is an artifact of first-appearance (see telemetry caveats). Actions: open_position 4,157, close_position 2,806, spawn 3,075, stop 2,952, adjust_allocation 393, archive_fence 20, archive_quiesce 17, set_mint_rejected 17. Pending entries 0 now. Stage p95 (24 h): consume 49 ms, dispatch 1 ms, mailbox 13 ms, handle 445 ms. `botd_control_consume_lag_seconds` max over 7 days is 0 to 30 s on 20 pods and **199 s on the current pod** (started 12:10Z): the backlog that built while the pod crash-looped 11:56 to 12:12Z was applied after boot. Spawn/stop have no age bound, so a 199 s-old `stop` or `spawn` is applied as is; manual trades of that age are dropped. [Verified: prom, memory `botd-startup-probe-crashloop`]

Duplicate delivery analysis:

- Redelivery by `XAUTOCLAIM` happens only for entries that were read but not ACKed, i.e. a crash between read and ACK. The window is milliseconds for a command that is handed to a mailbox, because ACK follows the hand-off, not the trade.
- The inverse risk is more relevant: **the ACK happens before the trade finishes**. A manual buy dispatched to a task and then lost to a restart is not redelivered and not reported as failed by the stream; the user sees whatever the in-process receipt path says, and a copy re-delivered within 30 s after a restart is checked "as before" because `HandledManualBuys` is RAM (B:4038-4041).
- `seq` is the publishing st-api pod's wall clock (botd-scaling S16). With 2 st-api pods and skew, the stale-seq fence can mis-order a stop and a spawn from different pods by the skew. Not re-traced.

## 4. Per-bot task model, queues and bounds

| Structure | Bound | Overflow behaviour | Evidence |
|---|---|---|---|
| Dispatch broadcast (new tokens, pump trades, signals) | 4,096 each | receiver `Lagged`: warn, frames lost | B:180, B:2609-2612, B:8825 |
| Per-bot input mpsc | 256 | forwarder awaits (backpressure into broadcast) | B:185, B:6685 |
| Per-bot manual mpsc | 16 | enqueue fails fast with an error to the user (`enqueue_manual_cmd`) | B:186, B:6686, B:7775 |
| Dedup map per task | 256 keys | evicts oldest 25% | B:220, B:11748 |
| Handled manual buys (engine) | 4,096 keys, time-pruned | evicts oldest | B:3988 |
| Event lanes (to Redis) | bulk 4,096, critical 4,096 | bulk lossy; critical counted and retried | events.rs:155-196 |
| Sleep queue (off-hours) | `SLEEP_QUEUE_CAPACITY` | full queue keeps task awake | B:2701, B:4511 |
| Lifecycle | per-bot `lifecycle_locks` mutex around spawn/stop/restart, re-validating fresh DB state under the lock | serialises same-bot ops | B:4375, B:4741, docs §8.7 |
| Resync / reaper | hold-override resync 60 s, ledger reaper 22.5 s, reconcile 10 s | alert-only reaper | B:216, B:241, B:492 |

Task cost: about 5.5 millicores per running task (botdf4 incident, memory), so 577 tasks is about 3.2 cores at the measured 4.4 total. A task awaits its swap and its persist **inline** (B:11666-style calls inside the loop), so one slow DB call stalls that bot's whole input for its duration; the broadcast backstop exists so one slow bot does not stall others, at the price of dropped frames for that bot (botd-signals-lag memory, 2026-09-17: residual per-frame `bot_sell_claims` INSERT on held mints).

Fan-out amplification: one frame can wake every bot that wants the launchpad; the 17:48:03Z lines show at least 9 bots deciding on one slot. Each bot then persists independently (3 statements plus fee for live), so a signal burst is a write burst on a 20-connection pool.

## 5. The money path: decision to confirmation

### 5.1 Buy (live), stage by stage

| # | Stage | What happens | Code | Timeout / bound | Durable state after |
|---|---|---|---|---|---|
| 1 | Signal in | frame handled inline in the bot task | B:11383 | – | none |
| 2 | Gates | rebuy guard (RAM, `mark_traded` on land), exit-only snapshot, data quality, trading hours, PnL hold, rejected mints | B:14170 (rebuy), B:14111 (insufficient breaker) | – | none |
| 3 | Reserve SOL | `reserve_buy_owned` against the RAM ledger incl. durable exit-gas floor; fail-closed if floor cannot be written | B:14557, B:14638 | – | exit floor only |
| 4 | Admission | Redis Lua `coord:adm:{mint}`: one admission per (bot, mint) for `admission_ttl` = 45 s; Redis error = fail closed (`Unverified`) | B:14917, coordinator.rs:654-690, 917-990, 214 | Redis timeout | Redis key, 45 s |
| 5 | Identity | `trade_id = Uuid::new_v4()` in RAM | B:15149 | – | none |
| 6 | Execute with retries | `execute_buy_with_retries_timed` retries only provably-not-landed slippage/would-fail | B:15184, B:16607-16660 | – | – |
| 7 | Quote/build/sim | direct venue or aggregator route; shared ALT | E: `execute_swap_with_fee_account` 7290 | per-leg RPC timeouts | none |
| 8 | Sign | Privy `signMessage` on the serialized message (`POST /v1/wallets/{id}/rpc`) | `st-signing/src/privy.rs:683-735` | HTTP client **10 s**; no retry on sign | none |
| 9 | Pre-submit record | `on_signature` hook at `Signed` stage `tokio::spawn`s `record_tx_attempt` (INSERT ... ON CONFLICT (signature) DO NOTHING); **not awaited** | B:24105-24135, R:6454 | – | `bot_tx_attempts` row, best effort |
| 10 | Submit | race over landing rails with `submit_with_expiry_retry` (one resend only if every rail rejected the hash at preflight and status is NotFound) | E:6602, `lander/expiry_retry.rs` | rail transport 10 s per botd-scaling | tx on the wire |
| 11 | Confirm | `confirm_with_rebroadcast`: poll `getSignatureStatuses`, rebroadcast same bytes, only confirmed/finalized counts; blockhash-expiry check on its own cadence | E:6674-6770 | `confirm_timeout` **30 s** (E:4871) | – |
| 12 | Timed out | finalized/searched requery; `NotFound` = ambiguous ("may still land") | E:7061-7092 | – | – |
| 13 | Expired | searched requery; `NotFound` falls through to **re-sign with a new blockhash and a new signature**, up to `MAX_RESIGN_ATTEMPTS` = 3, backoff 200/400/800 ms; shutdown gate stops new windows | E:6909, E:7093-7232 | 3 more 30 s windows | new tx |
| 14 | Fill read | read landed amounts from chain (direct settle off for bots; botd reads delta) | B (fetch_sol_delta), `with_direct_fill_chain_settle(false)` `st-botd/src/lib.rs:205-211` | RPC | – |
| 15 | Ledger | `wallet_ledger.commit(guard, actual_outflow)` | B:15382 | – | RAM |
| 16 | Persist | `persist.record_buy` = INSERT bot_trades (unique `(bot_id, mint, side, slot) WHERE slot IS NOT NULL`), UPSERT bot_positions, INSERT fee_ledger (pending-with-evidence in a tx, or plain realised INSERT) | B:15721; B:25192-25365 | pool acquire retry x2 (50/100 ms) on `PoolTimedOut` only | PG rows |
| 17 | Confirm reservation | `confirm(ticket)`, RAM position inserted | B:~15730-15880 | – | RAM |

Total worst case for a buy that never lands: initial window 30 s + up to 3 resign windows of 30 s + backoff ≈ 2 minutes of inline blocking in one bot's task; the admission slot expires at 45 s (PA-09-13).

### 5.2 Sell (live)

`try_sell` (B:18592) → `try_sell_with_click_timing` (B:18680). Differences: no ledger reservation; a durable **claim** first: `INSERT INTO bot_sell_claims ... ON CONFLICT (bot_id, mint, sell_epoch)`, where `sell_epoch` derives from `opened_at` micros and the ladder tier (B:17434-17445, B:19045, R:7797); a claim older than `CLAIM_STALE_AFTER` = 600 s can be taken over by a full exit (R:7714, B:19065 log). The executor is built `.with_bot_sell_recovery()` (`st-botd/src/lib.rs:211`, E:21235): after the 30 s window it keeps the **same signature**, polls with history for up to `bot_sell_recovery_timeout` = 120 s (E:4875), and only declares not-landed when a history read after the finalized height passed `last_valid_block_height` returns null (E:6945-7019; shutdown breaks the wait with an ambiguous error). [Re-verified: constants and builder at `d0dc05d9a`; the 6945-7019 body per botd-scaling, not re-read line by line.] A sell call can therefore block a bot task for up to 150 s.

Persist: `record_sell` (B:19600; impl B:25377): INSERT bot_trades (stamps round-trip PnL on full exit), then UPSERT or DELETE position instance, then fee INSERT. On failure: partial ladder sells advance RAM; a full exit keeps RAM position, DB row and claim (B:19842-19880 comment).

### 5.3 Error classification (what is refunded)

`swap_error_did_not_land` (B:16920-16990): pre-submit variants (`InsufficientBalance`, `Validation`, `OrderNotFillable`, `Jupiter`, `SolanaRpc`, `RateLimited`, `ExternalApi`, `SlippageExceeded`, `TradingPaused`, Privy sign failures) return `true` → buy reservation released / sell claim released. `TransactionFailed` is `did_not_land` unless the text contains "may still land". Anything unknown is ambiguous (claim kept). Two weaknesses remain, both from botd-scaling and unchanged at this SHA:

- `SolanaRpc`/`ExternalApi` are treated as pre-submit, but a transport timeout **after** the bytes were sent on a rail yields such an error (botd-scaling S2). Whether any post-submit leg returns those variants is [Unknown]; the exhausted-resign message `shared_blockhash_failure` deliberately has no "may still land" (E:4407-4411), so an exhausted buy resign is classed did-not-land and refunded even though the last signature may land.
- The ambiguous buy arm commits the reservation at full outflow and writes a zero-basis position via `record_unconfirmed_position` (B:16196-16260, B:16358; impl B:25367). If that upsert fails the position is RAM-only.

### 5.4 Idempotency inventory

| Layer | Scope | Mechanism | Failure mode |
|---|---|---|---|
| Manual swap API `swap:idem:{user}:{key}` (prepare: `swap:idem:prep:...`) | one (user, key) | `SET NX EX 900` of `InFlight{fp}`; fingerprint = SHA-256/128 of the request body; later `Done`/`Failed` stored; duplicate → 409 (in flight), replay (done), 409 (mismatch) | **Optional**: no key means no protection (`idempotency_key: Option`, `routes/trades.rs:521`; `claim` returns `Execute` for `None`); a Redis error on the claim fails **open** (`swap_idempotency.rs:200-240`); an in-flight record whose process died stays `InFlight` for 15 min (409, fail-safe) |
| Bot buy admission | per (bot, mint) | Redis Lua, TTL 45 s | expires before a slow buy ends; Redis error fails closed |
| Bot rebuy guard | per task | RAM set of mints bought; rebuilt from `bot_trades.distinct_bought_mints` at spawn (fail-open on error, B:25149) | lost on restart if the earlier buy was not persisted |
| Bot sell claim | per (bot, mint, sell_epoch) | PG `bot_sell_claims`, stale takeover 600 s | takeover re-sells after 10 min if the first outcome was unknown |
| `bot_trades` unique index | `(bot_id, mint, side, slot)` where slot not null | `ON CONFLICT DO NOTHING` | key is slot, not signature; `slot IS NULL` rows are not deduped |
| `bot_tx_attempts` | signature | `ON CONFLICT (signature) DO NOTHING` | spawned, may be missing |
| `fee_ledger` | none (non-unique indexes only; `migrations/20260427000001_bots_and_admin.sql:242-244`) | – | a re-run of the fee INSERT would double-count; `with_pool_retry` retries only `PoolTimedOut` (`st-db/src/retry.rs:22-50`), which fails before the statement is sent, so the retry itself cannot double-insert (this retires botd-scaling's hypothetical S9 retry-duplicate; a missing fee row after a crash remains) |
| Manual command duplicate | per click | `HandledManualBuys` (RAM) + Redis CLAIM_LUA for "Buy anyway" | RAM lost on restart |
| Privy | wallet creation only | `privy-idempotency-key` header (24 h window) | sign has no idempotency key; the tx signature is deterministic for identical bytes |
| Facts to st-api | per fact | token `SET NX EX 120` inside the append script; `BOTS_USER_SEQ` numbering | stream disabled in prod (PA-09-14) |
| On-chain | per signature | a re-broadcast of the same bytes cannot double-spend; a **new** signature (re-sign) can | the weak point is the re-sign (PA-09-03) |

### 5.5 Buy path as a sequence, with the three ambiguity points

```mermaid
sequenceDiagram
  participant S as signal (pub/sub)
  participant T as bot task
  participant L as wallet ledger (RAM)
  participant R as Redis admission
  participant P as Privy
  participant X as landing rails
  participant C as chain / RPC
  participant D as Postgres
  S->>T: frame (256 mailbox)
  T->>L: reserve (fail closed on floor)
  T->>R: ADMIT_LUA (45 s)
  T->>P: signMessage (10 s)
  T-->>D: spawn(bot_tx_attempts)  %% not awaited
  T->>X: race submit
  X->>C: tx on the wire
  Note over T,C: AMBIGUITY 1: all rails error after bytes sent
  T->>C: poll status 30 s, rebroadcast same bytes
  Note over T,C: AMBIGUITY 2: status read fails (429) then re-sign = new signature
  C-->>T: confirmed
  T->>L: commit(actual)
  T->>D: INSERT bot_trades
  T->>D: UPSERT bot_positions
  T->>D: INSERT fee_ledger
  Note over T,D: AMBIGUITY 3: any of these three fails after the swap landed
  T->>L: confirm(ticket)
```

Legend: solid = the sequence in code (B:14557-15880, E:6674-7232); notes mark where the on-chain state and the database state can diverge. Dashed arrow = unawaited spawn.

## 6. Ambiguous outcomes and the `PersistTradeFailed` alert, exactly

### 6.1 What the alert is

Rule `PersistTradeFailed` (`k8s/frankfurt/monitoring/loki-alerts.yaml:133-146`): `sum(count_over_time({namespace="trenchers"} |~ "executed on-chain but persistence failed" [5m])) > 0`, severity critical, `for: 0s`. It matches two log lines emitted in B:15960 (buy) and B:19842 (sell), both at ERROR, after the engine got a successful swap result and `record_buy`/`record_sell` returned `Err`. The metric twin is `bot_trade_persist_failed_total{side}` (`st-common/src/metrics.rs:2226`). The rule is namespace-wide, so it also matches any other service printing the phrase.

### 6.2 What happened at 17:48Z (live evidence)

- 17:48:03.531Z to .565Z: at least nine `buy ... persistence failed` lines for nine different bots on **one slot and one mint**, plus one sell line; all `paper=true`, signatures `paper-buy:<hex>`; all `error="database error: pool timed out while waiting for an open connection"`. 17:52:29Z: two paper sells, same error. Same seconds: `hold-override resync read failed` (17:48:06 to :08Z) and `dormancy clock sweep: list_dormant_in_region failed` (17:52:29Z). [Verified: Loki]
- Pool state: per-minute minimum idle connections 14 to 20 between 17:32Z and 17:50Z, **0 at 17:51Z**, back to 17 at 17:52Z. The 30-minute samples show 0 also at 15:32Z. The pool is size 20 (live gauge). [Verified: prom]
- Per-pod counters since 12:10Z: buy 264, sell 130 persist-failed (namespace `trenchers`, pod `st-botd-75757f64fd-qt6hj`). So roughly 394 paper persist failures in 6 hours on this pod, all of the same class unless proven otherwise. 24-hour live-only count: 0. 7-day live-only count: [Unknown] (Loki timed out for a 7-day regex scan).

### 6.3 What state is left (paper)

For a paper bot the simulated fill happened in RAM. `record_buy` did its first statement and failed, or never got a connection:

- `PoolTimedOut` on the first statement (`bot_trades` insert): nothing durable. RAM: `open_positions.insert(...)` is executed by the failure arm (B:15960-16010); the wallet reservation stays committed-pending, "conservative under-report" (comment B:15965-15985). Paper ledger is RAM; DB has no trade, no position.
- Failure after the trade insert but before the position upsert: a trade row with no position; a replay finds the row, sees no position and returns `Err` again (B:25262-25270), which keeps the RAM-only position.
- Consequence at the next restart or dormancy wake: the paper position is **not** rehydrated (`list_by_bot`, B:25111), the trade log and the RAM state diverge, and `free_balance_query` (which sums trade pnl and fees) is computed from incomplete rows. That is the mechanism behind the 10-24 incident class (dormancy sweep waking bots whose balance changed) in the botdf4 memory. Effects on paper points/arena standings: [Hypothesis] (not traced here).

### 6.4 What state is left (live, same code path)

| Stage of failure | Chain | DB | RAM | Ledger |
|---|---|---|---|---|
| Buy landed, first insert fails (pool) | tokens held | no row | position inserted (B:15960-16010) | committed-pending, never confirmed; `free` stays reduced until restart (botd-scaling §6) |
| Buy landed, insert ok, upsert fails | tokens held | trade row, no position | RAM position | same |
| Buy landed, position ok, fee INSERT fails | tokens held | trade + position, **no fee row** (fee recovery worker repairs amounts on saved rows only, `buy_fee_recovery.rs`) | position | confirmed? returns Err so not confirmed |
| Sell landed, insert fails | tokens gone | position row still present | partial ladder: RAM advanced; full exit: RAM position kept, claim kept | no credit |

### 6.5 How it is reconciled today

There is **no automated reconciler** for landed-unpersisted trades [Verified by search at this SHA: no table of buy intents (`grep intent migrations` empty), no scan of `bot_tx_attempts` against `bot_trades`, no adoption of on-chain token balances without a row].

What partially covers it:

- `tx_cost_resolver` (`st-botd/src/tx_cost_resolver.rs`) settles the **SOL cost** of an attempt from its `bot_tx_attempts` row; it does not recreate the trade or position.
- Sell side: the on-chain balance is the sizing truth (`sell_all`/`sell_balance_pct`), so a later exit of an unrecorded token still works if the bot ever holds it in RAM; after a restart it does not know about it.
- `phantom reconcile` removes zero-token positions after a grace period; it never adds.
- st-api `bot_reconciliation` is a read-only "where did my SOL go" report.
- Operator procedure: hand reconstruction from logs (`signature=` is on the error line) and chain.

### 6.6 Other ambiguous cases

| Case | Handling | Residual risk |
|---|---|---|
| Submitted, never confirmed within 30 s (buy) | requery; `NotFound` → "may still land" → commit reservation, zero-basis position, rebuy blocked | position row has 0 tokens until a sell reads chain; token amounts unknown to the ledger |
| Blockhash expired, requery hides a landed tx (429 or HTTP error) | re-sign, new signature | **double buy** (PA-09-03) |
| All rails fail after bytes sent (transport timeout) | classed pre-submit if the error variant is Rpc/ExternalApi | refund of a buy that lands; botd-scaling S2, [Unknown] frequency |
| SIGTERM during an in-flight buy | drain waits 30 s total; first confirm window not abortable | landed after abort: no trade/position/fee row |
| Sell confirmed, persist fails | claim kept 600 s, stale takeover then re-sell sized off chain (likely 0) | benign if wallet empty; an ineffective retry loop otherwise |
| Manual swap landed, `trades` insert fails | WARN only (T:1219) | no alert, no row, position fold continues (T:1316-1420 independent of `trade_row_saved`) |
| Manual swap landed, response lost | `swap:idem` replay returns the stored outcome | works only when the client sent a key |

### 6.7 Crash at every stage (live buy), re-stated for `d0dc05d9a`

| Process dies right after | Durable state | On chain | Recovery today |
|---|---|---|---|
| Signal received | none | nothing | next frame |
| Reserve | exit floor | nothing | RAM lost, regrounded from chain at spawn |
| Admission | Redis slot 45 s | nothing | blocks that (bot, mint) for up to 45 s |
| Sign | maybe `bot_tx_attempts` (spawned) | nothing yet | none needed |
| Submit | maybe attempt row | **tx may land** | none: no trade, no position, no fee row; tokens untracked after restart (PA-09-05) |
| Confirm (landed) | attempt row | landed | same as above |
| After `bot_trades` insert | trade row | landed | replay returns Duplicate or Err; position rebuilt only via the RAM-only arm |
| After position upsert | trade + position | landed | fee row missing; fee recovery worker repairs amounts on saved rows only |
| After fee insert | complete | landed | none needed |

Sell differences: the durable claim exists before submit, so a restart sees the claim and (after 600 s) may re-sell sized off the chain balance; the same-signature recovery loop is lost with the process, so the first window plus 120 s of proof is not resumed.

## 7. Ledgers and transaction boundaries

### 7.1 The three ledgers and who writes them

| Ledger | Store | Writer | Transaction boundary | Evidence |
|---|---|---|---|---|
| Wallet ledger (spendable SOL) | **RAM** (`in_memory`); the Redis backend exists (`RedisWalletLedger`, wallet_ledger.rs) but is not enabled; per-bot-wallet and paper ledgers are always RAM | bot task: reserve → commit → confirm | none; tokens are inert, `Drop` only warns, reaper is alert-only | boot log 12:10Z; botd-scaling 02 §0, not re-traced; wallet_ledger_bootguard.rs |
| Position ledger | PG `bot_positions` (+ RAM `open_positions` per task) | `record_buy` upsert, `record_sell` upsert/delete-instance, `record_unconfirmed_position`, `write_off` (botd and st-api) | **none** for buy/sell (separate auto-commits); only `write_off` is a PG transaction (R:4586) | B:25192-25365, B:25377+, R:4586 |
| Trade ledger | PG `bot_trades` | `try_insert` (unique `(bot_id, mint, side, slot)`) | single statement | R:6708 |
| Fee ledger | PG `fee_ledger` | live legs only (`!rec.paper && fee > 0`) | pending-with-evidence is a transaction with `SELECT ... FOR UPDATE`; realised is a plain INSERT, no unique key | B:25318-25350, repo_fee_ledger.rs:94-215 |
| Attempt/cost ledger | PG `bot_tx_attempts` | spawned INSERT at `Signed`; `tx_cost_resolver` settles | single statement, not awaited | B:24129, R:6454 |
| Sell intent | PG `bot_sell_claims` | claim before sell; delete on provable not-landed | single statement | R:7797, B:20252 |
| Paper balance | **derived**: allocated + Σ(pnl − fees) over `bot_trades` − Σ cost over `bot_positions` − Σ cost over `bot_tx_attempts`, re-read every resync tick | st-api writes `allocated_lamports`; botd re-grounds RAM | – | botd-scaling 03c §A (`free_balance_query!`, R:~2398), not re-read |
| Manual (user) trades | PG `trades`, `user_positions`, `fee_ledger`, `trade_audit`, execution ledger | `TradeService::record_trade` | audit best-effort, then trade insert, then fee insert, then position fold: four independent statements | T:926-1423 |

### 7.2 Where "ledger = chain" is established

- The wallet ledger is re-grounded from the chain balance at spawn and by the 60 s resync (and re-grounded on bot-wallet withdraw, TRE-8173, commits `2955070f0`, `5abc0dacb`, `2ee50af6e`, `2c494669a` in the log between `e761296ac` and `d0dc05d9a`). Committed-pending reservations are **not** cleared by resync (only `confirm` clears them), so every persist-failed or ambiguous buy lowers `free` by `outflow` until restart. Conservative: it under-buys. [Per botd-scaling §6; re-check that TRE-8173 changed this: [Unknown]]
- The position ledger is grounded by the sell path reading the **exact on-chain token balance** at sell time (`sell_all`/`sell_balance_pct`), not by the DB row. Hence an overstated DB position is self-correcting at sell time; an *understated* one (no row) is invisible.
- The paper ledger is grounded in the DB trade log, so persist loss inflates paper balance after the next resync (the failed buy's cost vanishes from the derived balance). [Inferred from the formula; effect on points/arena not traced]

### 7.3 Transaction-boundary defects (consolidated)

| Boundary | Defect | Severity basis |
|---|---|---|
| `record_buy` 3 statements | crash/pool failure between them leaves trade-without-position (never repaired) or position-without-fee | live money accounting |
| `record_sell` 3 statements | same, plus stale claim for 600 s | live |
| Pre-sign attempt row spawned | a crash right after submit leaves no cost record and no intent | live |
| `fee_ledger` no unique key | a re-run writes twice; a crash writes zero | revenue accounting |
| Manual: four statements | trade row can fail alone (no alert) | user portfolio / revenue |
| Two writers of `bot_positions` | botd and st-api `write_off` | stale-copy deletes (instance-scoped delete mitigates) |

## 8. Restart and in-memory state

### 8.1 What rehydrates from Postgres at task start

`run_bot_task` start: open positions via `load_open_positions_for_rehydrate` (`positions.list_by_bot` + ladder catch-up from the trade log; B:10748, B:25111-25125); rebuy guard from `trades.distinct_bought_mints` (B:25149, fail-open on error); config and bot row (fresh PK read under the lifecycle lock); sell claims are durable; the wallet ledger is re-grounded from chain; dormancy/funding status from the bot row. Reconcile (10 s) re-creates tasks for DB-active bots (B:3305, B:492).

### 8.2 What is lost on restart

| State | Effect |
|---|---|
| In-flight signature of a buy/sell | trade may land with no row; sells recoverable only if claim row exists, buys not at all |
| Positions of persist-failed trades | untracked (PA-09-04) |
| Committed-pending reservations | cleared; `free` re-read from chain (good) |
| `HandledManualBuys`, per-task dedup, `last_applied_seq`, rebuy guard if buy unpersisted | repeated commands within 30 s checked "as before"; unpersisted buys can be re-bought |
| Last-price board, data-quality verdicts, exit-only snapshot | empty until refilled; exit-only snapshot "not loaded yet" **blocks** time exits (10-29: ~1,000 `time-exit fired reason=dead_token` lines re-firing while the snapshot was absent; no sells executed) |
| Pending event queue | events not yet published are abandoned after `SHUTDOWN_DRAIN_TIMEOUT` 5 s (events.rs:190) |
| Redis admission slot | survives (TTL 45 s), so a restart inside 45 s blocks that bot's re-buy of that mint |
| Pub/sub frames during the gap | lost; the board is cleared on reconnect |

### 8.3 Drain on SIGTERM

`drain_bot_engine` (`st-botd/src/lib.rs:621-637`): `shutdown_initiated()`, trading gate paused, funding watcher stopped (5 s), `BotEngineHandle::shutdown(30 s)` (B:8067): set `shutting_down`, mark every task stopping **before** sending `Stop` (so queued buys are refused at the gate), then wait up to 30 s; on timeout, abort ("signatures may still land"). Total 35 s inside `terminationGracePeriodSeconds: 40`. The first confirm window is 30 s and has no shutdown check inside it (E:6674-6770; the shutdown gate sits only before a **resign**, E:7036-7048, E:7127-7140), then comes fill-read and persist, so a buy submitted in the last seconds before SIGTERM can outlive the budget and be aborted after landing. Mechanism [Verified]; timing probability [Unknown]; deploy count 22 pods in 7 days gives roughly 21 exposures per week.

### 8.4 The 2026-10-29 crash loop (see §14)

Rehydrating 567 bots with a 7 to 8 s per-bot free-balance query outran a 5-minute startup probe; kubelet killed the pod (exit 137) twice; 0 ready replicas 11:56 to 12:12Z, i.e. **no bot executed for about 16 minutes**, including exits for open positions. Commands queued in `botcmd` were applied up to 199 s late (§3).

## 9. Funding, dormancy and fee gates

Mechanics per botd-scaling 03c (re-checked only for the constants and metrics shown):

- **Funding-gated tasks**: a bot task exists only when funded; `funding_watcher.rs` polls balances every 10 s and flips Draft→Funded (no CAS, S14). Metrics now: dormant live bots by reason: `unfunded` 62, `below_exit_floor` 6, `pnl_limit` 1, `off_hours` 0 (prom 18:00Z).
- **Exit floor** (durable "exit-gas floor"): a buy reservation requires leaving enough SOL to sell open positions; `reserve_buy_owned` fails closed if the floor cannot be written (B:14557; wallet_ledger.rs:258-276).
- **Buy-side insufficient breaker**: `InsufficientBalanceLatch` trips on a buy `InsufficientBalance`, short-circuits buys, half-opens after `INSUFFICIENT_BALANCE_RETRY_AFTER` = 60 s, cleared by a confirmed sell or a Funded event (B:1206-1250, B:16174).
- **Sell-side**: latches exist for `Unroutable`/`BelowExitFloor` (15 min) and route-refused (60 s) (B:1373-1440), but `insufficient_balance.trip()` is called only on the buy path (B:16174; `grep` shows no sell-side call). **Observed**: a live bot at `consecutive_fails=330`, `insufficient balance: need 1, have 0`, logging ERROR every 0.5 to 2 s at 18:02Z; the error level escalates by count (B:19921). Whether a sell-side latch catches this error class before the loop is [Inferred: no]. Impact is mostly log/DB noise (each attempt takes the sell claim and releases it: an INSERT plus a DELETE per try, `release_sell_claim` B:20252) and an unexited position. The wallet has 0 SOL for fees; the position cannot be exited by the bot (memory `paired-route-leftover-archive-stuck`: "withdraw all" can drain a bot to 0 SOL with open positions; GrokD1-class cases).
- **Aggregate**: 7-day sell failures by reason: `insufficient_balance` 1,492.6, `tx_reverted` 81.1, `jupiter` 19.1. Buy: `not_fillable` 297.3, `jupiter` 25.1, `tx_unconfirmed` 14.0, `external_api` 4.0, `tx_reverted` 2.0 (prom, live only, `increase` 7 d). Live fills: 2,524 buys and 4,483 sells in 7 days. The buy failure rate (~14%) is dominated by `not_fillable` (venue policy refusals, 11.8%).
- **Platform fee gate**: `botd_fee_gate_total` exists; reading it was refused. The platform fee is charged in the swap transaction itself (fee account per trade, B fee_account_for_trade); the `fee_ledger` row is the bookkeeping twin.

## 10. RPC and provider outage during execution

| Dependency | Failure | Behaviour | Evidence |
|---|---|---|---|
| Privy `signMessage` | 4xx/5xx/timeout at the first sign | bare error, classed did-not-land, reservation released, sell claim released | privy.rs:296-305 (10 s), B:16960-16990 |
| Privy at re-sign | failure | wrapped "may still land": keep position/claim | E:4423-4428 |
| Landing rails | all reject at preflight with expired hash | one send-side retry; else error | E:6602, `lander/expiry_retry.rs` |
| Landing rails | transport timeout after bytes sent | may be classed did-not-land | botd-scaling S2, unchanged classifier |
| RPC `getSignatureStatuses` | 429/HTTP error | `NotFound`, treated as "not landed" in the expiry branch | SC:2550-2610 |
| Postgres pool | acquire timeout | `with_pool_retry` 3 attempts (0/50/100 ms + jitter) then error to the persist arm | retry.rs:22-50 |
| Redis (admission) | error | fail closed: no buy | coordinator.rs:960-985 |
| Redis (pub/sub for signals) | disconnect | reconnect with backoff; board cleared | B:8664-8690 |
| Redis (botcmd) | read failure | reconnect loop; `XAUTOCLAIM` on return | C:892-950 |
| Helius credits exhausted | alert `HeliusCreditsProjectedExhaustion` firing (README) | reads fail → rate-limited errors → pre-submit class | [Unknown] effect on bots; `RpcCreditBurnRateCeiling` also firing |
| Tempo/otel export | down | log noise only (memory) | – |

The asymmetry is that **read** failures around the confirm step are indistinguishable from "not found", while **write** failures before submit are well classified. The fix direction is in the botd-scaling roadmap (P1: proven absence before re-sign; per-rail outcome class).

## 11. The manual lane (st-api path)

Two routes put money in motion without botd: `POST /trade/swap` (server-signed, in-process executor) and `/trade/swap/prepare` + `/complete` (client-signed). Both are in `st-api/src/routes/trades.rs` (`execute_swap` :1102, `prepare_swap` :2947, `complete_swap` :3466). Flow of `execute_swap`: idempotency claim (§5.4) → `run_swap_pipeline` / `execute_sell_init_swap` → `TradeService::record_trade` (quote, fee shard pick, executor with the same confirm/resign logic, then audit row, execution-ledger spawn, `trades` insert, fee insert, position fold) → `record_swap_idempotency` of the outcome (a failure is stored too, so a retry with the same key replays the failure instead of re-running).

Properties [Verified]: the kill-switch (`trading_gate`) is checked first and also gates `prepare`; manual swaps are rate-limited to 5 per minute per user (route doc); `ST_TRADE_SUBMIT_BOUNDARY` is off by default (answers at submit, runs the pipeline in a spawned task so a client disconnect does not cancel a swap) [default per the handler comment, live value [Unknown]]; manual swaps carry no wallet ledger reservation (`None` passed, T:1046) so the executor's `getBalance` check is the only funds check; manual trades have **no** exit-floor or per-mint admission.

Gap: a manual trade persist failure logs WARN `trade recorded on-chain but DB insert failed — reconciliation needed` (T:1219-1229) and a fee failure `manual platform fee collected on-chain but fee_ledger insert failed` (T:1306). Neither matches `PersistTradeFailed`, and there is no counter. The position fold proceeds independently, so the user's portfolio may show the position while `trades` lacks the row (PA-09-08).

## 12. Paper versus live separation

- Same task loop, same decisions, same persist arm, same pool, same event lanes. The divergence is the executor chosen at spawn: `PaperBotTradeExecutor` (synthetic result, signature `paper-buy:<hex>` / `paper-sell:<hex>`) versus the live signer path (botd-scaling 03c §A, B:6578 (`PaperBotTradeExecutor::new` at spawn); log signatures confirm).
- Separation is by flag (`ctx.paper_mode`, `bots.paper_mode`): metrics `record_bot_trade*` take a mode and the dashboards chart live only; fee ledger rows are skipped for paper (`!rec.paper`, B:25318); the wallet ledger is a RAM paper ledger seeded from the DB-derived balance.
- Not separated: the connection pool, the CPU (paper is ~98% of tasks: 567 of 577), the dormancy sweep, the event lanes, the alert rules (`PersistTradeFailed`, `bot_trade_persist_failed_total`), and the log message text.
- Safety property to preserve: a paper executor must never be selected for a live bot. Selection is at spawn from the bot row (`bot.paper_mode`); a flip of the flag on a running bot is handled by restart (Restart pair). Not exercised here.

## 13. Single-replica constraint and fences

Why one replica: the engine has no ownership. [Per botd-scaling 03, re-confirmed on the points below]

- Reconcile desires every runnable bot in the region and `spawn_bot` checks only local maps, so a second replica runs every bot within 10 s (B:3305).
- Per-process RAM: wallet ledger, rebuy guard, dedup, `HandledManualBuys`, `last_applied_seq`, last-price board. Two copies spend one wallet twice.
- One status key `botd:status:{region}`, last-writer-wins.
- Consumer name `{region}-{pid}` is identical on every pod (C:903) and `XAUTOCLAIM` min-idle is 0 (C:93), so replicas steal each other's pending entries.
- Archive fence acknowledged by a replica that does not run the bot (M9).

What actually enforces it: `replicas: 1` and `strategy: Recreate` in the manifest (k8s/frankfurt/apps/st-botd.yaml:15-17). Code guards: `assert_wallet_ledger_safe` keys off `REPLICA_COUNT`, which prod does not set (boot log "REPLICA_COUNT is unset; DEFAULTING to 1", 12:10Z); the heartbeat `list_alive` cross-check warns only (`st-botd/src/lib.rs:258-275`).

What the Lua scripts and fences do and do not fence:

| Mechanism | Fences | Does not fence |
|---|---|---|
| `ADMIT_LUA` `coord:adm:{mint}` (Redis, 45 s) | the same (bot, mint) admitted twice within 45 s, across processes | a different bot; anything after 45 s; two engines' RAM ledgers |
| `CLAIM_LUA` / `FORCE_ADMIT_LUA` | duplicate "Buy anyway" click delivery | – |
| `bot_sell_claims` PK | same sell epoch twice | a new epoch (new opened_at) from another engine |
| `last_applied_seq` | out-of-order stop/spawn in one process | restart; second process |
| per-bot lifecycle lock | concurrent spawn/stop in one process | cross-process |
| `uniq_bot_trades_mint_slot_bot_side` | same trigger slot twice | manual buys (slot NULL), different slots |
| Redis facts append token | duplicate fact on batch retry | – |

No Postgres lease, epoch or fencing token exists. `grep` for `owner_epoch`/`lease` in `crates/st-botd` and `crates/st-sniper/src` finds none relevant to bot ownership. Verdict unchanged from botd-scaling: not safe at 2 replicas; the Option E roadmap (leases, buy intent, placement) is the route.

## 14. Startup-probe crash loop (10-29) and the manifest/image skew

Chain [Verified: memory, code]: `main.rs` used to bind the OPS server after `build_bot_engine` (rehydrate 567 bots); slow per-bot balance query (7 to 8 s during the deploy); 5-minute startup probe (30 × 10 s) killed the pod; Recreate left 0 replicas; hand patch to threshold 120 at about 12:10Z; Ready at 12:12:05Z.

Code fix on main (`60d451cc0` and PR #4107/#4109): the OPS server binds first with an `EngineSlot` (Booting→Ready|Degraded) and exposes `/startupz` (200 at bind), `/livez` (200 always) and `/healthz` (readiness) (`st-botd/src/http.rs:13-17, 162-192, 236-238`; `main.rs:328-329`). The manifest on main points the startup probe at `/startupz` and liveness at `/livez` (manifest lines for probes) and a 120-failure window; `948eb4369` raised the window to 20 min.

Skew [Verified]: the running image `5a5c9f8a6` has 0 occurrences of `startupz` in `http.rs`; the live Deployment uses `/healthz` with threshold 120. Consequences: (a) a plain `kubectl apply` of the main manifest onto the running image makes the startup probe 404 → kubelet kills the pod → the same loop; (b) after the new image ships, rolling back to `5a5c9f8a6` with the new manifest does the same. The deploy workflow pins image and manifest together, so a normal forward deploy is safe; a manual apply or a rollback is not. The deploy job also waits only 300 s for st-botd (memory) until #4109 reaches main, so a slow boot fails the job though the pod recovers.

Main-vs-prod diff for this plane (`git log 5a5c9f8a6..d0dc05d9a` on botd/sniper/engine/signing): only `60d451cc0` (OPS probe split) [Verified].

## 15. Outputs to users: `bots:events` and `bots:facts`

- Producer: `events.rs` (4,434 lines). Every user-scoped event is published to `bots:events:{user_id}` (per-user channel, `BOTS_PER_USER_CHANNELS=1`) and, when critical, to `bots:events:critical`; the aggregate `bots:events` is published only while Redis reports a subscriber (`BOTS_AGGREGATE_PUBLISH=when_subscribed`, re-asked every 5 s). `BOTS_USER_SEQ=1` numbers facts per user via a Lua script so the WebSocket tier can detect gaps. Manifest lines 117-160.
- Lanes: bulk 4,096 (lossy), critical 4,096 (counted, retried); shutdown drain 5 s (events.rs:155-196).
- Delivery semantics: Redis **pub/sub**, no replay. st-api derives bell rows, points and PostHog events from `bots:events:critical`, leader-gated. A fact published while st-api is restarting is lost (TRE-478 in the docs).
- The durable alternative, `bots:facts` (stream, token-deduped, MAXLEN ~ 20,000), is **commented out** in both st-botd.yaml and st-api.yaml (`k8s/frankfurt/apps/st-botd.yaml:195-212`, `st-api.yaml:126-140`). So in prod the "no lost fill" guarantee for user-visible side effects is best-effort pub/sub. [Verified from manifest; live env not read]
- Reconciliation telemetry exists: `bot_trade_rows_total` vs `bot_trade_facts_published_total` vs `bot_trade_facts_received_total` and recording rules `namespace_fact:*:ratio30m`. 7-day maxima of the 30-minute unpublished ratio: opened 0.64, closed 0.22, tier_filled 0.19 (low-volume windows inflate ratios; not a loss count; the alert's own guards were not reviewed).
- Persist failures emit no `BotTradeOpened`/`Closed`, so a failed persist also means no bell row/points for that fill (TRE-6063 reconciliation is designed to expose exactly this).

## 16. Correctness invariants of the pipeline

| # | Invariant | Enforced? | Where | What breaks it |
|---|---|---|---|---|
| I1 | **No double execution of one intent** (one click or one signal yields at most one landed swap) | Partly | admission Lua (45 s), rebuy guard (RAM), sell claim (PG), unique index on slot, `swap:idem` (manual, optional key), HandledManualBuys (RAM) | buy re-sign when the status read fails (PA-09-03); idem key omitted or Redis down; admission TTL < worst-case buy; restart clears RAM guards; second replica |
| I2 | **No lost fill** (every landed trade has a trade row, a position effect and a fee row) | **No** | `bot_tx_attempts` records the signature best-effort; persist arm logs and alerts | persist failure (PA-09-04); drain abort; crash after submit; no buy intent; manual trade insert failure unalerted |
| I3 | **Ledger = chain** (wallet ledger and position ledger equal on-chain truth) | Eventually, for wallets | resync 60 s regrounds wallet from chain; sells size off chain | committed-pending reservations until restart; RAM-only positions; paper balance derived from DB log |
| I4 | **At most one owner per bot** | Manifest only | `replicas:1`, Recreate | scale-up, rolling update with surge, Recreate overlap (40 s grace vs engine start) |
| I5 | **Stale signals do not drive entries** | Weak | board continuity for manual; broadcast bound; 2 s re-eval for exits | queued old frames processed after a long swap; landing delay p95 ~31 s |
| I6 | **Commands apply at most once, in order per bot** | Partly | seq fence (RAM), 30 s age gate for manual, ACK on Ok/Err, DB reconcile for convergence | restart clears fence; publisher clock skew; ACK before trade completes; lag 199 s on spawn/stop |
| I7 | **Funds are reserved before spend and released only when provably not landed** | Partly | `reserve_buy_owned`, classifier B:16920 | classifier treats RPC/ExternalApi as pre-submit; exhausted-resign has no "may still land" |
| I8 | **Exit possible while position open** (gas floor) | Partly | durable exit floor, dormancy `below_exit_floor` | withdraw-all to 0 SOL with open positions; leftover Q tokens (TRE-8473); 330-fail loop |
| I9 | **Paper never touches chain or live ledger** | Yes by construction | executor choice at spawn; fee skip | persistence and pool are shared; alert wording confuses operators |
| I10 | **User-visible facts are delivered exactly once** | **No** | per-user seq numbering; token dedupe on append | stream off; pub/sub drops; unpublished ratio up to 0.64 in a 30 min window |
| I11 | **Deploy does not strand an in-flight trade** | No | gate paused; stop flag before `Stop`; sell recovery aborts promptly | first confirm window not abortable (30 s) vs 35 s budget; probe/manifest skew |
| I12 | **Persist is atomic per fill** | **No** | – | three auto-commits (PA-09-04) |

## 17. Measurements gathered (7 days unless stated)

Full numbers and caveats in `evidence/09-execution/prom-7d-2026-10-22_to_29.txt`.

| Metric | Value | Window | Note |
|---|---|---|---|
| Signals accepted and fanned out | 69.3 M (~115/s mean; 63 to 175/s in 12 h steps) | 7 d | pump.fun only |
| Signals dropped (engine cannot run venue) | meteora_dbc 28.1 M, damm_v2 14.1 M, raydium_clmm 2.7 M, stonkfun 1.8 M, orca 1.6 M, others smaller | 7 d | by design (`BOT_LAUNCHPADS_ENABLED=pump.fun`) |
| Frame age | p50 31.6 ms (1 h); p99 246 ms | 24 h | indexer emit to bot task |
| Slot lag | p99 1.05 slots | 24 h | |
| Commands applied | 13,394 ok / 44 err | 7 d | open 4,157; close 2,806; spawn 3,075; stop 2,952 |
| Manual command stage p95 | consume 49 ms, handle 445 ms | 24 h | |
| Live fills | 2,524 buys, 4,483 sells | 7 d | |
| Live failures | sell insufficient 1,493; sell reverted 81; buy not_fillable 297; buy jupiter 25; buy unconfirmed 14 | 7 d | |
| Landing delay | landed slot delta p50 4.6, p95 77.5; trigger→land p95 53.6 slots | 24 h | |
| `bot_position_oversell_total` | 76 | 7 d | sells larger than tracked position; cause not traced |
| `bot_buy_late_fill_total`, `bot_buy_duplicate_total` | 0, 0 | 7 d | |
| Persist failed (paper+live) | per-pod 264 buy / 130 sell since 12:10Z; 7-day extrapolation 1,452 / 956 | – | live-only 24 h: 0 |
| botd CPU | 1.5 to 4.4 cores | 7 d | request 6, limit 8 |
| botd memory | 1.4 → 4.4 GiB | 7 d | request 4 Gi; limit 8 Gi |
| PG pool (botd) | size 20; min idle 0 at 15:32Z and 17:51Z | 12:00 to 18:00Z | |
| Pods | 22 | 7 d | |

## 18. Phase 7 rows: bots and execution

Columns: precondition and mechanism; symptom; status; detection (existing / missing); blast radius; correctness impact; recovery; mitigation (existing / proposed); safe validation.

| ID | Failure | Precondition and mechanism | Symptom | Status | Detection | Blast radius | Correctness impact | Recovery | Mitigation existing → proposed | Safe validation |
|---|---|---|---|---|---|---|---|---|---|---|
| EX-01 | Duplicate command | `XAUTOCLAIM` redelivers an un-ACKed entry; manual copy within 30 s after restart | second trade for a click | Inferred (HandledManualBuys is RAM) | `botd_control_applied_total`, no per-click dup metric | one user | possible double manual trade | manual sell | age gate 30 s; RAM dedup; Redis claim for "Buy anyway" → durable per-click claim row | staging: kill botd between read and ACK with a test bot (testing cluster) |
| EX-02 | Retry ambiguity on buy | expiry branch, status read hides a landed tx (429/HTTP/parse) → re-sign | two buys, one tracked | Confirmed in code (SC:2550-2610, E:7093-7232), frequency Unknown | none | one bot-trade | double spend of one buy size | manual sell | tests pin `rpc_failure_is_not_found` → return Unknown and block re-sign; count NotFound causes | unit/sim with mock RPC (off prod) |
| EX-03 | Stale price / delayed signal | long swap in task stalls mailbox; landing delay p95 77 slots | buy at stale price | Confirmed mechanism, impact Unknown | frame age histogram (producer side); no decision-time age | per bot | price worse than decision | none | slippage bound → decision-time max frame age and re-check before sign | replay a lagged frame in the two-engine harness |
| EX-04 | Restart with RAM state | deploy/crash; drain 35 s < confirm 30 s + fill + persist | landed trade with no row; reservations lost | Confirmed mechanism | `PersistTradeFailed` only if the persist path runs; `bot_tx_attempts` vs `bot_trades` diff (missing) | bots with in-flight trade at SIGTERM | lost fill record | manual adoption | grace 120 s, drain waits in-flight, durable buy intent | compare `bot_tx_attempts` to `bot_trades` read-only (see §Commands) |
| EX-05 | Wallet-ledger inconsistency | in-memory ledger; committed-pending never cleared; two writers of wallet | under-buys until restart; double-spend if 2 replicas | Confirmed (botd-scaling) | `wallet_ledger_resync_drift_lamports`, `bot_wallet_ledger_stale_open_total` | per bot | conservative under-spend; overspend at 2 replicas | restart / resync | resync, reaper alert → clear committed-pending on resync | read drift metrics (not queried here) |
| EX-06 | Failed swap | revert/not_fillable | failure event, claim released | Confirmed, handled | `bot_trade_failures_total` | per bot | none (refund/release correct) | automatic | classifier → keep | – |
| EX-07 | Timeout / ambiguous outcome | no confirm in 30 s | "buy_unconfirmed_may_land", zero-basis position | Confirmed, handled partially | event + log | per bot | position token amount unknown | sell reads chain | persist zero-basis row (best effort) → intent + reconciler | – |
| EX-08 | Persist-after-land failure | PG pool timeout, DB outage | `PersistTradeFailed`, RAM-only position | Confirmed (paper 17:48Z); live 0 in 24 h | Loki rule + counter (paper and live mixed) | pool-wide: every bot | missing trade/position/fee rows | manual rebuild | pool retry x3 → transactional persist, retry queue, separate paper pool, live-only alert | induce pool exhaustion in staging |
| EX-09 | Insufficient fee funds (buy) | wallet below buy+floor | buy refused; breaker 60 s | Confirmed, handled | `botd_dormant_bots{reason}` | per bot | none | fund | breaker, exit floor → keep | – |
| EX-10 | Insufficient fee funds (sell) | 0 SOL with open position | sell retry loop (330 fails), position stuck | Confirmed (live 18:02Z) | ERROR logs; `bot_trade_failures_total{sell,insufficient_balance}` | per bot + log/DB noise | position unexited | top-up or token transfer | none → sell-side latch, fee top-up from treasury (non-bot payer) | staging bot with 0 SOL |
| EX-11 | RPC/provider outage | Helius credit exhaustion, 429 storm | quote/status reads fail | Inferred (credit alerts firing) | RPC alerts | all bots | buys refused (safe); status reads → EX-02 | provider recovery | rate limiter → separate budget for confirm reads | – |
| EX-12 | Privy outage | sign 5xx/timeout | no trades; sells blocked | Inferred | `bot_signer_unhealthy_*` | all live bots | exits blocked | provider recovery | 10 s timeout, release on bare sign error → circuit breaker with alert | – |
| EX-13 | Pool starvation by paper load | 577 tasks × 3-4 statements per fill burst | `PoolTimedOut`, lagging frames | Confirmed (pool idle 0) | pool gauge, `pool timed out` logs | all bots, st-api reads too | live persist shares fate | self-heals | pool 20, retry x3 → isolate pools, batch paper persists, shed paper first | read `pg_stat_activity` via supabase MCP |
| EX-14 | Command lag after outage | crash loop backlog | spawn/stop applied 199 s late | Confirmed | `botd_control_consume_lag_seconds` (no alert) | per command | stale stop/spawn re-applied | reconcile | age gate for manual only → bound for all (or drop+reconcile) | – |
| EX-15 | Second replica | scale-up / surge | every bot runs twice | Confirmed mechanism (botd-scaling) | none (silent) | all users | double spend, double points | scale down | manifest only → lease + epoch | staging only, harness |
| EX-16 | Manual trade persist loss | `trades` insert fails | WARN only | Confirmed in code | **none** | per user | portfolio/revenue gap | manual | – → counter + alert, retry | induce failure in staging |
| EX-17 | Facts lost | st-api down at publish; stream off | missing bell row/points | Confirmed (stream off) | `bot_trade_facts_*` recording rules | per fact | UX/gamification loss | none | pub/sub + reconcile alert → enable `bots:facts` | follow flag runbook in manifest comments |
| EX-18 | Probe/manifest skew | apply main manifest on 5a5c9f8a6 | startup probe 404 → loop | Confirmed mechanism | `CriticalDeploymentZeroReplicas` | all bots | 16 min outage like 10-29 | patch probe | → ship image + manifest together, forbid manual apply | dry-run diff only |

## 19. Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-09-01 | P2 | Confirmed | `PersistTradeFailed` fires for **paper** trades (62+ lines at 17:48Z, all `paper=true`); text says "executed on-chain"; counter `bot_trade_persist_failed_total` mixes paper and live, so the critical alert cannot say whether money moved | logs-excerpts.txt; B:15960, B:19842; loki-alerts.yaml:133-146 |
| PA-09-02 | P1 | Confirmed | One 20-connection Postgres pool serves 577 bot tasks (567 paper), dormancy sweep, resyncs and the live money path; idle hit 0 at 15:32Z and 17:51Z; live persist shares the failure (`PoolTimedOut`) | prom pool gauge; logs 17:48-17:52Z; retry.rs |
| PA-09-03 | P1 | Confirmed (frequency Unknown) | Buy re-sign after blockhash expiry treats HTTP/429/parse error as `NotFound` and signs a new tx: possible double buy | SC:2550-2610; E:6909, E:7093-7232 |
| PA-09-04 | P1 | Confirmed | `record_buy`/`record_sell` are non-transactional; landed-but-unpersisted live trades are RAM-only, not rehydrated, with no reconciler | B:25192-25365; B:15960-16010; B:19842 |
| PA-09-05 | P1 | Confirmed | No durable buy intent; `bot_tx_attempts` insert is spawned and unawaited, so a crash after submit leaves no record | B:24105-24135; no intent table in migrations |
| PA-09-06 | P1 | Confirmed mechanism | Drain budget 35 s vs 30 s uninterruptible confirm window + fill read + persist; about 21 restarts per week | `st-botd/src/lib.rs:621-637`; E:4871, E:7036-7048; prom pod count |
| PA-09-07 | P1 | Confirmed | Single replica enforced only by the manifest: `REPLICA_COUNT` unset, ledger `in_memory`, heartbeat check warns | boot log 12:10Z; lib.rs:258-275 |
| PA-09-08 | P1 | Confirmed | Manual trade DB-insert failure logs WARN only; `PersistTradeFailed` regex does not match; no counter | T:1219-1229 |
| PA-09-09 | P2 | Confirmed | Decisions do not check signal age; landing delay p95 77.5 slots; queued frames processed in order after long swaps | B:8890-8895, B:11608; prom |
| PA-09-10 | P2 | Confirmed | botcmd ACKs before the trade completes; seq fence and `HandledManualBuys` are RAM; spawn/stop have no age bound (199 s lag seen) | C:20-38, 98-118, 1053-1105; prom lag |
| PA-09-11 | P2 | Confirmed | No sell-side insufficient-balance latch; a live bot at 330 consecutive failures; 1,493 such failures in 7 days | logs 18:02Z; B:16174; prom |
| PA-09-12 | P2 | Confirmed | Main manifest probes `/startupz`; running image lacks it; live Deployment hand-patched; apply or rollback re-opens the 10-29 crash loop | git show 5a5c9f8a6; kubectl; st-botd.yaml probes |
| PA-09-13 | P2 | Inferred | Admission TTL 45 s is shorter than a buy's worst case (~2 min of resign windows); relies on RAM rebuy guard | coordinator.rs:214; E:6909 |
| PA-09-14 | P2 | Confirmed | `bots:facts` stream is off in prod; user side effects ride pub/sub only | st-botd.yaml:195-212; st-api.yaml:126-140 |
| PA-09-15 | P2 | Confirmed (botd-scaling S2, unchanged classifier) | Exhausted buy resign and rail transport timeouts are classed did-not-land and refunded though the tx may land | B:16920-16990; E:4407-4411 |
| PA-09-16 | P3 | Confirmed | Metric/label asymmetry: most `bot_*` metrics live-only, persist-failed counter not; 7-day `increase` undercounts first-appearance series | prom |
| PA-09-17 | P2 | Hypothesis | A paper persist failure inflates the DB-derived paper balance after the next resync and suppresses points; may drive dormancy wakes (10-24 class) | botd-scaling 03c formula; not traced |

## 20. What changed since the botd-scaling audit, and the order to fix

Changes between `e761296ac` (2026-10-25) and `d0dc05d9a` (2026-10-29) in this plane [Verified by `git log e761296ac..d0dc05d9a` on the botd, sniper, engine, signing and repo paths]:

| Change | Effect on this audit |
|---|---|
| `60d451cc0`, `948eb4369`: OPS server binds before the engine; probes split; startup window 20 min | fixes the crash-loop mechanism in code; creates the manifest/image skew (PA-09-12) |
| TRE-8173 (`2955070f0`, `5abc0dacb`, `2ee50af6e`, `2c494669a`): live ledger resync every 60 s, re-ground on bot-wallet withdraw, supervised ticker tasks | narrows ledger drift; whether committed-pending is now cleared is [Unknown] |
| TRE-8184/8185/8186/8187 (`f54864beb`, `f7241d987`, `7840a6c68`, `5007a2917`, `25aed09fa`): persist `landed_slot`, `trigger_slot`, `submitted_at`; north-star slot-delta histogram; frame-age and slot-lag histograms | gives the landing-delay and frame-age numbers used in §2 and §17 |
| TRE-8131 pure-move refactors of exit rules and gates | no behaviour change claimed; not reviewed |
| `5f3420d8f` botd back on an 8-core botdf8 at 6/8 vCPU | explains CPU request 6; current CPU 4.4 of 6 |
| Not changed: `signature_status_searched`, buy resign loop, `record_buy`/`record_sell` shape, no buy-intent table, drain 30 s, `fee_ledger` no unique key, REPLICA_COUNT unset | all botd-scaling money defects S1, S2, S3, S4/S5, S6 remain open at this SHA |

Order of fix by risk reduction per effort (a recommendation, not a change; nothing was changed):

1. Make the alert truthful: split paper from live in the counter and the rule, add a counter and an alert for the manual-trade insert failure (PA-09-01, PA-09-08). Cheap, no money-path code.
2. Protect the live path from paper load: separate pool (or a semaphore) for paper persists and sweeps; batch paper persists; alert on pool idle = 0 for botd (PA-09-02).
3. Return `Unknown` from `signature_status_searched` on read failures and refuse to re-sign on `Unknown` (PA-09-03); add a counter by cause first so the frequency is known.
4. One transaction per fill for `record_buy`/`record_sell` including the fee row, with a unique key on `fee_ledger(trade_id, kind)` (PA-09-04); awaited `bot_tx_attempts` insert before submit and a periodic reconciler that lists attempts without trades (PA-09-05).
5. Drain: grace 120 s and wait for in-flight trades; stop at the first confirm window (PA-09-06).
6. Ship probe fix + manifest + image together; stop hand patches (PA-09-12).
7. Sell-side insufficient latch and a non-bot fee payer for stranded wallets (PA-09-11).
8. Enable `bots:facts` per its manifest runbook (PA-09-14).
9. Ownership lease and epoch before any second replica (PA-09-07), per `architect/botd-scaling/06-recommended-architecture.md` Option E.

## Measurements not available (and the safe way to collect each)

| Item | Why missing | Safe way |
|---|---|---|
| Redis `XLEN`/`XINFO GROUPS` on `botcmd:us-east`, `signals:frames`, `bots:facts` | `kubectl exec` into redis refused by the session classifier | ops operator runs `redis-cli XINFO STREAM <k>` per CONVENTIONS §1; or Redis exporter metrics |
| `bot_events_publish_total`, `botd_events_dropped_total`, `botd_events_lagged_total`, `botd_fee_gate_total`, `wallet_ledger_resync_drift_lamports` | prom reads refused late in the session | `prom_query` with `sum by (channel,outcome)(increase(...[7d]))` |
| Live-only persist-failed count for 7 days | Loki regex over 7 days timed out | query per 6-hour window, or `sum(count_over_time(...[1h]))` via range queries with a `!~ "paper-"` filter |
| Landed-but-unpersisted live trades (true count) | no reconciler exists | read-only join in `platform_production`: `bot_tx_attempts` rows (signature) with no `bot_trades.signature` match, by day, aggregates only |
| NotFound causes (HTTP vs genuine) for S1 | no metric | add counter; meanwhile count `signature_status_searched: ... treating as NotFound` warn lines in Loki |
| Rail error class on all-rails-failed | no metric | same |
| Whether the main/prod diff beyond botd matters (st-api routes) | only botd-related crates diffed | `git log 5a5c9f8a6..d0dc05d9a -- crates/st-api/src/routes/trades.rs` |
| Pool wait distribution | no wait-time histogram, only gauge | add `sqlx` acquire-time histogram |
| 10-24 paper rewrite writer | unresolved in botdf4 memory | out of scope |

## Unresolved questions

1. How many live trades in the last 30 days landed without a `bot_trades` row? (needs the read-only join above)
2. Is `ST_TRADE_SUBMIT_BOUNDARY`/`ST_CLIENT_SIGNING` on in prod? (st-api env not read)
3. Does the 10-29 manifest edit that raised the probe window (`948eb4369`) reach the live Deployment on the next deploy, and is `failureThreshold` 120 retained?
4. Does TRE-8173 (live resync every 60 s, `2955070f0`) clear committed-pending reservations, retiring S7?
5. Which pods publish `swap:idem` without a key, and does the FE always send one?
6. What does Helius credit exhaustion do to the confirm-read path specifically?
7. Is the paper persist failure feeding the dormancy/points anomalies seen on 10-24? (needs a trace)

## Reproducible commands and queries (read-only)

- Persist failures, live only, last 24 h (expect 0 lines): `logs_query {namespace="trenchers",app="st-botd"} |~ "executed on-chain but persistence failed" !~ "paper-(buy|sell):"`, `sinceMinutes=1440`.
- Persist failures including paper, last 4 h (expect clusters of lines, same slot): drop the `!~` filter.
- Pool: `prom_query_range min(st_db_pool_connections{namespace="trenchers",pod=~"st-botd-.*",state="idle"})`, 60 s step; expect 14 to 20 with dips to 0.
- Probe skew: `git -C st-wt-audit-main show 5a5c9f8a6:crates/st-botd/src/http.rs | grep -c startupz` (expect 0) and `kubectl --context franktrench-production-admin -n trenchers get deploy st-botd -o jsonpath='{.spec.template.spec.containers[0].startupProbe}'`.
- Sell loop on empty wallet: `logs_query {namespace="trenchers",app="st-botd"} |~ "insufficient balance" |~ "sell executor error"`, 2 h; expect rising `consecutive_fails` for one or two bots.
- Failures by reason: `sum by (side, reason)(increase(bot_trade_failures_total{namespace="trenchers"}[7d]))`.
- Persist-failed per pod: `bot_trade_persist_failed_total{namespace="trenchers"}` (instant, read per pod, not `increase`).
- Pod churn: `count(count by (pod)(last_over_time(botd_running_bots{namespace="trenchers"}[7d])))`.
- Orphan candidates (to run by the owner of `db_query`; aggregates only): `SELECT date_trunc('day', a.created_at), count(*) FROM bot_tx_attempts a LEFT JOIN bot_trades t ON t.signature = a.signature WHERE t.signature IS NULL GROUP BY 1 ORDER BY 1 DESC LIMIT 14` (expect small numbers = failed/never-landed attempts plus orphans; needs a landed-on-chain filter to be conclusive). Not run in this stream.
