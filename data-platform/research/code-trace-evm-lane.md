# Code trace: the EVM / Robinhood Chain lane (`st-indexerd-evm`)

*Traced 2026-09-12 against `origin/robinhood` @ `6661c87d5` (worktree `st-wt-arch`). Produced as input for `../current-state-analysis.md`, `../data-flow.md` and `../ingestion-architecture.md`. File:line citations are against that SHA.*

---

# EVM / Robinhood Chain lane (`st-indexerd-evm`) — architecture trace

Worktree `/home/anand/TrenchersAI/st-wt-arch`, branch `robinhood` @ `6661c87d5`. Crate is ~26.6k lines of Rust across 34 files, three binaries (`evm-probe`, `evm-api`, `evm-indexer`) declared at `crates/st-indexerd-evm/Cargo.toml:44-56`. Exactly one workspace dependency, `st-common`, for `redis_keys` + the shared image pipeline (`Cargo.toml:38`).

---

## 1. Data origin

**Provider.** Alchemy, named only through env vars — no provider string is hard-coded in the crate. `ST_EVM_WSS_URL` and `ST_EVM_HTTP_URL`, both with **no default**, so the lane resolves to `Disabled::MissingEndpoint` and the daemon exits 2 without them (`crates/st-indexerd-evm/src/config.rs:142-146`, `src/bin/evm_indexer.rs:180-186`). The Alchemy key rides inside the URL (`k8s/testing/evm/secrets.example.yaml:29-30`).

**JSON-RPC methods actually called** — the complete set:

| Method | Site |
|---|---|
| `eth_blockNumber` | `src/http_rpc.rs:111` |
| `eth_getLogs` | `src/http_rpc.rs:135` |
| `eth_call` (commitment `"latest"`) | `src/http_rpc.rs:265-266` |
| `eth_getBlockByNumber` | `src/http_rpc.rs:437` |
| `eth_subscribe("logs", {topics:[[...]]})` | `src/transport.rs:110-111` |
| `eth_subscribe("newHeads")` | `src/transport.rs:129-130` |

No `debug_traceBlock`, no `trace_block`, no mempool methods. The doc explains why insiders are token-space rather than funding-graph (`docs/architecture/st-indexerd-evm.md:1537-1545`).

**Venues decoded.** One: **Pons**, a pump.fun-shaped bonding-curve launchpad. Constants at `src/venues/pons.rs:33-53`:

- LaunchFactory `0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e` (source-verified on Blockscout)
- GraduationExecutor `0xc7819b64a1daecd7ec19856d026cb14efbd89046`
- `PONS_MEME_HOOK` `0xe5e702641ea86f4ae6cc3cdaed2b886f976be044` — **declared and never used** (see §10)
- topic0s: `TokenLaunched`, `PoolGraduated`, `LaunchSwept`, `CurveBuy`, `CurveSell`

The subscription/walk filter is exactly four topic0s with **no address filter** (`src/indexer.rs:165-170`), because every trade fires on a per-token curve contract; the curve address is read back off the log and resolved through a registry built from the source-verified factory. There is no `venue` enum — `venue` is a `LowCardinality(String)` column with `CONSTRAINT venue_stamped CHECK venue != ''` (`migrations/clickhouse/0051_pulse_evm_init.sql:212,255`).

A **second** `eth_getLogs` per range fetches ERC-20 `Transfer`, address-filtered to the tracked token set and chunked (`src/indexer.rs:940-946`, `holder_ledger::TOPIC_TRANSFER`). A **third** reads Uniswap V3 `Swap` (`src/onchain_quotes.rs:75`) for USD rates.

**Ranges / chunking / limits.** `ST_EVM_GETLOGS_MAX_RANGE` default **500** blocks (`src/config.rs:184`); `ST_EVM_SAFE_DEPTH` default **8** (`src/config.rs:182`); `ST_EVM_BACKFILL_SPAN` (0 = same as live walk) at `src/bin/evm_indexer.rs:214`; holder address chunk `ST_EVM_HOLDER_ADDR_CHUNK` = 100, tracked tokens `ST_EVM_HOLDER_MAX_TOKENS` = 500, top-N = 100 (`src/config.rs:189-199`). Block-header resolution runs 8 in flight (`src/block_time.rs:51`). Metadata resolution batch = 64 curves (`src/indexer.rs:296`).

**Retry/backoff.** One policy at the transport: `TRANSPORT_RETRY` = 3 retries, 150 ms base doubling, ≤100 ms jitter (`src/retry.rs:39-43`), applied inside `HttpRpc::call` so *every* method inherits it (`src/http_rpc.rs:63-69`). Transient = HTTP/malformed/`RateLimited`; every other JSON-RPC error object is an answer and returns immediately, which is what lets `RangeTooLarge` reach the bisection (`src/http_rpc.rs:34-40`, `src/rpc.rs:187-226`). `split_range` bisects and returns `None` on a single block so the walk escalates rather than loops (`src/rpc.rs:235`); `looks_truncated` treats a result at a known cap as suspicious (`src/rpc.rs:250`). Coinbase has its own `COINBASE_RETRY` (`src/quote_usd.rs:446`).

