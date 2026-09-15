# Migration plan (rev 2, amended after independent review)

*From today's production Solana stack (`origin/main` @ `3f057dbae`) and the Robinhood testing lane in `ft-1` (`origin/robinhood` @ `379403d60`) to the target in `target-architecture.md`, incrementally, with Solana and Robinhood serving users throughout. No rewrite: every stage splits one responsibility out of an existing process, runs old and new side by side behind a flag, proves parity, then deletes the old path.*

The brief's suggested order was: abstraction → durable ingestion boundary → responsibility off Redis → scalable processing → distributed storage → regions → more chains. This plan follows it with three deliberate changes, each justified by evidence:

1. **A Stage 0 comes first.** It is a safety floor, not architecture. Several of the problems it fixes are live in production today:
   - no ClickHouse backup of any kind;
   - Redis at `maxmemory`;
   - ClickHouse read timeouts at 0.23 % of queries;
   - swap idempotency that fails open;
   - a plaintext origin leg;
   - `robinhood` and `main` diverged, with migration numbers that collide.
2. **Moving responsibility off Redis is split across Stage 0 and Stage 3.** The pieces that need no new component (removing the aggregate `bots:events` publish, client timeouts, a `maxmemory` raise within the fork invariant, fail-closed money keys) cannot wait. The pieces that need a new home (checkpoint, leadership, control queue) arrive with the component that owns them, after which Redis is disposable.
3. **The market read API (`st-market`) moves into Stage 1**, ahead of the broker. The most user-visible pain is 60–90 s market-data outages on every indexer deploy (15 rollouts in 7 days; D §6.1), and a read model fed by an indexer snapshot RPC plus the existing Redis bus needs no broker (independent review §5.9).
4. **Additional chains (Stage 5) come before regions (Stage 6).** Chain #2 in production is a near-term business need. Regions are gated by measured triggers that have not fired (34 concurrent sessions; `scaling-and-capacity-model.md`). Stage 5 does not depend on Stage 6.

```mermaid
flowchart LR
  S0["Stage 0<br/>Safety floor & convergence<br/>(no new infra)"] --> S1["Stage 1<br/>Abstraction in-process + st-market<br/>registry · st-events · identity"]
  S1 --> S2["Stage 2<br/>Durable boundary<br/>2a raw spool · 2b log · 2c sink"]
  S2 --> S3["Stage 3<br/>Split the monolith<br/>st-state · ingest-only · Redis disposable"]
  S2 --> S4["Stage 4<br/>Storage HA<br/>replicas · Keeper · tiering"]
  S3 --> S5["Stage 5<br/>Additional chains<br/>Robinhood prod-grade → Base/BSC"]
  S4 --> S5
  S3 --> S6["Stage 6 (trigger-gated)<br/>Regions<br/>kit → edge → standby home"]
  S4 --> S6
```

Stages 3 and 4 are independent and can run in parallel. Stage 5 needs 3 and 4 for production chains; a dark-launched chain can start after Stage 3. Stage 6 needs 3 (read models) and 4 (read replica), plus the serving-side egress work.

Every stage answers: **what changes · why · what stays · validation · rollback · new failure modes**. A stage is **done** when its exit criterion has held for 7 days in production with its alerts inert, **and the old path is deleted**.

**Capacity and ownership.** The independent reviewer's rough estimate (INFERENCE, not a commitment) is below. Owners are named by the platform lead before a stage starts. **At most two stages run concurrently**, and the plan must state what product work is not done while they run.

| Stage | Effort (engineer-weeks) |
|---|---|
| 0 | 8–12 |
| 1 | 12–20 (+ st-market 4–6) |
| 2 | 10–16 |
| 3 | 12–20 |
| 4 | 6–10 |
| 5 | 6–10 for the first chain, 2–4 thereafter |
| **Total** | **~60–90**, i.e. 2–3 dedicated platform engineers for 6–9 months |

---

## Stage 0 — Safety floor and convergence (no new infrastructure)

