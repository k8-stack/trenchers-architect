# Multi-Chain Data Platform — Final Architecture (architecture of record)

**Date:** 2026-09-11 · **Status:** ARCHITECTURE OF RECORD. Supersedes
`multi-chain-data-platform-architecture.md` (rev 1, 2026-09-10) for every
decision it contradicts; reconciles it against
`multi-chain-data-platform-independent-review.md` (2026-09-10).
**Code pinned:** `solana-terminal` `origin/main` @ `ad3eb1213` (2026-09-11 00:06 IST) and
`origin/robinhood` @ `1a208a8f5` (2026-09-10 22:57 IST). Rev 1 read `7c567a451`, which
is **1,138 commits behind** `origin/main`; the independent review read `35c5c31f0`
(main) and `ffea58fe2` (robinhood, 68 commits behind its origin). Every code claim
below was re-read on the pinned SHAs for this document.
**Production measured:** `franktrench-production`, 2026-09-11 (Prometheus, Loki,
`clickhouse-0`, Supabase), unless a row says otherwise.

**Evidence tags.** `CODE` read at the pinned SHA · `PROD` measured for this document ·
`EXT` external source, fetched and quoted for this document (§35) · `REVIEW` taken from
the independent review and not re-verified here · `DECISION` this document decides it ·
`INFERRED` follows from the above · `UNKNOWN` looked for, not found.

**How to read this document.** §1 is the answer. §4–§6 are the audit trail: every
disputed claim, what the code and production say, and who was right. §7 onward is
the design, written to be implemented. §28–§34 are the plan, the gates and the
roadmap. §32.1 answers the acceptance questions the brief requires.

---

## 1. Executive Summary

### 1.1 What was wrong, in one paragraph

Rev 1 got the **shape** right — durable facts and lossy state on different
transports, a chain adapter per VM, one home region per chain, edges that relay
derived frames — and got the **foundation** wrong. It proposed making the output of
the current Solana registry durable, but that output is not a correct fact stream:
the apply path has no deduplication and no fork handling (CODE), so a log placed
after it would record re-delivered and forked trades permanently. It also assumed a
bot buy was protected by a Postgres claim; it is not (CODE), and a process death
between submit and persist can double-buy **today, with no log involved**. The
independent review found both, and most of its findings survive verification. Some
do not: its EVM findings were already stale when written (a daemon with
`eth_getLogs`-as-truth merged the same day), its ClickHouse loss figure is ~100×
too high, and three of its prescriptions (UNDO handled by every consumer, a durable
bot-events topic, cursor replay for bots) are more machinery than the problem needs.

### 1.2 The final architecture, in one paragraph

A **chain adapter** per VM family decodes provider data into a canonical
`ChainEvent` whose identity is chain-native and, on Solana, **slot-independent**
(Solana: signature + instruction path; EVM: tx hash + log index, with reorgs carried
by explicit undo ranges), tags
every event with its commitment, and publishes **per-height status markers**
(`CONFIRMED`, `DEAD`, `FINAL`). A shared consumer library, **`SlotGate`**, turns that
one stream into two views: a *confirmed view* (events released when their height
confirms, dropped when it dies) and a *provisional view* (events immediately, plus an
undo signal on death). **ClickHouse, notifications and analytics consume the
confirmed view** — so Solana needs no tombstones and no materialized-view repair.
Only the **state builder** and the **bot engine** consume the provisional view, and
the state builder avoids a general undo journal by classifying card fields:
latest-wins fields (price, reserves, balances) apply at once and self-correct;
additive and monotone fields (volumes, counts, ATH, cohorts) apply at confirmation;
structural facts (a new token) appear provisionally and are evicted if their height
dies. Between adapter and consumers sits a **3-broker Redpanda log** — introduced
*after* the adapter is correct, first in shadow. **Bot money safety comes from
Postgres, not from the bus:** a durable order intent is written before signing, the
signature and its blockhash expiry are written before broadcast, and a boot resolver
settles every open intent from chain state, so "did this possibly happen?" always
has an answer. **Paper bots run in their own deployment.** The real-time plane stays
rev 5 (indexer-owned board, relays, Redis Pub/Sub in-region). One ClickHouse cluster
per home region with a database family per VM type. Multi-region, ClickHouse
sharding, and edge fan-out tiers are trigger-gated and not built in 2026.

### 1.3 Build order, in one line each

| Priority | What | Why first |
|---|---|---|
| **P0 (September)** | Bot buy intents + boot resolver · classify bot events before the broadcast, money facts Postgres-first · paper bots in their own deployment · gate replayed venue trades out of card folds + signature dedupe · restore ClickHouse backups · bounded Redis Pub/Sub consumers | Money, user-visible loss (37.9 % of bot events lost now), live-bot isolation, counters that inflate on every deploy, no tested backup |
| **P1 (Oct–Nov)** | `st-events` contract + `SlotGate` · slot-status tracking in the Solana adapter · field-class apply in the registry · event-id fix · EVM production readiness · `(chain, address)` identity end to end | A correct fact stream and a second chain that can share a UI |
| **P2 (Nov–Jan)** | 3-broker log in shadow → ClickHouse sink (confirmed view, `trades_v2` through the sink) → EVM on the log → state builder out-of-process with local checkpoint → bots on the log with interest index | Durability and consumer isolation, now recording true facts |
| **P3 (trigger-gated)** | `/ws` subscription index at 300 sessions/pod · edge relay or Durable Objects tier · ClickHouse shard 2 · bot shards · second ingest region | Only when the §30 gates fire |

---

## 2. Original Architecture Summary (rev 1)

| Area | Rev 1 decision |
|---|---|
| Diagnosis | "No broker problem; a missing durable, replayable record of normalized events." |
| Event boundary | Emit `ChainEvent` at the post-registry `SignalsEvent` build site; registry core unchanged. |
| Transport | Redpanda: 1 broker now, 3 when bots depend on it. Topics `evt.{chain}.market/wallet/control`, `bot.events.v1`, `rt.*` mirrors. |
| Reorgs | `Retract` event per forked event; ClickHouse tombstone via `ReplacingMergeTree(ver)`. |
| State | Solana registry stays the state builder; persistence moves from Redis to local checkpoint (Phase 4). New small `state-evm`. |
| Bots | Log consumer groups, interest index, per-bot actor with lanes, shard by user; "execution guarded by PG claims and `swap:idem`". |
| ClickHouse | One cluster per region, DB family per VM type; `trades_v2` re-key. |
| Redis | Pub/Sub leaf, current-state cache, locks, `botcmd`; remove registry snapshot. |
| WS | rev 5 kept; chain as routing dimension; hot token is an egress problem. |
| Multi-region | Home per chain; edges relay `rt.*` at tens of KB/s. |
| Migration | Phase 0 flip three flags; Phase 1 dual-emit at `SignalsEvent`; … Phase 6 remove legacy. |

## 3. Independent Review Summary

The review kept rev 1's two-plane shape and rejected its foundation. Its load-bearing
findings: (A) the Solana apply path has no dedupe and no fork un-apply, the SDK
rewinds 31 slots on reconnect, and lane saturation blocks the provider socket;
(B) the EVM lane is a one-shot probe, not a daemon; (C) bot buys have no durable
guard; (D) 22 % of bot events are lost before classification; (E) 404 of 446 bot
tasks are paper bots sharing every live path; (F) the hot-token problem is viewer
fan-out, not event rate; (G) `/ws` fan-out is O(events × sessions); plus: single-
broker Redpanda is not production, rev 1's NATS rejection was factually wrong,
tombstones do not reach additive MVs, Phase 0 was already done. It prescribed:
decoder-boundary emission with `NEW/UNDO/IRREVERSIBLE` steps handled by every
consumer, a Null-staging MV redesign with bucket repair, a durable `bot.events.v1`
topic, bot cursor replay in dry mode until `caught_up`, a 3-broker log, paper/live
split, and P0 = correctness before durability.

---

## 4. Verification of the Independent Review's Findings

### 4.1 Finding A — Is the Solana indexer a safe producer for a durable log?

**Verdict: NO at the post-registry point (review correct). A qualified YES at the
decoder point, after four specific changes (§7). The review's mechanism is correct;
its frequency framing overstates the steady-state rate and misses existing guards.**

| Sub-claim | Evidence (pinned SHA / PROD) | Verdict |
|---|---|---|
| Helius SDK rewinds 31 slots on every internal reconnect at `processed` | `helius-laserstream-0.4.1/src/client.rs:133-140`: `0 => tracked_slot.saturating_sub(31)`; `config.rs:88`: `replay: true` default; `laser.rs:337,421` construct `LaserstreamConfig::new(..)` and never call `with_replay(false)`. CODE | **Correct** |
| How often it happens | Loki, 7 days: **0** SDK mid-stream reconnects except one 35-minute episode on 2026-09-09 (74 retries, one pod) caused by a `from_slot` ~2.75 M slots older than the provider horizon — a separate resume-planning defect. PROD | **Rare in steady state; incident-driven** |
| Full lane blocks the provider socket | `laser.rs:1550-1560`: `try_send` → `Full` → `send(item).await`. CODE | **Correct** |
| …and that causes reconnects (positive feedback loop) | `st_indexer_ingest_queue_saturated_total` increase over 7 d = **0**; max per-lane depth 7 d = **192 of 4,096**. PROD | **Mechanism real, dormant at today's load** (≈20× headroom) |
| No dedupe in the apply path | `registry/mod.rs:4514` `handle_trade` has no identity check; no seen-set anywhere in the trade arm. CODE | **Correct** |
| — missed by the review: PR-06b resume band | `resume.rs` (1,009 lines): every supervisor resubscribe arms a band; ClickHouse rows in the band pass an R12 pre-existence probe (`persistence/clickhouse.rs:1197-1310`). **But `admit_card_edge` is called only for Pyth (`st-indexerd.rs:1867`) and CPMM pool frames (`:5807`) — never for venue trades.** CODE | **Card folds double-count on every resubscribe and every deploy** (pod generations: ≥ 10 in 7 d, PROD). The volume per event is the band between the durable watermark and the last folded trade — seconds of trades per deploy, not measured. It is the one duplicate path that fires routinely today; SDK rewinds are incident-driven |
| No fork/reorg un-apply at `processed` | No `SlotStatus`/`DEAD`/un-apply path in `crates/st-indexer/src`; commitment `Processed` (`laser.rs:717`). CODE | **Correct** |
| — missed by the review: J7 finalized recount | `recount.rs`: daily replay of one past hour at finalized, flags "processed-fork PHANTOM … that nothing removes today"; default ON since 2026-09-04. CODE | Exists — **but its first run is miscalibrated**: 294 of the ~300 slots it checked were flagged (PROD `pulse.ingest_breaks`), and its per-range recount says 25–35 % missing while the J1 ledger says 1.9 %. 98 % of slots cannot be forks. **The fork-out rate is therefore UNMEASURED.** EXT upper bound: "roughly 5 % of blocks don't end up being finalized" (Solana docs). |
| Card commit is clone-mutate-commit with partial max-merge; concurrent writers race | `registry/mod.rs:5765-5771`: "Every writer clones the card, mutates, then commits; st-indexerd's live ingest and the separately spawned venue reconciler both reach …". CODE | **Correct** |
| `event_index` base collision (CPMM / DAMM-v1 both 14000) | `st-indexerd.rs:5828`: "the known DAMM-v1 14000 collision is accepted". CODE | **Correct** |

**What ClickHouse receives today:** every venue trade at `processed`, including rows
from slots that later die (no filter), with a per-batch content-hash dedup token
(collapses retries of the *same* batch only). Re-delivered rows collapse in
`pulse.trades` (`ReplacingMergeTree`) at merge; the seven additive
`AggregatingMergeTree` targets (`candles_1s/1m`, `mint_daily`, `mint_price_summary`,
`trader_pnl_daily`, `wt.user_daily`, `wt.user_wallet_position` — PROD
`system.tables`) fold every insert and never unfold.

**What Redis receives today:** the fold (`registry:snapshot`, gzip-JSON per card,
1 s), plus Pub/Sub frames carrying the fold's state (`pulse:events`) and every trade
(`signals:trades`). Both inherit the fold's duplicates and forked trades.

**Answer.** The current indexer cannot become the producer of a durable log *as is*.
The minimum correctness layer (§7): (1) a slot-independent event id minted from the
instruction path; (2) a signature-keyed dedupe window in the adapter and every
additive consumer; (3) per-slot status tracking (`CONFIRMED`, `DEAD`, parent chain)
from the provider's slot updates — the SDK's proto (`laserstream-core-proto` 9.4)
carries `SLOT_DEAD` and `parent` (CODE); (4) the registry's additive folds gated on
confirmation. With those four, the decoder output is a trustworthy *observation
stream*: every event says what it is and how final it is, and every reversal is
itself an event.

### 4.2 Finding B — Robinhood / Base indexer reality

**Verdict: the review was correct about the tree it read and is stale about the tree
that exists.**

| Claim (review, `ffea58fe2`) | Reality at `1a208a8f5` | Verdict |
|---|---|---|
| One-shot `evm-probe` re-run by a shell loop | `bin/evm_indexer.rs` (702 lines) + `indexer.rs` (2,202) — a continuous daemon; its own header measures the probe's loss (**5.7 % of blocks in two ~80 s blackouts**) and confirms heal ranges had "five writes and zero readers". Merged 2026-09-10. CODE | Correct then; **fixed since** |
| No reconnect | `transport.rs:91` `backoff_delay`; reconnect loop `evm_indexer.rs:397-405`. CODE | **Fixed** |
| No `newHeads` | `transport.rs:130` subscribes `newHeads`. CODE | **Fixed** |
| No missed-block recovery | "getLogs is the truth, the socket is the latency": watermark advances only over `eth_getLogs`-walked ranges `safe_depth` (8 blocks) behind head; socket rows are dedup'd by `ReplacingMergeTree` key. CODE | **Fixed, and well designed** |
| `removed` parsed and never read | `indexer.rs:464`: `if raw.removed { return; }`. CODE | **Half fixed**: a removed log is *skipped on arrival*, but a socket row **already written** for a block that is later orphaned is never tombstoned |
| No reorg handling | Reconnect drops unsettled block timestamps inside the reorg window (`evm_indexer.rs:421-455`). No retraction of written rows; `safe_depth` is a block-count heuristic, not OP-stack/Nitro `safe`/`finalized`. CODE | **Partial** |
| No metrics | `Cargo.toml` has `tracing`, no Prometheus; zero metric registrations. CODE | **Correct** |
| Production? | Deployed only in `k8s/testing/evm/` (ft tenants), own `clickhouse-evm` StatefulSet. CODE | Testing only |
| New finding | The lane is porting Solana's *downstream* into the chain crate: `candles.rs` ("the EVM port of st-indexer/src/terminal/candles.rs"), `holder_ledger.rs`, candle ladder migrations 0058–0061. CODE | **Per-chain private pipeline drift** — review's rejected alternative H is happening |

**What the original architecture wrongly assumed:** that the EVM watermark, heal walk
and `newHeads` reorg detection existed when rev 1 was written. They did not; they do
now, except retraction and finality levels.

**Distinction for this document:** *experimental EVM code* = the current lane
(daemon, walk-as-truth, direct ClickHouse writes, private downstream, no metrics).
*Production-grade chain adapter* = the same transport + walk + decoders, **plus**
retraction of orphaned rows, provider-native finality levels, Prometheus metrics,
emission of `ChainEvent`s, and no chain-private downstream. §17 designs the bridge.

### 4.3 Finding C — Bot money safety

**Verdict: correct, and it is live today without any log.**

Traced path (CODE, `crates/st-sniper/src/bot_engine.rs`): `try_buy` (`:7813`) →
per-user **wallet-ledger reservation** in Redis (`WalletLedger::reserve`, a money-
headroom Lua ledger, not an intent) → `trade_id = Uuid::new_v4()` in memory (`:8571`)
→ `executor.execute_swap(..)` (`:8592`) → on `Ok`: `rebuy_guard.mark_traded` (in RAM),
wallet commit, then persist `bot_trades`/positions.

