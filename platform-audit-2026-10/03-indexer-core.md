# 03 — Indexer core: concurrency, registry, state, memory, restart

Status: DRAFT · Date: 2026-10-29 · Author: stream 03 (indexer core) · Sources: backend `st-wt-audit-main` @ `d0dc05d9a`
(prod runs `5a5c9f8a6`; `git log 5a5c9f8a6..d0dc05d9a` is 5 commits, all `st-botd` or `k8s` botd probes, so every indexer
claim below holds for the running image [Verified]); live telemetry 2026-10-22T17:42Z .. 2026-10-29T17:40Z (baseline) with
the incident window (from 17:40Z) called out where it is the only sample. Raw outputs: `evidence/03-indexer-core/`.

Paths are under `crates/st-indexer/src/` unless stated. "Prior" = `architect/redesign/03-state.md` (code `ce0df48df`..`0450a8009`,
2026-09-28/30), `02-decode.md`, `fix-01-restart-and-heal.md`, `fix-02-redis-registry-mirror.md`, `architect/data-platform/`.

## Summary

1. **There is no task per token.** The design is one shared `TokenRegistry` (a `DashMap<String, Arc<TokenState>>` plus ~30 side maps
   and 3 `RwLock`ed BTreeMap column indexes) mutated by **four synchronous ingest-lane workers** (`ST_INGEST_WORKER_LANES`, default 4),
   each a single tokio task that runs the 4,500-line stream-A handler to completion on one worker thread per call
   (`laser.rs:2352`, `laser.rs:3667`, `bin/st-indexerd.rs:11177`) [Verified]. The only per-token tasks are **room actors** for mints a
   browser is watching (`terminal/rooms.rs:5838`; 2,018 live, 4,529 max in 7d) [Verified]. Ingest-runtime alive tasks peak at 1.2k-3.3k
   per pod [Verified, Prometheus 7d].
2. **Ordering is per mint only if the tx is single-mint.** Single-mint txs go to lane `fnv(mint) % 4`; multi-mint (router/aggregator),
   no-mint, accounts (hash of pubkey) and control frames are pinned, and lane 0 receives all of the pinned txs (`laser.rs:2704-2760`).
   Measured 2026-10-29 16:04-17:04Z: lane 0 gets 261 of 602 updates/s (43%) and costs 1.31 ms/update vs 0.79-0.94 ms on lanes 1-3
   [Verified]. Lane 0 reached 0.96 of one core in 7d (mean 0.18) [Verified].
3. **One recv task feeds all lanes through bounded queues (4096 each) with `send().await` on full.** A full lane blocks the receive loop,
   so *every* lane and the socket stall (`laser.rs:3406-3425`). 10-27/10-28 saw 59,000 saturation events and p99 ingest lag 117-296 s
   [Verified]; those windows coincide with at least 7 restarts/handovers, so the trigger was catch-up after restarts, not organic traffic [Inferred].
4. **Memory is the binding constraint, not CPU.** memory.current 14.6-19.9 GiB against a 20 GiB limit; live heap 9.09 GB at 600,158 cards
   (15.2 KB per card all-in); RSS/live = 1.77; 5 OOMKills in 7d; 419,777 "emergency" evictions vs 8,167 "budget" evictions in 7d [Verified].
   CPU throttling is negligible (max 0.11% of periods).
5. **Alloc amplification is large:** 1.89 M allocations/s and 1.56 GB/s allocated at 602 handler updates/s (process-wide; the handler share
   is not separable without a profiler) [Verified totals, Unknown split]. Code shows ~12 venue parsers each rebuilding the account-key table
   and one `Vec<Pubkey>` per instruction for every transaction (`st-indexer-core/src/tx.rs:198-208`, `:272-281`) [Verified].
6. **Periodic whole-registry walks run synchronously on ingest workers.** 30% of the 96,117 slow (>=50 ms) handler calls in 7d overlap
   `cold_card_prune`, `budget_evict` or `board_pages`; `holder_book_evict` runs up to 251 s per pass; `recompute_all_cards` walks and
   clones all 600k cards every 600 s [Verified].
7. **Restart:** the standby builds a full registry before takeover (`boot_ms` 226,996 on 10-29 12:00Z). 24 handovers in 7d: median freeze
   5.6 s, 6 over 18 s, worst 269 s (a `CH_*` knob flip); 7 of 24 left `gap_slots` of 78-163 [Verified]. The latest deploy (12:00Z) lost the
   shadow cutover (`aborted_no_standby`) and froze for 24.9 s.
8. The "paired-route leftovers block archive" problem in the project memory is **not an indexer problem**: it lives in
   `crates/st-engine/src/paired_route.rs` and the bot-archive worker (doc 09). The indexer's "paired" is a different concept (cards priced
   through a quote mint, `paired_by_quote`).

Can one hot token, a launch burst, or a large inactive registry degrade the whole indexer? **Yes for the first two, by the router
back-pressure path; for the third, through memory and sweeps, not through lanes.** Details in section 9.

## Scope and method

Read the pinned tree (`st-wt-audit-main`), the deployed `st-indexerd` Deployment (`kubectl get deploy -o json`, secrets redacted), 7-day
Prometheus series and Loki lines through the MCP tools, and one read-only ClickHouse query. `kubectl exec` into the pod was refused by the
harness, so `/metrics` was read only through Prometheus. Nothing was compiled, nothing written. The Prometheus range tool returns windows
ending "now" (~18:02Z), so the final sample of any series sits in the incident window; every claim says which window it uses.

Prior work reused, not redone: card field/merge rules (`03-state.md` s2), snapshot/boot trace (`03-state.md` s6), band collisions (F-153),
cross-lane ordering (F-020), the registry having no signature dedup (F-039). Section "What changed since the prior package" lists what
moved.

## 1. Runtime and thread model

### 1.1 Four runtimes in one process [Verified]

| Runtime / thread | Created | Workers | Runs |
|---|---|---|---|
| `st-ingest` (tokio multi-thread) | `bin/st-indexerd.rs:10695-10703` | `split_worker_threads(cpus)` = `cpus - read` min 2 (`runtime.rs:178`); prod limit 7 CPU gives **6** (`st_indexer_tokio_runtime_workers{runtime="ingest"}`=6) | stream receive, 4 lane workers, ClickHouse writer, snapshot, ~22 spawned periodic tasks in `async_main`, 2,018 room actors, reconcilers |
| `st-read` | `bin/st-indexerd.rs:24174` | `(cpus/4).clamp(1,2)` = **1** | `/pulse/*`, `/terminal/*` HTTP reads |
| `st-board` | `bin/st-indexerd.rs:25707`, `runtime.rs` `BOARD_PUBLISHER_THREADS=1` | 1 | `BoardPublisher` 100 ms window loop |
| `st-health` | `health_plane.rs` | 1 current-thread | `/healthz/*`, `/readyz`, `/metrics` |
| `malloc-trim` (OS thread) | `alloc.rs:176-211` | 1 | `malloc_trim(0)` every 30 s |

