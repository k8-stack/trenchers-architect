# Reliability and failure model (rev 2)

*Rev 2, 2026-09-14, updated after the independent review (`architecture-review.md` §2). For each failure, the table gives today's behaviour, the target behaviour, how it is detected, how it recovers, and its RTO/RPO target.*

*Sources:*
- *Today's behaviour is cited to the evidence reports: A = `research/code-trace-evm-lane.md`, B = `research/code-trace-solana-platform-redis-clickhouse.md`, C = `research/code-trace-serving-path.md`, D = `research/live-measurements-2026-09-14.md`, E/F = research.*
- *Target behaviour follows `target-architecture.md` and ADR-001…016.*

*Stage labels refer to `migration-plan.md`: 0 safety floor (0.1–0.11), 1 in-process abstraction (incl. 1.7 st-market), 2 durable boundary, 3 monolith split + Redis reduced to `redis-rt` + Kubernetes Lease / Postgres epochs, 4 storage HA, 5 chains, 6 regions.*

*RTO is the time until the user-visible function is restored. RPO is the data that can be permanently lost. "RPO 0" means nothing is lost once recovery has run; lag is allowed.*

---

## 1. Design stance

1. **Failure degrades to lag or `STALE`, never to loss or wrong data.** Every consumer can fall behind and catch up from a durable source it does not own:
   - log, then raw spool, then provider.
2. **Every singleton is fenced.**
   - Leadership is a Kubernetes `Lease` (linearizable within a cluster); the fencing epoch is minted from a **Postgres sequence** at acquisition, so it is strictly monotonic even across a standby-home promotion in another cluster.
   - The epoch travels in `producer.epoch` on every event and on every leader-gated Postgres write.
   - Consumers discard a lower-epoch event **only when its cursor is greater than the handover cursor, tracked per partition**. Events the old leader legitimately produced before handover, still in flight on a slow partition, are kept (review C3).
3. **Nothing on the ingest path blocks the provider socket.**
   - Overload becomes a byte-bounded spool, then an explicit `CoverageGap` marker.
   - It never becomes a provider disconnect or an unbounded buffer.
4. **Money fails closed on Postgres, never on Redis; market data fails open to `STALE`.**
   - A missing idempotency record, intent row or epoch refuses the action; all of these live in Postgres.
   - A Redis failure never refuses a trade: money-route rate limits degrade to an in-process limiter.
   - A missing frame shows a stale badge and triggers resync.
5. **Every dependency call has a deadline.** Today redis-rs has no response timeout anywhere (B risk 8), and the EVM lane has no RPC, insert or Redis timeouts (A §9.2). Both turn partitions into silent hangs.
6. **Cross-token outputs are cut at complete heights.** `HeightMarker{Confirmed}` carries `events_per_partition[]` and `event_id_xor`. Per-token folds apply on arrival (per-partition order is sufficient for one token). Cross-token outputs (boards, cohorts, bundles, state digests) and every sink batch are cut only at heights whose markers show all partitions complete, which makes the leader, the standby and a replay produce identical outputs (review C1–C2).

---

## 2. Failure scenarios

### 2.1 Ingestion and providers