---

## 2. Ingestion loop

It is a **daemon**, not a probe loop. `scripts/evm-probe-loop.sh` is gone (deleted in `bacb1c8e6`); `evm-probe` survives only as a read-only diagnostic shipped inside the `evm-indexer` image (`docker/Dockerfile:177-180`).

**Walk-as-truth.** The main loop is `src/bin/evm_indexer.rs:563-926`. Per tick: drain the socket channel → `eth_blockNumber` → `next_scan_span(watermark, head, safe_depth, max_span, cold_floor)` (`src/indexer.rs:328-349`) → `scan(from,to)` → resolve metadata/curve prices/media → transfer walk → holder write → `commit_scan(to)`. **Only a walk may advance the watermark**: `FlushToken` carries `scanned_to` alongside `highest_block`, and `commit_watermark` bounds on `scanned_to.or(highest_block)` (`src/writer.rs:493-503, 680-682, 1088-1096`). Socket rows go through `commit_live` / `commit_live_fast`, which never call `commit_watermark` (`src/indexer.rs:2235-2248, 1957`).

**Heal ranges are dead in the daemon.** `commit_watermark` is called exactly once in the indexer, with `heal = None` (`src/indexer.rs:2204`). The only caller that ever passes a heal range is the legacy `evm-probe` (`src/bin/evm_probe.rs:852`). `watermark.heal_from/heal_to` columns still exist (`migrations/clickhouse/0051_pulse_evm_init.sql:297-298`) and are *read* by `/status`, but nothing in `evm-indexer` writes them. There is no heal walk — by design, since a gap is not expressible (`docs/architecture/st-indexerd-evm.md:1063-1067`).

**Cursors.** Both live in **ClickHouse**, table `pulse_evm.watermark`, `ReplacingMergeTree(updated_at) ORDER BY chain` (`0051:306-308`): `last_block` (forward) and `backfill_floor` (backward, added by `0053:64`). No Redis, no file. Because an insert replaces the whole row, every write goes through one read-modify-write path (`src/writer.rs:1038-1073, 1120-1135`).

**Restart.** `read_cursors` before anything (exit 3 naming migration 0053 if it fails — `src/bin/evm_indexer.rs:241-254`); `read_max_ver` (exit 3); seed the insert-once set above the watermark (**exit 4** on failure — `:311-319`); load quote assets, stored media, image-mirror markers, then `seed_launches_from_storage` (default `ST_EVM_SEED_TOKENS` = 5,000, `:100`, retried with 5 s→300 s backoff, `:953-978`). Cold start with no watermark begins at `head - ST_EVM_COLD_LOOKBACK` (20,000 ≈ 34 min, `:82`).

**Writer epoch.** `ver = (writer_epoch << 40) | seq`, 24-bit epoch / 40-bit seq (`src/ver.rs:32-62`). `ST_EVM_WRITER_EPOCH` **is not read by `evm-indexer`** — the only reader is `evm-probe` (`src/bin/evm_probe.rs:485`). The daemon computes it as `ver::next_writer_epoch(minutes_since_2026_01_01, highest_durable_ver)` (`src/bin/evm_indexer.rs:160-164, 275`), i.e. strictly greater than any stored `ver` for the chain, floored at wall clock. The manifest documents that it must not be set by hand (`k8s/testing/evm/evm-lane.yaml:226-236`). Token-dimension versions come from one `VerSequencer` owned by the `Indexer`, not re-minted per commit.

---

## 3. Reorg handling

**Detection: partial. Repair: none.**

- `safe_depth` (default 8) keeps the walk away from the head (`src/indexer.rs:335-339`).
- Commitment is **`latest`** everywhere: `eth_call` sends `"latest"` (`src/http_rpc.rs:266`); `eth_getLogs` uses numeric ranges; nothing requests `safe` or `finalized`.
- `removed` logs are **ignored on ingest**: `observe` returns early (`src/indexer.rs:738-742`), and the transfer walk skips them (`src/indexer.rs:950`, `src/indexer/catch_up.rs:229,294`).
- Block-hash / parent checks: `JsonLog.block_hash` is parsed and carried "so reorg detection can compare hashes per block" (`src/rpc.rs:78-82`) — **nothing compares them**. `transport.rs:190` uses `parentHash` only to *classify* a frame as a header rather than a log.
- On socket reconnect, cached block timestamps within `safe_depth` of the head are dropped and re-learned (`src/bin/evm_indexer.rs:588-603`, `src/block_time.rs:103`).

