# Code trace: the Solana lane (st-indexerd, st-bus, tee, Redis)

*Traced 2026-09-12 against `origin/robinhood` @ `6661c87d5` (worktree `st-wt-arch`). Input for `../current-state-analysis.md`, `../data-flow.md`, `../redis-role-and-migration.md`. File:line citations are against that SHA.*

---

# Solana data lane — architecture trace (`st-wt-arch` @ `robinhood` / `6661c87d5`)

All paths relative to `/home/anand/TrenchersAI/st-wt-arch`. Everything below is read from code unless explicitly labelled "doc claim" or "inference".

---

## 1. Data origin — Helius LaserStream (Yellowstone)

**Transport.** `helius-laserstream = "0.4"` (root `Cargo.toml:69`), wired in `crates/st-indexer/src/laser.rs`. Endpoint is region-derived: `https://laserstream-mainnet-<region>.helius-rpc.com` (`laser.rs:321-326`), default region `fra` (`laser.rs:40`), overridable via `HELIUS_LASERSTREAM_REGION` / `HELIUS_LASERSTREAM_ENDPOINT` (`laser.rs:294-302`). One secret `HELIUS_API_KEY` drives both the stream and the tier‑2 RPC URL (`laser.rs:331-333`). Boot does a non-fatal DNS+TLS reachability probe (`laser.rs:195-248`, 5 s budget at `:253`).

**Stream A — the venue firehose.** The single canonical `SubscribeRequest` builder is `build_stream_a_request` (`laser.rs:877-930`):

* **ONE `transactions` filter** named `pump_fun_txns` (`laser.rs:689`) with `vote: Some(false)`, `failed: Some(false)` and a merged `account_include` (`laser.rs:890-899`). A *second* dynamic transactions filter would `FiltersOverflow`-kill the whole stream, hence the merge (`laser.rs:851-861`).
* **`blocks_meta`** filter `blocks_meta_all` (`laser.rs:691`, `:907-913`) — always on unless `minimal_filters`.
* **`accounts`** filter `pyth_sol_usd` on exactly one account when the stream oracle is on (`laser.rs:915-926`).
* **No `accounts_data_slice`** on stream A: the slice is request-global and would truncate the Pyth account (`laser.rs:870-874`).

**Venue registry** — `STREAM_A_VENUES` (`laser.rs:739-755`), 15 programs, narrowable at runtime by name via `ST_STREAM_A_VENUES` (`laser.rs:780-810`; unknown/empty selection fails *safe* to ALL):

`pump_fun`, `pumpswap`, `raydium_launchpad` (letsbonk/Bonk), `meteora_dbc` (Believe/Bags/Jupiter Studio/Moonshot/daos.fun), `boop`, `sugar`, `send_launchpad`, `send_dex`, `trench` (tren.ch), `moonit`, `heaven`, `meteora_damm_v2`, `meteora_damm_v1`, `whirlpool` (Orca CLMM), `meteora_dlmm`. Plus one *account* (not a program): the Raydium **CPMM create-pool fee receiver** `DNXgeM9E…` (`laser.rs:687`, appended at `:837`) — subscribing the whole `CPMMoo8L…` program is explicitly rejected as a terabyte/day firehose (`laser.rs:666-671`). **Raydium V4 (`675kPX9M…`) is NOT subscribed** anywhere in this lane despite being named in `CLAUDE.md`'s gotchas; `BusEvent::RaydiumPool` is an unpopulated legacy channel (`docs/architecture/st-bus.md:44`).

**Commitment: `processed`** by default (`laser.rs:717`, `DEFAULT_PUMP_COMMITMENT`), parseable via `ST_PUMP_COMMITMENT` (`laser.rs:722-729`).

**Resume semantics.** Two distinct mechanisms:

1. **SDK-internal replay on reconnect.** `LaserstreamConfig::new` leaves `replay: true` (`~/.cargo/.../helius-laserstream-0.4.1/src/config.rs:98-100`). The SDK adds a hidden internal `slots` subscription, tracks the last slot, and on every reconnect sets `from_slot = tracked_slot - 31` at `processed` commitment (`client.rs:127-140`). Hard cap of 240 reconnect attempts (`client.rs:92-95`). **This is the "31-slot rewind" — confirmed.**
2. **PR-06b application-level resume** (`crates/st-indexer/src/resume.rs`). On boot, `from_slot = max(durable ClickHouse watermark, last slot seen on the socket)` (`resume.rs:214`), guarded by `ST_RESUME_WINDOW_GUARD_SLOTS` (default `200_000`, `resume.rs:93`). It is **ON by default**; `ST_RESUME_FROM_SLOT=0|false|off|no` is the kill switch (`resume.rs:74`, `:160`). Wired at `bin/st-indexerd.rs:10151-10229`. Because the resume band replays *already-committed* slots into the live insert lane, it arms a `BootBand` (`resume.rs:376-447`) that forces a per-row pre-existence probe in `persistence/clickhouse.rs` (ruling R12) — without it the **additive MVs would double-fold permanently** (`resume.rs:34-44`). The band closes on a live-edge frame (`LIVE_EDGE_LAG_MS = 3000`, `resume.rs:82`) or after `BOOT_BAND_MAX_OPEN_MS = 15 min` (`resume.rs:89`).

> ⚠ **Doc-vs-code #1.** `docs/architecture/st-indexerd.md:11748` (boot step 10) still states "*The MAIN subscription still never sets `from_slot`*". That is false since PR-06b; the same doc contradicts itself at `:6015-6142`.

**Reconnect/supervision** is application-owned on top of the SDK: `supervise_laserstream` (`laser.rs:2222+`) rebuilds the request through a closure every attempt, backs off 1 s → 30 s (`laser.rs:2170-2176`), and counts `st_indexer_stream_resubscribes_total`. **Provider failover** exists: `LASERSTREAM_FALLBACK_ENDPOINT` + `LASERSTREAM_FALLBACK_API_KEY` add a second Yellowstone provider (`laser.rs:552-597`); rotate after 3 consecutive sub-60 s runs (`laser.rs:434,451`), retry primary after 15 min (`laser.rs:443`).