| Scenario | Today (evidence) | Target behaviour | Detection | Recovery | RTO / RPO target |
|---|---|---|---|---|---|
| **RPC / provider failure (hard down)** | **Solana:** single LaserStream endpoint (`fra`); fallback code exists but is not armed in prod. The SDK retries 240 × 5 s (~20 min) before the app sees an error. Resume is disabled, so the resubscribe lands at the live edge and the hole is healed into ClickHouse only, never into RAM or tee consumers (B §1.1–1.2, risk 12). **EVM:** one Alchemy key, no failover, no timeouts. A black-holed connection freezes the single main task with no liveness probe (A §2.1, §9.2, risk 3). | ≥ 2 providers per chain from the registry, raced or hot-standby. Per-call deadlines; app-level detection of a silent session within `2 × block/slot time + 2 s`, not SDK retry exhaustion. The switch emits `CoverageGap{from,to}` on `ctl.{chain}`. A backfill job fills the gap from the surviving provider (replay, `getBlock`, `eth_getBlockReceipts`) into the raw spool and the log. | `dp_chain_head_age_seconds{chain,provider}` > threshold; `dp_provider_session_state`; `st_indexer_stream_resubscribes_total` (exists) | automatic failover; gap backfill; reconciliation of the range (§9) | failover ≤ 30 s; RPO 0 (gap filled within 15 min) |
| **Provider degradation** (slow, partial filter delivery, stale head) | Nothing compares the provider head with an independent head. EVM never calls `eth_chainId`, so a mis-set URL indexes another chain as `robinhood` (A §2.1). ft-1's tee copy stores 4–10 % fewer trades/day than prod and nobody noticed (D §5). | Head tracker compares each provider's head with the other provider and with a cheap public head (`getSlot`, `eth_blockNumber`). A provider lagging > N heights or below an expected-event-rate floor is demoted. Chain id is verified at boot; mismatch refuses to start. Per-range event counts are compared across providers during races. | `dp_provider_head_lag_heights{chain,provider}`; `dp_events_produced_total` rate vs 7-day same-hour baseline; reconciliation mismatches | demote provider; backfill the degraded range | detect ≤ 2 min; RPO 0 |
| **Ingestion worker crash** | **Solana:** `Recreate` singleton. The lock is not released on shutdown (+≤ 30 s). HTTP binds only after leadership, hydrate and ClickHouse DDL, so `pulse.*` is down 60–90 s. Resume is off, so the RAM hole is permanent. Replay paths double-fold additive MVs (B §7.1, risk 2, 4, 5). A CH outage at restart crash-loops (`ensure_schema`, no retry; B risk 7). **EVM:** RAM-only holder, cohort and sniper state is rebuilt by RPC catch-up; no probe (A §10, §14). | Ingest does nothing users read. A cold standby takes the fenced lease (≤ 15 s), reads the last produced cursor from the log tail, and resubscribes from `cursor − overlap`. The adapter dedupe window drops re-deliveries. State, sink and st-market continue from the log. Boot never depends on ClickHouse. | lease-holder change; `dp_ingest_lag_seconds` spike; `dp_dedupe_dropped_total{reason="overlap"}` | automatic | serving unaffected; ingest resumes ≤ 30 s; RPO 0 |
| **Ingestion leader split-brain** (two processes believe they lead) | Solana publishing is Lua-fenced on the Redis lock value (B §7.1). CH writes are not fenced. **EVM:** no lease at all; two replicas would oscillate the watermark (read-modify-write without CAS) and double-fold MVs (A §10, risk 5). st-api: six unfenced leader locks, sticky on error; st-botd: no lease (B risk 10). | Kubernetes `Lease` for leadership; epoch minted from a Postgres sequence at acquisition. Every `ChainEvent` carries `producer{epoch,seq}`. The broker uses an idempotent producer. The new leader records a **handover cursor** in `ctl.{chain}`; consumers discard lower-epoch events **only for cursor > handover cursor, per partition** (counted), so pre-handover events in flight are kept. The sink writes deterministic versions, so a zombie's accepted events are idempotent duplicates. | `dp_epoch_rejected_total{chain,consumer}` > 0; two lease holders observed | zombie self-terminates on failed renew; no data repair needed | 0 user impact; RPO 0 |
| **Provider replay window exceeded** | 2026-09-09: a 3.3 M-slot-stale watermark was sent to Helius, refused, and the pod resubscribed into the same refusal: ~36 min without ingest. The kill switch `ST_RESUME_FROM_SLOT=0` is pinned since (B §1.2). LaserStream fork-true window ≈ 20 min, replay ≈ 24 h (E §2.9). | The resume planner resumes from its own cursor. If the provider refuses (or the gap exceeds the provider window from the registry), it subscribes at the live edge immediately and emits `CoverageGap`. The gap is filled from the **raw spool** if we already hold it, otherwise from RPC backfill. Never retry into the same refusal. | `dp_resume_outcome_total{outcome}`; coverage-gap heights | automatic | live ingest ≤ 30 s; history RPO 0 via backfill |
| **Corrupted / invalid block, decoder panic (poison event)** | UNVERIFIED how a panic inside the ~4,600-line handler closure (`st-indexerd.rs:1688…`) propagates. The EVM indexer runs on one sequential task, so any hang or panic stops everything (A §0.7). No DLQ anywhere. | Decoders run per frame under `catch_unwind` with a per-venue failure budget. A failure emits `DecodeFailure{raw_ref, venue, error}` to `dlq.{chain}.v1`; the raw frame stays in the spool. The venue is quarantined (circuit open) after N failures/min while other venues continue. Golden-vector CI per venue; parser-drift detection (program/IDL upgrade) opens a ticket. | `dp_dlq_events_total{chain,consumer="ingest",venue}`; venue circuit state | fix decoder → redrive: re-decode the DLQ'd height range from the raw spool (§6) | other venues unaffected; affected venue RPO 0 after redrive |
| **Raw spool gap** (Blob write failure, writer backlog) | No raw spool exists. | The writer is best-effort and never blocks the socket. Its bounded buffer overflows into a `SpoolGap{from,to}` record in the manifest. The canonical log is unaffected. The gap is filled asynchronously from provider replay or RPC into the same object layout. | `dp_raw_spool_completeness_ratio{chain}` < 1 for finalized ranges older than 1 h | backfill job | RPO 0 for spool within provider window; alert if the window closes first |
| **Alpenglow / protocol change** (Solana finality 2026-09-28, 200 ms slots, tx v1; E §0.3) | Commitment is fixed at `processed` and SlotGate is on paper only. Decoders assume the legacy tx layout, and nothing in code is keyed to vote semantics beyond metrics. | **Stage 0.10 (before 2026-09-28):** audit today's indexer for slot-time, vote and commitment assumptions (slot→time caches, `blocks_meta`, recount/J7, tx layout), add tx v1 golden vectors, and watch ingest lag, decode failures and slot-ledger metrics through activation. **Target:** the finality model is registry configuration per chain with versioned tracker modules; a new mode ships dark and is shadow-compared. Decoders get tx v1 golden vectors before activation. Event-rate and marker-rate dashboards are annotated with protocol activation epochs. | shadow tracker disagreement; decode failure rate; slot-time metric | flip tracker version via config bundle; redrive failed ranges | no outage; RPO 0 |

### 2.2 Durable plane (log, spool, ClickHouse, Keeper)

