# Ingestion architecture (rev 2)

*Rev 2, 2026-09-14 (amended after the independent review, `architecture-review.md` §2). Supersedes rev 1. This document details the per-chain ingest processes `st-ingest-svm` and `st-ingest-evm`. It implements `target-architecture.md` §3–§4 and ADR-003 (durable boundary at the decoder), ADR-004 (broker), ADR-006 (multi-chain), ADR-009 (finality), ADR-013 (raw spool) and ADR-014 (identity).*

*Evidence: A = `research/code-trace-evm-lane.md`, B = `research/code-trace-solana-platform-redis-clickhouse.md`, C = serving trace, D = `research/live-measurements-2026-09-14.md`, E = `research/competitors-and-indexers.md`, F = `research/infra-building-blocks.md`. Labels: **FACT**, **INFERENCE**, **RECOMMENDATION**, **DERIVED**.*

---

## 1. Scope and contract

An ingest process has one job. It turns a chain's provider streams into:
1. the **raw spool**: our copy of the provider frames for our filter;
2. the **canonical log**: `ChainEvent`s on `evt.{chain}.v1` and `HeightMarker`s on `ctl.{chain}.v1`. Events are decoded, deduped, commitment-tagged and identified by chain cursor plus `event_id`.

It does **not** fold state, write ClickHouse, publish to Redis, serve HTTP or run a tee. FACT: today the Solana indexer does all of those in one process, singleton, `Recreate` (B risk 2), and the EVM indexer does most of them on a single sequential task with no timeouts (A §0.7).

| Property | Target |
|---|---|
| Processes | one per chain (`CHAIN=`), from one binary per VM family |
| Availability | leader + cold standby per chain via a Kubernetes `Lease` with a Postgres-minted fencing epoch (§8.3); standby promotion ≤ 30 s (class A: warm standby optional) |
| Delivery to log | at-least-once, idempotent producer, `acks=all`; duplicates removed by `event_id` downstream |
| Ordering | total per chain by `ChainCursor`; the broker partitions by token key (per-token order only). Cross-token consumers and sink batches use the **completeness protocol** (§6.2): a height is applied or batched only when `HeightMarker{Confirmed}` reports its per-partition event counts have all arrived |
| Never | block the provider socket; lose an event silently; emit an event whose identity depends on arrival order |
| Latency budget added by ingest | p99 ≤ 50 ms from frame receipt to producer send (excluding enrichment) |
| Freshness SLI | `now − observed_at` of the last produced event per chain, and `chain_head_time − produced_height_time` separately (F §6) |

---

## 2. Diagram: ingestion pipeline

```mermaid
flowchart LR
  subgraph PROV["Providers (registry: ≥2 per chain)"]
    PA["primary stream<br/>(LaserStream gRPC · sequencer feed · Flashblocks)"]
    PS["account streams<br/>(SVM stream B holder accounts · oracle account)"]
    PB["secondary stream / RPC<br/>(race or failover)"]
    PR["truth RPC walk<br/>(EVM: eth_getBlockReceipts / eth_getLogs)"]
  end

  subgraph ING["st-ingest-{vm} CHAIN=c (k8s Lease ingest-c, PG epoch E)"]
    SUP["session supervisor<br/>per-provider breaker · credit meter · chain-id check"]
    RING["byte-bounded ingress ring<br/>(never blocks socket; overflow ⇒ CoverageGap)"]
    TAP["raw tap"]
    HA["height assembler<br/>frame → (height, tx_index)"]
    LANES["decode lanes (N by token-key hash)<br/>VenueDecoder plugins — pure"]
    DEDUP["event_id + dedupe window<br/>(provider overlap, reconnect replay, racing)"]
    FIN["finality tracker (VM family)<br/>svm-slot-status | evm parent-hash+depth | L2 L1-posting"]
    ENR["enrichment lane (async, cached)<br/>decimals · metadata · curve params"]
    PROD["producer (idempotent, acks=all)<br/>+ local disk spool"]
  end

  PA & PB & PS --> SUP
  PR --> SUP
  SUP --> RING
  RING --> TAP
  RING --> HA --> LANES --> DEDUP --> FIN --> PROD
  LANES -. "needs" .-> ENR -. "TokenMeta / OraclePrice / decimals as logged events" .-> DEDUP

  TAP --> SPOOLW["raw spool writer<br/>height-bundled, zstd"]
  SPOOLW --> BLOB[("Blob raw/{c}/yyyy/mm/dd/{from}-{to}.pb.zst")]
  SPOOLW --> MAN[("spool manifest<br/>(Blob index, incl. filter changes)")]

  PROD --> EVT[["evt.c.v1 (key = token)"]]
  PROD --> CTL[["ctl.c.v1 (key = height)"]]
  FIN --> CTL

  BLOB -. "re-decode / backfill job" .-> HA
```

---

## 3. Providers, per chain

### 3.1 Policy

RECOMMENDATION:
- Every chain has **≥ 2 independent sources**. `strategy = race` means the first copy of a height wins and both feed the dedupe window; `strategy = failover` means the secondary connects only after the primary's breaker trips.
- Each provider has a credit meter and a monthly budget from the registry.
- Each provider has a breaker: open after N consecutive errors or when no frames arrive for `k × expected_height_interval`.
- Chain id or genesis hash is verified on every (re)connect.

FACT from comparables (E §3.5):
- LaserStream connects to multiple nodes and dedupes.
- Triton races four shred sources.
- Alchemy runs a consistency layer because load-balanced nodes disagree about the head.
- ChainStorage has node failover plus Merkle validation.

A single provider is both a latency risk and a correctness risk.

### 3.2 Solana (`st-ingest-svm`)

FACT, today (B §1.1):

| Item | Today |
|---|---|
| Transport | Helius LaserStream `fra`, `helius-laserstream` 0.4.1 |
| Filters | one `transactions` filter over 15 venue programs + CPMM fee receiver + dynamic sets, `blocks_meta`, one Pyth account; commitment `processed` |
| Compression | none negotiated: `ChannelOptions::default()` leaves `accept_compression = None`, and the SDK doc comment "Default: gzip, zstd" is wrong (`config.rs:30,58,94-101`) |
| Fallback provider | code exists (`LASERSTREAM_FALLBACK_*`, rotate after 3 sub-60 s runs), **not armed in prod** |
| SDK replay | internal reconnect replays from `tracked_slot − 31` at processed, **only** on clean EOF or connect failure; 240 × 5 s ≈ 20 min of silent retries before the app sees `MaxReconnectAttempts` |
| App behaviour on mid-stream error | `run_stream_once` returns `Err` and drops the SDK stream; the supervisor builds a fresh `subscribe()` (tracked_slot = 0), **bypassing the SDK replay**; `from_slot` then comes only from the app resume planner, which prod disables (`ST_RESUME_FROM_SLOT=0`), so it resubscribes at the live edge |
| Volume | 15.109 TB / 30 d reported ≈ 5.83 MB/s; LaserStream is 67.9 % of Helius credits; the plan is at 134.4 % (D §9) |