**Compression: NONE, in practice.** `LaserstreamConfig::new` uses `ChannelOptions::default()`, which derives `Default` → `accept_compression: None` and `send_compression: None` (`config.rs:29-60`). The SDK only calls `accept_compressed`/`send_compressed` inside `if let Some(...)` (`client.rs:337-355`). So despite the doc comment claiming a `["gzip","zstd"]` default, **the wire is uncompressed protobuf**. That is directly material to the measured 385,655 MB/day ≈ 4.59 M credits/day (~29 % of the Helius bill) recorded at `laser.rs:761-767`.

**Oracle.** SOL/USD from Pyth. Two sources: the stream `pyth_sol_usd` account filter (`ST_ORACLE_SOURCE=stream`, the default per `CLAUDE.md`) decoding `PriceUpdateV2` (`oracle.rs:499`, account `7UVimffxr9ow1uXYxsr4LHAcV58mLzhmwaeKvJ1pjLiE` at `oracle.rs:97`), with a polling Hermes/RPC watchdog fallback (`oracle.rs:770-930`).

**Wallet tracking.** Same subscription (W4): tracked wallets are merged into stream A's `account_include` (`laser.rs:886-888`), seeded from Postgres and kept live from the `wallets:control` Redis channel (`bin/st-indexerd.rs:10865+`). `WALLET_SOURCE=laserstream` in prod (`k8s/frankfurt/apps/st-indexerd.yaml:193`), `off` on staging/tenants.

**Stream B — holders.** A *second* LaserStream connection subscribing per-mint SPL token accounts with a global `accounts_data_slice` 0..72 (`holder_stream.rs:1-10`), capped at `HOLDER_STREAM_MAX_MINTS` (default 800, `holder_stream.rs:48`).

---

## 2. In-process pipeline, channels and backpressure

The socket is deliberately decoupled from the parser after the 2026-08-27 incident (a serial inline handler pinned one worker at 85 %, lag sawtoothed to 188 s, and Helius killed the stream for "client could not keep up" — `laser.rs:992-1026`).

| Stage | Mechanism | Bound | Backpressure |
|---|---|---|---|
| socket recv | `run_stream_once` (`laser.rs:2052`) | — | awaits the queue; never drops |
| tee tap | `TeeBroadcast::tap` (`laser.rs:2107`) | `broadcast` 16 384 (`tee/mod.rs:50`) | **drop** (`Lagged`) |
| router | `RouterSink::deliver` (`laser.rs:1565`) | — | counts `st_indexer_ingest_queue_saturated_total` then `await`s (`laser.rs:1551-1561`) |
| lane queues | `mpsc` ×N, `ST_INGEST_QUEUE_CAP` default **4096**, clamp [64, 65536] (`laser.rs:1032-1043`) | 4 lanes default, max 8 (`laser.rs:1193-1207`) | **block the socket**, never drop |
| handler | `make_stream_a_handler` (`bin/st-indexerd.rs:1630`–`6950`) | 1 handler instance per lane | synchronous; only enqueues downstream |
| registry | `TokenRegistry` clone-mutate-swap (`registry/mod.rs:2366`) | `DashMap` + 3 `RwLock<BTreeMap>` indexes | none — in RAM |
| pulse fan-out | `broadcast::Sender<PulseEvent>` **16 384** (`fanout/broadcast.rs:34`) | | **drop** → `RecvError::Lagged` → bridge publishes a `resync` frame (`redis_bridge.rs:380-449`) |
| signals fan-out | `broadcast` **4096** (`registry/mod.rs:2833`) | | drop, isolated from pulse |
| room fan-out | `mpsc` 1024 in / `broadcast` 256 frames / `mpsc` 8192 egress (`terminal/rooms.rs:1156-1172`) | | drop |
| ClickHouse writer | `mpsc`, `channel_capacity` **100 000** (`persistence/clickhouse.rs:141`) | | live path `try_send` → **drop + count**; off-hot-path healers block ≤2 s (`clickhouse.rs:16-26`) |
| board publisher | samples registry every **100 ms** (`board_publisher.rs:76`) | 3 tables × 60 = 180 cards (`board_contract.rs:38-42`) | tick advances only after an *acked* publish |

**Routing (stage 2d).** `route_update` (`laser.rs:1392-1430`): `BlockMeta` → **broadcast to all lanes** (each lane needs the slot→time cache and the watermark); `Account` → `fnv1a(pubkey) % lanes`; `Transaction` → `fnv1a(single non-quote mint) % lanes` when `ST_INGEST_TX_ROUTING=on` (default) and lanes>1, otherwise pinned to lane 0. Multi-mint (aggregator) and no-mint txs always pin to lane 0 (`laser.rs:1332-1339`), preserving total order for anything the router can't key.

**Shutdown drain.** `ST_SHUTDOWN_DRAIN_MS` default 3000, clamp [0, 15000] (`laser.rs:1072-1136`). Skipped entirely on a leader step-down (`laser.rs:1851-1874`) — draining after step-down would put a second live publisher on `pulse:events`.

**Key metrics:** `st_indexer_ingest_queue_depth{,_lane}`, `st_indexer_ingest_queue_saturated_total`, `st_indexer_ingest_handler_busy_seconds_total`, `st_indexer_ingest_handler_updates_total`, `st_indexer_ingest_tx_route_total`, `st_indexer_stream_resubscribes_total`, `st_indexer_event_loop_lag_seconds`, `st_indexer_card_count`, `st_indexer_board_*` (full list rendered in `daemon_metrics.rs`).

---

## 3. Redis in the Solana lane — exhaustive

Redis is **cache + coordination + wire bus**. It is *not* the store of record for anything (that is ClickHouse for history, Postgres for money).

### Pub/sub channels published by st-indexerd