Limits 7 CPU / 20 GiB, requests 3 CPU / 13,824 MiB, node pool `dataarm8` (`evidence/03-indexer-core/other-evidence.md`). The 6 ingest
workers are shared by 4 lane workers, the receive task, writers, ~2,000 room actors and every spawned periodic job; none of the lane
workers is pinned or prioritised. Separate runtimes isolate executor pools only; they are one cgroup (`runtime.rs:1-92`, author's own text) [Verified].

### 1.2 The ingest pipeline as built (stream A)

```
Helius LaserStream (gRPC)            [02: ingestion]
  -> run_stream_once recv task  (ONE per stream)  laser.rs:4541
       decode (tonic), Arc::new, tee tap, observe wire lag
       -> RouterSink.route_with_receipt            laser.rs:3446
            route_update()                          laser.rs:2704
              BlockMeta  -> Broadcast to all lanes (in lane order, awaits each)
              Account    -> Lane(fnv1a64(pubkey) % lanes)
              Tx 1 mint  -> Lane(fnv1a64(mint) % lanes)    (ST_INGEST_TX_ROUTING=on, default)
              Tx 2+/0 mints, everything else -> Lane(0)
            send_lane: try_send; on Full -> count saturated, await send()   laser.rs:3406-3425
  -> N lane queues  mpsc::channel(4096) each   laser.rs:5160 / ingest_queue_cap :2181
  -> N lane workers (one tokio task each)      laser.rs:3667-3790
       per item: queue-wait observe, billing meter (encoded_len walk), Arc::try_unwrap or deep clone,
       cutover gate, thread-local contexts, handler(update)  -- SYNCHRONOUS, no .await
  -> make_stream_a_handler closure (FnMut)     bin/st-indexerd.rs:11177
       BlockMeta | Account | Transaction arms
       Transaction: ~15 venue parsers, registry apply, ClickHouse try_send, rooms, Redis fan-out
```

Facts behind the picture:

- Lane count default 4, clamp 1..8 (`laser.rs:2352`); no `ST_INGEST_WORKER_LANES` in the Deployment env, and `st_indexer_ingest_queue_depth_lane`
  reports lanes 0-3 only [Verified]. Queue capacity 4096 per lane, clamp 64..65,536 (`laser.rs:2181`); the doc comment sizes it at
  ~2.3 s of the 1,750 updates/s peak seen on 2026-08-27 [Verified comment, not re-measured].
- The handler is `FnMut(SubscribeUpdate) -> ControlFlow` and synchronous. The worker task holds a tokio worker thread for the whole call
  (`laser.rs:3780-3790`). A panic kills the lane and the supervisor re-raises after joining all lanes (`laser.rs:5120-5140`) [Verified].
- Each lane owns its own handler instance (slot-time cache, Pyth gate) built by `StreamAHandlerDeps::for_lane` (`bin/st-indexerd.rs:10813`);
  everything else is `Arc`/atomic shared state [Verified].
- Overflow policy of the lane queue: **never drop, back-pressure the receive loop** (`laser.rs:2152-2172` design note; `send_lane`).
  The receive loop is single, so a full lane delays every other lane's items that are behind it in socket order.

### 1.3 Tokio runtime metrics (7d, per pod, max_over_time) [Verified]

| Runtime | alive_tasks max | global_queue_depth max | Reading |
|---|---|---|---|
| ingest | 1,208-3,264 (typical 2.5-2.9k) | 0-1,933 | task count tracks rooms (2,018 now) plus ~500 fixed; not tokens |
| board | 1 | 0-1 | one loop |
| read | 211-854 typical; **45,859 / 51,029 / 73,123 / 101,942 on four pods** | 44k-100k on those pods | HTTP/CH read fan-in exploded on the pods that were later OOMKilled |

The four read-runtime spikes are the 10-26/10-27 candle flood pods (`b9dd9c46b-6szbw`, `c9456db4-zxjvr`, `d7c67844f-lvqn2`, `b5bdc979-rh2zz`),
all of which appear in the OOMKilled list (PA-03-05). The semaphore fix (#4049: 24 global / 4 per mint, 503 after 500 ms, from project memory
`indexerd-oom-flood-2026-10-27`) is not re-read in code by this stream; the pods since 10-27 13:03Z show no read-task spike
(max 1,381) [Verified metric, Inferred cause].

## 2. Channels, queues and overflow policy

Capacity constants read at `d0dc05d9a`. "Depth metric" is a metric name that exists in Prometheus for it; "none" means none found by
this stream (the full inventory is not exhaustive: 45 `mpsc::channel` sites in the daemon binary, 30 in `laser.rs`, 22 in `gap_heal.rs`,
the rest are test or backfill-local).

| Channel / queue | Bound | Overflow policy | Where | Depth / loss metric |
|---|---|---|---|---|
| Lane queue (router -> lane worker) x4 | 4096 each | **await (back-pressure to socket)**; counts `queue_saturated` | `laser.rs:2181,3406,5160` | `st_indexer_ingest_queue_depth_lane{lane}`, `st_indexer_ingest_queue_saturated_total`, `st_indexer_ingest_queue_wait_ms_*` |
| ClickHouse writer `WriterEvent` | `channel_capacity` 100,000 | **`try_send`, fail = drop**: `frontier.note_dropped(slot)` holds the watermark so `gap_heal` replays; room told via `candle_revision::note_live_send_lost` | `persistence/clickhouse.rs:162`; `bin/st-indexerd.rs:570, 2656-2690` | writer metrics in doc 04 |
| Shadow writer sink (per lane, standby calls) | 65,536 | discarded when the call returns | `bin/st-indexerd.rs:11158,11290` | none |
| `wallet_pub` (tracked-wallet Redis publish) | 4,096 | `try_send`, counted in `wallet_pub_dropped` | `bin/st-indexerd.rs:6585,28292` | atomic only |
| Own-fill stamp -> Redis | 1,024 | `offer_from_record` try-send | `fanout/own_fill_stamp.rs:20` | none seen |
| `PulseEvent` broadcast (registry fan-out) | 16,384 | tokio `broadcast`: slowest receiver lags and loses | `fanout/broadcast.rs:37` | lag counters in doc 04 |
| Registry `launch_tx`, `dev_launch_tx` | 1,024 each | broadcast lag | `registry/mod.rs:8802-8803` | `launch_facts_undelivered` atomic |
| Room mailbox (per viewed mint) | 1,024 | **drop-newest**; client re-hydrates on seq gap | `terminal/rooms.rs:5392` | `rt_rooms_*`, `st_indexer_room_*` |
| Room frames broadcast (per room) | 256 | lag -> viewer re-hydrates | `terminal/rooms.rs:5435` | none |
| Room egress (all rooms -> Redis bridge) | 8,192 | refused -> `owed_resyncs` retry each 1 s | `terminal/rooms.rs:5490` | `rt_*` |
| Holder-stream frame channel | 8,192 | not traced | `holder_stream.rs:484` | not traced |
| Filter updates to LaserStream | 4 (1 on a standby) | `try_send`; stale entries dropped at resubscribe | `laser.rs:5231`; `bin/st-indexerd.rs:9274` | `FILTER_UPDATE_WRITE_FAILURES` |
| Quote-price log events | 4,096 | `ch_tx.send().await` in a task | `bin/st-indexerd.rs:11039,11073` | none |
| CH spool feed / adopt queue | `FEED_CAPACITY`, `ADOPT_QUEUE` | durable WAL absorbs | `ch_wal/spool.rs:749,757` | doc 04 |

Reading: the **only** back-pressuring queue on the hot path is the lane queue. Every output (writer, Redis, rooms, wallet publish) is
fire-and-forget with a counted drop. This is a deliberate design (ingest must never stall for an output) but it means output loss is
visible only through side counters and the frontier/gap-heal machinery, never as lane lag [Verified].

## 3. Locks and what they protect

All locks are `std::sync` (blocking) types or `DashMap` shard locks, taken inside synchronous handler code that runs on tokio workers
(`registry/mod.rs:44-45`: `use std::sync::{Arc, Mutex, RwLock}`; 38 `.lock()`, 61 `.write()`, 48 `.read()` call sites in the file) [Verified].

| Lock | Type | Protects | Taken by | Hold time |
|---|---|---|---|---|
| `by_mint` shard locks | `DashMap<String, Arc<TokenState>>` | the card store | every fill (`entry()` in `commit_card_inner`, `registry/mod.rs:20349-20367`), every sweep (`get`/iterate) | short per entry; sweeps iterate all 600k |
| `new_by_recency`, `final_stretch_by_progress`, `migrated_by_recency` | `RwLock<BTreeMap>` (`:7658-7660`) | column indexes | write on create / re-key / migrate / `rekey_final_stretch_after_recompute` (`:29630`); read by board and page readers | write: per trade that moves a card across the 75% line or changes %; read: board 100 ms window |
| `adoption_fence` | `RwLock<()>` (`:8102`) | ordering of native-adoption vs create/close publications | exclusive: native adoption (`:23598`); shared: witnessed CREATE, terminal close | microseconds (author), only DLMM-like pool init for an unknown mint |
| `windows`, `signals`, `holders` (ledger), `pumpswap_*`, `uncarded_fill_slots` ... | `DashMap` | per-mint side state | handler and sweeps | short |
| `evicted_mints` | `Mutex<VecDeque>` (`:8003`) | HDEL queue for the Redis snapshot | evict paths, snapshot tick | short |
| `served_visible` queue, `wash_census`, `named_main_pool_fee_order` | `Mutex` | misc | handler | short |
| `top_boards`, `search_index`, `dex_meta_roster` | `RwLock` | board / search structures rebuilt each tick | board publisher write, readers | rebuild time (board p99 163 ms per window) |
| Stall-probe atomics | atomics | job timing | sweeps | none |

Convoys and cross-lane coupling that the code and metrics support:

- **Whole-registry walkers vs the lanes.** `recompute_all_cards` (`:29679`) does `get -> clone (94 fields) -> recompute -> commit_card`
  for every mint, in a loop with no `.await`. `prune_cold_cards_bounded`, `evict_over_budget`, `board_pages`, `evict_holder_books` do the
  same class of walk. The stall probe attributes 30% of slow handler calls to these jobs (section 8.3) [Verified].
- **`std::sync::RwLock` write on the Final Stretch index** per recompute change (`:29631`) while the board's page reads hold read guards;
  prior F-145 documents ghost entries in this index [Prior, not re-measured].
- No lock is held across `.await` in the paths read here; the structure (synchronous handler, `FnMut`) makes that hard to do by accident [Inferred].

## 4. The token registry

### 4.1 Data structure and sizes [Verified unless marked]

`TokenRegistry` (`registry/mod.rs:7624`) is `Clone` over `Arc`s. Core fields (names as in code):

| Structure | Type | Size now (pod 692q4, 18:03Z) | Bounded by | Removal |
|---|---|---|---|---|
| `by_mint` | `Arc<DashMap<String, Arc<TokenState>>>` | **600,158** (`st_indexer_card_count`) | `CARD_STORE_MAX` 600,000 (`st_indexer_card_store_max`), soft: paced evictor | budget / cold / emergency evictor; page age-out does not remove cards |
| `new_by_recency`, `final_stretch_by_progress`, `migrated_by_recency` | `RwLock<BTreeMap<(key, mint), mint>>` | log line only (prior: 323k / 12k / 46k at 09-28) | 7-day age out every 30 s sweep | yes |
| `windows` (24 h trade ring per mint) | `DashMap<String, WindowTracker>` | 73,169 | orphan reaper `evict_window_trackers` + card removal | yes |
| `holders` (ledger) | `Arc<HolderLedger>` | 20,108 tracked | `holder_cap` LRU sweep | yes |
| `signals` | `DashMap<String, TradeSignalsTracker>` | 20,034 | LRU sweep | yes |
| `pumpswap_pools` | `DashMap<String,String>` | 13,209 | **none** | **no remove/retain/clear in `mod.rs`** |
| `pumpswap_pool_orientation` | `DashMap` | 12,118 | **none** | none |
| `canonical_ps_pool_cache` | `DashMap` | 11,188 | **none** | none |
| `proven_pumpswap_pools` | `DashMap` | 8,172 | **none** | none |
| `bc_pda_cache` | `DashMap<String,[u8;32]>` | **611,584** | **none** | none (insert at `:12835`, only reader/writer) |
| `uncarded_fill_slots` | `DashMap<String,u64>` | 100,013 | soft cap (prior: 200k) | none |
| `pumpswap_pool_quote` | `DashMap` | 10,123 | `POOL_QUOTE_MAX` 200k (prior) | oldest-first |
| `paired_by_quote` | `DashMap<String, HashSet<String>>` | 3,120 | 4,096 x 16,384 (prior) | rebuilt |
| `birth_pools`, `closed_mints`, `estimated_launch_creators` | | 17 / 3 / 0 | caps | retired with card |
| `durable_mints`, `evicted_markets` | | not in side-map metric | 1.5 M live part / 800k (prior) | bounded |
| `pending_pumpswap` | `PendingPumpswapFills` | n/a | TTL 120 s (prior) | TTL |

Metric `st_indexer_registry_side_map_entries{map}` (14 maps, `SIDE_MAP_LABELS` `registry/mod.rs:8550`) was the prior package's F-125
fix (T47) and works. I verified by grep at `d0dc05d9a` that `pumpswap_pools`, `pumpswap_pool_orientation`, `canonical_ps_pool_cache`,
`proven_pumpswap_pools` and `uncarded_fill_slots` have no `remove`/`retain`/`clear` call on them in `registry/mod.rs`. `bc_pda_cache`
is the largest: **611,584 entries after ~6 h of uptime (about 100k/h)**; at ~150 B per entry (String header + 44-byte key + 32-byte
value + DashMap slot; this size is my estimate, not measured) that is ~90 MB per 6 h or ~370 MB/day. Pods live ≤ 1-2 days today
because of deploys, so it never reaches a dangerous size, but the cache is keyed by every mint the holder path sees, including mints that
never had a card [Verified count, Inferred size]. It is cheap insurance to bound; it is not the memory story (PA-03-09).

### 4.2 Entry size

`TokenState` has 94 public fields (prior `03-state.md` s2; `registry/mod.rs` has grown since, not recounted). Measured average:
`st_heap_live_bytes` 9,094,734,279 B / 600,158 cards = **15.2 KB of live heap per card**, an upper bound for the card because the same
heap holds the 24 h window rings (73k trackers), holder ledgers (20k books), the candle ring (`TERMINAL_CANDLE_RING_MB=64`), Redis
snapshot build buffers and the read plane. Prior doc: 10-17 KiB/card in July, 1,353 B median gzipped snapshot field. The card itself
is cloned, not mutated, on every write (`Arc<TokenState>` clone + mutate + `commit_card`), so each fill allocates a full 94-field
card (Strings for name, symbol, uri, socials, pool, etc.) [Verified by prior and by `commit_card_inner`].

### 4.3 Lifecycle: creation, eviction, archive

- **Creation** paths: witnessed CREATE (pump.fun, LaunchLab, DBC, boop, sugar, send.fun, moonit, heaven ... each in its own arm of the
  handler), DEX-native adoption (pool init for an unknown mint, guarded by `native_birth_refused`, `bin/st-indexerd.rs:10851`), first
  fill for an unknown mint (a thin card; prior F-122), boot hydrate from the Redis snapshot, and durable restore from `pulse.token_card`.
  Rate now: card count saw-tooths +50/min then -230 every 5-10 min at the 600k cap (1-min series 17:01-18:01Z).
- **Eviction** (holder_reconciler sweep, `SWEEP_INTERVAL` 30 s, `holder_reconciler.rs:63`):
  1. `evict_stale_from_pages`: removes >7-day-old tokens from the column indexes (not cards).
  2. `prune_cold_cards_bounded(cold_cutoff, CARD_PRUNE_MAX_PER_PASS)`: cards off every column and untouched for `COLD_CARD_TTL_SECS`
     3,600 s, with the TTL scaled by cgroup pressure (`memory_budget::scaled_cold_ttl_secs`, `st-indexer-core/src/memory_budget.rs:253`:
     /2 at >=75%, /4 at >=85%, /12 at >=92% of `memory.max`).
  3. `evict_over_budget(CARD_STORE_MAX, batch, now - 300 s)`: coldest-first batches while over 600k.
  Reason label: **a prune is labelled `emergency` whenever the scaled TTL is below base, which already holds at the soft tier (>=75%)**
  (`holder_reconciler.rs:655`). Current usage is 16.09e9 / 21.47e9 = 75.0%, i.e. the
  daemon sits on the soft-tier boundary, so "emergency" is the normal steady-state evictor, not a backstop. 7d counts:
  **emergency 419,777; budget 8,167; cold 276** [Verified]. Alert text built on "nonzero emergency means the budget failed" is therefore
  misleading (PA-03-06).
- **Evicted card consequence** (prior F-122, not re-measured): a later fill re-adopts a thin card (counters 0, no ATH), partly repaired by
  `restore_from_durable_image` and the exact-counter overlay (`exact_counters.rs`, issue 1 LIVE).
- **Archive.** There is no "archive" lifecycle state for tokens in the registry: `TokenPhase` is `OnCurve | FinalStretch | Migrated`;
  "closed" is a tombstone in `closed_mints` (send.fun recycle or heal-lane close; 3 entries now), "evicted" means the card left `by_mint`
  (prior `03-state.md` s3.1). The "paired-route leftovers block archive" item is the **bot wallet archive** in st-engine/botd
  (project memory `paired-route-leftover-archive-stuck`), unrelated to the indexer registry [Verified by reading the memory note and
  the module names; no indexer code is involved].

### 4.4 What is retained for inactive tokens

| Retained | Until | Cost | Source |
|---|---|---|---|
| Card (94 fields) | 7 days if it is on a column (cannot be evicted, `collect_coldest_offpage` skips paged cards, now `registry/mod.rs:36577`), else cold TTL 3600/2/4/12 s | ~15 KB share | `holder_reconciler.rs`, prior s5 |
| 24 h trade ring | with the card or as an idle orphan; capacity never shrunk (prior: no `shrink_to` in `window_ring.rs`) | 73k trackers now | `registry/mod.rs` `evict_window_trackers` |
| Holder book | LRU cap (~20k tracked of 600k), snapshot copy remains for every card | 20,108 books | `holders` |
| Redis snapshot entry | until HDEL on eviction (queue drained each tick unless last flush failed) | 600k fields, 952 MB (09-29) | prior s6.1 |
| `bc_pda_cache`, 4 pool maps, `uncarded_fill_slots` | process life | see 4.1 | |
| `durable_mints` boot part (3.94 M u64 prefixes) | process life | ~32 MB | prior s1.2 |

A large *inactive* registry therefore costs RAM (card + snapshot + side entries), O(N) sweep time, and Redis space; it costs no lane
CPU directly because inactive cards receive no fills.

## 5. Parse -> normalize -> fold, per venue

### 5.1 The shape of the transaction arm [Verified, `bin/st-indexerd.rs:11705-16200`]

For every delivered transaction, on the lane worker, in this order (the handler repeats venue arms in one function; line numbers are the
first call site of each parser at `d0dc05d9a`):

1. `note_ingest_slot`, `slot_status::note_stream_trade_slot`, slot-time resolution (exact Clock-sysvar second, else interpolation from the
   `SlotTimeCache`, else wall clock in `minimal_filters` mode) `:11705-11800`.
2. `resolved_account_keys(info)` once (`:11815`), signers, fee legs (`axiom_fees::per_event_legs`), platform-wallet marks, router attribution,
   tx index. Thread-local guards for the rest of the call.
3. Venue arms, **each run unconditionally on every tx** (`parser_calls.note(parser, matched)` counts hit/miss): pump.fun create/migrate/collect
   from instruction bytes (`:12291-12401`), pump.fun trades from Anchor event logs `extract_all_trade_events` (`:12542`), PumpSwap from
   logs `extract_all_pumpswap_events` (`:12565`), LaunchLab `parse_launchlab_tx_live` (`:13262`), Meteora DBC `parse_dbc_tx_with_quotes`
   (`:13483`, with a quote-seed re-parse), Boop (`:13855`), Sugar (`:13959`), send.fun, Moonit (`:14304`), Heaven (`:14412`),
   DAMM v2 (`:14688`), DAMM v1 (`:14875`), Orca Whirlpool (`:14995`), Raydium CLMM (`:15189`), Raydium CPMM (`:15384`), Meteora DLMM
   (`:15535`), Raydium AMM v4 (`:15673`).
4. Per matched event: registry `handle_create` / `handle_trade` / `handle_pumpswap_trade_counted` / `handle_migration`
   (`registry/mod.rs:15216, 17004, 26679, 17785`), then the **trade choke point** `send_trade_and_stamp*` (`:134-440`): trade-leg bound,
   main-pool verdict, ATH raise, price pin, room feed, memory-first candle, `ch.try_send(WriterEvent::Trade)`, funnel counters.

Notes that matter for cost:

- There is **no program-id pre-dispatch**. Each parser walks the instruction list itself. Fourteen parser modules call
  `for_each_resolved_instruction` (not all are in the live arms: printr, token_metadata, trench are not on the hot list above), which rebuilds the resolved key table (`Vec<Pubkey>`) and allocates a `Vec<Pubkey>` per instruction
  and per inner instruction before it can reject the program (`st-indexer-core/src/tx.rs:198-208,272-281`); five parsers use the
  `_with_keys` variant that reuses the handler's table (CPI recovery, LaunchLab, DLMM, Raydium v4, CLMM)
  (grep count in `st-indexer-parsers/src/parsers`) [Verified by code]. The subscription (`STREAM_A_VENUES`, prior `02-decode.md` s1)
  already restricts delivered txs to the 15 venue programs, which limits but does not remove the repeat work: a tx that touches one
  program is still walked by all parsers.
- pump.fun and PumpSwap trades are decoded from **logs** (`Program data:` lines), others from instructions + token-balance deltas
  (`_with_deltas`, `_with_quotes`) [Verified, prior and code].
- Foreign-quote pools (non-SOL quote) are priced with `QuotePriceBook` (`st-indexer-pricing`), looked up in the hot path as a map read.

### 5.2 Per venue (fold target, ordering risk, failure behaviour)

Live volume is `pulse.trades` rows per venue, block_time 2026-10-28 17:00Z .. 2026-10-29 17:00Z (ClickHouse, `evidence/.../ch-venue-24h.md`).
Prior `02-decode.md` (2026-09-25) found DLMM with 0 stored rows (F-018) and Raydium AMM v4 / CLMM with no live caller; **both have since
changed**: DLMM stores 1.08 M rows/24h, CLMM 0.94 M, Raydium v4 21k [Verified, the table above; the fix commits were not located].

| Venue | Rows/24h | Decode source | Registry call | Card fold | Ordering exposure | On parse failure |
|---|---|---|---|---|---|---|
| pump.fun curve | 11.06 M (incl. PumpSwap, stored under brand `pump.fun`) | logs (trade), ix bytes (create/migrate) | `handle_trade`, `handle_create`, `handle_migration` | full card: price group, reserves, counters, windows, ATH, phase OnCurve/FinalStretch | single-mint -> hash lane; router-wrapped txs on lane 0 (curve multi_mint 3,374 out-of-order fills in 7d) | event not emitted; slot ledger records a shortfall; gap heal replays |
| PumpSwap AMM | (in the 11.06 M) | logs + `pool_pair_from_accounts` orientation | `handle_pumpswap_trade_counted`, `note_pumpswap_pool` | adopts a card from a fill ("re-adoption": thin); pool/orientation caches (unbounded) | pool unknown -> fill parked in `pending_pumpswap`, TTL 120 s; multi_mint 5,418 OOO in 7d | parked then expired; replay lane |
| Meteora DBC | 0.71 M | ix + deltas, `_with_quotes` | `handle_*` for brand (DBC, bags, jupiter_studio, moonshot ...) | curve reserves from pool snapshot (`dbc_pool_snapshot`); graduation to DAMM v2 or PumpSwap decided later by `venue_reconciler` | mint-routed | foreign-quote drops counted `skipped_quotes` |
| Meteora DAMM v2 | 5.07 M | ix + events, `_with_quotes` | native adoption guarded by `native_birth_refused` and `damm_pool_origin` | card price from main pool (`candle_main_pool::decide_live`) | mint-routed | `damm_dbc_auth_skips` counted |
| Meteora DAMM v1 | 22.6k | `_with_quotes` | as above | | | |
| Meteora DLMM | 1.08 M | `parse_dlmm_tx_with_deltas` | birth guarded by evicted-market memory (`evicted_markets`, 800k) | `birth_pools` (17 now) | | |
| Orca Whirlpool | 0.92 M | `_with_deltas` | orca create/trade | | | |
| Raydium CPMM / CLMM / v4 / LaunchLab | 0.38 M / 0.94 M / 21k / 0.13 M (+ stonkfun 0.14 M, bonk 25k) | `_with_quotes`/`_with_deltas`/live | `launchlab` family via `parse_launchlab_tx_live` (feeds the quote graph) | CPMM watch set via `cpmm_watch` | | |
| boop, sugar, send.fun, moonit, heaven, printr, trench | < 100 rows/24h each | logs/ix | per brand arms | | | |

Where the rows were not traced (blank cells) I did not read the arm; the table gives volume and the entry points. The brief's request for a
per-venue fold trace is satisfied for pump.fun / PumpSwap by the prior package plus the call map above; the other venues are listed as
**[Inferred] same commit door** (`commit_card_inner`) because every arm ends in `commit_card*`.

### 5.3 Fold: one fill, step by step (`registry/mod.rs:17004` `handle_trade`) [Verified from prior s2.1 + call list]

`unsettled_fill` bookkeeping -> `live_fills` mark (exact-zero rule) -> `holders` ledger update -> `exact_observe_trade` (exact-counter
overlay, issue 1, dedups by key) -> `commit_card_with_counted_fill` (clone `Arc<TokenState>`, mutate, `commit_card_inner` under the
`by_mint` entry guard with field-group merge rules) -> `update_signals` (bot signals; unconditional) -> `fanout.send(PulseEvent::Trade{..})`
(unconditional; `broadcast` 16,384) -> window ring push. `note_final_stretch_reached`, `note_curve_complete_while_new` and
`note_oob_hold` are side effects. The card is the unit of consistency; counters are max-merged, price is last-commit-wins unless the clone has
no trade anchor (prior F-126).

## 6. Event identity, dedup and ordering

### 6.1 Identity [Verified]

- A trade row is keyed `(slot, signature, event_index)`; `event_index_band_cutover_slot=452000000` separates the bands of pump.fun,
  PumpSwap and the LaunchLab family (prior F-153, fixed from that slot; env `EVENT_INDEX_BAND_CUTOVER_SLOT=452000000` on the Deployment).
- Slot/tx identity at the lane: each `LaneItem` carries the update plus `enqueued`, `mode` (`Live` | `Shadow`), receipts. There is no
  per-signature seen-set in the registry.

### 6.2 Dedup layers (what exists, what does not)

| Layer | Mechanism | Window | Evidence |
|---|---|---|---|
| Registry card apply | **none** by signature; counters protected by the exact-counter overlay's per-key duplicate refusal; price/anchor guarded by `newer`/`merge_newer_anchor` | | `card_counters_duplicates_suppressed_total`: 24,142 in 7d [Verified]; prior F-039 stays open |
| `PulseEvent::Trade` and `update_signals` | unconditional | | prior F-039 (`registry/mod.rs:16455,16692,25374` at 1fbc17121); recheck of line numbers not done |
| ClickHouse writer | 15-min trade-key set (`RecentTradeKeys`, cap 400k) + `CH_LIVE_LANE_DEDUP=1`, `CH_OLD_LANE_DEDUP=1` | 15 min | env on Deployment; doc 04 |
| Replay / heal | per-card anchor (`merge_newer_anchor`, `already_on_card`) | | prior s6.4 |
| Reconnect / shadow | `CutoverHold` stamps frames at or below the old leader's progress `Shadow` (not emitted); frames above go `Live` | | `laser.rs` `deliver_held`; `cutover_hold.rs` |

Fork handling: abandoned-slot rows are retracted by `live_retract` (always on since 10-16) and counted in the overlay; prior notes
~3,000 fork-reinclusion drops in one 10-22 event.

### 6.3 Ordering guarantees [Verified, code + metrics]

| Scope | Guarantee | Basis |
|---|---|---|
| Within a lane | strict FIFO (one queue, one worker, synchronous handler) | `laser.rs:3667` |
| Per mint | FIFO **only when every tx for it is single-mint** (hash lane); a mint also traded in multi-mint (router) txs has two lanes (its hash lane and lane 0) | `route_update`, `route_tx` |
| Per account (Pyth etc.) | FIFO per pubkey lane | `route_update` |
| Slot boundary | BlockMeta is **broadcast** to all lanes in lane order, awaiting each | `laser.rs:3480-3500` |
| Global | **none** across lanes | |

Measured out-of-order live fills (7d, `st_indexer_registry_out_of_order_fills_total`): curve multi 3,374 / single 1,362 / unknown 2,664;
PumpSwap multi 5,418 / single 2,459 / unknown 2,482; **17,759 of 152.4 M fills = 1.2e-4**. The 2026-09-30 reading was 61 in 6.65 h
(8.9e-6). The 13x rise is not explained: the new series has `route="unknown"` (5.1k, probably replay/heal/shadow applies, which have no
lane context) and `single_mint` out-of-order fills (3.8k) that the prior reading had near zero (1 + 2). Single-mint out-of-order should be
impossible under hash routing unless a mint's txs reach it through two different keys (e.g. mint routed by one mint of a two-mint tx where
the quote is not in `ROUTER_QUOTE_SKIP`) or after a lane count/handover change [Hypothesis; evidence to confirm: `tx_route_class` on a
sampled out-of-order fill, rate by pod age]. Impact is bounded as in the prior (guarded price, additive counters) except the order of
`Trade` frames to users and bots.