| Guard | Durable? | Covers the crash window submit→persist? |
|---|---|---|
| `bot_sell_claims` (PG, `repo_bots.rs:3916`) | yes | sells only |
| Buy claim / intent table | **none exists** (no migration among 166) | — |
| `swap:idem` | st-api manual swaps only; not in st-sniper/st-engine | no |
| `RebuyGuard` | RAM, **seeded at boot from `bot_trades`** (`rebuy_guard.rs:12-16`) | **no** — the landed buy has no row yet |
| Coordinator `(mint, bot)` AlreadyAdmitted, 45 s TTL | RAM | no |
| Wallet-ledger reservation | Redis, re-grounded against on-chain balance | prevents overspend, not a duplicate buy of the same mint |
| Orphan-holding reconciler | none adopts an untracked on-chain holding | the landed tokens are never managed or sold |

Failure sequence possible today: buy submitted → lands → process dies before
`bot_trades` insert → restart seeds `RebuyGuard` without the mint → the next trade on
that mint re-passes the entry gates → **second buy**; the first position is orphaned.
The executor already has the primitive needed to fix it: it confirms against
`last_valid_block_height` (`st-engine/src/executor.rs:3318-3437`), so *"provably not
landed"* is computable after blockhash expiry — it is simply not durable across a
crash. §14 designs the state machine.

### 4.4 Finding D — Bot event queue drops

**Verdict: correct, and worse now than measured.**

| Quantity (PROD, 1 h rate, 2026-09-11) | Value |
|---|---|
| `botd_events_published_total` | 5,893 /s |
| `botd_events_lagged_total` (lost at the in-process `broadcast(1024)`, `st-botd/src/main.rs:145`, **before classification**) | **4,026 /s** |
| `botd_events_dropped_total{reason="queue_full"}` (designed shed-first) | 712 /s |
| **Class-blind loss share** | **37.9 %** (review measured 22 %) |

- **Which queue:** the engine-wide `tokio::broadcast(1024)` that per-bot tasks emit
  into; the publisher's drain loop reads it and only *then* classifies
  (`events.rs:612-627`). Lag = silent loss of whatever was in the ring.
- **Inputs or outputs:** outputs (bot → UI/notifications). Bot *inputs* are a
  separate path (`signals:trades` Pub/Sub).
- **Money-critical?** The **ledger is not affected**: `bot_trades`, positions and
  claims are written to Postgres by the engine directly. What is lost is the
  user-visible layer: live toasts and the **notification center**, because st-api's
  notification writer consumes `bots:events` (`st-api/src/main.rs:1697-1774`).
  `BotTradeOpened/Closed/Failed` are `Critical` class (`bot_channels.rs:150-166`) but
  the class is assigned after the point of loss.
- **Paper bots affected?** Both; ~99 % of emissions are `BotWatchUpdate` scorecards
  (`events.rs:44`), dominated by paper bots (§4.5).
- **Metrics accurate?** Yes for the broadcast (lagged counts are exact per receiver).

**Loss contracts (DECISION):**

| Class | Events | Contract | Mechanism |
|---|---|---|---|
| Money fact | `BotTradeOpened/Closed/Failed`, `OrderFilled/Failed`, funding moves | **Never lost**: Postgres row first, then push; client rehydrates `since_id` | The rev 5 P3 pattern already used by st-api's order executor ("persists OrderFilled/OrderFailed facts BEFORE publishing", `main.rs:1670`) |
| User-visible lifecycle | bot started/stopped/paused, errors | at-least-once, bounded queue, never class-blind | classify at emission; per-class channels |
| Telemetry / scorecards | `BotWatchUpdate`, `BotPositionTick` | lossy, latest-wins, ≤ 1 Hz per bot | shed-first queue, throttled at source |

### 4.5 Finding E — Paper bots

**Verdict: correct.** PROD (Supabase `bots`, 2026-09-11): active **407 paper / 51
live**; funded 111 / 106; paused 74 / 43. Same `BotEngine`, same process, same
broadcast, same mailbox; `ctx.paper_mode` is a per-task flag (`bot_engine.rs:8416`).
st-botd CPU 3.1 cores (1 h, PROD) on a 4-core x86 node shared with nothing else.
**DECISION:** paper bots move to their own deployment (`st-botd-paper`, arm64 D-series
node, own Redis channels, own consumer group later). A paper bot can never starve,
delay or crash a live one, and a paper bug can never reach a signing path.

### 4.6 Finding F — Hot tokens

**Verdict: correct, and rev 1 already agreed** (rev 1 §11.2: "a NIC/egress problem,
not a compute one"). PROD (`pulse.trades`, 24 h): 19.96 M trades across 68,059 mints;
busiest mint 135,798 trades = **0.68 %**; per-mint p50 6, p99 5,447; peak single mint
in one minute (7 d) **5,530 = 92 trades/s**. The dimensions that actually scale with a
hot token are, in order: **subscriber fan-out** (viewers × frame size × tick rate →
egress), **per-key accumulation** in the state builder (uncapped 24 h window ring per
mint, O(holders) scans — REVIEW, accepted), and only then event rate. No event-path
sharding is designed for hot tokens; §16 designs the fan-out and accumulation fixes.

### 4.7 Finding G — `/ws` fan-out complexity

**Verdict: correct complexity, wrong priority.** `st-ws/src/manager.rs:2857, 2943,
3040, 3340, 3432`: every broadcast walks `self.sessions.iter()` and calls
`is_interested`; frames are serialized once per event (`serialize_shared`) and sent
to interested sessions. CPU cost is O(events × sessions) predicate checks; bytes are
O(events × interested). PROD: `ws_active_connections` = **15 now, 41 peak in 7 days**.
At 41 sessions this is noise; at 10 k sessions/pod and 1 k frames/s it is 10 M checks/s.
**DECISION:** build the per-key subscriber index when a pod exceeds 300 sessions or
fan-out CPU exceeds 30 % of the pod (§30), not in P0.

### 4.8 Other review claims checked

| Claim | Evidence | Verdict |
|---|---|---|
| Rev 1 Phase 0 flags already retired | `966a93aa6` (2026-09-06) "retire the Phase 1-4 flags". CODE | **Correct**; rev 1 read a stale tree |
| Every Pub/Sub consumer is unbounded | workspace `redis = "0.27"` (`Cargo.toml:142`); 13 `get_async_pubsub()` sites; `redis-0.27.6/src/aio/pubsub.rs:265` `unbounded_channel()`. CODE | **Correct** |
| ClickHouse backup sidecar missing on the running pod | `clickhouse-0` containers: `clickhouse` only. PROD | **Correct** |
| "30 k ClickHouse flush errors in 30 d" | `st_indexer_ch_flush_errors_total` increase 30 d = **321**. PROD | **Wrong by ~100×**; mechanism (3 retries then drop-to-healer) stands |
| LaserStream fork-true window ~20 min, finalized beyond | EXT (Helius replay docs, quoted §35) | **Correct** |
| Single-broker Redpanda is not production | EXT: "Deploy at least three Redpanda brokers"; 2 GB/core; local NVMe | **Correct** |
| async-nats buffers are bounded | EXT: default 65,536 messages; "Exceeding it will trigger `slow consumer` … and drop messages" | **Correct**; rev 1 was wrong |
| Alpenglow activation 2026-09-28 | EXT: Agave 4.3 schedule; activation starts 09-28, effective over October epochs | **Correct** |
| Goldsky ClickHouse sink = `ReplacingMergeTree(insert_time, is_deleted)` | EXT: quoted | **Correct** |
| Postgres RTT for an intent insert (review open question 8) | Supabase resolves to AWS `eu-central-1` (Frankfurt), same metro as AKS GWC. PROD | **INFERRED ~1–3 ms**; benchmark item §29 |
| st-botd "2.2–3.2 cores, not 5.4" | 5.38 cores (10 min, 09-10 16:30) and 3.13 cores (1 h, 09-11). PROD | Both true at their windows; immaterial |

## 5. Verification of the Original (rev 1) Claims

| Rev 1 claim | Status after verification |
|---|---|
| Redis is not the bottleneck (0.25 cores, 6 MB/s) | **Holds** |
| No durable, replayable event record exists | **Holds**, but insufficient: no *correct* record exists either |
| Emit at the `SignalsEvent` site; registry core unchanged | **Wrong** (§4.1) |
| EVM lane has watermark, heal walks, `newHeads` reorg detection | **Was false** on 09-10 morning; partly true now (§4.2) |
| Bot execution exactly-once via PG claims + `swap:idem` | **False for buys** (§4.3) |
| Redpanda 1 broker now | **Wrong** (§4.8) |
| NATS rejected for unbounded buffers | **Wrong premise** (§4.8) |
| `Retract` per event + CH tombstone | **Wrong granularity; tombstones don't reach MVs** (§7.4 avoids needing either for Solana) |
| Hot token = egress problem | **Holds** (§4.6) |
| Phase 0: flip three flags | **Already done** 2026-09-06 |
| Staging tee → log mirror saves ~40 % LaserStream credits | **Unverified; likely wrong** — staging consumes the prod tee (zero credits); the second billed stream is holder accounts (REVIEW) |
| Edge egress $5–15/mo | **Incomplete** — that is replication only; client WS egress dominates (§24) |
| One ClickHouse cluster per region, DB family per VM | **Holds** |
| Home region per chain; edges relay derived frames | **Holds** |
| `rt.*`, wallet, notify/analytics/posthog topics early | **Premature** — removed |

## 6. Disagreements and Resolution

### 6.1 Disagreements with the Independent Review

Each row: the claim, the evidence, the counter-evidence, and the conclusion. Where I
could not prove a disagreement, the review stands.

| # | Review claim | Counter-evidence | Conclusion |
|---|---|---|---|
| D1 | SDK reconnect rewind + socket blocking make duplicates a constant, positive-feedback problem | 0 mid-stream reconnects / 7 d outside one misconfig episode; 0 lane saturation / 7 d; the unguarded path that *does* fire on every deploy is the PR-06b band's missing card gate (§4.1), which the review did not find | **Mechanism accepted; priority re-aimed.** The cheapest P0 fix is `admit_card_edge` on venue trades + a signature dedupe window, not a redesign of ingest backpressure. The socket-never-blocks change moves to P1 |
| D2 | Every consumer handles `NEW/UNDO/IRREVERSIBLE`; `UndoRange` written to every partition; sink tombstones + Null-staging MV redesign + `bucket_repair` | Solana's own guidance is to read at `confirmed` ("very low chance of belonging to a dropped fork", EXT); confirmation is 1–2 slots (0.4–0.8 s) against a measured ingest lag of p50 1.55 s / p99 2.48 s (PROD) — irrelevant for ClickHouse, notifications and analytics; under Alpenglow finality targets ~150 ms (EXT) | **Replaced by `SlotGate`** (§7.3): only the state builder and bots take provisional events. ClickHouse never receives a provisional Solana row, so no tombstones and no MV repair are needed on the Solana path. EVM keeps tombstones for rare deep reorgs (the `pulse_evm` DDL already has `is_deleted`) with a manual repair runbook |
| D3 | `event_id = (chain, height, tx, ix_path, sub)` | On Solana a transaction from a dead slot commonly re-lands in a later slot with the **same signature**; a height-bearing id makes the re-land a new event, correct only if the undo was applied first. A signature is processed at most once on the canonical chain (protocol property). On EVM, identity is less stable (a re-included tx can get a different `log_index`), so EVM reorg correctness must come from an explicit `UndoRange`, not from the id | **Solana identity without height** (§8): `(signature, ix_path, sub)`. EVM `(tx_hash, log_index, sub)` with block hash as an attribute and reorgs handled by `UndoRange` |
| D4 | Durable `bot.events.v1` topic now | The lost events are money *notifications*, not money *state*; st-api already implements "Postgres row first, then push, `since_id` rehydrate" for order facts (rev 5 P3). A topic adds a consumer group, a writer and ops for a fact that already has a durable home | **Rejected.** Money facts go Postgres-first at emission; scorecards stay lossy. No topic |
| D5 | Bots replay from their cursor in dry mode until `caught_up` | Discovery events are worthless seconds after emission; exits need *current* price, not intermediate trades; trailing-stop peaks are bot state (persisted), not history. Replay buys little and needs replay-safety everywhere | **Rejected for decisions.** Bots resume at the live edge + a state snapshot (§13). Durable intents are still required — because the crash window exists without replay (§4.3) |
| D6 | Reconcilers become producers to an `enrich.{chain}` topic in the same step as the registry wrap | Needed only once the fold is out-of-process; in-process, reconcilers can submit through the fold's single-writer queue, which removes the lost-update race immediately | **Deferred** to the step that moves the fold out of process (§28 step 9) |
| D7 | `/ws` subscription index is P0 | 15 sessions now, 41 peak (PROD) | **P1 with a trigger** (§30) |
| D8 | Kafka protocol chosen partly for the ClickHouse ecosystem (Kafka engine, ClickPipes, Connect) | Both documents reject the Kafka engine for fact tables and write through a Rust sink; ClickPipes is Cloud-only | **Ecosystem is not a reason.** Redpanda is chosen for automatic per-partition consumer-group assignment and `rdkafka` maturity; NATS JetStream remains a credible alternative and the preferred edge mirror (§9) |
| D9 | "30 k flush errors / 30 d" | 321 / 30 d (PROD) | **Magnitude wrong**; the drop-to-healer mechanism is still replaced by the sink |
| D10 | EVM lane has no daemon, reconnect, `newHeads`, or gap recovery | `1a208a8f5` (§4.2) | **Stale**; residual gaps listed in §4.2 stand |

### 6.2 Corrections to Revision 1

| OLD (rev 1) | NEW (this document) |
|---|---|
| Emit `ChainEvent` after registry processing | Emit at the **decoder**, before any fold; the registry becomes a consumer of the gated stream |
| Solana registry core unchanged | Registry **apply path** changes: field-class apply, dedupe window, dead-slot eviction, single-writer queue for reconcilers |
| `Finality` enum + `Retract` per event | Per-height **status markers** (`CONFIRMED`, `DEAD`, `FINAL`) + `SlotGate` views |
| ClickHouse tombstones for reorgs | ClickHouse consumes the **confirmed view**; Solana needs no tombstones; EVM keeps them for deep reorgs |
| Bot execution guarded by PG claims | **Order intent state machine** in Postgres before signing; boot resolver (§14) |
| Bots replay from per-bot offsets | Bots resume at the live edge + snapshot; intents make any duplicate trigger harmless |
| Redpanda 1 broker now | **3 brokers** when the first production consumer depends on it; single node only for shadow |
| NATS rejected (unbounded buffers) | NATS is viable; **edge mirror of choice**; not chosen for the home log for §9 reasons |
| Topics: market, wallet, control, bot.events, rt.*, notify/analytics/posthog | Topics: `evt.{chain}.v1`, `ctl.{chain}.v1`, `evt.{chain}.backfill.v1`. Nothing else until a consumer exists |
| `bot.events.v1` durable | Money facts **Postgres-first**; no topic |
| Paper and live bots together | **Separate deployment** now |
| Phase 0: flip flags | Flags already retired; Phase 0 = money safety and correctness |
| Persistence off Redis in Phase 4 | Still P2, but after the fold is correct; keep the Redis snapshot until then (it works) |
| EVM "lands as is" | EVM ships after four production-readiness items; stop porting downstream into the chain crate |
| Redis-rs Pub/Sub unmentioned | Bounded consumers (redis-rs ≥ 1.x push path) in P0 |
| Staging-tee credit saving | Removed (unverified) |

---

## 7. Correctness Architecture

Priority order for every trade-off in this document (DECISION): **1 correctness ·
2 money safety · 3 durability · 4 recovery · 5 isolation · 6 latency · 7 throughput ·
8 cost.** Nothing is made durable before it is correct; nothing consumes replay
before it is idempotent; no money action trusts a market event without a durable
intent guarding it.

### 7.1 Truth layers

One component is the source of truth for each layer. Nothing else may believe it is.

| Layer | Source of truth | Durability | Ordering | Replay | Correction | Reorg behaviour | Idempotency | Consistency |
|---|---|---|---|---|---|---|---|---|
| **L0 Raw observation** (provider frames) | The provider | Provider replay (Solana 24 h; fork-true ~20 min) · EVM: `eth_getLogs` against any archive node | Provider order | Provider `from_slot` / `eth_getLogs` | Re-fetch | Provider marks it (`SLOT_DEAD`, `removed: true`, parent-hash change) | n/a | whatever the provider says |
| **L1 Canonical chain event** | The adapter (the only minter of `event_id` and status markers) | Log, 7 d (P2); ClickHouse forever (confirmed view) | Per `(chain, token)` partition; heights non-decreasing per partition | By offset | Never mutated; a height's death is a new marker | `DEAD` / `UNDO(height range)` marker, durable | `event_id` (height-independent, §8.3) | Observations are provisional until their height's marker |
| **L2 Gated view** (`SlotGate`) | Deterministic function of L1 | Recomputable from L1 | Same as L1 | = L1 replay | = L1 | Confirmed view: dead events never released. Provisional view: released, then undone | inherits `event_id` | Confirmed view: **at-least-once, no forked events**. Provisional: at-least-once, forked events possible then undone |
| **L3 Derived state** (cards, boards, rooms, windows, holders) | State builder, one per chain, single writer | Local checkpoint + L1 cursor (P2); Redis snapshot until then | Per card `version` | Rebuild = checkpoint + replay | Next canonical event; dead-height eviction | Latest-wins fields self-correct; additive fields never saw the dead height; structural cards evicted | per-card version; additive folds dedupe by `event_id` | Eventually consistent, seconds |
| **L4 User-facing update** (board ticks, room frames, per-user bot frames) | Derived from L3 | None (by contract) | `(epoch, seq/tick)` per plane | Ring + snapshot | Next tick; `corrected` flag after eviction | Visible correction in ≤ 1 tick | version check on client | Latest-wins |
| **L5 Money / execution state** (intents, trades, positions, ledgers) | **Postgres**, plus the chain for our own signatures | Postgres | Per intent state machine | n/a (resolved from chain) | Resolver from chain state (§14) | Our tx either landed on the canonical chain or it did not; a market-event reorg never mutates L5 | `order_intents` unique key; `client_order_id` | Strong, single writer |

**Rule of layers (DECISION):** L5 never reads L3/L4 as truth. A bot may *decide* from
L2/L3, but what it *owns* is computed only from Postgres and from on-chain status of
its own signatures.

### 7.2 When is an event trustworthy?

- **Trustworthy enough to be durable (enter L1):** at the decoder, once it has a
  chain-native `event_id`, a commitment tag, a height and hash (when known), and has
  passed the adapter's dedupe window. A durable provisional event is not a lie: it is
  an observation that says so, and its possible death is itself durable.
- **Trustworthy enough for historical storage, notifications, analytics:** when
  released by `SlotGate` in confirmed mode.
- **Trustworthy enough to trigger money:** never by itself. A money action may be
  *triggered* by a provisional event (latency is product value for snipers), because
  the action is guarded by a durable intent whose worst outcome is one order that
  lands or does not (§14). Positions, balances and PnL are computed only from L5.

### 7.3 `SlotGate` — one library, two views

`SlotGate` is a small Rust crate (`st-events::gate`) every consumer links. Input: the
L1 stream (events + per-partition status markers). Output, per consumer's choice:

| Mode | Releases an event when | On `DEAD(h)` / `UNDO(h..h')` | Used by |
|---|---|---|---|
| `confirmed` (Solana default: `CONFIRMED`; EVM: configured depth, §19) | its height's `CONFIRMED` marker arrives in that partition (or immediately, if it arrives after the marker) | discards buffered events for the height; nothing was released | ClickHouse sink, notifications, analytics, wallet-tracking writers, backfill |
| `provisional` | at once | emits `Undo{height range, event_ids}` to the consumer | state builder, bot engine |
| `final` | its height is `FINAL` | as `confirmed` | ledgers that settle on finality (none today) |

Edge cases, specified:

- **Status never arrives for a height** (stream gap, provider hiccup): when a later
  height is `CONFIRMED`, the adapter walks that height's `parent` chain; any buffered
  height not on it is declared `DEAD` by the adapter (a durable marker with
  `reason=not_ancestor`). If no status can be derived within `gate_timeout` (default
  30 s), the adapter emits `UNKNOWN(h)`; confirmed-mode consumers hold, and the
  adapter's reconciler resolves it against the finalized chain (provider replay
  beyond 20 min is finalized-only — EXT) and emits `CONFIRMED` or `DEAD`.
