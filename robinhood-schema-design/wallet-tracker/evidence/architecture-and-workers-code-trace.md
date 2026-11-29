# Wallet Tracker: architecture and worker behaviour, traced from the code

Read-only code research. No production access. All line numbers are at deployed commit `7541a10fc9` of `solana-terminal`, read from git objects (a `git archive` of `crates/`, `docs/`, `k8s/frankfurt`, `scripts/clickhouse` into a scratch folder; the shared clone was not touched).

Path shorthands used below:

| Short | Meaning |
|---|---|
| `S/` | `crates/st-wallet-tracker/src/service/` |
| `C/` | `crates/st-wallet-tracker/src/core/` |
| `K/` | `k8s/frankfurt/apps/` |
| `API/` | `crates/st-api/src/` |
| `DOC` | `docs/architecture/st-wallet-tracker.md` |

Conventions: INFERRED marks a conclusion I reached by reading, not a line that says it. "Prod value" is the value in the manifest at this commit. A ConfigMap (`st-wallet-tracker-flags`) can override some switches at run time and is not in the repo (see "Could not determine").

The binary is one crate run in four roles by `WT_ROLE` (`S/run.rs:114-136`): `writer`, `api`, `walker`, plus the `schema` init container and the one-hour `probe` job. Prod runs three Deployments:

| Deployment | Manifest | Replicas | Strategy | Resources (limit) | ClickHouse identity |
|---|---|---|---|---|---|
| `st-wallet-tracker` (writer) | `K/st-wallet-tracker.yaml:132-134` | 1 | Recreate | cpu 2, mem 3Gi (`:312-313`) | `wt_live` (writes), `wt_api` (reader password for the legacy reader) |
| `st-wallet-tracker-walker` | `K/st-wallet-tracker-walker.yaml:132-134` | 2 | Recreate | cpu 1, mem 2048Mi (`:339-340`) | `wt_walker` (lane `walker`), live password also present |
| `st-wallet-tracker-api` | `K/st-wallet-tracker-api.yaml:83-85` | 2 | RollingUpdate (maxSurge 1, maxUnavailable 0) | cpu 1, mem 4Gi (`:194-195`) | `wt_api` only (cannot insert) |

---

# Part 1. End-to-end lifecycle

## 1.1 Where tracking begins

A wallet is "tracked" in two senses. It is armed on the live stream (W1 or W2), and it is walked for history. The two are fed by different triggers.

### Triggers

| # | Trigger | Service and entry point | What it writes | Stream effect |
|---|---|---|---|---|
| 1 | User adds a tracker | st-api `add_tracker`, `API/routes/trackers.rs:1931` -> `WalletTracker::add` | Shared Postgres `tracked_wallets` (st-api repo `PgTrackedWalletRepo`); Redis PUBLISH `wallets:control` `{"action":"add","wallet":..}` (`API/wallet_tracker.rs:744-757`, channel `:71`) | Writer arms it (1.1 below) |
| 2 | Same add also queues a tracker prewarm | `tokio::spawn(prewarm_on_add)`, `API/routes/trackers.rs:1955-1971`, `API/routes/wallet_tracker_proxy.rs:681` -> tracker `POST /v1/wallets/solana/{addr}/prewarm` | Tracker own Postgres: `walk_job` (kind `initial` or `arm_bridge`, `requested_by = prewarm:<salted user hash>`), `wallet_visit`, `budget_day` rows; Redis `wt:fill:{chain}:{wallet}` | None (walk only) |
| 3 | Bulk import | `import_trackers`, `API/routes/trackers.rs:2654` (comment `:2650`: one transaction, one `wallets:control` add per new wallet). Cap 500 tracked per user (`API/wallet_tracker.rs:69`) | `tracked_wallets` rows, control adds | Writer arms them |
| 4 | Copy-trade leader | st-copytrade `engine.rs:45,111-125` publishes `wallets:control` add; the row lives in `copy_targets` | `copy_targets` (shared PG) | W1 via `membership_w1` (`S/store/pg_queries.rs:162-172`), plus `membership_copy_leaders` (`:177`) for copy arming |
| 5 | Own and bot wallets | Rows in `privy_wallets` and `bot_wallets` (other services) | none by the tracker | W2 via `membership_w2` (`S/store/pg_queries.rs:187-195`), every state, retired included |
| 6 | Pinned KOL and pins-only list | Embedded files `crates/st-wallet-tracker/data/kol_wallets.txt` (283 wallets) and `pinned_wallets.txt` (5,188 wallets), loaded by `S/history/kol.rs:610` `writer_pins_from_lookup` | none | Armed on W1 at all times, never shed (`S/membership.rs` header, "Pinned wallets") |
| 7 | Prewarm on paste or scan dialog | `POST /wallets/{addr}/tracker/prewarm` (`API/router.rs:1581`), legacy `POST /wallets/{addr}/prewarm` (`API/router.rs:1555`, `API/routes/wallet_ledger.rs:94`) | same as row 2 | None |
| 8 | Arm intake | Walker loop `S/walker.rs:1934-1998` reads `armed_log` and queues `arm_bridge` jobs | `walk_job` | None |

Shared Postgres is read-only for the tracker: role `wt_shared_ro`, six tables `tracked_wallets, copy_targets, privy_wallets, bot_wallets, sol_usd_minute, sol_usd_hourly` (`S/store/pg_queries.rs:140-150`). Statement timeout 2 s on the role, 5 s client bound (`S/membership.rs:95`).

The two membership statements, verbatim (`S/store/pg_queries.rs:163-168` and `:188-193`):

```
SELECT wallet FROM tracked_wallets WHERE enabled = TRUE UNION SELECT target_wallet FROM copy_targets WHERE enabled = TRUE LIMIT $1
SELECT address FROM privy_wallets WHERE address <> '' UNION SELECT address FROM bot_wallets LIMIT $1
```

### How the writer learns about a newly armed wallet

Two paths, both into one state machine `MembershipTracker` (`S/membership.rs`):

1. Fast path, at-most-once: the writer SUBSCRIBEs to Redis `wallets:control` (`spawn_control_listener`, `S/membership.rs:981`, started at `S/run.rs:653`). A message goes on an unbounded channel to the pipeline (`on_control`, `S/pipeline.rs:2557`). `MembershipTracker::on_control` (`S/membership.rs:496-531`) adds the wallet to the W1 desired set unless it is pinned, already on W2, or the lane is at its cap (`WT_MAX_WALLETS_PER_CONN`, default 50,000, `S/source/filter.rs:43`). Removes are ignored on purpose and left to the next read.
2. Healing path: a Postgres read every `WT_MEMBERSHIP_POLL_SECS` (30 s, `S/config.rs:213`) in a reader task (`S/pipeline.rs:1062-1075`), first read bounded by `FIRST_MEMBERSHIP_READ` 10 s (`S/pipeline.rs:144`). A shrink of more than max(50, 20 percent) of a lane, or to empty, is held until three identical snapshots confirm it (`guard_shrink`, `S/membership.rs:154`, constants `:82-87`).

Then the change is debounced (`WT_FILTER_DEBOUNCE_MS` 2,000, `S/config.rs:214`, `DEBOUNCE_MAX_WAIT_WINDOWS` 5) and `apply_due_filters` (`S/pipeline.rs:2564`) sends one full-replacement subscribe request through `TxSource::apply_wallets`. On success `write_armed` (`S/pipeline.rs:2631`) writes `armed_log` rows (`arm`, `disarm`, `shed`) at the lane's last seen slot or cursor, through the batcher on the archive cadence. A lane that has not yet proven where its subscription began holds the rows until it has, and never stamps height 0 (`S/pipeline.rs:1112-1123`).

ClickHouse state the writer keeps about armed wallets: `wallet_tracker.armed_log` (append only, read back as `argMax` per wallet and lane, `ARMED_SET`, `S/store/ch_queries.rs:965`) and `wallet_tracker.watermarks` (lane cursors `w1.confirmed`, `w2.confirmed`, `<lane>.confirmed_block_ms`, `finalized`, spend watermarks; names `S/writer.rs:145-157`). A cold boot with Supabase down is seeded from `armed_log` (`MembershipTracker::boot_from_armed`, `S/membership.rs:409`).

## 1.2 How transactions are consumed

### Live stream

| Item | Value | Where |
|---|---|---|
| Provider | Helius LaserStream SDK (`helius-laserstream` 0.4.1), or a non-Helius Yellowstone gRPC provider when `YELLOWSTONE_GRPC_ENDPOINT` and `YELLOWSTONE_GRPC_X_TOKEN` are both set (stream then bills no bytes). Prod: `WT_SOURCE=laserstream` (`K/st-wallet-tracker.yaml`, source pinned), both Yellowstone secrets declared optional (`:279-290`), `WT_REQUIRE_YELLOWSTONE` not set. Which provider is live depends on secret values. | `S/config.rs:79-91,1021`; `S/source/laserstream.rs:1-60` |
| Lanes | W1 = tracked wallets, `failed = false`. W2 = own and bot wallets, failed transactions too, plus one accounts filter on the Pyth SOL/USD price account. W3 (token-program inflow) is off (`WT_LANE_W3` unset). | `S/source/filter.rs:1-17,116-118` |
| Commitment | PROCESSED, `vote = false`, `token_accounts = BALANCE_CHANGED`; slots filter with `filter_by_commitment = false` and `interslot_updates = true` so DEAD arrives; `blocks_meta` filter | `S/source/filter.rs:109-127` |
| One task per lane | supervised subscription; `LaneLimits`: silence 60 s, queue 64 MiB, resume under 16 MiB, poll 100 ms | `S/source/laserstream.rs:446-466` |
| Source -> pipeline channel | unbounded; bound is bytes: past `queue_max_bytes` (64 MiB) the lane closes its subscription instead of back-pressuring, and resubscribes from last delivered slot minus 64 once it drains | `S/source/laserstream.rs:1288`, `:1591` |
| Stream budget | `WT_STREAM_DAILY_CREDIT_CAP` prod `1000000000` (effectively off); default 600,000. 19.1 credits per MB on LaserStream, 0 on Yellowstone | `K/st-wallet-tracker.yaml:206`; `S/config.rs:202,488-491` |

Buffering until confirmed (`C/finality.rs`, pure state machine):

- A transaction frame waits in RAM per slot. It is PROMOTED (written) only when its slot, or a descendant, is CONFIRMED. A DEAD slot retracts it and nothing was stored.
- FINALIZED statuses place pending and confirmed slots against the finalized chain; an off-chain slot is retracted, or a signature check (`getSignatureStatuses`) or `getBlocks` question goes to the paid RPC task (`S/pipeline.rs:2377-2520`, `S/finality_rpc.rs`).
- Bounds: `WT_PENDING_MAX_SLOTS` 1,500, `WT_PENDING_MAX_BYTES` 64 MiB (`S/config.rs:215-216`), rings 20,000 slots (`S/config.rs:217`), unresolved pending slot given up 750 slots past the finalized root with a `finality_unresolved` gap row (`C/finality.rs:123`, `S/pipeline.rs:2660`). Provisional frames go to the "hot" sink, never to the ledger.

Disconnect and gap handling (`S/source/laserstream.rs:1-60`, `S/pipeline.rs:1978-2080`):