| Channel | Const | Content | Role |
|---|---|---|---|
| `pulse:events` | `redis_keys.rs:136` → `fanout/redis_bridge.rs:61` | `mint\|{json}` envelope per `PulseEvent`; batched ≤128 per pipeline round-trip (`MAX_BATCH`, `redis_bridge.rs:67`); routine trades downsampled ~85 % to `price_update` deltas by `TradeKeyframer` (keyframe every 10 s, `redis_bridge.rs:72`) | **wire bus (lossy)** |
| `board:pulse` | `board_contract.rs:34` | `board_tick` (net diff) / `board_snapshot` (full board at tick N), clocked `(epoch, tick)` | **wire bus (ordered, gap-detectable)** |
| `room:events` | `room_contract.rs:28` | per-token msgpack terminal-room frames | wire bus |
| `signals:trades` | `redis_keys.rs:138` | full `SignalsEvent` for bots; own connection + own broadcast so a slow bot can never drop FE frames | wire bus |
| `blockhash:updates` | `redis_keys.rs:87` | `TradingEvent::BlockhashUpdate`, conflated to ≤1/s | wire bus |
| `grpc:wallet:{addr}` | `st-bus/src/events.rs:227-228` | `WalletTransaction` + `WalletMeta` | wire bus |
| `grpc:botwallet:{pubkey}` | `events.rs:230` | `WalletSolBalance` | wire bus |
| `trenches:row_update*` | `redis_keys.rs:139` | **REMOVED**, no producer (`st-indexerd.md:7653`) | — |

**Every live publish is Lua-fenced**: `fanout/live_fence.rs:180-196` issues one `EVAL` that checks `GET indexer:leader == instance_id` and then `PUBLISH`es the batch, so a stepped-down zombie cannot emit. With no leader lock configured it degrades to a plain pipeline (`live_fence.rs:200-210`).

### Keys written

| Key | Type | Cadence / size | Role | If wiped |
|---|---|---|---|---|
| `registry:snapshot` | hash, field=mint, value=**gzip(level 1)** `TokenStateSnapshot` JSON (`snapshot.rs:73`, `:168-180`) | every **1 s**, *dirty cards only*; chunked `SNAPSHOT_CHUNK_FIELDS`=2000 with `SNAPSHOT_CHUNK_PACING_MS`=10 (`snapshot.rs:124,131`); full anti-entropy pass every `SNAPSHOT_REWRITE_EVERY_TICKS`=3600 ticks ≈ 1 h (`snapshot.rs:122`). Measured ~90-105 MB gzipped at ~341 k cards; staging hit **744 MB** at 579 k cards (`k8s/staging/data/redis.yaml:82-93`) | **state store / warm-boot cache** | Registry starts cold. Windows rebuild from ClickHouse; cards re-accrete from live trades. st-api's `wallet_scan` price path falls back to DexScreener (`st-api/src/wallet_scan.rs:39,594`) |
| `registry:ledger` | hash | every 20th tick (~20 s), dirty books; full pass every 3600 ticks (`snapshot.rs:92,98`) | state store (holder cohorts) | cohorts also persist in `pulse.cohorts` — rebuildable |
| `registry:meta` | hash | `last_snapshot_slot`, `last_snapshot_at` (`snapshot.rs:80-81`) | boot anchor | boot falls back to the CH watermark |
| `registry:closed_mints` | SET | `snapshot.rs:772,804` | state store | tombstones lost |
| `registry:cpmm_watch` | hash | `persistence/cpmm_watch.rs:51` | state store | re-learned |
| `indexer:leader` | string, `SET NX PX` | TTL **30 s**, refresh every **5 s** on a dedicated OS thread, 2 s per-op timeout, standby retry 3 s (`leader.rs:507-513`, `:569-575`, `:1167-1177`) | **leader lock** | both pods could briefly both win; the Lua fence + Postgres epoch are what make that non-destructive |
| `indexer:leader:epoch` | counter (`leader.rs:331`) | legacy Redis `INCR`; **superseded** by a Postgres SEQUENCE `indexer_leader_epoch` under `ST_LEADER_EPOCH_PG` (default ON, `leader.rs:44-64`) | fencing token | Redis reset would re-mint low epochs — exactly why the durable source exists |
| `pumpswap:pools` / `pumpswap:pools:rank` | hash, **no TTL** | rank-conditional Lua, ≤512 fields per 250 ms | **primary data source for st-engine's direct router** (validated on-chain before use) | routes degrade to Jupiter; publisher's 60 s `EXISTS` check re-publishes the whole book |
| `meteora:pools` / `meteora:pools:rank` | hash, no TTL | same | same | same |
| `chain:blockhash` | hash + 30 s PEXPIRE | fork-guarded head-ancestry walk, `ST_CHAINMETA_LAG_SLOTS` default 6 | primary data source (opt-in; `ST_CHAINMETA_CONSUME` off) | consumers fall through to RPC |
| `price:SOL_USD` | string `SET … PXAT` | every 2 s, absolute expiry = remaining quote freshness, ≤30 s (`oracle.rs:1661-1672`, `:1994-2012`) | cache | st-api reports "no price" |
| `wallet:created:{creator}` | ZSET, cap 500, `EXPIRE 30d` | off-hot-path consumer (`fanout/wallet_index.rs`) | index | Dev-Tokens tab empties |
| `backfill:trade_pending` | SET, `SADD`/`SPOP` | per walk page (`backfill.rs:601,648`) | **queue** | pending backfills lost |
| `heal:<HEAL_ID>:*` | string/SET/hash, **no TTL** | one-shot heal gating | state | heal re-runs |
| `wallets:control` | pub/sub (consumed) | add/remove tracked wallets | control plane | set stays at last seed |
| `kols:leaderboard:*` | string (read-only here) | st-api writes | cache | `kol_count` goes 0 |

**No Redis Streams and no `XADD` anywhere in st-indexer** — the `botcmd` streams belong to st-api/st-botd, not this lane.

**Persistence posture:** AOF **off** on both clusters; Frankfurt keeps a light RDB (`--save "900 1"`), staging none (`st-indexerd.md:7662-7665`). `noeviction` is deliberate (`:7710-7713`). The 2026-08-11 incident is the reference failure: Redis hit `maxmemory`, `HSET` was rejected (`denyoom`) while `HDEL` was not, and the evict drain deleted cards whose latest state had never been written — 465,945 cards lost. Fixed by a same-tick flush-health gate (`st-indexerd.md:7715-7815`).

> ⚠ **Doc-vs-code #2.** `st-indexerd.md:7654` says the leader "refreshes every **10s**" and that "fencing tokens are documented future work" and "split-brain during a blip is accepted". The code refreshes every **5 s** (`leader.rs:1170`), and both halves of fencing (durable Postgres epoch + Lua write fence) are implemented (`leader.rs:26-64`, `live_fence.rs`, `snapshot.rs:334`).
>
> ⚠ **Doc-vs-code #3.** `st-indexerd.md:7817-7825` describes boot hydrate as `HGETALL` and says HSCAN "is planned … deliberately NOT changed". The code pages with `HSCAN` (`snapshot.rs:9-13`, `:1015`, `SNAPSHOT_HSCAN_COUNT` default 1000 at `:180`).

