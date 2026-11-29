# Robinhood Chain: end-to-end architecture audit

What runs today, what the new schema needs, and every gap between them.

| | |
|---|---|
| Date | 2026-11-24 |
| Scope | Audit only. Nothing was implemented, built, deployed or changed. Production was not touched. The testing cluster was not touched by this audit (it was already stopped) |
| Code read | Old lane: `solana-terminal` `origin/robinhood` at `d45e154138`. New indexer: branch `feat/hood-fold` at `86252d654c` (pull request 4895, open, not merged), read in the worktree `st-wt-hood-fold`. Frontend: `trenchers_fe` `origin/ft-1-hood` at `29066c2b4` |
| Companion documents | `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`, `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md`, `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` |
| Detailed evidence | `evidence/phase6/evm-fold-code-audit.md` (new indexer, 507 lines), `evidence/phase6/old-schema-dependency-and-query-audit.md` (every statement and reader, 738 lines), `evidence/phase6/raw-archive-provenance-and-infra.md` (the Blob archive, with the handoff document verbatim) |

**Labels.** MEASURED: observed from data or a running system. VERIFIED: I read the source line myself. CODE: a helper agent read it and cited file and line; not re-read by me. INFERRED: follows from code, not seen running. ESTIMATE: arithmetic. UNKNOWN: could not be determined.

Path shorthand: `F/` = `crates/st-indexerd-evm/src/foldv3/`, `OLD/` = `crates/st-indexerd-evm/src/` outside `foldv3`, `M/` = `migrations/clickhouse-robinhood/0001_init.sql`.

---

## 1. The answer in short

1. **Two separate pipelines exist and they do not meet.** The old indexer (`evm-indexer`) writes the old database `pulse_evm`, and every reader (the read API `evm-api`, the trading path in `st-api`, the live WebSocket frames) uses only that. The new indexer (`evm-fold`) writes the new database `robinhood`, and nothing reads it.
2. **The new schema is not compatible with the old indexer, and the old readers are not compatible with the new schema.** The old indexer was written against `pulse_evm` and writes it directly through its own row structs. The new indexer is new code for the loop, state and writes, and reuses only the old decoders and RPC client.
3. **Raw transactions are not archived by anything that runs today.** The old indexer keeps decoded rows only. The new indexer writes raw rows into ClickHouse, with no calldata and, by default, made-up receipt fields. It writes nothing to Blob Storage. The export job in the design was never built.
4. **The one raw archive that exists was made by a tool that is not in any repo.** It covers blocks 0 to 120,626,215, holds a selection of logs and no calldata, and sits in a storage account with no delete protection.
5. **The new indexer is correct on the history it loaded, and not yet safe to run unattended.** The audit found six defects in its write and recovery paths (section 5). None of them shows up in the full-history benchmark, because the benchmark never exercised a retry, a reorganisation or a hand-over from the sequential replay.
6. **Three tables that every screen depends on have no writer:** token metadata (names, decimals, images), quote assets, and cohort members. Until they do, no reader can be moved.
7. **There is no production deployment of this lane in the repo.** Manifests exist only for the testing cluster. So this is a first production build, not a migration of a live service.

---

## 2. The current architecture (what runs on the `robinhood` branch)

### 2.1 Data flow, old lane

```
 Robinhood Chain RPC (one key, free tier, 10-block eth_getLogs cap)
    |  eth_getLogs with ADDRESS and TOPIC FILTERS (curve events), 8 blocks behind head
    |  websocket logs (speed path)      eth_call per token (decimals, name, media)
    v
 evm-indexer  (one process; memory is the only place current state lives)
    decoders: Pons V2, Flap, Uniswap v4 (pool lane, separate loop and cursor)
    registry, holder ledger for about 1,000 tokens, cohorts, vitals, quote rates
    |                         |                      |
    | INSERT (hex strings,    | Redis PUBLISH        | PUT images to Blob (CDN)
    | u128 amounts)           | 8 frame kinds        |
    v                         v                      v
 ClickHouse pulse_evm       st-ws-server -> browser  img.trenchers.ai
   trades, tokens, pools, holders, token_holders, wallet_cohorts,
   candles_1s/1m and trader_daily (views, created by a manual pass),
   watermark, lane_cursors, image_mirror, quote_assets, trades_secondary
    ^                                   ^
    | 18 read statements, 1 to 19 per   | 4 point reads (tokens, pools)
    | request, most scan trade history  |
 evm-api  <--- browser polls 4 s/15 s/60 s      st-api /hood/*  <--- trade panel
```

