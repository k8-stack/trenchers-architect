# Independent adversarial review: data-platform architecture rev 2

*Reviewer: independent principal infrastructure engineer (no authorship stake). Date 2026-09-14. Scope: `architect/data-platform/` rev 2 (target-architecture, architecture-decisions, ADR-001…016, migration-plan, scaling-and-capacity-model, reliability-and-failure-model, clickhouse-, ingestion-, multi-chain-, multi-region-, query-, storage-architecture, redis-role-and-migration, observability, security-and-isolation, current-state-analysis). Evidence: A–F research files, prod tree `st-main` @ 3f057dbae. Read-only; no package file edited.*

*Labels: **FACT** (cited code, measurement or primary source), **INFERENCE** (my reasoning), **UNVERIFIED**.*

---

## 1. Verdict

The shape is right. Put canonical, commitment-tagged events behind a replayable log at the decoder. Split ingest, state, sink and serving. Keep money in Postgres. Use one home region per chain with read-only edges, and scale by trigger. For a <10-person team this is broadly the correct target, and rev 2 fixes real rev-1 errors (NATS durability, the branch confusion, "replica before data model").

The package has three kinds of weakness. Its correctness mechanisms are specified at the level of intent, not protocol, and several contradict each other across documents. Its capacity model leaves out the component that is already saturated. Its migration plan has no effort sizing.

**The single most dangerous flaw is that Postgres is treated as the safe place to move things, while Postgres is excluded from the capacity model and is already the measured bottleneck.**
- FACT: on 2026-08-23 the st-api HPA was cut from 6 to 3 replicas because "the Micro Supabase instance's QUERY THROUGHPUT" saturated and st-api returned 500s (`k8s/frankfurt/apps/hpa.yaml:42-49`; C §8 row "Postgres").
- FACT: `require_auth` does a Postgres lookup on every authenticated request (C §1.1, `middleware.rs:100-152`).
- The package then moves more onto Postgres: `order_intents` on every order, `swap:idem`, control cursors, leaderboard award logs, notifications written row-first, the raw-spool manifest, bot cursors "per decision", and runtime flags.
- `scaling-and-capacity-model.md` §10 declares "Postgres / Supabase money path" out of scope.
- Every other bottleneck has a trigger. The money database has none, and it breaks first under user growth.

**Close second: the canonical log's ordering and fencing semantics are not closed.** Events are keyed by token across 8–32 partitions, yet the design also requires:
- deterministic state digests;
- deterministic sink batches whose ClickHouse dedup token is derived from a cursor range;
- a per-chain "discard lower epoch" rule.

None of the three is achievable without a cross-partition completeness protocol, and the package never defines one (§2, rows C1–C3).

---

## 2. Claims checked against evidence