---

## 4. ClickHouse write path

**Config:** HTTP :8123, database `pulse` (`clickhouse.rs:113-140`). Batch = **5000 rows** (`CH_WRITER_BATCH_SIZE`, clamp 100..100 000) or **1000 ms** (`CH_WRITER_MAX_BATCH_AGE_MS`, clamp 50..10 000) (`clickhouse.rs:481-505`), plus a 5 s `FORCE_FLUSH` tick (`clickhouse.rs:8957`).

**Tables (`migrations/clickhouse/`):** `pulse.trades`, `creates`, `graduations`, `transfers`, `wallet_transfers`, `wallet_links`, `holder_book`/`holder_book_meta`/`holder_snapshots`/`holder_state`, `cohorts`, `coverage`, `watermark`, `exports`, `shed_ranges`, `pools`, `mint_decimals`(+`_conflicts`), `mint_daily`, `mint_price_summary`, `trader_pnl_daily`, `trade_rollup_5m`, `candles_1s`, `candles_1m`, `candle_unsafe_mints`/`_days`, `dex_orders`/`dex_checked`, `fee_claims`, `trades_unpriced`, `venue_reconciler_price_events`, `token_card`, `slot_expected`, `slot_shortfall`(+`_judged`), `ingest_breaks`; plus the `wt.*` wallet-tracking database and the separate `pulse_evm.*` database.

**Engines:** 47 `ReplacingMergeTree`, 11 `AggregatingMergeTree`, 4 plain `MergeTree`. `pulse.trades` is RMT keyed `(slot, signature, event_index)` (`clickhouse.rs:28-35`).

**Materialized views off `pulse.trades`** (the "additive AMT" set): `candles_1s_mv`, `candles_1m_mv`, `trade_rollup_5m_mv`, `mint_daily_mv`, `mint_price_summary_mv`, `trader_pnl_daily_mv` — 6 on the Solana plane (`migrations/clickhouse/0009,0013,0015,0019,0022,0038`), plus `wt.user_wallet_position_mv` / `wt.user_daily_mv` = **8 additive MVs total**, which is where the "8" figure comes from. These fold **at insert** and never unfold — the reason the R12 resume filter exists.

**Idempotency, and the honest answer on dedupe.** There are **three** layers, none of which is in-RAM:

1. `pulse.trades` RMT key collapses duplicates *at merge*.
2. Every trades INSERT carries a content-derived `insert_deduplication_token` + `deduplicate_blocks_in_dependent_materialized_views=1` and a `non_replicated_deduplication_window` (`clickhouse.rs:36-44`), so an *identical retried batch* is a server-side no-op **including the MV fold**.
3. The R12 boot-band pre-existence probe, only while a resume band is open.

**`registry.handle_trade` has no signature dedupe** — confirmed by reading `registry/mod.rs:4463-4560` (dust guard, creator learn, cohort tagging, then apply; no seen-set). The code says so in as many words at `bin/st-indexerd.rs:8931-8932`: *"`registry.handle_trade` has no signature dedup, so a dual poller+stream run would double-count the card's V/TX/F even though ClickHouse dedups"*, and again at `:7609`. So: **the SDK's 31-slot rewind on every reconnect re-delivers up to 31 slots of trades; ClickHouse absorbs them (same content hash ⇒ batch-level dedup; same key ⇒ merge-level), but the in-RAM card's counters and volumes double-count them.** That is a real, unmitigated inflation on the display plane at every reconnect.

**On CH down:** the live path uses `try_send` and **drops with a warn + counter**; the registry stays authoritative and the `PersistFrontier` records the drop so `gap_heal` replays the range later (`clickhouse.rs:16-26`). Failed/timed-out batches get bounded exponential retry (3 × 1 s/4 s/16 s) before being declared lost (`clickhouse.rs:41-46`). The old-partition lane is separately bounded: `OLD_FLUSH_MIN_ROWS` 25 000, `OLD_FLUSH_MAX_ROWS` 150 000, `OLD_TOTAL_MAX_ROWS` 400 000, `OLD_FLUSH_MAX_INSERT_ROWS` 50 000 (`clickhouse.rs:610-716`).

**J1 slot audit / `ingest_breaks`** (`slot_ledger.rs`, migration `0043`): triple-entry per slot — `expected_txs` counted at the socket (`laser.rs:1591`), `expected_rows` at the handler's `try_send` (`note_live_trade_send`, `bin/st-indexerd.rs:270`), `committed_rows` at batch ack. A fourth number, *landed*, is read back from `pulse.trades` by the audit. Slots seal once BlockMeta advances `SEAL_LAG_SLOTS = 64` past them (`slot_ledger.rs:285`). Break kinds: `slot_missing_rows`, `slot_expected_short`, `forced_eviction`, `cap_refused` (`slot_ledger.rs:2529-2553`), `deploy_discard` (`deploy_audit.rs:117`), `candle_fold_parity` (`consistency_jobs.rs:96`), `recount_delta`, `phantom_finalized`, `coverage_spotcheck` (`recount.rs:170-174`).

**J7 finalized recount** (`recount.rs`): daily, picks one random past hour, replays it through a short-lived secondary subscription in count-only mode, diffs per slot. `N > M` ⇒ `recount_delta` break + targeted re-ingest; a row we hold that the finalized replay never delivered ⇒ `phantom_finalized`.

**Retention:** `pulse.trades` / `transfers` 30 days `TO VOLUME 'cold'` (Azure Blob) — **no DELETE TTL** (`0006`, `0021`); `candles_1s` 30 d DELETE (`0009:47`); `trade_rollup_5m` 30 d DELETE (`0013:50`); `trader_pnl_daily` 90 d DELETE (`0019:81`); `holder_book` 2 h (`0007:29`); `cohorts`/`coverage`/`watermark`/`wallet_links` **no TTL** (permanent).

---

## 5. Reorg / fork handling