**Confirmed: no retraction of written orphan rows.** `row::build_tombstone` exists and is correct (`src/row.rs:185-198`) but has **zero non-test callers** — `grep -rn build_tombstone` across the repo returns only `row.rs:185` and three call sites inside `#[cfg(test)]` (`row.rs:442,469,486`). Holder rows *are* tombstoned (`src/indexer.rs:1049`), trades never are. So a trade written from a block that is later orphaned stays visible for ever; the read path's careful `FINAL` + `is_deleted` machinery (`src/read.rs:118-142`) protects against a tombstone that nothing produces. Also: `candles_1s_mv` folds at insert time and cannot un-fold a retraction (`0059:18-25`).

---

## 4. Dedup / idempotency

Three layers, all in-process or engine-level:

1. **`Pending` is keyed by `(block_number, log_index)`** so the same log observed by socket and walk builds one row (`src/indexer.rs:427-435`).
2. **Insert-once set** — `EvmWriter.inserted: BTreeSet<(u64,u32)>` (`src/writer.rs:525`). `stage()` refuses a key already inserted *or* already pending, counts it as `deduped_at_stage`, and returns `false` (`src/writer.rs:587-609`). Keys are recorded only **after** the insert lands (`:700-704`), forgotten below the durable watermark (`:628-633`), and seeded from storage above the watermark at boot (`:642-662`). This exists because the candle MVs fold every insert block; measured 19,652 surviving duplicate keys in 1.75M rows on ft-1 before it (`0058:37-52`).
3. **Engine** — `ENGINE = ReplacingMergeTree(ver)` with `ORDER BY (chain, token, block_number, tx_hash, log_index)` (`0051:272-278`). That five-column key **is** trade identity. Plus `non_replicated_deduplication_window = 1000` (`0051:280`).

There is **no `async_insert` and no `insert_deduplication_token`** anywhere in the EVM lane (repo-wide grep returns zero hits for `async_insert`/`deduplicate_by`).

**The "deduped" CTE** (`src/read.rs:118-142`) is no longer a `GROUP BY … argMax` — it was converted to `FINAL`:

```sql
WITH deduped AS (
    SELECT chain, token, block_number, tx_hash, log_index, side, trader, pool,
           quote_amount_raw, token_amount_raw, fee_raw, fee_known, quote_token,
           quote_decimals, quote_decimals_known, token_decimals, decimals_known,
           block_time, venue
    FROM trades FINAL
    WHERE chain = ? AND is_deleted = 0
)
```

`FINAL` works precisely because the sorting key equals the dedup key. Measured: 1.51 GiB / 5 s → 307 MiB / 0.38 s (`src/read.rs:95-101`). `deduped_cte_windowed(days)` splices `AND trades.block_time >= now() - INTERVAL {days} DAY` — **qualified** `trades.block_time`, because unqualified it binds to the SELECT alias and throws `ILLEGAL_AGGREGATION` (`src/read.rs:147-159`).

---

## 5. Redis in the EVM lane

**`evm-api`: Redis is not used at all.** `grep -rn redis crates/st-indexerd-evm/src` hits only `src/publisher.rs`, `src/indexer.rs:547`, and `src/bin/evm_indexer.rs` — never `bin/evm_api.rs`, `http_server.rs`, `read.rs`, or `coalesce.rs`.

**`evm-indexer`: Redis is used for pub/sub only** — no cache, no lock, no leader lease. `Publisher::start` opens a `redis::aio::ConnectionManager` lazily and publishes `mint|{json}` envelopes on `st_common::redis_keys::pulse_events(chain)` = `robinhood:pulse:events` (`src/publisher.rs:231-244, 497-499`). Frame kinds: `new`, `metadata_update`, `terminal_trade`, `resync`. Bounded channel + `try_send`, never an await on the ingest path; 128 frames per pipelined round trip; 0.5 s→30 s reconnect backoff; dropped frames counted and repaid with one `resync` once Redis acknowledges (`src/publisher.rs:64, 400-480`). URL comes from `ST_EVM_REDIS_URL` else `REDIS_URL`, never printed; `ST_EVM_PUBLISH=0` opts out (`src/bin/evm_indexer.rs:326-349`). With no URL the lane runs unpublished and the board polls.

---

## 6. ClickHouse write path

Database `pulse_evm`, its **own ClickHouse StatefulSet** (`k8s/testing/evm/evm-lane.yaml:120-187`), never the tenant's Solana server.