- **Events for a height arrive after its `CONFIRMED` marker** (late decode): released
  immediately in both modes; ordering within the partition is preserved.
- **Buffer bound:** confirmed mode holds at most the reversible tail (Solana ~1–2
  slots in steady state; ≤ 32 before Alpenglow; EVM `depth` blocks). A tail deeper
  than `max_tail` raises `gate_tail_overflow` and pauses the consumer (backpressure,
  never silent release).
- **Determinism:** the gate's output is a pure function of the partition's messages,
  so a replay produces byte-identical releases. This is what makes a ClickHouse
  rebuild from the log reproduce the same rows.

Why this instead of "UNDO to every consumer" (review) or "`Retract` per event"
(rev 1): the three consumers that must be *correct* (ClickHouse, notifications,
analytics) never see a forked event, so the tombstone, MV-repair and notification-
retraction machinery is not built for Solana at all. The two consumers that need
*latency* (state builder, bots) already need custom logic and get a precise undo.

### 7.4 The Solana adapter's correctness pipeline

```
LaserStream (processed; tx filter + slot-status filter, filter_by_commitment=false; from_slot on resubscribe)
  │
  ├─ socket reader: never awaits a consumer. Byte-bounded ring (default 256 MiB).
  │    ring > 80 %  → ring_pressure alert
  │    ring full    → shed: record CoverageGap(from_slot, to_slot) on ctl, skip to live, backfill job fills it (IRREVERSIBLE)
  ├─ slot tracker: SubscribeUpdateSlot{slot, parent, status} → tail map {slot → parent, status, event counts per partition}
  │    CONFIRMED(s)          → after every lane has flushed s: marker CONFIRMED(s) to every partition that holds events of s (+ ctl)
  │    DEAD(s) | not-ancestor → marker DEAD(s, reason) to every partition that holds events of s (+ ctl)
  │    FINALIZED(s)          → Watermark(final ≤ s) on ctl
  ├─ decode lanes (route by (slot, mint); unchanged decoders)
  ├─ identity: event_id = (signature, ix_path, sub); event_key = blake3(chain ‖ event_id)
  ├─ dedupe window: event_key → first-seen slot, last 512 slots (≈ 3.5 min)
  │    same key, same slot   → drop (re-delivery: SDK rewind, resubscribe band, tee)   [adapter_dedupe_dropped_total]
  │    same key, new slot    → pass with `relanded_from = old_slot` (the old slot must be DEAD; the gate/state builder rely on the marker)
  └─ producer (P2) / in-process gate (P1): ChainEvent → evt.solana.v1 (key = mint)
```

P1 runs this pipeline **in process** (the registry consumes the gate directly; no
broker yet). P2 inserts the producer between decode and the registry. The pipeline is
the same code either side of the broker.

### 7.5 What the durable stream may and may not contain

| Question | Answer |
|---|---|
| Can L1 contain a forked trade? | **Yes, by design**: provisional events from heights that later die, always followed by a durable `DEAD`/`UNDO` marker for that height. |
| Can the confirmed view contain a forked trade? | **No**, except a rollback of a `CONFIRMED` Solana slot or an EVM reorg deeper than the configured depth. Neither has been observed here; both are handled by a `CorrectionRange` runbook (§19.4), not by the hot path. |
| Can L1 contain a duplicate? | **Yes** (at-least-once: producer retries, provider re-delivery outside the dedupe window). |
| Can a consumer act twice on a duplicate? | **No**: every consumer dedupes by `event_key` (sink: dedup token + key; state builder: window; bots: window + intent key; notifications: unique index). |

---

## 8. Canonical Event Model

### 8.1 Envelope

```proto
syntax = "proto3";
package st.events.v1;

enum Commitment { PROVISIONAL = 0; CONFIRMED = 1; FINAL = 2; }

message EventId {              // no height: Solana ids survive re-landing; EVM reorgs use UndoRange
  bytes  tx     = 1;           // Solana: 64-byte signature · EVM: 32-byte tx hash
  uint32 ix_path = 2;          // Solana: top_ix << 16 | inner_ix · EVM: log_index (reorgs via UndoRange)
  uint32 sub    = 3;           // n-th canonical event from one instruction/log (multi-hop swaps)
}

message Position {             // where it was observed; attributes, not identity
  uint64 height      = 1;      // slot | block number
  bytes  hash        = 2;      // blockhash when known (empty at processed on Solana)
  bytes  parent_hash = 3;
  uint32 tx_index    = 4;      // position in block when known
  uint64 block_time_ms = 5;
}

message ChainEvent {
  string     chain          = 1;   // registry id: "solana" | "base" | "robinhood" | …
  uint32     schema         = 2;   // 1
  EventId    id             = 3;
  Position   at             = 4;
  Commitment commitment     = 5;   // as observed at emission
  uint64     producer_epoch = 6;   // adapter leadership term; consumers drop lower epochs
  uint64     ingest_ts_us   = 7;   // adapter receive time
  string     venue          = 8;   // "pump.fun" | "pumpswap" | "pons" | "uniswap_v4" | …
  optional uint64 relanded_from = 9; // Solana: height of an earlier (dead) observation of the same id
  oneof body {
    Swap             swap          = 20;
    TokenCreated     token_created = 21;
    PoolCreated      pool_created  = 22;
    LiquidityChanged liquidity     = 23;
    Graduated        graduated     = 24;
    Transfer         transfer      = 25;   // only for tracked/bot wallets and holder ledgers
    // status markers — written by the adapter into every partition holding events of the height
    HeightStatus     status        = 40;   // CONFIRMED | DEAD | UNKNOWN for one height
    UndoRange        undo          = 41;   // EVM: [from, to] replaced by a new canonical range
    Watermark        watermark     = 42;   // final ≤ height (ctl topic)
    CoverageGap      gap           = 43;   // adapter shed or lost a range (ctl topic)
  }
  oneof ext { SvmExt svm = 60; EvmExt evm = 61; } // chain-specific, never read by chain-agnostic consumers
}

message Swap {
  bytes token = 1; bytes pool = 2; bytes trader = 3; bool is_buy = 4;
  bytes quote_asset = 5; uint32 quote_decimals = 6; bool quote_decimals_known = 7;
  bytes quote_amount_raw = 8;   // u128 big-endian
  bytes token_amount_raw = 9;   // u128
  uint32 token_decimals = 10;  bool token_decimals_known = 11;
  Reserves post_reserves = 12;  // raw units; meaning defined per (chain, venue) pricing fn
  bytes fee_raw = 13;
  double price_quote_hint = 14; // convenience only; never authoritative
}
```

### 8.2 Rules that make it chain-agnostic without over-normalizing