| Scenario | Today | Target behaviour | Detection | Recovery | RTO / RPO |
|---|---|---|---|---|---|
| **Broker / log failure (single AZ, broker node)** | No log. The only inter-process transport is lossy pub/sub (B risk 9). | The Event Hubs tier (Standard or Premium, chosen by the Stage 2b bake-off) is zone-redundant where the tier supports it (ADR-004); clients retry with backoff. | produce error rate; `dp_log_produce_latency_seconds` p99 | automatic | ≤ 1 min; RPO 0 |
| **Broker regional incident** (Event Hubs unavailable in Germany West Central) | n/a | The ingest **producer spool** (local disk, sized ≥ 6 h at peak) absorbs events, and ingest keeps running. State, sink and bots lag and show `STALE`; st-market serves last state. On recovery the spool drains in cursor order. If the outage outlives the spool, events are re-derived from the **raw spool** (re-decode). With a standby home (Stage 6), geo-replication promotes the secondary namespace in < 2 min (F §2.4); consumers seek by chain cursor, not offset (ADR-014), so offset divergence does not matter. | `dp_producer_spool_bytes{chain}` rising; consumer status `STALLED` | automatic drain; manual geo-promote | data RPO 0; freshness RTO = outage + drain |
| **ClickHouse replica/node failure** | Single node: charts and history blank, every EVM route 502s, Solana writes dropped after retries (8,696 flush errors/7 d even without outage; D §6.2). An indexer restart meanwhile crash-loops (B risk 7, C §8). | 1 shard × 2 replicas (ADR-005). chproxy routes reads to the surviving replica. The sink fails over to the other replica (sink-side logic, `insert_quorum=1`); replication catches up the returning node. | chproxy backend health; `ClickHouseReplicaDown`; `system.replicas` delay | automatic; node replaced by operator | reads ≤ 1 min; RPO 0 |
| **ClickHouse cluster failure** (both replicas, disk loss, bad migration) | **No backups of any kind** (`system.backups` empty, no CronJob, no snapshots; D §6.3). Loss of the 512 Gi disk is unrecoverable beyond what can be re-walked from the chain. | History routes return explicit 503 `history_unavailable`; boards, terminals' live edge and bots continue from `st-state`. Sink consumers lag (log retention 7 d). Restore from native `BACKUP` in a separate storage account (ADR-005 §8), then seek sink cursors to the backup's recorded checkpoint and replay the log, or the raw spool if older than 7 d. | cluster down alerts; restore drill evidence | restore runbook R-CH-1 | RTO ≤ 4 h (hot tables first); RPO 0 via replay |
| **Keeper quorum loss** | No Keeper exists. | Replicated tables go **read-only** when Keeper is unavailable (F §1.1). Reads continue; sink inserts fail, retry with backoff and lag. No ClickHouse node restarts during the incident. Restore quorum; last resort is Keeper recovery mode (F §1.1). | Keeper `mntr` metrics; insert error class `TABLE_IS_READ_ONLY` | runbook R-CH-2 | writes ≤ 30 min; RPO 0 (log holds) |
| **ClickHouse overload** (read storm) | Reads and writes share one node and one user (56 concurrent). 2,476 60 s timeouts/day; memory peaks at the 24 Gi limit; heavy reads kill inserts (D §6.3, C §5). | chproxy per-workload users and queues. Reads go to replica B; the sink writes to A. Workload scheduling caps `max_concurrent_queries` and `max_bytes_per_second` per user. Public routes only hit rollups, projections or bounded windows (ADR-008). | `ch_query_timeouts_total{user}`; chproxy queue rejections | load-shed with 429/503 reason | no write impact |
| **Postgres primary saturation** (Supabase compute exhausted) | Already measured: on 2026-08-23 the st-api HPA cap was cut 6 → 3 because Supabase Micro query throughput saturated and st-api returned 500s (`k8s/frankfurt/apps/hpa.yaml:42-49`). `require_auth` queries Postgres on every authenticated request (C §1.1). | Stage 0.9: Supabase compute step + st-api session/auth cache (auth reads leave the per-request path). Every new Postgres table (intents, `bot_commands`, epochs, award log, cursors) carries a row-rate budget (T18). Money writes keep priority: per-service connection budgets, background jobs shed first. | Supabase CPU / IO wait; pooler client wait p99 > 50 ms; st-api 5xx on authenticated routes; `pg_stat_statements` mean time (T18) | shed background jobs; compute step; then read offload | reads keep working from session cache; trading degrades to slower, never duplicated |
| **Postgres primary outage** (Supabase incident, failover) | Every authenticated st-api request fails; bots, orders and notifications stop; st-api replicas cannot boot (boot migrations) (C §1.1, §6). | **Trading halts by design**: intents, idempotency and `bot_commands` fail closed, so nothing executes without a durable record. Market data (ingest, log, state, sink, st-market, ws) is unaffected: none of it needs Postgres on the request path. Authenticated reads continue from the session cache until TTL. Ingest/state keep their current Kubernetes Lease; **epoch minting** is only needed at lease acquisition, so a leader change during the outage is deferred (the current leader keeps its lease; a crashed leader's chain goes STALE until Postgres returns). | Supabase status; PG connection errors; `dp_epoch_mint_failures_total` | Supabase failover / PITR per provider | trading RTO = Supabase recovery; market data unaffected; money RPO per Supabase PITR |

### 2.3 State, serving, Redis

| Scenario | Today | Target behaviour | Detection | Recovery | RTO / RPO |
|---|---|---|---|---|---|
| **st-state crash** | Equals an indexer crash (above). | The warm standby tails the log and promotes on lease loss (≤ 10 s, ADR-011). Publishing is fenced by the lease epoch, not the process. st-market read models keep the last snapshot and mark `STALE` after 5 s without ticks. | lease change; `dp_state_apply_lag_seconds`; ws `STALE` counters | automatic | ≤ 15 s; RPO 0 |
| **st-state checkpoint corruption** | Precedent: 2026-08-11, a Redis `maxmemory` plus `denyoom` then `HDEL` corrupted the snapshot and lost 465,945 cards. | The checkpoint carries a content digest verified at load. On mismatch, load the previous hourly Blob mirror (48 h retained) and replay from its cursor (longer replay, still bounded). If older than log retention, replay from the raw spool. | `dp_state_checkpoint_verify_failures_total` | automatic fallback | ≤ 10 min for Solana; RPO 0 |
| **st-market read-model divergence** (missed delta, bug) | Not applicable today: the singleton serves its own RAM. | Deltas carry monotonic `(epoch, tick)` per chain. A gap or epoch change triggers a snapshot re-fetch. A periodic digest of a sampled key set is compared with `st-state`; a mismatch triggers resync plus a counter. | `dp_read_model_resync_total{reason}`; `dp_read_model_digest_mismatch_total` | automatic resync | ≤ 5 s staleness |
| **API server failure** (st-market / st-api / ws pod) | st-api HPA 2–3 with no timeout or load-shed layer. Indexer HTTP is a singleton (60–90 s per deploy). evm-api has 1 replica. ws relays 2–3 (C §8). | N stateless replicas per region with PDBs, request deadlines, load-shed. ws clients reconnect with jittered backoff and `resume{epoch,tick}` (already implemented in the FE, C §2). | pod readiness; 5xx rate per route | Kubernetes reschedule | ≤ 30 s; no data |
| **redis-rt failure** (bus down or restarted empty) | One Redis for everything. Indexer loses its lease and exits 70; every WS plane goes dark; st-api, ws-server, st-botd and st-indexerd all **refuse to boot** without Redis; swap:idem and rate limits fail open (B §3, B2 §3.1–3.2). | `redis-rt` is disposable (ADR-002): state keeps folding; relays show `STALE`, reconnect, subscribe, and request snapshots; st-market read models fall back to the snapshot RPC. No service requires Redis at boot. Bots are unaffected (they read the log). Money-route rate limits fall back to in-process limiters, so **trading continues**. | `redis_up`; `ws_pulse_age_seconds`; relay reconnects | pod restart or reschedule | ≤ 60 s; RPO n/a (frames are not data) |
| **Coordination state loss (today's single Redis)** | Same single Redis. AOF off, RDB every 15 min (B §1): an empty restart loses `botcmd` commands; an RDB restore replays ≤ 15 min of them; `swap:intent` (sole copy) is lost; `swap:idem` fails **open** (B risk 3, C §6). | Not applicable in the target: there is no coordination Redis (ADR-002, review §5.6). Leases are Kubernetes `Lease` objects; epochs, intents, idempotency and `bot_commands` are Postgres rows. | — | — | — |
| **Kubernetes Lease / API-server (etcd) unavailable** | n/a (leases are Redis keys today) | Current lease holders keep leading until their lease duration elapses without renew; on renew failure they **stop publishing** (not the process), so a chain goes STALE rather than split-brained. No new leader can be elected until the API server returns. AKS control-plane SLA applies (the testing cluster runs the Free tier; prod should run Standard). | lease renew failures; `dp_lease_renew_failures_total{component,chain}` | automatic on API-server recovery | chains STALE for API-server outage duration; RPO 0 |
| **Postgres epoch mint fails at lease acquisition** | Today a failed Supabase epoch mint leaves the board publisher silently publishing nothing for the whole term (B risk 15). | The would-be leader **refuses to publish** and alerts (no silent unfenced term), releases the lease and retries with backoff. The previous leader, if alive, is unaffected. | `dp_epoch_mint_failures_total`; page if a chain has no publishing leader for 2 min | automatic retry; Postgres recovery | STALE until mint succeeds; RPO 0 |

### 2.4 Regions and network

| Scenario | Today | Target behaviour | Detection | Recovery | RTO / RPO |
|---|---|---|---|---|---|
| **Edge region failure** | No regions. | Cloudflare health checks remove the pool and users re-steer to home or the next edge. ws reconnect plus resume; history reads are home anyway. | CF pool health; synthetic ws probe per region | automatic | ≤ 60 s; no data |
| **Home region failure** | One cluster (Germany West Central); no DR. Precedent: 2026-08-02 Azure live-migration froze the only `servearm` node for 13 min and took the product down (memory: azure-live-migration-outage). | Before a standby home exists (Stage 6 trigger): chains homed there go `STALE` everywhere; edges keep serving last state read-only; no money double-execution (single writer). With a standby home: promote by runbook R-REG-1 (next section). A standby home is a **full home stack** (broker namespace, ClickHouse cluster + Keeper restored from backups, which takes hours for ~300 GiB, not minutes). | home health; all chains' freshness SLO breached simultaneously | runbook | without standby: region RTO. With standby: **degraded read service ≤ 30 min**; **trading RTO = Supabase promotion (UNVERIFIED whether Supabase read replicas can be promoted)**; history reads after ClickHouse restore; market-data RPO ≤ async geo-replication lag |
| **Network partition, intra-region** (pod IP black-hole, node freeze) | redis-rs has no response timeout, so hangs last minutes. `st-api:writers:leader` stays sticky on error, so a partition yields double leaders. The EVM main task hangs with no probe (B §3.4, risk 8; A risk 3). | Deadlines on every call; liveness probes that exercise the main loop; fenced leases (epoch) so a partitioned leader cannot publish or write accepted data; money fails closed. | deadline-exceeded counters; lease epoch changes | automatic | ≤ 30 s |
| **Network partition, cross-region** | n/a | Edge `rt` consumers stall and show `STALE` after 5 s. Writes proxied home fail fast with a retryable error (never queued for later execution). No edge writes anything authoritative, so there is no reconciliation after heal; consumers seek by cursor. | edge consumer status `STALLED` | automatic resume | = partition duration; RPO 0 |

### 2.5 Delivery semantics and chain events

| Scenario | Today | Target behaviour | Detection | Recovery | RTO / RPO |
|---|---|---|---|---|---|
| **Duplicate delivery** | The Solana registry has no signature dedupe. SDK 31-slot replay on clean EOF, venue trades in a resume band and `gap_heal` re-inserts can double-fold additive MVs (B §5.4). EVM insert-once set is keyed `(block_number, log_index)` without `tx_hash`, in RAM only; no dedup token (A §8). CH dedup tokens protect only 10 k blocks / 1 h (F §1.3). | Dedupe at the adapter (window over provider re-delivery, reconnect replay, racing providers) **and** in every consumer by `event_id` (ADR-014). Facts are ReplacingMergeTree with deterministic versions, so duplicate facts collapse at merge (hot tier; warm-tier partitions only change via staging + `REPLACE PARTITION`). **Additive rollups are not replay-safe by themselves**: fast retries are covered by the cursor-range dedup token (≤ 1 h / 10 k blocks), and any other non-live insert (older replay, DLQ redrive, `decoder_version` bump) **must rebuild the affected rollup partitions** from facts (ADR-005). Bots and money are keyed by intent. | `dp_dedupe_dropped_total{chain,layer,reason}`; reconciliation of counters vs confirmed facts | none needed | RPO 0; no double count |
| **Delayed delivery** (late event for a closed window) | EVM: "a closed minute stays closed for a delayed trade" (commit `337085be1`), so the live bar and stored trades can disagree. Solana CH MVs fold by insert, not by correction. | Event time is authoritative; consumers keep a per-chain watermark = last confirmed height. `st-state` applies late provisional events and emits `corrected` frames for affected bars. ClickHouse receives confirmed rows only, so rollups fold in event time with no retraction. | `dp_late_events_total{chain,consumer}` with lateness histogram | automatic | no loss |
| **Out-of-order delivery** | Solana lanes hash by single non-quote mint, so order holds per mint; multi-mint txs go to lane 0; block meta is broadcast (B §Q2 hop 3). Pub/sub order is per channel only. | Topic partition key = token/market, so order holds per key. Cross-key order is not assumed; instead `HeightMarker{Confirmed}` carries `events_per_partition[]` and `event_id_xor`, and cross-token outputs and sink batches are cut only at **complete heights**. Consumers checkpoint the **max complete height** plus per-partition positions; markers on `ctl` are single-partition ordered by height. | cursor regression counter | n/a | n/a |
| **Chain reorganization, shallow** (within confirmation depth) | Solana: no un-apply, phantoms measured (11,879 in 7 d via recount) but never retracted. EVM: `block_hash` dropped, `removed:true` ignored, `build_tombstone` has no caller, orphaned socket trades persist in trades, MVs and frames (B §5.5; A §7). | The adapter emits `Dead`/`Undo` markers (parent-hash mismatch, slot status, `removed:true`). `st-state` evicts provisional structural effects and re-applies canonical ones; clients receive `corrected` frames. ClickHouse never saw the rows (confirmed-only, ADR-009). | `dp_reorg_depth` histogram; markers `status="dead|undo"` | automatic | RPO 0; UI correction ≤ 1 s |
| **Chain reorganization, deep** (beyond configured depth, or a confirmed-level rollback) | Undetected. | Detected as a parent-hash or finality contradiction on an already-confirmed height. Page. Run R-REORG-1 (next section): re-derive the range from raw spool/provider; write corrected facts with new deterministic versions and `is_deleted` rows **using the old sort key** of every re-placed or retracted event (placement looked up in the `sink_batches` ledger); rebuild the affected rollup partitions; re-emit corrections to state; raise depth in the registry if depth p99.99 approaches it. | contradiction alert (page) | runbook | ≤ 1 h correction; RPO 0 |

### 2.6 Change management

| Scenario | Today | Target behaviour | Detection | Recovery | RTO / RPO |
|---|---|---|---|---|---|
| **Deployment rollback** | Solana: `Recreate`, so every rollout (15 distinct indexer pods in 7 d, D §6.1) is a market-data outage. Deploying the robinhood branch as prod would re-arm the 09-09 resume outage (B §1.2). EVM rollback re-applies the manifest at the previous SHA (A §1). | Canonical schema versioned in topic name (`evt.{chain}.v1`); consumers accept N and N−1 minor versions. Event identity is deterministic, so rolling back ingest re-emits identical ids and dedupe absorbs overlap. State rolls via standby (deploy standby, verify digest parity, swap lease). st-market rolls pods. Config bundle versions allow instant config rollback (ADR-016). | deploy markers on dashboards; SLO burn during rollout | pipeline revert | ≤ 10 min; RPO 0 |
| **Schema migration failure — ClickHouse** | The indexer runs `ensure_clickhouse_schema_from_env()` at boot (crash-loop if CH is down). The EVM MV pass is a manual `migrate.sh` step that scales ingest to 0. Migration numbers collide across trees (B §4.3; A §1; ADR-015). | Migrations are Kubernetes Jobs, never service boot. Expand/contract: create `*_v2`, sink dual-writes, parity for 7 d, then switch reads, then drop. MV backfills run from the log/spool into shadow tables, not by truncating live tables. CI guard fails on duplicate migration versions. | Job failure; parity job mismatch | abort Job; reads stay on v1 | no user impact; RPO 0 |
| **Schema migration failure — Postgres** | st-api runs `run_migrations` at boot on every replica with an advisory lock and `lock_timeout 60s` (C §1.1). A bad migration blocks all replicas' boot. | A migration Job before rollout; expand/contract; non-home replicas never migrate; Supabase PITR as last resort. | Job failure | revert migration or PITR | ≤ 30 min; money RPO per Supabase PITR |

---

## 3. Failure and recovery diagrams

### 3.1 The replay ladder (every consumer)

```mermaid
flowchart TD
  START(["consumer boots or detects a gap<br/>needs events from cursor C"]) --> CK{"local checkpoint<br/>digest valid?"}
  CK -- no --> MIR["load previous Blob mirror<br/>C := mirror cursor"] --> LOGQ
  CK -- yes --> LOGQ{"C within log retention<br/>(7 d)?"}
  LOGQ -- yes --> SEEK["seek evt/ctl.{chain} by cursor<br/>(timestamp index → scan to C)"] --> APPLY
  LOGQ -- no --> SPOOLQ{"heights ≥ C present<br/>in raw spool (30 d)?"}
  SPOOLQ -- yes --> REDEC["re-decode spool bundles<br/>→ identical event_ids"] --> APPLY
  SPOOLQ -- no --> PROVQ{"provider archive covers C?<br/>(EVM archive RPC, Solana getBlock)"}
  PROVQ -- yes --> BACKFILL["backfill job → spool → re-decode"] --> APPLY
  PROVQ -- no --> GAP["declare permanent CoverageGap<br/>page owner, mark data product"]
  APPLY["apply idempotently by event_id<br/>(FinalityGate view)"] --> LIVE{"caught up to<br/>live edge?"}
  LIVE -- no --> APPLY
  LIVE -- yes --> LEASE["take publishing lease (state)<br/>/ resume commits (sink)"]
```

### 3.2 ClickHouse cluster outage, sink lag and catch-up

```mermaid
sequenceDiagram
  autonumber
  participant ING as st-ingest-svm (solana)
  participant LOG as Event Hubs evt/ctl.solana
  participant ST as st-state solana
  participant SK as st-sink solana
  participant CH as ClickHouse home cluster
  participant MK as st-market
  participant U as user

  ING->>LOG: ChainEvents + height markers (unaffected)
  LOG->>ST: provisional view (unaffected)
  ST-->>MK: snapshot + deltas (boards, live candles)
  Note over CH: both replicas down (disk loss / bad migration)
  SK->>CH: INSERT batch (cursor 312,004,881)
  CH--xSK: connection refused
  SK->>SK: backoff with jitter, do not commit cursor
  MK->>CH: history query (candles > live ring)
  CH--xMK: unavailable
  MK-->>U: live board OK, history 503 history_unavailable
  Note over SK: consumer status STALLED → ticket, then page after 15 min
  Note over CH: restore R-CH-1 from BACKUP (separate storage account)
  CH-->>SK: restored, ingest_checkpoints says cursor 311,900,000
  SK->>LOG: seek by cursor 311,900,000 (within 7 d)
  loop catch-up at batch 100k rows
    LOG->>SK: events
    SK->>CH: INSERT complete-height batch (cursor-range dedup token, sink_batches pending)
    SK->>CH: mark sink_batches committed, advance checkpoint
  end
  Note over SK,CH: replay older than the dedup window, so rebuild rollup partitions for the replayed range
  MK->>CH: history queries resume
  Note over SK,CH: reconciliation: sink_batches counts and event_id_xor = ctl marker counts per height range
```

### 3.3 Home-region loss with a standby home (Stage 6, trigger-gated)

```mermaid
sequenceDiagram
  autonumber
  participant CF as Cloudflare steering
  participant H as Home region (GWC)
  participant S as Standby home
  participant EH as Event Hubs geo-replication
  participant PG as Postgres (Supabase)
  participant OP as operator

  H--xCF: health checks fail (ingest, st-market, ws)
  CF->>S: re-steer read and ws hostnames to standby pools
  Note over S: st-state warm from replicated log, read-only,<br/>boards STALE until promotion
  OP->>OP: R-REG-1 decision (outage > 15 min or confirmed regional incident)
  OP->>EH: promote secondary namespace (async geo-rep, < 2 min)
  OP->>PG: promote replica / PITR per Supabase policy (money single writer moves)
  OP->>S: acquire Kubernetes Leases in standby cluster, mint higher epochs from promoted Postgres
  S->>S: st-ingest starts from last replicated cursor, CoverageGap for tail loss
  S->>S: backfill gap from providers into standby raw spool
  S->>EH: produce with higher epoch
  S-->>CF: write hostname re-pointed to standby
  Note over H: if old home returns: its epochs are lower, consumers discard its events<br/>for cursors beyond the recorded handover cursor
```

---

## 4. Retry strategy

| Hop | Retryable errors | Policy | Budget / cap | Honours `Retry-After` | On exhaustion |
|---|---|---|---|---|---|
| provider stream (gRPC, WSS) | disconnect, `UNAVAILABLE`, silent session | exponential 0.5 s → 15 s, full jitter; **switch provider after 2 failures or 1 silent-session detection** (not after SDK exhaustion) | infinite, with provider rotation | n/a | `CoverageGap` + backfill |
| provider RPC (JSON-RPC, HTTP) | 429, 5xx, timeout | exponential 200 ms → 5 s, full jitter; per-call deadline 3 s (backfill 20 s) | per-chain retry token bucket (≤ 10 % of calls); circuit breaker per provider | yes | fail call; caller decides (backfill reschedules) |
| producer → broker | throttled (`ServerBusy`), timeout, leader move | librdkafka idempotent producer retries within `delivery.timeout.ms` 30 s; then **local spool** | spool byte cap per chain (≥ 6 h at peak) | n/a | spool full → ingest keeps socket, drops to raw-spool-only and emits `CoverageGap` on recovery |
| sink → ClickHouse | network, `TOO_MANY_PARTS`, `TABLE_IS_READ_ONLY`, 5xx | exponential 1 s → 60 s, full jitter; identical batch contents on retry | unbounded while log retention allows; alert at 15 min lag | n/a | never drop; lag |
| state → redis-rt publish | network, timeout (deadline 250 ms) | no retry: drop the tick, count it, next tick carries state (ack-gated tick protocol) | — | n/a | relays resync |
| st-market → ClickHouse (via chproxy) | timeout, 429 from chproxy | **no retry on user path**; one hedged retry for idempotent small reads | per-route deadline (§observability SLOs) | yes (chproxy) | 503 with reason; cached stale if allowed |
| st-api money → Postgres | timeout, failover | 1 retry after 100–300 ms jitter, then refuse | deadline 2 s | n/a | **fail closed** with retryable error to client |
| st-api money → redis-rt (rate limit) | timeout, connection error | no retry | deadline 250 ms | n/a | **degrade to in-process limiter**; never refuse the trade for a Redis error |
| ws client → relay | disconnect | FE backoff 1.5 s × 2ⁿ ≤ 15 s, jitter ×[0.7, 1.3] (exists, C §2) | infinite | n/a | STALE badge |
| edge `rt` consumer → home broker | network | exponential 1 s → 30 s | infinite | n/a | STALE |

Rules: retries are **never** layered (only one layer owns retries per hop); every retry loop increments `dp_retries_total{hop,outcome}`.

## 5. Idempotency

| Where | Mechanism |
|---|---|
| Adapter | `event_id = H(chain, signature/tx hash, ix path/log position within the tx receipt, kind)`, height-independent on every chain; `block_hash` rides in the envelope for finality, never in identity (ADR-014); dedupe window sized to max(reconnect replay, provider race overlap, lease-handover overlap) — Solana ≥ 256 slots, EVM ≥ max(confirmation depth × 4, 1,000 blocks) |
| Broker produce | Kafka idempotent producer (PID + sequence) within a producer session; cross-session duplicates handled downstream |
| st-state | per-chain seen-set of `event_id` for the provisional window (persisted in checkpoint); field-class apply makes latest-wins fields naturally idempotent |
| st-sink → ClickHouse | confirmed-only rows; `ReplacingMergeTree(ver)` with `ver` deterministic from `(commitment_rank, correction_seq, event_id)`; batches are **complete-height** cursor ranges with `insert_deduplication_token = {chain}:{from}-{to}` for fast retries (1 h window); rollup partitions rebuilt for any non-live insert; checkpoint via the pending/committed `sink_batches` protocol (ClickHouse has no multi-table atomic insert) |
| Bots / money | Postgres `order_intents` keyed by intent id (sign → store signature + last valid block height → broadcast → resolver); `swap:idem` retired to Postgres (ADR-002) |
| Notifications | row-first in Postgres keyed by `(user, event_id)`, then push |

## 6. Checkpointing

| Consumer | Checkpoint content | Stored in | Frequency | Written atomically with output? |
|---|---|---|---|---|
| st-ingest | last produced cursor per chain, producer epoch/seq, dedupe window digest | broker (tail of `ctl.{chain}`) + local PVC | every marker | yes (marker is the output) |
| raw spool writer | manifest row per bundle `(from,to,frames,bytes,hash,filter_version)` | **Blob index objects** (not Postgres, to keep load off the money database) | per bundle | yes |
| st-state | state + max contiguous cursor + dedupe window + `(epoch,tick)` | local PVC; Blob mirror hourly (48 h) | 60 s | yes (single snapshot) |
| st-sink | complete-height cursor + per-batch counts and `event_id_xor` | ClickHouse `sink_batches` ledger: row written `pending` before the data insert, marked `committed` after; on restart, `pending` batches are verified against the ledger counts and re-inserted with the same token or rebuilt | per batch | no multi-table atomicity; the pending/committed protocol makes it recoverable |
| bots | last processed cursor per shard (informational — bots resume at live edge) | Postgres | per minute (not per decision, to bound Postgres writes) | n/a |
| edge rt consumer / st-market read model | `(epoch, tick)` per chain | memory | continuous | n/a (snapshot on gap) |
| backfill jobs, heal gates (today Redis-only: `backfill7d:*`, `heal:*`) | job cursor, status | Postgres control tables | per range | yes |

## 7. Replay

Order of sources (§3.1): **log (7 d) → raw spool (30 d) → provider archive**. Replay rules:
1. Replay is always by chain cursor into the same idempotent apply path; there is no separate "replay code".
2. Replays into ClickHouse write deterministic versions; no `TRUNCATE` of live tables (today's EVM MV pass truncates, A §1). Any replay outside the dedup window rebuilds the affected rollup partitions; replays into warm-tier partitions go through a staging table + `REPLACE PARTITION`, never plain inserts (the warm volume does not merge, so duplicates would never collapse; review C5).
3. Large backfills read columnar batches from the raw spool or ClickHouse, not message-by-message from the broker (Goldsky: 12× faster; E §2.5).
4. Replays run under the `backfill` ClickHouse user and chproxy class, never the `sink` or `market` budget.

## 8. Dead-letter handling

| Consumer | DLQ | Content | Alert | Redrive |
|---|---|---|---|---|
| st-ingest decoders | `dlq.{chain}.v1` (one DLQ topic per chain; `consumer` header distinguishes producers) | raw spool reference (object + frame index), venue, decoder version, error | ticket at > 0/h per venue; page when a venue circuit opens | fix decoder → `redrive --chain --from --to` re-decodes spool range, emits with original ids |
| st-sink | `dlq.{chain}.v1`, `consumer=sink` | event + target table + ClickHouse error | ticket; page if > 0.1 % of batch rows | fix schema/data → redrive; **rollup partitions for the redriven range are rebuilt** |
| st-state | `dlq.{chain}.v1`, `consumer=state` | event + apply error | ticket | redrive through normal apply |
| bot control commands | `bot_commands.status = 'dead'` in the Postgres queue | command + attempts + last error | page (money-adjacent) | manual after investigation |

Poison events never block a partition: after N (default 3) failed attempts the event goes to the DLQ and the consumer advances.

## 9. Backpressure (end-to-end policy)

| Stage | Bound | Overflow policy | Metric |
|---|---|---|---|
| provider socket → adapter | **never blocks** (today Solana lanes `await` and can block the socket, B §Q6) | adapter ring (byte-bounded, e.g. 512 MB) → if full, stop decoding low-priority venues first, then emit `CoverageGap` and rely on raw spool | `dp_ingest_ring_bytes`, `dp_coverage_gap_heights_total` |
| socket tap → raw spool writer | byte-bounded buffer | drop to `SpoolGap` record; backfill later | `dp_raw_spool_buffer_bytes` |
| adapter → broker | librdkafka queue bytes | local disk spool (bytes-capped) | `dp_producer_spool_bytes` |
| broker → consumers | pull consumers, fetch `max_bytes` | lag, not memory | `dp_consumer_lag_seconds` |
| st-state → redis-rt | bounded publish queue (bytes) | drop ticks (ack-gated protocol tolerates it) | `dp_state_publish_dropped_total` |
| redis-rt → relays / services | RESP3 push with bounded byte channel per subscription (today redis-rs pub/sub is unbounded, the OOM class, B risk 8) | drop + `resync` | `redis_push_dropped_total` |
| relay → ws session | per-session conflation (latest-wins per key; reliable lane 64 → `user_resync`; slow client disconnect 10 s; exists, C §3) | conflate, then resync, then disconnect 4008 | `ws_event_loop_lagged_total`, disconnects |
| user → st-market / st-api | per-route concurrency limit + deadline + per-IP/user rate limit | load-shed 429/503 with reason (today: no timeout or load-shed layer anywhere, C §1.1) | `http_shed_total{route,reason}` |
| st-market → ClickHouse | chproxy per-user queue + max concurrent | 429 to caller | chproxy metrics |
| sink → ClickHouse | batch size and 1 insert/s/table; parts count guard | slow consumption (lag) when `parts > 50 %` of throw | `dp_sink_lag_seconds`, parts gauge |

## 10. Recovery runbooks (to be written; drills trimmed after review)

**Drilled now (Stages 0–3), in the testing cluster once it has Prometheus (Stage 0.11):** R-CH-1, R-RED-2, R-ING-1. The others are written when their component exists and drilled at high scale (review §7).

| Id | Runbook | Drill cadence |
|---|---|---|
| R-CH-1 | ClickHouse cluster restore from backup + sink cursor reset + log replay + rollup rebuild | **monthly now** (restore into scratch, row-count parity) |
| R-RED-2 | Redis (`redis-rt`) wipe or loss: expect STALE → converge, trading unaffected | **monthly now** |
| R-ING-1 | Ingest leader failover / provider failover forced; gap backfill; reconciliation | **monthly now** (automated chaos) |
| R-CH-2 | Keeper quorum loss / recovery mode | written at Stage 4; drilled at high scale |
| R-CH-3 | Move a chain to another cluster (placement change) | before first move |
| R-LOG-1 | Broker regional outage: spool drain; spool overflow → raw-spool re-decode | written at Stage 2; drilled at high scale |
| R-LOG-2 | Broker swap (Event Hubs ↔ Redpanda) by cursor seek | at Stage 2 bake-off |
| R-ING-2 | Decoder poison: quarantine venue, fix, redrive from spool, rebuild rollups | per incident |
| R-REORG-1 | Deep reorg / confirmed rollback range rewrite (old-key retraction + rollup rebuild) | once on testing cluster with a synthetic fork before Stage 5 |
| R-ST-1 | st-state checkpoint corruption → Blob mirror → replay | written at Stage 3 |
| R-PG-1 | Postgres saturation / outage: shed background jobs, confirm trading halts cleanly and market data continues | written at Stage 0.9 |
| R-REG-1 | Home-region promotion to standby | twice a year once a standby exists |
| R-REG-2 | Edge evacuation | once an edge exists |
| R-MIG-1 | ClickHouse expand/contract migration abort | per migration |

## 11. Reconciliation

**Before multi-chain, only two pairs run** (review §7): log ↔ ClickHouse and state ↔ ClickHouse. The others are added when a consumer depends on them.

| Job | Compares | Granularity | Schedule | Stage | Action on mismatch |
|---|---|---|---|---|---|
| **Log ↔ ClickHouse** | `ctl` marker `events_per_partition` totals and `event_id_xor` per complete height range vs the `sink_batches` ledger counts and XOR (no table scan) | per chain × height range (Solana 1,000 slots; EVM 10,000 blocks) | hourly | 2c | re-sink range with the same token, rebuild rollups |
| **State ↔ ClickHouse** | per-token counters (trades, volume, holders) in `st-state` vs ClickHouse rollups over confirmed data | sampled 1 % of active tokens | every 15 min | 3 | resync token state; ticket if drift persists |
| **Spool ↔ log** | re-decoded `event_id` set from raw spool vs events on `evt.{chain}` | sampled bundles | daily | high scale (when a consumer depends on the spool) | ticket; redrive missing ids |
| **Provider ↔ provider** | event counts per range from primary vs secondary during races/backfills | per range | during races | when racing is enabled | demote provider |
| **Finalized recount (J7, recalibrated)** | our confirmed facts vs finalized block contents | per slot/block sample | daily | after recalibration | today J7 flags ~98 % of slots and is miscalibrated (memory: multi-chain-data-platform-architecture): recalibrate before its output gates anything |
| **Testing environments** | ft tenant counts vs prod per range | daily | daily | 2d | replaces today's unmeasured 4–10 % shortfall (D §5) |

Reconciliation results are metrics (`dp_reconcile_mismatch_total{chain,pair}`); Stage gates in `migration-plan.md` require zero unexplained mismatches for 7 days on the pairs active in that stage.
