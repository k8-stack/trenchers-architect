# Migration plan

*From the running Robinhood / ft-1 environment to the target, incrementally, with Robinhood and Solana serving users throughout. Seven stages in the order the brief asked for: introduce the abstraction → durable ingestion boundary → move responsibility off Redis → scalable processing → distributed storage → regional deployment → additional chains. Each stage says what changes, why, what stays, how it is validated, how it is rolled back, and what new failure modes it introduces. Step numbers in brackets map to the prior plan of record (`research/prior-work.md`) so nothing there is lost.*

**Stage 0 is not optional and is not architecture**: it closes the failures that make everything after it unsafe.

---

## Stage 0 — Correctness and safety floor (before any new component)

| What changes | Why | Validation | Rollback | New failure modes |
|---|---|---|---|---|
| Bounded Redis push consumers at all 13 sites [0.6]; AOF `everysec` on home Redis; `swap:idem` fail-closed; dead channels deleted | the two incident classes Redis has caused; money fails open today | 24 h soak with 5× publish burst, RSS flat; restart drill keeps `botcmd` PEL | per service | dropped frames are now explicit (metered + `resync`) rather than OOMs |
| `admit_card_edge` on venue trade folds inside the resume band + signature-keyed dedupe window before additive folds [0.4] | card counters double-fold on every deploy today | deploy-window parity: card tx counts vs `pulse.trades` per mint = 0 drift | flag | none |
| ClickHouse backup sidecar verified on the running pod + restore drill into scratch [0.5] | prod has one node, one PVC, an empty drill log | restore succeeds; row counts match; RTO recorded | — | none |
| LaserStream compression on (`accept_compression=["zstd"]`) | the wire is uncompressed; ~29 % of the Helius bill | credits/day drop; no lag regression | config | none |
| EVM lane: Prometheus metrics; leader lease; `build_tombstone` wired to parent-hash mismatch; `safe`/`finalized` polled and recorded [4] | no visibility, no fencing, no retraction | 7 d soak in ft-1: log vs `eth_getLogs` parity per 1 k-block range; induced reconnect ⇒ 0 unretracted orphans | per feature | tombstones now appear in `pulse_evm.trades` (reads already tolerate them) |
| Interim EVM board: `token_board_5m` AggregatingMergeTree + candidate-set-first SQL | `/robinhood/pulse` is at the 10 s cap and will fail on every poll within days | p95 < 500 ms at 1 M trades/day | keep old SQL behind a flag | MV must be populated under the fenced writer (the `EVM_MV_PASS` discipline) |
| Order intents + boot resolver [0.1], bot event classes Postgres-first [0.2], paper/live split [0.3] | money safety; 37.9 % class-blind loss; live bots share a process with 407 paper bots | fault injection: 0 duplicate orders; class-blind loss 0 | flags | — (money track; listed for ordering) |
| Freeze: no new chain-private downstream in `st-indexerd-evm`; no new `*_sol` field names; every new table carries `chain` | stops the per-chain fork from growing while the platform is built | review rule | — | — |