RECOMMENDATION:
1. **Primary:** LaserStream in the home region. **Secondary:** a second gRPC source (a second Helius region endpoint with a separate key as the minimum; an independent provider such as Triton as the target), `strategy = failover`, and `race` once dedupe is proven.
2. **Replay:** the app owns replay semantics.
   - Set the SDK's internal replay off, or leave it on and treat everything it replays as ordinary overlap. Either way the dedupe window (§6) makes both paths safe.
   - The app always resubscribes with `from_slot = last_produced_slot − overlap` (overlap = 32 slots by default), bounded by the provider's replay window.
   - Beyond the window, it resubscribes at the edge, emits `CoverageGap{from,to}` on `ctl.solana`, and the backfill job (§10) fills the gap.
3. **Error surfacing:** the SDK's ~20 min of silent retries is shortened. Connect attempts are capped at a few minutes before the breaker opens and the secondary takes over, and every attempt is metered.
4. **Compression:** zstd, **gated on a billing A/B**.
   - The evidence conflicts. Code says the wire is uncompressed (B §1.1). A 2026-08-31 billing reconciliation (memory: multi-region-fanout-plan) found billed credits ~3.2× lower than the uncompressed transfer figure, which suggests billing already counts compressed bytes.
   - One hour with `accept_compression = ["zstd"]` versus one hour without, compared on `helius_credits_used`, settles it before any saving is claimed.
5. **Chain identity:** verify the genesis hash on connect (`getGenesisHash` on the RPC key).
6. **Protocol changes — migration Stage 0.10, not Stage 1** (Alpenglow activation is scheduled 2026-09-28, two weeks out; E §0.3):
   - Today's indexer must survive activation: an audit of every place that assumes 400 ms slots, vote transactions, or `processed`/`confirmed` timing (slot ledger, J7 recount, resume window, sniper windows), a mainnet-beta/testnet replay if available, and an on-call watch for activation day.
   - The target tracker reads slot status and Alpenglow finalization signals, not slot-time constants or vote transactions (SIMD-0525 200 ms slots are already in flight: ~316 ms measured).
   - Transaction v1 (4096-byte layout) must pass golden vectors before its activation.
7. **Failed transactions** are excluded at the provider (`failed:false`, B §1.1). That is correct for market data, but it means this stream **must never be used for our own bots' fee or PnL analytics** (failed transactions still pay fees). Our own signatures are resolved from Postgres intents and RPC, not from the canonical log.

### 3.3 Robinhood Chain (`st-ingest-evm`, flavour `arbitrum-orbit`)

FACT, today (A §2):
- One Alchemy key with no failover.
- WSS `logs` for 4 Pons topics, `newHeads`, and address-filtered ERC-20 `Transfer`.
- HTTP `eth_getLogs` in 500-block spans at head − 8, per-block `eth_getBlockByNumber` for timestamps, and sequential `eth_call@latest` enrichment on the main task.
- No request timeouts on reqwest RPC, ClickHouse inserts or Redis.
- `ST_EVM_CHAIN_ID` is never checked (no `eth_chainId`).
- `alchemy_getAssetTransfers` (Alchemy-only) behind `/funding`.
- Measured: ≥ ~10 k JSON-RPC calls/h (log lower bound), no 429s, `behind=` constant at 8 (D §4).

FACT, the chain (E §2.13, §4):
- Arbitrum Orbit L2, chain id 4663, 101.5 ms measured blocks, ~145 tx/s, ~750 logs/s.
- Public sequencer feed `wss://feed.mainnet.chain.robinhood.com` at ~10.3 msg/s, 120 KB/s JSON, p50 gap 98 ms. It replays a short backlog on connect.
- `block.number` returns an L1 estimate (use `ArbSys.arbBlockNumber()`).
- Soft finality comes from the sequencer; hard finality comes once posted to Ethereum.

RECOMMENDATION:

| Role | Source | Use |
|---|---|---|
| **Hot path (provisional)** | sequencer feed (`BroadcastMessage` → `ParseL2Transactions`; L2 block = genesis + `sequenceNumber`) | earliest signal; decoded into `ChainEvent{commitment: Processed}`; receipts/logs come from the truth path when the block is sealed |
| **Truth path (confirmed)** | `eth_getBlockReceipts(block)` per sealed block, batched (JSON-RPC batch, ≤ N blocks per request), from ≥ 2 RPC providers; `eth_getLogs` by `(address set, topics)` as fallback where receipts are unsupported | parent-hash continuity check per block; logs for **all registry venues** in one fetch per block. Today's walk issues a separate `eth_getLogs` per topic set and per address chunk (A §2.3) |
| **Head tracking** | `newHeads` on WSS + `eth_blockNumber` poll as liveness | detects stalls; drives confirmed depth |
| **L1 posting (final)** | batch-poster / L1 inbox observation (RPC on Ethereum) or provider `finalized` tag where supported | `HeightMarker{Final}` |
| **Enrichment** | `eth_call` via Multicall3 batching (none today, A §2.2), async lane, cached per token | `TokenMeta` events: decimals, name, symbol, supply, curve params |