Commitment is **`processed`** — head of chain, pre-consensus. The consequences are handled unevenly:

* **Registry: no un-apply.** There is no rollback path in `registry/mod.rs` (grep for fork/reorg/unapply returns only unrelated hits). A trade on an abandoned fork is applied to the card and stays. Self-correction comes indirectly from the raise-only counter rebuilds (`trade_backfill`) and the reconcilers.
* **ClickHouse: no retraction on the Solana plane.** `pulse.trades` has no `ver`/`is_deleted` columns. A forked-out row is a *unique wrong row*, and "a ReplacingMergeTree cannot dedup a unique WRONG row" (`recount.rs:38-42`). Nothing removes it today; J7 only *measures* the phantom rate, and the purge is explicitly deferred until that rate is materially nonzero (`recount.rs:44-47`).
* **The one place forks ARE handled** is `chain:blockhash`: a head-ancestry walk (head → parent → … via `(parent_slot, parent_blockhash)`) publishes only ancestors of the live head, at ≥6 slots of lag, and fails silent if the walk breaks (`st-indexerd.md:7650`).
* **Confirmed/finalized tracking** exists only as (a) the durable watermark in `pulse.watermark`, and (b) the J7 finalized replay. There is no per-row commitment column.
* **Reorg retraction is implemented on the EVM plane only** — `pulse_evm.trades` carries `ver UInt64` + `is_deleted UInt8` read through `argMax`, and the DDL test says plainly this "has no Solana precedent at all: a finalized slot does not un-happen, an EVM block does" (`clickhouse.rs:10683-10730`).

---

## 6. Tee / fan-out to other environments

Two *completely different* mechanisms share the word "fanout":

**(a) The gRPC tee, port 50052.** `crates/st-indexer/src/tee/`. Proto `st_tee.TeeStream` with one server-streaming RPC `Subscribe` and an NTP-style `ClockProbe` (`crates/st-indexer/proto/tee.proto`). A `TeeFrame` carries **the raw prost-encoded Yellowstone `SubscribeUpdate` as opaque bytes** plus `t0_unix_nanos`, `t_src_send_unix_nanos` and a monotonic per-source `seq` — the transport never parses the payload, so there is no proto-version coupling. It is the **full firehose**, not decoded events.

* Tap is non-blocking and droppable, taken *before* the production handler (`laser.rs:2105-2110`); it early-returns at `receiver_count()==0`, so with no sink attached there is not even a clone.
* Broadcast ring 16 384 (`ST_TEE_CAPACITY`, `tee/mod.rs:50-58`); per-consumer outbound channel 8192 (`tee/server.rs:27`); a full per-sink channel drops that frame for that sink only (`server.rs:146-152`), a lagging sink gets `Lagged` (`server.rs:155`).
* **Per-mint deterministic sampling**: `fnv1a(mint) % 10_000 < sample_bps`, requested by folding `;sample_bps=<n>` into `ST_TEE_CONSUMER_ID` (`bin/st-indexerd.rs:10069-10078`). A parent's rate is a hard ceiling on children (`tee/README.md:183-187`).
* **No replay on reconnect, ever** — the client attaches to the live tail; a sink misses every CREATE before it connected, and those tokens become nameless shells dependent on DAS (`tee/README.md:211-225`).
* **No TLS, no auth.** Plaintext `http://host:50052` (`tee/client.rs:71`); `consumer_id` is a label, not a credential. Security is purely network-scoping: prod's tee Service is ClusterIP-only (`k8s/frankfurt/apps/services.yaml:171-188`), staging's is an *internal* LoadBalancer (`k8s/staging/apps/services.yaml:164-210`), tenants' are ClusterIP with the comment "must never be fronted by a public LoadBalancer" (`k8s/testing/tenant/ft-extras.yaml:450-454`).
* **Chaining.** `ST_INGEST_SOURCE=tee` (consume) and `ST_TEE_ENABLE=true` (serve) are independent knobs; setting both makes a relay. Chain of record: **prod (Frankfurt, `ST_TEE_ENABLE=true`, `st-indexerd.yaml:185-207`) → staging (`ST_INGEST_SOURCE=dynamic`, `ST_TEE_ENDPOINT=http://st-indexerd-tee.trenchers:50052`, `ST_TEE_SAMPLE_BPS=10000`, and re-serves at `0.0.0.0:50052` — `k8s/staging/apps/st-indexerd.yaml:122,168-209`) → ft-* tenants**. Before 2026-09-04 the relay hop silently produced silence (`tee/README.md:174-179`).
* **Staging's source is ops-switchable at runtime:** `ST_INGEST_SOURCE=dynamic` resolves from the Postgres `runtime_config` row `(indexer, ingest_source)` at boot and a watcher reboots the pod when the ops dashboard flips it (`bin/st-indexerd.rs:9999-10050`).
* **ft tenants** (incl. ft-1) read `ST_INGEST_SOURCE` and `ST_TEE_ENDPOINT` from the `indexer-ingest` ConfigMap so the Testing Controller's choice survives redeploys (`k8s/testing/tenant/ft-extras.yaml:360-372`); the legacy testing indexer is hardcoded to `tee` against `http://st-indexerd.ft-probe.svc.cluster.local:50052` (`k8s/testing/data/legacy-indexer.yaml:128-137`). Tenants run a no-spend profile (`ST_PAID_RPC=off`, all backfills 0).

**(b) `pulse-fanout` — a Redis pub/sub fanout, not the tee.** `k8s/testing/feed/fanout.py`. A relay pushes the staging Redis feed **once** across the VNet peering into a hub Redis in the testing cluster; `pulse-fanout` `psubscribe('*')`s the hub and republishes to each `pt` tenant's Redis over the free in-cluster network (`fanout.py:1-51`). Per-destination bounded queue + own worker thread; **drop, never queue** (`fanout.py:124-128`). `pt` tenants run no indexer at all; `ft` tenants do and take the gRPC tee instead.

---

## 7. Serving path