## Stage 1 — Introduce the abstraction (no new infrastructure)

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| `chains.toml` + `ChainRegistry` in `st-config`; `GET /chains`; every binary validates its chain against it; hostnames/env names derive from `id` | there is no registry; four names for one chain | all wire bytes; Solana unprefixed channels and routes | registry round-trip tests; `check_chain` replaced by membership; FE reads `/chains` behind a flag | — | a registry typo fails a deploy loudly (desired) |
| `st-events` crate: `ChainEvent` proto, `event_id`/`event_key`, partitioner, `SlotGate`, `EventLog` trait with an **in-process** implementation [1] | the contract must exist and be tested before anything is durable | the indexer's fold and writers | golden vectors; gate determinism property test (replay ⇒ identical releases) | — | none |
| Solana adapter correctness in-process [2, 3]: slot-status tracking + `CONFIRMED`/`DEAD` markers; field-class apply in the registry; single-writer queue for reconcilers; byte ring so the socket never blocks; daily fork-rate report | the fold must be correct before its output is made durable; the fork rate is unmeasured | one process, same deploy shape | 7-day shadow registry vs live: counters equal confirmed-trade folds from ClickHouse; `board_shadow` parity; induced reconnect ⇒ 0 over-count | `STATE_APPLY=legacy` | counters/ATH appear ~0.4–0.8 s later than prices (confirmed, not processed) |
| EVM adapter emits `ChainEvent`s **in-process** to the same in-process `EventLog`; `UndoRange` on parent-hash mismatch; sequencer feed as hot path | same contract on both lanes before the broker | direct CH writes and Redis publish (dual path) | event stream vs `eth_getLogs` parity; undo ranges observed and counted | flag | — |
| `(chain, address)` identity + WS hygiene [5]: Postgres `chain` columns (additive, default `solana`), length-prefixed WS envelopes, `/{chain}/…` routes with Solana aliases, room ids `{chain}:{address}`, `board_pulse(chain)`/`room_events(chain)` wired, chain-neutral candle fields | two chains in one UI session | Solana bytes identical (existing tests) | per change | FE/BE skew during the window (tested both directions) |
| Observability: `chain` label on every series; EVM metrics; a scrape agent in the testing cluster | gates for every later stage | — | dashboards render per chain from the registry | — | — |

Exit: both lanes produce canonical events with markers in-process, with parity proven; the registry is the only place a chain is named; the fold is correct.

## Stage 2 — Durable ingestion boundary

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| JetStream R3 deployed (3 small pods on existing nodes, anti-affinity, PVCs); `EventLog` JetStream implementation; adapters **dual-emit** at the decoder behind `EVT_LOG=1`; a shadow consumer writes `event_offsets` [6] | the boundary every later stage attaches to | every production path still writes the old way | 7 d: confirmed-view events vs `pulse.trades` rows per height = 100 %; broker kill ⇒ 0 loss; producer spool tested | `EVT_LOG=0` | broker disk; spool growth (both alerted) |
| `ch-sink-{chain}` for Solana writes `pulse_shadow.trades_v2` (mint-first, `chain` key) from the confirmed view; one-time copy of `pulse.trades`; parity; `CH_WRITER=log`; MVs fed by the sink; direct writer kept one release [7] | ClickHouse becomes a consumer; the slot-first key and MV double-folds go away together | reads on `pulse.trades` until cutover per table | `consistency_parity` 0 diff 7 d; ClickHouse stopped 10 min ⇒ 0 lost rows | `CH_WRITER=direct` | sink DLQ (owned, paged) |
| `ch-sink-robinhood` writes `pulse_evm` from the log; direct writer retired after parity [8] | same contract for the second chain | `clickhouse-evm` in ft-1 | parity with the direct writer 7 d | per-chain flag | — |
| Testing tenants consume a **mirror** of the log instead of the raw tee; `registry:snapshot` seeding from staging removed | tee is plaintext/no-replay/no-auth; tenants copy another environment's Redis | tenant shape (namespaces, quotas, DNS) | tenant board within minutes of spawn from `now − 24 h` replay | keep tee one release | mirror lag alert |

Exit: ClickHouse outage = lag, not loss; a new consumer can attach to any chain's facts by cursor; the raw tee has no consumers.

## Stage 3 — Move responsibility off Redis

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| Builder writes `state:{chain}:{token}`; st-api reads it instead of `registry:snapshot` | the hot pricing path reads a 1.5 GB hash by `HMGET` | snapshot still written | parity of st-api price reads 7 d | flag | — |
| Notifications and `bots:events` Postgres-first; bots and wallet writer consume the log (`BOT_INPUT=log`; paper first) [10] | durable consumers off a lossy bus | `signals:trades` one release | decision parity vs Pub/Sub 7 d on paper; latency log→decision p99 < 20 ms; 0 duplicate intents | `BOT_INPUT=pubsub` | bot group lag (alerted) |
| `swap:idem` retired into `order_intents`; money keys fail closed; per-service Redis ACLs applied | Redis full ≠ money incident | — | fault injection | — | Redis ACL misconfig fails a boot (desired) |
| `wallet:created` from ClickHouse; leaderboard award log | two accidental databases | — | tab parity; rebuild drill | — | — |