| Table | Engine | ORDER BY | PARTITION BY | TTL |
|---|---|---|---|---|
| `trades` (0051:272-280) | `ReplacingMergeTree(ver)` | `(chain, token, block_number, tx_hash, log_index)` | `toYYYYMMDD(block_time)` | **none** |
| `watermark` (0051:306-308) | `ReplacingMergeTree(updated_at)` | `chain` | `tuple()` | none |
| `tokens` (0052:126-133) | `ReplacingMergeTree(ver)` | `(chain, token)` | `tuple()` | none |
| `holders` (0055:84-91) | `ReplacingMergeTree(ver)` | `(chain, token, holder)` | `tuple()` | none |
| `token_holders` (0056:127-131) | `ReplacingMergeTree(ver)` | `(chain, token)` | `tuple()` | none |
| `candles_1s` (0058:87-91) | `AggregatingMergeTree` | `(chain, token, ts)` | `toYYYYMMDD(ts)` | `ts + 30 DAY DELETE` |
| `candles_1m` (0060:28-32) | `AggregatingMergeTree` | `(chain, token, ts)` | `toYYYYMMDD(ts)` | `ts + 30 DAY DELETE` |
| `trader_daily` (0062:63-67) | `AggregatingMergeTree` | `(chain, token, trader, day)` | `toYYYYMM(day)` | `day + 90 DAY DELETE` |
| `derived_populated` (0064:63-64) | `ReplacingMergeTree(ver)` | `(chain, target)` | none | none |
| `image_mirror` (0066:67-71) | `ReplacingMergeTree(ver)` | `(chain, token)` | `tuple()` | none |
| `quote_assets` (0067:45-46) | `ReplacingMergeTree(ver)` | `(chain, address)` | none | none |

`trades` carries four CHECK constraints — `venue_stamped`, `chain_stamped`, `ver_stamped CHECK ver != 0`, `quote_token_stamped` (`0051:255-270`) — plus two skip indexes (`idx_block` minmax, `idx_trader` bloom_filter(0.01), `0051:246-250`).

**Three MVs**, all applied only on the explicit `EVM_MV_PASS=1` pass:
- `candles_1s_mv` → `candles_1s`, `GROUP BY chain, token, toStartOfInterval(block_time, INTERVAL 1 SECOND)`, `argMinState/argMaxState(price_quote, (block_number, log_index))`, filtered on `is_deleted=0 AND decimals_known=1 AND quote_decimals_known=1 AND token_amount_raw>0` (`0059:27-63`).
- `candles_1m_mv` → `candles_1m`, cascade over `candles_1s` with `-MergeState` combinators (`0061:20-45`).
- `trader_daily_mv` → `trader_daily` over `trades`, `GROUP BY chain, token, trader, toDate(block_time)` (`0063:15-38`).

**Batching / cadence.** No fixed batch size: `pending: Vec<TradeRowWire>` accumulates for one cycle and `flush_inner` writes it as one `insert()` (`src/writer.rs:684-713`). Cadence is the poll (`ST_EVM_POLL_SECS` = 2) plus the socket fast path (`LIVE_SETTLE` = 150 ms, `src/bin/evm_indexer.rs:1019`). Image-mirror markers batch separately: 5 s gather, 30 s retry, 10,000-row cap.

**Failure on CH.** The buffer is **retained, not dropped**, so the same rows retry (`src/writer.rs:667-669`); the watermark does not advance, so `next_scan_span` returns the same range next tick. `commit_scan` additionally refuses to stage anything at all while the media read-back has not succeeded (`src/indexer.rs:2153-2161`), and the caller backs off `poll` seconds (`src/bin/evm_indexer.rs:725-738`). A block whose header never resolved is a hard watermark ceiling (`watermark_for`, `src/indexer.rs:371-379`), its trades held for `ORPHAN_RETAIN_CYCLES` = 3 rather than dropped.

---

## 7. Read / query path

`evm-api` = 11 routes, all through `read::EvmReader`; there is no raw-SQL surface (`src/http_server.rs:945-960`):

`/healthz`, `/{chain}/board`, `/{chain}/pulse`, `/{chain}/tokens/{token}`, `/{chain}/tokens/{token}/trades`, and `/{chain}/terminal/{token}/{candles,holders,dev-tokens,status,top-traders,trades}`. Permissive CORS (`:938-943`).

**Caching.** Only `/pulse` and `/board` are coalesced: `Coalesced<Vec<PulseRow>>` / `Coalesced<Vec<BoardRow>>` with `BOARD_COALESCE_TTL = 2 s` (`src/coalesce.rs:52`, `src/http_server.rs:45-61`). Each fetches at its handler **cap** (500) once per TTL for all callers together and slices per request (`:207-216, 262-273`); the USD view is recomputed per request. Single-flight with a shared outcome; failures are never memoised. Motivation: 331 `/pulse` runs in two hours, 83 dying at Code 241 while the indexer's own inserts were killed on the same server cap (`docs/architecture/st-indexerd-evm.md:3562-3572`). The 0064 population marker is cached per chain for `POPULATED_TTL` = 60 s (`src/read.rs:667`).