**The indexer serves the FE directly.** `pulse.trenchers.ai` is an Azure public LoadBalancer straight to st-indexerd (`k8s/frankfurt/apps/services.yaml:126`), Cloudflare grey-clouded. Bind `0.0.0.0:8082` (`http_server.rs:110`), health plane on 8092. Routes (`http_server.rs:5061-5096`): `/pulse/{new,final_stretch,migrated}`, `/pulse/token/{mint}`, `/discover/*`, `/search`, `/terminal/{mint}/{candles,trades,marks,snapshot,holders,top-traders,dev-tokens,status,open}`, `/img/{mint}`, `/healthz`. Responses gzipped at the origin (`build_compression`, `http_server.rs:5283`).

**RAM vs ClickHouse:** `/pulse/*`, `/pulse/token/{mint}`, `/search` and `/terminal/{mint}/snapshot` are RAM (registry) reads. `/terminal/{mint}/open` serves the tape + holders first pages **only when RAM can fill them**, else `null` and the client pays the standalone route (`http_server.rs:29-35`). Candles, trades, marks, holders, top-traders go to ClickHouse, with a closed-candle RAM ring, a singleflight coalescer and a 2-permit global semaphore in front of the raw scan arm.

**Board delivery.** `BoardPublisher` (`board_publisher.rs`) owns the board: the first 60 cards of each of `new` / `final_stretch` / `migrated` from the *same* page functions `/pulse/*` serves. It samples every 100 ms, emits a **net current-state diff** (`add`/`remove`/`move`/`cells`) as `board_tick`, a full `board_snapshot` at tick 0, on the readiness flip and every 10 s, with the invariant `snapshot(N) == state(N)`. `epoch` = the fenced leadership term, `tick` contiguous per epoch, advancing **only after an acknowledged publish** (`board_publisher.rs:10-33`). A keepalive tick after 1 s of silence distinguishes a quiet market from a dead feed. Unconditional since 2026-09-05 — the `ST_BOARD_PUBLISH` flag is gone (`board_publisher.rs:36-43`). The card projection is narrowed to `BOARD_CARD_FIELDS` (`board_publisher.rs:116`), which cut a tick from 26.6 kB to 12.4 kB.

**st-ws-server** subscribes `board:pulse` into `st_ws::pulse_relay::PulseRelay` serving `/pulse` + `/pulse/ready` (`st-ws-server/src/main.rs:344-366`), and separately relays `pulse:events` (verbatim, no parse/re-serialize), `room:events`, `price:updates`, `fee:updates`, `blockhash:updates`, `tip:updates`, `ops_view:control`, and per-user bot channels (`main.rs:282-344`). **It also relays other chains**: `WS_CHAINS` defaults to `robinhood` (`redis_bridge.rs:673-684`), so `robinhood:pulse:events` is subscribed out of the box.

**st-api reads nothing from the indexer over HTTP.** There is no `ST_INDEXER_URL`/`PULSE_URL` anywhere in `crates/st-api`. It reads `registry:snapshot` directly via `HMGET` for the five price/identity fields it needs (`wallet_scan.rs:39`, `:482-531`), `price:SOL_USD` for SOL/USD, and ClickHouse directly for trades/portfolio/KOL surfaces (`clickhouse_trades.rs`, `routes/trades.rs`, `routes/portfolio.rs`).

**`crates/st-cache` is dead code** — declared in the workspace (`Cargo.toml:24,246`) but no crate depends on it and no `st_cache::` reference exists.

> ⚠ **Doc-vs-code #4.** `docs/architecture/realtime-delivery.md:38-52` (last updated 2026-08-28) presents `pulse:events → per-session buffer` as *the* board delivery path and never mentions `board:pulse` / BoardPublisher, which became the only board path on 2026-09-05.
>
> ⚠ **Doc-vs-code #5.** `docs/architecture/terminal.md:33` states the invariant "*Read-only over `pulse.trades`; no materialized views*". `pulse.candles_1s_mv` / `candles_1m_mv` exist and the read path routes through them under `TERMINAL_CANDLE_MV` with floors and a trust cutoff (`terminal/candles.rs:519-591`).

---

## 8. Singleton assumptions

st-indexerd is **1 replica, `strategy: Recreate`, no HPA, no PDB** (`k8s/frankfurt/apps/st-indexerd.yaml:1-16`), `terminationGracePeriodSeconds: 60`, pinned to the dedicated tainted `dataarm8` pool alongside redis-0. Three things make it a singleton:

1. **The single-subscriber invariant** — "Two subscriptions on one provider token throttle each other into `lagged` drops" (`st-indexerd.md:1652-1654`).
2. **The in-RAM registry** is the authority for the board, search and `/pulse/*`; two replicas would be two divergent boards.
3. **`(epoch, seq)` / `(epoch, tick)`** are per-process; `epoch` exists precisely to tell a consumer "different process, don't compare seqs" (`fanout/broadcast.rs:49-58`).

What two replicas would need is written down and gated: **2.4 warm standby** (`k8s/frankfurt/scale-readiness/2.4-indexer-standby.yaml`) — replicas 2, required pod anti-affinity, **both** ingesting off the tee, only the epoch holder's writers enabled, `Recreate`→`RollingUpdate` safe *only* because the Lua fence makes a brief 2-writer overlap non-destructive. Hard prerequisites: P1-1 (health plane binds before leadership — **shipped**, `bin/st-indexerd.rs:7156` precedes `run_until_leader` at `:7195`), P1-3 (HSCAN warm loop — **shipped**), P1-6/2.2 (durable epoch + write gating — **shipped**). Triggers: business need for <30 s failover, `st_indexer_leader_transitions_total` ≤1/week, and a full quarter of zero fence rejections. Claimed budgets: ≤10 s graceful, ≤40 s crash.

**Deploy blackout.** `Recreate` means the old pod is fully gone before the new one starts. The boot path that follows is: leader acquire → hydrate → `ensure_clickhouse_schema` → 24 h window backfill → restart gap replay → then the snapshot task, HTTP server, bridges and finally the subscription (`st-indexerd.md:11711-11800`; code order `bin/st-indexerd.rs:7195 → 7329 → 7353 → 7417 → 7461 → 7558 → 7967 → 8078 → 10265`). The measured components on record are 7.8 s hydrate + ~29.4 s window backfill ≈ 37 s of `connection refused` (`docs/incidents/2026-07-07-…-rootcause.md:208`); adding pod teardown/scheduling/image start is what produces the 60-90 s figure. The ingest hole itself is now covered by the PR-06b `from_slot` resume plus `gap_heal`; what is *not* covered is the serving hole — `pulse.trenchers.ai` is simply down for the window, since nothing else serves those routes.