### 2.2 What the old indexer receives and keeps

| Question | Answer | Label |
|---|---|---|
| What does it receive from the chain? | Filtered logs only (`eth_getLogs` by address and topic), plus `eth_call` results per token. It never fetches whole blocks or all logs | CODE (`evidence/phase4/robinhood-indexer-code-audit.md`) |
| Does it store raw transactions? | No. No raw table exists in `pulse_evm` | CODE |
| What is persisted? | Decoded rows only: trades, token rows that mix chain facts with RPC-derived facts, pools, top-100 holder snapshots, cohort flags, cursors | CODE |
| Is raw data discarded after decoding? | Yes. A log is decoded in memory and dropped. A trade on an unknown curve is dropped after 3 cycles | CODE |
| Was it implemented against the previous schema? | Yes. Its writer structs (`TradeRowWire`, `TokenInsertRow`, and 9 more in `OLD/writer.rs`) are the `pulse_evm` columns, with hex `String` addresses and `u128` amounts | CODE |
| Does it use an intermediate representation? | Partly. Decoders produce venue events (`PonsEvent`, `CurveVenueEvent`, v4 decode results). Those are schema-neutral and are what the new indexer reuses. Everything after them (registry, row building, writing) is tied to `pulse_evm` | VERIFIED for the imports in `F/` |

### 2.3 Components that depend on the old schema

| Component | Dependency | Label |
|---|---|---|
| `evm-api` | 18 read statements over `pulse_evm`. The database name is a string literal in the code | CODE |
| `st-api` `/hood/*` | 4 SQL constants with `pulse_evm.` written inside the SQL text | CODE |
| `evm-indexer` | 19 bookkeeping reads and 11 insert targets | CODE |
| `evm-probe` (diagnostic) | Writes `pulse_evm.trades` when given a ClickHouse URL | CODE |
| `st-ws-server` | Relays the Redis channel `robinhood:pulse:events`. No ClickHouse read. It subscribes by default | CODE |
| Frontend | Consumes the API's JSON and the 8 live frame kinds. Field names include Solana leftovers (`mint`, `sol_amount`, `sol_usd`) that are part of a shared chart contract | CODE |
| The Solana `st-indexer` crate | Pins every `pulse_evm` migration file by name and hash in tests, and a CI workflow checks them. Retiring those files means editing that crate in the same change | CODE |
| `k8s/testing/evm/migrate.sh` and the deploy workflow | Apply the old migrations, run a manual view pass, and smoke-test `/robinhood/pulse` | CODE |
| Postgres `evm_*` tables | None. They key on hex text and never join ClickHouse | CODE |

---

## 3. The new indexer as it exists today (`evm-fold`)

### 3.1 Data flow, verified against the code

| Step | What happens | Label |
|---|---|---|
| 1 | Per 20-block window: one HTTP batch of 20 `eth_getBlockByNumber(n, true)` (full transactions), and **one `eth_getLogs` with no address or topic filter**, so every log of the window. A refused range is bisected down to one block, never skipped | VERIFIED (`F/fetch.rs:204-261`) |
| 2 | Receipts (`eth_getBlockReceipts`) only when `ST_EVM_FOLD_RECEIPTS` is on. Default off | VERIFIED |
| 3 | Each header's parent hash is checked against the previous block's hash. On a mismatch the window is read once more; if it persists the process writes a `reorg_log` row and halts | VERIFIED (`F/run.rs:413-435`) |
| 4 | A local selection rule decides which logs are kept: every log of 3 contracts, plus a list of topics from any contract. Everything else is counted and dropped | VERIFIED (`F/select.rs`) |
| 5 | Decoders run in block and log order and update state in memory | CODE |
| 6 | One INSERT per table, in a fixed order, each with an insert token `<table>:<window start>:<fork epoch>`: `blocks`, `raw_transactions`, `raw_logs`, `tokens`, `pools`, `quote_prices_1m`, `token_events`, `trades`, `balances`, `token_state`, then `ingest_log`, then `checkpoints` | VERIFIED (`F/commit.rs`) |
| 7 | Views inside ClickHouse fill bars, trader totals, the board copy and two lookup copies | CODE |
| 8 | Nothing is published to Redis. Nothing is written to Blob | CODE (grep) |