**Does `/pulse` scan the whole trades table?** No — and this is the one place the task's premise is out of date. `pulse_sql` starts from `deduped_cte_windowed(BOARD_LOOKBACK_DAYS)` with **`BOARD_LOOKBACK_DAYS = 7`** (`src/read.rs:42, 1362`), a `trades.block_time >= now() - INTERVAL 7 DAY` predicate that prunes `PARTITION BY toYYYYMMDD(block_time)`. Bounds on top of that: `READ_OPTIONS` applied as **client/URL options** — `max_execution_time=10`, `max_memory_usage=1e9`, `max_bytes_before_external_group_by=5e8`, `max_rows_to_read=2e8`, `max_threads=4` (`src/read.rs:67-73`) — plus `FINAL` streaming instead of a hash table, plus per-stage `row_number()` ranking capped at `limit` (`src/read.rs:1713-1753`). `READ_BOUNDS` is deliberately the empty string and a test forbids any in-SQL `SETTINGS` clause, because past 8 KiB the driver POSTs with `readonly=1` and ClickHouse then rejects `SETTINGS` with Code 164 (`src/read.rs:51-85`). What still *is* unbounded: `tok` (the whole `tokens` dimension, `src/read.rs:621-647`), `hold`, `th`, and `seen` — none carry a time predicate, because `tokens`/`holders`/`token_holders` have no partitioning and no TTL.

**`quote_usd` rate source.** Primary is **this chain's own Uniswap V3 pools**, not an oracle. `quote_usd.rs` refreshes every 30 s (`REFRESH_EVERY`, `:81`), bounded at 12 s (`ONCHAIN_REFRESH_BUDGET`, `:85`), rates older than 5 min are not served (`MAX_AGE`, `:79`). Per refresh: stamp USDG as `peg`, then one `eth_getLogs` over the last `WINDOW_BLOCKS = 400` (~40 s) for V3 `Swap` topic `0xc42079…` (`src/onchain_quotes.rs:75, 91`); price from `sqrtPriceX96` via `slot0()`, median over the window; emitters are validated by asking the pinned factory `0x1f7d7550b1b028f7571e69a784071f0205fd2efa` `getPool(token0,token1,fee)` and requiring it to name the emitter back (`src/onchain_quotes.rs:97, 121-127`). ≤24 new pools identified per pass, ≤12 direct `slot0()` sweeps, both round-robin (`:109, 119`). Fee tiers `[500, 3000, 10000, 100]` (`:114`). Hub is WETH `0x0bd7d308…`, anchor USDG `0x5fc5360d…` (`:78, 81`). Coinbase spot `ETH-USD` is the fallback (`src/quote_usd.rs:485`). Identity is always the **address** — 57 verified rows in `verified_quotes::ROBINHOOD_QUOTE_ASSETS` (`src/verified_quotes.rs:87`, count pinned at `:205`). `rate_for` itself refuses an implausible rate outside `1e-9..1e9` (`src/quote_usd.rs:126-127`), after a live incident published `quote_usd = 3.4e40` on ft-1 (root cause still open — `docs/architecture/st-indexerd-evm.md:3424-3429`).

**Candles ladder.** `pick_rung` selects `candles_1m` for ≥1 min (opt-out `ST_EVM_CANDLE_1M_READ=0`) else `candles_1s` (`src/candles.rs:196-206`). `from` older than the 28-day floor (`DEFAULT_MV_FLOOR_DAYS`, `:37`), an unmarked chain (0064), an empty ladder, or a ladder error all fall back to query-time aggregation over deduped trades; failure on both is a 502, never an empty 200.

---

## 8. Hard-coded single-chain assumptions

Chain *identity* is parameterised; chain *contents* are not.

Parameterised: `ST_EVM_CHAIN` (default `CHAIN_ROBINHOOD`) and `ST_EVM_CHAIN_ID` (default 4663) in `src/config.rs:149-150`; constants in `src/lib.rs:66-69`. `chain` is a `LowCardinality(String)` column in every table with only a non-empty CHECK, so a second chain needs **no migration**.

Baked in, and each would need a code change:

1. `src/venues/pons.rs:33-53` — factory/executor/hook addresses and all five topic0s. Only one venue module exists (`src/venues/mod.rs`).
2. `src/verified_quotes.rs:152,162,173` — `if chain == CHAIN_ROBINHOOD { ROBINHOOD_QUOTE_ASSETS } …`; a non-Robinhood chain prices nothing.
3. `src/onchain_quotes.rs:75-127` — V3 factory, WETH, USDG, fee tiers, `Swap` topic0.
4. `src/quote_usd.rs:72-74` — `NATIVE`, `USDG`.
5. `src/config.rs:201-202` — `DEFAULT_SNIPER_WINDOW_BLOCKS = 20`, derived from Robinhood's measured 10.2 blocks/s.
6. `src/http_server.rs:160-169` — `check_chain` compares the path segment against the *single* `state.chain` and 404s otherwise. `ApiState.chain` is one string, so **one process serves exactly one chain**.
7. `evm-lane.yaml:285,356` pins `ST_EVM_CHAIN=robinhood` on both containers.

**Adding a second EVM chain today** = a new venue module + a new verified-quote table + a new `onchain_quotes` constant set, then a **second full deployment** (its own indexer, its own `evm-api`, its own ClickHouse or at least its own `ST_EVM_CHAIN`). It is not a config row, despite `config.rs:67-70` aspiring to that.

---

## 9. Statefulness & scaling