Exit: the only Redis state that is not rebuildable in seconds is the money ledger and control stream, both AOF-backed, both home-only.

## Stage 4 — Scalable processing (fold out of the ingest process)

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| `st-state-solana` consumes the log out-of-process: registry + BoardPublisher + rooms + candle ring wrapped as a consumer; redb checkpoint; leader + warm standby; publishes `board:solana`/rooms/state hash; lease loss stops publishing, not the process [9] | one process is five roles; every restart is a serving blackout; `registry:snapshot` is the fold's only persistence | the in-process fold runs in parallel (dual path) | inline vs consumer `board_shadow` parity 7 d; Redis killed 5 min ⇒ ingest flat, boards `STALE` then converge; leader kill ⇒ standby ≤ 10 s | `STATE_SOURCE=inline` | checkpoint disk; standby lag (alerted) |
| `st-serve-solana` takes over `/pulse`, `/terminal`, `/search` from the indexer's HTTP; indexer becomes `st-adapter-svm` (ingest + emit only); `Recreate` → `RollingUpdate` with fenced handoff | no serving blackout on deploy; serving scales by pods | routes and bytes | deploy with zero 5xx on `pulse.trenchers.ai`; RTT unchanged | keep indexer HTTP one release | — |
| `st-state-evm` on the same wire types takes over EVM candles/holders/board; `evm-api` merges into `st-serve-robinhood`; FE drops `HOOD_*` and address-shape discrimination | the chain-private downstream ends; the board is no longer a chain-wide query | `evm-api` one release | board parity vs `/robinhood/pulse`; p95 < 100 ms | keep evm-api | — |
| `registry:snapshot` deleted; `st-cache` and dead channels removed; tee removed | done | — | — | — | — |

Exit: adapters ingest, builders fold, sinks write, serves serve; each scales and restarts independently; a chain is instances of these four binaries.

## Stage 5 — Distributed storage (ClickHouse to a cluster)

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| chproxy in front of every reader; per-consumer users (`serve`, `api`, `ai`, `sink`, `backfill`); workload classes + quotas; every statement guarded | three services, three guard conventions, three unguarded statements, uninspected AI SQL | ClickHouse single node | killed-query rate by user; AI class cannot exceed its `max_bytes_per_second` | bypass per service | rejects visible to users as 429/503 with reason |
| Read-path fixes: `trades_v2` cutover per table; decimals-aware `trader_pnl_daily_v2`; `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX`; `creates(creator)` index; `wt.fills` bound; `pulse_evm` TTL + tiering | 93 % of read bytes are bloom scans on a slot-first key; the candle MV is effectively off; the heaviest reads have an unreachable rollup | — | history query p95 < 500 ms | per flag | — |
| Replicated engines + 3 dedicated Keeper pods + replica 2; router: sink → replica 1, users → replica 2; backups incremental per §7 of `storage-architecture.md` | read/write split; HA for history; the OSS compute-compute separation | one cluster, two families | replication delay < 5 s; reads continue with replica 1 stopped | single-replica mode | Keeper (dedicated, alerted); replication lag |
| Production `pulse_evm` on the home cluster; ft-1's `clickhouse-evm` stays a test fixture | chain is the placement unit, not the cluster unit | — | `BACKUP`/`RESTORE` rehearsal of a family database | — | — |
| **Trigger-gated**: second cluster (`gwc-b`) for the elephant chain by `BACKUP`/`RESTORE` + cursor reset | merge CPU / parts / insert p99 / disk gates | — | parity after move | — | — |

Exit: ClickHouse is a replicated, proxied, backed-up store with chain placement; no reader can take down the writer.