## 7. Memory: allocator, controls, growth

### 7.1 Allocator [Verified]

- Global allocator: `st_common::alloc_track::TrackingAllocator` (counting wrapper over the system glibc allocator), because the
  `jemalloc` feature is default-off (`alloc.rs:52-72`, `Cargo.toml:14-27`); metrics `st_heap_*` exist on the pod, confirming the build.
- Deployment tunables: `GLIBC_TUNABLES=glibc.malloc.arena_max=8:mmap_threshold=1048576:trim_threshold=524288`; `malloc-trim` thread
  every 30 s (`alloc.rs:176-211`; default, no env override found on the Deployment; the trim comment still says `MALLOC_ARENA_MAX=2`
  while the manifest now sets 8). `malloc_trim(0)` takes each arena lock while it walks it (author's comment, `alloc.rs:171-173`);
  the time that blocks other threads' allocations is **not measured** (the thread logs `took_ms` only when >=256 MiB is released).
- Process-wide live heap vs cgroup: live 9.09e9 B, `memory.current` 16.09e9 B, ratio 1.77; highwater 16.19e9 (this pod). Over 7d
  lifetime highwater maxima reached **19.97 GiB**; per-pod 6-hourly samples ran 13-19.9 GiB early in the week and 9.3-16.7 GiB after the
  10-27 fixes (`prom-7d-summary.md`) [Verified].

### 7.2 Controls that exist

| Control | Mechanism | Setting | Observed |
|---|---|---|---|
| Card cap | `CARD_STORE_MAX` + paced budget evictor | 600,000 | card count 600,014-600,269 (saw-tooth) |
| Cgroup-aware cold TTL | `memory_budget::scaled_cold_ttl_secs` | 0.75 / 0.85 / 0.92 tiers, TTL /2 /4 /12 | at 75.0% now; `emergency` evictions 419k/7d |
| Burst account | `MemoryBudget::reserve` RAII, cap 1 GiB | `MEMORY_BURST_CAP_MB` | `st_indexer_memory_burst_denials_total` 0, `burst_reserved` 0 |
| Periodic trim | `malloc_trim(0)` | 30 s | live/RSS gap still 1.77x |
| Candle ring | `TERMINAL_CANDLE_RING_MB` | 64 | |
| Candle-page semaphores | #4049, per project memory | 24 global / 4 per mint | not re-read |
| Read-plane concurrency | raw scans: 2 concurrent (`terminal::candles`, per `runtime.rs` doc) | | |
| Liveness isolation | `st-health` runtime | | |

The burst account is never denied (0) and never reserved at scrape time, so it is not what holds the process; the cgroup-pressure TTL
and the card cap are. Memory is held at about 75% by evicting cards, not by sizing the retained state to the limit.

### 7.3 Growth sources (ranked by evidence)

1. **Allocator retention** (glibc): live 9.09 GB vs 16.09 GB resident, 7.0 GB retained after trim [Verified]. The 10-27 post-mortem
   (project memory) saw 18-19 GB working set vs 5-8 GB live and 1 GB headroom, then 8.5 vs 4.7 GB after #4049/#4050. Now the gap is
   larger in absolute terms because the card store has grown back to 600k.
2. **Card store at the cap:** 372-424k cards on 10-22..10-27 (earlier cap-driven restarts), 473-590k after the 10-27/10-28 restarts,
   600k now. Memory per pod follows cards: 9.3 GiB at ~452k (10-27 11:42), 13.4 GiB at 590k (10-29 11:42), 14.6-16.1 GiB at 600k.
   Interpretation: ~15 KB per card all-in explains 9.1 GB; the other 7 GB is retention + read plane + snapshot buffers [Inferred].
3. **Read-plane task explosion** (10-26/27): 46k-102k alive tasks on the read runtime on four pods, each holding a request, buffers and CH
   result sets; matches the OOMKilled list [Verified metric; mechanism Inferred; fix #4049 not re-read].
4. **Unbounded side maps:** `bc_pda_cache` +100k/h, pool maps +1-2k/h each; MBs per day, not GBs (4.1) [Inferred size].
5. **Per-write card clone:** each fill clones and replaces a 94-field card; 252 fills/s (152.4 M / 7d) x card size drives allocation churn
   (section 8.2) but not steady-state growth.
6. **`recompute_all_cards` transient:** per card clone is freed immediately; peak is one card; no growth [Inferred].
7. **Redis snapshot builds** (`registry:snapshot`, gzipped JSON, dirty cards every 1 s, full rewrite hourly): transient buffers on the same
   heap [Inferred, prior s6.1].

### 7.4 The 10-27 OOM flood (TRE-8292) in code terms

Trigger (project memory): a bot flood on one `/candles` URL with a fixed `to` -> read-runtime tasks from ~200 to 46-102k (Prometheus,
above) -> RSS to the 20 GiB limit -> 5 OOMKills in 7d (`b9dd9c46b-6szbw`, `b9dd9c46b-qphhn`, `c9456db4-zxjvr`, `d7c67844f-lvqn2`,
`b5bdc979-rh2zz`; the handover log shows `b9dd9c46b-qphhn` at 10-26 16:40Z and `d7c67844f-lvqn2` at 10-27 11:49Z; the other three OOM pods have no handover line, i.e. they restarted by the crash path). The read plane has **one** worker, so the flood could
not take CPU from ingest, but it could take memory from everything [Verified: read workers=1, ingest lanes unaffected in CPU; memory shared].
Code fixes: #4049 candle-page semaphores, #4050 `malloc_trim` loop (`alloc.rs:163`). Not re-read: the semaphore code (`terminal::candles`).
Residual: nothing in the daemon bounds the *number of in-flight HTTP read tasks* (spawned per request on the read runtime) other than the
per-route semaphores; a different route with a similar fan-out is not covered [Inferred; check with `st_indexer_tokio_runtime_alive_tasks{runtime="read"}` alert].

## 8. Where work is amplified

### 8.1 Measured totals (same hour, 2026-10-29 16:04-17:04Z, pod 692q4 and its predecessor; pre-incident)

| Quantity | Value |
|---|---|
| Handler updates/s | 602 total: lane0 261, lane1 126, lane2 128, lane3 86 |
| Tx classes/s | single_mint 399, multi_mint 117, no_mint 17 (sum 533 tx/s) |
| Mean handler cost per update | lane0 1.31 ms, lane1 0.79, lane2 0.94, lane3 0.87 (busy-seconds / updates) |
| Implied single-lane ceiling (1 / mean cost) | lane0 ~760 updates/s, lanes1-3 ~1,060-1,270 updates/s |
| Registry fills | 252/s (152.4 M in 7d) |
| `pulse.trades` rows | ~237/s (20.5 M per 24h) |
| Allocations | 1.89 M/s, 1.56 GB/s allocated (process-wide) => 3,140 allocs and 2.6 MB per handler update upper bound |
| Slow handler calls (>=50 ms), 7d | 96,117 (lane0 34,001) |

The 2.6 MB/update figure cannot all be handler work (the board publisher, snapshot builder, recompute sweep, read plane and rooms allocate
too); it is an upper bound and its split is **[Unknown]** until a heap profile or per-callsite `dhat`-style counters exist
(`st_heap_*` are process-wide).

### 8.2 Code-level amplification (each is a verified call pattern, magnitude unmeasured)

1. Key-table rebuild per parser per tx (section 5.1): up to 14 `Vec<Pubkey>` builds + one `Vec<Pubkey>` per instruction per parser.
2. `Arc::try_unwrap(item.update).unwrap_or_else(|a| (*a).clone())` (`laser.rs` worker): a **deep clone of the protobuf update** when a
   broadcast peer or the tee encoder still holds a reference (stated by the author as paid on the worker, not the socket read).
3. Billing meter: `prost::Message::encoded_len` walks the full update per billable copy on the lane worker (`laser.rs` worker).
4. Card clone + 94-field commit per fill; plus `PulseEvent::Trade` with an `Arc<TokenState>` per fill into a 16,384 broadcast.
5. Whole-registry walks: `recompute_all_cards` every 600 s (`bin/st-indexerd.rs:26705`, default `REGISTRY_RECOMPUTE_SECS` 600; not overridden
   on the Deployment env) clones and recommits every card whose price group changed; `board_pages` per 100 ms window reads three pages;
   sweeps every 30 s.
6. `bc_pda_cache` and pool-map lookups per token-balance entry per tx hash a 44-byte String key.
7. **Repeated lookups:** `registry.snapshot_state(&rec.mint)` (a card `Arc` clone) is taken per landed row in the writer funnel
   (`bin/st-indexerd.rs:540-550`, `:493`), and again by room feed and ATH raise paths [Verified occurrences, cost unmeasured].

### 8.3 Sweeps that stall lanes (stall probe, `stall_probe.rs`)

`st_indexer_ingest_slow_handler_overlap_total{exported_job}` (7d): none 67,642; cold_card_prune 11,799; budget_evict 10,959;
board_pages 10,522; holder_book_evict 679; page_age_evict 254; window_tracker_evict 14; others < 6. So **~30% of slow calls overlap a
registry sweep that runs on an ingest worker**, ~70% overlap none of them (cause unknown: CPU loss, allocator lock, GC-like trim,
DashMap contention with room actors). Max single run (7d, per pod): `holder_book_evict` **124-251 s** (21 of 23 pods > 120 s),
`cold_card_prune` 1.87 s, `board_pages` 1.76 s, `page_age_evict` 0.93 s, `budget_evict` 0.38 s. A 251 s synchronous section on a
shared worker cannot be a continuous stall of a lane (only one of six workers), but it removes that worker from the pool for the
duration; with 4 lanes + 2,000 room actors on 6 workers that is a capacity loss of one sixth [Inferred].

Board publisher (own runtime): window p99 0.163 s against a 100 ms window; max 793 ms (3 h window 12:00-15:00Z). The prior author measured
p50 79 ms / p95 209 ms before moving it off the read runtime (`runtime.rs` doc) [Verified].

## 9. Answers to the brief's explicit questions

### 9.1 Can one hot token degrade the whole indexer?

**Yes, through the router, and the mechanism is verified in code; an actual hot-token event was not isolated in the 7-day telemetry.**

1. A mint's single-mint txs go to exactly one lane: `fnv1a64(mint) % 4` (`laser.rs:2509-2515`). A lane is one synchronous thread with a
   mean cost of 0.79-1.31 ms per update, so one lane cannot exceed ~760-1,270 updates/s no matter how idle the other three are. There is no
   work stealing and no per-mint sub-sharding.
2. The lane's queue holds 4096 items (~3-5 s at that ceiling). When it is full, `send_lane` awaits (`laser.rs:3411-3419`). The receive
   task is single, so it stops reading the socket and routing to **all** lanes; a BlockMeta broadcast is also delayed because it is sent to
   lanes in order (`laser.rs:3480-3500`). Every mint's freshness falls behind, not only the hot one's.
3. The lane's other mints (about 1/4 of the single-mint universe) share fate with it.
4. Scale of the effect seen: ingest p99 lag 117 s (10-27 05:42 and 11:42 windows), 296 s (10-27 17:42, 10-28 11:42); saturation events
   5,028 + 32,553 + 6,898 + 14,522 = 59,001 (6-hour increases) [Verified]. Both episodes line up with restarts/handovers (10-27 11:49, 12:29,
   12:36, 13:02, 15:26, 18:43; 10-28 11:18) not with organic launch bursts, so the observed saturation is **catch-up from restart replay**,
   not a hot token [Inferred; to confirm, compare `st_indexer_ingest_queue_saturated_total` increments to `handover` lines minute by minute].
5. Lane 0 is the weak spot for a different reason: it carries **all** multi-mint and no-mint txs, all control frames and the Pyth account,
   i.e. 43% of updates at 1.31 ms each, with a ceiling of ~760/s and a measured 7-day peak of 0.96 core. The 117 multi-mint tx/s are
   Jupiter-class router txs; a burst of aggregator traffic loads lane 0 without any single token being hot [Verified rates; Inferred burst].
6. Containment that exists: room mailboxes are per mint and drop-newest (a hot mint's *room* cannot back-pressure anything, 1,024 items),
   the writer channel is non-blocking, and the registry itself uses per-entry DashMap locks.

### 9.2 Can a burst of launches degrade it?

A launch costs the creation path (witnessed CREATE arm + `handle_create` + durable `pulse.token_card` write + Redis snapshot dirtying +
`PulseEvent::New` + signals), a new window tracker, a holder book, and an index insert under a `RwLock` write. In the 1-minute series
(17:01-18:01Z) the card count grows by about 50 per minute between evictor batches, i.e. ~0.8 new cards/s on the retained set; the
creates written by the previous pod were 8,360 in ~6 h (`ClickHouse writer drained ... creates=8360`, 11:59Z) = 0.39 creates/s. A
10-100x launch burst (4-40/s) would add 4-40 `adoption_fence` shared holds/s and card allocations (15 KB each) but nothing in the path is
quadratic; the first effect would be memory (cap eviction of other cards), then lane 0 if the burst's txs are router-wrapped. The measured
burst of record (10-27) was not a launch burst. **No launch-burst event exists in the 7-day window** to measure; the highest card growth
was 473k -> 515k over 12 h after a restart [Verified series, Unknown for a real burst].

### 9.3 Can a large inactive registry degrade it?

Yes, by three mechanisms, none of which touches lane CPU directly:

- **Memory floor.** ~15 KB per card all-in. At 600k the process runs at 75% of the 20 GiB limit (the soft tier). The system's effective
  headroom is 5 GiB, of which the 7 GB glibc retention is the dominant unknown (7.1).
- **Sweep time is O(N).** `recompute_all_cards` (600k clones), cold prune, board pages, holder-book LRU (up to 251 s) run on shared
  workers; 30% of slow handler calls overlap them (8.3).
- **Boot time is O(N).** The standby hydrates 600k snapshot fields (16 s) and 600k holder books (27 s) per prior s6.3 and then replays; the
  current standby took 227 s (10-29 12:00Z). A larger registry lengthens every deploy and every crash recovery [Verified for the 227 s;
  decomposition on this pod not collected, prior decomposition from 09-29: 141 s total].

### 9.4 Where the original "task-per-token" design assumption stands

It is not the design. The brief asked whether per-token tasks are appropriate; the system has **cards (data), not tasks**. The scaling
properties are those of a 4-way partitioned synchronous event loop over a shared concurrent map. Doc 14 should evaluate against that
baseline, not against a task-per-token model.

## 10. Restart, handover and recovery

### 10.1 Control-plane diagram

```mermaid
flowchart LR
  subgraph K8s
    D[Deployment st-indexerd<br/>RollingUpdate maxSurge 1<br/>maxUnavailable 0]
  end
  subgraph OldLeader[Leader pod]
    L[ingest lanes x4]
    W[CH writer]
    S[snapshot loop 1s]
    HP[health plane]
  end
  subgraph Standby[Standby pod]
    SB[warm / shadow boot<br/>hydrate snapshot + ledger<br/>+ CH tail replay]
    SH[shadow stream<br/>frames stamped Shadow]
  end
  R[(Redis<br/>leader lock, handover record,<br/>indexer:progress, indexer:shadow:id,<br/>registry:snapshot, registry:ledger)]
  CH[(ClickHouse<br/>pulse.trades, token_card, ingest_breaks)]
  HEL[Helius LaserStream]
  D -->|creates| Standby
  D -->|SIGTERM when standby Ready| OldLeader
  OldLeader --- R
  Standby --- R
  L --> W --> CH
  S --> R
  SB --> R
  SB --> CH
  HEL --> L
  HEL -.->|second subscription, shadow mode| SH
  SH -.->|cutover handshake: drained, hold, go-live| L
  HP --> D
```

Legend: solid = verified connection (code `cutover.rs`, `leader.rs`, `shadow.rs`, `persistence/snapshot.rs`, logs 10-29 11:59-12:00Z);
dashed = verified in code but exercised only when the cutover is offered (it was **not** offered on 10-29 12:00Z, `aborted_no_standby`).

### 10.2 What happens, in order (planned deploy) [Verified code + logs]

1. New pod starts as standby (not leader). It hydrates `registry:snapshot` (HSCAN) and `registry:ledger`, `pulse.token_card`, replays the
   ClickHouse tail since the snapshot slot (prior s6.3: 16 s + 27 s + 5 s + 0.2 s on 09-29), and keeps a `indexer:shadow:<id>` beat in Redis.
   With `ST_STANDBY_SHADOW=1` (set) it also opens its own LaserStream and applies frames as `Shadow`.
2. `/readyz` answers Ready for a standby only while its freshness deadline has not lapsed (`bin/st-indexerd.rs:24378`), so `RollingUpdate`
   may SIGTERM the old pod.
3. The old pod's SIGTERM intercept offers the **cutover** if a shadowing standby is found (`cutover::read_standbys`, `cutover.rs:1105`).
   Otherwise: "not offered; today's handover path runs" with an outcome label (`aborted_no_standby`, `aborted_schema` ...).
4. Old leader drain: lane queues drained for up to `ST_SHUTDOWN_DRAIN_MS` (3 s default) per lane (`laser.rs:2241`), the rest discarded and
   recorded as a `deploy_discard` break; ClickHouse writer drained (`h.shutdown()`); demotion write-back; persist holes
   (`DRAIN_HOLES_BUDGET` 3 s); handover record `{slot, at_ms, instance_id, last_publish_ms}` written together with lock release
   (`bin/st-indexerd.rs:30380-30540`); hard stop at `STEP_DOWN_DRAIN_MAX_SECS` 20 s (zombie guard); `terminationGracePeriodSeconds` 60.
5. New leader takes the lock, resumes the stream at `handover slot + 1` (`ST_RESUME_FROM_FRONTIER=1` also covers a crash with a 150-slot
   margin, prior s6.4), logs `handover: first stream frame ... gap_slots=N pause_ms freeze_ms`.

### 10.3 Measured (24 handovers, 2026-10-23..10-29, Loki `handover: first stream frame`)

| Statistic | Value |
|---|---|
| Handovers | 24 (21 pods since 10-22 + restarts) |
| Median freeze (`freeze_ms`) | 5.6 s |
| Freeze > 18 s | **6 of 24**: 18.7 s, 24.9 s, 93.9 s, 130.9 s, 160.8 s, 268.8 s (the last is the 10-28 knob flip) |
| `gap_slots` > 0 | 7 of 24: 88, 163, 145, 79, 78, 112, 87 slots (~31-65 s of chain) |
| Trades discarded at shutdown | e.g. 10-29 11:59: writer drained 4,004,776 trades, 0 dropped; discards recorded as `deploy_discard` |
| Standby boot | `boot_ms` 226,996-228,602 (10-29 12:00Z), previous 141,538 (09-29, prior) |

The 10-29 12:00Z deploy is the clearest recent record: new pod created ~11:56:34Z; old pod got SIGTERM 11:59:38.7Z and logged
`cutover: not offered; today's handover path runs outcome="aborted_no_standby"`; the old leader needed 18 s to settle (limit 20 s); the new
pod finished its own registry build at 12:00:20.8Z ("registry built by the standby before takeover; replayed only the takeover delta") and
streamed from 12:00:22.5Z: freeze 24.9 s, gap 0 slots. Why the standby was not a shadowing standby at that moment is **[Unknown]**: it was
Ready enough for SIGTERM but had not finished building (boot_ms 227 s); `ST_STANDBY_SHADOW=1` and `ST_CUTOVER_2C=1` are set. What would settle
it: `indexer:shadow:*` beats and `shadow` log lines between 11:56 and 11:59Z on pod `692q4` (the single log query I ran on that string was
dominated by the holder-stream chatter and did not reach them).

### 10.4 The knob-flip window (project memory `indexerd-knob-flip-handover-gap`, 2026-10-28 11:11-11:21Z)

Reproduced in the handover log: freeze 268.8 s, `gap_slots` 0, ingest p99 lag 296 s (6-h window 10-28 11:42Z). Code: a differing
ClickHouse DDL identity makes the new pod's cutover `not offered, schema pending (F-110)` (`cutover.rs:1294`); the old leader is killed
and the new leader runs the DDL and any relayout copy (102.5 M rows, 265 s on that day) before its writer and the SOL/USD mirror start.
Every `CH_*_RELAYOUT` / `CH_*` schema knob on the Deployment env (about 30 of them, e.g. `CH_CANDLES_1M_RELAYOUT`, `CH_COHORTS_RELAYOUT`)
is in this class; the env is baked into the manifest, so any change takes this path [Verified from the env listing and the memory note].

### 10.5 How long until the board and candles are right again?

Components, each with its evidence class:

| Item | After a normal handover | After a crash / aborted cutover |
|---|---|---|
| Stream position | resumes at H+1; gap 0 in 17 of 24, 78-163 slots in 7 | frontier resume, 150-slot margin [prior] |
| Registry cards | standby registry is current to `through=H` (replayed only the takeover delta) [Verified 12:00Z] | snapshot (<= 1 s old for dirty cards) + CH replay to the frontier; non-curve venues miss the snapshot-to-H window (prior F-151, **not re-measured**) |
| Board `epoch`/`tick` | continues from Redis (`board:pulse`), `st_indexer_board_epoch` | era reset counters exist (`st_indexer_board_epoch_era_resets_total`); not measured |
| Candles | live bars from the replayed rows; gaps by `gap_queue` heal | `gap_queue` 17,296 open breaks and `slot_missing_rows` 150,439 on the current pod |
| Heal completion | **not measurable from what I read**: open breaks are old (see below) | |

Open-break ages (max over 7d): `deploy_discard` 39.8 d, `slot_missing_rows` 45 d, `gap_queue` 30 d, `expected_lost` 29.8 d, `restart_gap` 18.4 h
(`evidence/.../other-evidence.md`). That means heal does not close most recorded breaks on any time scale visible in the 7-day window; the
detailed accounting belongs to doc 13, but for the indexer core the conclusion is: **recovery is correct at the stream and card level in
seconds to minutes, and the durable books (ClickHouse rollups, `ingest_breaks`) do not show convergence** [Verified metric, Inferred
meaning; open breaks can be benign classes such as `phantom_finalized`].

## 11. Graceful shutdown of in-flight work

| Work | Behaviour on SIGTERM | Evidence |
|---|---|---|
| Lane queues (<= 4096 each) | each worker drains with a 3 s budget (`ST_SHUTDOWN_DRAIN_MS`), checked before every handler call; the rest is discarded, metered for billing and recorded as one `deploy_discard` break; skipped entirely on a leadership step-down (fenced) | `laser.rs:2241, 3690-3790, 3880+` |
| Handler call in flight | cannot be interrupted (synchronous); overshoot is at most one call | `laser.rs` `drain_backlog` doc |
| Receive loop | stops on the shutdown watch; `StreamStop::Shutdown` | `laser.rs:4541+` |
| ClickHouse writer | `h.shutdown().await` final flush (stats logged); durable WAL (`CH_DURABLE_LOG_DIR=/var/lib/st-indexerd/chlog`, 48 GiB cap) replays on the next boot | `bin/st-indexerd.rs:30380-30390`, env |
| Token-card demotion write-back | drained with a budget | `:30393-30400` |
| Persist holes | 3 s budget | `:10608` |
| Handover record + lock release | atomic release-with-record | `:30430-30500` |
| Room actors, spawned periodic tasks | stopped by the shutdown watch; "nothing to drain" for most (comment at `:28000`) | |
| Overall | zombie guard 20 s; pod grace 60 s | `:6634` |
| Observed | 10-29 11:59:57Z: `stopped cleanly ... stepdown_drain_seconds=18 zombie_guard_secs=20`; writer drained 4,004,776 trades, 0 dropped, 0 flush errors | Loki |

Residual risk: the observed drain (18 s) is close to the 20 s zombie guard (90% of it); a larger registry or slower ClickHouse flush at
shutdown would hit the guard and exit with state unflushed. The WAL is the mitigation for writer rows [Verified numbers, Inferred risk].

## 12. In-memory state diagram

```mermaid
flowchart TB
  subgraph Ingest[st-ingest runtime, 6 workers]
    RX[recv task] --> Q0[lane 0 queue 4096]
    RX --> Q1[lane 1 queue 4096]
    RX --> Q2[lane 2 queue 4096]
    RX --> Q3[lane 3 queue 4096]
    Q0 --> H0[handler 0]
    Q1 --> H1[handler 1]
    Q2 --> H2[handler 2]
    Q3 --> H3[handler 3]
  end
  subgraph Reg[TokenRegistry - shared Arc]
    BM[(by_mint DashMap<br/>600k Arc TokenState)]
    IDX[(3 BTreeMap column indexes<br/>RwLock)]
    SIDE[(side maps: windows 73k, holders 20k,<br/>signals 20k, pool maps ~45k,<br/>bc_pda_cache 611k unbounded)]
    DUR[(durable_mints 3.9M,<br/>evicted_markets)]
  end
  H0 & H1 & H2 & H3 --> BM
  H0 & H1 & H2 & H3 --> SIDE
  H0 & H1 & H2 & H3 --> IDX
  H0 & H1 & H2 & H3 -->|try_send 100k| WR[CH writer]
  H0 & H1 & H2 & H3 -->|broadcast 16384| FAN[PulseEvent fan-out -> Redis bridges / signals]
  H0 & H1 & H2 & H3 -->|mpsc 1024 drop-newest| RM[room actors ~2000 tasks]
  SW[sweeps on ingest workers:<br/>recompute 600 s, prune/evict/board_pages 30 s,<br/>holder LRU 60 s] --> BM
  SW --> IDX
  BP[board publisher<br/>own runtime, 100 ms] -->|read| BM
  BP -->|read| IDX
  SN[snapshot loop 1 s] -->|read dirty| BM
  SN --> RS[(Redis registry:snapshot / ledger)]
  RD[read runtime, 1 worker<br/>/pulse /terminal HTTP] -->|read| BM
  MB[memory_budget<br/>cgroup ratio] -.->|scales cold TTL| SW
```

Legend: all arrows are verified in code (`registry/mod.rs`, `holder_reconciler.rs`, `laser.rs`, `board_publisher.rs`); the dotted edge is the
pressure feedback (read of `/sys/fs/cgroup/memory.current`). Sizes are the live reading of 2026-10-29 18:03Z unless marked.

## 13. Per-stage cost, bound, ordering and failure table (input to doc 14)

Costs are measured means or ceilings from section 8.1 unless marked. "Bound" is the queue/capacity limit; "Order" is the guarantee the
stage provides; "Failure" is what happens when the stage is slow, full or crashes.

| # | Stage | Cost (measured / code) | Bound | Order | Failure behaviour | Loss visible as |
|---|---|---|---|---|---|---|
| 1 | gRPC receive + tonic decode (1 task) | not measured separately; `STREAM_A_RECV_BLOCKED_NANOS` counts time blocked on full lanes | none (reads as fast as lanes accept) | socket order | blocked by a full lane; reconnect handled in doc 02 | `queue_saturated_total` |
| 2 | Route (`route_update`, `tx_route_class`) | scans token balances of each tx for mints, no decode | | decides lane | on dead lane returns Break -> subscription stops | |
| 3 | Lane queue | wait p99 up to 5,000 ms (top bucket) in the worst 7d hour | 4096 / lane | FIFO per lane | back-pressure to socket (no drop) | `queue_wait_ms`, depth gauge (6 h samples max 24) |
| 4 | Billing meter + `Arc::try_unwrap`/clone | `encoded_len` walk per update; deep clone when shared | | | | not measured |
| 5 | Venue parse (15 parsers, no pre-dispatch) | up to 14 key-table builds + per-instruction Vecs per tx | | | parser returns empty; `parser_calls` counts | `decode_funnel` stages |
| 6 | Registry apply (clone, merge, commit) | mean handler total 0.79-1.31 ms/update | `by_mint` 600k | per card: last-commit-wins except merged groups | stale clone can rewind price group (F-126, unmeasured) | `state_obs` writer scopes |
| 7 | Column index maintenance | RwLock write per re-key | 7-day age out | | ghost keys in Final Stretch (F-145) | log line |
| 8 | ClickHouse writer `try_send` | non-blocking | 100,000 | arrival order | full -> drop + `note_dropped` frontier + room notified | `WriterSendFailed` funnel stage; `ingest_breaks` |
| 9 | Room feed / ATH raise / pin | `snapshot_state` clone per landed row | room mailbox 1,024 | per room FIFO | drop-newest, client re-hydrates | `rt_*`, room control frames |
| 10 | `PulseEvent` fan-out | `Arc` clone + broadcast send | 16,384 | per sender | lagging receiver loses | doc 04/06 |
| 11 | Snapshot loop (Redis) | gzip JSON per dirty card, 1 s; hourly full rewrite | Redis maxmemory (3800mb now, project memory) | | write failure blocks the evicted-HDEL drain (F-148, mitigated live) | `snapshot_flush_failures_total` |
| 12 | Board publisher | window p99 163 ms vs 100 ms; max 793 ms | 1 thread | serial windows | overrun counted `board_window_overruns_total` | |
| 13 | Sweeps (shared workers) | cold prune 1.9 s max; holder LRU 251 s max; recompute O(600k) | per-pass bounds | | stall probe overlap | `slow_handler_overlap_total` |
| 14 | Eviction (memory) | budget/cold/emergency | cgroup tiers 75/85/92% | coldest first | thin re-adoption | `card_evictions_total{reason}` |
| 15 | Shutdown drain | 18 s observed | 3 s per lane, 20 s guard | | discards -> `deploy_discard` | `ingest_breaks` |

## 14. Metric names (tasks, queues, registry, memory) as present in Prometheus on 2026-10-29

Discovered with `count by (__name__) ({__name__=~"st_indexer_(ingest|card|registry|tokio|heap|task|queue|writer|rss|mem|evict|snapshot|board).*"})`
(138 names). The ones this stream used:

- Lanes/queues: `st_indexer_ingest_queue_depth{,_lane}`, `st_indexer_ingest_queue_saturated_total`, `st_indexer_ingest_queue_wait_ms_{bucket,sum,count}{lane}`,
  `st_indexer_ingest_handler_{busy_seconds,updates}_{total,lane_total}`, `st_indexer_ingest_slow_handler_{total,overlap_total}`,
  `st_indexer_ingest_tx_route_total{class}`, `st_indexer_ingest_tx_route_would_lane_total`, `st_indexer_ingest_lag_ms_*`,
  `st_indexer_periodic_job_seconds_max{exported_job}`.
- Tasks/runtime: `st_indexer_tokio_runtime_{workers,alive_tasks,global_queue_depth}{runtime}`, `st_indexer_tokio_worker_{busy_seconds_total,park_total}`,
  `st_indexer_tokio_workers`, `st_indexer_task_exits_total`.
- Registry: `st_indexer_card_count`, `st_indexer_card_store_max`, `st_indexer_card_evictions_total{reason}`,
  `st_indexer_registry_side_map_entries{map}`, `st_indexer_registry_fills_total`, `st_indexer_registry_out_of_order_fills_total{path,route}`,
  `st_indexer_card_counters_*` (duplicates_suppressed, parked, overlay_entries, ...), `st_indexer_cards_*`.
- Memory: `st_indexer_memory_{current,peak,highwater,lifetime_highwater}_bytes`, `st_indexer_memory_burst_{cap,reserved}_bytes`,
  `st_indexer_memory_burst_denials_total`, `st_heap_{live_bytes,alloc_ops_total,allocated_bytes_total,deallocated_bytes_total,sampler_up}`.
- Board: `st_indexer_board_*` (epoch, tick, window_seconds, window_overruns_total, retained_bytes ...). Snapshot: `st_indexer_snapshot_*`.
- Rooms: `rt_rooms_active`, `rt_rooms_cap`, `rt_rooms_{created,evicted,evictions_spared}_total`.
- Ledger: `st_indexer_ingest_breaks{kind}`, `st_indexer_ingest_breaks_oldest_open_age_seconds{kind}`.

Gaps (no metric found): per-mint hotness (events/s per mint, per-lane top mint), `window_ring` points total, snapshot payload bytes, malloc_trim
duration, per-callsite allocation, DashMap shard contention, `bc_pda_cache` growth alert. Event-loop lag is not a metric in this process
(the closest are `st_indexer_tokio_runtime_global_queue_depth` and `queue_wait_ms`).

CPU throttling and OOMKills (kube-state, cadvisor): throttled/total periods max 0.0011 over 7d (1 h samples); `last_terminated_reason=OOMKilled`
on 5 pods; restart increase 8.1 in 7d.

## What changed since the prior package (2026-09-28/30, `ce0df48df`..`0450a8009`) 

| Item | Then | Now (`d0dc05d9a` / prod `5a5c9f8a6`) |
|---|---|---|
| Lanes | 4 (`ST_INGEST_WORKER_LANES` on by default since 08-29) | same; lane 0 still carries multi/no-mint |
| Card cap | 600k, memory 17-18 GB | 600k, memory 14.6-16.1 GB on the current pod (after #4049/#4050 malloc_trim) |
| Handover | 3.6 s freeze, 0 slot loss (one measured deploy) | median 5.6 s, tail to 269 s; 7/24 with 78-163 slot gaps; `aborted_no_standby` on 10-29 12:00Z |
| Standby boot | 141.5 s | 227-229 s |
| Out-of-order fills | 8.9e-6 | 1.2e-4 (includes unknown-route replays) |
| Side-map metric | none (F-125) | present (14 maps) |
| Venues stored | DLMM 0 rows (F-018), CLMM/v4 no live caller | DLMM 1.08 M, CLMM 0.94 M, v4 21k rows/24h |
| Code size | `registry/mod.rs` 4,127-line struct region | struct at line 7,624, file 81,571 lines; bin 52,525 lines |
| Redis | 97.7% full (F-148) | raised to 3800mb / 6656Mi (project memory 10-29); fix-02 step 3 (mirror less) not verified here |

## Findings table

| ID | Sev | Status | One line | Evidence |
|---|---|---|---|---|
| PA-03-01 | P1 | Open | Lane 0 is a single-thread bottleneck: 43% of updates, 1.31 ms/update, ceiling ~760/s, 7-day peak 0.96 core; no work-stealing or split of multi-mint/no-mint txs | `laser.rs:2704-2760`; Prom 7d lane busy; 16:04-17:04Z rates |
| PA-03-02 | P1 | Open | One receive task + `send().await` on a full lane stalls every lane and the socket; 59k saturation events and p99 lag 117-296 s on 10-27/28 | `laser.rs:3406-3425`; `queue_saturated_total` 6 h increases |
| PA-03-03 | P1 | Open (design) | A hot mint is pinned to one lane by hash; lane ceiling 0.8-1.3 ms/update; no per-mint isolation; neighbours (~1/4 of mints) share fate | `laser.rs:2509-2515` [Inferred, no hot-token event isolated] |
| PA-03-04 | P1 | Open | Memory is the binding resource: 14.6-19.9 GiB of 20 GiB, 5 OOMKills in 7d, live heap 9.1 GB vs 16.1 GB resident (1.77x) | Prom `memory_*`, `st_heap_live_bytes`, kube-state |
| PA-03-05 | P1 | Mitigated | Read runtime (1 worker) accumulated 46k-102k tasks on four pods before OOMKill; nothing bounds in-flight read tasks globally | `tokio_runtime_alive_tasks{runtime="read"}` 7d; #4049 not re-read |
| PA-03-06 | P2 | Open | "emergency" eviction fires at the soft tier (>=75%); 419,777 emergency vs 8,167 budget evictions in 7d: the memory-pressure path is the steady-state evictor, and the label is misleading for alerts | `holder_reconciler.rs:655`; `memory_budget.rs:253`; Prom 7d |
| PA-03-07 | P2 | Open | Whole-registry sweeps run synchronously on shared ingest workers: 30% of 96k slow handler calls overlap prune/budget/board_pages; holder LRU up to 251 s per pass | `stall_probe`; `periodic_job_seconds_max` |
| PA-03-08 | P2 | Open | `recompute_all_cards` clones and recommits all changed cards every 600 s in one no-await loop | `registry/mod.rs:29679`; `bin/st-indexerd.rs:26705` |
| PA-03-09 | P2 | Open | Allocation amplification: 1.89 M allocs/s, 1.56 GB/s at 602 updates/s; up to 14 parsers rebuild key tables and per-instruction Vecs; no program-id pre-dispatch | `tx.rs:198-281`; Prom `st_heap_*` (split Unknown) |
| PA-03-10 | P3 | Open | Five maps with no removal path (`bc_pda_cache` 611,584 and +100k/h; pool maps; `uncarded_fill_slots`) | grep at `d0dc05d9a`; `side_map_entries` |
| PA-03-11 | P1 | Open | Planned-deploy freeze median 5.6 s but tail 19-269 s (6/24) and 7/24 with 78-163 slot gaps; last deploy lost the shadow cutover (`aborted_no_standby`) | Loki `handover: first stream frame` |
| PA-03-12 | P1 | Open | Any `CH_*` schema knob flip forces `aborted_schema` and a ~4.5 min no-writer window; ~30 such knobs live in the manifest | `cutover.rs:1294`; handover 10-28 11:18Z freeze 268.8 s |
| PA-03-13 | P2 | Open | Standby boot grew 141 s -> 227 s; the shutdown drain (18 s) is 90% of the 20 s zombie guard | logs 10-29 11:59-12:00Z |
| PA-03-14 | P2 | Open | No registry-level signature dedup; Trade frames and bot signals are emitted unconditionally (F-039 carried); 24,142 duplicate counter updates were refused in 7d | prior F-039; Prom |
| PA-03-15 | P2 | Open | Out-of-order live fills rose to 1.2e-4 (17,759 / 152.4 M in 7d), incl. 3.8k on single-mint routes, which hash routing should preclude | Prom `registry_out_of_order_fills_total` [cause Hypothesis] |
| PA-03-16 | P2 | Open | Writer overflow is drop + frontier note; room feeds and ATH have already applied the row; rooms repair via `candle_revision` | `bin/st-indexerd.rs:560-600, 2656-2690` |
| PA-03-17 | P2 | Open | Board publisher overruns its 100 ms window (p99 163 ms, max 793 ms) on its own single thread | Prom `board_window_seconds` |
| PA-03-18 | P3 | Open | Open `ingest_breaks` for 30-50 days (`gap_queue` 17,296 now; `slot_missing_rows` 150,439): heal does not close them on visible time scales | Prom `ingest_breaks*` (accounting in doc 13) |
| PA-03-19 | P3 | Open | Rooms reached 4,529 (cap 2,000 + 256 headroom); each is a tokio task with a 1,024 mailbox | `rt_rooms_active` max 7d |
| PA-03-20 | P3 | Open | Observability gaps: no per-mint/per-lane hot-key metric, no malloc_trim duration, no per-callsite allocation, no window-ring size | section 14 |
| PA-03-21 | P3 | Closed (scope) | "Paired-route leftovers block archive" is bot-wallet archive in st-engine, not the indexer registry | project memory; doc 09 |

## Measurements not available (and the safe way to collect each)

| Needed | Why not collected | Safe way |
|---|---|---|
| Handler-only allocation split | `st_heap_*` is process-wide | read-only: `perf`/`bpftrace` is not allowed; use a staging pod with a heap profiler under the tee (staging consumes 25% of prod frames, `ST_TEE_ENABLE`) |
| Hot-token event | no event isolated; no per-mint rate metric | `topk(10, rate(...))` needs a per-mint counter that does not exist; collect via a 5-minute Loki sample of `ingest health` log lines or ClickHouse `pulse.trades` GROUP BY mint, slot-bucket (read-only) |
| `/metrics` raw page | `kubectl exec` denied | Prometheus only (done) |
| Standby shadow state before 10-29 12:00Z cutover | log search drowned in holder-stream lines | Loki with a stricter filter: `|~ "shadow standby|cutover: offered|schema pending"` on pod `692q4`, 11:56-12:00Z |
| malloc_trim duration and arena lock stall | not logged below 256 MiB | read `took_ms` lines `target="st_indexer::alloc"` (Loki) over 7d |
| Per-lane saturation timeline at 1-min resolution | range tool returns 6-h steps here to keep output small | rerun with `stepSeconds=60` over 10-27 11:00-14:00Z |
| Dedup effectiveness in cards (F-039) | prior says unmeasured | ClickHouse compare `pulse.trades` per mint to card counters (doc 13) |
| Event-loop lag | not exported | add a periodic `tokio::time::interval` skew gauge (a code change, so doc 17) |

## Unresolved questions

1. Why did the 10-29 12:00Z deploy have no shadowing standby when `ST_STANDBY_SHADOW=1`? (section 10.3)
2. What fraction of `st_heap_allocated_bytes_total` belongs to the handler path versus board, snapshot, recompute and the read plane?
3. What produces the 70% of slow handler calls that overlap no known sweep?
4. Why are single-mint out-of-order fills non-zero (3.8k in 7d)?
5. Are there other `ST_*` / `CARD_*` / `REGISTRY_*` overrides in `trenchers-secrets` (key names unreadable to this stream)?
6. After a crash, what share of non-curve cards still miss the snapshot-to-H window (prior F-151)? Not re-measured.
7. How many of the 600k cards are on a column (cannot be evicted) now (prior 381k on 09-28)? The column sizes are only in a log line.

## Reproducible commands/queries (read-only)

Window for all: 7d ending 2026-10-29T17:40Z unless stated; run through `trenchers-ops` MCP.

```
# lane load and capacity
sum by (lane)(rate(st_indexer_ingest_handler_busy_seconds_lane_total{namespace="trenchers"}[1h] offset 1h))
  / sum by (lane)(rate(st_indexer_ingest_handler_updates_lane_total{namespace="trenchers"}[1h] offset 1h)) * 1000   # ms/update per lane
max_over_time((sum by (lane)(rate(st_indexer_ingest_handler_busy_seconds_lane_total{namespace="trenchers"}[5m])))[7d:30m])   # peak cores per lane
# back-pressure
sum(increase(st_indexer_ingest_queue_saturated_total{namespace="trenchers"}[6h]))            # expect 0 in a quiet window
histogram_quantile(0.99, sum by (le)(rate(st_indexer_ingest_lag_ms_bucket{namespace="trenchers"}[5m])))   # baseline ~2.4 s (bucket edge)
# memory
st_indexer_memory_current_bytes{namespace="trenchers"} ; st_heap_live_bytes ; st_indexer_card_count   # ratio = retention
sum by (reason)(increase(st_indexer_card_evictions_total{namespace="trenchers"}[7d]))
max_over_time(kube_pod_container_status_last_terminated_reason{namespace="trenchers",container="st-indexerd"}[7d])
# tasks
max_over_time(st_indexer_tokio_runtime_alive_tasks{namespace="trenchers"}[7d])   # per pod x runtime (84 series; aggregate before reading)
# sweeps vs slow handlers
sum by (exported_job)(increase(st_indexer_ingest_slow_handler_overlap_total{namespace="trenchers"}[7d]))
max_over_time(st_indexer_periodic_job_seconds_max{namespace="trenchers"}[7d])   # large result; post-process
# handovers
Loki: {namespace="trenchers", app="st-indexerd"} |= "handover: first stream frame"      # 24 lines expected in 7d
Loki: {namespace="trenchers", app="st-indexerd"} |= "boot complete"                      # boot_ms
# venues
SELECT venue, count() FROM pulse.trades WHERE block_time >= toDateTime('2026-10-28 17:00:00') AND block_time < toDateTime('2026-10-29 17:00:00') GROUP BY venue ORDER BY 2 DESC
# deployment shape
kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o json   # redact env values matching URL|KEY|TOKEN|SECRET|PASS
```

Raw data and transcriptions: `evidence/03-indexer-core/{prom-7d-summary.md,other-evidence.md,ch-venue-24h.md,indexerd-env-redacted.txt,deploy-redacted.yaml,pods.txt}`.