- Resubscribe from last seen slot minus 64 (`RESUME_REWIND_SLOTS`, `:104`), backoff 1 s doubling to 30 s (`:122-124`). SDK retries hidden inside a run are cut to 3 attempts (`CONNECT_ATTEMPTS_PER_RUN`).
- A refused `from_slot` (provider text "older than the oldest available slot", or Shyft's InvalidArgument text) becomes `ReplayRefused` and a `replay_window_exceeded` row in `gap_log` from the refused slot to the slot that proves the head subscription's start (`HEAD_START_PROOF_SLOTS` 150, `S/pipeline.rs:142`). Code comment: Shyft keeps about 150 slots (about 60 s) of replay, Helius about 48 h (`laserstream.rs:41-60`). INFERRED: on Yellowstone/Shyft a writer downtime over about 60 s opens a lane-wide hole.
- An undecodable frame becomes a decode-hole run; one ranged `decode_hole` gap row is written when the run closes and the cursor stays below it until then.
- Finality buffer overflow, or the 200,000-row ClickHouse buffer cap: both lanes close, `getBlocks` is asked over the dropped window (wait up to 30 s, `OVERFLOW_WINDOW_WAIT_MS`), and each lane resumes from its cursor minus 64, backing off 1 s doubling to 5 min while no durable cursor moved (`S/pipeline.rs:130-134`, `plan_resume :2016`).

### History path (walker)

| Item | Value | Where |
|---|---|---|
| Provider call | Helius-shaped `getTransactionsForAddress` (gTFA) at `HISTORY_RPC_URL`; if unset, the Helius URL built from `HELIUS_API_KEY`. After the Shyft move (TRE-9999) the manifest wires `HISTORY_RPC_URL` from secret key `WT_HISTORY_RPC_URL` (QuickNode per code comments). Standard RPC `ST_RPC_URL` (Shyft per comments) for `getSlot`, signature and block checks, mint account reads. | `S/history/gtfa.rs:1-90`; `K/st-wallet-tracker-walker.yaml:310-314`; `S/config.rs:93-98` |
| Request shape | `transactionDetails: full`, `encoding: json`, `commitment: confirmed`, `limit` up to 1,000 (`MAX_PAGE_LIMIT`), `filters.status` succeeded on W1 and any on W2, `tokenAccounts: balanceChanged`, `sortOrder` always sent, continuation by `paginationToken` only | `S/history/gtfa.rs:91-101` and header |
| Paging | Head lane: descending pages of up to 1,000. If a continuation exists and lanes > 1: one-row ascending oldest-slot probe, then slot-window lanes walked concurrently (`WT_WALK_LANES`, prod 4, default 8). A closed range's top is clamped to `getSlot(confirmed)` first (1 credit), and a segment above it ends the run as `ProviderBehind` | `S/history/walk.rs:1-58`, `S/history/mod.rs:190` |
| Spans | `coverage_span` rows written per lane every `checkpoint_pages` pages (10, `S/history/mod.rs:212`) and at lane end | `S/history/walk.rs:20-35` |
| Client | max in flight `DEFAULT_MAX_IN_FLIGHT` 16 (`S/history/gtfa.rs:108`); request timeout 60 s, 3 retries, base backoff 500 ms doubling with up to half again of jitter (`:608-624`, `:826-834`); `HISTORY_RPC_MAX_RPS` paces every attempt: walker 20, writer 4 (`K/...walker.yaml:314`, `K/st-wallet-tracker.yaml:298`) | |
| Credits | Helius price: 10 credits per 100 full transactions returned, minimum 10 per request, 1 per `getSlot`. A flat per-call price when `WT_GTFA_CREDITS_PER_CALL` and `WT_RPC_CREDITS_PER_CALL` are set (QuickNode 120 and 30 per header comment). A failed response is free. | `S/history/gtfa.rs:70-90,310-330` |
| Budgets | Postgres `budget_day` rows `(day, lane, scope)`; lanes `walk`, `heal`, `parity`; scopes `fleet`, `user_add`, salted user hash, `kol_feeder`, `user_followup`, `user_followup_live`, `prewarm_tail` (`S/history/pg.rs:442-450`, `S/history/tail_budget.rs:40-47`). Prod: `WT_WALK_DAILY_CREDITS` 1,000,000, `WT_HEAL_DAILY_CREDITS` 0 (unlimited), `WT_KOL_DAILY_CREDITS` 100,000,000, API pods `WT_TAIL_DAILY_CREDITS` 300,000, `WT_WALK_USER_NEW_WALLETS_PER_DAY` 1,000,000 | `K/...walker.yaml:219,260,264`; `K/...api.yaml:123,133` |

Job kinds (`walk_job.kind`, `S/history/pg.rs:770`): `initial`, `arm_bridge`, `tail`, `heal`, `rederive`. Who queues them:

| Producer | Kinds | Priority | Where |
|---|---|---|---|
| Prewarm tail (a user is waiting) | `tail` | 45 | `S/history/intake.rs:102` |
| KOL feeder | `initial`, `tail` | 40 | `S/history/kol.rs:77` |
| Prewarm of a new wallet | `initial`, `arm_bridge` | 30 | `S/history/intake.rs:85` |
| Heal reconciler | `heal` | 25 | `S/history/heal.rs:89` |
| Arm intake, tracked (W1) | `arm_bridge` | 20 | `S/history/intake.rs:104` |
| Arm intake, money (W2) | `arm_bridge` | 10 | `S/history/intake.rs:115` |
| User-wallet follow-up | `tail`, `initial` | 5 (initial 4) | `S/history/followup.rs:95,98` |
| Rederive sweep | `rederive` | 1 | `S/history/rederive_sweep.rs:79` |
| Writer refusals, card seed sweep, API cold reads | not walk jobs: rows in `wallet_rebuild_request` | n/a | `S/rebuild_request.rs`, `S/card_seed.rs`, `S/read_ask.rs` |

## 1.3 How a transaction is parsed

1. Normalize to one struct `SvmTx` (`C/svm/tx.rs:18`, `NORM_VERSION` 1, `C/svm/tx.rs:14`). Two transports, one raw-instruction decoder: stream protobuf frames go through `S/source/convert.rs` (the frame's `meta.err` bincode is decoded to the RPC's JSON), history items through `svm_tx_from_rpc_json` (`C/svm/json.rs:323`). A frame carries no block time; it is `None` until the slot's `blocks_meta` supplies it, or it is interpolated from a near anchor (`S/pipeline.rs:465-530`, `SLOT_MS_ESTIMATE` 267, `MAX_INTERPOLATION_SLOTS` 1,500).
2. Candidate wallets: armed wallets of the lane that appear in the account keys or token owners (`candidate_wallets`, `S/pipeline.rs:532`).
3. Prune: `is_reference_only` (`C/svm/prune.rs:22`) drops a transaction that only references the wallet (metered per lane).
4. Decompose per (transaction, wallet) pair: `decompose_with_diag` (`C/svm/decompose.rs:62`) gives one `LedgerTx` (the `wallet_tx` row) and N `LedgerLeg` rows. `PARSER_VERSION` = 13 (`C/model.rs:224`). Then `check_shape` and `check_decomposition` (`S/pipeline.rs:424-436`) so a pair that could never be inserted is quarantined instead of blocking a batch.
5. Classification: `TxClass` unknown, trade, token_swap, transfer, airdrop, fee_only, failed, conversion, lp, mint_burn; `venue`, `programs`, 64-bit `flags` (`schema/clickhouse/0001_init.sql`, `wallet_tx` DDL).
6. Valuation. The ledger rows are native: lamport identity plus per-leg raw deltas and a measured counter-value (`value_asset`, `value_raw`, `value_src`). INFERRED from `S/events/hot.rs` header ("The writer has no rate book ... native amounts are exact, USD is unknown") plus `S/rates_ch.rs` (TRE-9018: the writer computes card USD at write time from its own rate book). USD is applied at fold time:

| Input | Source | Where |
|---|---|---|
| SOL/USD ladder | own Pyth minute close (W2 account updates -> `MinuteAgg` -> `sol_usd_minute` rows in ClickHouse), then shared Postgres minute, then hourly, then nearby hour, then live rung | `S/rates_pg.rs:1-60`; `C/oracle.rs:370`; `S/pipeline.rs:1727-1815` |
| Live SOL/USD | Redis `price:SOL_USD` GET every 5 s (`LIVE_REFRESH_MS`), plus Redis channel `price:updates` push (wSOL only), used while at most 60 s old | `S/rates_pg.rs:82,102,105,110` |
| Token marks | Redis hash `registry:snapshot` (written by st-indexerd about every second), HMGET in chunks; then ClickHouse `pulse.candles_1m*` ladder; then Jupiter Price API v3 (`JUPITER_API_KEY`; keyless `lite-api.jup.ag` otherwise; at most 50 ids per call, in flight per process default 8, prod walker 4; priced answer cached 10 min, miss 6 h) | `S/marks_redis.rs:62`; `S/marks_fallback.rs:1-60` |
| Quoted trades for paired swaps | ClickHouse `pulse.trades` by (slot, signature), 50 keys per read | `S/store/ch.rs:1485` |

7. Quarantine: any refusal that is a data problem (`StageErrorCode::quarantine_reason`) becomes a `QuarantineRecord` and waits for finality exactly like a row (`S/pipeline.rs:1580-1600`). A confirmed slot the finalized chain does not contain gets evidence rows (`ConfirmedOrphan`). A signature seen at a second height within 48 h is quarantined `sig_height_conflict` by the I7 guard (`S/writer.rs:159-161`, 3,000,000 signatures kept in RAM).

## 1.4 How rows are written to ClickHouse

Stream path (`S/writer.rs` `Batcher`, pure; `spawn_writer_observed` is the IO adapter, `:1067`):

| Table(s) | Cadence | Constant (prod = default unless noted) |
|---|---|---|
| `legs` + `wallet_tx` (one insert, legs first) | `WT_FLUSH_MAX_MS` 1,000 or `WT_FLUSH_MAX_ROWS` 10,000, whichever first | `S/config.rs:218-219`; `S/writer.rs:185-187` |
| `raw_tx`, `slot_log`, `armed_log`, `quarantine`, `sol_usd_minute` | `WT_ARCHIVE_FLUSH_MS` 5,000, one insert per table | `S/config.rs:221` |
| `gap_log` | at once; also gates every cursor that would pass it | `S/writer.rs` header |
| lane cursor (`watermarks`) | at most one write per lane per `cursor_every_ms` (= flush_max_ms, 1,000); value = min(lowest unresolved - 1, every unacked row's height - 1) | `S/writer.rs:176,208,954` |
| buffer cap | `WT_CH_BUFFER_MAX_ROWS` 200,000 rows buffered or in flight stops promotion; resumes at half and nothing failing | `S/config.rs:220`; `S/writer.rs:182-196` |
| failed batch | resent with the SAME rows under a new batch id after 250 ms doubling to 30 s | `S/writer.rs:193-194` |

Insert order inside `insert_batch` (`S/store/ch.rs:27-37`): `gap_log`, whole-transaction tombstones, `legs`, leg tombstones, `wallet_tx`, then the archive tables. Tombstone rows are built after reading the stored rows named by the batch with `FINAL` (`S/store/ch.rs:789`).

Insert mechanics:

- Synchronous `INSERT` of RowBinary with LZ4; no `async_insert` anywhere in the crate (grep finds none). Client timeouts: send 10 s, end 30 s (`S/store/ch.rs:138-147`).
- Token tables carry `insert_deduplicate = 1` and `insert_deduplication_token` = SHA-256 of the rows' content (`S/store/ch_queries.rs:230-251`, prefix `wt1-`). Token tables: `legs`, `wallet_tx`, both tombstone inserts, `slot_log`, `gap_log`, `armed_log`, `quarantine`, `pos_ckpt` (`:1398-1520`). No token: `raw_tx`, `sol_usd_minute`, `watermarks`, `writer_epochs`, `schema_log` (replace by key, read with `FINAL`). Tables keep the block ids of their last 1,000 inserts (`non_replicated_deduplication_window = 1000`, DDL in `0001_init.sql`).
- Ledger tables are `ReplacingMergeTree(ver, is_deleted)`, `PARTITION BY chain`, `ORDER BY (chain, wallet, height, signature)` (`legs` adds `asset`), `index_granularity = 2048` (`0001_init.sql`).
- One sequential writer task performs every job in order; its job channel and report channel are unbounded (`S/writer.rs:1077-1078`). The only backpressure is the buffer cap above.
- Lane permits: `WT_CH_LIVE_PERMITS` 8, wait 5 s (`S/config.rs:184-186`); server profile `wt_live` allows 11 concurrent queries, 30 s, 1 GB (`scripts/clickhouse/wt-ch-users.sh:102-111`).

Walker path: pages go through `LedgerSink` (same decomposition checks, raw_tx archive, quarantine, spans, gap_log) into `WalkBatcher` group insert with `FlushLimits` rows `WT_CH_WALKER_FLUSH_ROWS` (prod 10,000, default 50,000) and `WT_CH_WALKER_FLUSH_MS` 10,000 (`S/walker.rs` `WalkerSettings::from_config`, `S/config.rs:190-191`). Every walker read and write runs on the walker lane (`S/walker.rs:532` comment). A job's rows are acked before the coverage span that claims them is written; rows no checkpoint claimed are dropped at shutdown (`S/walker.rs:970-974`).

## 1.5 How history is processed (walker)

Queue: Postgres `walk_job` (own database `wallet_tracker`, role `wt_app`). Columns of note: `kind`, `from_height`, `to_height`, `priority`, `state` in (`queued`, `running`, `done`, `failed`, `budget_wait`), `attempts`, `credits_spent`, `requested_by`, `gap_id`, `head_at`, `not_before` (`migrations/20261006000001`, `...20261015`, `...20261119`).

| Step | Mechanism | Where |
|---|---|---|
| Enqueue | `INSERT ... ON CONFLICT (chain, address) WHERE state IN ('queued','running','budget_wait') DO NOTHING`. One active job per wallet of any kind (unique partial index `walk_job_one_active`). | `S/store/pg_queries.rs:420-431` |
| Claim | One transaction: `SELECT ... FROM walk_job WHERE state IN ('queued') AND (not_before IS NULL OR not_before <= now()) ORDER BY priority DESC, credits_spent, created_at LIMIT 1 FOR UPDATE SKIP LOCKED`, then `UPDATE ... state='running', attempts+1, head_at = COALESCE(head_at, now()) WHERE id=$1 AND state='queued'`. A row that fails to decode is failed in the same transaction. | `S/history/pg.rs:1141-1211`; `S/store/pg_queries.rs:587-627` |
| Order | highest priority, then fewest credits spent (TRE-8334, migration `20261104090001`), then oldest. `budget_wait` jobs are not claimable until woken. | same |
| Workers | `WT_WALK_CONCURRENCY` worker loops per pod (prod 2). Walks, heals and rederives share them. A worker idles 5 s when the queue is empty (`IDLE_POLL`), waits for the first armed snapshot, and stops claiming when the governor sets the walker gate to 0. | `S/walker.rs:951-953,1844-1888` |
| Run | `run_walk` (gTFA into the ledger, 240 s deadline `DEFAULT_DEADLINE_SECS`, `WT_WALK_DEADLINE_SECS`) or `run_rederive` (zero provider credits). | `S/walker.rs:1404,1491`; `S/history/mod.rs:198` |
| End | `JobEnd`: ProviderExhausted, Covered, Capped -> `done`; Deadline -> `queued` (resumes from spans); Budget -> `budget_wait`; DecodeHole, ProviderError, Store -> `failed`. `finish` guards `AND state = 'running'`. | `S/history/pg.rs:902-909`; `S/store/pg_queries.rs:634-643` |
| After `done` | `announce_ready`: queue the wallet on the in-process rebuild lane and `pg_notify('wt_ledger_ready', 'trigger:chain:address')` to every API pod. Note `Covered` (nothing new fetched) also counts as `done`. | `S/walker.rs:1823-1842`; `S/store/pg_queries.rs:661` |
| Heartbeat | every 60 s the upkeep touches this pod's running jobs; jobs untouched for 300 s are requeued (up to 100 per pass); `budget_wait` jobs woken once per UTC day (1,000 per statement); queue depth exported | `S/walker.rs:2012-2060`; `S/store/pg_queries.rs:810-868` |
| Limits | a job claimed more than `MAX_JOB_RUNS` 10,000 times is failed; user/operator rederive fails at its 4th run (`MAX_REDERIVE_RUNS` 4); sweep rederive runs once per claim | `S/walker.rs:134,138,1491-1620` |
| Writes | ClickHouse `raw_tx`, `wallet_tx`, `legs`, `quarantine`, `gap_log`; Postgres `coverage_span`, `budget_day`, `walk_job`, `gap` | |
| First card | the first run of an `initial` job writes a first card after the head page is acked, when the wallet holds at most 5,000 txs (`FIRST_CARD_MAX_TXS`); reads whole wallet (`wallet_rows`, `FINAL`) | `S/walker.rs:297-415` |

## 1.6 How summaries are calculated

| Piece | Entry point | Notes |
|---|---|---|
| Full fold (whole wallet in RAM) | `FoldFlight::fly` (`S/api/pnl.rs:1010`) reads `wallet_rows` then `FoldJob::run_into` on `spawn_blocking`; core in `C/fold/mod.rs` (`prepare_rows`, `plan_tx`, `fold_wallet`). `FOLD_VERSION` 16 (`C/fold/mod.rs:166`) | Used when the wallet's weight fits the fold row budget. Single flight per (chain, wallet, method, fold_version) per process (`S/fold_cache.rs:1522` `board_at`). |
| Paged fold | `FoldFlight::fly_paged` (`S/api/pnl.rs:892`) -> `PagedJob::run` (`S/api/paged_fold.rs`) | Chosen when `fold_weight(rows, legs)` exceeds the fold row budget (`S/api/pnl.rs:1011-1016`) or the warm-up says the wallet is above the whole cache. Pages are cut by `FOLD_PAGE_BOUNDS` (every `WT_FOLD_PAGE_TXS` = 20,000th height). Per page: size probe (2 counts), then the two page reads, then `PagedFold::push` on `spawn_blocking`. May cut to a card rollup when memory is short. The whole fold of a whale is not cached. |
| Hot per-trade advance (writer) | `HotBook` in `S/events/hot.rs`, fed by the events task `S/events/task.rs` | First confirmed trade of a wallet seeds it from `wallet_rows_capped` (at most `WT_HOT_SEED_ROWS` 196,607 txs+legs, `FINAL`). Then each confirmed tx runs the same `plan_tx` and `Position::apply` as the read fold; the touched positions are written as a card advance. Bound `WT_UI_HOT_POSITIONS` (prod 50,000; default 200,000). |
| Checkpoint advance (writer, wallets over the seed bound) | `catch_up` (`S/events/ckpt.rs:359`) | Per wake: read the head wallet row, `wallet_page_size(head_height, MAX)`, `wallet_rows_between_capped` tail (<= `WT_CKPT_TAIL_ROWS` 4,096), the touched asset rows, `ckpt_step` per tx, one `advance_ckpt`. A refusal asks for a rebuild. |
| Checkpoint lineage (walker) | `CkptLane::rebuild` (`S/ckpt_lineage.rs:743`); whales `whale_lineage` (`:853`) = a paged cut `PagedJob::run_ckpt` (`S/api/paged_fold.rs:408`) plus tail catch-up; small wallets `small_lineage` (`:804`) | Writes every position row and a fresh base. Backs a failed wallet off for 1 h (`CKPT_BACKOFF`, `:97`). |
| Card write | `CardSink` (`S/store/card_store.rs:1792`): 4 shard tasks, each a queue of 4,096 writes (`CARD_QUEUE`, `CARD_SHARDS` `:68-72`), batches of 64 with consecutive advances merged (`CARD_BATCH`, `coalesce` `:1921`); store = `ChCardStore` in `S/store/card_ch.rs` | Tables `wallet_card`, `pos_state`, `wallet_card_coverage`, `wallet_bucket`, `pos_ckpt`, `wallet_card_pending` (schema 0006, 0007, 0011, 0012). The own Postgres card store was removed (TRE-9464, `card_ch.rs:1-6`). A full or closed queue drops the write and owes the card an invalidation retried every 5 s (`offer`, `:1881-1916`; `LOST_RETRY`). |
| Who may insert cards | writer (`wt_live`) and walker (card inserts on the live lane); the API cannot (`CardTables::can_insert`), so an API fold never stores its card | `S/read_ask.rs:1-30` |

## 1.7 How summaries are read and served

### Tracker API (role `api`, port 8086, token header `x-wt-token`)

Router: `S/api/mod.rs:572-603`. Request timing `wt_http_seconds{route,status}`.

| Route | What it reads | Notes |
|---|---|---|
| `GET /v1/wallets/{chain}/{addr}/pnl` | stored card head via `card_read` when servable (ClickHouse `wallet_card` FINAL plus positions), else fold cache hit, else a fold flight; marks (Redis, CH candles, Jupiter); rate book in RAM; coverage (CH `armed_log`, `gap_log`, `watermarks` and Postgres `coverage_span`) | fold deadline 1.8 s from request start (`S/api/mod.rs:93`), marks 1.5 s (`:101`), then last cached fold marked stale, else 503 `fold_pending` `Retry-After: 1` (`S/api/pnl.rs:1401`) |
| `GET .../positions/{asset}` | same as pnl, card or fold | |
| `GET .../calendar` | `wallet_bucket` rows of the head (15-minute rollups); falls back to fold | `S/api/calendar.rs` header |
| `GET .../activity?cursor&limit<=500` | ClickHouse `activity` page read (not the fold page statements) | |
| `GET .../coverage` | armed set + cursors (cached `COVERAGE_TTL_MS` 15 s per process), one `gap_log` read, Postgres spans | `S/api/mod.rs:120` |
| `GET .../transfers`, `GET .../created-mints` | activity page scan; grouped read on the key prefix (5,001 cap) | |
| `POST /v1/monitor` (<= 200 wallets) | stored card heads (`card_read::read_heads`, one batched ClickHouse read) and fold cache; up to 8 background `refresh_fold` per request (`MAX_FOLD_KICKS`, `S/api/monitor.rs:78`) | module doc says "fold cache only, no ClickHouse read": code disagrees (Appendix A) |
| `POST /v1/feed` (<= 200 wallets, 500 per page) | two ClickHouse reads over about 7 days of heights | |
| `POST /v1/portfolio` (<= 20 wallets) | every wallet's `FINAL` rows, owner fold, own cache (`WT_FOLD_CACHE_MB` / 4) | |
| `POST /v1/wallets/{chain}/{addr}/bot-parity`, `GET /v1/admin/quarantine`, sim routes | as named | |
| `POST /v1/wallets/{chain}/{addr}/prewarm` | Intake::prewarm: own Postgres, Redis `wt:fill:*` single flight (SET NX PX 120 s, wait up to 4 s polling the stored card every 400 ms) | `S/fill_flight.rs:59-67` |
| `GET /internal/v1/copy/fills` | ClickHouse `copy_outbox`, own token | served by the API role (`S/run.rs:1323`) |

Fold cache: per process, `WT_FOLD_CACHE_MB` prod 256 (API manifest `:135`; default 512), LRU by approximate bytes, keyed by (chain, wallet, method, fold_version) and the ledger version probe (`count()` and `max(recorded_at)` on the wallet prefix, no `FINAL`, `VERSION_PROBE`, `S/store/ch_queries.rs:479`). A fold whose rates may still improve is also valid only 60 s (`PROVISIONAL_FOLD_TTL`, `S/fold_cache.rs:73`). A fold bigger than the whole cache is served but never cached. Rows in flight share one budget: 1,000,000 units (about 1 GiB) cut to half the container memory minus the caches (`S/fold_cache.rs:86,114,130`). A refused wallet is remembered 600 s (`FOLD_REFUSED_RETRY`, `:247`).

### How st-api calls it

| Aspect | Value | Where |
|---|---|---|
| Base URL | `http://st-wallet-tracker-api.trenchers.svc.cluster.local:8086` (ClusterIP Service across the 2 API pods) | `K/st-api.yaml:445` |
| Switches (prod) | `WT_TRACKER_READS=on`, `WT_TRACKER_CARD=on`, `WT_TRACKER_STRICT=off` (strict off = a tracker miss falls back to legacy). Runtime override by ConfigMap files re-read every 10 s | `K/st-api.yaml:466-476`; `API/wallet_ledger/tracker_read.rs:82-100` |
| Timeouts | whole request 2.5 s, connect 1 s (`TRACKER_TIMEOUT`); outer guard 2.75 s (`READ_DEADLINE`); body cap 16 MiB | `API/routes/wallet_tracker_proxy.rs:61-67`; `API/wallet_ledger/tracker_read.rs:101` |
| Passed through | 2xx, 400, 404, 409, 422, 429, 503 with body and `Retry-After`; other statuses become 502 `tracker_error`; unreachable or slow becomes 503 `tracker_unavailable` | `wallet_tracker_proxy.rs:296-298` |
| Retries in st-api | none on reads. Add-time prewarm retries 3 times (5, 10, 20 s base, jittered to 50-100 percent) on 502, 504, and 503 without `Retry-After` | `wallet_tracker_proxy.rs:698-715` |
| Fan-out per scan card (Card mode, prod) | `pnl` plus the activity pages: first page, then up to 7 more (`ACTIVITY_EXTRA_PAGES`), each at most 500 txs, all inside one 2.75 s deadline; `created-mints` is a separate call. Run concurrently via `tokio::join!` | `API/wallet_ledger/tracker_read.rs:1470-1600` |
| Redis caching of scan cards | key `trackers:scanw:{addr}` with a mode suffix (`:wt`, `:wt:card`); decided card fresh 45 s, stored 300 s; undecided card fresh 2, 4, 8, 16, 30 s by streak, stored 60 s; recompute claim by `SET NX` on `:fresh` for 45 s (decided) or 10 s (undecided); in-process coalescing per key; foreground undecided rebuild budget 8 s | `API/routes/scan_cache.rs:73-125`; `API/routes/trackers.rs:1124` |
| Legacy Monitor cache | `trackers:monitor:{user}` 300 s, `:fresh` 45 s | `API/routes/trackers.rs:813-832` |
| Warmers | `KOL_SCAN_WARM_ENABLED=false` in prod (sweep 120 s, concurrency 6, leader key `kolscan:warm:leader`), so no background tracker traffic from st-api | `K/st-api.yaml:316`; `API/kol_scan_warmer.rs:47-56` |
| Strict-only fan-out (off in prod) | batches of 200 wallets, up to 500, 3 feed pages per batch, 8 coverage reads in flight, 20 s Live Trades deadline, 1.5 s list overlay deadline | `API/routes/tracker_strict.rs:79-91,913` |
| Frontend retries | not in this repository. The proxy docs say the client retries on `Retry-After` (503 `fold_pending`, `ledger_moving`, `lane_busy`; 429 `walk_guard`) | `wallet_tracker_proxy.rs:11-14` |
| st-botd gap repair | pulls `GET /internal/v1/copy/fills` when `COPY_TRACKER_URL` and token are set. The prod manifest does not set `COPY_TRACKER_URL` (grep of `K/st-botd.yaml` finds only `COPY_FILLS_*`) | `crates/st-botd/src/copy_repair.rs:58-63` |

## 1.8 Retries and duplicates across the pipeline

| Layer | Duplicate source | What absorbs it |
|---|---|---|
| Stream replay | Lane resubscribes from cursor minus 64 slots, and after overflow from the cursor; rows of those slots are written again | Rows keyed by identity in a `ReplacingMergeTree(ver)`; two replays produce byte-identical rows apart from `ver`, `writer_epoch`, `recorded_at` (`S/pipeline.rs` header). Content tokens differ when `ver` differs, so the replayed block lands and is merged away later. `VERSION_PROBE` counts unmerged copies (`S/store/ch_queries.rs:75-79`). The I7 guard quarantines a signature at a second height. |
| Insert retry | A batch whose first attempt may have landed is resent with the same rows | content token + `non_replicated_deduplication_window` 1,000 (token tables); replace-by-key tables otherwise |
| Walk retry | Deadline requeue resumes from `coverage_span`; a crash loses at most `checkpoint_pages` 10 pages of credits | spans; ledger rows idempotent by identity |
| Job duplicates | Two enqueues, two pods | unique partial index `walk_job_one_active`; `ON CONFLICT DO NOTHING` returns "joined" |
| Stale requeue | A job slow past 300 s without heartbeat goes back to `queued` while its first pod may still run it | `WALK_FINISH` only ends a `running` row, so the loser logs "no longer running" (`S/walker.rs:1785-1790`). Both pods can write pages meanwhile (idempotent rows). |
| Rebuild retries | `Failed` rebuild queued once more (`MAX_ATTEMPTS` 2); withheld card queued again 3 times at 30, 60, 120 s | `S/rebuild.rs:145,590-600,984-1030`. Each retry of a whale is another full paged pass. |
| Card writes | Two racing writers | card version order in `ver` (`card_ch.rs` header), `accepts` guard, fence rows |
| HTTP, st-api to tracker | none on reads, 3 retries on add-time prewarm | prewarm is idempotent: `walk_job_one_active` joins |
| HTTP, frontend to st-api | not readable here | scan cache coalescing and `SET NX` claims bound recomputes |
| Postgres NOTIFY | every `done` job notifies every API pod (own LISTEN session each) | API warm claim (advisory lock) for background triggers only (2.3) |

## 1.9 Every component

### Processes and tokio tasks

Line numbers are the `spawn` or loop site. "Runtime threads": `tokio::runtime::Builder::new_multi_thread` (`crates/st-wallet-tracker/src/main.rs:51-56`) with the default thread count. INFERRED: Rust's `available_parallelism` honours the cgroup cpu limit, so writer 2 threads, walker 1, API 1; CPU-bound folds run on the `spawn_blocking` pool.

Writer (`WT_ROLE=writer`):

| Task / loop | Site | Interval or trigger | What it does |
|---|---|---|---|
| Pipeline select loop | `S/pipeline.rs:969-1011` | events + 250 ms tick (`TICK`, `:113`) | receive, prune, decompose, finality, batch, membership, RPC answers |
| Lane source tasks (W1, W2) | `S/source/laserstream.rs` | stream | frames to one unbounded channel |
| Membership reader | `S/pipeline.rs:1067` | 30 s | shared Postgres snapshot |
| Control listener | `S/membership.rs:981`, `S/run.rs:653` | pub/sub | `wallets:control` |
| Insert performer | `S/writer.rs:1067` | job queue (unbounded) | sequential inserts and watermark writes |
| Epoch watch | `S/epoch.rs:34` | 10 s | newest claim read; a higher one supersedes |
| Events task (hot cards, ckpt) | `S/events/mod.rs:147`, `S/events/task.rs` | 1 s tick | hot state, card advance, I6 check every 5 min, ckpt tick 30 s |
| Card persister x4 | `S/store/card_store.rs:1814` | queue | card writes |
| Rebuild request sink | `S/rebuild_request.rs:71-78` | queue 1,024; retry set 30 s | upsert asks into Postgres |
| Memory watchdog | `S/memwatch.rs:38` | 1 s | sheds at 70, 85, 92 percent of the cgroup limit |
| Shadow runner | `S/shadow/runner.rs:49` | 30 s tick, hourly checks | P-2, P-3, P-5, P-7, daily cap 6,000 credits |
| Parity probe | `S/parity.rs`, `S/run.rs:663` | pub/sub | compares with indexer `grpc:wallet:*` frames, 10,000-event channel, 200,000 pending keys |
| Compat publisher | `S/compat/` | per frame | `wt:shadow:grpc:wallet:*` (prod `WT_COMPAT_SHADOW=on`, `WT_COMPAT_WALLET_PUB=off`) |
| Copy producer | `S/copy/task.rs` | per frame | inert, `WT_COPY_EMIT=off` in the manifest |

Walker (`WT_ROLE=walker`), spawn sites in `S/walker.rs`:

| Task | Site | Interval | Notes |
|---|---|---|---|
| Workers x `WT_WALK_CONCURRENCY` (2) | `:951-953` | claim loop, 5 s idle poll | walks, heals, rederives |
| Intake | `:949`, `:1934` | 30 s | armed set -> `arm_bridge` jobs |
| Upkeep | `:950`, `:1999` | 60 s | heartbeat, stale requeue, wake, depth |
| Heal reconciler | `:593` | 60 s | `gap_log` -> `gap` -> `heal` jobs |
| Span audit | `:617` | 600 s | yesterday's backfill spans vs ledger rows |
| Governor + size monitor | `:633` | probe 5 s, size 300 s | walker permits 1..`WT_GOVERNOR_MAX_LEVEL` |
| KOL feeder | `:649` | 60 s | |
| Follow-up | `:672` | 60 s | |
| Rederive sweep | `:695` | 30 s busy, 600 s idle, first pass after 60 s | |
| Rebuild lane dispatcher | `:760` | queue 1,024, `WT_REBUILD_CONCURRENCY` 2 | folds after `done` jobs |
| Rebuild sweep | `:821` (`S/rebuild.rs:1245`) | at boot, then at most every 300 s after a queue overflow | re-queues walks finished in the last 24 h whose card is older |
| Request drain | `S/rebuild_request.rs:609` | 30 s | durable rebuild requests, <= 4 rows per pass, one at a time |
| Card seed sweep | `S/card_seed.rs` | 30 s tick | asks for cards of walked armed wallets with no head |
| Rate refresher, Redis adoption, live-price push listener | `S/run.rs:1255-1260` via `fold_host` | 60 s tail, 5 s live | the rebuild fold's rate book |
| Block healer | `S/history/block_heal.rs` | passes of 4 ranges | free standard-RPC heal for short gaps |

API (`WT_ROLE=api`), `S/run.rs:1273-1357`: axum server on 8086 with the token layer, rate refresher (60 s, 5 s live, daily full reload), Redis adoption retry, live price push listener, fold-warm listener on `wt_ledger_ready` (`S/fold_warm.rs:510`), read-ask write task (queue 256, `S/read_ask.rs:59`), `export_api_gauges`, `migrate_forever` (the API pods run the Postgres migrator, `S/run.rs:1343`).

### Queues and channels

| Name | Capacity | When full | Site |
|---|---|---|---|
| Source -> pipeline | unbounded; 64 MiB byte bound on the lane | lane closes its subscription, resubscribes from last slot minus 64 | `laserstream.rs:1288-1291` |
| Pipeline -> insert performer | unbounded | row cap 200,000 stops promotion (overflow protocol) | `S/writer.rs:1077` |
| Finality pending | 1,500 slots, 64 MiB | `Overflow`: pending dropped, lanes close, replay | `S/config.rs:215-216` |
| Events sink (hot) | 4,096 events | `try_send` drops, counted; REST heals the frame | `S/events/sink.rs:33` |
| Written rows to events task | 16 batches | dropped, counted (`WrittenDrops`) | `S/events/sink.rs:36` |
| Card persister | 4 shards x 4,096 | write dropped, invalidation owed, retried 5 s | `S/store/card_store.rs:68-77` |
| Rebuild lane | 1,024 wallets, coalesced per wallet | counted `skipped/queue_full`, overflow flag, rebuild sweep re-queues | `S/rebuild.rs:142,735-760` |
| Rebuild request sink | 1,024 | ask dropped (`dropped`) | `S/rebuild_request.rs:71` |
| Read asks | 256 | dropped, asked again by the next cold read | `S/read_ask.rs:59` |
| Parity | 10,000 | oldest key decided early | `S/parity.rs:40-47` |
| Control channel | unbounded | n/a | `S/run.rs:652` |
| Walk queue | Postgres rows, unbounded | claim order above | |

### Postgres, own database `wallet_tracker` (role `wt_app`)

`walk_job`, `gap`, `coverage_span`, `budget_day`, `legacy_coverage`, `wallet` (init migration), `wallet_visit` (follow-up window), `wallet_derivation` (parser markers and rederive resume), `wallet_rebuild_request` (durable rebuild asks), `wallet_card_seed` (provisional card from `pulse.trades`), and `wallet_card` + `pos_state` (created by migration `20261024150001` but no longer used by the code, see Appendix A). Postgres features used beyond tables: `pg_notify` channel `wt_ledger_ready`; advisory lock class `0x5754_9327` per `chain:address` for warm claims (`S/fold_warm.rs:280`); a migrator lock. Pool sizes: default 1, walker prod 2 (`WT_PG_POOL_MAX`, `K/...walker.yaml:290`), shared pool 1.

### Postgres, shared platform database (read-only `wt_shared_ro`)

`tracked_wallets`, `copy_targets`, `privy_wallets`, `bot_wallets`, `sol_usd_minute`, `sol_usd_hourly`.

### ClickHouse, database `wallet_tracker` (one shared server)

`wallet_tx`, `legs`, `raw_tx`, `slot_log`, `quarantine`, `watermarks`, `writer_epochs`, `armed_log`, `gap_log`, `sol_usd_minute`, `copy_outbox`, `legacy_fills`, `schema_log` (0001), `wallet_card`, `pos_state`, `wallet_card_coverage` (0006), `wallet_bucket` (0007, 0008, 0010), `pos_ckpt` (0011), `wallet_card_pending` (0012). External reads: `pulse.trades`, `pulse.candles_1m`, `pulse.candles_1m_last_close`, `pulse.candles_1m_day_high`, `pulse.creates`. Schema is applied only by the init container as `wt_schema` (`S/run.rs:364-430`).

### Redis

| Key / channel | Kind | Writer | Reader | TTL / bound |
|---|---|---|---|---|
| `wallets:control` | pub/sub | st-api, st-copytrade | tracker writer (SUBSCRIBE), st-indexerd | fire and forget |
| `registry:snapshot` | hash (mint -> card JSON, gzip or plain) | st-indexerd, about 1 s | tracker marks (HMGET) | n/a |
| `price:SOL_USD` | string | st-indexerd | tracker writer, API, walker (GET every 5 s); copy bus | live used while at most 60 s old |
| `price:updates` | pub/sub | st-indexerd | tracker API and walker | n/a |
| `wt:fill:{chain}:{wallet}` | string, SET NX PX | tracker API (prewarm) | tracker API | 120 s |
| `wt:shadow:grpc:wallet:*` | pub/sub | tracker writer (compat shadow) | nobody | n/a |
| `grpc:wallet:*` | pub/sub | st-indexerd (and tracker only when `WT_COMPAT_WALLET_PUB=on`) | st-api tracker, tracker parity probe | n/a |
| `wt:activity:solana` | pub/sub | writer when `WT_UI_EVENTS` on (prod off); `ledger_advanced` frames always | st-api | n/a |
| `copyfills:{region}` | stream, `XADD MAXLEN ~ 20000` | writer when `WT_COPY_EMIT` on (prod manifest off) | st-botd group `botd` | `WT_COPY_MAXLEN` 20,000; no XADD above 90 percent Redis memory |
| `copy:armed:{region}` | set, replaced by RENAME | writer | st-botd | n/a |
| `trackers:scanw:*`, `trackers:monitor:*`, `kolscan:warm:leader` | st-api caches | st-api | st-api | see 1.7 |

Provider and budget summary: Helius LaserStream or Yellowstone stream (1.2); gTFA history provider; standard RPC for finality (`WT_FINALITY_RPC` default on, paid-RPC policy `ST_PAID_RPC` never opted out in prod); Pyth SOL/USD arrives as a stream account update, not an HTTP call; Jupiter Price API v3; shadow checks capped at 6,000 credits a day (`S/shadow/mod.rs:95`).

Internal caches:

| Cache | Size and eviction | Site |
|---|---|---|
| Fold cache (wallet) | `WT_FOLD_CACHE_MB` prod 256, LRU | `S/fold_cache.rs` |
| Owner fold cache | `WT_FOLD_CACHE_MB` / 4 | `S/api/mod.rs:123` |
| Fold summaries / card summaries | per process, per wallet last fold figures | `S/api/card_summary.rs` |
| Coverage cache | armed set 15 s; verdict memo 8,192 wallets, positive 10 min, negative 30 s | `S/api/coverage.rs`, DOC 5508 |
| Hot book | `WT_UI_HOT_POSITIONS` positions (prod 50,000), LRU by wallet; evicted wallet not re-seeded for 1 h | `S/events/hot.rs:74` |
| Checkpoint book | `WT_CKPT_BOOK_MAX` 8,192 wallets; at most 1,024 wallets in checkpoint mode | `S/events/ckpt.rs:146`; `hot.rs:84` |
| Writer rate book | about 69 days of one chain of minutes, oldest evicted | `S/rates_ch.rs` |
| Mark fallback cache | priced 10 min, miss 6 h, LRU | `S/marks_fallback.rs` |
| Recent pairs (dedupe) | 65,536 (wallet, signature) | `S/events/task.rs:91` |
| I7 signature guard | 3,000,000 signatures, 48 h | `S/writer.rs:159-161` |
| Rebuild `Pending` set and CKPT back-off map | in memory per walker pod | `S/rebuild.rs:660`, `S/ckpt_lineage.rs:97` |

## 1.10 Diagrams

### Diagram A: actual data flow

```
                     st-api (2+ pods)                      st-copytrade        other services
   FE ---------------> POST /trackers, /trackers/import     copy_targets        privy_wallets, bot_wallets
   FE paste/scan ----> POST /wallets/{a}/tracker/prewarm        |                    |
                         |      |  INSERT tracked_wallets        |                    |
                         |      +---> shared Postgres <----------+--------------------+
                         |             tracked_wallets, copy_targets, privy_wallets, bot_wallets
                         |  PUBLISH wallets:control {add}                   |  (read-only, 30 s)
                         |          |                                       |
                         |          v                                       v
                         |   +------------------------- WRITER (1 pod, Recreate) ---------------------+
                         |   | membership: control (at-most-once) + PG read 30 s -> debounce 2 s       |
                         |   |   -> apply_wallets (full replace) -> armed_log rows                     |
                         |   | LaserStream/Yellowstone  W1 (tracked)  W2 (own+bot, +Pyth)  PROCESSED  |
                         |   |   frames -> prune -> decompose(PARSER 13) -> finality (wait CONFIRMED)  |
                         |   |   -> Batcher (1 s/10k rows ledger; 5 s archive) -> 1 insert task        |
                         |   | hot sink -> events task: hot state, ckpt advance, prefix check, I6      |
                         |   |   -> CardSink (4 x 4096) -> ClickHouse card tables                      |
                         |   |   -> rebuild asks -> Postgres wallet_rebuild_request                    |
                         |   +----+---------------------+--------------------------------+-------------+
                         |        |                     |                                |
                         |        v                     v                                v
                         |   ClickHouse wallet_tracker  Redis (wt:shadow, copyfills,    Postgres (own)
                         |   wallet_tx legs raw_tx      wt:activity, price:*)           wallet_rebuild_request
                         |   slot_log gap_log armed_log      ^   ^                      |
                         |   watermarks quarantine           |   |                      | SKIP LOCKED claim, lease 30 min
                         |   wallet_card pos_state ...       |   |                      v
                         |        ^   ^   ^                  |   |        +------------------ WALKER (2 pods) ------------------+
                         |        |   |   |   registry:snapshot  price:SOL_USD         | intake 30 s -> arm_bridge jobs          |
                         |        |   |   +------ gTFA pages (QuickNode/Helius) <-----+ workers x2 x lanes x4: claim walk_job   |
                         |        |   |       raw_tx, wallet_tx, legs, spans, gaps     |   SKIP LOCKED, priority, least spent    |
                         |        |   +---------- rederive from raw_tx (0 credits) <---+ heal 60 s, audit 600 s, KOL 60 s,        |
                         |        |                                                    | follow-up 60 s, rederive sweep 30 s      |
                         |        +--- paged fold / checkpoint lineage -> cards <------+ rebuild lane (2 folds) + request drain    |
                         |                                                             | + card seed sweep + rebuild sweep        |
                         |   done job -> pg_notify wt_ledger_ready ----------------+   +-----------------------------------------+
                         |                                                         v
                         |   +------------------------- API (2 pods, RollingUpdate) ------------+
                         +-->| /v1/wallets/{a}/pnl|positions|calendar|activity|coverage|...       |
   FE <-- scan card <--- st-api scan cache (Redis, 45/300 s) <-- proxy 2.5 s -- stored card (CH) |
                             | else fold cache (256 MB/pod) / paged fold (cannot insert cards)   |
                             | marks: Redis registry:snapshot -> CH candles -> Jupiter           |
                             | rates: RAM rate book (PG shared minute/hour + CH own Pyth + live) |
                             | warm listener on wt_ledger_ready; read-ask -> wallet_rebuild_request
                             +--------------------------------------------------------------------+
```

### Diagram B: the life of one wallet, with every loop that can touch it

```
 ADDED (user add / import / copy leader / bot / pinned KOL)
   |
   +-> shared PG row ---------------------------------- writer membership read (30 s) -----+
   +-> Redis wallets:control add ---------------------- writer control listener (fast) ---+
   |                                                                                       v
   |                                                                   debounce 2 s -> apply_wallets
   |                                                                   -> armed_log arm row (lane height)
   +-> POST prewarm (API pod) -> walk_job initial/arm_bridge (prio 30) ----------------------+
   |                              + wallet_visit + budget_day + Redis wt:fill               |
   |                                                                                         v
   |   walker intake (30 s, 500 checks/cycle) also queues arm_bridge (prio 20/10) ----> walk_job (one active per wallet)
   |   KOL feeder (60 s, every 6 h per wallet) prio 40; follow-up (60 s, 7-day window) prio 5
   |                                                                                         |
   |                                  claim: SKIP LOCKED, priority, fewest credits, oldest   v
   |                                  walker worker: gTFA lanes x4, 240 s deadline, spans every 10 pages
   |                                  -> raw_tx + wallet_tx + legs (group insert 10k rows / 10 s)
   |                                  -> first card (initial, <= 5,000 txs)
   |                                  -> job done -> pg_notify wt_ledger_ready + rebuild lane submit
   |                                                       |                            |
   |                                  API pods warm fold (needs a reader if background) walker rebuild: lineage / paged fold
   |                                                                                         |
   |   LIVE: stream frame -> pending -> CONFIRMED -> batch -> ledger rows (1 s) --------------+
   |           -> hot state advance (<= 196,607 rows) or checkpoint advance (whales)         |
   |           -> CardSink -> wallet_card head                                               v
   |   refusal (late tx, tail > 4,096, prefix mismatch) -> wallet_rebuild_request -> walker request drain (30 s)
   |   prefix check (15 min per ckpt wallet, 8 per 30 s)    card seed sweep (30 s tick, 15 min pass)
   |   heal reconciler (60 s) on gap_log holes -> heal jobs (prio 25) -> done -> rebuild again
   |   rederive sweep (30 s) when PARSER_VERSION rises -> rederive jobs (prio 1) -> done -> rebuild again
   |   rebuild sweep (pod boot, then <= every 5 min after an overflow): done jobs of last 24 h with an older card
   v
 SERVED: st-api scan -> tracker /pnl (2.5 s) -> stored card head (ok) | fold cache | fold flight (1.8 s) | 503 fold_pending
          -> st-api Redis scan cache 45 s fresh / 300 s stored, SWR recompute
```

## Could not determine (Part 1)

- Which stream provider is live in prod (Helius LaserStream or Yellowstone/Shyft). It depends on the secret values `YELLOWSTONE_GRPC_ENDPOINT` and `YELLOWSTONE_GRPC_X_TOKEN`, declared `optional: true` (`K/st-wallet-tracker.yaml:279-290`). Same for which history URL `WT_HISTORY_RPC_URL` points at.
- The live contents of ConfigMap `st-wallet-tracker-flags` (runtime overrides of `WT_COPY_EMIT`, `WT_COMPAT_WALLET_PUB`, `WT_UI_EVENTS`, and st-api's `WT_TRACKER_*`). The repo ships it empty by design.
- Whether the Postgres tables `wallet_card` and `pos_state` still exist in prod or hold rows (the migration is present, the code no longer touches them).
- Frontend retry behaviour (code not in this repository).
- The actual ClickHouse user profiles on the live server. They are SQL objects created by `scripts/clickhouse/wt-ch-users.sh`; later `ALTER`s would not appear in the repo.
- Real tokio worker thread counts (INFERRED from cgroup limits).
- Whether `COPY_TRACKER_URL` is set for st-botd by some other mechanism; the manifest does not set it.

---

# Part 2. Scheduling, concurrency and worker behaviour

## 2.1 Worker count and task model per role

| Role | Concurrent units | Env and prod value | Notes |
|---|---|---|---|
| Writer | 1 pipeline loop (serial); 2 lanes; 1 insert performer (serial, unbounded queue); events task 1; hot seeds `SEED_CONCURRENCY` 2 (`S/events/task.rs:80`); ckpt runs and prefix checks spawned from a 30 s tick, each waits for one of those 2 seed permits; card persisters 4 | `WT_CH_LIVE_PERMITS` default 8 (not set), `WT_UI_HOT_POSITIONS` 50,000 | `MAX_SEEDING` 256 wallets seeding at once (`S/events/hot.rs:58`); at most 64 ckpt runs per tick (`S/events/ckpt.rs:59`) |
| Walker | Workers `WT_WALK_CONCURRENCY` = 2 per pod (4 total); each walk runs `WT_WALK_LANES` = 4 lanes, so at most 8 gTFA requests in flight per pod, 16 total; rebuild folds `WT_REBUILD_CONCURRENCY` default 2 per pod (not set in manifest); request drain serves one row at a time, up to 4 per 30 s pass; rederive row budget = pod fold budget / workers (`S/walker.rs:1285`); block healer builds at most 4 ranges per pass; ClickHouse walker permits = governor level 1..`WT_GOVERNOR_MAX_LEVEL` = 2 per pod, plus `SMALL_READ_PERMITS` 2 | `K/...walker.yaml:230-246` | Per-pod knob table and the "total load" rule are in DOC 7155-7185 |
| API | Request-driven; one fold flight per identity; background warm-ups `MAX_WARM_UPS` 2 in flight, one claim session (`WARM_CLAIM_SESSIONS` 1); ClickHouse permits `WT_CH_API_PERMITS` 12, wait 2 s; own Postgres pool 1 (default), shared pool 1; read asks queue 256; Monitor refresh kicks at most 8 per request | `K/...api.yaml:137` | Both pods run every loop |

Walker and rebuild concurrency is bounded per process, not per fleet. The manifest header and DOC 7167-7185 state the per-pod knobs were halved when the walker went to 2 pods.

## 2.2 How wallets are scheduled: every loop that picks wallets

| Loop | Pod / role | Interval | Batch | Order | Stop condition | Site |
|---|---|---|---|---|---|---|
| Arm intake | each walker pod | 30 s | `INTAKE_CHECKS_PER_CYCLE` 500 coverage checks | fresh wallets first, W1 before W2, oldest arm first | cycle ends on first store failure; nothing before `WT_WALK_INTAKE_FROM` 2026-10-15; covered wallet rechecked after 24 h, active-job wallet after 1 h, queued bridge after 1 h doubling to 24 h, failed check after 60 s | `S/walker.rs:108-112,1934-1998`; `S/history/intake.rs:122-131` |
| KOL feeder | each walker pod | 60 s tick | `WT_KOL_MAX_PER_CYCLE` prod 500 jobs | file order of the 283 wallets; each wallet again after `WT_KOL_EVERY_HOURS` 6 | stops the tick when its credit hold is refused; prod `WT_KOL_DAILY_CREDITS` 100,000,000 | `S/history/kol.rs:89,128-129`; `K/...walker.yaml:259-262` |
| User-wallet follow-up | each walker pod | 60 s | up to 20 queued per tick (`DEFAULT_FOLLOWUP_MAX_PER_CYCLE`), 200 checks per cycle, wallet list limit 2,000 | most recent `wallet_visit` first, window 7 days, settled wallet rechecked after 6 h | tail refusal stops tick; fill refusal skips fills | `S/history/followup.rs:102,122,150-151` |
| Rederive sweep | each walker pod | 30 s while work, 600 s idle, first pass 60 s after boot | in flight cap `WT_REDERIVE_SWEEP_INFLIGHT` 2, counted from `walk_job` | most recently visited first (`WALLET_DERIVATION_STALE`, `S/store/pg_queries.rs:534-547`) | wallet not queued again for `WT_REDERIVE_SWEEP_RETRY_HOURS` 6 unless it loaded nothing | `S/history/rederive_sweep.rs:79-91` |
| Heal reconciler | each walker pod | 60 s | `WT_HEAL_JOBS_PER_PASS` 50 jobs; evidence 10 pages x 10,000 `gap_log` rows per pass; 200 lane-wide holes per pass | gaps by backoff due time | heal attempt n due at last attempt + min(60 s x 2^(n-1), 6 h); 10 attempts then once a day | `S/history/heal.rs:89-185` |
| Span audit | each walker pod | 600 s | 500 spans per page, 120 s pass deadline | yesterday's backfill spans | | `S/history/audit.rs:82-86` |
| Rebuild lane (walk end) | each walker pod | on every `done` job | queue 1,024, 2 folds at a time | FIFO | coalesced per wallet; 2 attempts; 3 withheld retries | `S/rebuild.rs` |
| Rebuild sweep | each walker pod | at boot, then at most every 300 s after a queue overflow | pages of 256 over a 24 h window | newest finished walk first | a page shorter than 256 ends the sweep | `S/rebuild.rs:148-154` |
| Request drain | each walker pod | 30 s | at most 4 rows per pass, claimed one at a time, lease 30 min | `not_before`, then wallet | a row asked again during its rebuild ends the pass | `S/rebuild_request.rs:80-92,624-666` |
| Card seed sweep | each walker pod | 30 s tick; one pass per 15 min | one head read of 256 wallets per tick; at most 4 asks per tick minus due rows; 32 coverage reads per tick | armed wallets in pages | yields when walk-end rebuilds wait or 4 requests are due; a wallet asked is not asked again for 1 h doubling to 24 h | `S/card_seed.rs:94-115` |
| Writer events tick | writer | 1 s; ckpt tick 30 s | up to 64 ckpt runs and 8 prefix checks per 30 s | wallets behind or due, oldest check first | paused at memory level soft and above | `S/events/ckpt.rs:56-113` |
| I6 check (hot = cold) | writer | one wallet per `CHECK_EVERY_MS` 300,000 | 1 | a Ready hot wallet | | `S/events/task.rs:76` |
| Warm-up of folds | each API pod | on each `wt_ledger_ready` | `MAX_WARM_UPS` 2 | arrival | up to `MAX_WARM_ROUNDS` 3 rounds | `S/fold_warm.rs:64-79` |
| Cold read ask | each API pod | on a read with no servable card | queue 256; once per wallet per 10 min per pod | | | `S/read_ask.rs:59-62` |
| Shadow checks | writer | 30 s tick, hourly | P-2 200/day, P-3 100/day, P-5 20/h, P-7 20 wallets/h; daily credit cap 6,000 | bottom-k sample of the armed set salted by hour | | `S/shadow/mod.rs:78-95` |

## 2.3 Wallet assignment between replicas, and where the same wallet can be processed twice

There is no sharding by wallet and no lease on a wallet as such. What exists:

| Mechanism | What it protects | Where |
|---|---|---|
| `walk_job_one_active` unique partial index on (chain, address) for states queued, running, budget_wait | at most one walk, heal or rederive job per wallet across all pods and across the API (prewarm) and walker | `migrations/20261006000001`; `S/store/pg_queries.rs:420-431` |
| `FOR UPDATE SKIP LOCKED` claim of one `walk_job` | two walker workers never claim the same job | `S/store/pg_queries.rs:587-600` |
| `FOR UPDATE SKIP LOCKED` claim of `wallet_rebuild_request` with a 30 min lease moved into `not_before` | two walker pods never serve one durable rebuild request at once | `S/store/pg_queries.rs:716-731`; `S/rebuild_request.rs:86-92` |
| `INSERT ... ON CONFLICT DO NOTHING` seeds | two asks store one row | `S/store/pg_queries.rs:785-797` |
| Writer epoch fence in ClickHouse (`writer_epochs`, highest (epoch, nonce) wins, checked every 10 s) | two writers never both run | `S/epoch.rs:1-60`; manifest Recreate |
| Walker "epoch" | provenance stamp only; nothing fences on it | `S/walker.rs:1023-1060` |
| Advisory lock `pg_try_advisory_xact_lock(0x5754_9327, hashtext('chain:address'))` held on a one-session pool | two API pods do not both warm one wallet for BACKGROUND triggers (heal, sweep, KOL, follow-up) | `S/store/pg_queries.rs:676-684`; `S/fold_warm.rs:107-135,276-340` |
| Redis `SET NX` on `wt:fill:*` | who is leader of a cold fill; Postgres still decides the single job | `S/fill_flight.rs:1-30` |
| In-process single flight for folds and `Pending` set for the rebuild queue | one fold per identity per process, one waiting rebuild per wallet per pod | `S/fold_cache.rs:1522`; `S/rebuild.rs:660-700` |
| Card store version order (`ver`), `accepts`, stale floor, fence rows | the newer card wins; a racing card is refused | `S/store/card_ch.rs:1-80`, `S/store/card_store.rs` |

Where the same wallet CAN be processed concurrently or twice:

| # | Case | Evidence |
|---|---|---|
| 1 | Two walker pods rebuild one wallet at once. The walk-end lane, the boot rebuild sweep and the post-overflow sweep are in-process with no cross-pod claim. DOC states it. Two whole cards that read the same head pick one slot and version under different bases and the read refuses that head (TRE-9463) | `S/card_seed.rs:35-47`; DOC 7180-7185; `S/rebuild.rs:60-75` |
| 2 | One walker pod: the walk-end rebuild lane and the request drain (`serve` calls `rebuild_explained` directly, `S/rebuild_request.rs:668-675`) are separate entry points. The paged fold has a single flight per identity, but the lineage path `whale_lineage` takes a permit and runs `run_ckpt` with no flight board, so a lane rebuild and a drain rebuild of one whale can both read every page | `S/ckpt_lineage.rs:853-885`; `S/api/pnl.rs:1247` (flight only on the fold path) |
| 3 | API fold while the walker rebuilds: the API listens on `wt_ledger_ready` by default (`WT_API_FOLD_WARM` default on, `S/rebuild.rs:109,189-191`; `S/fold_warm.rs:510-514`) and also folds on any read miss. API folds read the same pages, write no card (`wt_api` cannot insert) | `S/read_ask.rs:1-30` |
| 4 | Two API pods: each pod has its own fold cache and flights. Walks or rederives a person asked for take no claim: both pods warm. A client retry after 503 `fold_pending` can land on the other pod through the ClusterIP Service | `S/fold_warm.rs:37-47`; `K/st-wallet-tracker-api.yaml` Service |
| 5 | Stale requeue while the first pod is only slow: the second pod claims the job and both pods may write pages | `S/store/pg_queries.rs:810-818`, `S/walker.rs:1785-1790` |
| 6 | Heal reconciler, KOL feeder, follow-up, intake and rederive sweep run in BOTH walker pods. They only enqueue; the unique index joins an active job. DOC admits the heal `gap_insert` NOT EXISTS probe may record a hole twice and the audit may count a mismatch twice | DOC 7173-7178; `S/history/heal.rs:166-176` |
| 7 | Writer stream rows and walker pages for the same wallet range: both write the same identities; `ver` decides, the newer parser wins | `S/store/ch.rs:766-779`; `C/model.rs` `VerClock` |
| 8 | Writer checkpoint advance vs walker lineage write: refused below the floor, walker re-reads the tail up to 3 times | `S/ckpt_lineage.rs:90,586-598` |
| 9 | A rederive and live writes: no lock; a page that finds a newer parser's rows stops the run | `S/history/rederive.rs:524-538` |
| 10 | The same walk-end `done` triggers BOTH an in-process rebuild and a Postgres NOTIFY to every API pod | `S/walker.rs:1823-1842` |

## 2.4 The doubled page reads of 2026-11-22

Observation: `wt:fold_wallet_tx_page` 224,125 runs over 112,628 distinct texts (1.99), `wt:fold_legs_page` 224,113 over 112,758 (1.99), `wt:fold_page_tx_rows` 263,356 over 106,065 (2.48).

### What one pass does (so the unit is clear)

For a whale, one pass issues for each page range `[from, to)`: `fold_page_tx_rows`, `fold_page_leg_rows`, `fold_wallet_tx_page`, `fold_legs_page`, each once (`S/api/paged_fold.rs:466-536`, `S/store/ch.rs:1701-1738,908-930`). Page bounds come from `FOLD_PAGE_BOUNDS`, the 20,000th, 40,000th ... height of the wallet (`S/store/ch_queries.rs:353-364`), so two passes over an unchanged ledger issue byte-identical statements. The page statements all carry `FINAL` and `max_execution_time = 8` (`:396-428`).

### What I ruled out

- A rederive does NOT read each page twice. It calls `wallet_page_size` once and `wallet_rows_between_for_rewrite` once per raw page, and uses the result for both the comparison and the tombstones. The tombstone read inside `insert_batch` uses the `TOMBSTONE_*` statements, not the page statements (`S/history/rederive.rs:513-523,549-553`; `S/history/walk.rs:1512-1523`; `S/store/ch.rs:789-830`). So "read once to compare and once to tombstone" is not in the code.
- The torn-snapshot re-read (`settled_snapshot`, `S/store/ch.rs:1508-1537`, up to `FOLD_READ_ATTEMPTS` 4) reads the PAIR of page statements again only when a page holds a transaction whose leg count disagrees with its legs. For a stable disagreement it takes exactly two reads (first `Moving` because `previous` is `None`, then `Stable`, `S/store/rows.rs:2189-2213`). That doubles only the torn pages, not every page, so it cannot explain a uniform 1.99 on its own.

### Most likely explanation: the whole wallet is read in two passes

One pass per page is the code; the doubling is two passes over the same page list. The paths that run a second full pass with unchanged bounds, in the order I weigh them:

| # | Path | Why two identical passes | Site |
|---|---|---|---|
| A | One walker rebuild of a whale runs the checkpoint-lineage cut, and when the lineage ends `Rebuild`, the same rebuild falls through to the card fold. Pass 1 = `whale_lineage` -> `PagedJob::run_ckpt` -> `pages(false)`. Pass 2 = `self.fold(.., WarmCache::Use)` -> `warm_fold` -> `fly_paged` -> `PagedJob::run` -> `pages(true)`. | `rebuilt_of_lineage` returns `None` for `LineageEnd::Rebuild` ("this same rebuild takes the fold path at once", comment `S/rebuild.rs:530-536`). `Rebuild` is produced by a tail step the rows cannot reproduce: `CkptWait::QuotesIncomplete` becomes `Rebuild(QuotedPair)` ("the walker's book never loads every trusted trade", `S/ckpt_lineage.rs:630-651`), or the ledger count at or below the head differs from the txs the rows applied (`CkptRefusal::Late`, `:573`). The count is `wallet_page_size(0, height)` WITHOUT `FINAL`, so unmerged duplicates (a rederive or walk just rewrote rows, PARSER_VERSION 13 just rolled) over-count and force `Rebuild`. After that the wallet is backed off for 1 h (`CKPT_BACKOFF`) but only in that pod's memory. | `S/rebuild.rs:498-523,537-545`; `S/ckpt_lineage.rs:743-800,853-898,560-575`; `S/api/paged_fold.rs:405-446` |
| B | Withheld card: a lineage or fold whose USD is not final returns `Skipped(UsdNotFinal)` and the lane queues the wallet again at 30, 60, 120 s, up to 3 times. Each retry of a whale is a full pass. | `S/rebuild.rs:590-600,984-1000`; `S/ckpt_lineage.rs:201-211` (`provisional_cut`) | |
| C | Failed attempt retried once: a fold that fails (a page over `max_execution_time` 8 s is `Server{code:159}`, retryable; a reprice during the fold gives `card_repriced`, `S/api/pnl.rs:942-948`) is queued again (`MAX_ATTEMPTS` 2) and starts from page 0, so pages before the failure are read twice | `S/rebuild.rs:145,1013-1030`; `S/store/mod.rs:1045-1059` | |
| D | Walk-end rebuild plus the API pods' warm-up for the same `done` job. A walk or rederive a person asked for takes no claim, so BOTH API pods warm; a background trigger (heal, KOL, follow-up, sweep) warms only on a pod that folded the wallet before, and takes the advisory claim | `S/fold_warm.rs:37-47,157-163`; `S/walker.rs:1823-1842` | |
| E | Two walker pods: each pod's boot `RebuildSweep` and its overflow sweep re-queue the same stale-card wallets, with no cross-pod claim | `S/rebuild.rs:148-154,60-75`; DOC 7180 | |
| F | Walk-end `done` for `Covered` and heal jobs: about 38,000 heal jobs a day ended `done`, mostly for the same few wallets, and each one queued the wallet again (code comment dated 2026-11-22). A whale is never served from the fold cache, so every such `done` is a full pass | `S/rebuild.rs:79-85`, `S/walker.rs` `JobEnd::for_walk` `Covered => Done` (`S/history/pg.rs:904`) | |

Why the extra `fold_page_tx_rows` executions (2.48 per distinct text against 1.99): other callers issue the same count statement with texts that repeat: the writer's checkpoint catch-up asks `wallet_page_size(head_height, MAX)` on every run and re-runs a waiting wallet on every 30 s tick (`S/events/ckpt.rs:56,520`), the lineage `small_read` of `(0, MAX)` once per rebuild (`S/ckpt_lineage.rs:762-770`), hot seeds ask `(0, MAX)` (`S/events/task.rs:1397`), and `walker.rs:311`. That is INFERRED from the call sites, not measured.

Confidence:

- About 90 percent that the doubling is whole-wallet repeat passes over the same bounds, not per-page repeats inside one pass (the code issues each page once per pass and the torn re-read touches only torn pages).
- About 45 percent that path A (lineage cut then fold fall-through in one rebuild) is the largest single contributor, because it is the only path that is deterministic per rebuild and gives exactly two passes. Paths B to F add passes and cannot be separated from A with the numbers given. I would not put more than 20 percent on any one of B to F.
- What would separate them in `system.query_log`, stated as measurable facts only: the `user` column (`wt_walker` vs `wt_api` splits walker from API folds), the time gap between repeats of one text (seconds for A, 30/60/120 s for B, minutes for E), and the counters `wt_rebuild_total{outcome,reason}`, `wt_ckpt_lineage_total{outcome}`, `wt_ckpt_lineage_withheld_total{reason}`, `wt_fold_warm_total{trigger,outcome}`, `wt_fold_paged_total`.

## 2.5 Cursors and progress

| Loop | Cursor / marker | Where stored | Advanced | Atomic with the work? | Crash between work and cursor |
|---|---|---|---|---|---|
| Writer lane | `w1.confirmed`, `w2.confirmed` (+ `*.confirmed_block_ms`, `finalized`, spend watermarks) | ClickHouse `watermarks` | at most once per second per lane, only after every table's rows at or below it are acked | no (separate insert after the data inserts) | resubscribe from cursor minus 64; rows rewritten identically; if the provider refused the slot a `replay_window_exceeded` gap row is written |
| Writer membership | `armed_log` | ClickHouse | on every applied filter | no | seeded from `armed_log` on boot, then the 30 s read |
| Walker walk | `coverage_span` (chain, address, parser_version, source, flags, from_height ... generation) | Postgres | every 10 pages per lane and at lane end | after the page inserts are acked (I1) | up to 10 pages re-walked, credits spent again |
| Walker job | `walk_job.state`, `attempts`, `credits_spent` (heartbeat total, never delta), `head_at` | Postgres | claim, 60 s touch, finish | no | stale requeue after 300 s |
| Rederive | `wallet_derivation.resume_version`, `resume_height`, `resume_at` | Postgres | every 20 pages after the producer flush (`REDERIVE_CHECKPOINT_PAGES`) | after acks | up to 20 pages redone; a newer span written after `resume_at` makes the checkpoint stale and the run starts from genesis (`migrations/20261109120001`) |
| Rederive sweep | `wallet_derivation.parser_version`, `tried_version`, `tried_at` | Postgres | marked tried BEFORE queueing, recorded clean only at the end of a full-range run | no | retry window 6 h unless the run loaded nothing (try handed back) |
| Heal | `gap.state`, `attempts`, `last_attempt_at` (Postgres); evidence cursor over `gap_log` is in memory only | | per pass | no | after a restart the evidence read starts from `gap_log` time 0 and re-scans the whole table at up to 100,000 rows per 60 s pass (`EVIDENCE_START_MS` 0) |
| Intake, KOL, follow-up | `IntakeBook` and recheck times in memory; budget rows in Postgres | | | | all wallets are checked again after a restart |
| Durable rebuild request | `wallet_rebuild_request.seq`, `attempts`, `not_before` | Postgres | claim (lease), clear by `seq`, fail with back-off 1 min doubling to 1 h | cleared only after a good rebuild | lease expires after 30 min, row served again |
| Card seed sweep | per-pod back-off map in memory; the ask is `ON CONFLICT DO NOTHING` | | | | restart forgets back-off; duplicates are dropped by the conflict rule |
| Stored card head | applied key (height, tx_index, signature), `ledger_txs`, `ledger_rows`, `ledger_max_recorded_at_ms`, `fold_version`, `stale`, floor | ClickHouse `wallet_card` | every card write | head written after its positions | a torn whole card is invisible (its rows sit in the slot the head does not name) |
| Checkpoint lineage | wallet row at key K with tx count N, plus one row per asset | ClickHouse `pos_ckpt` | each `advance_ckpt` | one advance insert set | head re-read on the next wake; refusals ask a rebuild |
| Fold cache | ledger version probe `(count(), max(recorded_at))` | RAM | per read | | lost on restart |

Is there a cursor that says "this wallet's summary reflects the ledger up to X" and avoids a full re-read? Yes, two: the stored card head (applied key plus ledger version) and the checkpoint lineage head (K, N). The API serves a stored head only when `card_read` accepts it (`S/api/card_read.rs:1-40`): not flagged off or denied, a servable head exists (no row of its base newer than the head, no foreign base row at or above `base_ver`, no fence, same `fold_version`, not `stale`), it is not older than this process's own fold summary, and its USD is whole or native-only for the same rate epoch (otherwise `Refold`). It is NOT trusted, and the read falls to a fold, when any of those fail, when `WT_READS_FROM_CARD` is off or the wallet is in `WT_READS_FROM_CARD_DENY`, when the endpoint needs aggregates the card does not store (`not_in_card`), or when the head read takes more than half the fold deadline. On the writer side a checkpoint head is trusted for per-trade advance but is re-verified every 15 min by the prefix check (`PREFIX_CHECK_EVERY_MS`, `S/events/ckpt.rs:84`) and refused for any late tx, a tail over 4,096 rows, or a rate or quote wait over 600 s.

## 2.6 Retries and backoff

| Retry | Policy | Can it cause a whole-history read? | Site |
|---|---|---|---|
| gTFA request | 3 retries, 500 ms doubling plus up to 50 percent jitter, 60 s timeout, paced by `HISTORY_RPC_MAX_RPS` | provider side: no; it retries one request | `S/history/gtfa.rs:608-624,800-807` |
| Walk deadline (240 s) | job back to `queued`, resumes from spans, credit order puts it behind jobs that spent less | no (resumes), unless spans are missing | `S/history/pg.rs:902-909`; migration `20261104090001` |
| Provider behind its window | 2 s pause then requeue | no | `S/walker.rs:116-121` |
| Store failure that may pass | job requeued after 5 s `ERROR_PAUSE` | no | `S/walker.rs:114-117` |
| Job run cap | `MAX_JOB_RUNS` 10,000 then failed | | `S/walker.rs:134` |
| Rederive that may succeed later | requeued after error pause doubling to 60 s, fails at its 4th run; sweep rederive fails and waits 6 h | CH side: yes, a rederive restarts from genesis when no valid checkpoint exists. Provider side: never (zero credits) | `S/walker.rs:138-141,1266-1283` |
| Heal attempts | wait min(60 s x 2^(n-1), 6 h) from the LAST attempt; 10 attempts, then once a day | provider side: re-walks the hole range only | `S/history/heal.rs:108-114,121-139` |
| Block-served heal job | parked 60 s when the gTFA cap refuses; falls back to gTFA after `BLOCK_DEFER_RUNS` 60 runs | | `S/walker.rs:266-271` |
| Rebuild | failed: once more; withheld: 30, 60, 120 s; request drain failure: back-off 1 min doubling to 1 h; share refusal 3 times in a row: parked 24 h | CH side: every retry is another full paged read for a whale | `S/rebuild.rs:145,590-600`; `S/rebuild_request.rs:94-107` |
| Checkpoint lineage | back-off 1 h in memory; tail catch-up retry 3 times at 200 ms | | `S/ckpt_lineage.rs:90-97` |
| Writer batch | same rows, new id, 250 ms doubling to 30 s | | `S/writer.rs:193-194` |
| Writer ckpt run | `HEAD_RETRIES` 3 when the head moves; 60 s run timeout; read errors back off to 300 s; rebuild asks back off 30 s doubling to 30 min | | `S/events/ckpt.rs:64-80`, `S/events/task.rs:83` |
| Hot seed | failed seed not retried for 60 s; evicted wallet 1 h; too big 1 h | a seed is a full `FINAL` wallet read (<= 196,607 rows) | `S/events/hot.rs:58-74` |
| Stream | resubscribe backoff 1 s to 30 s; overflow resume backoff 1 s to 5 min | | `laserstream.rs:122-124`; `pipeline.rs:130-131` |
| Postgres NOTIFY / listeners | relisten after 5 s; missed notices fold cold on first read | | `S/fold_warm.rs:541-551` |
| API to ClickHouse | no retry; `LaneBusy` becomes 503 `lane_busy` `Retry-After: 1`; unsettled snapshot 503 `ledger_moving`; a ClickHouse 202 is not in the permanent list, so it is retryable inside the tracker and surfaces from the API as HTTP 500 `store_error` (st-api turns other 5xx into 502 `tracker_error`) | | `S/api/mod.rs:458-486`; `S/store/mod.rs:1037-1049` |
| st-api to tracker | none on reads; prewarm 3 retries | | 1.7 |

Whole historical reconstruction from a retry, by kind: provider history re-walk happens only for an `initial` job on a wallet whose spans do not prove history (never-walked or lost spans) and for heal ranges; ClickHouse-side full re-reads happen on every whale rebuild retry, every rederive restart without a valid checkpoint, and after a writer restart for each wallet that trades (hot seed). A `FOLD_VERSION` bump (now 16) invalidates every stored card (head is keyed on `fold_version`); a `PARSER_VERSION` bump (now 13) queues a zero-credit rederive for every wallet with an older span.

## 2.7 Polling frequency: periodic ClickHouse reads by design

Counts are upper bounds from the code's intervals. Pod counts: writer 1, walker 2, API 2.

| Loop | Statement(s) | Interval | Calls per day by design |
|---|---|---|---|
| Epoch watch | latest epoch | 10 s | 8,640 (writer) |
| Walker intake | `armed_set` (GROUP BY the whole `armed_log` of the chain, up to 1,000,000 result rows) + coverage reads | 30 s | 2,880 per pod, 5,760 total |
| KOL feeder | `armed_set` | 60 s | 1,440 per pod, 2,880 total |
| Follow-up | `armed_set` | 60 s | 1,440 per pod, 2,880 total |
| API coverage | `armed_set` + cursors, cached 15 s per process | per coverage read, at most one per 15 s per pod | up to 5,760 per pod |
| Card seed sweep | card heads (256 wallets) + servable read | one per tick while a pass runs, pass every 15 min | about (armed / 256) x 2 reads x 96 passes per pod per day |
| Request drain | none in ClickHouse for the claim; a rebuild reads pages | 30 s | up to 4 rebuilds per pass |
| Heal | `gaps_after` (up to 10 pages of 10,000) + `gap_open` in Postgres | 60 s | 1,440 passes per pod; after a restart, up to 100,000 `gap_log` rows per pass until caught up |
| Span audit | span rows vs ledger rows | 600 s | 144 per pod |
| Governor probe | one query over `system.*` | 5 s | 17,280 per pod |
| Size monitor | disk size | 300 s | 288 per pod |
| Prefix check | `wallet_tx_count(0, head_height)` plus `wallet_rows_between_capped(height, height + 1, 4,096)` plus a head read | per checkpoint wallet every 15 min, at most 8 per 30 s tick | at most 23,040 per day (cap binds when over 240 checkpoint wallets are due) |
| Checkpoint catch-up | head read, size count, tail read, touched asset rows, advance insert | per wake; waiting wallets re-run every 30 s tick, 64 runs per tick | not bounded by time, bounded by trades |
| I6 check | one full `FINAL` wallet read (<= 196,607 rows) | 300 s | 288 |
| Hot seeds | size count + `wallet_rows_capped` | per first trade of a wallet after boot or eviction | bounded by 2 concurrent |
| Writer rate book | `sol_usd_minute` reads | on a miss, one in flight | on demand |
| Rate refresher (API, walker) | Postgres shared minute and hourly tails, ClickHouse own minutes | 60 s; daily full reload | 1,440 per pod |
| Live SOL/USD | Redis GET | 5 s | 17,280 per pod |
| Walk workers | `walk_dequeue` in Postgres | 5 s idle poll | 17,280 per worker, 4 workers |
| Upkeep | touch, requeue, depth in Postgres | 60 s | 1,440 per pod |
| Membership read | shared Postgres | 30 s | 2,880 |
| Shadow checks | bounded by hourly quotas | hourly | P-2 200, P-3 100, P-5 480 wallets |

## 2.8 Backlogs and backpressure

| Condition | What happens | Site |
|---|---|---|
| Walk jobs pile up | Postgres queue grows; claim order is priority, fewest credits, oldest; `wt_walk_queue_jobs{state}` exported; stale requeue and daily wake keep moving; budget exhausted: jobs `budget_wait` until the next UTC day | `S/store/pg_queries.rs:587,686`; `S/walker.rs:2060` |
| Card queue (4 x 4,096) full | the write is dropped and the card owes an invalidation, retried every 5 s; the read path then folds | `S/store/card_store.rs:1881-1916` |
| Rebuild queue (1,024) full | `skipped/queue_full`; overflow flag; the sweep re-queues (at most every 300 s). On 2026-11-22 about 36,000 submits a day were dropped this way | `S/rebuild.rs:79-85,862-882` |
| Hot book over `WT_UI_HOT_POSITIONS` | least recently used wallets evicted; evicted wallet not re-seeded for 1 h; memory watchdog evicts half at 85 percent and drops all at 92 percent | `S/events/hot.rs:74`; `S/memwatch.rs:40-44` |
| Fold row budget has no room | `room_for_page` false: first try to cut to the card rollup, else `PagedError::NoRoom`: 503 `fold_refused` (API) or rebuild `refused`; refusal remembered 600 s; a wallet whose own fold exceeds the whole memory share, refused 3 times, is parked 24 h | `S/api/paged_fold.rs:466-530`; `S/fold_cache.rs:247`; `S/rebuild_request.rs:103-107` |
| ClickHouse slow | writer: statement timeouts 10 s send, 30 s end; batch resent; unacked rows hold the cursor; at 200,000 rows buffered promotion stops, both lanes close and replay later | `S/store/ch.rs:138-147`; `S/pipeline.rs:2241` |
| ClickHouse 202 TOO_MANY_SIMULTANEOUS_QUERIES | the lane gates exist so this is rare (`wt_ch_lane_wait_seconds`); if it happens it is a retryable `Server` error (not in the permanent list) | `S/store/lane.rs` header; `S/store/mod.rs:1037` |
| ClickHouse timeout (159) | `is_server_timeout`: a rederive size probe continues in bounded pages; a fold read fails and retries as above | `S/store/mod.rs:1057`; `S/walker.rs:1614-1618` |
| Walker lane paused (governor level 0) | workers stop claiming; intake pauses; 3 failed probes in a row pause; first good probe resumes at level 1 | `S/governor/mod.rs:57-90` |
| Memory pressure on the writer | soft 70 percent: pause shadow and prefix checks, refuse hot seeds; hard 85: evict hot state to half; critical 92: drop it | `S/memwatch.rs:36-56` |

Server profiles in force by the script (`scripts/clickhouse/wt-ch-users.sh:102-146`; SQL objects, live values not verifiable here):

```
wt_live:   priority 1, max_threads 2 (max 4), max_memory_usage 1 GB, max_memory_usage_for_user 2 GB,
           max_concurrent_queries_for_user 11, max_execution_time 30
wt_api:    priority 1, max_threads 2 (max 4), max_memory_usage 1.5 GB, for_user 3 GB,
           max_concurrent_queries_for_user 56, max_execution_time 10
wt_walker: priority 20, max_threads 1 (max 4), max_memory_usage 500 MB (max 1 GB), for_user 2 GB,
           max_concurrent_queries_for_user 10, max_execution_time 120
wt_schema: priority 1, max_threads 1, 1 GB, max_concurrent_queries_for_user 4, max_execution_time 60
```

The manifest header states the intended arithmetic: writer lane permits 8 (cap 11), API 12 per pod, "3 x 12 = 36 of the 54" with the writer's shadow reader on top, walker per pod level 2 plus 2 small-read permits (cap 10 for two pods) (`K/st-wallet-tracker.yaml` header; DOC 2359-2360). The page statements add their own cap `max_execution_time = 8`, `max_result_rows = 2000000`, overflow mode `throw`.

## 2.9 Crash and restart per role

| Role | Lost on restart | Recovered from | Reads a restart triggers |
|---|---|---|---|
| Writer (Recreate, 30 s grace, `DRAIN_TIMEOUT` 30 s) | pending finality rows (up to about 3 min of unconfirmed frames), hot state, checkpoint book, I7 signature guard (48 h, in RAM), writer rate book, recent-pairs dedupe, unflushed batches beyond the drain | `watermarks` lane cursors, `armed_log`, a fresh membership read, stored cards, `copy_outbox` | schema verify queries, `watermarks` + `armed_set` (`S/run.rs:773-800`), epoch claim and second read after `WT_EPOCH_CHECK_SECS` 10 s, first membership read, lane resume from cursor minus 64. Then per wallet: a hot seed at its first confirmed trade (size count + `FINAL` read, two at a time), checkpoint head reads on first wake, prefix checks every 15 min |
| Walker (Recreate, 60 s grace, `SHUTDOWN_GRACE` 20 s) | in-memory rebuild queue, rebuild back-offs, `CKPT_BACKOFF`, `IntakeBook`, heal evidence cursor, card seed back-off, unflushed `WalkBatcher` rows (dropped, not claimed) | Postgres `walk_job`, `coverage_span`, `budget_day`, `wallet_rebuild_request`, `wallet_derivation` | each pod: `RebuildSweep` over finished walks of the last 24 h, whole `gap_log` re-scan from time 0, first intake over every armed wallet, first card seed pass, 60 s after boot the first rederive pass |
| API (RollingUpdate) | fold cache, coverage memo, rate book (reloaded: a month of minutes, a year of hours at start), warm-ups | stored cards, Postgres | rate book load, Redis adoption; the first reads fold cold; the PG `LISTEN` loses notices sent while down |

Does a rolling deploy of the writer cause every hot wallet to re-seed? The writer is Recreate: the old pod drains then the new pod starts, so there is a gap with no stream consumer. On start the hot state is empty. Each wallet is seeded at its first confirmed trade after boot, so active wallets are re-seeded as they trade, 2 at a time (INFERRED from `S/events/hot.rs` header and `SEED_CONCURRENCY`); wallets over 196,607 rows go to checkpoint mode instead (head read, not a full read). Code comment (TRE-9327): "1,847 seed reads per 15 min for 19 hot wallets" after a thrash on 2026-11-11 (`S/events/hot.rs:68-74`). A deploy that leaves the stream down longer than the provider's replay window opens a lane-wide gap (INFERRED about 60 s on Yellowstone/Shyft, 1.2).

## 2.10 Hot wallets (bots, thousands of transactions an hour)

Per transaction on the writer:

1. W2 wallets stream failed transactions too. Each frame is decomposed per armed wallet in it; each pair yields one `wallet_tx` row, N `legs` rows, one `raw_tx` row (`WT_RAW_ARCHIVE` default on), plus `slot_log` once per slot.
2. Rows are batched, not per-tx inserts: at most one ledger insert per second or per 10,000 rows, so thousands of transactions an hour cost about one insert a second at most.
3. The hot or checkpoint path runs once per confirmed tx, off the pipeline: `try_send` into a 4,096-event channel and a 16-batch written channel; a full channel drops the event and REST heals it (`S/events/sink.rs:33-36`).
4. Card advances for one wallet are coalesced: consecutive advances of one card that start where the last ended are merged, up to 64 writes per persister turn (`S/store/card_store.rs:1919-1940`).
5. A wallet whose stored rows pass `WT_HOT_SEED_ROWS` (196,607 txs plus legs) is "too big" for the hot book and goes to checkpoint mode: at most 1,024 such wallets, the rest back off 1 h (`S/events/hot.rs:66,84`). A wake while a run is in flight coalesces into exactly one more run (`S/events/ckpt.rs` header).
6. A checkpoint run per wake costs the head read, a size count, a tail read of at most 4,096 txs, the touched asset rows (at most 256) and one advance insert. When the unapplied tail exceeds `WT_CKPT_TAIL_ROWS`, a late tx appears, or the prefix check fails, the writer asks for a whole rebuild: back-off 30 s doubling to 30 min per wallet (`S/events/ckpt.rs:72-74`). The rebuild is a full paged pass on a walker (2.4).
7. The prefix check re-counts the ledger prefix every 15 minutes per checkpoint wallet using a count without `FINAL`; unmerged duplicate rows can read as a mismatch, and a second mismatch invalidates the card and asks a rebuild; after a rebuild ask the wallet is not checked for 6 h (`S/events/ckpt.rs:84-97,1575-1640`).
8. Heal and walks: a bot wallet on W2 with open gaps is healed by repeated jobs; each `done` triggers a rebuild (2.4 F).

Cost summary by statement shape (per wallet): live write path O(1) inserts a second; checkpoint advance 3 to 5 small reads per wake; rebuild a full read of the wallet, `2 x pages` count statements plus `2 x pages` page statements per pass.

## 2.11 Time per wallet: deadlines and metrics

| Deadline | Value | Site |
|---|---|---|
| Walk run | 240 s | `S/history/mod.rs:198` |
| gTFA request | 60 s | `S/history/gtfa.rs:621` |
| Rebuild request serve | 20 min (`REBUILD_TIMEOUT_MS`); lease 30 min | `S/rebuild_request.rs:86-92` |
| Fold read for the API | 1.8 s; marks 1.5 s; proxy 2.5 s; st-api guard 2.75 s | `S/api/mod.rs:93-107`; st-api 1.7 |
| Checkpoint run | 60 s; unvouched catch-up 5 s; seed read 10 s | `S/events/task.rs:78-89` |
| Page statement | `max_execution_time` 8 s, 2,000,000 result rows | `S/store/ch_queries.rs:396-428` |
| Client ClickHouse read | 15 s; insert send 10 s, end 30 s | `S/store/ch.rs:138-147` |
| Lane permit wait | live 5 s, API 2 s, walker 30 s, lineage small read 30 s | DOC 2360; `S/ckpt_lineage.rs:102` |
| Prewarm cold fill wait | up to 4 s | `S/fill_flight.rs:67` |
| Fold in flight past request deadline | keeps running detached | `S/api/mod.rs:82-93` |

Metrics that record duration or age (names from the code):

- `wt_walk_run_seconds{kind,end}`, `wt_walk_rpc_seconds`, `wt_walk_batch_insert_seconds`, `wt_walk_pages_total`, `wt_walk_queue_jobs{state}`, `wt_walk_jobs_total{kind,end}`, `wt_credits_total{lane}`.
- `wt_rebuild_seconds{outcome}`, `wt_rebuild_total{outcome,reason}`, `wt_rebuild_request_queue_depth`, `wt_rebuild_request_oldest_age_seconds`, `wt_rebuild_request_claims_total`, `wt_fold_seconds`, `wt_fold_paged_total`, `wt_fold_paged_no_room_total`, `wt_fold_warm_total`, `wt_fill_first_card_seconds`.
- `wt_ckpt_lineage_total`, `wt_ckpt_lineage_withheld_total`, `wt_ckpt_advance_total`, `wt_ckpt_prefix_check_total`.
- `wt_stage_seconds{stage}`, `wt_stage_errors_total`, `wt_ch_query_seconds{query}`, `wt_ch_lane_wait_seconds{lane}`, `wt_pg_query_seconds{db,query}`, `wt_redis_seconds{op}`, `wt_http_seconds{route,status}`.
- `wt_cursor_lag_seconds`, `wt_promote_lag_seconds`, `wt_gap_open_age_seconds`, `wt_rate_book_age_seconds`, `wt_sol_usd_age_seconds`, `wt_governor_probe_seconds`, `wt_copy_group_lag_seconds`.

Queue age exists only for the durable rebuild requests (`wt_rebuild_request_oldest_age_seconds`) and open gaps (`wt_gap_open_age_seconds`). The walk queue exports depth only, not oldest age; per-job time in queue is not a metric.

## Could not determine (Part 2)

- The exact split of the 2026-11-22 repeats among paths A to F in 2.4. The code allows all of them; the numbers given cannot separate them.
- Live `max_concurrent_queries_for_user` and memory limits on the server (SQL objects, not in the repo).
- The real count of checkpoint-mode wallets, armed wallets, whales over `WT_FOLD_PAGE_TXS`, and `done` jobs per trigger, which set the real call rates in 2.7.
- Whether either walker pod's rebuild sweep ran twice on 2026-11-22 (depends on deploys and queue overflows).
- Actual provider replay window in prod (depends on the live provider, 1.2), which decides whether a writer restart opens lane-wide gaps.
- Tokio worker thread counts (INFERRED).

---

## Appendix A. Where the architecture doc or code comments disagree with the code

| # | Statement | Code | Site |
|---|---|---|---|
| 1 | `S/api/monitor.rs:2-6` and DOC 5508: `POST /v1/monitor` is "served from the fold cache only, no ClickHouse read" | Monitor reads stored card heads first (`card_read::read_heads`, one batched ClickHouse read) and falls back to folds | `S/api/monitor.rs:483,532`; `S/api/card_read.rs:1-40` |
| 2 | `S/run.rs:1312-1315`: the API warm listener is "None while the walker rebuilds the cards itself (WT_REBUILD_IN_WALKER)" | `spawn_listener` returns `None` only when `WT_API_FOLD_WARM` is off or there is no own Postgres; the default is on and the manifest does not turn it off. The walker rebuild and the API warm-up both run | `S/fold_warm.rs:510-538`; `S/rebuild.rs:109,189-191` |
| 3 | `S/walker.rs:1-37` module doc lists intake, workers and upkeep as the walker's loops | the walker also spawns heal, span audit, governor, KOL feeder, follow-up, rederive sweep, rebuild lane, rebuild sweep, request drain, card seed sweep, rate refresher | `S/walker.rs:452-735` |
| 4 | `S/walker.rs` module doc: credits "unlimited by default (`WT_WALK_DAILY_CREDITS` = 0)" | prod sets 1,000,000 (and DOC line 39 says so) | `K/...walker.yaml:219` |
| 5 | Migration `20261024150001_wallet_card.sql` creates Postgres `wallet_card` and `pos_state`, and `pg_queries.rs:130-139` still lists them as own tables | the cards live only in ClickHouse; the own Postgres card store was removed (TRE-9464) | `S/store/card_ch.rs:1-6` |
| 6 | `S/history/heal.rs` comments say "one reconciler per chain" | each of the 2 walker pods runs its own reconciler | `S/walker.rs:593`; DOC 7173-7176 |
| 7 | `S/events/ckpt.rs:422-424` refers to a Postgres card backend without checkpoint rows | no such backend remains | `S/store/card_ch.rs:1-6` |
| 8 | `K/st-wallet-tracker.yaml` header: `WT_UI_HOT_POSITIONS` default 200,000 in code, prod overrides to 50,000 | consistent, listed so the override is not missed | `S/events/config.rs:42`; `K/st-wallet-tracker.yaml:245` |