### 3.2 Raw data in the new indexer

| Item | Fact | Label |
|---|---|---|
| `blocks` | One row per block, real hash. The hash column is cleared after 90 days by a column TTL | CODE |
| `raw_transactions` | Every transaction of every block. Columns filled: sender, receiver, value, nonce, gas limit, type, 4-byte selector | VERIFIED |
| Calldata | **Not stored.** Only the first 4 bytes. The table has no column for it | VERIFIED |
| Receipt fields with receipts off (the default) | `gas_used` = 0, **`status` = 1 for every transaction**, `contract_address` = zero, `effective_gas_price` = the transaction's own gas price. These are placeholders written as if they were facts | VERIFIED (`F/fetch.rs:104-118`) |
| `raw_logs` | Only the selected logs | VERIFIED |
| Retention | None. Live writes raw rows for ever. Nothing drops a partition except a manual script used by the history load | CODE |
| Export to Blob, `archive_exports` | Not implemented | CODE |
| `blocks.log_count` | In live rows it counts all logs of the block. In rows loaded from the archive it counts only archived (selected) logs. One column, two meanings | CODE |

### 3.3 How much of the old code the new indexer reuses

| Reused from the old crate | New in `foldv3` |
|---|---|
| Venue decoders: Pons V2, Flap, Uniswap v4; the Flap tax join | The window loop, fetch-ahead, the WebSocket head signal |
| ABI helpers, the HTTP RPC client with its retry and shared throttle gate | Row types and a hand-written RowBinary writer (the `clickhouse` crate has no 256-bit integer) |
| Quote helpers and constants, the verified quote-asset list | State, holder ledgers, the per-minute rate book |
| | Uniswap v2 and v3 decoding, replay, parallel backfill, the state builder |

Not used at all by the new indexer: `indexer.rs`, `pool_lane.rs`, `writer.rs`, `registry.rs`, `holder_ledger.rs`, `publisher.rs`, `image_mirror.rs` and the metadata resolvers.

Consequence: the decoders carry over their known caveats (the Pons curve layout is not source-verified), and four capabilities that lived in the unused files did not carry over: token metadata, the image mirror, the live publisher, and pool naming from the creating transaction.

---

## 4. Is the new schema compatible with what exists? Mismatch list

### 4.1 Structure

| Old (`pulse_evm`) | New (`robinhood`) | Effect |
|---|---|---|
| `chain` column on every table | None; the database is the chain | 154 bound `chain` parameters in the old code go away |
| Addresses and hashes as lowercase `0x` hex `String` | `FixedString(20)` and `FixedString(32)` | Every row struct, every bound parameter and the 4 `st-api` statements change. Empty string as "none" becomes 20 zero bytes |
| Amounts `u128` | `UInt256`, `Int256` | The `clickhouse` 0.13 crate cannot decode them. Readers must use the new indexer's reader, or `toString()` and `hex()` in every SELECT |
| `trades`: replacing engine, `FINAL`, day partitions, `is_deleted`, `ver`, `writer_epoch` | Plain MergeTree, month partitions, no version | Every `FINAL` and `argMax(.., ver)` rule on trades disappears |
| `tokens`: 34 columns mixing identity, metadata and progress | `tokens`, `token_meta`, `token_state` | Three readers per token fact instead of one |
| `holders` (top 100 of tracked tokens), `token_holders` | `balances` (every holder of every token), figures in `token_state` | |
| `wallet_cohorts` | `cohort_members` | No writer |
| `candles_1s`, `candles_1m`, `trader_daily`, `derived_populated` | `candles_1m`, `candles_1h`, `token_trader_stats` | Sub-minute bars are computed from trades |
| `watermark`, `lane_cursors` | `checkpoints`, `ingest_log`, `reorg_log` | The "is history loaded" model disappears |
| `image_mirror` | A column in `token_meta` | No writer |
| `trades_secondary` | Folded into `trades` | It had no reader |