---

## 9. Hard-coded single-chain assumptions

`st-common` depends on `solana-sdk` (`crates/st-common/Cargo.toml:13`). `TokenState` (`registry/mod.rs:1558+`) is pervasively Solana: `mint: String` (base58), `creator: String`, `slot: u64` as height, `last_signature`, `price_sol`, `liquidity_sol`, `sol_volume_lamports`, `volume_*_sol`, `bonding_curve_pct`, `virtual_sol_reserves`/`real_sol_reserves`, `source: &'static str` from a Solana venue enum. Lamports are the unit of size throughout the dust filter, pool-book ranking and the wallet bus.

There **is** a real abstraction, and it is narrow and deliberate: `crates/st-common/src/redis_keys.rs:105-190`.

* `channel_for(chain, base)` returns `base` **unchanged for Solana** and `"<chain>:<base>"` otherwise, so the live Solana wire is byte-identical and no cutover skew is possible.
* Helpers: `pulse_events`, `room_events`, `signals_trades`, `board_pulse`, `trenches_row_update`, `wallet_created_zset`.
* The reasoning is recorded in the module: namespacing goes on the **channel**, not the envelope, because the pulse envelope is `mint|{json}` split on the first `|`, so widening it to `chain:mint|{json}` would make every un-redeployed consumer read `chain:mint` as the mint. A separate channel gives an old consumer *silence, not corruption*.
* The empty-mint global-resync sentinel problem falls out for free: a resync on `hood:pulse:events` cannot force Solana clients to rehydrate.

The EVM lane (`crates/st-indexerd-evm`) is the proof that this is the plug point. It publishes to `st_common::redis_keys::pulse_events(chain)` with the same `mint|{json}` envelope, `kind`-tagged frames and per-process `(seq, epoch)` (`publisher.rs:14-26`, `:234`, `:271`) — "that is what lets one ws-server relay both chains with one subscriber shape and one FE decoder". The **body** differs: there is no single quote asset (32 measured on Pons), so the frame names the asset instead of saying `sol_amount`. Storage is a separate database `pulse_evm.*` (migrations 0051-0068) with `chain LowCardinality(String)` in the sort key, `UInt128` raw amounts, explicit `quote_token`/`quote_decimals_known`/`quote_usd_source`, and reorg retraction via `ver` + `is_deleted`. New Solana-side tables also carry `chain LowCardinality(String) DEFAULT 'solana'` so a second chain can be served by a Merge-engine view rather than a rename (`0043_slot_ledger.sql:43-48`).

**So: a second chain plugs in at the Redis channel layer (already built and in use) and at a parallel CH database (already built). What is NOT abstracted is `TokenState` itself, the board projection, the terminal payloads, and every `*_sol` field name.** A second chain feeding the *same* board columns would need either a chain-tagged `TokenState` or a per-chain registry with a merged board — neither exists.

---

## 10. Historical data

* **Boot:** window rings re-primed from the last 24 h of `pulse.trades` (`backfill_windows_until`, gated on `registry.knows_mint`), then the snapshot→crash gap replayed from `stream_trades_after` (streamed off the row cursor, memory-guarded).
* **Global gap heal** (`gap_heal.rs`): `gap = chain tip − pulse.watermark`. ≤1500 slots (~10 min) ⇒ one-shot secondary Yellowstone subscription with `from_slot` at `processed`; anything larger ⇒ a paced, budgeted, **resumable** `getBlocks`/`getBlock` walk using the same extractors as the live handler. Healed trades go to **ClickHouse only** — never through `handle_trade`, which would double-count live counters.
* **Other backfills:** `chain_catchup` (per-mint gSFA over the visible window), `trade_backfill` (per-mint, raise-only counter rebuild, coverage as a durability claim), `seven_day_backfill` / to-genesis walker, `cohort_backfill`, `token_card_backfill`, `mint_daily_backfill`, `trader_pnl_backfill`, `history_heal` (one-shot, Redis-gated). All disabled on tenants.
* **Cold tier:** 6-hourly worker ships >25-day-old daily partitions of `trades`/`transfers` to S3/Blob as verified Parquet, ledgered in `pulse.exports`, before the 30 d TTL moves them.
* **Rebuildable from ClickHouse:** window vitals, card counters (raise-only), cohorts, coverage, holder books, candles. **Only in RAM/Redis:** the live sorted board indexes, `(epoch, seq)`/`(epoch, tick)` continuity, the CPMM watch set, the keyframer state, and tier-2 enrichment that is snapshotted but not otherwise durable. **Only in Redis:** the pool address books (re-learned from traffic) and `wallet:created:*`.

---

## 11. The real Solana data path

