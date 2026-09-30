# A. INGESTION PIPELINE (exact)

Source of truth: solana-terminal at `origin/main` = `99a7270df` (read-only extract). Every claim is `path:line` in that tree. Prior evidence docs (`audit-ingestion.md`, `audit-readpath.md`) were used only as a map; each reused claim is marked **verified** or **differs**. `UNKNOWN` = not determinable from code.

## A.1 gRPC subscription (LaserStream, stream A)

### Commitment level requested
- Default commitment is `Processed`: `crates/st-indexer/src/laser.rs:1006-1010` (`DEFAULT_PUMP_COMMITMENT = CommitmentLevel::Processed`, doc: "confirmed/finalized add ~1-13s of uniform delivery lag").
- Env override `ST_PUMP_COMMITMENT` (`processed|confirmed|finalized`, else default): parser `laser.rs:1015-1021`; read in the daemon at `crates/st-indexer/src/bin/st-indexerd.rs:5788-5792`, and in the standalone tee source at `crates/st-indexer/src/bin/tee_source.rs:45-47`.
- The daemon has a guard that reports "ST_PUMP_COMMITMENT is not processed" as a reason (`bin/st-indexerd.rs:6803-6806`) - i.e. some feature is disabled unless commitment is `processed` (see A.1.5 below for the exact guard).
- Prod manifest `k8s/frankfurt/apps/st-indexerd.yaml` does NOT set `ST_PUMP_COMMITMENT` (grep of the env block; see A.3.1 table) => prod runs `Processed`.
- The request is built ONLY by `build_stream_a_request` (`laser.rs:1873-1966`): `commitment: Some(commitment as i32)` at `laser.rs:1923-1926`.

### Filters in the SubscribeRequest
`laser.rs:1913-1966`:
- ONE `transactions` filter (`PUMP_FUN_FILTER_NAME`) with `vote: Some(false)`, `failed: Some(false)`, `account_include` = venue programs + dynamic sets (CPMM pools, tracked wallets, bot wallets, quote mints) - `laser.rs:1913-1921`.
- `blocks_meta` filter (always unless `minimal_filters`) - `laser.rs:1928-1934`. BlockMeta is used for block timestamps and as the live-edge/lag signal (`laser.rs:2450-2456`).
- `accounts` filters: Pyth SOL/USD account (optional) and venue `program_data` (program-upgrade watch) - `laser.rs:1936-1962`.
- **NO `slots` filter (`SubscribeRequestFilterSlots`) anywhere.** `grep -rn SubscribeRequestFilterSlots crates/` returns nothing; the import list at `laser.rs:21` brings `SubscribeRequestFilterAccounts/BlocksMeta/Transactions` only. Therefore the indexer NEVER receives `SubscribeUpdate::Slot` (SlotStatus Processed/Confirmed/Finalized) frames on stream A. The only reference to `UpdateOneof::Slot` is the generic slot extractor `update_slot()` at `laser.rs:2434-2443` (and a test stub in `stream_latency.rs:314`); no handler arm consumes a slot-status update.
- `from_slot` is set only by `build_replay_request` (`laser.rs:1993-1997`, heal lane) and `with_from_slot` (`laser.rs:2011-2014`, PR-06b resume).

