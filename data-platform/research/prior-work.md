# Prior work this package inherits

Three earlier documents in `architect/` covered part of this ground between 2026-09-10 and 2026-09-11. They are **committed in the architect repo at `HEAD` (commit `6eac68d`) but deleted in the working tree** as of 2026-09-12 (`git status` shows `D` for all three). They are not restored by this package; they are treated as research inputs and their verified findings are cited here so nothing is re-litigated by accident.

| Document (git HEAD) | What it is | Status |
|---|---|---|
| `multi-chain-data-platform-architecture.md` | Rev 1 (2026-09-10): durable normalized-event log (Redpanda) per chain home region; emit at the post-registry site; Retract per event | **Superseded**; several load-bearing claims were false in code (below) |
| `multi-chain-data-platform-independent-review.md` | Adversarial red-team of rev 1 (2026-09-10) | Verified in the final doc; most findings survive |
| `multi-chain-data-platform-final-architecture.md` | Reconciliation (2026-09-11), pinned to `origin/main` @ `ad3eb1213`, `origin/robinhood` @ `1a208a8f5` | Was the architecture of record for the *event pipeline* slice; this package supersedes it in scope (multi-region, ClickHouse topology, Redis role, capacity, migration) and keeps its verified code findings |

## Verified code facts carried forward (re-checked where cheap on 2026-09-12 @ `6661c87d5`)

These were established with file:line evidence in the final doc §4 and are still true on today's tree unless marked:

1. **Solana `handle_trade` has no identity check and no fork un-apply**; commitment is `processed`; the Helius SDK rewinds 31 slots on every internal reconnect with `replay: true` by default. Re-delivered trades fold twice into card counters; ClickHouse `ReplacingMergeTree` collapses duplicate *rows* at merge but the eight additive `AggregatingMergeTree` targets never unfold.
2. **The PR-06b resume band filters ClickHouse rows but `admit_card_edge` gates only Pyth and CPMM frames, not venue trade folds** — card counters double-fold on every deploy and resubscribe. This is the one duplicate path that fires routinely; SDK mid-stream reconnects were 0 in 7 days outside one misconfiguration episode.
3. **J7 finalized recount exists but is miscalibrated** (flagged 98 % of slots), so the Solana fork-out rate at `processed` is unmeasured.
4. **Bot buys have no durable guard**; only sells have `bot_sell_claims`; `swap:idem` is st-api only. A crash between submit and `bot_trades` persist can double-buy. (Outside this package's data-plane scope, but it is why "Redis must not be the idempotency store for money" is a fixed conclusion here.)
5. **The EVM lane became a daemon on 2026-09-10** (`eth_getLogs` walk = truth, WSS = latency); reorg *detection* is partial and *repair* absent — `build_tombstone` has no non-test caller (re-verified today, `research/code-trace-evm-lane.md` §3).
6. **Redis is not the throughput bottleneck** (0.13 cores today; 0.25 in the prior measurement). The measured problem was topology: every relay pod subscribed to everything (`bots:events` = 88 % of ingest, 3 % of delivery), since fixed by per-user channels.
7. **ClickHouse flush errors are 321/30 d, not 30 k** — the drop-to-healer mechanism is real but rare.
8. **WS sessions: 15–47 peak in 7 days**; per-session egress today ≈ 118 KB/s (this package's measurement) against a rev-5 design of 7–18 KB/s.
9. **Every redis-rs pub/sub consumer is unbounded** (`redis = "0.27"`, 13 `get_async_pubsub()` sites) — the cause class of both recorded OOM incidents.

## Decisions from the final doc that this package keeps

- Correctness before durability: a chain adapter must emit a height-independent `event_id` (Solana: signature + instruction path; EVM: tx hash + log index) with per-height status markers before anything is made durable.
- `SlotGate` (confirmed vs provisional views) so ClickHouse, notifications and analytics never see a forked Solana row while state builders and bots stay at `processed` latency.
- Money facts are Postgres-first (`order_intents`); the bus never carries money.
- One state builder per chain, single writer, field-class apply.
- Bots resume at the live edge; no cursor replay for bots.

## Decisions this package re-opens (with the reason)

| Final-doc decision | Why it is re-examined here |
|---|---|
| Redpanda Community 3 × RF3 as the home log | New research (`streaming-redis-multiregion-ingestion.md` §A.2): Redpanda **tiered storage is Enterprise-licensed** and Community is BSL; the choice must be made with the licence and the arm64/NVMe requirements on the table. NATS JetStream is re-scored on the multi-region axis, where it is best in class. |
| "One ClickHouse cluster per home region; DB per VM family; shard on trigger" | Kept in substance, but this package makes chain the unit of *placement* (`clickhouse-architecture.md`) and adds the Keeper/replica decision the final doc deferred. |
| `clickhouse-evm` in testing "stays a fixture; production `pulse_evm` on the existing cluster" | Re-evaluated against measured load and the 0051 rationale (`storage-architecture.md`). The conclusion is the same but now argued from numbers. |
| Multi-region: "one region, CDN shards first, edge region on gate" | Kept, and expanded into a repeatable edge-region kit and an explicit control-plane/data-plane split, which the final doc did not design. |
| Migration order P0–P3 | Re-cut into the staged path the user asked for (abstraction → durable boundary → Redis demotion → scalable processing → distributed storage → regions → chains), mapped back to the final doc's step numbers so nothing is lost. |

## What was wrong in rev 1 (so it is not repeated)

- Emitting the log *after* the registry (would have recorded the fold's duplicates and forks durably).
- Assuming EVM heal walks, `newHeads`, and reorg detection existed.
- A single Redpanda broker as "production for now".
- Rejecting NATS on a false premise (unbounded buffers; it is bounded at 65,536 messages).
- `Retract` tombstones as the reorg mechanism (tombstones never reach additive MVs).