### 4.2 Meaning (these make a naive parity test fail on purpose)

| # | Old | New |
|---|---|---|
| E1 | `trader` is the payer on Pons, the venue's word on Flap, the sender on pools | The venue's named beneficiary, falling back to the sender. `tx_from` stored beside it |
| E2 | Pons buys gross, Pons sells net | Always gross, with fee and tax beside |
| E3 | Price computed at read from amounts and decimals | `price_raw` stored per raw unit, after fees; decimals applied by the API |
| E4 | Every dollar figure uses the rate at read time | Rate fixed on the trade at write |
| E5 | Board counters cover 7 days | Lifetime counters plus a 24-hour volume |
| E6 | Volume sums every trade | Quote-unit volume counts primary-quote trades only; dollar volume counts all |
| E7 | Holder and cohort figures for about 1,000 tracked tokens | Holder figures for every token whose ledger was seen from launch; cohorts unknown |
| E8 | Liquidity by a live RPC read, Pons curves only | From stored reserve accounting; known only for Pons curves |
| E9 | The trading path's "graduated" test is never true, because every old writer stores block 0 | True after a graduation event |
| E13 | The Pons fee field includes the snipe tax | Fee and tax are separate |

The full list (E1 to E13) with code references is in `evidence/phase6/old-schema-dependency-and-query-audit.md` section 2.0.

---

## 5. Defects found in the new indexer

Ordered by how much they threaten correctness. Each was traced in the code. "Verified" means I re-read the lines.

| # | Defect | Evidence | Why the benchmark did not catch it | Label |
|---:|---|---|---|---|
| D1 | **Insert de-duplication is not active on 5 tables the indexer writes**: `tokens`, `pools`, `token_state`, `quote_prices_1m`, `ingest_log`. Their DDL has no `non_replicated_deduplication_window`. The first four are replacing tables, so a retried insert is harmless. `ingest_log` is a plain table: a retry doubles its rows, and the load scripts verify trade counts against it | `M/`: 10 tables have the setting, 13 do not; I listed them from the DDL. This is a gap in the schema generator I wrote in Phase 4. Test T1 only checked `trades` and its three view targets | No retry happened during the load | VERIFIED |
| D2 | **A crash between two inserts of one window can lose launch and pool-created event rows.** `tokens` and `pools` are written before `token_events`. On the retry the registry is reloaded from the database, the decoder finds the token already registered, and returns without emitting the launch event | `F/fold.rs:1263-1267` ("if the registry contains the token, return") and `F/commit.rs` order | Same | VERIFIED |
| D3 | **The sequential replay cannot hand over to live.** It writes every checkpoint with an all-zero block hash. The live loop compares that with the next block's real parent hash, sees a mismatch, and halts as if on a reorganisation. Only the parallel-backfill finishing script writes a real hash | `F/replay.rs:436-437`, `F/run.rs:65-80` | The full load used the parallel path | VERIFIED |
| D4 | **Reorganisation handling is detect-and-halt only.** No repair, no fork-epoch change, no deletes, no rebuild of aggregates, no comparison with the chain's `safe` or `finalized` block. The recorded depth is always 1 | `F/run.rs:195-233` | No reorganisation occurred | VERIFIED |
| D5 | **The halt does not hold on Kubernetes.** After a halt `/healthz` returns 503. The Deployment has a liveness probe on `/healthz`, so the pod is restarted, hits the same mismatch, and writes another `reorg_log` row | `F/health.rs`, `k8s/testing/evm/evm-lane.yaml` | Same | CODE, INFERRED |
| D6 | **Receipt fields are fabricated by default** (section 3.2). A status of 1 for a reverted transaction is a wrong fact in a raw table. Decoded data is not affected, because a reverted transaction emits no logs | `F/fetch.rs:104-118` | Raw rows were loaded from the archive, which has real values | VERIFIED |
| D7 | The second idempotency guard of the design (read `ingest_log` after a restart) is not implemented. A narrower check on `balances` stands in for it: `SELECT count() FROM balances WHERE last_block >= <window start>`, which reads a column of the whole 181-million-row table on every reboot of the fold | `F/run.rs:140-175` | | VERIFIED |
| D8 | Any error in a window throws the in-memory state away and reloads the whole registry from the database, with a fixed 2-second pause and no retry limit. With 2.2 million tokens that is a multi-gigabyte reload in a loop if the error persists | `F/run.rs:439-464` | | VERIFIED, INFERRED |
| D9 | Registry memory is unbounded and the boot read builds every row as a JSON value first. The commit message says "over 4 GiB"; I measured about 6.7 GiB during the load. The live pod limit is 3 GiB, so the live indexer cannot boot on the full registry as deployed | Code path CODE; 6.7 GiB MEASURED on ft-1 (`05-ft1-test-results.md` section 12) | The backfill Job had its limit raised to 12 GiB | MEASURED |
| D10 | The hash ring of 1,024 recent block hashes is filled and never read. Only the single previous hash is compared | `F/run.rs` | | CODE |
| D11 | No single-writer guard inside the binary. Replay and backfill are kept apart from live only by scripts that check the Deployment's replica count. Their insert tokens differ from live's, so overlapping ranges would double `trades` and its views | `F/backfill.rs`, `scripts/hood/*.sh` | | CODE, INFERRED |
| D12 | No metrics. Only `/healthz` and log lines. Orphan and decode-error counters reset at every restart | `F/health.rs` | | CODE |
| D13 | `checkpoints` has a 30-day TTL. If the indexer is stopped for more than 30 days its only checkpoint row expires and a restart cold-starts 2,000 blocks behind the head, leaving a gap | `M/` | | INFERRED |