**`evm-indexer` cannot run two replicas.** `replicas: 1, strategy: Recreate` (`evm-lane.yaml:244-245`). There is **no leader lease and no lock** — `ver.rs:6-12` describes leadership as the thing the epoch scheme *assumes*, and `docs/architecture/st-indexerd-evm.md:306` still lists "the leader lease" as not built. Two replicas would each take a distinct epoch (so `ver` would not collide), but each would keep its own in-memory insert-once set, its own registry, its own holder ledger, and both would write `watermark` under `ORDER BY chain` — so the cursor would oscillate and the candle MVs would double-fold. The manifest and the deploy workflow additionally delete any leftover `deployment/evm-probe` precisely to stop a second writer (`.github/workflows/deploy-ft-1st.yml:659`).

**`evm-api` is effectively stateless** and could run N replicas: state is the 2 s coalescer slot, the 60 s `populated` map (`src/read.rs:653`), the in-RAM rate/symbol maps refreshed every 30 s / 60 s. Each replica would just make its own rate calls. It runs `replicas: 1` today (`evm-lane.yaml:338`) with `/healthz` readiness and liveness probes (`:380-388`).

**Metrics: none.** `grep -rni "prometheus|/metrics|register_counter|st_obs"` over `crates/st-indexerd-evm/src` returns **zero hits**; no `ServiceMonitor` or scrape annotation exists in `k8s/testing/evm/`. Observability is `println!` only: the idle line every 30 ticks (`src/bin/evm_indexer.rs:890-919`), per-walk lines, publisher counters, image-mirror summaries. The crate depends on `tracing` but installs no subscriber, so the shared uploader's `tracing` lines and `st_indexer_image_push_*` counters are invisible (`docs/architecture/st-indexerd-evm.md:2131-2134`).

---

## 10. Failure behaviour

| Failure | Lost | Replayed | Recovery |
|---|---|---|---|
| **RPC down** | Nothing durable. `eth_blockNumber` failure → log + sleep `poll`, `continue` (`src/bin/evm_indexer.rs:664-671`); walk failure → log + sleep, watermark unmoved (`:759-762`) | The same span, next tick | Seconds after RPC returns; backlog drains at request speed (`:764-767`) |
| **WS drop** | Latency only. Session semantics fixed in `3e16c16c2`: a transport error *after* the log-sub ack ends the session like a clean close, `SessionStats.dropped` set, stats returned (`src/transport.rs:314-334`). `NeverAcknowledged` is still a hard error — a connection that never subscribed is not a quiet chain | The walk reads every block regardless | Reconnect backoff `transport::backoff_delay(attempt)`; on reconnect, block times within `safe_depth` of head are invalidated |
| **Full socket channel** (65,536) | Newest frame dropped, **counted** in `DROPPED_LOGS`/`DROPPED_HEADS` and printed (`src/bin/evm_indexer.rs:107,519-527`) | The walk | Immediate |
| **CH down** | Nothing: buffer retained, watermark unmoved, same range re-walked; `Pending` is keyed so re-observation does not duplicate | Yes | When CH returns. On ft-1, 246 commits failed to `MEMORY_LIMIT_EXCEEDED` in 99 min and were all retried |
| **Pod restart** | All RAM: holder-ledger coverage (deliberately not seeded), cohort figures, sniper sets, rate cache, image-mirror backoff. Cohort pills go NULL with `cohort_reason = 1` until the catch-up replays each token from its launch | Cursors, registry (≤5,000 tokens), quote assets, media, CDN markers, insert-once set | Time-to-first-row ≈ one walk step (seconds). Cohorts: ~20 catch-up steps / ~160 transfer calls per deploy (estimated, not measured) |
| **Missing 0053** | — | — | exit 3, naming the migration |
| **Insert-once seed fails** | — | — | **exit 4** — starting without the set is the state that double-folds candles |
| **Graduated token** | **Real, open data loss.** After graduation trades move to the Uniswap v4 pool behind `PONS_MEME_HOOK`, which is declared at `src/venues/pons.rs:37` and **never subscribed** — `TOPICS` is four entries with a test asserting `len() == 4` so adding a fifth fails deliberately. Trade count, last price and market cap freeze at graduation while block coverage advances. Mitigated only by a `following_trades = !graduated` field on `/status` | Nothing | Not fixed; needs a verified v4 topic0 + poolId→token mapping |

---

## 11. Deployment in ft-1

Built by `.github/workflows/deploy-ft-1st.yml:470-491`: two targets `evm-api` and `evm-indexer` from `docker/Dockerfile:161,177`, both `runtime-base` (debian:bookworm-slim), arm64, tagged `ghcr.io/trenchersai/solana-terminal/{evm-api,evm-indexer}:<sha>`. `evm-indexer` also carries `evm-probe` (`Dockerfile:179`).