- **Timeouts** (A §9.2): every RPC call has a deadline; the socket session has a heartbeat; the process has liveness (event-loop progress) and readiness (lease held + producer healthy) probes.
- **Chain id:** `eth_chainId` on every connect, for both providers; a mismatch is fatal for that provider.
- **Provider-specific methods:** `alchemy_getAssetTransfers` leaves the platform path. Wallet funding labels become a bounded enrichment job with a generic fallback (A §12 #14).
- **Per-height cost:** at ~10 blocks/s, per-height overhead must be batched. One receipts batch covers many blocks during catch-up; the live path consumes feed messages and confirms with receipts in batches of k blocks. DERIVED: 10 blocks/s ÷ k=10 ≈ 1 receipts batch/s per provider, versus today's lower bound of ~3 calls/s.

### 3.4 Base (flavour `op-stack`) and BSC (flavour `bsc`)

RECOMMENDATION (onboarding-time decisions, not built now):
- **Base:**
  - Hot path is Flashblocks (~200 ms, <0.001 % reorg probability).
  - Confirmed is an L2 block at registry depth (Allium waits 15 blocks, ~30 s; product may accept depth 1 given the "near 0 %" L2 reorg rate after measuring).
  - Final is L1 (~20 min) (E §2.12).
  - The public Base RPC is HTTP only; the WSS provider must be a paid one.
- **BSC:**
  - 450 ms blocks, ~1,120 logs/s (E §4).
  - Hot path is WSS `newHeads` plus receipts; confirmed at depth 15 (Allium ~7 s) until fast-finality semantics are verified (the 1.125 s claim is unsubstantiated, E §5).
  - Receipts-per-block batching is mandatory at this log rate.

---

## 4. Raw tap and raw spool writer (ADR-013)

FACT: the only raw tap today is the tee tap, placed on the socket task before routing (`laser.rs:2146-2149`). It is a `broadcast` of 16,384 that overwrites the oldest entry, feeding plaintext, unauthenticated gRPC sinks with no replay (B §1.4). ft tenants fed this way store 4–10 % fewer trades/day than prod (D §5).

RECOMMENDATION:

| Aspect | Design |
|---|---|
| Tap point | after the ingress ring, before decode (so the spool reflects exactly what the decoders saw). Taps **every** provider stream the decoders consume: SVM transactions, **stream B holder-account updates** and **oracle account frames**; EVM feed messages and receipts |
| Unit | **byte-driven** bundles: close at ≤ 64 MB uncompressed-equivalent or ~60 s, whichever first, recording the height range covered. A slot-count rule would already hit the cap today (157 GB/day ÷ ~273 k slots ≈ 57 MB per 100 slots, DERIVED) and 200 ms slots double the slot count. Frames that arrive late for a sealed bundle go into a `late/` companion object |
| Object path | `raw/{chain}/{yyyy}/{mm}/{dd}/{from_height}-{to_height}.{fmt}.zst` (`fmt`: `ysu` = prost `SubscribeUpdate` for SVM; `feed`/`rcpt` for EVM feed messages and receipts) |
| Encoding | length-delimited frames plus a per-frame receipt timestamp and provider id, zstd level 3 |
| Manifest | a **Blob index object** per chain per hour (JSON lines: `chain, from_h, to_h, frames, bytes, sha256, providers, config_version, filter_version, written_at`), **not Postgres** (Postgres is the user-axis bottleneck; `architecture-review.md` §3). Every change to a dynamic subscription filter (CPMM pools, tracked wallets, bot wallets, stream-B mint set) is recorded as a `filter_change` line, so a re-decode knows what the provider was asked for |
| Writer | separate task with its own bounded byte buffer; uploads are retried with backoff; **if the buffer is full the writer drops the bundle and records `CoverageGap{kind: spool}`** — the spool never back-pressures ingest |
| Gaps | **Stage 2a: recorded, not filled.** Every dropped bundle writes a gap line to the manifest and `CoverageGap{kind: spool}` to `ctl`. Automated gap-fill (provider replay, `getBlock`, `eth_getBlockReceipts` into the same layout) and a 99.99 % completeness SLO are **deferred to high scale**, when a consumer (standby home, tenant seeding) depends on spool completeness |
| Retention | 7 d Blob Hot → 30 d Cool (ADR-010); class C 14 d |
| Parity test | nightly: re-decode one random bundle per chain with the **logged enrichment events and recorded filter version** for that range (§6.3) → `event_id` set and payload digest must equal the log's set. A mismatch is a decoder or determinism bug, never "expected drift" |

DERIVED cost (ADR-013): Solana ~157 GB/day compressed (504 GB ÷ ~3.2). At 64 MB bundles of ~5.8 MB/s uncompressed, one object per ~11 s ≈ 7,900 PUTs/day (64 ÷ 5.83 = 11 s; 86,400 ÷ 11). PUT cost is negligible at $0.054/10 k writes (F §1.8).

---

## 5. Decode lanes and backpressure

### 5.1 Today's policies are inconsistent

FACT (B §Q6, A §9.4):

| Today | Policy when full | Consequence |
|---|---|---|
| Solana ingest lanes (4 × 4,096) | `try_send`, count saturation, then **await**, stalling the socket read | a slow lane back-pressures the provider socket; LaserStream disconnects slow clients ("could not keep up"). Dormant: 0 saturations / 7 d, max depth 192 (D §6.2) |
| Solana tee tap (16,384 broadcast) and per-sink (8,192) | overwrite oldest / drop for that sink | silent loss for testing environments |
| Solana ClickHouse writer (mpsc 100,000; one serial task) | `try_send` **drop** + watermark regression → gap_heal re-inserts | slowness becomes loss becomes double-fold risk (B risk 5–6) |
| Solana rooms / wallet pub / pool book | `try_send` drop-newest | lossy by design, repaid by FE seq-gap resync (rooms) or not at all |
| `pulse:events` Redis publish | publish error → **batch dropped, no resync owed** | silent loss |
| EVM socket channel (65,536) | drop newest, counted in process statics printed only at session end | invisible loss |
| EVM writer `pending` | **unbounded**, retained on insert failure | memory growth for a whole ClickHouse outage |
| EVM `BlockTimes`, registry maps | unbounded | slow leak (~860 k entries/day estimate) |
| redis-rs pub/sub consumers | unbounded | OOM incident class |

### 5.2 Target policy per queue

RECOMMENDATION: one rule, **bound by bytes and never block the provider**. Loss must be explicit, attributable, and repaid from a durable source.

| # | Queue | Bound | When full | Repaid by | Metric |
|---|---|---|---|---|---|
| Q1 | provider socket → ingress ring | bytes (default 256 MB SVM / 64 MB EVM) and frames | drop **oldest un-decoded** bundle range; emit `CoverageGap{from,to,kind: ingest}` | backfill job from raw spool (if tapped) or provider replay/RPC | `ingest_ring_bytes`, `ingest_ring_dropped_frames_total{chain}` |
| Q2 | ring → raw spool writer | bytes (512 MB) | drop spool bundle; `CoverageGap{kind: spool}` | spool gap job (§4) | `spool_buffer_bytes`, `spool_gap_heights_total` |
| Q3 | ring → decode lanes (N, by token-key hash; lane 0 for multi-token tx as today) | bytes per lane | **await** (bounded, ms) because Q1 absorbs; if lane wait > 250 ms, the ring grows and Q1 policy applies | — | `decode_lane_depth_bytes{lane}`, `decode_lane_wait_seconds` |
| Q4 | lanes → enrichment requests | entries (10 k) | drop request and retry on the next event for the token; the event is emitted without enrichment, with `meta_pending=true` | enrichment on a later event or periodic sweep | `enrich_queue_dropped_total` |
| Q5 | dedupe/finality → producer | bytes (128 MB) | producer spools to local disk (Q6) | — | `producer_inflight_bytes` |
| Q6 | producer local disk spool (PVC) | bytes (e.g. 20 GB ≈ hours at class A rate) | **hard stop**: stop consuming the ring (Q1 then drops with CoverageGap); page | spool drains when broker recovers; gaps from raw spool | `producer_spool_bytes`, `producer_spool_age_seconds` |
| Q7 | control markers → `ctl` | entries (small) | never dropped; shares Q6 | — | `ctl_markers_pending` |

### 5.3 Hot keys (launch manias)

INFERENCE: the 0.68 % busiest-mint share (D; 7-day sample) comes from a quiet week. A launch mania can put one token above a partition's ingress rating (Event Hubs Premium ~1–2 MB/s per partition, F §2.4). The result: `ServerBusy` throttling on that partition only, producer spool growth, and lag for every token sharing the partition.

RECOMMENDATION:
- The registry holds `hot_key_events_per_s` per chain class (default: A = 300, B = 100, C = 50).
- When a token sustains more than the threshold for 60 s, the producer flips its key to `token#k` (k = 0..K−1, K from the registry, default 4) and stamps a **per-token sequence number** in the header. The flip is recorded as a `ctl` `KeySalt{token, k, from_cursor}` marker.
- Consumers that fold per token restore order by the per-token sequence within the salted keys. The flip back happens after 10 min under half the threshold.
- Metric: `producer_partition_throttled_total{partition}`, `hot_key_salted{token}` (trigger T20 in `scaling-and-capacity-model.md`).

INFERENCE: this replaces four inconsistent policies with one (bounded buffers, loss recorded as a marker on the durable stream, repayment by replay). It removes the one policy that can take the provider link down (a blocking lane).

DERIVED sizing check:
- Solana raw 5.83 MB/s uncompressed → a 256 MB ring holds ~44 s of full-rate frames (256 ÷ 5.83).
- The canonical events DERIVED in `scaling-and-capacity-model.md` are ~0.2–0.5 MB/s at class A today → a 20 GB producer spool holds ~11–28 h (20,000 MB ÷ 0.5 MB/s ÷ 3,600 = 11 h; at 0.2 MB/s, 28 h).

---

## 6. Event identity and the dedupe window (ADR-014)

| Item | SVM | EVM |
|---|---|---|
| `ChainCursor` | `(slot, tx_index, ix_path, ordinal)` | `(block_number, tx_index, log_index)` |
| `event_id` (transaction-derived kinds) | `H(chain, signature, ix_path, ordinal, kind)` — height-independent (a signature executes once). `ordinal` numbers events of the same kind emitted by one instruction (today's `event_index` is a per-tx ordinal with per-venue offsets and **no** ix path, B §Q5, so `ix_path + kind` alone would collide) | `H(chain, tx_hash, log position within the tx receipt, kind)` — height-independent. Block-scoped `log_index` is never identity (it changes when a tx is re-included in another block). A re-included tx keeps its id; consumers update height and `block_hash` (latest confirmed placement wins). `block_hash` rides in the envelope for FinalityGate, not dedupe. |
| `event_id` (account-derived kinds: `BalanceUpdate`, `PoolState`, `OraclePrice`) | `H(chain, pubkey, slot, write_version, kind)`; commitment from that slot's status | no account stream: balances derive from `Transfer` events (transaction-derived identity above); budgeted `balanceOf` reconciliation emits `BalanceUpdate{source: balanceof_reconcile}` with `H(chain, token, holder, block_number, kind)` |
| Dedupe window | by `event_id`, covering max(overlap on reconnect, racing provider skew, provider replay rewind) — default 256 slots | by `(block_number, block_hash)` for heights + `event_id` for events, default 2 × confirmed depth + feed backlog |
| Storage | RAM (bounded, height-evicted); snapshot in the producer spool checkpoint every 10 s; on standby promotion rebuilt by reading the tail of `evt.{chain}` from the last produced cursor | same |

FACT, why both parts matter:
- The Solana registry has no signature dedupe. The SDK 31-slot replay, venue trades in a resume band, and gap_heal re-inserts all double-fold today (B §5.4).
- The EVM insert-once key `(block_number, log_index)` without `tx_hash` keeps an orphan and refuses the real trade after a same-index reorg (A risk 2).

### 6.1 Identity edge cases

- **Truncated program logs** (Solana "Log truncated") or an undecodable instruction on a tracked program emit `HeightMarker{DecoderFailure{venue, tx_ref, reason}}` on `ctl`, never silence (`decode_errors_total{reason="truncated"}`).
- **Jupiter/multi-hop transactions** produce several trades with different `ix_path`s that may land on different partitions. Per-tx atomicity is not guaranteed across partitions; consumers that need route-level analytics join on `tx_ref` at complete heights (§6.2).

### 6.2 Completeness protocol (cross-partition determinism)

FACT from the review (C1–C3): `evt.{chain}` is keyed by token across several partitions. A cursor range `[from, to]` is complete only when **every** partition has delivered past `to`. Without a completeness signal:
- a sink batch could be re-cut under the same dedup token with different content, and ClickHouse would silently drop the real batch;
- a warm standby would interleave partitions differently from the leader;
- a per-chain "discard lower epoch" rule would drop legitimate pre-handover events.

RECOMMENDATION:
1. `HeightMarker{Confirmed}` (and `Final`) carries `events_per_partition[]` (count of `evt` records for that height per partition, in the current partition layout) and `event_id_xor` (XOR of all `event_id`s of that height).
2. **Per-token folds** (card price, per-token counters, per-token candles in `st-state`) apply events **on arrival**; per-partition order is sufficient for one token (or per-token sequence under salting, §5.3).
3. **Cross-token outputs** (board ticks, cohorts, bundles spanning mints, state digests, checkpoints) and **every sink batch** are cut only at **complete heights**: all partitions have delivered the counted events for every height ≤ the cut. Sink batch boundaries (and therefore `insert_deduplication_token`) are complete-height ranges, which makes a re-cut byte-identical.
4. **Fencing across handover:** the new leader emits `EpochChange{epoch, handover_cursor}` where `handover_cursor` = its resume point. Consumers discard a record with `epoch < max_epoch` **only if its cursor > `handover_cursor`, per partition**. Records from the old epoch at or below the handover cursor are legitimate and applied (dedupe by `event_id` absorbs overlap).
5. **Stall handling:** a height that stays incomplete for > 30 s (partition stuck, producer bug) raises `completeness_stall_seconds{chain}`. Per-token folds continue; cross-token outputs pause and publish `STALE`. After 5 min an operator decision (runbook R-ING-3) either waits or emits `CoverageGap` for the missing partition range and backfills from the raw spool.
6. Reconciliation becomes a by-product: the sink's `sink_batches` ledger records counts and XOR per batch and must equal the markers (`clickhouse-architecture.md`).

### 6.3 Deterministic decode inputs

FACT (review C12): decoding today depends on inputs that are not part of the frame. The rule: **every non-frame input to decoding is itself a logged event or a versioned registry value**, so a re-decode of the spool reproduces the log.

| Input | Today | Deterministic target |
|---|---|---|
| Token decimals | `mint_decimals` cache / RPC lookup | `TokenMeta{decimals}` event emitted once per token (on first sight, from the create/mint frame or an RPC read) before any `Trade` of that token is produced; re-decode reads the logged value |
| USD price (SOL/USD, ETH/USD) | Pyth account in stream / Hermes fallback / Coinbase spot; `price_usd` in ClickHouse rows | `OraclePrice{asset, price, conf, source, slot}` events on `evt`; `Trade.price_quote` and `Trade.price_usd` computed **at the adapter** from the latest logged oracle event with cursor ≤ the trade cursor |
| Token metadata (name, symbol, URI, socials, image) | DAS / `eth_call` / IPFS, async | `TokenMeta` events; never part of `Trade` identity; late metadata is a new event, not a mutation |
| Curve parameters, pool addresses, quote-asset table | compiled constants (Pons), RPC reads | registry (`config_version`) + `PoolState`/`Create` events |
| Subscription filter (dynamic CPMM pools, tracked wallets, bot wallets, stream-B mint set) | in-memory sets | recorded as `filter_change` lines in the spool manifest; a re-decode only claims parity for frames the filter covered |
| Decoder code | binary version | `decoder_version` in the event header; a bump is a re-decode event that forces rollup rebuild downstream (ADR-005 §6) |
| Wall clock | ingest timestamps | `observed_at` is metadata only, never in identity or payload digests |

### 6.4 Sequence: provider reconnect with overlap and dedupe

```mermaid
sequenceDiagram
  autonumber
  participant P1 as Primary provider
  participant P2 as Secondary provider
  participant SUP as Session supervisor
  participant DD as Dedupe window
  participant FT as Finality tracker
  participant PR as Producer (+spool)
  participant LOG as evt/ctl.{chain}

  P1->>SUP: frames … slot 1000 (last produced cursor = (1000, 57, [2]))
  P1--xSUP: mid-stream error (gRPC Status)
  SUP->>SUP: breaker +1, meter reconnect
  SUP->>P1: subscribe(from_slot = 1000 − 32 = 968)
  alt primary refuses (outside replay window)
    P1-->>SUP: "Operation was attempted past the valid range"
    SUP->>P2: failover: subscribe(from_slot = 968)
    P2-->>SUP: frames 968 … 1003
  else primary accepts
    P1-->>SUP: frames 968 … 1003
  end
  SUP->>DD: decoded events for slots 968–1003
  DD->>DD: event_id already seen for 968–1000 → drop (counted: dedupe_dropped_total{reason="overlap"})
  DD->>FT: new events 1001–1003
  FT->>PR: ChainEvent{commitment: Processed}
  PR->>LOG: produce (idempotent producer, acks=all)
  Note over SUP,LOG: if neither provider can serve 968: resubscribe at edge,<br/>emit CoverageGap{968, edge−1} on ctl, backfill job fills from raw spool / getBlock
  P1-->>FT: slot 1001 status = confirmed
  FT->>LOG: HeightMarker{height:1001, Confirmed}
```

---

## 7. Finality tracker per VM family (ADR-009)

`HeightMarker` semantics on `ctl.{chain}.v1`, keyed by height:

| Status | Meaning | Emitted when |
|---|---|---|
| `Confirmed{height, hash, events_per_partition[], event_id_xor}` | the sink may write events of this height once the counted events have arrived (§6.2) | SVM: slot status `confirmed`. EVM: block at `head − confirmed_depth` with continuous parent-hash chain back to the previous confirmed height |
| `Final{height, hash}` | irreversible | SVM: `finalized` (or Alpenglow finalization). EVM L1: finalized checkpoint. Orbit/OP: posted to/final on L1 |
| `Dead{height}` | height will never be canonical (provisional events of it must be evicted) | SVM: slot marked dead/skipped after events were emitted. EVM: a block replaced before confirmation (hash mismatch at same height) |
| `Undo{from_height, to_height}` | a range previously `Confirmed` is no longer canonical (deep correction) | SVM confirmed rollback; EVM reorg deeper than `confirmed_depth` — pages, triggers range-rewrite runbook |
| `CoverageGap{from, to, kind}` | events for this range were not produced (ingest, spool, provider) | ring overflow, spool drop, provider refusal — repaid by backfill, which later emits the events and a `CoverageFilled` marker |
| `EpochChange{epoch, handover_cursor, config_version}` | producer epoch change (failover, deploy) | on lease acquisition, after the Postgres epoch mint succeeds |
| `DecoderFailure{venue, tx_ref, reason}` | a tracked-program instruction could not be decoded (truncated logs, unknown layout) | per failure; alert on rate |
| `KeySalt{token, k, from_cursor}` | hot-key salting on/off (§5.3) | on flip |

Per family:
- **SVM:**
  - Consume `blocks_meta` plus slot status updates.
  - Maintain `slot → (blockhash, status)` for the dedupe window.
  - Provisional events carry `commitment=Processed`.
  - Measure the fork-out rate (today unmeasured; J7 recount is miscalibrated per memory; 11,879 phantom rows / 7 d, D §6.2).
- **EVM (all flavours):**
  - Keep a ring of `(number, hash, parent_hash)` for ≥ 2 × confirmed depth.
  - On a new head whose parent is not in the ring, walk back to the common ancestor (Allium's rule, E §2.4) and emit `Dead` for the replaced unconfirmed heights.
  - Honour `removed:true` logs (Alchemy semantics, E §2.12). Today's lane ignores them and drops `block_hash` (A §7).
- **Orbit:** additionally watch L1 batch posting for `Final`.
- **OP:** Flashblock → L2 block → L1 batch → L1 final.
- **BSC:** depth until fast-finality verification.
- **Reorg-depth histogram** per chain (`reorg_depth_heights_bucket{chain}`) with an alert at 50 % of `confirmed_depth`.

---

## 8. Producer, local spool, lease and standby

### 8.1 Producer (ADR-004)

- The Kafka-protocol producer (librdkafka) runs idempotent with `acks=all`, linger ~5–20 ms, and batches by partition.
- Keys: `evt` uses the token/market key (salted under §5.3); `ctl` uses the height.
- **Topic and partition plan** (per chain; from the registry capacity class): `evt.{chain}.v1` partitions **A = 8, B = 4, C = 2**; `rt.{chain}.v1` 1–2; `ctl.{chain}.v1` **1**; **one** `dlq.{chain}.v1` topic for all consumers of the chain (consumer name in a header). Partitions buy per-token ordering and headroom, not consumer parallelism (review A2): one `st-state` and one `st-sink` per chain consume all partitions.
- **Quotas are part of the model** (F §2.4; Azure Event Hubs quotas page, review C16):

| Tier | Relevant limits | What it means for us |
|---|---|---|
| Standard | 1 MB/s ingress per TU; **32 partitions per hub**; **10 event hubs per namespace**; 7-day retention; per-event billing | 4 topics per chain ⇒ ≤ 2 chains per namespace; ≥ 3 chains need multiple namespaces (one per chain group). Cheap (~$120–250/month at S1–S2, F §7) |
| Premium | ~5–10 MB/s per PU; **200 partitions per PU** (namespace); **100 event hubs per PU**; 90-day retention; 1 TB/PU included; geo-replication | 25 chains × 4 topics = 100 hubs and, with the A = 8 / B = 4 / C = 2 plan, ~25·(evt avg ≈ 3) + 25 rt + 25 ctl + 25 dlq ≈ 150–200 partitions ⇒ 1–2 PUs (~$975–1,950/month) |

- **Bake-off (migration Stage 2b), Standard vs Premium**, in Germany West Central: produce p99 ≤ 50 ms and consume lag p99 ≤ 250 ms at 5× today's peak canonical rate; **bot-lane p99** measured separately; broker failover drill with zero loss; cost within 1.5× of the model. Tier choice follows the result. Premium becomes **required** when hub/partition quotas are exceeded on Standard namespaces we are willing to operate, or when geo-replication for a standby home is needed (Stage 6).
- **Bot lane rule** (review C23): if log-path p99 from adapter to bot decision exceeds **25 ms** at peak, build the direct in-region provisional lane (adapter → `redis-rt` → bots, carrying `event_id` and cursor). The log remains the authoritative stream, and bots reconcile against it.
- Every record carries headers `chain`, `cursor`, `event_id`, `producer_epoch`, `seq`, `config_version`, `traceparent` (sampled at decoder; F §6).
- The producer checkpoint `(last_produced_cursor, dedupe snapshot)` is written to the PVC every 10 s.

### 8.2 What happens when the broker is down

| Phase | Behaviour |
|---|---|
| Broker slow (produce p99 > gate) | in-flight bytes grow (Q5); alert at 50 %; nothing else changes |
| Broker unavailable | producer switches to local disk spool (Q6); decoding and raw spool continue; downstream consumers see lag; `st-state` shows `STALE` after its freshness threshold |
| Spool full | ingest stops draining the ring; ring drops oldest with `CoverageGap{kind: ingest}` (Q1); provider socket stays connected; page |
| Broker recovers | spool drains in cursor order before live events (live events queue behind the spool, bounded by Q5/Q6); gaps are backfilled from the raw spool |
| Broker data loss (e.g. region/managed failure) | consumers detect cursor gaps via `producer.seq` and `ctl` continuity; re-produce the missing range from the raw spool through the backfill job (§10) |

### 8.3 Lease, cold standby, fencing

FACT, today:
- The Solana indexer lock is `SET NX PX 30000`, refreshed every 5 s, with a Lua write fence and a Postgres epoch, and is **not released on shutdown**, adding up to 30 s per deploy (B §7.1).
- The EVM indexer has no lock at all. Two writers would double-fold MVs and oscillate the watermark (A §10).

RECOMMENDATION:
- **Leadership:** a Kubernetes `Lease` object `ingest-{chain}` (etcd, linearizable within the cluster; renew every 2 s, duration 10 s). No Redis lease (ADR-002: `redis-coord` removed).
- **Fencing epoch:** minted from a **Postgres sequence** at lease acquisition (`SELECT nextval('ingest_epoch_{chain}')`), so it stays monotonic across a standby-home promotion in another cluster, where the Kubernetes Lease is not shared. The producer stamps `producer_epoch` and emits `EpochChange{epoch, handover_cursor}`.
- **Consumer rule:** discard a record with `epoch < max_epoch` **only when its cursor > `handover_cursor`, per partition** (§6.2 rule 4). A per-chain "drop all lower epochs" rule is wrong: it discards legitimate pre-handover events still in flight on slow partitions.
- **Epoch mint failure** (Postgres unreachable or slow > 5 s) means **refuse to produce** and page. It never produces unfenced. FACT: today a failed Supabase epoch mint silently leaves the board publisher unfenced and publishing nothing for the term (B risk 15).
- The lease is **released on graceful shutdown** (rolling deploy = standby takes over in seconds, not `Recreate` + 30 s).
- **Cold standby:** process running, provider sessions **not** open (avoids double credits), dedupe window warm from tailing `evt.{chain}`. On promotion: open sessions, resubscribe from `last_produced_cursor − overlap` (§6.1).
- **Warm standby (optional, class A):** sessions open to the secondary provider only, discarding output; faster promotion at the cost of secondary credits.
- **Probes:** liveness = event-loop progress within N seconds; readiness = lease held and producer healthy. FACT: today's EVM indexer has no probes and a constant `/healthz` on evm-api (A §1).

---

## 9. Resume by cursor, and why today's resume is disabled

FACT (B §1.2):
- PR-06b resume computes `from = max(ClickHouse watermark, last slot seen on socket)`.
- On 2026-09-09 a 3.3 M-slot-stale watermark was sent to Helius, which refused it. The pod resubscribed into the same refusal and ingested nothing for ~36 min.
- Prod pinned `ST_RESUME_FROM_SLOT=0`.
- `main` added a `HeadUnknown` fallback, but `head_estimate` still ages the watermark forward from `updated_at`, which the manifest names as the remaining bug.
- The robinhood branch lacks the fix and the pin.

INFERENCE: the failure came from three couplings: (1) the resume point was derived from a *downstream store* (ClickHouse watermark) rather than the ingest process's own produced cursor; (2) the chain head was *estimated* rather than read; (3) a provider refusal was not a distinct, handled outcome.

RECOMMENDATION:
1. The resume point is the ingest process's own `last_produced_cursor` (PVC checkpoint, or the tail of `evt.{chain}` on a fresh node). It never comes from ClickHouse.
2. The chain head is read from the provider/RPC before subscribing, never estimated.
3. `if head − resume > provider_replay_window`: subscribe at the edge and emit `CoverageGap{resume, edge−1}`. The backfill job owns the gap. The ingest process never retries a refused `from_slot`.
4. A provider refusal (`past the valid range`) is a typed outcome: step 3, not a retry loop.
5. Consumers resume from **their own** cursors (sink in ClickHouse `ingest_checkpoints`, state in its checkpoint). An ingest restart never forces a consumer to rewind.

This makes resume safe to re-enable on Solana at migration Stage 1, and it closes the "permanent RAM hole" risk: the gap is on the durable stream, and state rebuilds from it.

---

## 10. Backfill paths

RECOMMENDATION: backfill is a **job per (chain, height range)**, not a mode of the live process. It **does not push bulk history through the broker**. FACT: Goldsky moved backfill to columnar reads from its ClickHouse lake and gained 12× over replaying Kafka/Avro (E §2.5).

| Need | Source (in order) | Output |
|---|---|---|
| Coverage gap ≤ log retention, live consumers need the events | raw spool → decode job (same decoder binaries, same `event_id`) | produce to `evt.{chain}` with `commitment` from the finality tracker's history + `CoverageFilled` marker; dedupe makes overlap harmless |
| Gap older than log retention, or bulk history for a new chain | raw spool (≤ 30 d) → provider replay (SVM ≤ 24 h, finalized only beyond ~20 min) → RPC walk (SVM `getBlock`, EVM `eth_getBlockReceipts` over archive) | `evt.{chain}.backfill` topic **only** for small ranges; bulk ranges are written by the backfill job **directly through the sink's writer library into ClickHouse**, with deterministic versions, and into a per-range state snapshot for `st-state` if needed |
| Decoder fix (re-decode) | raw spool for the affected range, with logged enrichment (§6.3) | backfill topic or direct sink write; facts collapse by deterministic version, and **every affected rollup partition is rebuilt** from facts (a `decoder_version` bump is a non-live insert; ADR-005 §6) |
| New chain onboarding with history | RPC walk (EVM) or archive (SVM) to `start_height`; then live | same as bulk |

- Backfill jobs have their own provider budgets and never share the live process's breakers.
- **History beyond spool retention is not free and is not yet costed** (review §6.3). Solana `getBlock` over months of slots is millions of paid RPC calls; EVM archive `eth_getBlockReceipts` depends on provider archive pricing. Every venue onboarding states its **history depth** (registry `history_depth`: e.g. `from_onboarding`, `30d`, `genesis`) and a credit estimate before the backfill job runs.
- FACT, existing assets to reuse: `gap_heal` (`getBlocks` walk for holes > 1,500 slots), `trade_backfill`, `seven_day`, the to-genesis walker (Solana); the downward `backfill_floor` walker and holder catch-up (EVM) (A §6, B §5.1).

---

## 11. Retiring the tee

FACT: staging consumes the prod tee over a ClusterIP hop and re-serves it through an internal LB; ft tenants consume staging's re-serve. The tee is plaintext, unauthenticated, has no replay, and loses frames on every prod restart (B §1.4).

RECOMMENDATION (migration Stage 2):
- Each non-prod environment gets a **read-only consumer group** on the prod `evt.{chain}`/`ctl.{chain}` topics (Event Hubs SAS/Entra, per environment) and **read access to the raw spool** for bootstrap.
- Tenants start `st-state` from `now − N hours` replay instead of copying staging's Redis `registry:snapshot` (FACT today: `ft-extras.yaml:298-322`).
- Parity: tenant trades/day equal prod within 0.1 % (today 4–10 % short).
- The tee code is deleted after one release with zero consumers.

---

## 12. Canonical event protobuf (sketch)

Consistent with `target-architecture.md` §4.

```protobuf
syntax = "proto3";
package st.events.v1;

message ChainCursor {
  oneof shape {
    SvmCursor svm = 1;
    EvmCursor evm = 2;
    AccountCursor account = 3;
  }
}
message SvmCursor { uint64 slot = 1; uint32 tx_index = 2; repeated uint32 ix_path = 3; uint32 ordinal = 4; }  // ordinal: nth event of this kind in the instruction
message AccountCursor { uint64 slot = 1; uint64 write_version = 2; bytes pubkey = 3; }                     // account-derived events
message EvmCursor { uint64 block_number = 1; uint32 tx_index = 2; uint32 log_index = 3; }

enum Commitment { COMMITMENT_UNSPECIFIED = 0; PROCESSED = 1; CONFIRMED = 2; FINAL = 3; }

message Address { string chain = 1; bytes raw = 2; }            // 32 bytes SVM, 20 bytes EVM
message Amount  { bytes u128_le = 1; uint32 decimals = 2; }       // raw integer + decimals

message Producer {
  uint64 epoch = 1;           // fencing, from lease acquisition
  uint64 seq = 2;             // per-epoch, gap detection
  uint64 config_version = 3;
  string provider = 4;        // which provider delivered the frame first
  uint32 decoder_version = 5; // bump ⇒ downstream rollup rebuild for re-decoded ranges
  uint64 token_seq = 6;       // per-token sequence, required under hot-key salting
}

message ChainEvent {
  string chain = 1;
  ChainCursor cursor = 2;
  bytes height_hash = 3;      // never dropped for EVM
  bytes parent_hash = 4;      // EVM required
  bytes event_id = 5;         // 32 bytes (ADR-014)
  Commitment commitment = 6;
  string venue = 7;           // decoder id, e.g. "svm.pumpfun", "evm.pons_launchpad"
  Producer producer = 8;
  int64 observed_at_unix_micros = 9;
  int64 block_time_unix_micros = 10;
  oneof kind {
    Trade trade = 20;
    Create create = 21;
    Graduate graduate = 22;
    Transfer transfer = 23;
    BalanceUpdate balance = 24;
    PoolState pool_state = 25;
    FeeClaim fee_claim = 26;
    TokenMeta token_meta = 27;
    OraclePrice oracle_price = 28;
  }
  reserved 11 to 19;          // envelope growth
  reserved 29 to 39;          // future kinds (additive only within v1)
}

message Trade {
  Address token = 1; Address trader = 2; Address pool = 3;
  enum Side { SIDE_UNSPECIFIED = 0; BUY = 1; SELL = 2; }
  Side side = 4;
  Amount token_amount = 5; Amount quote_amount = 6; Address quote_asset = 7;
  Amount fee = 8;
  bytes tx_ref = 9;           // signature (SVM) or tx hash (EVM)
  PhaseHint phase = 10;       // curve | pool — decoder hint; st-state owns lifecycle
  string price_quote = 11;    // decimal string, quote per token, computed at the adapter
  string price_usd = 12;      // from the latest logged OraclePrice with cursor <= this trade
  bytes oracle_event_id = 13; // which OraclePrice was used (replay parity)
}
message Create    { Address token = 1; Address creator = 2; bytes params = 3; bytes tx_ref = 4; }
message Graduate  { Address token = 1; Address to_pool = 2; string to_venue = 3; bytes tx_ref = 4; }
message Transfer  { Address token = 1; Address from = 2; Address to = 3; Amount amount = 4; bytes tx_ref = 5; }
message BalanceUpdate { Address token = 1; Address owner = 2; Amount balance = 3; string source = 4; }  // source: account_stream | transfer_fold | balanceof_reconcile
message PoolState { Address pool = 1; Amount reserve_base = 2; Amount reserve_quote = 3; }
message FeeClaim  { Address token = 1; Address claimer = 2; Amount amount = 3; bytes tx_ref = 4; }
message TokenMeta { Address token = 1; uint32 decimals = 2; string name = 3; string symbol = 4; Amount supply = 5; string uri = 6; }
message OraclePrice { string asset = 1; string price = 2; string conf = 3; string source = 4; }  // e.g. SOL/USD from Pyth account
enum PhaseHint { PHASE_UNSPECIFIED = 0; CURVE = 1; POOL = 2; }

message HeightMarker {
  string chain = 1;
  uint64 height = 2;
  bytes height_hash = 3;
  oneof status {
    Confirmed confirmed = 10; Final final = 11; Dead dead = 12;
    Undo undo = 13; CoverageGap coverage_gap = 14; CoverageFilled coverage_filled = 15;
    EpochChange epoch = 16; DecoderDrift drift = 17;
    DecoderFailure decoder_failure = 18; KeySalt key_salt = 19;
  }
  Producer producer = 20;
}
message Confirmed { repeated uint32 events_per_partition = 1; bytes event_id_xor = 2; uint32 partition_layout_version = 3; }
message Final     { repeated uint32 events_per_partition = 1; bytes event_id_xor = 2; uint32 partition_layout_version = 3; }
message Dead {}
message DecoderFailure { string venue = 1; bytes tx_ref = 2; string reason = 3; }
message KeySalt { Address token = 1; uint32 k = 2; bool enabled = 3; }
message Undo { uint64 from_height = 1; uint64 to_height = 2; }
message CoverageGap { uint64 from_height = 1; uint64 to_height = 2; string kind = 3; }   // ingest | spool | provider
message CoverageFilled { uint64 from_height = 1; uint64 to_height = 2; string source = 3; }
message EpochChange { uint64 epoch = 1; uint64 config_version = 2; ChainCursor handover_cursor = 3; }
message DecoderDrift { string venue = 1; string program_or_contract = 2; string detail = 3; }
```

### 12.1 Schema evolution rules

1. **Within `v1`: additive only.** New fields take new tag numbers; removed fields become `reserved` (number and name); no field changes type or meaning; enums only gain values, and consumers treat unknown enum values and unknown fields as ignorable.
2. **CI:** `buf breaking` against the last released schema on every PR touching `st-events`; golden vectors per venue decode to byte-identical events.
3. **`decoder_version` vs topic version:** `decoder_version` (header) changes when *decoding logic* changes but the schema does not; consumers treat a bump as a re-decode signal (rollup rebuild for affected ranges). The topic suffix `.v1` changes only for a **breaking schema change**.
4. **`v2` dual-produce window:** the adapter produces `v1` and `v2` together until every consumer group has cut over and 7 days (log retention) have passed; then `v1` production stops and the topic is deleted after retention. The raw spool is unaffected (re-decode targets whichever version is current).
5. The schema version, `decoder_version` and `config_version` are exported as metrics and included in the spool manifest.

---

## 13. Metrics per ingest process

Every series is labelled `chain`. Provider series add `provider`, decoder series add `venue`.

| Area | Metrics |
|---|---|
| Providers | `ingest_provider_connected`, `ingest_provider_reconnects_total`, `ingest_provider_breaker_open`, `ingest_provider_frames_total`, `ingest_provider_bytes_total` (wire, compressed if negotiated), `ingest_provider_credits_estimated_total`, `ingest_provider_first_wins_total` (race), `ingest_provider_chain_id_mismatch_total` |
| Ring / lanes | `ingest_ring_bytes`, `ingest_ring_dropped_frames_total`, `decode_lane_depth_bytes`, `decode_lane_wait_seconds` |
| Decode | `decode_events_total{venue,kind}`, `decode_errors_total{venue,reason}`, `decoder_drift_total{venue}`, `decode_seconds` |
| Dedupe | `dedupe_dropped_total{reason=overlap\|race\|replay}`, `dedupe_window_entries` |
| Finality | `head_height`, `confirmed_height`, `final_height`, `confirmed_lag_heights`, `reorg_depth_heights_bucket`, `dead_heights_total`, `undo_ranges_total` (page) |
| Spool | `spool_buffer_bytes`, `spool_objects_written_total`, `spool_gap_heights_total`, `spool_upload_seconds` |
| Producer | `producer_send_seconds` (p99 gate), `producer_inflight_bytes`, `producer_spool_bytes`, `producer_spool_age_seconds`, `producer_errors_total`, `producer_epoch` |
| Coverage | `coverage_gap_heights_open`, `coverage_gap_age_seconds` |
| Freshness SLIs | `ingest_event_age_seconds` (`now − observed_at` of last produced), `ingest_chain_lag_seconds` (`head_time − last_produced_block_time`) |
| Lease | `lease_held`, `lease_transitions_total`, `config_version` |

FACT: today the EVM crate exports **zero** Prometheus metrics and has no `/metrics` route (A §11). Solana has lag metrics but no ClickHouse insert-latency metric (B risk 6).

---

## 14. Migration touchpoints (for `migration-plan.md`)

| Stage | Ingestion change |
|---|---|
| 0 | EVM: timeouts on RPC/ClickHouse/Redis, liveness probe, metrics, `eth_chainId` check, dedupe key with `tx_hash` and retained `block_hash`; Solana: arm fallback provider, compression billing A/B; robinhood reconciled onto `main` with the resume pin (ADR-015); **0.10 Alpenglow / 200 ms-slot readiness of today's indexer** (activation 2026-09-28); 0.11 Prometheus in the testing cluster |
| 1 | `st-events` crate (proto with ordinal, account-derived identity, `OraclePrice`/`TokenMeta` as events, completeness markers, schema-evolution CI; FinalityGate; `EventLog` trait in-process); both lanes emit `ChainEvent` + `HeightMarker` in-process; dedupe windows; cursor-based resume re-enabled on Solana; venue decoders behind `VenueDecoder`; sequencer-feed hot path for Robinhood; 1.7 `st-market` (fed by the indexer snapshot RPC + existing Redis bus; no broker needed) |
| 2a | raw tap (transactions, stream B, oracle) → **best-effort** raw spool writer + Blob manifest (with filter changes) + gap records + nightly parity job |
| 2b | Event Hubs **Standard vs Premium** bake-off incl. bot-lane p99; partition plan A = 8 / B = 4 / C = 2, one DLQ; dual-emit behind a flag; producer spool; shadow consumer verifies cursor continuity and completeness markers |
| 2c | `st-sink` with complete-height batches (see `clickhouse-architecture.md`) |
| 2d | tenants move from tee to read-only consumer groups + spool bootstrap; tee deleted |
| 3 | ingest process loses fold/HTTP/ClickHouse/Redis responsibilities (`st-state`, `st-sink`, `st-market` take them); **Kubernetes Lease + Postgres epoch**; lease release on shutdown; rolling deploys |
| High scale | automated spool gap-fill + 99.99 % completeness SLO; hot-key salting tuned per chain |
| 5 | Base/BSC via `evm_flavour` modules and registry entries; per-venue `history_depth` and backfill credit estimate |