---

## 6. What the new world lacks before any reader can move

### 6.1 Tables with no writer

| Table or column | Needed by | Old source that could be ported | Label |
|---|---|---|---|
| `token_meta` (decimals, name, symbol, supply, image, socials, curve virtual reserves) | Every scaled number, board names, search, images, displayed liquidity | `resolve_metadata`, `resolve_media`, `resolve_curve_prices` in `OLD/indexer.rs` | CODE |
| `quote_assets` | Quote symbol and decimals on every row. The new indexer hard-codes decimals (USDG 6, cbBTC 8, the rest 18) | `OLD/indexer.rs` plus `write_quote_assets` | CODE |
| `cohort_members` and the three `_known` flags | Sniper, bundler, insider labels | The in-memory detectors in `OLD/indexer.rs` | CODE |
| `token_meta.image_key` and the image upload | Token images | `OLD/image_mirror.rs`, which reads from the old in-memory registry | CODE |
| `archive_exports` | The export job | None | CODE |

### 6.2 Decoder and state gaps

| Gap | Effect | Label |
|---|---|---|
| Only Pons V2 and Flap have launch decoders. Doppler, Long.xyz and the others appear only as pools with no creator | No creator, so no dev figures and no insider cohort for those tokens | CODE |
| **Pool naming.** The old pool lane named a v4 pool from its creating transaction (`classify_v4_launch`). The new indexer names it from the hook address alone | `st-api` routes trades on the slugs `pools-instant`, `doppler`, `long-xyz`. Those tokens would likely be labelled `uniswap` or `unknown` and their trades refused | CODE for both sides; the consequence is INFERRED and must be tested |
| The router list is applied to Flap only | On Pons a router can be the recorded trader | CODE |
| No decoding of v2 or v3 mint and burn, v4 liquidity changes, or hook fees. They are kept in `raw_logs` and produce nothing | No liquidity for v3 and v4; fee unknown on pool trades | CODE |
| v4 price comes from the swap's amounts, not the post-swap price | A known follow-up in the code | CODE |
| `graduation_market` is never set; a graduated Pons token never gets a main market | Its liquidity stays unknown permanently | CODE |
| A curve trade whose launch is not in the registry is counted and not written | The 53,729 unplaced curve trades (0.16%) from the full load | CODE; MEASURED count |
| No decoder version, no selection version, no router-list version | A replay cannot say which rules produced a row | CODE |
| The live selection (3 contracts plus topics) is not the archive's selection (49 contracts, 29 topics, v2, v3, v4, transfers) and was never reconciled with it | Live `raw_logs` may lack events the archive would have kept for other launchpads | VERIFIED for both lists; the overlap is UNKNOWN |