Applied only when the tenant has an EVM node: `kubectl get nodes -l workload=${NS}-evm | grep ' Ready'` (`deploy-ft-1st.yml:593-598`), else skipped with a notice. Order (`:642-661`): apply `-l evm-lane-tier=data` → `rollout status statefulset/clickhouse-evm` → `./k8s/testing/evm/migrate.sh $NS` → apply `-l evm-lane-tier=app` → `delete deployment evm-probe --ignore-not-found` → rollout both app deployments. `evm-clickhouse` is generated in-workflow if absent (`:623-631`).

Placement: `nodeSelector: {workload: <ns>-evm, kubernetes.io/arch: arm64}` + matching `NoSchedule` toleration on all three workloads (`evm-lane.yaml:141-143, 252-254, 345-347`), on a dedicated D4ps_v6 pool that `bootstrap.sh:50-56` creates. Resources: ClickHouse 1500m/6Gi → 3/8Gi (server cap 6 GB, `evm-lane.yaml:45`); indexer 1000m/3Gi → 2/5Gi; api 250m/512Mi → 1/1Gi; limits sum under node allocatable by construction (`evm-lane.yaml:20-34`). Quota is raised once by `bootstrap.sh:66-93`, annotated `testing.trenchers.ai/evm-lane: added` so it is idempotent.

Ingress: `t-hood-__NS__.trenchers.ai` → **`t-hood-ft-1.trenchers.ai`**, nginx, no TLS block (`evm-lane.yaml:404-421`).

Secrets (names only): `evm-clickhouse` (`CH_USER`, `CH_PASSWORD`, generated per tenant), `evm-secrets` (`ST_EVM_WSS_URL`, `ST_EVM_HTTP_URL`, `ST_IMAGE_STORE_SAS`), `trenchers-secrets` (`REDIS_URL`), `ghcr-pull-secret`. `evm-secrets` is mounted **whole only on `evm-indexer`** (`envFrom … optional: true`, `:283`); `evm-api` takes a single key, `ST_EVM_HTTP_URL`, via `secretKeyRef … optional: true` (`:373-375`), so the write-capable SAS never reaches the read API.

CI smoke (`deploy-ft-1st.yml:668-677`), executed from inside the `evm-api` pod because the ResourceQuota rejects an ad-hoc pod: `/healthz`, `/robinhood/pulse?limit=2`, and a hard assertion that `/base/pulse` returns **404**.

`migrate.sh` applies 14 tables/ALTERs in the main loop (`migrate.sh:36-42`), drops `system.metric_log` only after verifying the running pod carries `logs.xml` with `<metric_log remove="1"/>` (`:245-252`), and applies the three MVs only under `EVM_MV_PASS=1` — a pass that scales `evm-indexer` to zero, truncates, repopulates day-by-day from **deduped** trades, writes the 0064 marker, and scales back on every exit path via `trap` (`:95-217`). All 17 pulse_evm migrations are on the **MANUAL** list at `crates/st-indexer/src/persistence/clickhouse.rs:10507`; none are BOOT. (`0051_pulse_evm_init.sql` appears twice in that list, at `:10513` and `:10614` — harmless merge artefact.)

---

## 12. The real data path

```mermaid
flowchart TB
  subgraph chain["Robinhood Chain 4663 - Alchemy"]
    WSS["wss ST_EVM_WSS_URL<br/>eth_subscribe logs topic0 x4<br/>eth_subscribe newHeads"]
    HTTP["https ST_EVM_HTTP_URL<br/>eth_blockNumber / eth_getLogs<br/>eth_call latest / eth_getBlockByNumber"]
  end

  subgraph ind["evm-indexer  (1 replica, Recreate, no leader lease)"]
    SOCK["transport::run_once_with_heads<br/>try_send, DROPPED_LOGS/HEADS"]
    CH0["mpsc LIVE_CHANNEL 65536"]
    SCAN["Indexer::scan<br/>get_logs_walked, split_range bisect"]
    OBS["Indexer::observe  (ONE decode path)<br/>skips raw.removed"]
    PONS["venues::pons  CurveBuy/Sell<br/>TokenLaunched/PoolGraduated"]
    REG["CurveRegistry + seed_launches_from_storage<br/>look_up_unknown_curves"]
    BT["block_time::BlockTimes<br/>8 concurrent, lowest_unresolved = ceiling"]
    ROW["row::build_trade_row"]
    HL["holder_ledger fold + catch_up"]
    IM["image_mirror -> public_net -> CDN"]
    W["EvmWriter<br/>inserted set, pending buf, FlushToken"]
    PUB["Publisher"]
  end

  subgraph store["clickhouse-evm  (own StatefulSet, db pulse_evm)"]
    T["trades RMT(ver)<br/>ORDER BY chain,token,block,tx,log<br/>PARTITION toYYYYMMDD(block_time), no TTL"]
    TK["tokens RMT(ver)"]
    WM["watermark RMT(updated_at) ORDER BY chain<br/>last_block + backfill_floor"]
    HOLD["holders / token_holders RMT(ver)"]
    MV1["candles_1s_mv"]
    C1["candles_1s AMT 30d"]
    MV2["candles_1m_mv"]
    C2["candles_1m AMT 30d"]
    MV3["trader_daily_mv"]
    TD["trader_daily AMT 90d"]
    DP["derived_populated (0064 marker)"]
    QA["quote_assets / image_mirror"]
  end

  subgraph api["evm-api  (stateless + caches)"]
    CO["Coalesced pulse_cache / board_cache  TTL 2s"]
    RD["read::EvmReader<br/>DEDUPED_CTE = FROM trades FINAL<br/>READ_OPTIONS as client options"]
    QU["quote_usd 30s + onchain_quotes<br/>V3 Swap / sqrtPriceX96 / factory getPool"]
    RT["router: /healthz + /{chain}/... (check_chain 404)"]
  end

  WSS --> SOCK --> CH0 --> OBS
  HTTP --> SCAN --> OBS
  HTTP --> BT --> ROW
  HTTP --> QU
  OBS --> PONS --> REG --> ROW --> W
  SCAN --> HL
  REG --> IM
  W -->|flush| T
  W -->|write_tokens| TK
  W -->|flush_for_scan -> commit_watermark| WM
  HL --> HOLD
  IM --> QA
  W -->|stage() == true| PUB
  PUB -->|robinhood:pulse:events| REDIS["Redis (tenant)"]
  REDIS --> WSSRV["st-ws-server<br/>WS_CHAINS, room chain:token"]
  T --> MV1 --> C1 --> MV2 --> C2
  T --> MV3 --> TD
  T --> RD
  TK --> RD
  HOLD --> RD
  C1 --> RD
  C2 --> RD
  TD --> RD
  DP --> RD
  QA --> RD
  RD --> CO --> RT
  QU --> RT
  RT --> ING["Ingress t-hood-ft-1.trenchers.ai"]
```