- **Normalize the facts consumers reason about** (swap, create, pool, liquidity,
  graduation, transfer) and **nothing below them**. Raw instructions, inner CPI
  trees, EVM topics, compute units, gas: `SvmExt`/`EvmExt`, read only by chain-aware
  code (the adapter's own tests, forensic tooling).
- **Amounts are raw integers + decimals + explicit quote asset, always.** Solana's
  implicit SOL numeraire and the "0 decimals means 9" fallback do not exist on the
  event (the EVM schema's rule becomes a platform rule; 55.9 % of Pons trades are not
  native-quoted — CODE, `pulse-evm-schema.md`).
- **USD is never on the event.** It is joined at read time from a named rate series.
- **Price derivation is per `(chain, venue)`** in the state builder, from
  `post_reserves`; the event does not assert a price.
- **Addresses are `bytes`** with the chain defining width; the WS wire must stop
  relying on base58 never containing `|` for framing (length-prefixed ids).

### 8.3 Identity and idempotency

| Chain | `event_id` | Why not include height |
|---|---|---|
| Solana | `(signature, top_ix << 16 \| inner_ix, sub)` | A transaction in a dead slot often re-lands later under the same signature; the protocol processes a signature at most once on the canonical chain. The id is the fact; the slot is where it was seen. |
| EVM | `(tx_hash, log_index, sub)`; block number and hash are attributes | A tx-relative index would survive re-inclusion, but it cannot be derived from topic-filtered logs without fetching every receipt. So EVM does not rely on id stability across a reorg: the head tracker emits `UndoRange` for the orphaned blocks, then the re-included events arrive as new ids. |

`event_key = blake3(chain ‖ tx ‖ ix_path ‖ sub)`, 32 bytes, used by every dedupe set.
This also retires the `event_index` base collision (CPMM and DAMM-v1 both at 14000).

ClickHouse keeps `(slot, signature, event_index)`-style sort keys for access paths;
the dedup key is `event_key`, and because the sink writes the confirmed view only
(§11), a dead-slot row and its re-land never coexist.

### 8.4 Serialization and evolution

Protobuf (`prost`) on the log. The choice is a *contract* choice, not a bytes choice:
~200 B/event × ≤ 10 k/s/chain is cheap in any format; what matters is typed evolution
across Rust services and the Python `st-ai` service, and a schema registry that fails
CI on an incompatible change. JSON stays on the board plane (human-facing, already
shared bytes), msgpack on room frames (already shipped). Evolution: additive fields
within `v1`; any semantic change is a `v2` topic, dual-produced, consumers switched
one at a time, `v1` retired after a full retention window.

---

## 9. Event Transport Decision

### 9.1 Is a central backbone needed at all?

**Not one backbone; one durable fact log per chain home region, plus the existing
lossy state plane.** The log earns its place on three measured grounds, none of which
is replay-for-bots:

1. **Decoupling durable writers from ingest.** Today a ClickHouse stall is absorbed by
   an in-process 100 k-row channel and retries, then dropped to a healer (321 flush
   errors / 30 d, PROD). With a log it is lag.
2. **Moving the fold out of the ingest process** (the distributed-monolith smell)
   needs an ordered, back-pressured, multi-reader channel. Pub/Sub cannot provide it.
3. **A second chain's durable consumers** (sink, state builder, bots) get the same
   input contract as Solana's, which is what makes "a chain is an adapter" true. The
   EVM lane's drift into a private pipeline (§4.2) is the cost of not having it.

### 9.2 Candidates, scored on this workload

Workload: Rust; arm64 AKS; ~0.2–0.4 MB/s per chain today, 4 MB/s at 10×; ~200 B
events; per-token order; ≤ 7 d replay; consumers = 1 sink + 1 state builder + 1–4 bot
shards per chain; team < 10.

| | Redpanda Community (3 brokers) | Kafka 4.x | NATS JetStream (R3) | Redis Streams | Azure Event Hubs Premium | Pulsar |
|---|---|---|---|---|---|---|
| Per-key order + parallel consumers | partition; **automatic** group assignment & rebalance | same | subject partitions; **manual** assignment per consumer | one stream | partition | key_shared |
| Replay ≤ 7 d | disk | disk | disk | **RAM-bound** (7 d ≈ tens of GB RAM) | 90 d | BK |
| Durability | Raft, fsync | ISR, fsync | Raft | async replica can lose acked writes | managed, AZ-redundant | BK |
| p99 in-region | single-digit ms | single-digit ms | 1–5 ms | sub-ms | not published (tens of ms typical, INFERRED) | ms–tens |
| Footprint | 3 nodes, 2 GB/core, local NVMe (EXT) | 3 brokers + 3 controllers, JVM | 3 tiny pods, co-locatable | exists | none | brokers + bookies + metadata |
| Rust client | `rdkafka` (librdkafka, mature, byte-bounded queues) | same | `async-nats` 0.x, bounded 65,536 msgs + drop (EXT) | redis-rs | `rdkafka` | `pulsar` crate |
| Edge mirroring | Connect kafka→kafka | MM2 | **leaf nodes + mirrors, S2** | none | geo-replication | built-in |
| Ops for this team | low–medium (`rpk`) | high | low | none | none | very high |
| Monthly (INFERRED from Azure list, REVIEW) | $600–815 (3 × D4ps + disks) | more | ~$0 compute on existing nodes + disks | $0 | ~$975 / PU | high |
| **Verdict** | **Selected (home log)** | no: weight | **Runner-up; edge mirror of choice** | no: RAM-bound, lossy failover | **Fallback** if the team will not run brokers | no |

### 9.3 Decision and the reasons that actually decide it

**Redpanda Community, 3 brokers, RF=3, `min.insync.replicas=2`, production mode,
local NVMe, arm64, one broker per availability zone.** Deciding reasons: automatic
per-partition consumer-group assignment (the sink, state builder and bot shards scale
by adding instances without hand-assigning subjects), `rdkafka`'s maturity and
byte-bounded buffers (the redis-rs unbounded-buffer class has caused two OOM incidents
here), and `rpk`'s operability. Not a reason: the ClickHouse Kafka ecosystem — the
sink is Rust code in both designs.

**Reversibility:** every producer and consumer goes through a thin `EventLog` trait
in `st-events` (`produce`, `subscribe(topic, group, start)`, `commit`). Swapping to
Event Hubs (Kafka endpoint, same client) is configuration; swapping to NATS is one
trait implementation. The broker is a capacity decision; the trait is the
architectural one.

**Single broker:** allowed only for the P2 shadow phase, while every production path
still writes the old way.

### 9.4 Topics

| Topic | Key | Partitions | Retention | Contents |
|---|---|---|---|---|
| `evt.solana.v1` | mint | **64** (= `partition.rs` `LOGICAL_PARTITIONS`, fixed forever) | 7 d | canonical events + `HeightStatus` markers |
| `evt.{evm_chain}.v1` | token address | 16 | 7 d | canonical events + `HeightStatus` / `UndoRange` markers |
| `ctl.{chain}.v1` | chain | 1 | 30 d | `Watermark`, `CoverageGap`, producer epoch changes, provider switches |
| `evt.{chain}.backfill.v1` | token | 8 | 3 d | backfill output, `FINAL` only, consumed by the sink only |

Marker cost: two markers per slot into ≤ 64 partitions ≈ 320 msg/s — noise. Nothing
else goes on the log: not raw frames, not board ticks, not registry snapshots, not
money rows, not bot outputs, not per-wallet duplicates, not "just in case" consumer
groups.

### 9.5 Producer and consumer contract

- Producer: idempotent, `acks=all`, `linger.ms=5`, zstd, `queue.buffering.max.kbytes`
  bounded; when the broker is unavailable, a bounded local disk spool
  (default 20 GiB ≈ 1 day at today's rate); spool > 50 % pages.
- Consumer: commits an offset only **after** its side effect is durable; starts from
  its committed offset, or from `latest` for bots (§13).
- Consumer groups: `ch-sink-{chain}`, `state-{chain}`, `bot-{chain}-live`,
  `bot-{chain}-paper`, `wallet-{chain}` (tracked-wallet writer). Added one at a time,
  each with its own lag SLO (§23).

---

## 10. Redis Decision

Redis is not the bottleneck (0.25 cores, ~6 MB/s, PROD). What changes is what it is
*for*.

| Redis SHOULD contain | Notes |
|---|---|
| In-region Pub/Sub leaf for derived frames: `board:{chain}`, `{chain}:room:events`, `bots:events:{user}`, `bots:events:critical`, scalar channels | The rev 5 planes; loss-with-repair contracts already built |
| Current-state hash `state:{chain}:{token}` (price, mc, liq, holders, phase, version) | ~50 B/token; written on change by the state builder; replaces st-api's reads of the 350–480 MB `registry:snapshot` (P2) |
| Locks with fencing epochs (`indexer:leader:{chain}`, `st-api:writers:leader`) | home region only |
| Money headroom ledger (`walletfree/*`, `walletfloor`) and rate limits | home region only; money paths **fail closed** on Redis error |
| `botcmd:{shard}` control stream (Redis Streams, PEL) | ACK on success only; dead-letter after N failures |
| Address books, small caches | chain-namespaced |

| Redis SHOULD NOT contain | Replacement | When |
|---|---|---|
| `registry:snapshot` / `registry:ledger` (the fold's persistence) | State-builder local checkpoint (redb on PVC) + log cursor | P2 step 9 |
| Event transport for durable consumers (`signals:trades` for bots, `grpc:wallet:*` for the wallet writer, `bots:events` for the notification writer) | Log (bots, wallet writer); Postgres-first facts (notifications) | P0 (notifications) / P2 |
| `price:updates`, `grpc:new_tokens`, `grpc:pump_trades`, `grpc:raydium_pools`, `trenches:*`, `token:*` | delete | P1 |
| Idempotency for money (`swap:idem`, fail-open today) | `order_intents` in Postgres (§14) | P0/P1 |

- **Redis Pub/Sub SHOULD carry:** derived, latest-wins, repairable frames only, and
  **stays in the market-data critical path** for the real-time plane. The alternative
  (relays as log consumers) adds a hop and rebalances for durability nobody consumes.
- **Redis Streams SHOULD carry:** the bot control stream only.
- **Redis SHOULD NEVER be the source of truth for:** market state, money, bot
  ownership, order idempotency, or any durable fact. After P2 a Redis loss costs
  staleness and paused money paths, never data.
- **Clients:** redis-rs 0.27 → ≥ 1.x; every `get_async_pubsub()` (13 sites) moves to
  the RESP3 push path with a **bounded** `mpsc::Sender`; overflow = drop + counter +
  `resync` signal. P0: it is the cause class of both recorded OOM incidents and is
  independent of every other decision.
- **Never** replicated across regions; edges run an independent Redis filled by a
  relay (§18).

---

## 11. ClickHouse Decision

### 11.1 Unit of isolation, decided per concern

| Concern | Isolation unit | Why not bigger | Why not smaller |
|---|---|---|---|
| Schema / types / numeraire | **database per VM family** (`pulse` SVM, `pulse_evm` EVM) | a cluster per chain multiplies backups, tiering, users.d, dashboards for no isolation a database lacks | a shared table across VMs puts u64 lamports and u128 wei in one MV body |
| Insert failure blast radius (`parts_to_throw_insert` is per table) | **table** | — | — |
| Write rate / backpressure | **consumer group per chain** (`ch-sink-{chain}`) | a jammed EVM batch lags its own group only | — |
| CPU/disk contention | **shard** of the same cluster, on trigger (§30) | a second cluster doubles ops | — |
| Region | **cluster per home region** | cross-region replication without a reader | — |

`clickhouse-evm` in `k8s/testing` stays a fixture. Production `pulse_evm` is created
on the existing cluster.

### 11.2 Measured load

`pulse.trades` 1.38 B rows / 219 GiB, ~20 M rows/day ≈ 2.85 GiB/day compressed
(REVIEW, consistent with PROD 19.96 M trades/24 h); sink rate ~230 rows/s average,
~580/s peak minute; one pod (E4ps_v6, P20). At 10× (2.3 k rows/s average) one sink
instance and one shard suffice; the first gate to fire will be merge CPU or disk, not
insert rate.

### 11.3 Write path

- **Sink consumes the confirmed view** (`SlotGate::confirmed`). No provisional Solana
  row reaches ClickHouse; the live candle edge on the chart comes from the state
  builder's RAM ring (`terminal/candle_ring.rs`), ClickHouse serves the settled prefix,
  so the ~0.5–1 s gate delay is invisible.
- Batches of contiguous offsets per partition range, ≤ 5 s / ≤ 50 k rows,
  `insert_deduplication_token = "{topic}:{partition}:{first}-{last}"`,
  `deduplicate_blocks_in_dependent_materialized_views = 1` (so a deduplicated retry
  does not fold into the MVs), `non_replicated_deduplication_window` set on every
  fact table. Offset committed after the ClickHouse ack.
- **Backfill and heal** go through the same sink from `evt.{chain}.backfill.v1`, with
  the existing R12 pre-existence probe by `event_key` (the PR-06b discipline): no
  re-insert path can double-fold an additive MV.
- EVM: sink writes at the configured depth with `is_deleted` tombstones for a deep
  `UndoRange` (already in the `pulse_evm` DDL); affected buckets are rebuilt by a
  manual runbook — deep EVM reorgs have not been observed on either chain.

### 11.4 Schema direction

- `pulse.trades_v2` keyed `(mint, block_time, slot, signature, ix_path, sub)`,
  `ReplacingMergeTree(ver)`, populated by the sink from the log plus a one-time copy of
  `pulse.trades`; reads cut over table by table behind a flag; `pulse.trades` retired
  after 7 d of parity. This replaces the `EXCHANGE TABLES` re-key with a sink cutover.
- The seven additive `AggregatingMergeTree` targets stay: with confirmed-only input
  and dedup-token-safe retries they receive each confirmed event once.
- `pulse_meta.event_offsets(topic, partition, offset, height, ts)` per batch, for
  coverage and replay tooling.
- `wt.*`: `chain` first in every sort key (the `0050` shape).

### 11.5 Retention, tiering, DR

Hot 60 d on Premium SSD, cold to Blob with immutable parts, weekly dust sweep, query
guardrails — unchanged. **P0:** restore the backup sidecar on the running StatefulSet
(absent, PROD) and rehearse a restore. Beyond-log replay source: the nightly
finalized Parquet export (`cold_export.rs`, inert today) — P2.

### 11.6 Not in ClickHouse

Sessions, cursors, subscriptions, bot state, intents, positions, money rows, registry
checkpoints, images, raw provider frames, current state.

---

## 12. State Architecture

### 12.1 Owner and shape

One **state builder per chain**, single writer, leader + warm standby, fenced by
producer epoch. Solana: the existing `TokenRegistry` (decoders, card maths, holder
ledgers, candle rings kept verbatim). EVM: a new builder on `ChainEvent` that reuses
`board_contract` and `room_contract` wire types; the EVM lane's `candles.rs` and
`holder_ledger.rs` logic migrates into it rather than living in the adapter crate.

### 12.2 Field-class apply (replaces a general undo journal)

Every card field is assigned one class (a compile-time table next to `TokenState`):

| Class | Fields (examples) | Applied at | On `DEAD(h)` | Rationale |
|---|---|---|---|---|
| **Latest-wins** | price, reserves, market cap, liquidity, bonding-curve %, last-trade time, holder *balances* (absolute `post_token_balances`) | provisional (immediately) | if the card's latest-wins snapshot came from `h`, restore `last_confirmed` (one extra small struct per card) | absolute values self-correct on the next canonical event — the exchange-feed "absolute deltas" property |
| **Additive / monotone** | volume windows, buy/sell/tx counts, total volume, ATH, cohort membership (sniper/bundler/insider), first-N buyers | **confirmed** (per-height pending buffer, ≈ 1–2 slots) | pending deltas for `h` discarded; nothing to undo | these never un-fold; this is where forks and duplicates corrupt data today |
| **Structural** | token created, pool created, migrated/graduated | provisional, card flagged `provisional` | card/transition evicted, `corrected` diff published | discovery latency is the product; a phantom card must disappear visibly |

Cost: counters and ATH become visible ~0.4–0.8 s later than prices, against a
measured ingest lag of p50 1.55 s (PROD). Additive folds also dedupe by `event_key`,
which is what makes re-delivery harmless.

### 12.3 Other state rules

- **Single writer.** Reconcilers (holder true-up, metadata, insider graph, cohorts)
  submit changes through the builder's queue instead of committing cards themselves;
  removes the documented clone-mutate-commit race (`registry/mod.rs:5765`).
- **Accumulation bounds.** 24 h windows become fixed time buckets (1 s × 300 for 5 m,
  1 m × 1,440 for 24 h) instead of a per-trade deque; holder-class counts are
  incremental. Per-key cost O(1) per trade and per tick.
- **Versioning.** Every card carries a builder-assigned `version` bumped on every
  applied change; every plane carries `(epoch, seq/tick)`.
- **Persistence.** Until P2: the Redis snapshot as today, plus the fix that venue
  trades in a resume band do not fold into cards. P2: redb checkpoint every 60 s with
  per-partition offsets **and the dedupe window** (so a restart cannot re-fold events the checkpoint already holds); boot = checkpoint + replay; standby tails the log;
  takeover ≤ 10 s; `registry:snapshot` deleted; lease loss stops *publishing*, not
  the process (`exit(70)` removed). This is migration step 9.
- **Serving.** Snapshot HTTP endpoints stay on the builder's read runtime
  (`/{chain}/pulse/*`, `/{chain}/terminal/{address}/snapshot`), Solana paths kept as
  aliases. st-api reads scalars from `state:{chain}:{token}`.

---

## 13. Bot Architecture

```
            (P0–P1) signals:trades via bounded Pub/Sub   ──►  (P2) evt.{chain}.v1 via SlotGate::provisional
                                    │
          ┌─────────────────────────┴──────────────────────────┐
          ▼                                                    ▼
 st-botd-live  (x86 F-series node, fenced lease)       st-botd-paper (arm64 D-series node)
   ├─ ingest task: decode once · dedupe (event_key) · interest lookup
   ├─ interest index: token → {bots with position | watch entry | config match}; trader → {copy bots}
   ├─ per-bot actor, TWO lanes: critical (own positions, manual buy/sell, DEAD on held token) drains first;
   │                            discovery: bounded, latest-wins per token
   ├─ decision → ORDER INTENT (Postgres, §14) → sign → persist signature → broadcast → resolver
   ├─ outputs: money facts → Postgres row → push (critical channel); scorecards ≤ 1 Hz → shed channel
   └─ start: resume at LIVE edge + state snapshot (state:{chain}:{token}) + open intents resolved first
```

| Decision | Reason |
|---|---|
| **Paper and live in separate deployments** (P0) | 407 of 458 active bots are paper (PROD); paper must not be able to delay an exit or touch a signer |
| **Resume at the live edge, not from a cursor** | Discovery events expire in seconds; exits need current price; trailing peaks are persisted bot state. The durable intent covers the only thing replay was meant to protect |
| **Interest index** | Turns O(frames × bots) into O(frames + interested bots); evaluate a gate set once per `(token, config class)` |
| **Two lanes per actor** | An exit must never wait behind discovery frames in one FIFO |
| **Provisional input** | Latency is product value; a trigger on a dead-slot event costs at most one failed or landed-once order, because of §14. A per-bot option `min_commitment=confirmed` exists for users who want it |
| **`DEAD` on a held token** | Critical lane → `position_review` notification; never auto-reverse (the bot's own trade is L5 truth) |
| **Outputs classified at emission** | Money facts written to Postgres first (rev 5 P3 pattern), then pushed; the 37.9 % broadcast loss can then only hit scorecards |
| **Shard by user later** | `crc32(user_id) % N` with a fenced lease in Postgres; trigger §30 |
| **Restart** | Batch-load bots per shard (one query, not ~5 per bot); `RollingUpdate` with lease handoff instead of `Recreate` |
| **Copy-trade** | A copy bot is a bot with a trader interest, fed by the same `Swap` events (trader, token, side, amounts) — no wallet topic |

Isolation guarantee: bots never consume the WS plane; after P2 they do not consume
Redis for inputs at all. A stalled bot shard accumulates lag on its own consumer
group; relays, sink and state builder do not notice.

---

## 14. Money-Safety Architecture

### 14.1 The state machine (every order: bot and manual)

One Postgres table, `order_intents`, used by bot buys, bot sells (subsuming
`bot_sell_claims`) and manual swaps (replacing Redis `swap:idem`, which fails open
today). Unique key `(owner_id, chain, token, side, intent_epoch)` for bots and
`(user_id, client_order_id)` for manual orders; `intent_epoch` advances only after a
terminal state, so a re-delivered trigger lands on the same row.

```
DECIDED ──► INTENT ──► SIGNED ──► BROADCAST ──► LANDED ──► SETTLED
  (RAM)     (PG row)    (PG: sig,   (PG: attempts,  (chain:     (PG: trade, position,
                        lvbh, tx    rails)          confirmed)   ledger; same txn marks
                        bytes)                                   intent SETTLED)
             │            │            │               │
             ▼            ▼            ▼               ▼
      ABANDONED     EXPIRED_NOT_LANDED        FAILED_ONCHAIN   (terminal states)
      (never signed/  (not found and block height > last_valid_block_height)
       broadcast)
```

**The invariant that answers "did this possibly happen?":** *a transaction is never
broadcast until its signature and `last_valid_block_height` are durably stored.*
Therefore:

| Process dies… | Stored state | On restart, the resolver… | Can it double-execute? |
|---|---|---|---|
| after DECIDED, before INTENT | nothing | nothing to do; the trigger may re-fire → creates the INTENT row normally | no — nothing was sent |
| after INTENT, before signing | INTENT, no signature | marks ABANDONED (nothing can have been broadcast) | no |
| after signing, before the signature is stored | INTENT, no signature | ABANDONED — broadcast is sequenced after the store, so the signed bytes never left the process | no |
| after the signature is stored, before broadcast | SIGNED | treats it exactly like BROADCAST (it may re-broadcast the **same** bytes; the chain accepts a signature once) | no |
| after broadcast, before confirmation | BROADCAST | polls `getSignatureStatuses(sig, searchTransactionHistory)`: found+ok → LANDED; found+err → FAILED_ONCHAIN; not found and block height > `lvbh` → EXPIRED_NOT_LANDED; otherwise keep polling (≤ ~90 s) | no — a new order requires a terminal state and a new `intent_epoch` |
| after confirmation, before Postgres settle | BROADCAST/LANDED | reads the landed tx meta, settles trade/position/ledger from actual amounts in one Postgres transaction | no |
| after settle | SETTLED | nothing | no |

While an intent is non-terminal, every guard (rebuy, per-mint admission, wallet
reservation) treats it as **held**: the bot will not buy that mint again, the
reservation is not released, and the position is shown as `pending`.

### 14.2 Rules

- **Sign-only APIs.** Every signer (local keystore, Privy) is used in sign-only mode so
  the signature exists before any rail sees the bytes. A rail that can only
  sign-and-send is forbidden on the bot path; if one is ever needed, its intents stay
  `UNKNOWN` until matched by scanning the wallet's signatures since the intent time.
- **Multi-rail submission** (RPC, Helius Sender, Jito bundle) sends the *same* signed
  bytes; for bundles, the swap signature is the resolution key.
- **Retry = new intent.** A retry after `EXPIRED_NOT_LANDED` is a new row with a new
  blockhash, created only if the strategy still wants it.
- **Fail closed.** If Postgres is unreachable, no new intent is created, so no new
  order. Sells already depend on a Postgres claim today, so this is not a regression.
- **Resolver cadence:** on boot before any bot task arms, then every 10 s; alert on any
  intent non-terminal for > 5 minutes.
- **Latency cost:** two same-metro Postgres writes before broadcast (Supabase is AWS
  Frankfurt; AKS is Azure Frankfurt) — INFERRED ~2–6 ms against a ~400 ms slot;
  benchmark item §29.

### 14.3 What replay safety is not

An `event_id` does not make an order safe. Only the intent row does: two different
events (a re-delivery, a re-land, a second trade on the same mint) can trigger the
same decision; the unique intent key is what collapses them into one order.

---

## 15. WebSocket Architecture

### 15.1 Kept

Rev 5 is the design of record for the real-time plane and is live in production:
indexer-owned board on a fenced `(epoch, tick)` clock; stateless relays holding one
encoded frame and a ≤ 15 s ring; `/pulse` in a Web Worker; separate Session socket
with per-plane loss contracts; per-session conflating backlog; no Service affinity;
topology spread. WS relays consume **derived state only**, never chain events.

### 15.2 Changed

| Change | When | Why |
|---|---|---|
| Bounded Redis push consumers in st-ws-server | P0 | OOM class (§10) |
| Room frames and user facts get `(epoch, seq)` + 1 s heartbeat carrying the latest seq; bot events get per-user `seq` from the Postgres fact id | P1 | Every plane can tell "quiet" from "dead" and gap from loss |
| Chain as a routing dimension: `/pulse?chains=…`, room ids `{chain}:{address}`, `BK_*` keys chain-prefixed, length-prefixed envelopes | P1 | Two chains in one session (§17.3) |
| Room conflation key `(BK_ROOM, token, kind)` so a candle close is never superseded by a stats tick | P1 | REVIEW, accepted |
| Admission: per-IP/user caps, handshake bucket, 32 KiB inbound, deny guests on `/ws` | P1 | Security; not load |
| Retire st-api's embedded `/ws` and `price:updates` | P1 | Duplicate paths |
| Per-key subscriber index on `/ws` (`room → sessions`, `user → sessions`) | Trigger (§30) | O(events × sessions) → O(events + interested); 41 sessions peak today |
| Per-subscription cadence (`interval=100ms|250ms|1s`) | P2 | Passive tabs at 1 Hz cut bytes ~4× |

### 15.3 Scaling: what breaks, in order

Per-session cost measured on `/pulse`: 0.49 MiB and 0.10 mCPU (REVIEW), ≈ 2,560
sessions per pod at a 1,280 MiB limit. Board plane ≈ 4 frames/s and ~10 kB/s per
session before compression (rev 5 §19); a room viewer adds ~2 kB × 4 Hz ≈ 8 kB/s.

Egress figures are Azure list prices for internet egress; any Azure→Cloudflare routing discount lowers them but not their linear shape (open question 11).

| Concurrent clients | Pods (memory-bound) | Origin egress (board + 1 room, ~18 kB/s/client raw; ~7 kB/s with shared deflate) | Azure internet egress at $0.05–0.087/GB | What breaks first |
|---|---|---|---|---|
| 1 k (≈ 25× today) | 2–3 | 7 MB/s | ~$1–1.6 k/mo | nothing |
| 10 k | 4–6 | 70 MB/s | ~$9–16 k/mo | `/ws` fan-out CPU without the index; egress becomes the largest infra line |
| 100 k | 40 | 0.7 GB/s (5.6 Gbps) | ~$90–160 k/mo | **egress cost** |
| 500 k on one token | 200 | 3.5 GB/s | ~$0.45–0.8 M/mo | egress cost and node NICs |
| 1 M | 400 | 7 GB/s | ~$0.9–1.6 M/mo | not viable from the origin |

**The next bottleneck after CPU is bytes out of the origin, not compute.** Adding
relay pods scales CPU and connections but multiplies egress linearly, so the answer
is not "more pods". It is to move the last fan-out hop inside the CDN, where egress
is not metered per byte to us: the origin sends **one** stream per board group and
per hot room to a Cloudflare Durable Object (or Worker) shard, which fans out to its
connected clients with WebSocket hibernation, speaking the same rev 5 tick/snapshot
protocol. Origin egress becomes O(shards), not O(clients). Combined with per-
subscription cadence and shared compression, that is the path to 500 k viewers on one
token. It is trigger-gated (§30): at today's 41 peak sessions it is not built.

### 15.4 Where each fan-out happens

| Hop | Fan-out | Cost driver |
|---|---|---|
| State builder → Redis | 1 publish per tick per board group; 1 per room per ≤ 250 ms | ticks, not trades |
| Redis → relays | × number of relay pods (each subscribes per chain/plane; per-user channels for bot events) | pods |
| Relay → clients | × interested sessions, one encode per frame | sessions, egress |
| (trigger) Relay → CDN shard → clients | × shards at the origin; × clients inside the CDN | shards |

---

## 16. Hot-Token Architecture

The measured problem is one key with many readers (§4.6: 92 trades/s peak on one
mint, 0.68 % of trades). The design, layer by layer:

| Layer | Mechanism |
|---|---|
| Adapter | Lanes route by `(slot, mint)`; the socket never waits on a lane (byte ring, §7.4); a hot mint cannot stall ingest |
| Log | One partition per key is ample to ~10 k events/s per key; no special casing |
| State builder | O(1) per trade: fixed time buckets for windows, incremental holder-class counters, card diffs coalesced per tick; one hot key costs one owner task's time, not a map-wide walk |
| Room frames | Coalesced per token per 250 ms (exists); tape rows capped per frame with `dropped_n` (exists); room mailbox overflow metered + `resync` (silent today) |
| Relays | One encode per frame; per-key index (trigger); CDN shard tier (trigger) |
| Bots | Interest index: a hot token with 1,000 interested bots costs 1,000 evaluations per frame, not every bot × every frame |
| Launch bursts | Structural events (creates) are never conflated; the board tick carries net diffs, so 50 creates/s change tick *size* (bounded at 3 × 60 cards), not tick *count* |

EVM launchpads may concentrate events on one curve at launch; the same per-key design
holds to the partition's ~10 k/s.

---

## 17. Multi-Chain Architecture

### 17.1 The boundary

| Chain adapter (chain-specific) | Platform (chain-agnostic, keyed `(chain, …)`) |
|---|---|
| Provider transport, reconnect, replay/walk, raw spool | Log topics and partitioning |
| Decoders per venue | State builder: cards, boards, rooms, windows, holders on `ChainEvent` |
| Finality tracking (slot status / head parent-hash / safe-finalized polling); `HeightStatus`, `UndoRange` | `SlotGate`; dead-height eviction; tombstones where a chain needs them |
| `event_id` minting | Dedupe by `event_key` |
| Venue registries (pool books, curve params); per-venue pricing function (registered into the state builder) | ClickHouse family DB + MV ladder; sink |
| Units, decimals discovery, quote-asset detection | Amount representation on the event |
| **Execution:** signer (64- vs 65-byte signatures), router, rails | Order intents, resolver interface, positions, ledgers |

Adapters are per **VM family**, not per chain: `st-adapter-svm` (today's st-indexerd
ingest + decoders), `st-adapter-evm` (Base and Robinhood Chain via `CHAIN=`).

### 17.2 The EVM bridge — ship Robinhood without building a private pipeline

The EVM lane is shipping product now. Blocking it on the log would cost weeks for no
correctness gain; letting it grow a private downstream would cost the multi-chain
goal. DECISION:

**Robinhood may go to production on the current lane (direct ClickHouse writes,
namespaced Redis channels) after four items:**

1. **Retraction:** a socket row whose block is later orphaned is tombstoned
   (`is_deleted=1`, higher `ver`) when the walk or a `newHeads` parent mismatch shows
   its block is not canonical.
2. **Finality:** `safe`/`finalized` heads polled and recorded; `safe_depth` stays the
   walk's lag, not a correctness claim.
3. **Metrics:** Prometheus from day one (walk lag, socket lag, rows, tombstones,
   provider errors, CU/bytes).
4. **Identity:** `(chain, address)` in every key it touches (§17.3).

**And one freeze:** no further chain-private downstream (candles, holder ledgers,
cohort logic) in `st-indexerd-evm`. New downstream features are built in the shared
EVM state builder on `ChainEvent`; the lane's existing `candles.rs`/`holder_ledger.rs`
move there when the lane emits to the log (§28 step 8).

### 17.3 `(chain, address)` identity — the list

| Surface | Today | Change |
|---|---|---|
| Redis channels | chain-namespaced for fan-out channels (`a4c63a36c`); Solana unprefixed | keep; extend to room ids, `BK_*`, `state:{chain}:{token}` |
| WS envelopes | `mint|{json}` split on first `|` | length-prefixed `{chain, address}` header; old framing until FE skew window closes |
| FE caches, routes | bare mint | `/{chain}/token/{address}`; Solana aliases |
| Postgres | no `chain` column in any migration (REVIEW) | additive `chain TEXT NOT NULL DEFAULT 'solana'` on positions, trades, watchlist, tracked wallets, alerts, orders/intents; unique keys include `chain` |
| ClickHouse | `pulse.*` Solana-only; `pulse_evm` chain-first; `wt.*` chain keys (0050) | as designed |
| Bot configs | Solana mint/venue assumptions | `chain` on bot; decisions per chain; execution adapter per VM |

This list gates "two chains in one UI session", not the Robinhood launch itself.

### 17.4 Onboarding a chain (what "add a chain" must mean)

1. `chains.toml` row: id, VM, two providers, finality mapping and depths, block-time hint, venues.
2. Decoders for its launchpads emitting canonical bodies, with golden-vector tests.
3. `rpk topic create evt.{chain}.v1 ctl.{chain}.v1 evt.{chain}.backfill.v1`.
4. Deploy instances of existing binaries with `CHAIN=`: adapter, `ch-sink`, state builder, `st-botd-live/paper` shard.
5. Rows land in the VM family database with `chain` set.
6. FE chain registry row.
7. Execution adapter — a separate track; the data platform does not wait for it.

Anything else that must change to add a chain is a design defect.

---

## 18. Multi-Region Architecture

### 18.1 Locality, decided per concern

| Concern | Where it belongs | Why |
|---|---|---|
| Chain ingestion | **Home region per chain**, next to the provider/leaders (Solana: Frankfurt — ~26 % of leader slots and ~67 % of stake in Europe per the 2026-08-31 measurement) | A second ingest region duplicates a ~$900–1,300/mo feed for worse data |
| Log, state builder, ClickHouse, bots, Postgres, money primitives | Home region | Single writer; money never leaves home |
| Execution | Home region, near the leader/sequencer | Latency that matters is to the block producer, not the user |
| WebSocket termination | Home now; **edge** relays or CDN shards on trigger | User RTT |
| API | Home now; read-only edge replicas on trigger; mutations always proxied home | Split idempotency = double spend |
| Global control plane | Cloudflare (DNS, geo-steering, hostnames per region), the FE chain/region registry | Static; no service discovery layer for four services |

### 18.2 The minimum to build today

**One region.** No edge region, no stretched log, no replicated Redis, no ClickHouse
replica. The first step when the gate fires (§30: non-EU cohort p75 time-to-first-
board > 300 ms *after* the Cloudflare Pro routing fix and cached terminal snapshots)
is a CDN broadcast shard for the board plane — no new region, no new Redis, no egress
growth. A full edge region (relay sink → independent local Redis → relays →
read-only st-api) comes only if rooms and user facts also need locality. The relay
sink consumes a mirror of derived frames (NATS leaf/mirror or Redpanda Connect;
decided then), ~40–100 KB/s per region; `evt.*` never leaves home.

### 18.3 Failure

Edge region dies → Cloudflare re-steers; clients resume with cursors. Home region of
chain X dies → chain X is down (boards `STALE` visibly, bots halt with no double-
execution risk thanks to §14), other chains unaffected if homed elsewhere. A second
ingest region per chain is an HA investment for P3, not a scaling one.

---

## 19. Reorg / Finality Model

### 19.1 Per-chain mapping

| Chain | Provisional | Confirmed (gate default) | Final | Death signal | Tail depth |
|---|---|---|---|---|---|
| Solana (pre-Alpenglow) | `processed` | `confirmed` (66 %+ stake voted — EXT) | `finalized` (+31 confirmed blocks — EXT) | `SLOT_DEAD`; or a confirmed descendant whose parent chain skips the slot | 1–2 slots typical to confirm; ≤ 32 to finalize |
| Solana (Alpenglow, activation from 2026-09-28 — EXT) | as provided | notarized/finalized mapping, **re-verified against the SDK before activation** | finalized (~150 ms target) | as provided | a handful of slots; gate becomes almost free |
| Base (OP stack) | Flashblocks / `unsafe` head | `unsafe` + N blocks (default N = 10 ≈ 20 s) | L1 `finalized` | `newHeads` parent-hash mismatch; `removed: true` | minutes for `safe` |
| Robinhood Chain (Arbitrum Orbit) | sequencer feed | head − 8 blocks (today's `safe_depth`), configurable | assertion confirmed on L1 | parent-hash mismatch | measure (UNKNOWN) |

Depths are **runtime configuration per chain**, not code.

### 19.2 Propagation

| Consumer | Behaviour on a dead height / undo range |
|---|---|
| ClickHouse sink (Solana) | never saw it (confirmed view) |
| ClickHouse sink (EVM) | tombstones for `UndoRange` deeper than N; bucket rebuild by runbook |
| Notifications, analytics, wallet writer | never saw it (confirmed view) |
| State builder | latest-wins fields restored to `last_confirmed` if sourced from the dead height; additive deltas discarded; structural cards evicted; affected cards' versions bumped; diffs carry `corrected: true` |
| Bots | critical lane: `position_review` for held tokens; no auto-reversal; pending discovery triggers for that height dropped |
| WS clients | `provisional` marker on cards whose latest change is unconfirmed; `corrected` flash after eviction |

### 19.3 The 20-minute provider window

LaserStream carries fork semantics for ~20 minutes and serves finalized-only beyond
(EXT). Consequences: (a) any adapter gap longer than ~20 minutes is recovered from
finalized data only — correct by construction, all events `FINAL`; (b) heights that
were `UNKNOWN` when the adapter went down are resolved against the finalized replay on
return (present → `CONFIRMED`, absent → `DEAD`).

### 19.4 Beyond the gate: `CorrectionRange`

A rollback of a confirmed Solana slot, or an EVM reorg deeper than N: the adapter
emits `UndoRange` on `ctl` and pages. Runbook: tombstone the affected fact rows,
rebuild the affected MV buckets from the fact table, replay the range into the state
builder. Not automated until it has happened once.

### 19.5 Measuring the fork rate (open until measured)

The fork-out rate at `processed` for our venues is **unmeasured** (§4.1: J7's first
run is miscalibrated). Migration step 2 counts `DEAD` and not-ancestor slots per day from the
slot tracker — the number that sizes provisional-card flicker and validates the gate.

---

## 20. Replay / Backfill Model

### 20.1 Two paths, never mixed

- **Live:** adapter → `evt.{chain}.v1`, provisional → confirmed → final markers.
- **Backfill:** a job → `evt.{chain}.backfill.v1`, **final only**, sourced from
  LaserStream `from_slot` beyond 20 min (finalized-only by the provider), `eth_getLogs`,
  Old Faithful / `jetstreamer` for deep Solana history (REVIEW), or the nightly
  finalized Parquet export. Consumed by the sink (with the R12 pre-existence probe)
  and by a rebuild-mode state builder. Live bots and relays never subscribe to it.

### 20.2 Operations enabled without stopping the platform

| Operation | How |
|---|---|
| Add a protocol / fix a parser bug | Shadow adapter with the new decoder over the affected range → backfill topic → sink writes rows with a higher `ver`; affected MV buckets rebuilt; live adapter picks up the decoder on deploy |
| Rebuild derived state | New state builder from an empty checkpoint against `evt.{chain}.v1` from the earliest offset (7 d) plus the backfill topic for older ranges; promote when caught up |
| Rebuild ClickHouse | New table + new sink group from offset 0 + backfill for older ranges + one-time copy; cut reads over table by table |
| Consumer bug, 48 h replay | Reset the group to a timestamp; the sink is idempotent (dedup token + key); the state builder rebuilds from checkpoint; bots are **not** replayed (live edge + snapshot) |
| Outage recovery | Adapter resubscribes from its last height within the provider window; beyond it the backfill job fills `[last, resume)` as final and `UNKNOWN` heights are resolved (§19.3) |

### 20.3 Replay targets

Sink ≥ 50 k rows/s per instance (7 days ≈ 140 M rows in < 1 h); state builder
≥ 20 k events/s per core (REVIEW estimate, benchmark §29); checkpoint every 60 s so a
boot replays ≤ 1 minute.

---

## 21. Failure Model

"Loss" means facts lost, not latency. Target state = after P2.

| # | Scenario | Today | Target: what survives · recovery · loss · time |
|---|---|---|---|
| 1 | Solana indexer (adapter) dies | Boards freeze; restart resumes from `from_slot` (PR-06b); CH rows filtered, **card folds double-count** | Log and consumers idle; standby adapter takes the lease, resubscribes from its last height; dedupe window drops overlap; `UNKNOWN` heights resolved · **0 loss** · seconds–minutes |
| 2 | Base/Robinhood adapter 30 min behind | (lane) walk catches up; socket rows unretracted | Walk emits final/confirmed events in a burst; consumers lag then catch up; bots resume at live edge · **0 loss** · walk speed |
| 3 | Redis unavailable | Indexer lease lost → `exit(70)`; WS dark; bot inputs gone; `swap:idem` fails open | Adapter, log, sink, state builder continue; lease loss stops publishing, not the process; relays `STALE` → snapshot on return; money paths fail closed (no wallet headroom) · **0 loss** · Redis restart time |
| 4 | Log loses one broker | n/a | RF=3 leader election; producers retry · **0 loss** · seconds. Two brokers down: producers spool to disk, consumers pause · 0 loss up to spool size |
| 5 | ClickHouse unavailable | 3 retries then drop to healer (321 errors / 30 d) | Sink lags; resumes from offset · **0 loss** within 7 d · lag only |
| 6 | One WebSocket region disappears | n/a (single region) | CF re-steers; clients resume with cursors or snapshot · 0 loss · reconnect |
| 7 | Bot consumer stops acknowledging | Pub/Sub frames lost | Lag on its own group only; alert at 2 s; on recovery resumes at live edge; open intents resolved · 0 money loss |
| 8 | One token at 100× traffic | Lane may block the socket at ~20× load; per-mint window ring grows unbounded | Socket never blocks; O(1) per trade; room frames coalesced; relays one encode · degraded freshness on that room only |
| 9 | Provider sends duplicates | Folded twice into cards and MVs | Adapter window drops; consumers dedupe by `event_key` · 0 double count |
| 10 | Reorg | Forked trades permanent | §19.2 · corrected within one tick |
| 11 | Network partition between regions | n/a | Edge `STALE`; money never at the edge |
| 12 | Bad deploy emits malformed events | Consumers mis-parse hand-mirrored JSON | Schema registry CI check; sink quarantines undecodable records to a DLQ with offsets; rollback fences the bad producer epoch; replay the range |
| 13 | Incompatible schema migration | Break | Blocked in CI; `v2` topic + dual-produce if intended |
| 14 | Consumer bug, replay 48 h | Impossible | §20.2 |
| 15 | Bot process dies mid-buy | **Possible double buy + orphaned position** (§4.3) | Resolver settles every open intent before arming · **0 double execution** |
| 16 | Provider outage (2026-09-02 class) | 28 min dead feed, manual restarts | LaserStream region failover (proposal exists); second provider as a second adapter instance with its own producer epoch, consumers dedupe · outage ≈ failover time |
| 17 | Postgres unavailable | Sells blocked (claims), buys proceed unguarded | No new intents: buys and sells refuse (fail closed); market data unaffected |

---

## 22. Backpressure Model

| Stage | Policy under 10× |
|---|---|
| Provider → adapter | Read unconditionally into a byte ring; decode sized vertically; ring full → shed to `CoverageGap` + backfill, never block the socket |
| Adapter → log | Async producer, byte-bounded; disk spool; pages at 50 % |
| Log → consumers | Pull; lag is per group. Sink: larger batches. State builder: it is the conflation point. Bots: critical lane first; discovery latest-wins per token; `min_commitment` honoured |
| State builder → Redis | Fixed-cadence ticks of net diffs; a burst changes tick size, not count |
| Redis → relays | Bounded push sender; overflow = drop + counter + `resync`; readiness drops when ingest lags > 5 s |
| Relay → client | Latest-wins per key, bounded reliable lane, kick; per-subscription cadence |
| Priorities | structural facts > money facts > state > tape > scorecards. Sampling only in tape and bot discovery. Dropping only at relay per-session caps and bounded ingress, always metered |

---

## 23. Observability

The platform's observability is its strongest layer. Additions required before each
new plane carries money or production traffic:

| Plane | Metrics | Alert |
|---|---|---|
| Adapter | `adapter_dedupe_dropped_total{chain,cause}`, `adapter_relanded_total`, `height_status_total{chain,status}`, `gate_unknown_heights`, `adapter_ring_bytes`, `coverage_gap_total`, `producer_epoch` | ring > 80 %; any gap; `UNKNOWN` > 60 s; epoch change |
| SlotGate (every consumer) | `gate_buffered_events`, `gate_tail_heights`, `gate_released_total{mode}`, `gate_discarded_total` | tail overflow |
| Log | per-group lag (events and seconds), under-replicated partitions, disk %, produce p99 | bot lag > 2 s; sink lag > 60 s; state lag > 1 s; ISR shrink; disk > 60 % |
| Sink | rows/s, dedup hits, R12 probe drops, DLQ count, commit age | DLQ > 0; commit age > 60 s |
| State builder | apply lag (block time → applied), evictions on `DEAD`, checkpoint age, standby lag, provisional card count | apply lag p99 > 1 s; checkpoint age > 120 s |
| Money | intents by state, non-terminal age, resolver outcomes, `EXPIRED_NOT_LANDED` rate | non-terminal > 5 min; resolver error |
| Bots | per-lane wait p99, interest-index size, events lagged (should be 0 class-blind), paper/live CPU split | critical wait p99 > 50 ms |
| Relays | sessions per pod, fan-out CPU share, push-sender drops, egress bytes by plane | fan-out CPU > 30 %; egress budget |
| Correctness parity | log events vs fact rows per height; sampled card counters vs fact-table folds; `DEAD` count vs provider slot statuses; J7 recalibrated | divergence > 0.01 % |
| Cost | Helius credits by lane (exists), broker disk growth, egress by plane/region, provider CU | plan > 90 % by day 20 |

J7 (finalized recount) is kept and **recalibrated** before its numbers are used (P1):
align its replay filter with the live filter set, and compare signatures only for
venues both paths decode.

---

## 24. Cost Model

### 24.1 Today (PROD / REVIEW)

| Driver | Value |
|---|---|
| Helius | 211–212 M / 200 M credits this cycle (≈ 106 %); LaserStream ≈ 67 % of credits; 13 TB/mo uncompressed stream (billed compressed, ~3.2× less) |
| Azure compute (list) | ≈ $1.4 k/mo across apparm ×2, botdf4, chpoole4 ×2, dataarm8, obsd4, staging |
| ClickHouse storage | P20 $80.54/mo; Blob cold tier ~$5–30/mo after the July fixes |
| Egress | ~0 (single region, 41 peak sessions) |

### 24.2 Incremental spend of this architecture

| Item | $/mo | When |
|---|---|---|
| Paper bot deployment (D4ps arm64 node or shared node headroom) | 0–123 | P0 |
| 3 Redpanda brokers (3 × D4ps + NVMe/Premium disks) | 600–815 (REVIEW, Azure list) | P2 (1 broker, shadow: 0–245) |
| State-builder standby (P2) | ~123 | P2 |
| Robinhood/Base provider firehose (QuickNode/Chainstack tier; Alchemy WSS only for targeted subs — bandwidth-priced) | 200–450 per EVM chain (REVIEW) | with the chain |
| CDN broadcast shards (trigger) | usage-priced; replaces O(clients) origin egress | trigger |

### 24.3 Where a 10× overrun would come from, and the control

1. **Client egress** (§15.3) — the largest future line; controlled by cadence,
   shared compression and the CDN shard tier before 10 k concurrent.
2. **Duplicated provider feeds** per region/environment — one subscription per chain;
   derived-frame mirrors only.
3. **Alchemy WSS as a firehose** — never.
4. **Log retention creep** — 7 days on disk, full stop; history lives in ClickHouse.
5. **ClickHouse cold-tier operations** — keep the July discipline.
6. **Paper bots on the x86 money node** — moved in P0.

---

## 25. Industry / Competitor Validation

Research is the review's (§6–§7 there, sources §35 here); the decision-driving
technical facts were re-fetched for this document (EXT). Competitor facts were **not**
re-verified here and keep the review's CONFIRMED/INFERRED tags.

### 25.1 Principles that recur in mature systems, and whether they apply

| Principle | Where it appears | Applies to us? | How |
|---|---|---|---|
| A sequenced, fork-aware fact log with consumer-owned cursors | Firehose (NEW/UNDO/IRREVERSIBLE), Goldsky (changelog + `is_deleted`), reth ExEx, Aeron/LMAX | **Yes** | L1 + height markers + `SlotGate` |
| Read at `confirmed` unless you need processed | Solana docs (EXT) | **Yes, per consumer** | confirmed view for storage and notifications; provisional for UI and bots only |
| Reversible tail per chain, depth as a parameter | graph-node, Envio `max_reorg_depth`, LaserStream 20-min ring | **Yes** | §19 depths are config |
| Side effects are not rolled back — make them idempotent or gate them | Envio, SQD, Ponder docs (REVIEW) | **Yes, critical** | order intents (§14) |
| Snapshot + absolute-value deltas; per-key seq + epoch; heartbeat carries latest seq | Coinbase, Binance, Kraken, MoldUDP64, Centrifugo | **Yes** | rev 5 board; extended to rooms, user facts, bot events |
| Conflate state at a cadence; never conflate facts | Binance `@100ms`, Refinitiv Trade Safe | **Yes** | board/rooms conflate; log never |
| Idempotent orders by client id | Binance `clientOrderId`, Coinbase idempotency key | **Yes** | `order_intents` unique keys |
| Bus in its own failure domain, RF=3 | Coinbase 2026-05-07 postmortem (REVIEW); Redpanda docs (EXT) | **Yes** | 3 brokers across AZs |
| Serialize once, fan out by byte copy; one owner per hot key | Discord, Phoenix, rev 5 | **Yes** | relays + per-key index |
| Home region + edge sockets; no multi-region market-data bus | Slack, exchanges | **Yes** | §18 |
| Stream processor (Flink) between log and sinks | Goldsky | **No** | the state builder *is* the processor, in Rust |
| Kafka Connect / ClickPipes sinks | Goldsky, ClickHouse Cloud | **No** | Rust sink with dedup tokens |

### 25.2 What a GMGN/Axiom-class product requires, and whether we will have it

| Required capability (derived; REVIEW §7.3) | Status after this plan |
|---|---|
| Venue adapters per chain, < 500 ms lifecycle events | Adapter per VM; creates are structural, provisional, un-conflated |
| Room-keyed pub/sub, compute-once hot-key broadcast | Rev 5 rooms + per-key index + CDN shard tier on trigger |
| Region-local socket termination, sequencing at home | Home region now; CDN shards/edge on trigger |
| Full trade retention per token; incremental candles | ClickHouse + MV ladder, confirmed view |
| Near-line wallet classification joined onto the hot path | Existing reconcilers, moved behind the single-writer queue |
| Per-wallet subscription index | Bot interest index (trader → copy bots); WS `user`/`wallet` keys |
| Multi-rail submission next to the leader | Existing rails; bots at home |
| Chain onboarding in weeks | §17.4 |
| Reorg handling | No competitor documents it (REVIEW, UNKNOWN); we will have explicit provisional/corrected markers |

---

## 26. Technology Decision Matrix

| Component | Choice | Why this | Why not the alternatives |
|---|---|---|---|
| Durable fact log | Redpanda Community 3 × RF3 behind an `EventLog` trait | automatic partition assignment for groups; `rdkafka`; low ops | Kafka: JVM weight · NATS: manual partition assignment, 0.x client (edge choice) · Redis Streams: RAM-bound, lossy failover · Event Hubs: fallback · Pulsar: three tiers · direct gRPC: replay and isolation become app code |
| Real-time plane | Redis Pub/Sub in-region (bounded clients) | 0.25 cores; loss-with-repair contracts live | a log: hop + rebalances for durability nobody consumes |
| Consumer-side finality | `SlotGate` library | one implementation of fork semantics; three consumers never see forks | per-consumer UNDO handling (review) · per-event `Retract` (rev 1) |
| Serialization | Protobuf on the log; JSON board; msgpack rooms | typed evolution across Rust + Python | JSON: drift · FlatBuffers: decode is not the bottleneck |
| Historical store | ClickHouse, one cluster per home region, DB per VM family | proven here; dedup tokens; tiering | per-chain clusters · Postgres |
| Current state | State builder RAM + redb checkpoint; Redis scalar hash | single writer; rebuildable | Redis as the store (today's coupling) |
| Money | Postgres `order_intents` + resolver | strong consistency; unique keys; same metro | Redis `swap:idem` (fails open) · the bus |
| Edge mirror (trigger) | NATS leaf/mirror or Redpanda Connect | tens of KB/s; interest-filterable | Redis replica: ships everything |
| Hot-room / mass fan-out (trigger) | CDN broadcast shards (Cloudflare Durable Objects/Workers) | origin egress O(shards) | more pods: egress grows linearly |

## 27. Alternatives Rejected

| Alternative | Why rejected |
|---|---|
| Status quo + Redis Streams | Fixes nothing about correctness; RAM-bound replay; Redis stays bus + disk + lock |
| Kafka/Redpanda for everything including WS | Events ≠ state; relays as group members; broker incidents become client incidents |
| Rev 1 as written | Records the fold's errors durably; unsafe bot replay; single broker |
| Review as written | Correct foundation, but more machinery than needed: per-consumer UNDO + MV bucket repair (replaced by `SlotGate`), durable bot-events topic (replaced by Postgres-first facts), bot cursor replay (replaced by live-edge resume) |
| Per-chain full pipelines (EVM lane's trajectory) | N × downstream; fails weeks-per-chain onboarding |
| Regional ingestion + global aggregation | Duplicated feeds for worse data; money is single-writer |
| Object-storage Kafka (WarpStream/AutoMQ) | 400–900 ms p99 (REVIEW) disqualifies the hot path |
| Log at `confirmed` only (no provisional stream) | Simplest possible, but adds 0.4–0.8 s to discovery and bot triggers; rejected for those two consumers only — which is exactly what `SlotGate` modes express |
| Durable log before correctness | Makes duplicates and forks permanent |

---

## 28. Migration Plan

No big bang. Each step is flag-gated, validated by a parity or fault-injection gate,
observable, and reversible until step 11. Durations assume 2–3 platform engineers.

### 28.1 Dependency graph

```
 P0 (independent, parallel)                         P1                                   P2
 ┌──────────────────────────────┐
 │0.1 order intents + resolver  │───────────────────────────────────────────────┐
 │0.2 classify-at-emission,     │                                               │
 │    money facts PG-first      │                                               │
 │0.3 paper/live split          │───────────────────────────────────────────────┤
 │0.4 card-fold gate + sig dedupe│──► 1 st-events: ChainEvent, event_id, SlotGate│
 │0.5 CH backup restore + drill │        │                                      │
 │0.6 bounded Redis push clients│        ▼                                      ▼
 │0.7 resume-planner horizon bug│    2 Solana slot tracker + markers ──► 6 log (shadow → 3 brokers)
 └──────────────────────────────┘        │  (+ fork-rate measurement)        │      │
                                         ▼                                   │      ├──► 7 ClickHouse sink (confirmed view), trades_v2
                                     3 field-class apply, single-writer,     │      ├──► 8 EVM on the log + shared EVM state builder ◄── 4
                                       socket never blocks ──────────────────┘      ├──► 9 state builder out-of-process, checkpoint off Redis
 4 EVM production readiness + downstream freeze (parallel) ─────────────────────────┤
 5 (chain,address) identity + WS hygiene (parallel) ─── gate: two chains in one UI  └──► 10 bots on the log (needs 0.1–0.3)
                                                                                           │
                                                                                           ▼
                                                                                   11 legacy removal
```

### 28.2 Steps

| Step | Prerequisite | Change | Validation gate | Metrics | Rollback | Risk | Downtime |
|---|---|---|---|---|---|---|---|
| **0.1** Order intents | — | `order_intents` table; bot buy path INTENT → sign → store sig + `lvbh` → broadcast; boot + 10 s resolver; then sells (subsume `bot_sell_claims`), then manual swaps (replace `swap:idem`) | Staging fault injection: `kill -9` at each arrow of §14.1, 100 trials each → 0 duplicate orders, 0 orphaned positions; prod shadow: intents written for 7 d with parity to `bot_trades` | intents by state, non-terminal age | `ORDER_INTENTS=off` (table is additive) | Medium (money path) | one botd rollout |
| **0.2** Bot event classes | — | Classify at emission; per-class channels; money facts written to Postgres before push (rev 5 P3 pattern); scorecards throttled ≤ 1 Hz per bot | Class-blind `botd_events_lagged_total` → 0; notification rows = `bot_trades` rows per day | lagged, dropped by class | revert | Low | rolling |
| **0.3** Paper/live split | — | `st-botd-paper` deployment on arm64; bot ownership by `paper_mode`; each process refuses the other kind at spawn; `botcmd` routed by kind | Live botd CPU ↓ ≥ 50 %; 0 bots running in both | CPU by deployment, bot counts | scale paper to 0, live accepts both | Low–medium | one rollout each |
| **0.4** Card-fold gate | — | `admit_card_edge` on venue trade folds inside the resume band; signature-keyed dedupe window before additive folds | Deploy-window parity: card tx counts vs `pulse.trades` per mint in the band = 0 drift | `adapter_dedupe_dropped_total` | flag | Low | none |
| **0.5** ClickHouse DR | — | Restore the backup sidecar on the StatefulSet; restore drill into a scratch instance | Restore succeeds; row counts match | backup age | — | Low | none |
| **0.6** Bounded Pub/Sub | — | redis-rs ≥ 1.x; 13 `get_async_pubsub` sites → RESP3 push + bounded sender | 24 h soak with a 5× publish burst: RSS flat; drops metered | `redis_push_dropped_total` | per service | Medium (library) | rolling |
| **0.7** Resume horizon bug | — | Explain and fix the 2026-09-09 episode (a `from_slot` ~2.75 M slots past the horizon, 74 retries) | Unit test on `plan_next` with a stale anchor | — | — | Low | none |
| **1** Event contract | — | `st-events` crate: `ChainEvent` proto, `event_id` from instruction path (retires the 14000 collision), `event_key`, partitioner (`partition.rs`), `SlotGate`, `EventLog` trait | Golden vectors; gate determinism property test (replay → identical releases) | — | — | Low | none |
| **2** Slot tracker | 1 | Slot-status subscription (`filter_by_commitment=false`); tail map; `CONFIRMED`/`DEAD`/not-ancestor/`UNKNOWN` markers in process; **daily fork-rate report** | Markers for 100 % of slots over 7 d; `DEAD` count reconciled against a finalized replay | `height_status_total`, `gate_unknown_heights` | flag | Low | none |
| **3** Field-class apply | 2 | Registry consumes the in-process gate: latest-wins provisional, additive at confirmed, structural evict on `DEAD`; reconcilers through the single-writer queue; byte-ring socket reader + `CoverageGap` | 7-day shadow registry vs live: counters equal to confirmed-trade folds from ClickHouse; `board_shadow` parity; induced reconnect → 0 over-count | apply lag, evictions, provisional cards | `STATE_APPLY=legacy` | **High** (core fold) | none (shadow) |
| **4** EVM readiness | — | Retraction of orphaned socket rows, safe/finalized recording, Prometheus metrics, `(chain, address)` keys; freeze chain-private downstream | Robinhood soak in `testing` 7 d: log vs `eth_getLogs` parity per 1 k-block range; induced reconnect → 0 unretracted orphans | walk lag, tombstones | — | Medium | none |
| **5** Identity + WS hygiene | — | Postgres `chain` columns (additive, default `solana`), WS length-prefixed envelopes, FE routes, `BK_*`/room ids; admission control; room conflation key; retire st-api `/ws` and `price:updates` | FE/BE skew tests both directions; Solana channel names byte-identical (existing test) | `ws_rejected_total` | per change | Medium (breadth) | none |
| **6** Log | 1–3 | Redpanda (1 broker shadow, then 3 × RF3); adapter dual-emits at the decoder behind `EVT_LOG=1`; shadow consumer writes `event_offsets` | 7 d: confirmed-view events vs `pulse.trades` rows per slot = 100 %; broker kill → 0 loss | produce p99, group lag, ISR | `EVT_LOG=0` | Low | none |
| **7** ClickHouse sink | 6 (3 brokers) | `ch-sink-solana` (confirmed view) → `pulse_shadow.trades_v2` + one-time copy; parity; `CH_WRITER=log`; MVs fed by the sink; direct writer kept one release | `consistency_parity` 0 diff 7 d; ClickHouse stopped 10 min → 0 lost rows | sink lag, DLQ, R12 drops | `CH_WRITER=direct` | Medium | none |
| **8** EVM on the log | 4, 6 | Lane emits `ChainEvent` (walk-as-truth kept); `ch-sink-evm`; shared EVM state builder takes over candles/holders; `evm-api` → `/{chain}/…` serving | Parity with the direct-write lane 7 d | as step 4 + sink | per-chain flag | Medium | none |
| **9** Fold out-of-process | 3, 6, 7 | `st-state-solana` consumes the log; redb checkpoint + standby; `state:{chain}:{token}` hash; `registry:snapshot` deleted; lease loss stops publishing, not the process | Inline vs consumer `board_shadow` parity 7 d; Redis killed 5 min → ingest flat, boards `STALE` then converge; leader kill → standby ≤ 10 s | apply lag, checkpoint age, standby lag | `STATE_SOURCE=inline` | **High** | none (dual path) |
| **10** Bots on the log | 0.1–0.3, 6 | Paper consumes `evt.solana.v1` first, then live (`BOT_INPUT=log`), live-edge start + snapshot, interest index, two lanes, fenced lease | Decision parity vs Pub/Sub input 7 d on paper; latency log→decision p99 < 20 ms; 0 duplicate intents | lane waits, group lag | `BOT_INPUT=pubsub` | High (live money) | none |
| **11** Legacy removal | 7, 9, 10 + one release | Delete `signals:trades`, the direct writer, `registry:*`, dead channels; tee only for scheduled parser CI behind mTLS | — | — | irreversible | Low | none |
| **12+** Trigger-gated | §30 | `/ws` index, CDN shards, edge region, CH shard 2, bot shards, second ingest region | per gate | per gate | per gate | — | — |

Why this order (validated against the review's): money safety (0.1–0.3) is first
because it is exploitable today without any new component; correctness (0.4, 1–3)
precedes durability (6) so the log records true facts; ClickHouse (7) is the first
consumer because it has the clearest parity oracle and the largest current loss
mode; the fold moves out of process (9) only after the sink proves the log; bots move
last (10) because they carry money and gain least from the log. The review's order is
the same except that it put the log before the fold's field-class change and treated
bot replay as a goal; both are corrected here.

---

## 29. Benchmark Plan

Workload generator: a 24 h tee capture (raw `SubscribeUpdate`s, including a launch
burst) replayed through a staging adapter at 1×/10×/100× wall speed; synthetic events
only for hot-key and fan-out tests. Passing criteria: the 10× column for Solana
alone; the 100× column for the platform across five chains (1000× is a design review:
it cannot come from one chain).

| Area | Metric | Method | Today (PROD) | 10× pass | 100× pass |
|---|---|---|---|---|---|
| Ingestion | events/s per decode core | offline replay of the capture | p50 526/s, peak 1,279/s total (REVIEW) | 13 k/s, lag p99 ≤ 2.5 s | 130 k/s across chains |
| | duplicate rate after the window | inject SDK-style 31-slot rewinds every 60 s | unguarded | 0 additive double counts | 0 |
| | reorg handling | inject `DEAD` for 1 % of slots | none | all four consumers correct within 1 tick | same |
| | confirmation gate latency | processed → confirmed release p50/p99 | — | ≤ 0.8 s / ≤ 1.5 s (pre-Alpenglow) | same |
| Event log | produce p99 (`acks=all`) | producer metrics | — | < 20 ms | < 20 ms |
| | consume lag under a 60 s 10× burst | replayed burst | — | recovers < 30 s | < 60 s with 2× instances |
| | replay speed | reset a group 24 h | — | sink ≥ 50 k rows/s; builder ≥ 20 k ev/s/core | same |
| | broker failure | kill 1 broker | — | 0 loss, < 10 s disruption | same |
| ClickHouse | insert rows/s per sink instance | sink with 50 k-row batches | ~230/s avg | 2.3 k/s sustained, merge CPU < 60 % | shard gate evaluated |
| | query p95 per-token history (trades_v2) | fixed query set | slot-first scans | < 200 ms | < 500 ms |
| | storage growth | 30-day projection | ~2.85 GiB/day | < 30 GiB/day | shard/tier plan |
| Bots | decisions/s, interested ratio | paper shard, synthetic bots 1 k/10 k | ~90 k evals/s at 446 bots (REVIEW) | O(interested) with index | same |
| | decision p99 log→intent | tracing | — | < 20 ms | < 20 ms |
| | double-execution rate | fault injection at every §14.1 arrow | possible | **0** | **0** |
| | intent write overhead | Postgres RTT from botd | INFERRED 2–6 ms | < 10 ms p99 | < 10 ms |
| | class-blind event loss | `botd_events_lagged_total` | 37.9 % | 0 | 0 |
| WebSockets | sessions per pod | `st-bench` synthetic clients | 2,560 (memory model) | 2,560 at < 70 % CPU | index built |
| | fan-out CPU per frame at 1 k/10 k sessions | profile | O(sessions) walk | O(interested) after index | same |
| | hot room: 10 k/50 k viewers on one room | synthetic | untested | p99 frame age < 1 s | CDN shard test |
| | egress bytes/session/s by plane | `ws_egress_bytes_total` | ~18 kB/s raw | ≤ 7 kB/s with compression + cadence | ≤ 3 kB/s passive |
| Failure | indexer restart, broker restart, Redis restart, ClickHouse restart, bot restart, WS fleet restart, provider failure, partition, reorg, duplicates | chaos jobs in staging, each ending with the §23 parity checks green | — | §21 target column holds | same |

---

## 30. Scaling Gates

"Scale when necessary" is not a policy. These are the triggers; each is an alert rule.

| Action | Trigger (any, sustained 1 h unless stated) |
|---|---|
| Build the `/ws` per-key subscriber index | > 300 sessions on any pod, or fan-out CPU > 30 % of a pod |
| Add WS relay pods | sessions > 2,000 per pod, or pod CPU > 60 % (HPA on sessions, not CPU) |
| CDN broadcast shards for the board plane | client egress > 50 MB/s sustained, or a single room > 10 k viewers, or non-EU p75 time-to-first-board > 300 ms after CDN fixes |
| Full edge region | CDN shards deployed **and** non-EU p75 room/user-fact latency > 300 ms |
| Add a live bot shard (by user) | live bots > 500, or critical-lane wait p99 > 50 ms, or live botd CPU > 70 % of limit |
| Add paper replicas | paper CPU > 80 % of limit |
| Add Redpanda brokers / NVMe | disk > 60 % at 7 d retention, or produce p99 > 20 ms, or > 1,000 partition replicas per broker |
| New `v2` topic with more partitions | a consumer group at max instances (= partitions) still lags > 2 s |
| ClickHouse shard 2 (same cluster) | merge CPU > 60 % for 6 h, or parts > 50 % of `parts_to_throw_insert`, or insert p99 > 2 s, or disk > 70 % |
| ClickHouse Keeper + replica | an edge needs local history reads, or required RPO < the log's 7 d |
| Shard the state builder (by partition range) | apply lag p99 > 1 s, or cards > 3 M, or RSS > 70 % of the node |
| Shard Redis Pub/Sub (by chain) | > 100 k msg/s per instance, or Redis CPU > 50 % of a core |
| Second ingest region for a chain | a provider/region outage > 15 min occurs again after LaserStream region failover is built |
| Second provider for a chain | any provider outage > 10 min, or plan > 90 % by day 20 twice |

---

## 31. Final Architecture Diagram

### 31.1 High level

```
                   CHAINS:   Solana                    Base                     Robinhood Chain               (future)
                               │ LaserStream (fra)       │ QuickNode/Chainstack    │ Alchemy + second provider
                               ▼                         ▼                         ▼
 ┌──────────────────── HOME REGION (per chain; Solana = Frankfurt) ────────────────────────────────────────────────────────┐
 │  st-adapter-svm                          st-adapter-evm (CHAIN=base | robinhood)                                        │
 │   byte ring · slot tracker · decoders     WSS logs+newHeads · eth_getLogs walk = truth · head tracker · decoders         │
 │   event_id · dedupe window                event_id · UndoRange · raw spool (7 d)                                        │
 │        │  ChainEvent + HeightStatus markers  (in-process gate in P1; producer in P2)                                    │
 │        ▼                                                                                                                │
 │  ╔═ Redpanda 3×RF3 (P2) ══ evt.{chain}.v1 · ctl.{chain}.v1 · evt.{chain}.backfill.v1 ═════════════════════════════╗   │
 │  ╚══════╤════════════════════════╤═════════════════════════════╤════════════════════════════╤═════════════════════╝   │
 │         │ SlotGate::confirmed     │ SlotGate::provisional       │ SlotGate::provisional      │ confirmed              │
 │         ▼                         ▼                             ▼                            ▼                        │
 │   ch-sink-{chain}          state-{chain} (leader+standby)   st-botd-live / st-botd-paper   wallet writer            │
 │   dedup token · R12        field-class apply · version      interest index · 2 lanes       (tracked wallets)        │
 │         │                  checkpoint (redb)                 intents → sign → store → send                          │
 │         ▼                         │           │              resolver                                               │
 │   ClickHouse               Redis Pub/Sub   state:{c}:{t}         │                                                  │
 │   pulse · pulse_evm · wt   board/rooms     scalar hash           ▼                                                  │
 │         │                  bots:events:{u}     │           Postgres: order_intents · trades · positions · ledgers    │
 │         │                         ▼            │           (money facts written first, then pushed)                  │
 │         │                  st-ws-server ×N ◄───┘                                                                     │
 │         │                   /pulse · /ws  ──────────────────────────────────────────────► clients (Cloudflare)       │
 │         └──────────────► st-api (RW) · serving /{chain}/pulse|terminal ◄──────────────────── clients                  │
 └───────────────────────────────────────────────────────────┬─────────────────────────────────────────────────────────┘
                                                             │ (trigger) one stream per board group / hot room
                                          CDN broadcast shards (Durable Objects) ──► clients worldwide
                                          (trigger) edge region: relay sink → local Redis → relays → clients; st-api read-only
```

### 31.2 Solana, event by event (target)

```
tx at slot S (processed) ─► ring ─► decode ─► event_id (sig, ix_path, sub) ─► dedupe window
   ─► ChainEvent{commitment=PROVISIONAL, at.height=S} ─► evt.solana.v1[partition(mint)]
slot S status CONFIRMED ─► HeightStatus(S, CONFIRMED) into every partition holding S
   ├─ state builder (provisional): price/reserves applied at arrival; counters/ATH applied at CONFIRMED; board tick ≤ 250 ms
   ├─ bots (provisional): trigger → order intent → sign → store sig → broadcast → resolver
   └─ ch-sink (confirmed): writes pulse.trades_v2 at CONFIRMED; MVs fold once
slot S status DEAD ─► HeightStatus(S, DEAD): sink never wrote S; state builder restores last_confirmed / evicts provisional creates;
                      bots raise position_review for held tokens; clients see `corrected`
```

### 31.3 Base / Robinhood, block by block (target)

```
newHeads(B) + logs(B) ─► decode ─► event_id (tx_hash, log_index, sub) ─► ChainEvent{PROVISIONAL, height=B, hash}
walk(eth_getLogs [W+1, head−depth]) ─► same events (dedup by key) ─► HeightStatus(B, CONFIRMED) for walked blocks
parent-hash mismatch at B' ─► UndoRange(B'..head) ─► re-emit canonical NEW for the new range
sink: writes at CONFIRMED; tombstones for UndoRange deeper than depth; state builder as Solana
```

---

## 32. Final Decision Matrix

| Area | Final decision | Why | Build now? |
|---|---|---|---|
| Chain ingestion | Adapter per VM family (`svm`, `evm`), `CHAIN=` config; socket never blocks; EVM `eth_getLogs` walk = truth | isolation per chain; weeks-per-chain onboarding | Solana: P1 changes; EVM: P1 readiness |
| Event correctness | Chain-native `event_id` (no height on Solana); dedupe window; per-height status markers; `SlotGate` confirmed/provisional views | forks and duplicates are handled once, where they arise | **P0 (0.4) + P1 (1–3)** |
| Event bus | Redpanda Community 3 × RF3 behind `EventLog`; 3 topics per chain; nothing else on it | ordered, back-pressured multi-reader boundary; reversible choice | P2 (shadow first) |
| Redis | In-region Pub/Sub leaf, scalar state hash, fenced locks, money headroom (fail-closed), control stream; bounded clients; never truth, never cross-region | 0.25 cores; contracts already built | bounded clients **P0**; snapshot removal P2 |
| ClickHouse | One cluster per home region; DB per VM family; sink on the confirmed view; `trades_v2` through the sink; shard on gate | isolation by table/consumer/database is enough | backups **P0**; sink P2 |
| State builder | One per chain; single writer; field-class apply; checkpoint + standby; out-of-process in P2 | correct fold without a general undo journal | P1 (apply), P2 (process) |
| WebSocket | Rev 5 kept; per-plane `(epoch, seq)` + heartbeat; admission; index and CDN shards on gates | fan-out is an egress problem after CPU | hygiene P1; rest on gates |
| Bot engine | Live and paper separate; interest index; two lanes; live-edge resume; outputs classified, money facts PG-first | isolation; exits never wait; no replay machinery | split + classes **P0**; log P2 |
| Postgres | Single global money ledger; `order_intents` for every order | "did it happen?" always answerable | **P0** |
| Multi-region | One region; CDN shards first; edge region on gate; home per chain | no measured demand; money single-writer | No |
| Replay | Log 7 d; backfill topic (final only); Parquet export beyond; bots never replayed | consumers own cursors | P2 |
| Reorg handling | Per-chain depths as config; confirmed view for storage; provisional + undo for state and bots; `CorrectionRange` runbook | correct by default, fast where it pays | P1 |
| Backfill | Separate final-only path through the sink with R12 probe | never double-folds MVs | P2 |
| Observability | §23 additions per plane before it carries money | strongest layer, extended | with each step |

### 32.1 Acceptance questions

**Correctness — can the durable event stream contain a duplicate or forked trade?**
The raw log (L1) can: provisional events from heights that later die (followed by a
durable `DEAD`/`UNDO` marker) and at-least-once duplicates. The **confirmed view**
cannot contain a forked trade except for a confirmed-slot rollback or an EVM reorg
deeper than the configured depth (runbook, §19.4); no consumer can *act* twice on a
duplicate because every consumer dedupes by `event_key` and money is keyed by intent.

**Replay — can every important consumer replay independently without the indexer?**
Yes: the sink and state builder from their offsets (7 d) and the backfill topic
beyond; bots deliberately resume at the live edge (replay has no value for them and
their safety comes from intents); relays from ring + snapshot.

**Money — can a bot restart after broadcasting without executing twice?**
Yes: a transaction is never broadcast before its signature and blockhash expiry are
stored; the resolver settles every open intent from chain state before any bot
arms; the unique intent key collapses repeated triggers (§14.1 table).

**Chains — can we add a chain without changing every downstream service?**
Yes: adapter (or `CHAIN=` on an existing VM adapter), topics, instances of existing
binaries, a family database row, an FE registry row (§17.4). Execution is a separate
track.

**WebSockets — can 500 k users watch one token without sending the firehose to 500 k clients?**
Yes: clients never receive chain events; each receives the room's coalesced frame
(≤ 4 Hz) and the board tick. At that size the constraint is origin egress
(~3.5 GB/s), which the CDN shard tier removes by fanning out inside the CDN (§15.3).

**Failure — can ClickHouse go down without losing events?**
After step 7, yes: the sink lags and resumes from its offset within 7 days. Until
then, the current writer retries and drops to the healer (321 errors / 30 d).

**Isolation — can Base spike without affecting Solana?**
Yes: separate adapter, topic, consumer groups, sink batches, ClickHouse tables and
Redis channels; shared components (brokers, ClickHouse pod, relays) are sized with
the §30 gates, and a Base consumer's lag is visible per group.

**Regions — can an edge region disappear without affecting the source of truth?**
Yes: edges hold only derived frames and a cache; truth (log, state builder,
ClickHouse, Postgres) is home-only.

**Scale — what breaks first?**
- **10×:** `/ws` fan-out CPU (walks all sessions) and client egress cost if users grow
  with traffic; bot CPU if paper is not split; ingest lane blocking at ~20× today.
  All have P0–P1 fixes or gates.
- **100×:** origin egress for real-time delivery (≈ 0.7 GB/s at 100 k clients) —
  the CDN shard tier; then ClickHouse merge CPU/disk on one shard; then live bot
  shards.
- **1000×:** only reachable across many chains: per-chain state builders and
  ClickHouse shards per VM family, sharded Pub/Sub, a second ingest region per chain
  for HA. No component needs a redesign; all are capacity steps behind §30.

**Simplicity — what are we deliberately not building yet?**
Multi-region anything; ClickHouse replication/Keeper/shards; bot shards; `/ws` index;
CDN shards; a wallet topic; `rt.*` mirror topics; a bot-events topic; notify/
analytics/PostHog consumer groups; bot cursor replay; Flink or Kafka Connect; a
service mesh; global consensus; a second Postgres; per-chain ClickHouse clusters.

---

## 33. Open Questions

| # | Question | How it gets answered | Blocks |
|---|---|---|---|
| 1 | Solana fork-out rate at `processed` for our venues | Step 2 daily report | sizing of provisional-card flicker; nothing else |
| 2 | Alpenglow status semantics in the LaserStream proto after 2026-09-28 | Re-read `laserstream-core-proto` before activation; staging soak | Step 2 marker mapping |
| 3 | Why J7 flags 98 % of checked slots as phantoms | Step 2/§23 recalibration | using J7 numbers |
| 4 | Postgres RTT from botd for two intent writes | Benchmark §29 | none (INFERRED ~2–6 ms) |
| 5 | Privy signing mode on every bot path is sign-only | Code audit in step 0.1 | step 0.1 design detail |
| 6 | Robinhood Chain reorg frequency/depth | EVM head-tracker metrics (step 4) | EVM depth default |
| 7 | Base/Robinhood provider mix and cost at planned rates | Quotes before step 8 | cost only |
| 8 | Redpanda vs Event Hubs by team ops appetite | Decision before step 6; consumer code identical | none |
| 9 | Third-party dependence on st-api `/ws` | 30-day connection audit before retirement | step 5 |
| 10 | Helius ToS for any partner-operated edge | Written confirmation before any partner edge | edge phase only |
| 11 | Azure→Cloudflare egress price actually billed (routing preference, interconnect discounts) | Invoice line check | §15.3 figures are list-price |

---

## 34. Implementation Roadmap

| Priority | Window | Items (step) | Exit criteria |
|---|---|---|---|
| **P0** | Sep 2026 | order intents + resolver (0.1) · bot event classes, money facts PG-first (0.2) · paper/live split (0.3) · card-fold gate + signature dedupe (0.4) · ClickHouse backup restore + drill (0.5) · bounded Redis clients (0.6) · resume horizon bug (0.7) | 0 duplicate orders in fault injection; class-blind loss 0; live botd isolated; deploy-window counter drift 0; restore drill passed |
| **P1** | Oct–Nov 2026 | `st-events` + `SlotGate` (1) · slot tracker + fork-rate report (2) · field-class apply, single writer, non-blocking socket (3) · EVM readiness + freeze (4) · `(chain, address)` identity + WS hygiene (5) | 7-day parity on field-class apply; Robinhood production-ready on the lane; two chains can share a session |
| **P2** | Nov 2026–Jan 2027 | log shadow → 3 brokers (6) · ClickHouse sink + `trades_v2` (7) · EVM on the log (8) · fold out-of-process, checkpoint off Redis (9) · bots on the log (10) · legacy removal (11) | ClickHouse outage = 0 loss; Redis outage = staleness only; `registry:snapshot` deleted; bots on the log with 0 duplicate intents |
| **P3** | trigger-gated | `/ws` index · relay HPA on sessions · CDN shards · edge region · ClickHouse shard 2 · bot shards · second provider/ingest region | per §30 gate |

---

## 35. Sources

### Code and production (read / measured for this document)

- `solana-terminal` `origin/main` @ `ad3eb1213`: `crates/st-indexer/src/{laser.rs:717, 1550-1560, resume.rs, registry/mod.rs:4514, 5765-5771, recount.rs, gap_heal.rs:2535-2880, persistence/clickhouse.rs:1197-1310}`, `bin/st-indexerd.rs:1830-1990, 5807, 5828, 10280-10305`; `crates/st-sniper/src/{bot_engine.rs:7813-8640, rebuy_guard.rs}`; `crates/st-engine/src/executor.rs:3318-3437`; `crates/st-botd/src/{main.rs:145, events.rs:1-60, 600-640}`; `crates/st-common/src/bot_channels.rs:120-200`; `crates/st-ws/src/manager.rs:2857-3440`; `crates/st-api/src/main.rs:1660-1774`; `crates/st-db/src/repo_bots.rs:3799-3990`; `Cargo.toml:142`; commit `966a93aa6`.
- `origin/robinhood` @ `1a208a8f5`: `crates/st-indexerd-evm/src/{indexer.rs:1-120, 455-480, 650-675, transport.rs, candles.rs}`, `bin/evm_indexer.rs:395-470`; `k8s/testing/evm/evm-lane.yaml`.
- SDKs: `helius-laserstream-0.4.1/src/{client.rs:100-175, config.rs:24-120}`; `laserstream-core-proto-9.4.0/proto/geyser.proto` (`SLOT_DEAD`); `yellowstone-grpc-proto-12.6.0/proto/geyser.proto:28-36, 210-215`; `redis-0.27.6/src/aio/pubsub.rs:265`.
- Production, 2026-09-11: Prometheus (`st_indexer_ingest_queue_saturated_total`, `st_indexer_ingest_queue_depth`, `st_indexer_ingest_lag_ms`, `st_indexer_ch_flush_errors_total`, `botd_events_{published,lagged,dropped}_total`, `ws_active_connections`, container CPU); Loki (`st-indexerd` "will reconnect", 2 d and 7 d); ClickHouse (`pulse.trades` skew, `pulse.ingest_breaks`, `system.tables`); Supabase (`bots` by state and `paper_mode`); `kubectl` (`clickhouse-0` containers, Postgres host resolution).

### External (fetched and quoted for this document)

- Helius LaserStream historical replay — https://www.helius.dev/docs/laserstream/historical-replay ("up to ~24 hours"; "roughly the last ~20 minutes of slots in memory; anything older is served from a historical store that holds finalized blocks only").
- Redpanda production requirements — https://docs.redpanda.com/current/deploy/redpanda/manual/production/requirements/ ("Deploy at least three Redpanda brokers"; "at least 2 GB of memory per core"; local NVMe "strongly recommended").
- async-nats `ConnectOptions` — https://docs.rs/async-nats/latest/async_nats/struct.ConnectOptions.html ("Default is set to 65536 messages buffer"; "Exceeding it will trigger `slow consumer` error callback and drop messages").
- Solana transaction confirmation guide — https://solana.com/developers/guides/advanced/confirmation ("roughly 5% of blocks don't end up being finalized"; "The `confirmed` commitment level should almost always be used … very low chance of belonging to a dropped fork").
- Anza commitments — https://docs.anza.xyz/consensus/commitments (confirmed: 66 %+ stake voted; finalized: + 31 confirmed blocks).
- Goldsky ClickHouse sink — https://docs.goldsky.com/mirror/sinks/clickhouse (`ReplacingMergeTree(insert_time, is_deleted)`, `_gs_op = 'd'`, read with `FINAL`).
- Alpenglow activation — https://solanacompass.com/news/anza-publishes-agave-43-release-schedule-alpenglow-consensus-targets-september-28-mainnet-activation ; https://cryptoticker.io/en/solana-alpenglow-activation-date-validator-check/ ; https://www.techtimes.com/articles/324490/20260814/solana-confirms-alpenglow-activates-october-agave-43-carries-switch.htm (activation begins 2026-09-28, effective over October epoch boundaries).

### Carried from the independent review (not re-fetched here)

Competitor research (GMGN, Axiom, BullX, Photon, Trojan, Bloom, Maestro), exchange and
market-data patterns (Coinbase, Binance, Kraken, Nasdaq, Databento, LMAX, Aeron),
fan-out platforms (Discord, Slack, Ably, Centrifugo, Cloudflare Durable Objects),
blockchain data platforms (Firehose/Substreams, graph-node, Envio, SQD, Ponder, Dune),
transport and cost sources (Kafka, Pulsar, WarpStream, AutoMQ, Event Hubs, Azure retail
prices, provider pricing): `multi-chain-data-platform-independent-review.md` §33.