### Confirmed / finalized watermark tracking
- There is NO confirmed-slot or finalized-slot watermark learnt from the stream. `PersistFrontier::confirmed_slot` (`crates/st-indexer/src/persistence/clickhouse.rs:4701-4703`) is a misnomer: per `live_frontier.rs:37` it is "the max slot of any trade ... flushed" (the writer's committed frontier), i.e. a *persisted-to-ClickHouse* slot, not a chain commitment level.
- The chain head used by resume is `getSlot` at `processed` commitment (`crates/st-indexer/src/resume.rs:705`, `resume.rs:812-825`). `seven_day_backfill.rs:4207-4214` uses `getSlot` at `confirmed` but only for the 7-day backfill tip, not for fork judgment.

### The "finalized replay" / J7 phantom judgment
File `crates/st-indexer/src/recount.rs`:
- Purpose (`recount.rs:1-45`): J7 = daily finalized recount; picks ONE random past hour, replays it through a short-lived secondary LaserStream subscription in COUNT-ONLY mode, diffs per slot against `pulse.trades`. A `(slot, signature)` we hold that the finalized replay never delivered = "processed-fork PHANTOM: a row from an abandoned fork that nothing removes today (a ReplacingMergeTree cannot dedup a unique WRONG row)" => `phantom_finalized` break row (`recount.rs:33-40`).
- **How it "learns finalized"**: it does NOT subscribe at `Finalized`. `gap_heal::count_only_replay` builds the replay with `laser::build_replay_request(CommitmentLevel::Processed, r.from)` (`crates/st-indexer/src/gap_heal.rs:4647-4651`) and relies on the provider behaviour "beyond ~20 min it serves finalized data" (`gap_heal.rs:4647-4649`, `laser.rs:1988-1991`, `recount.rs:29-30`). The sampler therefore only draws hours in `[now-24h, now-1h]` (`SAMPLE_MIN_LAG_HOURS = 1`, `SAMPLE_MAX_LAG_HOURS = 24`, `recount.rs:125-130`; `sample_hour_start` `recount.rs:443-461`). The "finalized" property is an assumption about Helius replay semantics, not a commitment level asserted in the request.
- Schedule/scope: one pass per day at 05:00 UTC (`DAILY_HOUR_UTC_DEFAULT = 5`, `recount.rs:114`), `ST_RECOUNT_HOURS_PER_DAY` default 1 (`recount.rs:117`), master switch `ST_RECOUNT` default ON (`recount.rs:82-84`). Needs `CLICKHOUSE_URL` + `HELIUS_API_KEY` (`recount.rs:89-91`).
- Band: derived from our OWN rows for the hour (`slot_band_sql`) padded by 64 slots, capped at 20,000 slots (`recount.rs:134-141`). Row-count leg covers the whole band; the **phantom leg covers only the first 300 slots** of the band (`PHANTOM_SLOTS = 300`, `recount.rs:148`; `recount_pass` `recount.rs:836-840`). Replay wall clock cap 1800 s (`recount.rs:131`).
- Outcome (`recount_pass`, `recount.rs:768-901`): missing rows => `recount_delta` break + `gap_heal::enqueue_targeted_reingest(from,to,"j7_recount")` (probe-filtered, fail-closed lane, `recount.rs:873-886`); phantoms => `phantom_finalized` break rows written to the `ingest_breaks` table (`write_breaks`, `recount.rs:862-866`) and metrics `record_recount_phantom_rows` / `record_recount_missing_rows` / `record_recount_pass` (`recount.rs:888-890`). **No tombstone, DELETE, or purge of phantom rows exists**: `recount.rs:41-45` "The phantom rate is the measurement the reserved slot-status purge waits on: only a materially nonzero rate justifies building it." Failure of the phantom leg does not fail the pass (`recount.rs:850-858`).
- `consistency_jobs.rs:1101` confirms: "J7's phantom check (`recount::fold_phantoms`) judges only slots a finalized replay reached".
- `fold_phantoms` (`recount.rs:403-437`): a landed signature is a phantom iff it is in neither `rc.signatures` nor `rc.dust_signatures` of the replay count for that slot; slots the replay did not reach are skipped.

### Processed->confirmed lag metric
- NONE. There is no metric of processed->confirmed or processed->finalized lag: `grep -rn "confirmed_lag|finalized_lag|commitment_lag|processed_to" crates/st-common/src/metrics.rs` is empty. The lag metrics that exist are wire/ingest lag (BlockMeta-derived live-edge lag, `laser.rs:2450-2456`) and queue-wait, not commitment lag. UNKNOWN whether Helius exposes such a signal on the tee; the code does not compute one.