### 6.3 Reader gaps (statements the API needs that the new schema or the 32 statements do not provide)

| Need | Gap |
|---|---|
| Token launch time on the board, in dev tokens and in search | Not in `token_board` or `tokens_by_creator` |
| Lifetime distinct traders on the board | No column anywhere |
| "Tax now" (buy and sell fee percent) on the header | No statement |
| Header windows in quote units for all six windows | The statement gives them for 24 hours only |
| Search ordering and fields | Orders by metadata version, not launch; lacks launch and graduation fields |
| Chart marks | Fixed 1-minute buckets, grouped by trader; the API takes a bucket size and groups by kind |
| Top holders | The stored balances include the curve, the pool manager, hooks and pool contracts. The indexer excludes them only when computing figures, so the holders statement would list them |
| Market cap of an untraded token | No source |
| Live frames | No publisher |

Details and the full statement-by-statement mapping are in `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`.

---

## 7. The existing raw archive

Source: `evidence/phase6/raw-archive-provenance-and-infra.md`. MEASURED by reading Parquet footers and metadata with a read-only token.

| Item | Fact |
|---|---|
| Location | Storage account `hoodbfd1f2b8`, container `hood-backfill`, prefix `v1/`, Germany West Central |
| Coverage | Blocks 0 to 120,626,215 (2026-11-22 12:25 UTC). 121 folders of 1,000,000 blocks, 6,417 files per dataset, 141.97 GB |
| Format | Parquet, zstd, one row group per file, sorted by block. Per-file sha256 in a manifest that says `complete: true` |
| `blocks` | 6 columns: number, hash, parent hash, gas used, timestamp, base fee. No L1 block number |
| `transactions` | 14 columns, **all transactions**, with real receipt fields (gas used, status, created contract) and the 4-byte selector. **No calldata** |
| `logs` | 10 columns. **A selection**: every log of 49 launchpad contracts and of the v4 pool manager, 29 launchpad topics, v2 and v3 swap, mint, burn, sync and creation events, and every ERC-20 and ERC-721 Transfer |
| Producer | Scripts (`selection.py`, `downloader.py`, `manifest.py`, `validate.py`) reading Envio HyperSync. **Not in any repo and not on this machine.** The operator is UNKNOWN |
| Can it be extended? | Probably. The handoff describes `downloader.py --from/--to`, and the same tool is writing Base and BSC data into the same container today |
| Protection | LRS, no soft delete, no versioning, no immutability, no lifecycle policy. The resource group is `wbf-backfill-rg`, which an earlier project's cleanup step deleted with `az group delete` |
| Gap to the chain head | 1,655,282 blocks at 2026-11-24 14:08 UTC, growing about 824,000 blocks a day |
| A fact to check | About 70% of transactions in one sampled file have status 0. Probably failed bot transactions, but it should be spot-checked against the RPC before status is relied on |

What it cannot serve: any log outside the selection, any decoder that needs calldata, native ETH transfers inside transactions (no traces), and anything that needs a contract call (decimals, reserves).

---

## 8. Deployment state

| Item | Fact | Label |
|---|---|---|
| Production | No manifest, workflow or script for this lane under the production directories. A deployment made by hand, or settings inside encrypted secrets, cannot be ruled out from git | CODE |
| Testing | `k8s/testing/evm/`: ClickHouse 25.3.8, `evm-indexer`, `evm-api`, and now an `evm-fold` Deployment that every tenant deploy would apply | CODE |
| Image | `evm-fold` has no image target of its own. It ships inside the `evm-indexer` image | CODE |
| Test databases | `robinhood` (the full chain to block 120,626,215, plus about 6,000 live blocks), `robinhood_seq`, and scratch databases, on a 256 GiB disk | MEASURED on 2026-11-24 before the cluster was stopped |
| Cluster | Stopped since 2026-11-24 13:20 UTC. The data is on a persistent disk and was not verified after the stop | MEASURED |

---

## 9. Target architecture