| # | Claim (doc § ) | Problem | Evidence | Severity |
|---|---|---|---|---|
| C1 | Sink batches are "deterministic cursor ranges" with `insert_deduplication_token={chain}:{from}-{to}`, so retries are exactly-once (ADR-005 §6; clickhouse-architecture §4.3) | `evt.{chain}` is keyed by token over 8–32 partitions (multi-chain-architecture L135–259). A range `[from,to]` of a totally ordered cursor is complete only once **every** partition has delivered past `to`. Nothing in `HeightMarker` tells the sink that a height is complete (ingestion-architecture §12 protobuf: no per-partition counts). Suppose a lagging partition delivers an event with cursor < `to` after the batch is committed. It then either lands in a later batch with an overlapping range, or gets re-batched under the **same token with different content**, which ClickHouse silently drops as a duplicate. **Data loss, not duplication.** | ingestion-architecture L22 ("consumers needing total order use cursor + ctl markers", with no protocol given); F §1.3 (token dedup is content-blind) | **High** |
| C2 | "checkpoint + replay yields identical state digests" (ADR-011 consequences); warm standby promotes ≤10 s | Multi-partition consumption interleaves partitions non-deterministically. Any cross-token state then diverges between leader, standby and replay: boards (global top-N), wallet cohorts, bundle and sniper classes, "first buyer". On promotion every `st-market` sees an epoch change and resyncs. | INFERENCE from the key strategy; B §Q2 hop 3 (today's lanes also route multi-mint txs to lane 0) | High |
| C3 | "Consumers track `max_epoch` per chain and discard lower-epoch events" (reliability §2.1 split-brain; §1.2) | Events legitimately produced by the old leader **before** handover can still sit unconsumed on a slow partition after the first new-epoch event arrives on another. A per-chain max-epoch rule discards them. The new leader re-emits only from `last ctl marker − overlap`, so anything before the last marker is lost. The rule must be "discard lower epoch **only for cursor > handover cursor**", per partition. | INFERENCE; ADR-014 §5 | High |
| C4 | Fencing epochs come from a lease in `redis-coord` (AOF + async replica + Sentinel) (reliability §2.1; ADR-002) | An async-replicated `INCR` can be lost on failover. The next leader then reuses an epoch number, and fencing silently stops distinguishing zombies. Fencing tokens need a linearizable store. | F §2.6 and §3: "acknowledged writes can still be lost during a failover"; Sentinel/Cluster "last failover wins" | High |
| C5 | "A replayed identical event carries an identical `ver` and sorting key, so ReplacingMergeTree collapses it no matter how old the replay is" (clickhouse-architecture §3.1.2) | (a) The warm volume sets `prefer_not_to_merge = true` (§3.2 note), so rows re-sunk into partitions older than 30 d **never merge and never collapse**. (b) RMT collapses by **sort key**, not by `event_id`. `trades_v2` is keyed `(chain, mint, block_time, event_id)`, so a re-included tx with a new `block_time` (EVM reorg, or a Solana confirmed rollback) leaves both rows. (c) Additive MV rollups fire on every insert, whatever the RMT does later. | F §1.4 (dedup only at merge); clickhouse-architecture L164, L172 | High |
| C6 | `pulse_evm.trades` "keeps its existing sort key `(chain, token, block_number, tx_hash, log_index)`" (clickhouse-architecture §3.2) | This directly contradicts ADR-014 §1 / target §4 rule 5: "EVM identity never uses block-scoped positions". In ClickHouse the RMT sort key *is* the dedup identity. A re-included tx gets a new `block_number` and `log_index`, so the old row survives forever unless an explicit `is_deleted` row with the **old** key is written, and the runbook only retracts "events that no longer exist". | B L1051; ADR-014 | High |
| C7 | "Decoder fix (re-decode) … deterministic versions collapse old rows" (ingestion-architecture L370); DLQ redrive "emits with original ids" (reliability §8) | `ver` includes `decoder_version` (clickhouse-architecture L118), so a re-decode inserts rows at a higher version. The facts collapse, but `candles_*_v2`, `mint_daily_v2` and `trader_daily_v2` **double-count**. The rollup partition rebuild is listed only for "deep corrections", not for redrives or re-decodes. | clickhouse-architecture §3.4 L220, §3.6 | High |
| C8 | Reliability §2.5 "Additive series that must absorb late corrections use VersionedCollapsing (ADR-005)"; §2.5 deep reorg "write VersionedCollapsing −1/+1"; §5 "additive rollups over VersionedCollapsing" | Contradicts ADR-005 §6 and clickhouse-architecture §3.6: VersionedCollapsing is not used for facts, and "No chain in scope today is in that class". | internal | Medium (doc drift on the correctness path) |
| C9 | ADR-014 §3 / reliability §5–6: sink checkpoint "written in the same batch" / "same INSERT batch … atomically" | ClickHouse has no multi-table atomic insert. clickhouse-architecture §4.3 correctly specifies a three-step pending/committed protocol instead. The older statement is wrong and will be implemented by someone. | F §4 (the RI says "where possible") | Medium |
| C10 | §4.3 restart probe: "`SELECT count() FROM target WHERE chain = ? AND cursor ∈ range`" | `trades_v2` has no cursor column in its sort key. The probe is a scan of whole day partitions (~20 M rows per Solana day), and so is the hourly "Log ↔ ClickHouse XOR per height range" reconciliation (reliability §11). No height-ordered projection is defined. | clickhouse-architecture L164 | Medium |
| C11 | `event_id = H(chain, signature, ix_path, kind)` covers every kind (ADR-014; target §4) | (a) `BalanceUpdate`, `PoolState` and `TokenMeta` in the protobuf carry **no `tx_ref`**. Prod derives holders from a second LaserStream **account** subscription (stream B, ≤800 mints, `holder_stream.rs`) and SOL/USD from a Pyth account. Their identity must be `(pubkey, slot, write_version)`. (b) Today's identity is `event_index`, "an ordinal over all trade events in a tx with per-venue base offsets" and **no ix path** (B L1154). One instruction can emit several events of the same kind, so `ix_path+kind` collides unless an ordinal is added. (c) The "one-time copy of history" into `trades_v2` cannot compute `ix_path` for historical rows (there is no raw data), so identities break at the cutover and any replay crossing it duplicates. | B §1.3, L165–167, L1154; ingestion-architecture §12 | High |
| C12 | Raw spool gives "re-decode → canonical events identical by construction" (target §5; ADR-013) | Not by construction. (a) The subscription filter is **dynamic**: "three dynamic sets are merged into the same filter" (B L165), and stream B follows the user-driven wanted set. (b) Decoding depends on enrichment: decimals from `mint_decimals`/RPC, `price_usd` from the oracle (`trades_v2.price_usd`, which is absent from the `Trade` protobuf), and `TokenMeta` from DAS. (c) The spool is tapped only from the transactions socket. Replay parity therefore holds only if enrichment inputs are themselves logged events. | B L165, L210, L242; clickhouse-architecture L150–151 | High |
| C13 | Stage 0.2 exit: "Redis used ≤ 60 % of maxmemory" / "headroom ≥ 40 %" after deleting `bots:events` | Pub/sub publishes do not occupy keyspace memory. 1.06 GB of the 1.46 GB used is `registry:snapshot` + `registry:ledger`, which leave only in Stage 3.5. The criterion is unreachable in Stage 0 unless `maxmemory` is raised (the container limit is 3.5 Gi, so 1.95 GB is an arbitrary cap). | D §7 | Medium |
| C14 | Stage 0.2 "AOF `everysec` on prod Redis" | The 820 MB snapshot hash is re-flushed every second (ADR-011 context; hset ≈ 1,345/s lifetime, fields ≈ 1.37 KB, DERIVED ≈ 1.8 MB/s of AOF) onto an **8 Gi** PVC, on a node shared with the indexer. Expect AOF-rewrite forks of a ~1.5 GB process every few minutes, and disk-fill risk. Do not enable AOF on this instance before the snapshot moves off. | D §6.1 (PVC 8Gi), §7 | Medium |
| C15 | "Redis ingress 44.7 MB/s is dominated by bot fan-out" (target §1.1; ADR-002; capacity §1.4) | Measured lower bound: `bots:events` ≥ 1.36 MB/s + per-bot ≈ 1.1 MB/s = 2.5 MB/s of 44.7 MB/s, from a truncated sample. Lifetime averages are in 37.4 / **out 56.0** MB/s. The attribution is INFERENCE, labelled FACT. Removing the publish is still right, but its effect is unquantified. | D §7 | Low–Med |
| C16 | Event Hubs Premium 1 PU suffices through S4 (25 chains), "peak 4.0 MB/s near 1-PU floor" (capacity §4.2, §7.1) | Throughput is not the binding quota. **Premium allows 200 partitions per PU and 100 event hubs per PU.** Registry partitions are A = 32, B = 16, C = 8 for `evt` (and the TOML puts the same count on `rt`), plus `ctl` and three DLQ topics per chain. S3 (1A + 4B + 7C) ≈ 2 × 152 + 12 + 36 ≈ **350 partitions → 2 PU**. S4 (1A + 6B + 18C) ≈ 2 × 272 + 25 + 75 ≈ **644 partitions and 150 hubs → 4 PU ($3.9 k/month)**. That alone fires ADR-004's ">4 PU" revisit with the log at ~0.8 MB/s. | https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas (Premium: "100 per event hub, but there's a limit of 200 per PU at the namespace level"; "Number of event hubs per namespace: 100 per PU"); multi-chain-architecture L135, L257–259 | High (cost and decision) |
| C17 | "Event Hubs Premium can hold up to 90 d within included storage at our volumes" (ADR-010 table) | S1 log is 22.8 GB/day, so 90 d ≈ 2.05 TB, against 1 TB included per PU. Only ~44 d fits. | capacity §4.1; F §2.4 | Low |
| C18 | Cross-region payload "derived frames only ~50–150 KB/s per chain" (target §6; ADR-007 §5; multi-region §8) | The 54 KB/s is the **board plane only**. Edge read models also need card, room, trade-tape, price and signal deltas. ft-1's Solana tee copy publishes `pulse:events` ~400 KB/s + `signals:trades` ~670 KB/s + `room:events` ~51 KB/s (CSV-inflated; D §3), i.e. roughly 0.4–1.2 MB/s real. Snapshot bootstrap bytes per edge pod boot are uncosted. The estimate is 3–10× low. Still cheap ($60–250/month per chain per region), but `rt` topic sizing and bootstrap are affected. | D §3 table, §6.2 | Medium |
| C19 | Home region per chain holds "ingest … execution **and money**", and a chain may home elsewhere "by design" (target §6; ADR-007 revisit) | Supabase is a single primary; replicas serve REST GET only and auth stays on the primary (F §5.4). A BSC chain homed in Asia would execute against money state 139–166 ms away (F §5.5). A non-GWC home is also a **full second home stack** (broker namespace, ClickHouse cluster + Keeper, backups, `redis-coord`), not a registry value. | F §5.4–5.5 | Medium |
| C20 | State RAM = cards × 16.4 KB (capacity §2, §4.1; ADR-011) | 16.4 KB is all-in process RSS ÷ cards. It includes allocator retention and caches, and prior incidents showed both glibc arena retention and an unbounded image cache in st-indexerd (memory: `st-indexerd-memory-two-layer-fix`, `st-api-glibc-retention-ratchet`). Cards grew +43 % in 2 days while trades grew ~5 % (D Δ table), so card count is driven by **missing eviction and hydration**, not by load. Using it as a marginal cost (S5 "~150 GB") is unsupported, and the holder-ledger term is missing. | D §6.2, implication 3 | Medium |
| C21 | Class-A "880 canonical events/s" (capacity §3) | 729 rows/s of that (24 h) is `holder_state`, a derived-state rewrite the design removes (D §6.3 insert table). Canonical trade + transfer + create events are nearer 600/s. The error is conservative, but it propagates into the `k` storage factor. | D §6.3 | Low |
| C22 | Solana confirmed ≈ "1 slot", so "Counters appear ~0.4–1 s later than prices" (target §4 table; ADR-009 consequences) | Evidence E quotes Helius: confirmed "a few seconds". Gating buy counts and volume, the headline numbers on a memecoin terminal, behind confirmation is a product decision with no measurement or owner. | E L380 | Medium |
| C23 | Bots take the provisional view **from the log** (target §3.3 diagram; §9) vs "Latency-critical fast paths do not depend on the broker" (ADR-004 §5) | The diagram routes bots through Event Hubs (linger 5–20 ms + fetch; ingestion-architecture L310). ADR-004 makes the direct lane optional. For snipers the choice is the product; it must be decided, not left optional. Vendor data suggests ~10 ms e2e on Premium, so this may pass, but the bake-off must include the bot lane. | https://techcommunity.microsoft.com/t5/messaging-on-azure-blog/benchmarking-azure-event-hubs-premium-for-kafka-and-amqp/ba-p/3377483 (~10 ms e2e at 1 MB/s, vendor) | Medium |
| C24 | target §9: "Where does it break first … `architecture-review.md`" | It points at a doc flagged as stale; the break order is not in the rev-2 set. | README note | Low |
| C25 | ADR-013 "one object per ~100 slots … ≤ 64 MB" | At 157 GB/day over ~273 k slots/day ≈ 57 MB/100 slots today. Already at the cap on a 5× peak day, before the 200 ms-slot change doubles slot count (E §0.3). The layout needs a byte-driven bundle rule, not a slot-count rule. | capacity §1.1; E L399 | Low |

---

## 3. Assumptions the design leans on

| Assumption | How it could be wrong | Consequence |
|---|---|---|
| **A1. Postgres can absorb money, intents, control cursors, award logs and notifications.** | Already saturated on Micro compute at single-digit req/s (hpa.yaml incident). FREE_BALANCE ≈ 47 % of DB time, and pooler search_path poisoning are known issues (memory). | Stage 0.8 `order_intents` "before broadcast" puts a synchronous PG write on every trade. A PG brown-out plus fail-closed money guards means trading halts. |
| **A2. Per-token partitioning buys something.** | No consumer parallelises by token. `st-state` and `st-sink` are one process per chain; bots shard by user/bot, not by token. Partitions buy only per-token ordering, which one partition would give totally. | You pay for cross-partition non-determinism (C1–C3) and Event Hubs PU quotas (C16) with no throughput benefit until the elephant exceeds ~1–2 MB/s per partition. |
| **A3. "Hot tokens are subscriber skew, not event skew"** (capacity §6; busiest mint 0.68 %). | A 7-day sample from a quiet week. Launch manias (a single token dominating a chain for hours) are the category's defining events (INFERENCE). | A mania token pins one partition (Premium ~1–2 MB/s per partition, F §2.4), throttles `ServerBusy`, grows the producer spool, and lags every token sharing that partition. The same key gets a single-threaded apply in `st-state`. |
| **A4. The adapter can mint deterministic canonical events.** | Enrichment (decimals, USD price, metadata), dynamic filters and account streams are non-deterministic inputs (C11, C12). | Spool re-decode parity (the Stage 2a gate) fails for reasons unrelated to bugs. Teams relax the gate, and the "replayable" guarantee becomes nominal. |
| **A5. Confirmed-only ClickHouse avoids retraction "in the common case".** | True for shallow reorgs. Replays, redrives, decoder-version bumps and warm-tier re-sinks are the common case for us (78 resubscribes/7 d, 8,696 flush errors/7 d; D §6.2). | Rollup double-counts and un-collapsed warm duplicates (C5, C7). |
| **A6. A managed Event Hubs Premium is cheaper than engineering time.** | At 0.26 MB/s the log costs $975/month, more than the whole ClickHouse line at S1 (capacity §4.3: $887). Standard (7-day retention, which is exactly the design's retention) is ~$120–250 (F §7). Geo-replication, the stated differentiator, is Stage 6. | The money matters less than lock-in to partition/hub quotas that the chain count, not load, will hit (C16). |
| **A7. `redis-coord` failover is short and safe.** | Sentinel default down-after is 30 s; epochs can regress (C4). | Money paths refuse for 30–60 s per failover. Fencing is unsound. |
| **A8. Read models are "a subset of state" that fits a stateless pod.** | Solana state is 14 GB, unmeasured for the read model (query-architecture L103 "to be measured in Stage 3"). | If the read model is multi-GB per chain, `st-market` is not stateless: HPA scale-out takes minutes, deploys trigger snapshot storms against the `st-state` leader, and edge boots pull GBs cross-region. |
| **A9. One st-state process per elephant chain is enough until T7.** | T7's remedy ("token-range shard with serve-side merge") breaks cross-token derived state: boards, cohorts, bundles spanning mints, wallet PnL. | The trigger fires into a redesign, violating ADR-012's own "a trigger does not start a redesign". |
| **A10. The team can run 7 stages with 7-day parity gates and dual paths.** | No effort estimate anywhere. The testing cluster has no Prometheus and staging has no metrics (observability L17–20), so most gates cannot be measured where they are meant to run. Alpenglow activates 2026-09-28 (E §0.3), before Stage 1.3 could possibly ship. | Stages overlap, dual paths persist (the old path is never deleted), and the platform ends up with both architectures. |
| **A11. Provider cost is linear and ≥ 2 providers per chain is affordable.** | Helius is already at 134 % of plan with prepaid credits exhausted (D §9). The wanted-set-driven stream B and RPC enrichment scale with **users**, not chains. | Provider spend grows on the user axis too, and no trigger covers that. |

---

## 4. Where it breaks first, then next, then next

**Scenario:** 12+ chains including a second elephant (BSC or Base under mania load), 3+ regions, 100 k concurrent WS users, 10 k+ req/s HTTP, 10–100× data. Chains and users are assumed to grow together, and each order assumes the previous break has been fixed.

### First order (breaks at user growth well before chain growth)

| # | Break | Mechanism | Metric that shows it | Package step/trigger? |
|---|---|---|---|---|
| 1.1 | **Postgres primary** | `require_auth` does one PG lookup per authenticated request (10 k req/s means thousands of QPS on one Supabase primary). Add `order_intents` writes before broadcast, notifications row-first, and bot cursors. Supabase read replicas cannot serve auth (F §5.4). | Supabase CPU / IO wait; pooler client wait; st-api p99 and 5xx on `/me`, `/portfolio`, `/bots`; `pg_stat_statements` top mean time | **Missing.** The session cache appears only as Stage 6.0; capacity §10 excludes Postgres; there is no trigger. |
| 1.2 | **WS fan-out and client egress** | 100 k × 100 KB/s = 10 GB/s; even at the 18 KB/s target = 1.8 GB/s ≈ $400 k/month at Azure internet rates (capacity §6) | `ws_egress_bytes_total`, sessions/pod, fan-out CPU, 4008 disconnects | Triggers T10/T11 exist, but **"CDN broadcast shards" is a name, not a design**: no protocol, provider feature or cost appears anywhere. |
| 1.3 | **Interest-driven provider subscriptions** | The wanted set (anonymous reads steer tracking; multi-chain L382) drives stream B, capped at 800 mints (B §1.3), plus RPC holder refresh. More users means more wanted tokens, which hits the cap or the credits. | wanted-set size vs cap; stream-B credits; holder freshness per token | **Missing.** |

### Second order

| # | Break | Mechanism | Metric | Package? |
|---|---|---|---|---|
| 2.1 | **`st-market` read-model bootstrap and consistency** | Pods scale 2 → 30+ per region; each pulls a per-chain snapshot from the `st-state` leader (a thundering herd on deploy). Replicas answer HTTP at different `(epoch, tick)`, so a user refresh can go backwards, and `s-maxage=1` CDN caching mixes ticks. | snapshot RPC latency and bytes; pod ready time; `dp_read_model_resync_total`; non-monotonic tick per client | Partial: T9 (CPU/p95) and the "≤ 50 % pod memory" gate. **Missing:** bootstrap from Blob, ready-time SLO, monotonic-read rule. |
| 2.2 | **ClickHouse read QPS on history** | 1–10 % cache miss at 10 k req/s is 100–1,000 QPS of keyset trades, settled candles and top-traders on a 2-replica cluster, with FINAL on bounded ranges and merges competing | chproxy queue rejections; p99 per user; `max_concurrent_queries` hits | Present (T1, T5, regional read-cluster trigger). **Missing:** serving immutable settled candle chunks from Blob/CDN instead of re-querying. |
| 2.3 | **Broker quotas by object count** | 12–25 chains × (evt + rt + ctl + 3 DLQ) topics exceed Premium's 200 partitions/PU and 100 hubs/PU (C16) | namespace partition and hub counts vs PU | **Missing** (T6 covers throughput only). |
| 2.4 | **Edge-home coupling** | Edge st-api needs an auth cache; writes proxy home at 94–166 ms; per-user portfolio spans chains homed in different regions | cross-region p95 on write proxy; edge auth-miss rate | Partial (Stage 6.0). |

### Third order (data 10–100×, second elephant)

| # | Break | Mechanism | Metric | Package? |
|---|---|---|---|---|
| 3.1 | **Elephant st-state** | RAM from cards + holder ledgers; a 60 s checkpoint of tens of GB to PVC plus an hourly Blob mirror; a warm standby doubles RAM; boot ≤ 60 s is impossible at 50–150 GB | `dp_state_apply_lag_seconds`, RSS/node, checkpoint duration, boot time | T7 exists; **the shard design for cross-token state is missing**. |
| 3.2 | **Hot partition** in a mania | One token exceeds per-partition ingress; `ServerBusy` hits that partition only; its co-keyed tokens lag | per-partition throttled requests; producer spool bytes; per-partition consumer lag | **Missing.** A salted key for a hot token with per-token sequence numbers is the usual fix. |
| 3.3 | **Home ClickHouse with two elephants** | Merges and parts; warm-tier duplicates never collapse; Keeper load from ~10 ZK ops per insert block (F §1.1) | parts per partition, merge backlog, Keeper latency, disk | T4 plus the elephant-cluster step exist. The warm-tier dedup hole is missing (C5). |
| 3.4 | **Provider spend** | ≥ 2 providers × 12+ chains, plus user-driven RPC | credits vs plan per chain | T3 exists (fires only at > 90 % by day 20). |

### Fourth order (organisational)

| # | Break | Mechanism | Package? |
|---|---|---|---|
| 4.1 | **Operator surface** | ~75 processes at S4, 17 triggers, 14 runbooks with monthly or quarterly drills (reliability §10: ≈ 40+ drills/year), per-venue decoder drift across dozens of venues | Generated control plane exists; **no on-call model, ownership map or drill budget**. |

---

## 5. Design-level critiques

### 5.1 Event Hubs Premium as the canonical log — **Modify**

- **Keep:** Kafka protocol, the `EventLog` trait, chain-cursor checkpoints (ADR-014), and a managed-first posture.
- **Change 1: don't pre-commit to Premium.** At S1–S2 the log is 0.26–0.38 MB/s avg and 1.3–1.9 MB/s peak.
  - Standard (1 MB/s per TU, 7-day retention, 32 partitions, 10 hubs/namespace, events billed at $0.028/M) costs ~$120–250/month (F §7).
  - Premium is $975 and buys geo-replication, which is a Stage 6 feature.
  - Bake-off Standard **and** Premium, including the bot lane p99 (C23). The Microsoft Premium benchmark (~10 ms e2e at 1 MB/s) is vendor data, and nothing comparable is published for Standard's multitenant tier (UNVERIFIED).
- **Change 2: fix the partition plan.** Partitions buy nothing for consumers (A2).
  - Proposed counts: A = 8, B = 4, C = 2 for `evt`; `rt` = 1–2; one `ctl` partition; one DLQ topic per chain with a `consumer` header.
  - That keeps 25 chains at ≈ 25×(4) + 25 + 25 + 25 ≈ 200–300 partitions, i.e. 1–2 PU, and under 100 hubs.
- **Change 3: add a completeness protocol.**
  - `HeightMarker{Confirmed}` carries `events_per_partition[]` plus an XOR of `event_id`.
  - Consumers apply and batch strictly by complete heights in cursor order.
  - This fixes C1–C3, makes digests deterministic, and makes reconciliation a by-product.
- **Change 4: plan hot-key salting now.** When a token exceeds X events/s, the registry flips its key to `token#k` and per-token `seq` restores order.
- **Kafka-endpoint limitations to record** (F §2.4):
  - transactions are preview (irrelevant with idempotent sinks);
  - compression is gzip-only on Premium/Dedicated (use in-message zstd);
  - Standard partition count cannot change after creation;
  - 1,000 Kafka consumer groups per namespace, which bounds testing tenants × chains × consumers, fine at ≤ 3 tenants;
  - SAS-token restrictions on the Kafka endpoint.
- **Alternatives considered:**
  - *Redpanda Community (3× arm64)*: ~$600/month plus real ops (NVMe, upgrades, BSL). A reasonable fallback, as stated.
  - *WarpStream*: ~100 ms p99 on Azure Premium Blob (F §2.5), fine for the sink and state but wrong for the bot lane. Revisit only at S5.
  - *No broker* (raw spool + in-cluster gRPC cursor stream from ingest): viable for sink and state at S1, but it re-couples consumers to the ingest process lifetime and gives testing tenants nothing better than today's tee. Reject.

### 5.2 Raw spool as a required Stage 2 component — **Keep, but narrow the promise and widen the tap**

- The cost is trivial (~$56–90/month, capacity §4.3). The value (decoder-bug recovery, incident reproduction, tenant seeding) is real.
- **It is not sufficient** as designed:
  1. It taps only the transactions socket. Stream B (account updates) and the Pyth oracle are not spooled (C11).
  2. Enrichment inputs are not logged (C12).
  3. The filter is dynamic, so a new venue cannot be backfilled from it.
  4. 30-day retention is shorter than ClickHouse's 180-day facts. A decoder bug found at day 45 needs Solana `getBlock` over ~12 M slots, which is expensive in credits and time, and the package never costs that path (capacity §10 excludes deep backfill).
- **It is partly premature**: the 99.99 % completeness SLO plus asynchronous gap-fill into the same layout is Stage 4-grade work. Ship Stage 2a as a best-effort tap with manifest and a gap record. Add gap-fill when a consumer actually depends on the spool (standby home, tenant seeding).
- Put the manifest in a Blob index, **not Postgres** (A1).

### 5.3 ClickHouse confirmed-only sink, deterministic versions, rollup rebuild — **Keep the principle, fix five holes**

1. **Warm tier never merges** (C5a). Either allow merges of tombstone/replacement parts on warm, or rule that any correction or re-sink touching partitions older than 30 d goes through staging + `REPLACE PARTITION`, never plain inserts.
2. **The sort key is the dedup identity** (C5b, C6). Put `event_id` immediately after the entity (`ORDER BY (chain, mint, event_id)` with a `block_time` minmax skip index, or a projection) so re-placement collapses. At minimum, the runbook must emit `is_deleted` rows **with the old key** for every re-placed event. Remove `block_number, log_index` from `pulse_evm.trades`' key.
3. **Any insert with a higher `decoder_version`**, and any sink replay not proven absent by the probe, triggers rollup partition rebuild (C7). Rebuild cost is "one day ≈ 20 M rows, seconds on a replica", which is cheap, so make it the default for all non-live writes. Better still, feed rollups from a refreshable MV over the last N closed hours with FINAL, and keep incremental MVs only for the live day.
4. **Batch determinism** requires the completeness protocol (§5.1). Without it the dedup token can drop real data (C1).
5. **`price_usd` and decimals** must be in the event (computed once by the adapter from logged oracle and decimals events), or excluded from facts. Otherwise re-sinks at the same `ver` produce arbitrary survivors.

**Replay double-count summary:**
- Facts: safe except on warm and on re-placement.
- Rollups: unsafe on any replay older than 1 h, any redrive or re-decode, and any checkpoint probe false negative.

### 5.4 One ClickHouse cluster per home region, 1 shard × 2 replicas, no sharding — **Keep**

- Vendor guidance and today's 275 KB/s write load both support it (F §1.2).
- **Modify the partitioning:** a shared daily partition across chains (`toYYYYMMDD(block_time)` with every chain in it) makes every rollup rebuild copy all chains (clickhouse-architecture L352). Keep monthly partitions for rollups and put class-A chains in their own fact table family, so an elephant's correction never rewrites small chains and the elephant-cluster move is a table move.
- **Add:** a height-ordered projection for probes and reconciliation (C10); Keeper sizing guidance for the insert rate at S5 (≈ 10 ZK ops per block; F §1.1).
- **Buy-vs-build:** re-run the ClickHouse Cloud comparison at the Stage 4 decision, not only at the elephant trigger. A 2-replica + Keeper + operator + backups + drills setup is a real on-call load for <10 people.

### 5.5 One `st-state` per chain; one multi-chain `st-market` with replicated read models — **Keep st-state; modify st-market**

**st-state:**
- Correct as a unit of isolation.
- Require a heap-per-card measurement (not RSS ÷ cards) and an explicit eviction SLO **before** Stage 3, because card growth is currently eviction-driven (C20).
- Require deterministic apply order (§5.1) so the warm standby is actually equivalent.
- Design the T7 shard now. Candidate: shard only per-token folds by key range, keep cross-token aggregates (boards, cohorts, wallet PnL) in a single "aggregator" consuming shard deltas.

**st-market:**
- A multi-chain binary is fine; a multi-chain *pod* is not the default for elephants. Deploy `CHAINS=solana` and `CHAINS=<rest>` pools from day one.
- Define a **read-model byte budget** per chain in the registry (for example ≤ 2 GB hot set).
- Bootstrap from the Blob checkpoint mirror, not the leader's RPC.
- Require `(epoch, tick)` in every response header with a client/CDN monotonic rule: sticky routing per client, or reject older ticks.
- Add a pod ready-time SLO (≤ 30 s).

### 5.6 Redis split into redis-rt / redis-coord; money guards fail closed — **Modify: drop `redis-coord`**

- **Keep:** disposable `redis-rt`, removal of snapshots and sole copies, and bounded clients.
- **Replace `redis-coord`:**
  - **Leases and fencing epochs** → Kubernetes `Lease` objects (etcd, linearizable; resourceVersion as epoch), which fixes C4 with zero new stateful infrastructure.
  - **Idempotency and intents** → Postgres, as planned. The package already moves `swap:idem` and intents there.
  - **Money rate limits** → degrade to an in-process limiter on Redis error (over-allowance bounded per pod) instead of refusing. The intent row is the real double-spend guard.
  - **The `botcmd` stream** → Postgres queue (`FOR UPDATE SKIP LOCKED`) or a small Kafka topic, since the broker now exists.
- **Result:** one Redis class to operate, and a Redis failover no longer halts trading.
- **Availability impact if kept as designed:** every Sentinel failover (≥ 30 s detection) becomes a trading outage, on the product's revenue path.

### 5.7 Home region per chain + edge kit; standby home; cross-region cost — **Keep the shape, correct the claims**

- The edge kit is right and correctly trigger-gated.
- **Correct:**
  - `rt` bytes are 3–10× low (C18);
  - snapshot bootstrap bytes are uncosted;
  - a non-GWC home is a full stack, and money cannot follow the chain while Supabase is single-primary in GWC (C19).
- **Standby home:**
  - The RTO "≤ 30 min" assumes Supabase promotion, which the package never verifies (UNVERIFIED whether Supabase read replicas can be promoted at all).
  - ClickHouse is "restored from backups plus sink catch-up": a ~300 GiB restore cross-region is hours, not minutes.
  - State it as "read-only degraded service in ≤ 30 min, trading RTO = Supabase's".

### 5.8 Canonical event identity — **Modify**

| Edge case | Package handling | Gap / fix |
|---|---|---|
| Solana failed txs | Filter `failed:false` at the provider (B L165) | Fine for trades. Failed txs still pay fees and bump nonces, so any fee/PnL analytics for our own bots must not use this stream. State it explicitly. |
| Inner instructions / self-CPI events | `ix_path` | Today's code has no ix path (B L1154); log-derived events need invoke-depth reconstruction; "Log truncated" loses events. Add `event_ordinal` within the instruction; define behaviour on truncated logs (emit `DecodeFailure`, not silence). |
| Jupiter multi-hop (A→SOL→B in one tx) | Two trades, different `ix_path`, keyed to **different partitions** | Per-tx atomicity is lost across partitions, so a consumer can see one leg without the other. The completeness protocol fixes apply order. Bundle and "route" analytics need `tx_ref` joins. |
| Multiple trades of the same kind in one instruction | Collide on `H(sig, ix_path, kind)` | Add an ordinal. |
| Account-update-derived Balance/PoolState/oracle | Undefined | Identity `(chain, pubkey, slot, write_version)`; commitment from the slot status. |
| EVM re-inclusion with different log order/content | "Latest confirmed placement wins" | The same position can hold different content after re-execution (different price, extra logs, revert). Identity by position-in-receipt is stable, but payload and `ver` must change, and ClickHouse needs old-key retraction (C6). |
| ERC-20 balance changes without logs (native value transfers, rebasing, fee-on-transfer, non-standard tokens) | Not addressed | Holder state from `Transfer` logs is wrong for these. Either declare them unsupported per venue in the registry, or add a periodic `balanceOf` reconciliation with budget. |
| Historical rows (pre-cutover) | "One-time copy" | Define `legacy_event_id` mapping, or a replay boundary cursor below which the spool is never re-sunk (C11c). |

### 5.9 Migration ordering and team capacity — **Modify**

- **Stage 0:**
  - add the `maxmemory` raise (C13);
  - remove AOF-now (C14);
  - add a **Supabase compute upgrade and st-api session/auth cache** (moved from 6.0);
  - add an **Alpenglow / 200 ms-slot readiness** item. It activates in 2 weeks; Stage 1.3 cannot be the vehicle.
- **Pull `st-market` forward.** The top user-visible pain is 15 rollouts/week × 60–90 s full market-data outages (D §6.1, C §8). `st-market` with a snapshot RPC from the indexer plus the existing bus does not need the broker. Proposed order: Stage 0 → 1 (identity, registry, FinalityGate in-process) → **3.3 st-market** → 2 (spool, log, sink) → 3.1/3.4 split → 4.
- **Stage 4.1 (replicas + Keeper) is independent of the log** and addresses an existential risk (no HA; restore RTO hours). It can start right after Stage 0 backups, but only if the team has capacity (see next item).
- **Effort (INFERENCE, rough):**

  | Stage | Engineer-weeks |
  |---|---|
  | 0 | 8–12 |
  | 1 | 12–20 |
  | 2 | 10–16 |
  | 3 | 16–24 |
  | 4 | 6–10 |
  | 5 | 6–10 per chain for the first, 2–4 after |
  | **Total** | **~60–90**, i.e. 2–3 dedicated platform engineers for 6–9 months, on a team that also ships FE, bots and support |

  The plan must name owners, cap WIP at two concurrent stages, and state what is not done while this runs.
- **Gates** assume Prometheus in the testing cluster and staging; neither exists (observability L17–20). "Install metrics in testing" is a Stage 0 prerequisite.

---

## 6. Missing pieces a reviewer would demand

1. **Postgres capacity and hardening plan:** load model, trigger, read-path offload (auth/session cache), connection budgets per service, write budget for every new PG table introduced by the package.
2. **Schema evolution of `ChainEvent`:**
   - protobuf evolution rules (field numbering, reserved tags, unknown-field handling);
   - `decoder_version` vs `.v1` topic semantics;
   - how a `v2` topic is dual-produced, and for how long;
   - a registry or `buf breaking` in CI.
3. **Historical backfill for new decoders beyond 30 d:** cost model for Solana `getBlock` / EVM archive; job isolation; when to say "no history before onboarding".
4. **Determinism contract for enrichment:** oracle, decimals and metadata as logged events; a list of every non-deterministic input to decode.
5. **Cost governance:**
   - per-chain unit economics (provider + compute + storage per 1 k events and per active user);
   - a per-chain spend kill-switch;
   - a monthly cost review (Helius was discovered at 134 % at cycle end).
6. **Data quality beyond counts:**
   - price sanity (outlier trades, stale oracle);
   - golden per-venue fixtures on live samples;
   - wash/bundle rule versioning (the `rule_version` column exists, but there is no process);
   - the J7 finalized recount, already known to be miscalibrated (reliability §11).
7. **On-call burden and ownership:** who is paged for which of 17 triggers and 14 runbooks, the drill calendar cost, and follow-the-sun reality for a single-region team.
8. **Testing strategy:** a deterministic replay harness (spool → events → state digest) in CI; chaos jobs (broker kill, Redis wipe, ClickHouse down) in the testing cluster with metrics; load tests for `st-market` at 10 k req/s; a reorg simulator for the EVM finality tracker.
9. **Vendor exit plans:**
   - Helius (single provider in prod today);
   - Supabase (managed PITR is the only money backup; no exit or export drill);
   - Event Hubs → Redpanda (R-LOG-2 exists, good);
   - Cloudflare (WS edge, steering, WAF all in one vendor).
10. **Hot-key and mania handling:** salting, per-token bulkheads in `st-state`, and board/UI degradation modes.
11. **Account deletion / privacy vs immutable spool and log:** user-linked data such as bot events or wallet↔user links must never enter `evt`/`rt`/spool (memory: `account-deletion-architecture`). State it as a contract rule.
12. **Security of tenant log access:** prod canonical-log read credentials in the testing cluster, rotation, and what a compromised tenant can infer (mostly public chain data plus derived signals).
13. **The "CDN broadcast shards" design,** or remove it as a named step.

---

## 7. What to build when (reviewer's classification)

| Item | Package bucket | Reviewer bucket | Note |
|---|---|---|---|
| ClickHouse backups + restore drill; system-log TTLs | Stage 0 | **Required now** | agree |
| Redis `maxmemory` raise; delete `bots:events` publish; client timeouts | Stage 0 | **Required now** | add the raise |
| AOF `everysec` on prod Redis | Stage 0 | **Not now** (after the snapshot moves off) | wrong bucket (C14) |
| Supabase compute upgrade + auth/session cache | Stage 6.0 (cache) / absent (compute) | **Required now** | wrong bucket |
| Money fail-closed idempotency in Postgres (`order_intents`) | Stage 0 | **Required now**, sized against PG | agree, with a PG budget |
| ClickHouse read-path fixes + chproxy + per-workload users | Stage 0 | **Required now** | agree |
| Alpenglow / 200 ms-slot readiness | Stage 1.3 | **Required now** (2 weeks) | wrong bucket |
| Codebase convergence (ADR-015) | Stage 0 | **Required now** | agree |
| Origin TLS, env var, load-shedding | Stage 0 | **Required now** | agree |
| Chain registry, `st-events`, identity, FinalityGate in-process | Stage 1 | **Required before multi-chain** | agree |
| `st-market` out of the singleton | Stage 3 | **Required now-ish** (deploy outages) | pull forward |
| Raw spool (best-effort tap) | Stage 2a | Required before multi-chain | agree; defer the 99.99 % SLO and gap-fill |
| Canonical log on a broker | Stage 2b | Required before multi-chain | agree; tier by bake-off, not Premium by default |
| Event Hubs **geo-replication / Premium-only features** | implied Stage 2 | **Required before multi-region (standby home)** | wrong bucket |
| `st-sink` confirmed-only + `trades_v2` | Stage 2c | Required before multi-chain | agree, with the §5.3 fixes |
| `st-state` out of process + checkpoint | Stage 3.1 | Required before multi-chain | agree |
| `redis-coord` (persistent Redis + Sentinel) | Stage 3.5 | **Unnecessary** (k8s Lease + Postgres) | reverse |
| ClickHouse 2 replicas + Keeper | Stage 4 | Required before multi-chain prod (and arguably now for HA) | agree |
| Point lookups to PG/KV | Stage 4.3 | Required at high scale | fine; do not add PG load before §6.1 |
| Parquet cold export + `DROP PARTITION` | Stage 4.2 | Required at high scale (≥ 180 d) | fine |
| Per-chain warm standby for class-C `st-state` | cold (registry) | agree | — |
| Elephant ClickHouse cluster | trigger | Required at high scale | agree |
| Edge region kit | Stage 6 | Required before multi-region | agree |
| Standby home region | Stage 6.3 | Required at high scale / business RTO | agree |
| Regional ClickHouse read cluster | trigger | Required at high scale | agree |
| Signed config bundle + Blob distribution (ADR-016) | Stage 1 | **Premature in full**; a git-generated ConfigMap is enough until region #2 | simplify |
| DLQ topics × 3 per chain | Stage 2 | Premature; one DLQ per chain | simplify (partition quota) |
| Reconciliation jobs (5 pairs, hourly) | Stage 2 gates | Required before multi-chain, but only `log↔CH` and `state↔CH`; the others later | trim |
| Quarterly drills for 14 runbooks | reliability §10 | Required at high scale; now only R-CH-1, R-RED-1, R-ING-1 | trim |
| CDN broadcast shards | user-axis step | Required at high scale; **currently undesigned** | design or drop |

---

## 8. Top 10 recommended changes (ranked)

1. **Put Postgres into the plan as a first-class bottleneck.**
   - `scaling-and-capacity-model.md` §10: delete "Postgres / Supabase money path" from out-of-scope. Add §1.5 "Postgres baseline" (compute tier, QPS, top statements, pooler clients) and trigger **T18**: PG CPU > 60 % 1 h, or pooler wait p99 > 50 ms → session cache, then compute step, then read offload.
   - `migration-plan.md` Stage 0: add **0.9** "Supabase compute upgrade + st-api auth/session cache (from 6.0)".
   - Every item that adds PG writes (0.8, 3.5, reliability §5 notifications, the spool manifest) gets a row-rate estimate.
   - Spool manifest → Blob index (`storage-architecture.md` L198).
2. **Specify cross-partition completeness and deterministic apply.**
   - `ingestion-architecture.md` §12: add `repeated uint32 events_per_partition` and `bytes event_id_xor` to `HeightMarker.Confirmed`.
   - ADR-014 §2 and §4: consumers apply and batch only complete heights in `(height, tx_index, ix_path, ordinal)` order.
   - clickhouse-architecture §4.3: `to_cursor` must be a complete height boundary.
   - reliability §2.1: fencing rule becomes "discard lower epoch only for cursor > handover cursor, per partition".
3. **Close the ClickHouse replay holes.**
   - clickhouse-architecture §3.2: `ORDER BY (chain, mint, event_id)` plus a `block_time` minmax index (or an explicit old-key retraction rule); `pulse_evm.trades` key without `block_number, log_index`; warm volume either merges or never receives inserts.
   - §3.6: rollup rebuild is **mandatory for any non-live insert** (replay > 1 h, redrive, `decoder_version` bump).
   - Add a height projection for the §4.3 probe and reliability §11.
   - Fix reliability §2.5 and §5 and ADR-014 §3 to match (no VersionedCollapsing; pending/committed protocol, not "same batch").
4. **Complete the event contract.**
   - ADR-014 §1: identity for account-derived kinds `(chain, pubkey, slot, write_version)`; add an `ordinal` within `ix_path`.
   - Oracle, decimals and metadata become logged events; `Trade` carries `price_quote` and `price_usd` computed at the adapter.
   - ADR-013 §1: tap stream B and oracle frames too, and record filter changes in the manifest.
   - migration 2c: define `legacy_event_id` for historical rows and a no-replay boundary.
5. **Re-decide the broker tier and partition plan with quotas in the model.**
   - ADR-004 §2: "tier chosen by bake-off among Standard and Premium; Premium required only at geo-replication".
   - multi-chain-architecture L257–259: `evt` partitions A = 8, B = 4, C = 2, `rt` = 1–2, one DLQ topic.
   - capacity §4.2 and T6: add partitions/PU and hubs/PU columns.
   - Add hot-key salting to ingestion-architecture §backpressure.
6. **Remove `redis-coord`.**
   - ADR-002: leases and epochs → Kubernetes `Lease`; `botcmd` → Postgres queue or a Kafka topic; money rate limits degrade to a local limiter; Redis = `redis-rt` only.
   - Update target §3.2 row 11, reliability §2.3, and Stage 3.5.
7. **Fix Stage 0 and the migration order, and add staffing.**
   - 0.2: raise `maxmemory` to ~2.8 GB (container limit 3.5 Gi) and drop "AOF everysec" until 3.5.
   - Add 0.10 "Alpenglow / 200 ms slot readiness (activation 2026-09-28)" and 0.11 "Prometheus in the testing cluster".
   - Move 3.3 `st-market` before Stage 2b.
   - Add an effort (engineer-weeks) and owner column per stage, plus a WIP cap of two concurrent stages.
8. **Make `st-market` genuinely stateless-scalable.**
   - ADR-008 §1: a registry `read_model_budget_bytes` per chain; `CHAINS=` pools for class A from day one; bootstrap from the Blob checkpoint mirror.
   - Every response carries `X-Tick: epoch.tick`, with monotonic reads enforced (sticky or reject older).
   - Stage 3.3 gate: pod ready ≤ 30 s at today's Solana size.
9. **Replace the state RAM model.**
   - capacity §2 `state_ram(c)`: `live_cards × heap_per_card + holders × heap_per_holder + fixed`, with `heap_per_card` measured by heap profile (not RSS ÷ cards); an eviction SLO (cards idle > N h ≤ X %).
   - ADR-011 revisit: write the cross-token aggregation design for T7 now.
   - Add a trigger for wanted-set size vs the stream-B cap and for provider credits driven by user reads.
10. **Correct the multi-region claims and fill the user-axis gap.**
    - multi-region §8: `rt` 0.4–1.2 MB/s per Solana-class chain (D §3), plus snapshot bootstrap GB per edge pod boot.
    - ADR-007: "a non-GWC home is a full home stack; money and execution stay GWC-latency-bound while Supabase is single-primary".
    - Standby home RTO split into read (≤ 30 min) and trading (= Supabase promotion, UNVERIFIED).
    - Either a design section for "CDN broadcast shards" (mechanism, vendor feature, cost/msg) or remove it from capacity §6 and T11.

---

*Sources (external):*
- Azure Event Hubs quotas — https://learn.microsoft.com/en-us/azure/event-hubs/event-hubs-quotas
- Microsoft, Benchmarking Event Hubs Premium (vendor) — https://techcommunity.microsoft.com/t5/messaging-on-azure-blog/benchmarking-azure-event-hubs-premium-for-kafka-and-amqp/ba-p/3377483

*All other external facts are cited through F (`research/infra-building-blocks.md`) and E (`research/competitors-and-indexers.md`).*