| # | What changes | Why (evidence) | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|---|
| 0.1 | **ClickHouse backups**: native `BACKUP … TO AzureBlobStorage` into a separate storage account (weekly full, daily incremental, hourly incremental for hot fact tables; ADR-010), a monthly restore drill into a scratch instance, and system-log TTLs of 3–7 d on every cluster. Unblock ft-1: its Solana ClickHouse projects full around 09-20. | prod `system.backups` empty, no CronJob, no snapshots for 231 GiB of trades; system logs ~10 GiB prod, ~18 GiB ft-1, ~9 GiB ft-1 EVM (D §6.3, §5, §2.1) | everything | restore of one day's partitions with row-count and checksum parity; RTO recorded | none needed | backup I/O during merges (schedule off-peak; watch merge backlog) |
| 0.2 | **Redis floor**: delete the aggregate `bots:events` publish; redis-rs response timeouts plus byte-bounded push consumers at every `get_async_pubsub` site; raise the container limit 3.5 Gi → 5 Gi **and** `maxmemory` 2000 MB → 2.9 GB **together**, keeping the repo invariant `maxmemory ≤ limit / 1.7`, with the `RedisMaxmemoryNotManifest` alert constant in the same PR (dataarm8 has ~17 GiB free); **no AOF** (an 820 MB hash is rewritten every second onto an 8 Gi PVC; AOF becomes unnecessary once Redis is disposable in Stage 3); `swap:idem` and `swap:intent` **fail closed** on error; delete dead channels; restore RDB on ft-1 Redis. | prod Redis peak 1.96 GB vs 1.95 GB `maxmemory`, 104 output-buffer disconnects; aggregate `bots:events` has zero prod consumers (its share of the 44.7 MB/s ingress is INFERENCE from a truncated sample); unbounded client buffers are the proven OOM class; `swap:idem` fails open (D §7, B risk 3/8, C §6) | channel names and frame bytes | 7 d: **no `maxmemory` hit and 0 output-buffer disconnects**; RSS flat under a 5× publish burst; fault injection (Redis blocked) ⇒ swaps refused with a clear error, no hang beyond the timeout | per-flag revert; limit and `maxmemory` revert together | money paths refuse during Redis blips (user-visible; intended until intents move to Postgres in 0.8) |
| 0.3 | **ClickHouse read-path triage**: move bundle detection off `pulse.trades` scans (incremental rollup now; `st-state` in Stage 3); serve per-mint stats from `mint_daily`/rollups; enable the existing `st_interactive`/`st_background` profiles; add chproxy with separate users for `indexer-writer`, `market`, `api`, `ai`, `ops`; set deadlines on every uncached route. | 1.08 M SELECTs/day, 2,476 timeouts/day, one shape ≈ 1.1 cores continuously, per-mint reads of 15–30 M rows, memory at the 24 Gi limit; all workloads share one user; priority profiles unused (D §6.3, C §5) | tables, the writer | 7 d: timeouts < 0.05 % of SELECTs; top-shape CPU < 0.2 cores; no insert failures caused by reads | chproxy bypass per service | queries rejected with 429 by quota (surfaced, not silent) |
| 0.4 | **Converge the codebases** (ADR-015): reconcile `robinhood` onto `main`; move `pulse_evm` migrations into a family-scoped directory so numbering cannot collide; keep prod pins (`ST_RESUME_FROM_SLOT=0`, `ST_API_BOT_EVENTS_CHANNEL=critical`); add a CI guard for same version / different content; the FE `ft-1` branch onto `dev` behind a chain flag. | 342/309-commit divergence; rh lacks the resume `HeadUnknown` fix and prod pins, so deploying it would re-arm the 09-09 outage; 0051–0055 collide; FE hood code only on `ft-1`, 401 commits behind `dev` (B preface, C preface) | ft-1 deploy workflow (now from `main` with the EVM lane flagged) | ft-1 redeployed from `main` with identical Robinhood board and terminal responses (snapshot diff); prod unchanged byte-for-byte on Solana paths | keep `robinhood` branch frozen for one week | merge regressions (mitigated by per-surface snapshot tests) |
| 0.5 | **EVM lane hygiene**: timeouts on RPC, ClickHouse and Redis calls; move the wanted-set read off the main task; liveness probe on a real progress signal; Prometheus metrics (walk lag, head lag, RPC by method, queue depths, drops); insert-once key → `(block_number, tx_hash, log_index)` plus retained `block_hash`; `eth_chainId` verified at boot; stop writing socket head-start rows to ClickHouse (bus only); cut holder rewrite amplification (write changed holders only, top-N snapshots on a cadence). | silent stall risk (no timeouts, single sequential task, no probe, no metrics); dedupe key without `tx_hash`; `block_hash` dropped; 392 M holder rows/day for 1.3 M trades/day, 142 GiB/day merged (A §9.2, §8, §7, §11; D §2.3) | the lane's shape, routes, frames | 7 d in ft-1: clickhouse-evm CPU back under 0.3 cores; `/robinhood/pulse` p95 < 3 s; induced RPC black-hole ⇒ probe restarts within 60 s; no orphan rows after an induced socket-only block | per flag | head-start rows appear in the UI ~1 s before they are in ClickHouse (already true for pushed frames) |
| 0.6 | **Serving hygiene**: set `ST__SERVER__ENVIRONMENT` per environment; origin TLS (Full strict with origin certificates, or Cloudflare Tunnel); `/metrics` on internal ports; request timeouts and load-shedding layers in st-api and st-indexerd HTTP; cache and budget Helius `getMultipleAccounts` on `/holders` and `/top-traders`; ws Origin check and per-IP connection caps; auth, CORS allow-list and rate limit on evm-api. | env var absent from manifests and SOPS keys (Swagger exposed, CORS assert disarmed: INFERENCE, verified absence); plaintext Cloudflare→origin; no timeout/load-shed; uncached paid RPC on public routes (C §1, §4, §9) | routes and hostnames | external scan: no plaintext origin port, no public `/metrics` or Swagger; synthetic slow-ClickHouse test ⇒ 503 in < deadline instead of Cloudflare 504 | per layer | stricter CORS/Origin may break an unknown client (staged rollout) |
| 0.7 | **Provider floor**: arm the LaserStream fallback provider; A/B zstd `accept_compression` for one hour against **billed** credits (the SDK negotiates none by default; whether billing is on compressed bytes is unresolved); right-size the plan; per-chain provider budget alerts. | Helius at 134 % of plan with prepaid credits nearly gone; single provider in prod; conflicting evidence on compression billing (D §9, B §1.1, memory multi-region-fanout-plan) | subscription filter | billed credits/hour with vs without compression; failover drill < 2 min to data | config | fallback provider data differences (dedupe covers) |
| 0.8 | **Money-path floor** (prior plan of record): `order_intents` in Postgres for every order before broadcast, boot resolver; `SniperEngine` single-instance guard. | buys have no durable guard; SniperEngine per st-api replica with in-memory spend limit (memory: multi-chain-data-platform-architecture; B risk 10) | execution rails | fault injection: kill between sign and persist ⇒ 0 duplicate orders | flag | intent table becomes a hot path (index, retention) |