```
 chain (paid RPC: all logs, full transactions, receipts)
    |
    v
 evm-fold (one writer)
    1. fetch a fixed 20-block window; check the hash chain
    2. write RAW rows (all logs, full transactions with calldata and receipts)     <- durable, same commit
    3. decode -> price -> update state -> write normalized rows and state
    4. checkpoint
    5. publish live frames (from memory)
    |
    +--> ClickHouse `robinhood`: raw hot tail + normalized tables + state + views
    |          |
    |          +--> export job: sealed, finalized 10,000-block segments -> Parquet in Blob
    |                 verify -> manifest -> only then drop the raw partition
    |
    +--> enrichment worker -> token_meta, images          (RPC calls; not replayable)

 Blob archive (v1 history + v2 segments)  --replay-->  same decoders  -->  rebuilt or corrected tables

 evm-api and st-api read `robinhood` only.
```

How this differs from today, and why each difference is needed:

| Target element | Exists today? | Why |
|---|---|---|
| Raw capture of all logs and full transactions | Partly: fetched, then mostly dropped | A decoder added later cannot replay what was never kept |
| Raw data in Blob, with a manifest | No | It is the only way to rebuild without a provider |
| Automatic reorganisation repair | No | A halt that needs an operator is an outage |
| Metadata and image enrichment | No | Nothing can be displayed without decimals and names |
| Live publisher | No | The chart's live edge and the tape depend on it |
| Readers on the new schema | No | The whole point |
| Replay of a range or a venue into a live database | No | Decoder fixes must not need a full rebuild |

The raw archive design, with its alternatives and trade-offs, is in `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md`. One decision in it needs the owner: whether Blob must hold a window's raw data **before** that window is committed, or within a bounded time after. The design recommends the second and says what the first would cost.

---

## 10. What is working, what is broken, what is missing

| Working (with evidence) | |
|---|---|
| Decoding and loading the whole history into the new schema | 403,897,664 trades; state equals a recount for 1,801,687 of 1,801,687 traded tokens (RECONCILED, `05-ft1-test-results.md`) |
| The read path at full size | Every user-facing read under 100 ms on the busiest token (MEASURED) |
| Insert tokens on `trades`, its view targets, `balances`, `token_events`, the raw tables and `checkpoints` | TESTED on 25.3.8 |
| Following the chain head | About 2 seconds behind, in a quiet period, for hours (MEASURED) |
| The parallel backfill | About 2 hours for the chain; equal to the sequential path on the range compared (RECONCILED) |

| Broken or unsafe | |
|---|---|
| D1 to D6 in section 5 | |
| Live boot on the full registry within the deployed memory limit | D9 |
| Catch-up on the public RPC | 6.5 to 8.5 blocks a second against about 10 produced (MEASURED) |

| Missing | |
|---|---|
| Raw archival to Blob, export, retention | |
| Calldata, all logs, real receipt fields in raw data | |
| `token_meta`, `quote_assets`, `cohort_members` writers; image upload | |
| Reorganisation repair; finality check; metrics and alerts | |
| Range and venue replay; decoder versions; single-writer guard | |
| Live publisher | |
| Every reader: `evm-api`, `st-api`, frontend changes | |
| Liquidity for v2 (validated), v3 and v4; launch decoders beyond Pons and Flap | |

---

## 11. Not determined

| Unknown | What would settle it |
|---|---|
| Whether a production deployment exists outside git | Ask the owner; inspect the production cluster read-only |
| How many logs a block has in total against how many are selected, and how large calldata is | Sample 10,000 blocks from the RPC; or read `sum(log_count)` against `count()` of `raw_logs` in the live test database once the cluster is up |
| Whether the live selection drops events the archive kept | Compare the two lists address by address; replay one archive folder with the live rule switched on and diff |
| Whether pool naming really breaks trade routing | Compare `pools.venue` between `pulse_evm` and `robinhood` for pools in both |
| Whether ClickHouse can write Parquet to Blob with a SAS on this version | One test INSERT into a scratch container |
| Blob write latency from the cluster | Measure it |
| The 70% status-0 sample | Check 50 of those hashes against the RPC |
| Who operates the archive tool, on which Envio plan | Ask |
| Behaviour of everything on ClickHouse 24.8 | Re-run the tests there, or decide the lane runs on its own newer server |
