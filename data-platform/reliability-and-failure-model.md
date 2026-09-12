# Reliability and failure model

*For every component: what happens if it dies, today and in the target. Then the cross-cutting mechanisms: retries, idempotency, checkpointing, replay, dead-lettering, backpressure, recovery, reconciliation. "Loss" means facts lost, not latency. Today's behaviour is from code (`research/code-trace-*.md`, `research/code-inventory-redis.md`); target behaviour is the design in `target-architecture.md`.*

---

## 1. Failure matrix

| # | Failure | Today | Target: what survives · recovery · loss · time |
|---|---|---|---|
| 1 | **RPC / provider failure** (Solana) | supervisor backoff 1→30 s; SDK cap 240 attempts; provider rotation after 3 short runs; 2026-09-02 class outage = 28 min dark, manual restarts | adapter rotates to the second provider (own producer epoch; consumers dedupe by key); resubscribes from last height; ≤ 20 min gaps fork-true, beyond that finalized-only via backfill (`FINAL` events) · **0 loss** · seconds to failover |
| 2 | **RPC degradation** (rate limits, slow `eth_getLogs`) | EVM walk stalls at the watermark (`behind=` rises); no metric | walk lag metric + alert; range size and header concurrency are config; second provider on trigger · 0 loss · walk speed |
| 3 | **Provider sends duplicates** (SDK 31-slot rewind on reconnect; resume band on deploy) | folded twice into card counters and volumes; ClickHouse absorbs rows; additive MVs fold once thanks to dedup tokens; R12 probe only during a resume band | adapter dedupe window drops re-deliveries; consumers dedupe by `event_key`; additive folds gated at confirmed · **0 double count** |
| 4 | **Reorg / dead slot / orphaned block** | Solana: forked trades stay in cards and `pulse.trades` forever (no `ver`/`is_deleted`); J7 measures phantoms, nothing removes them. EVM: `removed` skipped on arrival; orphaned socket rows never retracted (`build_tombstone` has no caller); candles cannot unfold | Solana: confirmed view never released it; builder restores `last_confirmed` / evicts provisional cards / discards pending additive deltas; clients see `corrected`. EVM: `UndoRange` from parent-hash mismatch; tombstones for deep reorgs; bucket rebuild by runbook · corrected within one tick |
| 5 | **Out-of-order / delayed delivery** | lanes are per-`(slot, mint)`; BlockMeta broadcast to all lanes; late frames folded whenever they arrive | per-partition order on the log; late events after `CONFIRMED` release immediately; the gate holds at most the reversible tail; `UNKNOWN` heights resolved by the adapter's reconciler · 0 loss |
| 6 | **Ingestion worker crash** (Solana) | `Recreate` ⇒ 60–90 s with `pulse.trenchers.ai` down; PR-06b resumes ingest; card folds double-count the resume band; `gap_heal` covers holes | standby adapter takes the fenced lease, resubscribes from its last height; serving is unaffected (separate process) · 0 loss · seconds |
| 7 | **Ingestion worker crash** (EVM) | time-to-first-row ≈ one walk step; RAM-only state (holder coverage, cohorts, sniper sets) rebuilt by catch-up; no leader lease | same as 6; holder ledger and cohorts are builder state, checkpointed · 0 loss · seconds |
| 8 | **State builder crash** | (it is the ingest process) | standby promotes from checkpoint + cursor ≤ 10 s; board `epoch++`; clients resnapshot · 0 loss (derived) |
| 9 | **Redis unavailable** | indexer loses lease → `exit(70)`; WS dark; `swap:idem` and rate limits **fail open**; bot inputs stop; st-api/st-ws/st-botd **hard-fail at boot** | adapters, log, sink, builders continue; builders pause *publishing*; relays `STALE` → snapshot on return; money paths **fail closed**; every service boots without Redis · 0 loss · Redis restart time |
| 10 | **Redis wiped** | registry cold (hours to a board; tenants re-seed from another environment); `walletinflight` over-credit; leaderboards and `wallet:created` gone | scalar state rewritten by builders in seconds; ledger/streams survive via AOF; leaderboards from the award log; `wallet:created` from ClickHouse · 0 loss |
| 11 | **Redis full** | 2026-08-11: `denyoom` rejected snapshot flushes, `HDEL` corrupted the snapshot, 465,945 cards lost; `swap:idem` fails open | no multi-GB hash exists; `maxmemory ≤ limit/1.7` alert stays; money keys fail closed |
| 12 | **Log broker lost (1 of 3)** | n/a | Raft re-elects; producers retry · 0 loss · seconds. Two of three down: producers spool to disk (20 GiB ≈ 1 day), consumers pause · 0 loss up to spool size |
| 13 | **Log lost entirely** (region disaster) | n/a | provider replay (24 h Solana; EVM archive) through the backfill job → sink and builders · hours · loss only for events older than the provider window that never reached ClickHouse (none in steady state) |
| 14 | **ClickHouse node failure** | Solana: history blank, board keeps running; live rows dropped after 3 retries (321/30 d) to the healer; ft-2/3 blank too. EVM: everything 502; ingest pauses safely | sink lags on its cursor; resumes ≤ 7 d; serve reads `STALE` history with age headers; with a replica: reads continue · **0 loss** · lag only |
| 15 | **ClickHouse cluster failure / disk loss** | no verified backup; 34 h ingest outage in June from a parts bomb nobody was paged for | restore from backup (DDL + non-derivable + incremental facts) + sink replay from cursor for the gap · RTO by drill (target < 4 h) · 0 loss if backups current |
| 16 | **API / serve pod failure** | st-api/st-ws-server are HPA'd; `/pulse` and `/terminal` are the singleton's | all serving processes stateless and replicated; PDBs; topology spread |
| 17 | **Region failure** | single region: everything down (2026-08-02: 13 min, one node frozen by Azure) | edge dies → re-steer; home dies → its chains `STALE`, bots halt safely, other chains unaffected; region evacuation on P3 |
| 18 | **Network partition between regions** | n/a | edge `STALE`; writes fail fast; money never at the edge |
| 19 | **Corrupted / invalid block or frame** | decoders skip; `trades_unpriced` quarantine (feeds no MV, CI-enforced) | adapter quarantines undecodable frames with cursor to a DLQ subject; sink DLQs undecodable records with offsets; alert on DLQ > 0 |
| 20 | **Bad deploy emits malformed events** | every consumer mis-parses hand-mirrored JSON at once | schema registry CI check; producer epoch fenced on rollback; consumers reject unknown schema versions; replay the range |
| 21 | **Deployment rollback** | `Recreate` again; a rolled-back indexer re-emits the resume band (double-count) | new producer epoch on every start; consumers drop lower epochs; dedupe window; rollback = another rollout, no special case |
| 22 | **Schema migration failure** (ClickHouse) | manual migrations, `IF NOT EXISTS`, `CREATE TABLE IF NOT EXISTS` cannot alter (5 months of un-TTL'd candles); version collisions caused two staging outages | migrations applied by the deploy before consumers roll; sink refuses to write a table whose schema hash differs from its build's; blocked in CI for incompatible changes; `v2` topic + dual-produce for semantic changes |
| 23 | **Bot process dies mid-buy** | possible double buy + orphaned position | order intents + boot resolver (money-safety track) · 0 double execution |
| 24 | **Postgres unavailable** | sells blocked, buys proceed unguarded | intents refuse (fail closed); market data unaffected |
| 25 | **One token at 100× traffic** | lane may block the socket at ~20×; per-mint window ring grows unbounded | socket never blocks; O(1) per trade in the builder; room frames coalesced; relays one encode; degraded freshness on that room only |

## 2. Mechanisms

### 2.1 Retry strategy

| Hop | Policy |
|---|---|
| provider transport | bounded exponential backoff with jitter (1 s → 30 s), provider rotation after N short runs, hard cap then page |
| adapter → log | producer retries with idempotent sequence; disk spool when the log is unavailable; spool > 50 % pages |
| sink → ClickHouse | sync insert; identical batch retried (dedup token makes it a no-op); 3 retries 1/4/16 s then DLQ + alert (today: drop to healer) |
| builder → Redis | bounded sender; drop + counter + `resync`; never await Redis on the apply path |
| serve → ClickHouse | one attempt with a guard; failure is a 5xx with `X-Settled-Through`, never an empty 200 (the EVM lane's rule, kept) |
| money paths | never retried blindly; intent state machine (separate track) |

### 2.2 Idempotency

- **Event identity**: `event_id` (no height on Solana; tx+log on EVM) → `event_key = blake3(chain ‖ id)`; every dedupe set keys on it.
- **Log**: at-least-once; producer sequence for retry dedupe.
- **ClickHouse**: `insert_deduplication_token` per batch range + `deduplicate_blocks_in_dependent_materialized_views` + RMT sort key = identity; backfill uses the R12 pre-existence probe.
- **State builder**: additive folds dedupe by `event_key` inside the window; card `version` per apply.
- **Notifications**: unique index on `(user, event_key)`; Postgres-first.
- **Money**: `order_intents` unique key; `client_order_id`; never Redis-only.

### 2.3 Checkpointing

- Adapter: last height + producer epoch (Postgres sequence, as today's `indexer_leader_epoch`).
- Sink: log cursor committed after the ClickHouse ack; `event_offsets(topic, partition, offset, height, ts)` per batch for coverage tooling.
- Builder: redb checkpoint every 60 s with per-partition cursors **and the dedupe window** (so a restart cannot re-fold events the checkpoint already holds).
- Bots: no cursor (live edge + snapshot); intents in Postgres.
- Relays: none (ring + snapshot by contract).

### 2.4 Replay

- Consumer bug: reset the group to a timestamp; the sink is idempotent; the builder rebuilds from checkpoint; bots are not replayed.
- Decoder fix: shadow adapter over the range → backfill topic → sink writes higher `ver`; affected MV buckets rebuilt.
- Rebuild ClickHouse: new table + new sink group from offset 0 + backfill + one-time copy; cut reads per table.
- Beyond 7 d: backfill job from provider/archive/Parquet, `FINAL` only.

### 2.5 Dead-letter handling

- Adapter: undecodable frames → `dlq.{chain}.adapter` subject with cursor and reason; never dropped silently.
- Sink: rows ClickHouse rejects (constraint, schema) → `dlq.{chain}.sink` with offsets; alert at > 0; replay after fix.
- `botcmd`: dead-letter after N failures (today: `XACK` on Ok **or** Err hides failures).
- Every DLQ has an owner and a runbook; a DLQ that stays non-empty for 1 h pages.

### 2.6 Backpressure

One policy per hop, every drop metered, no hop able to stall the provider socket (`ingestion-architecture.md` §8).

### 2.7 Recovery ordering

Boot order that makes "everything boots without everything else" true: control plane (config) → log → adapter (health plane before leadership) → sink → builder (checkpoint → replay → publish) → Redis leaf → serve/relays (`STALE` until the builder is READY) → api. Each stage tolerates the next being absent.

### 2.8 Reconciliation (the audits that keep the platform honest)

| Audit | What it compares | Today | Target |
|---|---|---|---|
| J1 slot ledger | expected txs (socket) vs expected rows (handler) vs committed (ack) vs landed (`pulse.trades`) | exists; breaks in `ingest_breaks` | kept; extended with "log events per height" as a fifth number |
| J7 finalized recount | one hour replayed at finalized vs held rows | exists; **miscalibrated** (98 % of slots flagged) | recalibrated (align filter sets; venues both paths decode); reports the fork-out rate daily |
| consistency parity | card counters vs fact-table folds per mint in a deploy band | exists (`consistency_parity.rs`) | kept; run continuously on a sample |
| log ↔ ClickHouse | confirmed-view events vs rows per height | n/a | 100 % or alert |
| board shadow | in-process fold vs consumer fold | exists (`board_shadow`) | the promotion gate for the out-of-process builder |
| backup drill | restore into scratch; row counts match | **never run** | quarterly, recorded |

## 3. What "reliable" means, per plane (SLO shape)

| Plane | Loss contract | Freshness | Availability |
|---|---|---|---|
| Ingest (adapter → log) | 0 facts lost while ≥ 2 of 3 brokers or the spool are available | provider latency + ≤ 10 ms produce | one chain at a time |
| Confirmed history (sink → ClickHouse) | 0 | settled lag p95 < 5 s | reads degrade to `STALE` with a replica; writes lag without one |
| Derived state (builder) | rebuildable | apply lag p99 < 1 s | standby ≤ 10 s |
| Real-time frames | lossy with repair (rev 5) | board age p95 < 1 s | relays replicated; `STALE` never silent |
| Money | 0 duplicate execution | — | fail closed |

## 4. Diagram

```mermaid
flowchart TB
  P["provider"] -->|"outage: rotate provider, resume from height, finalized backfill beyond 20 min"| A["adapter (leader + standby, fenced)"]
  A -->|"broker down: spool to disk 20 GiB"| L[["log R3"]]
  L -->|"CH down: lag on cursor ≤ 7 d"| S["sink"] --> CH[("ClickHouse + backups (drilled)")]
  L -->|"crash: checkpoint + replay ≤ 1 min; standby ≤ 10 s"| B["builder"]
  B -->|"Redis down: publishing pauses, apply continues"| R[("Redis leaf")]
  R -->|"relay lag: STALE, resync, snapshot"| W["relays"]
  L -->|"crash mid-buy: intents + resolver"| BOT["bots"] --> PG[("Postgres")]
  DLQ[["dlq.{chain}.* (owned, paged)"]]
  A -.-> DLQ; S -.-> DLQ
```