| 0.9 | **Postgres floor**: Supabase compute step; st-api session/auth cache (short TTL, revocation via the existing `session_admitted` check on miss) so authentication stops querying Postgres per request; the existing Postgres hardening work (`FREE_BALANCE ≈ 47 %` of DB time, pooler search_path, PR #1777); row-rate estimate for every new table this plan adds (intents, epochs, `botcmd` queue, control cursors, award logs). | st-api HPA cut from 6 to 3 on 2026-08-23 because Supabase query throughput saturated (`k8s/frankfurt/apps/hpa.yaml:42-49`); `require_auth` queries Postgres on every authenticated request (C §1.1) | schema, money semantics | 7 d: Postgres CPU < 60 %, pooler wait p99 < 50 ms; st-api max replicas restored to 6 without 5xx | cache off by flag | stale sessions up to the TTL after revocation (bounded; admin revocation busts the cache) |
| 0.10 | **Alpenglow / 200 ms-slot readiness**: audit every hard-coded 400 ms slot assumption, vote-transaction dependency and commitment interpretation in the Solana lane; add a slot-time and finality-latency panel; rehearse on devnet/testnet if available. | Alpenglow activation scheduled 2026-09-28, votes leave the ledger; slot time moving 400 → 200 ms (E §0.3) | behaviour | activation day: ingest lag, recount and board freshness unchanged | pin prior behaviour by flag where possible | unknown until activation (watch list) |
| 0.11 | **Prometheus and log shipping in the testing cluster** (ft tenants), so every later stage gate can be measured where it runs. | testing cluster has no Prometheus; EVM lane exports no metrics (D access notes, A §11) | tenants | dashboards for ft-1 lanes render | — | scrape cost on small nodes |

| 0.12 | **Measure latency correctly** (`latency-architecture.md` §6 step 1): record Helius `created_at` and local receive time; slot first-seen; fix the 400 ms slot constant and whole-second `blockTime` base; ship `rt_*` per-hop metrics to prod with sub-5 ms buckets; `/pulse/*` and `/discover/*` latency histograms; browser timing beacons; dashboards filtered by namespace. | ingest lag reads 1.3–1.57 s but is mostly measurement artifact; prod runs an image 96 commits behind `main` without per-hop metrics (L1) | behaviour | end-to-end chain→screen p50/p95 visible per view and region | — | metric cardinality (bounded labels) |
| 0.13 | **Latency quick wins** (`latency-architecture.md` §5): browser (pause-on-hover off, 3–5 s socket watchdogs, parallel snapshot, rAF batching, volatile row fields, pushed bars/fills); server (immediate room frames, leader lock released on shutdown, price-publisher `trade` frames, second indexer read thread, `/open` deadlines); trading (pre-built trades wherever Buy is visible, session key at app load, skip unused Jupiter quote, bot swaps as child tasks, ≥ 2 senders in parallel, skip preflight, blockhash prefetch). | measured and code-traced delays of 100 ms – 1.8 s per interaction plus a 30 s deploy lock wait (L1–L3) | architecture | per-view budgets in `latency-architecture.md` §3 trend toward target on the 0.12 dashboards | per-flag | parallel submission may double-land without idempotent intents (0.8 first) |

**Exit:**
- backups restorable;
- no Redis `maxmemory` hit or output-buffer disconnect for 7 d;
- Postgres CPU < 60 % with the auth cache on;
- ClickHouse timeouts < 0.05 %;
- one trunk for Solana and Robinhood;
- the EVM lane observable and stall-safe;
- no known fail-open money guard;
- origin encrypted.

**Keeping Robinhood working:** 0.4 and 0.5 change the lane's build source and internals, not its routes or frames. Snapshot tests of `/robinhood/*` responses gate each deploy.

---

## Stage 1 — Introduce the abstraction, in-process (no new infrastructure)

| # | What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|---|
| 1.1 | **Chain registry**: `chains.toml` (and `regions.toml` with one region) plus a validator; a signed config bundle published per environment; `/chains` served by st-api for now; binaries validate their `CHAIN` and verify provider chain id at boot (ADR-006, ADR-016). | chain facts are compiled constants and FE build-time env today (A §12, C §2) | behaviour | CI round-trip; a mis-set chain id refuses to boot (tested) | revert bundle version | a registry typo fails a deploy loudly (desired) |
| 1.8 | **Hot lane contract** (ADR-017): `st-ingest` stream server (sequenced, resumable, authenticated, bounded ring) consumed in-process first; optimistic own-trade display with a signature status badge (sent → seen → landed → confirmed) driven by our own ingest. | keeps the display path in single-digit ms once the log exists; own trades appear instantly (L4 §7) | today's bus | own-trade on-screen p50 < 50 ms; hot/durable parity per complete height once Stage 2 lands | flag | slow hot-lane consumers disconnected (fill from log) |
| 1.2 | **`st-events` crate**: `ChainEvent`, `HeightMarker` with per-partition completeness, `event_id` for transaction- and account-derived kinds with ordinals, `ChainCursor` (ADR-014), enrichment kinds (oracle, decimals, metadata), `FinalityGate`, the `EventLog` trait with an **in-process** implementation, golden vectors per venue, protobuf schema-evolution rules with `buf breaking` in CI. | the contract must exist and be tested before anything is durable | — | property test: replaying the same frames yields identical `event_id` sets and gate releases | — | none |
| 1.3 | **Solana adapter correctness, in-process**: the handler emits `ChainEvent`s into the in-process log; the registry consumes them through `FinalityGate` (field-class apply; additive at confirmed; eviction on dead); signature-keyed dedupe window before any fold; slot-status markers; the byte ring stops lanes from ever blocking the provider socket; a daily fork-rate and dedupe-drop report; **Alpenglow-compatible tiering** (no hard-coded 400 ms slot or vote semantics). | no dedupe; three double-fold paths; no fork un-apply; Alpenglow activation 2026-09-28 (B §5.4–5.6, E §0.3) | one process, same deploy shape, same wire | 7 d shadow fold vs live: card counters equal confirmed-trade folds from ClickHouse; induced reconnect ⇒ 0 over-count; `board_shadow` parity | `STATE_APPLY=legacy` | counters appear ~0.4–1 s after prices (confirmed, not processed) |
| 1.4 | **Safe resume by cursor**: resume planner fed by the adapter's last emitted cursor (not an aged ClickHouse watermark), with provider-refusal fallback to the live edge plus a recorded `CoverageGap`; re-enable resume in prod. | resume disabled after a stale watermark was handed to Helius and refused for 36 min (B §1.2) | provider request shape | chaos test: stale cursor ⇒ live edge within one attempt; normal restart ⇒ 0 RAM hole | `ST_RESUME_FROM_SLOT=0` | — |
| 1.5 | **EVM adapter in-process**: the Robinhood lane emits `ChainEvent`s; parent-hash continuity per block with `Undo` markers; the sequencer feed added as the provisional hot path; `eth_getBlockReceipts`/`eth_getLogs` walk remains truth at depth; Pons becomes a `VenueDecoder` plugin. | same contract on both lanes before a broker; public feed unused (E §2.13) | direct ClickHouse writes at depth, Redis publish (dual path) | event stream vs `eth_getLogs` parity per 1 k-block range; induced reorg in a devnet or replayed fixture ⇒ `Undo` observed and applied | flag | feed disconnects (walk covers) |
| 1.7 | **`st-market` v1** (ADR-008): a multi-chain read service that replaces st-indexerd HTTP and evm-api; read models bootstrapped from an indexer snapshot RPC and kept current from the existing Redis bus (`board:pulse`, `pulse:events`, `room:events`, `robinhood:pulse:events`); `X-Tick` monotonic reads; Solana pool (`CHAINS=solana`) from day one; per-chain byte budget; chproxy for history; CDN cache rules as code; the FE moves to one read host with explicit chain routes. | the ingest process is the read API, so every deploy is a 60–90 s outage; terminal HTTP doubled in two days; evm-api is unauthenticated (C §1.3–1.4, D §8) | the indexer still ingests and folds; routes and bytes (aliases) | indexer deploy ⇒ zero 5xx on market routes; p95 per route ≤ today; read-model staleness p99 < 1 s; pod ready ≤ 30 s | DNS/path switch back one release | read-model divergence (epoch/tick check forces resync); Redis-bus loss now means STALE market reads rather than an outage |
| 1.6 | **`(chain, address)` identity**: rooms `{chain}:{token}`, routes `/{chain}/…` with Solana aliases, FE chain registry from `/chains` with explicit chain routes replacing `isEvmMint`; Postgres `chain` columns (additive, default `solana`) on user-facing token tables; `chain` label on every metric. | address shape cannot tell Base from Robinhood; Postgres and st-api have no chain dimension (C §2, §7b) | Solana bytes on the wire | FE/BE skew tests in both directions; Solana snapshot tests unchanged | per change | FE/BE version skew during rollout |

**Exit:** both lanes produce canonical events with finality markers in-process, with parity proven; the registry is the only place a chain is named; resume is back on in prod; market reads survive every ingest deploy.

---

## Stage 2 — Durable ingestion boundary

| # | What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|---|
| 2a | **Raw spool** (ADR-013), best-effort: written from the socket tap for **every subscription** (Solana transactions, holder-account stream B, oracle; Robinhood feed and receipts); byte-driven bundles; manifest in a Blob index with filter versions; `CoverageGap` markers; a re-decode tool that turns spool → canonical events. Completeness SLO and automated gap-fill deferred. | recovery independent of provider windows (fork-true ~20 min, replay ~24 h); parser-drift re-decode (E §2.9, ADR-013) | everything downstream | re-decode of 24 h equals live `event_id` set (given logged enrichment); gaps recorded, not silent | disable writer | Blob write latency never blocks the socket (async, bounded, drop-to-gap metered) |
| 2b | **Canonical log**: Event Hubs in Germany West Central, **tier chosen by the ADR-004 bake-off** across Standard and Premium (bot-lane p99 ≤ 25 ms at peak, produce p99 ≤ 50 ms and consume lag p99 ≤ 250 ms at 5× peak on 2 PUs, failover drill, cost, hub/partition quotas); partitions A = 8 / B = 4 / C = 2, one DLQ per chain. Adapters **dual-emit** (in-process log + broker) behind `EVT_LOG=1`; producer local spool; a shadow consumer checkpoints cursors. If the gate fails: Redpanda Community 3×RF3 behind the same trait. | the boundary every later consumer attaches to; JetStream rejected by Jepsen (F §2.3) | every production path | 7 d: confirmed-view events vs ClickHouse rows per height = 100 %; broker outage drill ⇒ 0 loss (spool drains); consumer lag in time exported | `EVT_LOG=0` | broker quota/throttling (ServerBusy), spool disk growth (alerted) |
| 2c | **`st-sink`**: Solana into `pulse.trades_v2` (`(chain, mint, block_time, event_id)` order, deterministic versions, confirmed view, batches cut at complete heights, `sink_batches` ledger pending/committed, mandatory rollup partition rebuild for any non-live insert) with a one-time copy of history carrying `legacy_event_id` and a per-chain **no-replay boundary cursor**; Robinhood into production `pulse_evm` **on the home prod ClickHouse** (confirmed/safe view only); `ingest_checkpoints` written with data; MVs fed by the sink; direct writers kept one release, then deleted. | ClickHouse outage becomes lag, not loss; the slot-first key and the double-fold paths go away together (B risk 5/6/14) | reads on old tables until cutover per table | `consistency_parity` 0 diff for 7 d; ClickHouse stopped 30 min ⇒ 0 lost rows after catch-up; replay older than the 1 h dedup window ⇒ no duplicates (versions collapse) | `CH_WRITER=direct` per chain | sink DLQ ownership; version-collapse lag on reads (use `FINAL` only on bounded ranges) |
| 2d | **Testing environments** read the prod canonical log (read-only consumer groups) or the raw spool; tee retired. | the tee is plaintext, unauthenticated, no-replay and loses 4–10 % (D §5, B §1.4) | tenant shape (namespaces, quotas, DNS) | tenant board complete within minutes of spawn from a cursor 24 h back; trades/day parity with prod ≤ 0.1 % | keep tee one release | cross-cluster auth management |

**Exit:** a ClickHouse outage is lag, not loss; a new consumer can attach to any chain's facts by cursor; the tee has no consumers; the old direct writers are deleted.

---

## Stage 3 — Split the monolith and move responsibility off Redis

| # | What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|---|
| 3.1 | **`st-state-solana` out of process**: the registry, board publisher, rooms, candle ring, bundle detection and holder classes become a log consumer; checkpoint on PVC + Blob mirror keyed by cursor (ADR-011); leader + warm standby via Kubernetes `Lease` with a Postgres-minted fencing epoch; cross-token outputs over complete heights; heap-profiled RAM model and explicit card eviction SLO; `st-market` read models switch to Blob checkpoint bootstrap + `rt` deltas. | every restart is a serving blackout; state is 858 k cards at ~16 KB each and growing 43 % in two days; the only checkpoint is a Redis hash at the memory ceiling (D §6.2, §7) | in-process fold runs in parallel (dual path) | inline vs consumer board parity 7 d; kill leader ⇒ standby publishing ≤ 10 s; Redis-rt killed 5 min ⇒ ingest flat, boards STALE then converge | `STATE_SOURCE=inline` | checkpoint disk/IO; standby lag (alerted) |
| 3.2 | **`st-state-robinhood`** on the same binary and wire types: holder ledger, cohorts, snipers, bundlers, vitals move out of `evm-indexer`; ClickHouse gets top-N holder snapshots on a cadence. | derived EVM state is RAM-only and replayed via RPC after restarts; rewrite amplification (A risk 9, D §2.3) | evm-api (one release) | frame parity with the legacy lane 7 d | flag | — |
| 3.3 | *(moved to Stage 1.7)* | | | | | |
| 3.4 | **Ingest-only adapters**: st-indexerd becomes `st-ingest-svm` (no fold, no ClickHouse, no HTTP, no Redis); `evm-indexer` becomes `st-ingest-evm`; `RollingUpdate` with lease handoff. | the five-roles-in-one-process coupling | provider sessions | deploy ⇒ no gap in the log (overlap deduped) | keep monolith image one release | lease handoff bugs (fenced epochs) |
| 3.5 | **Redis becomes disposable** (ADR-002): `redis-rt` only; leadership → Kubernetes `Lease`; fencing epochs → Postgres sequence (epoch-mint failure refuses to publish and alerts); `botcmd` → Postgres queue (`FOR UPDATE SKIP LOCKED`); money rate limits degrade to an in-process limiter on Redis error; `registry:snapshot` and `registry:ledger` deleted; sole-copy checkpoints (`backfill7d:*`, `heal:*`, `backfill:trade_pending`, `closed_mints`, `cpmm_watch`) to Postgres control tables or the state checkpoint; leaderboards to a Postgres award log; `wallet:created:*` derived from ClickHouse; `swap:idem`/`swap:intent` in `order_intents`. | Redis is bus + checkpoint + money guard + queue + leadership in one process with one policy; async replication cannot back fencing (B §B1–B2; independent review C4) | channel names | Redis wiped ⇒ STALE ≤ 30 s then recovery with no data loss **and trading uninterrupted**; lease/epoch failover drill ⇒ no double publisher | per key family | Postgres write load from epochs and `botcmd` (small; on T18) |

**Exit:** ingest, state, sink and serving scale and restart independently; Redis holds no sole copy of anything; a chain is instances of four binaries.

**Keeping Robinhood working:** `st-state-robinhood` and `st-market` run beside `evm-api` with response and frame parity checks; the FE switches by registry flag; `evm-api` is deleted one release after parity.

---

## Stage 4 — Storage HA and tiering (ClickHouse to a replicated cluster)

| # | What changes | Why | What stays | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|---|
| 4.1 | Replicated engines, 3 dedicated Keeper pods across AZs, replica 2; the sink writes to replica A, chproxy routes users to replica B; operator-managed (ClickHouse or Altinity). | single node, no HA; reads contend with inserts (D §6.3) | databases, tables (Replicated equivalents) | replication delay < 5 s; replica B stopped ⇒ reads fail over; Keeper node killed ⇒ no read-only tables | single-replica mode | Keeper as a new dependency (dedicated, alerted); replication lag |
| 4.2 | Version alignment (one ClickHouse version for prod, staging and testing); tiering SSD 30 d → Blob volume to 180 d → monthly Parquet + `DROP PARTITION` (ADR-010). | 24.8 vs 25.3 skew; hot tier drift (40 d on SSD instead of 30); operation-dominated cold cost (D §6.3, memory ch-cold-storage-cost) | query surface | upgrade rehearsed on a restored backup; Parquet readback parity | restore | upgrade regressions (rehearsed) |
| 4.3 | Point lookups (tx by signature, wallet history) moved to Postgres or an indexed KV table where query shape demands it. | Helius evidence (E §2.9); `wt.fills` reads unbounded (B §4.7) | API routes | p95 < 100 ms for lookups | per route | a second store to keep consistent (derived from the log) |

**Exit:** ClickHouse survives a node loss with no user-visible outage; backups and restores are routine; no reader can take down the writer.

---

## Stage 5 — Additional chains

| # | What changes | Why | Validation |
|---|---|---|---|
| 5.1 | **Robinhood to production grade on the platform**: registry `enabled=true` in prod; `st-ingest-evm CHAIN=robinhood`, `st-state`, `st-sink` into prod `pulse_evm`, `st-market` serving `/robinhood/*`; ft-1's `clickhouse-evm` stays a test fixture. | the proof that the platform, not a fork, carries chain #2 | onboarding checklist (`multi-chain-architecture.md`) completes with no diff outside registry, decoders and generated manifests |
| 5.2 | **Base, then BSC** (or whichever is next): registry entries with finality modules (OP Stack Flashblocks / L2 block / L1; BSC fast finality), venue decoders, providers and budgets, dashboards and alerts from template. | marginal chain cost must be decoders + config + provider | same checklist; any other diff is filed as a platform defect |
| 5.3 | Per-chain placement: class-C chains packed on shared nodes; the elephant chain on dedicated nodes; ClickHouse placement per registry. | isolation without per-chain clusters | per-chain SLOs green 7 d |

---

## Stage 6 — Regions (trigger-gated)

| # | What changes | Why | Validation | Rollback | New failure modes |
|---|---|---|---|---|---|
| 6.0 | **Prerequisites** (from `multi-region-architecture.md`): per-session egress at target; per-key fan-out index; `REGION` (bot shard) renamed so geography cannot re-route `botcmd`; st-api read/write split with no boot migrations off-home and a **regional** session cache (the home cache ships in 0.9); Premium broker tier if a standby home needs geo-replication. CDN/edge WebSocket fan-out is a research item at > 10 k sessions, not a prerequisite. | a region moves egress, it does not reduce it; Supabase replicas serve REST `GET` only; `require_auth` hits Postgres per request (C §1.1, F §5.4) | egress/session ≤ 18 KB/s; fan-out CPU < 30 % | — | — |
| 6.1 | **Edge kit** rehearsed as a fake region in the testing cluster: `rt.{chain}` consumer → local `redis-rt` → ws relays + `st-market` read models; Cloudflare geo steering as code; region evacuation drill. | adding a region must be a repeatable kit | kit applied from `regions.toml` with no hand edits; snapshot parity; synthetic RTT | delete kit | `rt` consumer lag across WAN (alerted) |
| 6.2 | **First edge region** when non-EU p75 time-to-first-board > 300 ms after CDN shards. | measured demand | per-region SLOs | re-steer to home | write proxy failures (fail fast) |
| 6.3 | **Standby home per chain** (HA investment): warm `st-state` from the log, raw spool replica, Event Hubs geo-replication, ClickHouse restored from backups plus sink catch-up; promotion runbook with fenced lease epochs; drilled quarterly. | home-region loss today = total outage (2026-08-02 precedent: 13 min on a single node) | promotion drill RTO recorded | abort promotion | split-brain across regions (fencing epochs, single money writer) |

---

## Robinhood migration path (one view)

| After | Robinhood looks like |
|---|---|
| Today | branch `robinhood` in ft-1: `evm-indexer` (walk + socket, direct ClickHouse, Redis publish, holder rewrites) + `evm-api` (no auth) + dedicated `clickhouse-evm`; FE on `ft-1` with address-shape routing |
| Stage 0 | same processes built from `main`; timeouts, probes, metrics, correct dedupe key, chain-id check; socket rows no longer written to ClickHouse; holder write amplification cut; evm-api authenticated and rate-limited |
| Stage 1 | the lane emits canonical events in-process with parent-hash `Undo` markers; sequencer feed as provisional hot path; Pons is a decoder plugin; `st-market` serves `/robinhood/*` in place of evm-api; FE uses `/chains` and explicit chain routes |
| Stage 2 | raw spool of feed/receipts; canonical log on Event Hubs; `st-sink` writes the safe view into `pulse_evm` (ft-1 fixture and prod home cluster) |
| Stage 3 | `st-ingest-evm` and `st-state-robinhood` replace `evm-indexer`; Redis holds only its bus frames and interest set |
| Stage 4 | `pulse_evm` on the replicated home cluster with tiering and backups |
| Stage 5 | enabled in prod as a registry entry; Base follows the same checklist |
| Stage 6 | served from edge regions by the kit when triggers fire |

---

## Dual paths that must be deleted (tracked)

| Introduced in | Old path | Deleted when |
|---|---|---|
| 0.4 | `robinhood` branch | one week after ft-1 runs from `main` |
| 1.3 | legacy apply (`STATE_APPLY=legacy`) | Stage 1 exit + 7 d |
| 2b | in-process-only log | Stage 2 exit |
| 2c | direct ClickHouse writers (both lanes) | per chain after 7 d parity |
| 2d | tee | Stage 2 exit |
| 3.1–3.2 | in-process fold in ingest | Stage 3 exit + 7 d |
| 1.7 | st-indexerd HTTP, evm-api, `VITE_HOOD_API_BASE_URL`, `VITE_PULSE_HTTP_URL` | one FE release after cutover |
| 3.5 | `registry:snapshot`, Redis sole-copy checkpoints, Redis leader locks, `botcmd` stream, `swap:idem` in Redis | Stage 3 exit |

---

## Gates

Observability gates per stage are in `observability.md`. Scaling triggers are in `scaling-and-capacity-model.md` §9. Failure targets are in `reliability-and-failure-model.md`.