## Stage 6 — Regional deployment (trigger-gated; kit built and drilled first)

| What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| Serving-side prerequisites: per-session bytes at the rev-5 target (cadence, shared deflate, diffs); `/ws` per-key index at > 300 sessions/pod; CDN broadcast shards at > 50 MB/s egress or a > 10 k-viewer room | egress, not RTT, breaks first; a region moves egress, it does not reduce it | — | egress per session ≤ 18 KB/s; fan-out CPU < 30 % | — | — |
| `rt.{chain}.*` derived-frame subjects published by builders; JetStream leaf + relay-sink + independent Redis leaf + ws relays + `st-serve` + read-only `st-api` packaged as the **edge kit**; Cloudflare geo pools and health checks as code; region evacuation drill on paper | a region is a kit | truth home-only | kit applied to the testing cluster as a fake "region": mirror lag, relay READY, snapshot parity, synthetic RTT | delete the kit | mirror lag; write proxy failures (fail fast) |
| **On trigger**: first edge region (non-EU p75 > 300 ms after CDN shards); later a Postgres read replica and a ClickHouse read replica at the edge; later a standby home for a chain | measured demand | — | per-region SLOs | re-steer to home | partition behaviours per `reliability-and-failure-model.md` §1 |

Exit: adding a region is applying the kit; no truth, no money, no ingestion at the edge.

## Stage 7 — Additional chains

| What changes | Why | Validation |
|---|---|---|
| Second EVM chain (e.g. Base): registry row, decoders for its launchpads, topics, `CHAIN=base` instances of adapter/sink/builder/serve, FE row via `/chains` | the whole point | the onboarding checklist in `multi-chain-architecture.md` §9 completes with **no code change outside decoders and the registry**; anything else is filed as a platform defect |
| Per-chain observability renders from the template; per-chain provider contract and budget | — | dashboards/alerts exist on day one |
| A second SVM-class or elephant chain, if ever: its own builder node, its own cluster placement on trigger | — | capacity model scenario row |

## Dependency graph

```
Stage 0 (safety floor; parallel items) ─► Stage 1 (registry · st-events · in-process correctness · identity · observability)
                                              │
                                              ▼
                                         Stage 2 (JetStream · sinks · tenants on mirrors)
                                              │
                          ┌───────────────────┼────────────────────┐
                          ▼                   ▼                    ▼
                    Stage 3 (Redis)     Stage 4 (builders,     Stage 5 (chproxy, read fixes,
                                         serve, adapter)        replica+Keeper, placement)
                          └───────────────────┼────────────────────┘
                                              ▼
                                   Stage 6 (edge kit; regions on trigger)
                                              ▼
                                   Stage 7 (chains by registry row)
```

Stages 3, 4, 5 are independent of each other and can run in parallel with 2–3 engineers; 6 needs 4 (builders publish `rt.*`) and the serving-side egress work; 7 needs 1, 2, 4 (and 5 for placement).

## Keeping Robinhood working throughout

- Stage 0 fixes the board query and adds the lane's metrics, lease and retraction without touching its deployment shape.
- Stage 1 dual-emits in-process; nothing user-visible changes.
- Stage 2 runs the sink beside the direct writer until parity, then flips `CH_WRITER=log`; ft-1's `clickhouse-evm` keeps serving.
- Stage 4 stands up `st-state-evm` + `st-serve-robinhood` beside `evm-api`, compares boards, then repoints the FE via `/chains`; `evm-api` is deleted one release later.
- Stage 5 moves production `pulse_evm` onto the home cluster with a rehearsed `BACKUP`/`RESTORE`; ft-1 is untouched.
- At no point is the lane rewritten; it is split into the same four processes as Solana, one responsibility at a time, each behind a flag with a parity gate.

## Gates and triggers

Scaling triggers are in `scaling-and-capacity-model.md` §9; observability gates per stage in `observability.md` §7; failure targets per stage in `reliability-and-failure-model.md`. A stage is done when its exit criterion holds for 7 days in production with its alerts inert.