```mermaid
flowchart TB
  subgraph CHAIN["Solana mainnet"]
    SOL[("15 venue programs<br/>+ CPMM fee receiver<br/>+ Pyth SOL/USD acct")]
  end

  SOL -->|Yellowstone gRPC<br/>commitment=processed<br/>UNCOMPRESSED| HEL["Helius LaserStream<br/>region fra<br/>SDK replay: from_slot = tracked-31"]
  HEL -->|fallback: 3 fails / 15min retry| ALT["LASERSTREAM_FALLBACK_*<br/>(Alchemy Yellowstone)"]

  subgraph IDX["st-indexerd — SINGLETON (replicas:1, Recreate, leader lock)"]
    RECV["recv loop<br/>run_stream_once"]
    TAP["TeeBroadcast::tap<br/>broadcast 16384 · DROP"]
    RTR["RouterSink<br/>BlockMeta→broadcast · Account→hash(pubkey)<br/>Tx→hash(mint) · multi/no-mint→lane0"]
    Q["4 bounded mpsc lanes<br/>ST_INGEST_QUEUE_CAP=4096<br/>FULL ⇒ await (backpressure)"]
    H["make_stream_a_handler × lane<br/>venue parsers · dust filter"]
    REG["TokenRegistry (RAM)<br/>DashMap + 3 sorted indexes<br/>cap 600k cards · NO trade dedupe"]
    PB["broadcast<PulseEvent> 16384"]
    SB["broadcast<SignalsEvent> 4096"]
    BP["BoardPublisher<br/>100ms window · 3×60 cards<br/>(epoch, tick), ack-gated"]
    HTTP["axum :8082<br/>/pulse/* /terminal/* /search"]
    CHW["CH writer<br/>mpsc 100k · try_send=DROP<br/>batch 5000 / 1000ms"]
    SNAP["snapshot task 1s<br/>dirty-only, gzip, Lua-fenced"]
    LDG["slot_ledger<br/>seal lag 64 slots"]
  end

  RECV --> TAP
  RECV --> RTR --> Q --> H --> REG
  REG --> PB & SB
  REG --> BP
  REG --> HTTP
  H --> CHW
  H --> LDG
  REG --> SNAP

  subgraph REDIS["Redis (AOF off, noeviction) — cache + coordination + bus"]
    RPULSE(["pulse:events<br/>mint|json, batch 128"])
    RBOARD(["board:pulse"])
    RROOM(["room:events"])
    RSIG(["signals:trades"])
    RSNAP[["registry:snapshot / :ledger / :meta"]]
    RLOCK[["indexer:leader  SET NX PX 30s"]]
    RPOOL[["pumpswap:pools / meteora:pools"]]
    RPRICE[["price:SOL_USD  SET PXAT"]]
    RBH[["chain:blockhash + blockhash:updates"]]
    RWAL(["grpc:wallet:* / grpc:botwallet:*"])
  end

  PB -->|redis_bridge · Lua fence| RPULSE
  SB --> RSIG
  BP --> RBOARD
  REG --> RROOM
  SNAP --> RSNAP
  CHW --> LDG
  H --> RPOOL & RBH & RWAL
  IDX --- RLOCK
  IDX --> RPRICE

  subgraph CH["ClickHouse — pulse.*"]
    T[("pulse.trades RMT<br/>(slot,signature,event_index)<br/>30d → cold Blob")]
    MV["8 additive MVs<br/>candles_1s/1m · trade_rollup_5m<br/>mint_daily · mint_price_summary<br/>trader_pnl_daily · wt.*"]
    BRK[("slot_expected / ingest_breaks<br/>J1 · J2 · J7")]
  end
  CHW --> T --> MV
  LDG --> BRK

  subgraph CONS["Consumers"]
    WS["st-ws-server<br/>relays board:pulse → /pulse<br/>+ pulse/room/scalar planes"]
    API["st-api<br/>HMGET registry:snapshot<br/>+ direct ClickHouse"]
    ENG["st-engine direct router<br/>HGET pool books"]
    BOT["st-botd / st-sniper"]
    FE(["trenchers_fe"])
  end

  RBOARD & RPULSE & RROOM & RBH --> WS --> FE
  RSNAP & RPRICE --> API --> FE
  T --> API
  HTTP -->|pulse.trenchers.ai · Azure LB + CF| FE
  RPOOL --> ENG
  RSIG & RWAL --> BOT

  subgraph TEE["gRPC tee :50052 — raw SubscribeUpdate bytes, plaintext, no auth"]
    T1["staging st-indexerd<br/>ST_INGEST_SOURCE=dynamic<br/>SAMPLE_BPS=10000 · re-serves"]
    T2["ft-* tenants<br/>ConfigMap indexer-ingest"]
    HUB["feed/redis hub → pulse-fanout<br/>psubscribe * → pt tenants"]
  end
  TAP --> T1 --> T2
  T1 -.->|Redis relay, 1× peering| HUB
```

---

## Doc-vs-code discrepancies, collected

| # | Doc | Claim | Code |
|---|---|---|---|
| 1 | `st-indexerd.md:11748` | main subscription never sets `from_slot` | PR-06b resume does (`resume.rs`, `bin/st-indexerd.rs:10151-10229`); same doc contradicts at `:6015` |
| 2 | `st-indexerd.md:7654` | leader refresh **10 s**; fencing is "future work"; split-brain accepted | refresh **5 s** (`leader.rs:1170`); Lua fence + durable PG epoch shipped (`leader.rs:26-64`, `live_fence.rs`) |
| 3 | `st-indexerd.md:7817-7825` | boot hydrate is `HGETALL`, HSCAN "planned" | HSCAN paging shipped (`snapshot.rs:9-13`, `:1015`) |
| 4 | `realtime-delivery.md:38-52` | board reaches the browser via `pulse:events` per-session fan-out | `board:pulse` is the only board path since 2026-09-05 (`board_publisher.rs:36-43`); doc never mentions it |
| 5 | `terminal.md:33` | "no materialized views" | `candles_1s_mv`/`candles_1m_mv` + `TERMINAL_CANDLE_MV` read routing (`terminal/candles.rs:519-591`) |
| 6 | `tee/README.md:119` | tee source region default `ewr` | default is `fra` since 2026-09-02 (`laser.rs:40`) |
| 7 | SDK `config.rs:59` | accept-compression defaults to `["gzip","zstd"]` | `ChannelOptions` derives `Default` ⇒ `None` ⇒ **no compression negotiated**; the repo never overrides it |
| 8 | `st-indexerd.md:7645-7661` §5 Redis table | omits `board:pulse`, `room:events`, `price:SOL_USD`, `meteora:pools`, `registry:closed_mints`, `registry:cpmm_watch` | all present in code (`board_contract.rs:34`, `room_contract.rs:28`, `oracle.rs:1661`, `redis_keys.rs:47`, `snapshot.rs:772`, `cpmm_watch.rs:51`) |

**Two substantive findings that are not documentation drift:**

1. **Reconnect double-counting on the display plane.** The SDK rewinds 31 slots on every reconnect at `processed`; `handle_trade` has no signature dedupe (`registry/mod.rs:4463`, admitted at `bin/st-indexerd.rs:8931`). ClickHouse absorbs the duplicates; the in-RAM card's volume/tx counters do not. With `st_indexer_stream_resubscribes_total` as the driver, this is a persistent low-grade inflation of board volumes that only the raise-only rebuild path eventually corrects.
2. **Processed-commitment phantoms are measured but never removed.** `pulse.trades` has no `ver`/`is_deleted`; a forked-out row is a unique wrong row that RMT cannot collapse (`recount.rs:38-47`). The EVM plane got retraction from day one because "an EVM block does un-happen"; the Solana plane never will retroactively without a schema rebuild.