---

## Where the doc disagrees with the code

The document is 3,608 lines and is mostly a chronological log; the top of the file was never rewritten as the lane shipped. Specific conflicts:

1. **`st-indexerd-evm.md:3-6` — "the read path is built and soaked… Reorg repair, the candle ladder and every serving surface are NOT built. No production binary links this crate, and it writes to no production database."** All four clauses are wrong now: the candle ladder is migrations 0058-0063, there are 11 serving routes (`src/http_server.rs:945-960`), and the lane runs in ft tenants. Only "reorg repair not built" survives.
2. **`:306-307` §8 "Not built yet: the leader lease, reorg detection and repair, and the candle MV ladder."** The ladder is built; the leader lease and reorg repair genuinely are not.
3. **`:280-282` — "`row.rs` therefore **refuses** a non-native quote (`RowError::NonNativeQuoteUnsupported`)."** That variant does not exist. `RowError` has exactly four variants — `EmptyChain`, `EmptyVenue`, `EmptyQuoteToken`, `ZeroVer` (`src/row.rs:31-40`) — and a repo-wide grep for `NonNativeQuoteUnsupported` returns nothing. Non-native quotes are indexed normally; the rest of the same document (`:475-483`) describes USDG-quoted rows on the board.
4. **`:66-73` transport table** still presents `eth_getLogs` as the *heal* path "from `pulse_evm.watermark`". It is now the **truth** path, and heal walks are stated elsewhere in the same doc (`:1063-1067`) to be unnecessary.
5. **`:854`** gives the ingress host as `t-hood-api-testing.trenchers.ai`; the shipped manifest is `t-hood-<ns>.trenchers.ai` = `t-hood-ft-1.trenchers.ai` (`evm-lane.yaml:413`).
6. **`:852`** says the lane's ClickHouse has "no password (test-only, ClusterIP; the reader is not yet wired for `with_user/with_password`, an open item)". Closed: `ch_auth::ChCredentials` + `CLICKHOUSE_USER/PASSWORD` and a generated per-tenant secret (`evm-lane.yaml:101-158`).
7. **`:869-874`** — "There is no long-running EVM indexer yet. The loop runs one bounded pass after another… the gap between passes is recorded as a heal range and not healed." Superseded by the daemon; the daemon never writes a heal range at all (`src/indexer.rs:2204` passes `None`).
8. **`:2270`** says the candle ladder is "migrations 0058 to 0061"; `:2258` says "0058 to 0061" while the trader rollup is 0062/0063 and the marker 0064. `migrate.sh:2`'s header ("0051 to 0064, and 0066") is likewise stale — the loop also applies 0067 and 0068.
9. **`:1196`, `:296-302`** describe `ST_EVM_WRITER_EPOCH` correctly as daemon-owned, but the variable name still only resolves in `evm-probe` (`src/bin/evm_probe.rs:485`); it is worth stating that setting it on the daemon is a **no-op**, not merely discouraged.
10. Not a disagreement but a gap: the doc nowhere states that **`build_tombstone` has no caller**, so "the reorg is still auditable" (`:357-358`) and the whole `FINAL` + `is_deleted` read contract protect against a tombstone the lane cannot currently produce for a trade.
