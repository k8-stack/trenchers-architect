# ClickHouse Production Architecture — Final Decision

**Status:** LIVING TARGET of the ClickHouse optimization program (`00-plan.md`). Baseline = the 2026-10-01 final decision below; each program unit revises the sections it settles and adds a changelog line.

**Changelog**
- 2026-10-23 · Program state roll-up (docs sync): 14 issues in `solving/`. Closed or fully live: 1 exact counters (25.4 → ~0.8 TB/day), 2 Global Fees Paid, 3 phantom trades (confirmation gate + live retraction), 6 transfers backfill (5.4 TB/day → <1 GB), 10 durable write log (always on, prod `515ee6e1d`). Live in part: 4 coverage (~0.3 TB/day), 5 cohorts (re-derivation running), 7 ATH (A+B live; pruned C regressed, rolled back st#3865), 11 trader analytics (step 1). Researched, awaiting go: 8 chart 1s, 9 holder reads, 12 candle repair, 13 point lookups, 14 insider graph (Helius). Reads: 68.7 TB/day (10-05) → 38 (10-19) → 72-85 (10-20..22) from one-time sweeps and the issue 7 regression. Prod ClickHouse still has no backup. Decision 14 still PROPOSED.
- 2026-10-19 · Issue 6 (TRE-6770) DONE: receipts are the only proof path, both flags and the every-minute reads deleted (st#3590, prod `97913ebbf`); ClickHouse reads of the transfers backfill 5,458 GB (10-16) → 0.72 GB (10-18) and 0.36 GB (10-19); 0 lost rows, 0 re-walks; 0 Helius credits added by the fix.
- 2026-10-16 · Issue 6 (TRE-6770): the transfers backfill proves its rows from writer commit receipts instead of reading `pulse.transfers` every minute (~5.7 TB/day read_bytes → 0), and holds its open capped rows in RAM; both behind default-off flags, PR to dev. Principle for the redesign: a producer that hands rows to the writer learns their outcome from the writer, not by reading the table back.
- 2026-10-06 · Decision 14 PROPOSED, not approved (`redesign/DECISIONS.md`): ATH carries coverage; one bounded fold of 06-12..08-20 trades (~35-40 GiB once) replaces ~1.83 TB/day of lazy seeding; maximum held at (token, day) grain so it can be corrected (candidate: `pulse.mint_daily`, which would make `pulse.mint_price_summary` redundant; step 5 decides).
- 2026-10-06 · Decision 13 (dev ratio) APPROVED: per-creator running counts updated on create and graduation, one creator identity, window scope labelled, per-dev lifetime fill off. One-time lifetime baseline deferred (`redesign/BACKLOG.md` U3).
- 2026-10-06 · Decision 12 APPROVED. Decision 13 PROPOSED (`redesign/DECISIONS.md`): dev ratio becomes per-creator state updated on create and graduation (removes ~1.47 TB/day of re-counts); window scope kept and labelled; one creator identity; lifetime chain fill off (Helius refuses the classic read; 0 fills in 7 days).
- 2026-10-06 · Decision 5 and question 11 SKIPPED by Anand. Decision 12 PROPOSED, not approved (`redesign/DECISIONS.md`): `pulse.cohorts` is the authoritative store of launch-cohort membership (one row per token and rule version); restores read it and never re-scan (removes ~1.3 TB/day of bundle re-scans); recompute only when launch-window rows or the rule change; durable "cannot be determined" (removes ~0.34 TB/day of 10-minute retries); union merge across rule versions replaced. No schema change expected.
- 2026-10-05 · Decision 5 PROPOSED, not approved (`redesign/DECISIONS.md`): quote-asset cards (543 mints) are live-only from first sighting and labelled tracked; the pool probe on `pulse.trades` (4-6 TB/day, ~450-500 kills/day, no walk ever started) is removed upstream; live-era gap repair is kept. No schema change.
- 2026-10-05 · R3/R4 analysis (`redesign/R3-R4-fee-state-and-bots.md`): the fee total's source of truth is the rollup's fee column over stored canonical trades; today's card values are not used; the bot keeps reading only its signal frame, which gains amount + coverage; ClickHouse stays off the bot path, enforced by a build check. Removes `pulse.exec_fee_inflated` and the 0139 fee column on `pulse.token_card` from the target.
- 2026-10-05 · R1/R2 analysis (`redesign/R1-R2-counters-and-fees.md`), proposal not yet benchmarked: additive per-token quantities (lifetime counters, Global Fees Paid) have one durable home, `pulse.mint_daily`, read by token; cards are derived from it plus an in-memory pending set; durable writes are gated on confirmation; verification is exact and complete without lifetime scans (written-cell check + day identity). Candidate organization for `pulse.mint_daily`: key `(mint, day)` kept, single partition, small granules, signature states out of the hot row, one summed fee column. Contributes one raw-trades access pattern to step 5: a token's rows for one day. Supersedes the earlier superseded-decision notes about fee activation and retraction mechanics.
- 2026-10-05 · Decisions D1c, D2d to D2f (`redesign/DECISIONS.md`): additive answers (counters, volumes, fee totals, rollup cells, candle volume) are modelled as durable state + increments + retractions; live values are optimistic and the authoritative value converges to the canonical finalized trade set by incremental correction, never by rebuilding a token's history. Raise-only counters and totals do not satisfy this. Fee accounting starts at its own recorded activation; existing card totals are not a baseline.
- 2026-10-05 · Decisions D1a, D1b, D2a to D2c (`redesign/DECISIONS.md`): the reference for all correctness is the canonical, de-duplicated set of finalized trades (phantom rows are a defect, not data); exactness is continuous, not next-day; Global Fees Paid is a tracked running total from an activation point with three distinguishable states (unknown, tracked since, lifetime), and the historical fee backfill is out of scope. Supersedes the earlier changelog note that the fee backfill needs source transactions as a to-do: it is now only a note for a possible later project.
- 2026-10-05 · Decisions D1 and D2 (`redesign/DECISIONS.md`): counters must be exact (the post-write verification is redesigned, not sampled or removed); Global Fees Paid is the complete historical total, backfilled once and then kept as an exact running total read as stored state, preferably in an existing token-state table. Note for the target: fee legs are absent from `pulse.trades` before 2026-09-16, so that backfill needs source transactions, not stored trades.
- 2026-10-05 · Redesign Step 1 COMPLETE (`workload-map.md`): 67.9 of 68.7 TB/day mapped across ~110 statements. KEEP ~2.0 TB/day; FIX UPSTREAM 57.0, PRECOMPUTE 3.4, REMOVE 3.2, MOVE TO MEMORY 2.7. Forecast after the verdicts ~4-7 TB/day with no table change, so the < 5 TB target is mostly a matter of removing work. The workload the new schema must serve is `workload-map.md` §8 (lifetime counters and bounds from the rollup, top traders, chart windows, tape first page, historic marks, cold token open, launch cohorts and transfers for unseen tokens, identity, AI tools, monitoring). Raw-trades reads by token are a small part of what survives; the trades layout must be re-derived in steps 2-5 from that list, not from today's 98.8 % mint-filter share.
- 2026-10-05 · Redesign plan order revised (`01-redesign-plan.md` §4): a schema-free "query requirements and logical query review" step now sits between the workload map and access-pattern analysis; physical query tuning happens once, in step 6, against the new schema. Consequence for this document: nothing in §G (schema) or in the query sections is a settled target until steps 2 to 5 produce it.
- 2026-10-05 · Redesign Step 1 workload map (`workload-map.md`, evidence `evidence/2026-10-05-A1/`), four areas = 50.4 of 68.7 TB/day. None contains a query the schema must serve: `counters_rebuild` (26.4 TB) is a post-write audit of a rollup answer already served, over the mint's lifetime; `exec_fee` (7.8 TB) re-reads a total computed at ingestion because the card loses it; `coverage_lookup` is mostly a pool probe (8.1 TB, 700 kills) for a walk that never starts; `terminal_completeness` polls for rows this process wrote; the ops lane is unbounded ad-hoc analysis through the ops MCP. All verdicts FIX UPSTREAM / MOVE TO MEMORY / REMOVE; forecast ~45 TB/day gone before any table changes. The gate is healthy; `rollup_refused` 36.5 % is a metric artefact (fee door closed by construction).
- 2026-10-05 · Redesign plan written (`01-redesign-plan.md`, brief in `redesign/00-BRIEF.md`): the data model and query layer are redesigned together from product use cases and the measured workload, in 8 read-only steps (A1 workload map … A8 diagnosis). Measured the same day (`evidence/2026-10-05-dashboard/lanes.txt`): the indexer's background lane reads 58.4 of 68.7 TB/day (85 %) and owns 98 % of lost queries; users read 4.7 TB. Consequence: the §G schema (Stage S) is a candidate to be re-justified after A1, not the settled target.
- 2026-10-05 · Scoreboard "Now" filled before any optimization unit (`evidence/2026-10-05-dashboard/`, picture (artifact no longer available; data in `evidence/2026-10-05-dashboard/`)): 67.7 TB/day read, 3,743 kills/day, disk busy 70 %, `counters_rebuild` 41 % of reads. Stage U (use-case review) added to the plan: each query family is judged on whether it should exist and where its answer belongs before it is tuned.
- 2026-10-03 · P2, P3, P4a, P4b DONE on prod, measured ~24 h after deploy (`evidence/2026-10-02-post-deploy/`): 99.92 % of SELECTs named (rest = human sessions), 91 shape ids; 12 optimization alerts healthy and behaving as predicted; 38 scoreboard series; app metrics live. First by-name costs (24 h): `counters_rebuild` 22.8 TB read, 12.2 M rows/call, 2,525 client-side cancels; `terminal_completeness` 0.62 TB; `mint_daily_counters` 0.15 TB. Live ingest freshness p95 8.6 s (observation for Stage W).
- 2026-10-02 · Deployed to prod as main 200010ba4 (promotion #2995, 13:22 UTC): P2 shape ids live from 13:00 UTC hour (99.9 % of finished queries carry `shape=<id> lane=<lane>` by 14:00); P3 alerts; P4b app metrics; P4a rollup applied 18:48 UTC.
- 2026-10-02 · Q-F1 fix wasteful callers (`queries/Q-F1-fix-callers.md`, PR st#3014, not merged): candle-repair dedup bounded to the day's slot range ±1,500 (50.8 → 20.8 M rows/call, same per-mint counts; ~10.6 → ~4.0 TB/day); transfers-backfill worklist read once per 50,000 rows instead of per 200 (5,448 → ~22 reads/day; FINAL kept, measured cheaper than LIMIT BY); creator_repair walk without DISTINCT (2.02 M → 284 k rows, ~20x less memory); gap_heal rebuilds get a fixed 15 s deadline, never started on a leftover (removes ~500-900 Code 159 kills/day). Kill switches per family. Expected total ~12.4 → ~4.1 TB/day; after-numbers pending deploy.
- 2026-10-02 · Stage S schema review (`tables/SCHEMA.md`): target DDL + 12-question checklist for all 26 REDESIGN tables (incl. `wt.fills`, `wt.token_identity`; new cards `txs_undecodable`, `ingest_breaks`), codecs measured on prod samples with a local 24.8.14.39 lab: 375 → ~244 GiB at today's rows (trades 173 → ~110 B/row), point reads 36-202 k → ≤ 3.6 k rows. Cross-table: deployed 2-tuple candle ordinal adopted for `mint_daily` too (no state-type change), `RMT(ingest_version, is_deleted)` + `lane`, dedup window 10,000, String + ZSTD kept (signature 64.75 B/row vs 64 for FixedString), granularity 256 for point tables. **Overturns §G** (to be rewritten in Stage T): G.1 no `sig_hash` (+8 B/row, no reader), granularity 4096 not 8192, `side` stays LowCardinality; G.3 transfers TTL 90 d not 13 months; G.4 candles_1m granularity 1024, `formula_version` deferred to C#18, no 6 h age rule on candles_1s; G.5 `mint_daily` `PARTITION BY tuple()` (15 dust partitions cost 15 granules/read) without age rule, `exec_fee_lamports` UInt64, no last_price/priced_*/uniq_traders, add first/last_price_ts + fee_model; G.5 `trader_pnl_daily` no `p_by_trader` (+155 % bytes, needs `deduplicate_merge_projection_mode`; KOL path by experiment) and 90 d TTL kept; G.6 `holder_state` zero-balance TTL replaced by `is_deleted MATERIALIZED balance_raw = 0` + weekly `OPTIMIZE FINAL CLEANUP` (TTL could resurrect old versions); G.7 no `min_age_to_force_merge_seconds = 300` on point tables, no `creates.p_by_slot`, `p_by_creator` widened, search skip indexes dropped on creates/token_card.
- 2026-10-02 · Stage I `wt` gap closed (read via admin kubectl, read-only): `wt.fills` 1,253 slot partitions for 6.7 M rows (REDESIGN: partition count); `wt.token_identity` 68/76 parts inactive (REDESIGN: cadence, ZSTD(3) on URIs); `wt.wallet_coverage` KEEP; 10 empty `wt` tables confirmed REMOVE.
- 2026-10-02 · P4a live scoreboard (`ops/P4a-live-scoreboard.md`, PR st#3007, not merged): 18 scoreboard metrics as `clickhouse:scoreboard:*` (hourly ops folds + exporter/node rules, published by a leader-only st-indexerd lane) and Grafana "ClickHouse scoreboard"; reproduces P4 exactly on 09-30. New loss path found: `heal_enqueue_refused` 18,114 rows/7 d besides the 28 counted drops. §L metrics list extended (see `TELEMETRY.md`).
- 2026-10-02 · P4b app-side metrics (`ops/P4b-app-metrics.md`, PR st#3003, not merged): client-side ClickHouse latency/outcome/rows per shape in st-indexer and st-api, chart duration/rows by resolution and source, cache hit rates, writer channel fill, rows per insert, flush reasons, ingest freshness, events abandoned on shutdown. §L metrics list extended.
- 2026-10-02 · P2 merged to dev (PR st#2967): every statement carries `log_comment = shape=<id> lane=<lane>` (118 ids, `st_common::ch_shapes`); §G.9/§L query attribution is now the CURRENT state on dev, not yet on prod.
- 2026-10-02 · P3 merged to dev (PR st#2966): group `trenchers.clickhouse.optimization` = 10 alerts + 2 recording rules (FlushContract, NewPartsRateHigh, QueryTimeouts, QueryTimeoutsBurst, ReadonlyRejections, InsertParseErrors, DiskBusy, MutationBacklog, MutationsThrottled, PartsPerPartitionHigh); §L alerts list: these are implemented, DiskBusy routes to slack-infra (no voice page yet).
- 2026-10-01 · Stage Q query catalogue (`queries/CATALOGUE.md`, 27 cards): 49 families cover 57.3 of 60.4 TB/day; ROLLUP 32.6 TB (counters, exec-fee, ATH, coverage/birth from `mint_daily`; top traders/KOL from `trader_pnl_daily`), FIX-CALLER 12.4 TB (candle-repair verification reads 3 FINAL day partitions per 32-mint batch = 10.6 TB; creates FINAL keyset walk; DISTINCT token_card walk), KEY 4.6 TB, BOUND 3.4 TB, GRANULARITY 2.1 TB, CACHE 2.0 TB but 44.5 % of calls; order: Q-F1 → Q-R1a → Q-B1 → Q-C1 → Q-R2 → Q-R1b (needs P1); bounding exec-fee on 09-29 already cut it 27.6 → 3.5 TB/day.
- 2026-10-01 · Stage I inventory (`tables/INVENTORY.md`): 77 storage tables (56 pulse, 8 ops, 13 wt) + 17 views/MVs; 26 REDESIGN hold 99.99 % of bytes and 72 TB/day of reads (top: trades, transfers, creates, mint_daily, holder_state); 17 REMOVE (exec_fee_inflated, dex_checked, wallet_transfers, 5 empty pulse, 9 empty wt); MOVE-OUT watermark and holder_book; new finding: wt.fills has 1,252 partitions for 617 MiB.
- 2026-10-01 · P4 baseline (`ops/P4-baseline.md`, UTC day 09-30): writer-drop figure corrected (5.70 M/7 d was the staging indexer; prod counted drops = 28/7 d, queue saturation 438,684 events 09-26..30); phantom/fork re-lands 270 on 09-30 (was 79-131/day); point-lookup rows/call 36-185 k; rollup answers refused 44.5 %.
- 2026-10-01 · moved into `architect/clickhouse-optimization/`; program started (`00-plan.md`); no unit applied yet.

**Inputs (removed from the working tree on 2026-10-01 at the owner's request; retrievable from git history at commit `cd1b245` and earlier):** the original proposal `clickhouse-production-architecture-2026-09-30.md` (PROP) with its audit `clickhouse-deep-audit-and-redesign-2026-09-30.md` (AUD) and evidence in `evidence/clickhouse-2026-09-30/`; the independent review `clickhouse-production-architecture-independent-review-2026-09-30.md` (REV) with evidence in `evidence/clickhouse-2026-09-30-independent/`; the findings ledger `redesign/FINDINGS.md` (F-159..F-166); and a re-verification pass against production on 2026-10-01 (`clickhouse-optimization/evidence/2026-10-01-verification/`: `verify-review-prod.md`, `verify-review-code.md`, `verify-review-experiments.md`).
**Code:** `solana-terminal` `origin/main` = `99a7270df`. **Server:** `clickhouse-0`, ClickHouse 24.8.14.39.
**Rule of this document:** every section separates **CURRENT** (what runs today, with evidence), **PROP** (what the original proposal said), **REV** (what the review said), and **FINAL** (what will be built). Numbers are measured unless marked *estimate* or **UNKNOWN**.

---

## A. Executive summary

**What is wrong today.** The most-read table (`pulse.trades`, 1.76 B rows, 283 GiB) is sorted by the chain's order `(slot, signature, event_index)` while ~99 % of its read bytes filter by `mint`; a single-mint read costs whatever the bloom filter admits (5-45 M rows), the fully bounded counter rebuild still reads 8.7 M rows per call and dies at its deadline 12.5 % of the time, and the result is 51-67 TB of reads a day for 147 M result rows, ~2,100-2,900 killed queries a day, and a data disk that runs at 65 % average / 87 % p95 busy. Around that root cause: half the table is an incompressible base58 `signature` column; the Blob cold tier is 3,300 frozen parts (1,067 under 10 MiB) that `prefer_not_to_merge` will never compact and that returns network errors on ~3 % of requests; every flush writes six parts and ~20 small tables flush every 5 s (300-700 k parts/day); a 7 MiB table takes ~6,000 `ALTER UPDATE` a day as a lock; candles are repaired with lightweight deletes and re-seeded from Blob-resident raw rows; forked-slot copies are written, kept and folded into every rollup; the writer drops rows when its channel fills and abandons the channel on stop; ~1 M point lookups a day read 8-157 k rows each for one row; and nothing is backed up.

**What should change.** One local tier: `pulse.trades` rebuilt mint-first `(mint, slot, sig_hash, event_index)` with `ReplacingMergeTree(ingest_version, is_deleted)`, **month partitions**, ZSTD/T64/Gorilla codecs, 13-month TTL, on a P30 disk, with Blob demoted to backups and a Parquet archive. A slot-ordered `trades_recent` (3 days) for the slot-window readers. Rows enter ClickHouse only for **Confirmed** slots (stream `slots` filter, per-slot buffer, fail-open), with sequence-based deduplication tokens on every inserter and MV-level dedup, a spill queue and a preStop drain. Candles stay 1 s (MV) → 1 m (chained MV, month partitions) plus a scheduled 1 h rung; everything else folds at read. `mint_daily` becomes the lifetime answer for counters, fees, exec-fee, bounds and ATH (`mint_price_summary` retired); `trader_pnl_daily` gets a trader-first projection. State tables are rebuilt at granularity 512/1,024 with forced merges. No mutations anywhere: claim ledger, partition-swap repair, versioned formulas. Three lane users, `log_comment` on every statement, backups before any DDL, replica + Keeper after the first successful restore.

**What should NOT change.** The engine choices (`ReplacingMergeTree` for facts and state, `AggregatingMergeTree` with `argMin/argMax` ordinals for candles and rollups); the existing 1 s → 1 m candle chain and the Null-table backfill pattern; the 5 s live batch cadence; the fold arithmetic (verified exact against raw); the single writer; the Processed-commitment feed to Redis/WS (only the ClickHouse lane is gated); the `ops.*` rollups and the ft-1 benchmark harness.

**Where this synthesis lands relative to the two inputs.** Of REV's thirteen disagreements with PROP, eleven are adopted (single tier, month partitions, no 5m/15m MV rungs, part-count arithmetic, Confirmed gate, no hash partition on `holder_state`, retire `mint_price_summary`, defer FixedString, bounding is not a phase-1 lever, plateau attribution, replica trigger) because the re-verification confirmed their evidence. Two are modified: closed months are **not** age-force-merged (REV's own T5 experiment shows one late row re-merges a 55 GiB month; a threshold-driven compaction job replaces the age rule), and the gate/ledger machinery is **retired only after** a 14-day parity run shows zero disagreement, not in the same phase as the token change. One PROP element REV kept that this document drops: the FixedString re-encoding stays out of the plan entirely until measured on the new table. Two items neither document settled are marked **UNKNOWN** with the experiment that settles them: the Processed → Confirmed lag on this stream, and the product's raw-retention requirement.

---

## B. Current architecture (CURRENT, evidence-backed)

Sources: AUD §B-§F (2026-09-30 12:50-13:30 UTC), REV §3-§8 (14:00-16:30 and 19:30-21:00 UTC), re-verified 2026-10-01 (`verify-review-prod.md`).

### B.1 Topology and configuration

```
Solana ── Helius LaserStream gRPC, commitment Processed, filters: transactions + blocks_meta + accounts; NO `slots` filter ──▶ st-indexerd (1 pod, Deployment, RollingUpdate maxSurge 1 / maxUnavailable 0)
   decoder → handlers → WriterEvent → one bounded mpsc(100,000) → single writer task → HTTP :8123 as user `trenchers` (default profile), clickhouse-rs 0.13.3
      live lane: flush at 5,000 rows or 5 s (CH_WRITER_MAX_BATCH_AGE_MS=5000 on prod; code default 1000)  ·  old-partition lane for rows ≥ 2 days old  ·  ~20 small-table inserters at 5 s
      insert options on trades/transfers: insert_deduplication_token = 'tb2:<sha256(batch)>:<n>', deduplicate_blocks_in_dependent_materialized_views = 1, log_comment 'writer=… lane=…'
      no client timeout on the live INSERT; retries 1/4/16 s x3 then rows cleared; shutdown does not drain the channel; no preStop; grace 60 s
clickhouse-0  StatefulSet, 1 replica, 24.8.14.39, E4ps_v6 (4 vCPU Arm64 / 32 GB), requests 2 CPU / 24 Gi, limits 4 CPU / 24 Gi, uptime 35 d
   disk default: Premium SSD v1 P20 512 GiB (2,300 IOPS / 150 MB/s, host cache ReadOnly), 50 % used, +4.2-5.6 GB/day
   disk blob (Azure Blob `trenchchcold/ch-cold`, Hot, LRS) behind blob_cached (45 GiB LRU on the same P20): trades 138 GiB / 1,365 parts / 451 partitions; transfers 37 GiB / 1,936 parts / 859 partitions
   storage policies: default; hot_cold = [default (move_factor 0.1)] → [cold = blob, prefer_not_to_merge = 1, perform_ttl_move_on_insert = 0]
   no Keeper, no Replicated*/Distributed tables, no backups (sidecar in the manifest since 07-27, never deployed; last snapshots 07-27 and 06-15), Blob soft-delete/versioning off
   users: `trenchers` (plaintext, default profile, every service) and `ops_mcp_ro` (readonly 2); profiles st_interactive/st_background exist, nobody bound
   server: max_server_memory_usage 20 GB; mark cache 2 GiB (100 % full, 7.07 M files); Blob cache 45 GiB (99.9 % full); merges pool 64; max_concurrent_queries_for_user 56/24/4
readers: st-indexerd background jobs (priority 10, 1 thread, ~90 % of bytes), st-indexerd/st-api interactive (priority 1, 4 threads), st-api unlaned (raw reqwest, 150 s), st-ai, ops MCP; no read carries a log_comment
```

### B.2 Tables that decide the design (`system.parts`, 2026-09-30)

| Table | Engine / partition / ORDER BY / TTL | Rows | On disk | Parts | Partitions | Notes |
|---|---|---|---|---|---|---|
| `trades` | RMT(block_time) / day / **(slot, signature, event_index)** / 60 d → cold | 1,758 M | 283 GiB (145 local + 138 Blob) | 305 + 1,365 | 56 + 451 | `signature` 50.6 % of bytes at 1.02x, `trader` 19.3 % at 1.35x; only `block_time` has a codec; `idx_mint` bloom 56 MiB, `idx_trader` bloom 470 MiB; 173 B/row |
| `transfers` | RMT(block_time) / day / (mint, slot, signature, event_index) / 30 d → cold | 388 M | 38.7 GiB | 92 + 1,936 | 30 + 859 | mint-first already: the live specimen of the "one granule per part" floor |
| `candles_1s` | AMT / day / (mint, ts) / 30 d | 193 M | 12.9 GiB | 167 | 32 | fed by `candles_1s_mv` from trades |
| `candles_1m` | AMT / day / (mint, ts) / 365 d | 69.6 M | 4.7 GiB | 629 | 366 | **fed from `candles_1s`** (`candles_1m_mv`, migration 0015) and from the Null-table re-seed |
| `mint_price_summary` | AMT / tuple() / mint | 2.4 M | 131 MiB | 9 | 1 | fed from `candles_1s` (chained) |
| `mint_daily` | AMT / month / (mint, day) / none | 6.6 M | 1.7 GiB | 46 | 19 | MV from trades with `block_time >= 2026-08-07` |
| `trader_pnl_daily` | AMT / month / (mint, trader, day) / 90 d | 147 M | 10.3 GiB | 24 | 2 | MV from trades |
| `holder_state` | RMT(ver) / none / (mint, owner) / none | 162 M | 8.7 GiB | 16 | 1 | 22 % unmerged duplicates, 36 % zero-balance rows, +240 M rows/month |
| `trades_unpriced` | RMT / day / (reason, mint, slot, signature, event_index) / 30 d | 30 M | 2.8 GiB | 110 | 29 | |
| state tables (`creates`, `token_card`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, …) | RMT(version) / none | 0.2-4.2 M | ≤ 2.1 GiB | 5-14 | 1 | granularity 8,192 (token_card 1,024) |
| `txs_undecodable` | RMT / day / (venue, window_start) | 12.6 k | 7 MiB | 29 (+1,170 inactive) | 10 | ~6,000-6,700 `ALTER UPDATE`/day |

MV fan-out per trades insert: trades → `mint_daily`, `candles_1s`, `trader_pnl_daily`; then `candles_1s` → `candles_1m`, `mint_price_summary` (5 sequential MV inserts, `parallel_view_processing = 0`, trades insert p50 64 ms).

### B.3 Workload (24 h, 2026-09-29/30)

| Class | Count | read_rows | read_bytes | result_rows | p50 / p95 / p99 |
|---|---|---|---|---|---|
| SELECT finished | 1.46-1.47 M (17/s) | 669-705 G | 46.7-49.1 TiB | 147 M | 7 / 129-132 / 879-948 ms |
| SELECT killed (Code 159 etc.) | 2,915-2,917 | 127 G | 14.3 TiB | 0 | 15 s / 60 s / 60 s |
| SELECT rejected before start | 7,010-7,411 | | | | 6,843 Code 164 = one caller failing 100 % |
| INSERT | 285-287 k (3.3/s) | | | written 1.26 G (re-seed day; steady 106-190 M) | 2 / 69 / 99-101 ms |
| ALTER / lightweight DELETE | 6,383-6,432 / 102-130 | | | | deletes p50 5 s |

Amplification 4,547-4,794 rows read per result row. Background lane (st-indexerd, priority 10) = 86-90 % of bytes and 90 % of CPU; killed background queries pull 75-77 % of all Azure egress. Point lookups on state tables = ~1.02 M calls/day (69 % of SELECTs) reading 8.5-157 k rows each. Single-mint scans of `trades` (families 1-8, 10, 11, 17) = ~52 TB = 77 % of SELECT bytes and every kill.

### B.4 Ingestion and correctness facts

- 18.2 M trades/day (15-21 M in September), 17.3 M signatures (1.052 rows/tx), ~87 k mints/day, top 1 % of mints = 46 % of rows; 1.4-1.6 M rows/day diverted to `trades_unpriced`.
- Live cadence 5.0 s now (gap p25-p90 4.97-5.02 s); 1.0-1.35 s from 09-26 13:00 to 09-29 21:00 UTC (parts/day 294 k → 702 k, merge writes 156 → 426 GB/day), unalerted.
- Dedup: content-hash token + MV dedup exist on trades/transfers inserts (`persistence/clickhouse.rs:7364-7437`); `DuplicatedInsertedBlocks` = 38 in 35 days (a re-sealed batch has a new hash); small-table inserters carry no token. 0 exact-key duplicates on a day-old partition; 79-131 fork re-lands/day (same signature, slot +6..29, both copies folded downstream).
- Forks: no `slots` filter → no SlotStatus frames; J7 samples 300 slots of one random hour/day and only records; 3,763 `phantom_finalized` breaks open since 09-10, never closed; the writer keeps the fork copy and rejects the confirmed one (`trade_key_breaks.fork_reinclusion`, `kept = 1`), which lands ~1.5 h later via heal.
- Writer losses: 28 rows dropped on prod in 7 d (`dropped_catchup_too_old`; the 5.70 M figure was the staging indexer, corrected by P4) but 438,684 prod queue-saturation events 09-26..09-30 and uncounted loss paths (channel abandoned on stop, discarded `try_send` results); the channel is abandoned on stop; ~3,000 rows/day dropped on `(signature, event_index)` key collisions (F-153).
- Derived correctness: `candles_1m` == `candles_1s` on 9,724/9,724 buckets; `mint_daily` == raw on 15/15 mints x 10 fields (09-29 `sum(trades)` = 18,209,161 = raw); `trader_pnl_daily` bit-exact 5/5; OHLC differs from raw only for buckets folded before the 09-29 18:00 formula (0.002-0.5 %): a formula-versioning problem, not a fold problem.
- Rollup usage: 42 % of rollup answers in 7 days refused by the gate (`gate_closed` 314,865 + `zero_flag_off` 204,702 of 1.24 M) → raw fallback; the fee tier is structurally closed (`fee_model_current = 0`).
- Repairs: lightweight `DELETE` on candles (0-748/day, 3.5-10 s each), `ALTER UPDATE` claims on `txs_undecodable`, `DROP PARTITION` + re-insert from Blob for `candles_1m` (seed_version 3, nearly finished on 09-30); `candle_repair_queue` 13,078 queued, 99 % never attempted; ledgers (`candle_day_trust`, `candles_1m_backfill_ledger`) end 2026-08-26.
- Transfers: live ingestion 15 M/day in August → ~25 k/day 08-26..09-26 → ~4.5 M/day since 09-28 (source defect, not storage).

### B.5 Infrastructure and cost

E4ps_v6 CPU 1.43 avg / 2.28 p95 cores; memory working set 21.4 GiB avg, 23.5 GiB max (page cache; `MemoryTracking` max 19.0 GB of the 20 GB cap); P20 at 2,010 IOPS avg / 3,313 p95, 140 MB/s avg / 243 p95, 65 % / 87 % busy, 47 % of samples above the 150 MB/s cap (served from the host read cache), 81.6 TB read + 3.2 TB written in 7 days; Blob 189 GB / 65.7 k blobs, 74.7 TB egress in 30 d, 1.58 M NetworkError responses (3.1 %); cost ≈ $377-380/month (VM $177, P20 $81, OS disks $24, Blob $25, egress $64, snapshots $8). AKS cluster and 8/9 node pools in `provisioningState: Failed`; the ClickHouse pod cannot be moved (PDB, 8 cordons in 10 days).

---

## C. Problems, ranked by measured impact

Ranking is by bytes, kills and operational exposure as measured; no scores.

| # | Problem | Evidence | Consequence |
|---|---|---|---|
| 1 | `pulse.trades` key `(slot, signature, event_index)` vs a mint-filtered workload | 94.8 % of trades calls and 98.8 % of trades bytes filter by mint (REV Part 3; re-verified 10-01); EXPLAIN: old mint 222-270 parts / 2-5 k granules, bounded young mint 1,254 granules (AUD §F.1, REV §13.1); ft-1 mint-first A/B 14-250x fewer rows (0092 runbook) | 52 TB/day of single-mint scans, all 2,900 kills, 77 % of Blob egress inside killed queries, disk 65-87 % busy |
| 2 | Cold tier as operated: day partitions + TTL moves + `prefer_not_to_merge` | 1,067 of 1,365 trades Blob parts < 10 MiB; partitions with 293/321/291 parts frozen; 384 + 739 dust day-partitions from history walks; 11 partitions straddle disks; Blob NetworkError 3.1 % of 51 M requests/30 d; 45 GiB cache thrashes (11.8 GB/day evicted) | on a mint-first key the read floor = parts touched, so the dust would cap the re-sort's benefit; Blob errors and 25 ms GETs sit in the serving path |
| 3 | `signature`/`trader` uncompressed | 142.7 GiB (50.6 %, ratio 1.02) + 54.4 GiB (19.3 %, 1.35); no codec on 43 of 45 columns | table 283 GiB where ~185 GiB (105 B/row measured on ft-1) is achievable with ordering + ZSTD |
| 4 | Part churn and unguarded cadence | 300-495 k new parts/day; 6 parts per trades flush; ~20 tables at 5 s; state tables rewritten 190-730x/day; `watermark` 16.5 k inserts/day; the 09-26..29 1 s regression (702 k parts/day, 426 GB merge writes) unalerted | CPU/inode churn, inactive parts, mark cache full of dead entries, insert p50 64 ms |
| 5 | Rows that should never land, and rows that are lost | fork copies kept and folded (79-131/day), 3,763 phantom slots never closed; writer queue saturated 438,684 times in 5 days (prod drops counted: 28/7 d; 5.70 M was staging); channel abandoned on stop; ~3,000/day key-collision drops; restart replays double-fold (F-041) | rollups distrusted → 42 % of rollup answers refused → raw fallback = problem 1 |
| 6 | Mutations as queue and repair | ~6,000-6,700 `ALTER UPDATE`/day (142-144 k part visits, 98 % untouched, 1,170 inactive parts on 7 MiB); lightweight DELETEs 0-748/day at 3.5-10 s that rewrite all 28 candle partitions every minute (37.8 k + 10.0 k MutatePart/day; both rungs hold as many inactive as active parts, 18 GiB of hard-linked copies, F-167); `DROP PARTITION` + Blob re-seed of `candles_1m` (488 + 810 GB read on the two heavy days; finished 09-30 14:39 UTC) | merge pressure, part visits, Blob reads; repair queue 13 k deep and 99 % unattempted |
| 7 | Point-lookup tables tuned for scans | ~1.02 M calls/day (69 % of SELECTs) read 8.5-157 k rows each for 0-1 rows (parts x 8,192) | ~3.2 TB/day and ~10 % of CPU for nothing |
| 8 | `candles_1m` day partitions | 366 partitions / 629 parts for 4.7 GiB; 1 h chart reads 667 k rows/call (25 k calls/6 d), 1 d chart 649 k rows at p95 747 ms (re-measured 10-01) | chart p95 100-750 ms for 5-60 result rows |
| 9 | Rollup coverage and gate design | fee tier closed by construction; `mint_price_summary` covers only what `candles_1s` held since 08-20 ("uncovered" → raw ATH); gate refuses 42 % | raw families 1-8, 11 exist because the rollup is not allowed to answer |
| 10 | Operational exposure | no backups (RPO 65 d hot, none cold); one plaintext user on `default` for every service; profiles unbound; no `log_comment` on reads; memory cap at 95 % peaks; pod immovable; a caller failed 100 % for 20 h (Code 164, fixed on prod 09-30 14:06 UTC) and ~257 insert parse errors/day are invisible | any node/disk incident is data loss; no attribution; no alerts on the signals that mattered |
| 11 | `holder_state` hygiene | 22 % unmerged duplicates, 36 % zero-balance rows, no TTL, +240 M rows/month | the only growing table without a bound; owners-per-mint reads pay `argMax` over duplicates |
| 12 | Transfers writer | 15 M/day → ~25 k/day (08-26..09-26) → ~4.5 M/day | product data gap unrelated to storage; heal writers keep inserting into cold August partitions (321 parts) |

---

## C2. The original proposal, component by component

Classification: KEEP / MODIFY / REMOVE / REPLACE / NOT YET JUSTIFIED. "Evidence" cites what settled it; the re-verification pass (`clickhouse-optimization/evidence/2026-10-01-verification/`) is summarised in §C3.

### Trade storage

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| `ORDER BY (mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)` | **KEEP** | 98.8 % of trades bytes carry a mint predicate; bounded shapes still read 8.7 M rows on the slot key; ft-1 A/B 14-250x; no reader filters `signature` without a mint |
| `ReplacingMergeTree(ingest_version, is_deleted)`, monotonic writer version | **KEEP** | 171 two-mint keys/day and 210 fork pairs/2 d need "newest decode wins"; `RMT(block_time)` ties. Reader contract added: pick the latest version first, then filter `is_deleted = 0` (§F) |
| `PARTITION BY toYYYYMMDD` on the hot table | **REPLACE** with `toYYYYMM` | on a mint-first key cost = parts touched: prod `transfers` opens 868-1,569 parts for one mint; ft-1 T1: 19 day-parts = 155,648 rows vs 1 month-part = 8,192 rows per single-mint read, tape included |
| `sig_hash` in the key, `signature` as a column | **KEEP** | 64-bit hash within (mint, slot): collision < 1e-13/day; tape and links keep the string |
| `FixedString(32/64)` encoding | **REMOVE from the plan** | REV D8: five services exchange base58; ZSTD under the mint sort already gives 1.36x on `signature`, 2.9x on `trader`, 36x on `mint` (ft-1); the ~27 % on two columns is measured *after* the new table exists, not bundled into the one migration with a writer pause |
| codecs (Delta/T64/Gorilla/ZSTD) | **KEEP** | AUD §C.4 column ratios 1.02-1.35 without codecs |
| no skipping indexes on trades | **KEEP** | `idx_mint` redundant under the key; `idx_trader` (470 MiB) replaced by the `trader_pnl_daily` projection; a `minmax` on `slot` cannot skip on mint-sorted parts (ft-1: slot-window reads 223 k → 7.3 M rows with it present) |
| `min_age_to_force_merge_seconds = 3600` + `on_partition_only` (PROP) / 7 d (REV) | **MODIFY** | ft-1 T5: the rule re-merges any partition whose parts are all older than the threshold, so one late history-walk row re-writes a 55 GiB closed month. FINAL: no age-forced merge on `trades`; a compaction job (`OPTIMIZE PARTITION FINAL`) runs when a closed month exceeds 8 parts, off-peak, one partition at a time (§G.1) |

### Hot / cold

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| `trades_hot` (60 d, local) + `trades_cold` (13 mo, Blob) + `trades_cold_staging` + nightly copy/verify/attach/drop | **REPLACE** with one month-partitioned table on local SSD | Blob's measured benefit is $3.2/month of storage; its measured cost is 3.1 % NetworkError on 51 M requests (Azure Monitor), 4.6 ms per GET as timed by ClickHouse (23-25 ms Azure server-side), a cache that thrashes and serves nothing the interactive lane needs, and a dust engine. After the re-sort and rollup coverage the cold readers are history walks and cohort probes (~5 k/day). Disk step P20 → P30 = +$68/month |
| `pulse.trades = Merge('pulse','^trades_(hot|cold)$')` | **REMOVE** | ft-1 T3: `FINAL` through `Merge` is applied per member (a key in both members returns twice; a tombstone in one member does not suppress the row in the other) and `optimize_read_in_order` is not used through `Merge` (the tape sorts every part). Verified in `verify-review-experiments.md` |
| Blob-backed serving reads | **REMOVE** | as above; Blob becomes backups + Parquet archive only |
| 45 GiB Blob cache on the data disk | **REMOVE** (after Phase 5) | 44.97 GiB pinned, 11.8 GB/day written = evicted, admits ~22 GB in 7 days |
| TTL 60 d hot / 13 mo cold | **MODIFY** to 13 months single-tier by part (`ttl_only_drop_parts`), Parquet export before the drop | product retention requirement **UNKNOWN**; 13 months is the ceiling the disk model is built for; a 6-month raw window is the fallback if the disk budget is refused |
| old-partition writer lane into `trades_cold_staging` | **REMOVE** | single tier: late rows go through the old-partition lane into the same table with tokens; compaction job bounds the part count |

### Candles

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| 1 s MV from trades | **KEEP** (add `formula_version`) | 176 k 1 s-chart reads/6 d at p95 35 ms; fold verified exact |
| 1 m MV chained from 1 s | **KEEP** — it is the CURRENT design, not new (migration 0015; `candles_1m_mv` reads `candles_1s`) | AUD/PROP mis-described this; correction adopted |
| `candles_1m` day partitions (CURRENT) | **REPLACE** with month | 366 partitions → 1 h/1 d/30 m charts read 650-700 k rows/call (re-measured 10-01: 1 h 25,433 calls/6 d avg 666,767 rows; 1 d 3,110 calls p95 747 ms) |
| 5 m / 15 m / 1 h insert-triggered MV rungs | **REMOVE** | REV D3/D4: +3 parts per flush (≈ 52 k parts/day) for bars that cost ≤ 15-60 input rows at read once 1 m has month partitions; a 1 s repair would cascade through four rungs |
| scheduled 1 h rung (REV) | **KEEP (new)** | measured demand: 1 h = third most requested resolution (25.4 k calls/6 d), 1 d 3.1 k, 6 h 134, 4 h 18; a 300-bar 1 d chart from 1 m reads 432 k rows, from 1 h 7.2 k; the rung costs one 5-minute job and 288 parts/day, is idempotent (`ReplacingMergeTree(built_at)`) and rebuildable from 1 m |
| open bucket from memory (LiveBarBook / WS) | **KEEP** | CURRENT behaviour |
| candle repair by `REPLACE PARTITION`, never `DELETE` | **KEEP** | 562 k + 150 k MutatePart visits/6.6 d from deletes; p95 5-10 s per delete |
| formula changes never re-read Blob | **KEEP** (trivially true on a single tier) | 488 + 810 GB read on the two re-seed days |

### Ingestion

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| durable spill queue, never drop; preStop drain; INSERT timeouts; one pooled client | **KEEP** | queue saturation 438,684 events/5 d on prod (counted drops 28/7 d; the 5.70 M figure was staging); channel abandoned on stop (`clickhouse.rs:18152-18156`); live INSERT has no timeout (`:1598-1601`) |
| 20 k rows / 5 s live; 10 s state tables; 30 s ledgers | **MODIFY** cadence tiers: live 5 s / 20 k; state tables **30 s**; ledgers 60 s or Redis | REV §14: small tables at 5 s are ~60 % of parts created; nothing reads them at sub-30 s freshness |
| deterministic token per chunk, durable before send | **KEEP, as an upgrade of the existing content-hash token** | AUD said no token exists; the code has `tb2:<sha256(batch)>:<n>` on trades/transfers (`clickhouse.rs:7364-7437`) — correct for exact re-sends, blind to a re-sealed batch and absent on small-table inserters; `DuplicatedInsertedBlocks` 38 in 35 d |
| `deduplicate_blocks_in_dependent_materialized_views = 1` | **KEEP** (already sent per query; move to the writer profile) | ft-1 T2: token dedup through a chained MV drops the replayed block from every target; source-only block dedup does not protect targets |
| forks judged after the fact + tombstones + partition repair | **REPLACE** with a Confirmed gate on the ClickHouse lane, tombstones for the residual | the after-the-fact loop has never closed (3,763 open phantoms since 09-10; 13 k repair queue 99 % unattempted); AMT states cannot subtract; the stream can deliver slot status (no `slots` filter today). Latency cost **UNKNOWN** → Phase 0 measurement, 30 s fail-open |
| `ST_RESUME_FROM_SLOT` retired after tokens | **KEEP** | |

### Correctness and repair

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| `pulse_repair.*` + `REPLACE PARTITION`, finest rung first, `ops.ch_repair_log` | **KEEP** | ft-1 T5: `REPLACE PARTITION` does not fire MVs → derived rungs rebuilt explicitly; atomic, no mutation |
| gate/ledger machinery kept "for day-level parity" | **MODIFY** | REV D11: 42 % of rollup answers refused; ledgers never close. FINAL: retire the gate as the default path **after** a 14-day parity run (rollup vs raw, 100 cells/h) shows `disagree = 0` under tokens + Confirmed gate; keep the parity job and alert permanently |
| `slot_ledger` fed by the stream, every slot judged | **KEEP** (REV's version: partition by 2 M slots) | J7 judges 0.14 % of slots today |
| claim ledger instead of `ALTER UPDATE` | **KEEP** | |
| `holder_state PARTITION BY cityHash64(mint) % 32` | **REMOVE** | ft-1 T4: one 2,000-row block over 500 mints → 32 parts; ~560 k parts/day for one table; `mint IN` reads gain nothing |
| `holder_state` zero-balance TTL, `RMT(ver, is_deleted)`, periodic `OPTIMIZE FINAL` | **KEEP** | 58 M zero-balance rows, 22 % duplicates |

### Query architecture

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| rollups authoritative (`mint_daily` extended with exec-fee, priced counts, uniq traders, last price) | **KEEP** + `high_price` (ATH) | folds verified exact; bounded `min/max slot` on the rollup reads 221 rows in 4 ms vs 16.5 M raw |
| `mint_price_summary` kept as a sixth MV target | **REMOVE** | 56x merge amplification, 1 part per flush, covers only 1 s history since 08-20 → "uncovered" raw ATH fallback; `max(high_price)` over ≤ 400 `mint_daily` rows replaces it |
| `trader_pnl_daily.p_by_trader` projection; drop `idx_trader` | **KEEP** | 470 MiB bloom; wallet shape 9 M rows/call; projection lives inside the same parts (no extra part per flush) |
| `creates.p_by_slot` + `LIMIT 1 BY` instead of `FINAL` | **KEEP** | 7,195 calls/day x 4.16 M rows |
| state tables granularity 512/1,024, forced merge ≤ 3 parts; indexer point lookups from its cache | **KEEP** | 1.02 M calls/day at 8.5-157 k rows |
| `trades_recent` "only if the five slot-window shapes stay > 2 s" | **MODIFY** to unconditional | ft-1 T1(d): the slot-window shape is 17x worse on month partitions than on day partitions; 0093 exists and is rehearsed |
| bounding raw reads as a phase-1 lever | **REMOVE** as a lever (keep bounds where they exist) | 70 % of mint-filtered bytes are already bounded and still cost 8.7 M rows/call; the lever is rollup coverage then the key |
| lane users, `log_comment`, cancel-on-close, `<min>` constraints | **KEEP** | 100 % anonymous reads; `default` accepts `=0` |

### Storage / cost, HA

| PROP decision | Verdict | Evidence and reasoning |
|---|---|---|
| keep the E4ps_v6 and P20; Blob for cold | **REPLACE**: P30 (1 TiB) now, 2 TiB by month 9-12; Blob = backups + archive | disk is the saturated resource (65-87 % busy); single tier needs ~375 GiB after Phase 3 and ~1.0 TiB at 12 months flat (REV §38.1); PSSD v2 needs a **zonal** node pool (chpoole4 has no zone) → P40 or a new zonal pool, decided by month 6 |
| replica + Keeper "when read availability is a product requirement" | **MODIFY**: trigger = first successful restore drill + Phase 3 done | the pod cannot be moved (PDB, `provisioningState: Failed`, 8 cordons/10 d); upgrades are blocked; +$331/month |
| shard by chain, never by mint; C only with a second Solana-scale chain | **KEEP**; add REV's database-per-chain as the intermediate step | |
| backups before DDL; Blob soft-delete + versioning | **KEEP** (hard gate) | no backup exists |

### C3. The independent review's findings, verified

_(filled from the re-verification pass; see §C3 below)_

Three read-only passes on 2026-09-30 19:28-19:34 UTC and 2026-10-01 (`clickhouse-optimization/evidence/2026-10-01-verification/`): live production numbers (`verify-review-prod.md`, 19 SQL + 8 PromQL), code and ledger claims at `99a7270df` (`verify-review-code.md`), and the ft-1 engine experiments (`verify-review-experiments.md`).

**Headline claims**

| REV claim | Verdict | Re-measured value and consequence |
|---|---|---|
| ~98.8 % of trades bytes filter by mint | **VERIFIED** | 98.81 % of bytes / 95.77 % of calls (24 h), 99.45 % / 94.98 % (7 d); the counter-rebuild family alone is 47 % of trades bytes (21,632 calls, 23.4 TB, 11.9 % killed). → the mint-first key is the structural fix; bounding is not |
| Blob serving amplification, errors, latency | **VERIFIED** except one number | 1.13-1.72 M GETs/day, 2.1-2.5 TB/day from Azure; 77-84 % of Azure bytes inside killed background queries; interactive 0.055 %; lifetime cache byte-hit 81 % but 52 % in the last 24 h. **REFUTED:** "25 ms per GET" is Azure's server-side latency metric; ClickHouse's own timer gives 4.6 ms/GET (4.2 ms finished, 11.5 ms killed). Azure-side NetworkError 3.09 % is an Azure Monitor figure (CH-side `ReadBufferFromAzureRequestsErrors` = 0). → Blob leaves the serving path on cost-of-failure and dust grounds, not on per-GET latency |
| the 1 s → 1 m chain already works | **VERIFIED** | `candles_1m_mv` reads `candles_1s` (0015, token-identical on prod); one part per trades flush in each rung (25,259 / 26,404 vs 25,200 trades NewPart in 24 h); 12/12 hottest mints have their latest 1 m bucket in the same minute as 1 s. State change: the seed_version 3 re-seed **finished 2026-09-30 14:39:40 UTC** (331 days to the 365 d floor); nothing after 08-26 was ever seeded. New: the lightweight-delete mutations rewrite all 28 candle partitions every minute (37.8 k + 10.0 k MutatePart/day) and both rungs hold as many inactive as active parts (18 GiB of hard-linked copies) → filed as F-167 |
| longer MV chains add part/merge pressure | **VERIFIED (arithmetic)** | measured fan-out 6.05 parts per trades flush; the six chain tables write 75.6 GB of merge output for 4.72 GB of raw trades inserted (16x); AMT-target merge amplification in a clean window is 1.4-2.3x lower than REV's (its window included 7 h of the 1 s regime) → REV's per-rung cost stands; PROP's "< 60 k parts/day" is unreachable with five rungs |
| fork filtering before ingestion | **diagnosis VERIFIED; latency UNKNOWN** | no `SubscribeRequestFilterSlots`/`SlotStatus` anywhere in `crates/` (0 hits); `build_stream_a_request` `laser.rs:1912-1966` has no slots filter; J7 replays finalized and can only record (`recount.rs:26-27, :148`); 3,763 phantom slots open, touched by the judge at 05:14 on 09-30 without closing one. The code's own comment says confirmed/finalized add "~1-13 s" (`laser.rs:1008-1009`) vs REV's "1-2 s" → Phase 0 measurement is mandatory; `SLOT_DEAD = 6` exists in `geyser.proto:28-36`, so forks are signalled explicitly |
| workload totals, lanes, kills, quantiles | **VERIFIED / PARTLY** | 1.55 M finished SELECTs, 44.5 TB, 3,645 rows per result row (a lighter day than REV's 4,547); killed 2,916 reading 16.5 TB = 27 % of SELECT bytes; timeouts 1,670-2,445/day, 14,815/7 d; background 89.2 % of bytes; p50/p95/p99 6 / 88 / 831 ms; `MemoryTracking` peak 18.99 GB = 95 % of cap |
| Code-164 storm | **VERIFIED, then RESOLVED on prod** | 358-362/h through 09-30 13:00, 41 at 14:00, 0 since 14:06:42 UTC; fix commit `506617379` (2026-09-29 18:31 UTC, after the 18:00 deploy) is already at `99a7270df` (`transfers_backfill.rs:352-355` sends guards as URL options). 24.8 accepts URL settings under `readonly = 1` |
| disk and growth | **VERIFIED** | 50.6 % used; 4.86 GB/day (7 d), 5.28 (4 d); sdb 58.9 % avg / 85.1 % p95 busy, 44.9 % of minutes above 150 MB/s; trades 1.764 G rows / 284.4 GiB / 173.1 B per row |
| live cadence and parts | **VERIFIED** | gap p50 5.00 s (85 % of gaps > 4.5 s), 1,287 trade rows per insert; trades NewPart 76.7 k / 76.6 k / 70.0 k on 09-27..29 and 20.2 k/day pace on 09-30; the regression stayed fixed for 22 h+ |
| ft-1 experiments T1-T6 | **VALID for what they measure** | T1 day-vs-month 19x on rows/marks (single month partition, page-cache resident, 25.3, no live flushes); T2 token dedup through chained MVs works and source-only dedup does not protect targets, but **non-identical re-chunking under the same token silently drops rows** (untested case, design invariant required); T3 `Merge` + `FINAL` per member, no read-in-order; T4 hash partition 1 block → 32 parts; T5 `REPLACE PARTITION` does not fire MVs; the age rule re-merges a partition when all parts are older than the threshold (n = 1, tiny parts: the "55 GiB, ~10 min" is an extrapolation); T6 `EXCHANGE` keeps the MV on the name (Atomic DB, one MV, no concurrent inserts). Two REV citation defects: "16-19 parts ≈ 110 k rows" is from the 0092 runbook, not `benchmarks-ft1.md`; the "~550 M rows ≈ 50 min" copy rate is derived from filtered fills, not a copy |

**F-159..F-166**

| F-ID | Claim | Verdict | Consequence for the architecture |
|---|---|---|---|
| F-159 | transfers-backfill traded filter fails 100 % (Code 164) | CONFIRMED for 09-29 18:00 → 09-30 14:06 UTC; **resolved on prod** by `506617379`; ledger mechanism wording anachronistic | keep the URL-options guard pattern as the rule for every > 8 KiB statement; alert on `READONLY` rejections |
| F-160 | writer keeps the fork copy, record-only judge, no delete path | CONFIRMED (`clickhouse.rs:16042-16053, :16116-16121`; `recount.rs:38-45`; 3,763 open; `fork_reinclusion` 445/800/524 keys on 09-28/29/30) | Confirmed gate at ingest; tombstones for the residual; slot ledger with a closing path |
| F-161 | Blob cache admits little; background lane bypasses it | CONFIRMED on config (`clickhouse.yaml:150-155, :811`) and fullness (44.96/45 GiB); 7-day byte ratios INFERRED | retire the cache with the tier |
| F-162 | live INSERT has no timeout; channel abandoned on stop; grace 60 vs 120 s | CONFIRMED (`:17243-17249`, `:18151-18157`, `:1620` vs `st-indexerd.yaml:47`; `:4030-4031` already knows 60 s) | INSERT timeouts, preStop drain, grace 180 s |
| F-163 | dedup token is a content hash on trades/transfers only; 38 hits in 35 d | CONFIRMED (`:7370-7387`, `:7424-7437`, `:17233-17235`; small-table `build<T>` `:17646` adds none). Note: AUD's ingestion write-up did document the token; AUD's actual error was the nonexistent `retain_first_keys` | sequence-based tokens on every inserter with the one-chunk-one-block invariant; the content-hash token already makes a sealed-chunk spill idempotent |
| F-164 | 42 % of rollup answers refused by the gate | INFERRED (labels exist `metrics.rs:10695-10709`; the ratio is Prometheus-only) | retire the gate after a clean parity run; keep the parity job |
| F-165 | candle ledgers dead since 08-26; repair queue unattempted | CONFIRMED (`candles_1m_mv` unchanged since 07-25; trust/backfill ledgers end 20260826; queue 13,135 queued / 12,978 never attempted / 1,543 failed / 85 done and growing) | formula versioning + partition-swap repair; parity check replaces trust |
| F-166 | the 09-28/29 p95 plateau was a query-text swap | CONFIRMED at the 18:00 boundary (p95 647-753 → 90-192 ms); onset and delete-insensitivity INFERRED; 18:00:27 was also a deploy | removing deletes is right for parts/mutations, not for interactive p95; validation must not expect it |

Corrections this synthesis makes to its own inputs: AUD's "25 ms per GET" (now 4.6 ms by ClickHouse's timer); AUD's "no dedup token" and "`retain_first_keys`" (the token exists; the function does not); AUD/PROP's "1 s → 1 m chain is new" (it is the current design); REV's "exactly migration 0093" for `trades_recent` (0093 is `RMT(block_time)` keyed on `signature`; the final table is re-cut to the `trades_v3` schema); REV's "1-2 s" confirmation lag (the code comment says 1-13 s; unmeasured).

---

## D. Final architecture (end to end)

```
SOLANA validators
   │  Helius LaserStream gRPC: commitment Processed; filters transactions + blocks_meta + accounts + **slots (all statuses)**   ← slots filter is new
   ▼
st-indexerd (one writer per chain; RollingUpdate + preStop drain; readiness on cursor load)
   decoder → parser → validator
   ├─ every decoded event → Redis bus / WS at Processed (unchanged: the live edge, bots, LiveBarBook)
   ├─ unpriceable → trades_unpriced · undecodable → txs_undecodable / programs_undecoded
   └─ canonical trade → per-slot pending buffer
         SlotStatus Confirmed → release to the ClickHouse live lane        SlotStatus Skipped/Dead → drop + count
         no status within 30 s → release with lane = 'unconfirmed' (judged later by the slot ledger; tombstone if forked)
   writer: live lane 5 s / 20 k rows · old-partition lane (rows > 3 d) · state-table inserters 30 s · ledgers 60 s
           every INSERT: insert_deduplication_token = epoch:lane:table:chunk_seq (chunk_seq durable before send), log_comment shape/lane, ingest_version, sig_hash
           failure: 3 retries same token → spill file per lane (2 GiB) → replay in order; never drop
   │  HTTP :8123, user st_writer (profile: deduplicate_blocks_in_dependent_materialized_views = 1)
   ▼
clickhouse-0  (E4ps_v6 4 vCPU / 32 GB; Premium SSD P30 1 TiB now → 2 TiB by month 9-12; one storage policy: default)
   pulse.trades        RMT(ingest_version, is_deleted)  PARTITION month  ORDER BY (mint, slot, sig_hash, event_index)  PK (mint, slot)  TTL 13 mo  ZSTD/T64/Gorilla
      ├─ MV trades_recent_mv    ─▶ trades_recent   (RMT, day, ORDER BY (slot, sig_hash, event_index), TTL 3 d)        ← slot-window readers only
      ├─ MV candles_1s_mv       ─▶ candles_1s      (AMT, day, (mint, ts), 30 d, formula_version)
      │                              └─ MV candles_1m_mv ─▶ candles_1m (AMT, MONTH, (mint, ts), 13 mo)  ─ job every 5 min ─▶ candles_1h (RMT(built_at), month, 25 mo)
      ├─ MV mint_daily_mv       ─▶ mint_daily      (AMT, month, (mint, day), NO TTL; counters, buys/sells, priced counts, vol, fees, exec-fee, high_price, last_price, uniq_traders)
      └─ MV trader_pnl_daily_mv ─▶ trader_pnl_daily (AMT, month, (mint, trader, day), 13 mo, PROJECTION p_by_trader)
   pulse.transfers     same layout as trades (month, mint-first, 13 mo)
   holder_state        RMT(ver, is_deleted), PARTITION tuple(), (mint, owner), zero-balance TTL 7 d, weekly OPTIMIZE FINAL
   state tables        RMT(ver), tuple(), granularity 512/1,024, min_age_to_force_merge 300 s, ZSTD(3) on text; creates + p_by_creator + p_by_slot
   quarantine          trades_unpriced (mint-first, day, 30 d) · txs_undecodable (append-only) + txs_undecodable_claims (RMT ledger) · programs_undecoded
   quality             slot_ledger (every slot: expected/landed/status) · ingest_breaks · ops.ch_parity_log · ops.ch_repair_log
   repair              pulse_repair.* scratch tables → REPLACE PARTITION (finest rung first); compaction job for closed partitions > 8 parts
   users               st_writer · st_interactive · st_background · ops_mcp_ro · st_ai_ro   (profiles bound; <min> constraints; cancel-on-close)
   Azure Blob trenchchcold:  ch-backups (clickhouse-backup nightly incremental, weekly full, 14 d; soft-delete + versioning)  ·  ch-archive (Parquet, months older than 13 mo)  ·  ch-cold drained in Phase 5
   milestone B (trigger: first successful restore drill + Phase 3): 3-pod Keeper, Replicated* tables, clickhouse-1 (E4ps_v6 + P30), interactive reads on the replica
   ▼
READERS
   st-api (st_interactive): tape / buyers / first-N from trades bounded by mint (+ slot); counters, fees, exec-fee, bounds, ATH, first/last from mint_daily; wallet from trader_pnl_daily.p_by_trader;
                            holders from holder_state FINAL per mint; charts from candles_1s / 1m / 1h + LiveBarBook; KOL frontier from system.parts metadata
   st-indexerd jobs (st_background): rebuilds (mint_daily), classifier (mint_daily), slot-window shapes (trades_recent), parity, the 1 h candle job, compaction, archive export, repair
   ops MCP / Grafana / st-ai (ops_mcp_ro, st_ai_ro): ad hoc, bounded by profile
```

What does not exist in this architecture and why: no `trades_hot`/`trades_cold`/`Merge` view (§C2), no Blob in the serving path, no 5 m/15 m MV rungs, no `mint_price_summary`, no hash-partitioned `holder_state`, no `FixedString` re-encoding in the migration, no Distributed tables, no sharding, no Keeper until the replica, no async_insert, no query cache, no `Buffer` tables.

---

## E. Write path (data flow)

```
Solana ──▶ LaserStream (Processed + slot status) ──▶ st-indexerd decoder/parser/validator ──▶ per-slot pending buffer ──▶ Confirmed gate ──▶ writer queue (RAM ring + spill file) ──▶ batch writer ──▶ ClickHouse (trades + 4 MVs)
```

| Step | Specification | CURRENT (evidence) | Why it changes |
|---|---|---|---|
| Commitment gate | Stream A adds `SubscribeRequestFilterSlots { filter_by_commitment: false }`; the writer holds each slot's rows in a pending map keyed by slot; on `SlotStatus::Confirmed` the slot's rows move to the live batch; on `Skipped`/`Dead` they are dropped and `st_indexer_forked_rows_dropped_total{venue}` increments; if no status arrives within 30 s the rows are flushed with `lane = 'unconfirmed'` (never lost). Redis/WS publication stays at Processed | no `slots` filter (`laser.rs:1913-1966`); ~370 forked-slot rows/day reach `trades`, every MV and every bot (F-001/F-002); the writer keeps the fork copy (`fork_reinclusion`, `kept = 1`) | AMT states cannot subtract; the judge-then-repair loop has never closed (3,763 open phantoms). Cost: candles/rollups lag by the Processed → Confirmed delay, **UNKNOWN on this stream**: the code's own comment says confirmed/finalized add "~1-13 s" (`laser.rs:1008-1009`), REV assumed 1-2 s. Phase 0 measures it behind a log-only flag; the gate is enabled only if p95 stays within what the 5 s batch age absorbs (target: p95 < 5 s), else the fail-open threshold is tuned. `SLOT_DEAD = 6` in `geyser.proto` gives an explicit fork signal |
| Batching | live lane: flush at `rows ≥ 20,000` or `age ≥ 5 s`; old-partition lane (block_time > 3 d old): 50 k rows / 5 min, batched by month; state-table inserters `age ≥ 30 s`; ledgers `age ≥ 60 s` (`watermark` → Redis); boot assertion on the env; alert `ClickHouseFlushContract` | 5 s live (5,000-row cap, never binding at 225 rows/s); ~20 small tables at 5 s; `watermark` 16.5 k inserts/day; 1 s regression 09-26..29 unalerted | small tables are ~60 % of parts created; nothing reads them at sub-30 s freshness |
| Idempotency | every INSERT carries `insert_deduplication_token = '<writer_epoch>:<lane>:<table>:<chunk_seq>'`; `chunk_seq` is persisted (Redis, or the ledger table for the old lane) **before** the block is sealed; a retry or a post-restart replay re-sends the same rows with the same token; `deduplicate_blocks_in_dependent_materialized_views = 1` in the `st_writer` profile; `non_replicated_deduplication_window = 10000` on `trades`, `transfers`, every MV target, `holder_state` and every small table | content-hash token `tb2:<sha256(batch)>:<n>` on trades/transfers only; a re-sealed batch gets a new token; small tables carry none; `DuplicatedInsertedBlocks` 38 in 35 d; restart replays double-fold (F-041) | ft-1 T2: with the same token a replayed 3-block insert is dropped by the table **and** by both chained MV targets; source-only block dedup does not protect the targets |
| Row identity / version | key `(mint, slot, sig_hash, event_index)`; `ingest_version = (writer_epoch << 32) | chunk_seq`; a re-decode writes a higher version; a fork judged after the fact writes a tombstone (`is_deleted = 1`, higher version) | `RMT(block_time)`: version ties; the second leg of a tx on another mint is dropped as a "key collision" (~3,000/day, F-153) | the collision is a decoder bug: under the new key the second leg is a different `(mint, …)` row and is written |
| Backpressure | producers block ≤ 2 s on a full ring; the writer then spills to a bounded local file per lane (2 GiB ≈ 1 h of trades) replayed in order with the same tokens; gauges `writer_queue_fill_ratio`, counters `spilled_rows_total{lane}`, `dropped_rows_total{producer}` (must stay 0) | one mpsc(100,000) hard-coded; 229 `try_send` sites; full channel = row dropped + watermark regressed; prod: 438,684 saturation events/5 d, 28 counted drops/7 d (5.70 M was staging) | never drop; make the loss path a metric with an alert |
| Deploy / crash | preStop: stop consuming → flush all lanes → persist cursors (chunk_seq per lane, last Confirmed slot) → exit; `terminationGracePeriodSeconds 180`; the new pod is Ready only after cursors load; on crash the spill file and the durable cursors replay; the gap healer covers anything older than the cursors from the chain with the same tokens | no preStop; grace 60 s vs 120 s assumed by the code; the stop arm never drains the channel; `ST_RESUME_FROM_SLOT = 0` | 0 rows lost per deploy; `ST_RESUME_FROM_SLOT` retired once replay is idempotent |
| Checkpointing | `slot_ledger` row per slot (expected from BlockMeta filtered by our programs, landed = rows flushed, status) written by the writer in 30 s batches; `ingest_pins`/`watermark` values in Redis | J1/J7 sample and record; `ingest_breaks` 212 k open `slot_missing_rows` nobody closes | every slot judged; missing → gap-heal lane; forked-and-written → tombstones; the ledger has a closing path and an alert on `written_off` |
| Missing slots | `slot_ledger.status = missing` after 60 s → gap-heal replays the slot range from the chain through the old-partition or live lane (tokens) | gap heal exists; its replays double-fold today | idempotent replay makes gap heal safe to run aggressively |
| Timeouts / client | INSERT `send_timeout 30 s`, `receive_timeout 120 s`; server `http_receive_timeout 180 s`; one pooled `clickhouse` client per process; user `st_writer` | no timeout on the live INSERT; ad-hoc clients per reader | |

Expected parts per day (arithmetic on measured inputs): live flushes 17,280 x (trades + trades_recent + candles_1s + candles_1m + mint_daily + trader_pnl_daily = 6) = 103.7 k; transfers 17.3 k; holder_state at 10 s 8.6 k; ~20 state tables at 30 s 57.6 k; ledgers at 60 s ~10 k; `candles_1h` 288 → **≈ 200 k/day at a 5 s cadence, ≈ 150 k at 10 s** (today 300-495 k steady, 702 k in the regression). Merge writes ≈ 90 GB/day (today 150-426 GB). Targets are stated by this arithmetic, not by aspiration (REV D4).

---

## F. Read path (representative queries)

Read contract for raw rows: a reader that must see exactly one row per key uses `SELECT ... FROM (SELECT ... FROM pulse.trades WHERE mint = ? [AND slot BETWEEN ?] ORDER BY ingest_version DESC LIMIT 1 BY mint, slot, sig_hash, event_index) WHERE is_deleted = 0`, or `FINAL` on a bounded range (24.8 `FINAL` on `ReplacingMergeTree(ver, is_deleted)` drops tombstoned rows). Aggregations over raw rows for a closed period use `FINAL`. Derived tables (AMT) are read with `-Merge` combinators and never need `FINAL`.

| Request | Frontend → API | Table | Partition(s) | ORDER BY use | Expected read | CURRENT read |
|---|---|---|---|---|---|---|
| latest trades for a mint (tape, 50 rows) | terminal tape → st-api `clickhouse_trades.rs` (st_interactive) | `pulse.trades` | current month (+ previous if the mint is quiet) via `block_time >= now() - 72 h` | `(mint, slot …)` prefix; `ORDER BY slot DESC LIMIT 50` reads in key order (`optimize_read_in_order`, no `Merge` view in the way) | 1-3 granules ≈ 8-25 k rows, < 20 ms | 35 M rows/call, p95 3.8 s (441 calls/day) |
| historical trades for a mint (page N, or a 24 h window) | same with `slot BETWEEN` / `block_time BETWEEN` | `pulse.trades` | the months the window spans (pruned by partition minmax on `block_time`) | mint prefix + slot range in the PK | ≤ (months touched x parts per month) granules; a 13-month lifetime read ≤ ~13 closed parts + 10-30 open-month parts ≈ 25-40 granules ≈ 200-330 k rows | 8.7-20 M rows (bounded) / 43 M (old mint, unbounded) |
| 1 s candles (last 300 bars) | chart `res=1S` → st-indexer `terminal/candles.rs` | `candles_1s` | 1 day partition | `(mint, ts)` range | ~300 rows + LiveBarBook for the open bucket | 18 k rows avg, p95 35 ms (176 k calls/6 d) — acceptable, unchanged |
| 5 S / 15 S / 30 S | same, `GROUP BY toStartOfInterval` over 1 s | `candles_1s` | 1 day | range | ≤ 30 input rows per bar; 300 bars ≤ 9 k rows | 28-49 k rows |
| 1 m candles | `res=1` | `candles_1m` | 1 month partition | `(mint, ts)` range | ~300 rows | 45.8 k rows (day partitions x parts) |
| 3 / 5 / 15 / 30 m | fold over 1 m | `candles_1m` | 1-2 months | range | ≤ 30 input rows per bar: 300 bars ≤ 9 k rows | 109-660 k rows |
| 1 h | `res=60` | `candles_1h` (job) for closed hours + the current hour folded from 1 m | 1-2 months | range | ~300 rows + ≤ 60 | 667 k rows/call, 25 k calls/6 d |
| 4 h / 6 h / 12 h / 1 d | fold over 1 h | `candles_1h` | ≤ 13 months | range | ≤ 24 input rows per bar: 300 daily bars = 7.2 k rows | 649-700 k rows, p95 747-971 ms |
| daily volume / counters / buys-sells / fees / exec-fee / first-last / bounds / ATH | token page → `mint_daily` (st_interactive or the indexer's in-RAM card) | `mint_daily` | ≤ 13 month partitions (lifetime) | `(mint, day)` prefix | ≤ 400 rows for a 13-month mint at granularity 1,024: 1-2 granules | 157 k rows (46 parts x 8,192) + raw fallbacks 8.7-20 M rows |
| wallet PnL / trader history (90 d) | wallet page → `trader_pnl_daily` via `p_by_trader` | `trader_pnl_daily` projection | ≤ 3 months | `(trader, day, mint)` | rows of that trader only: ~10-1,000 | 9 M rows/call via the bloom filter |
| top traders for a mint (7 d) | `WHERE mint = ? GROUP BY trader` | `trader_pnl_daily` base order | 1-2 months | `(mint, trader, day)` prefix | the mint's traders x days: ≤ a few k rows | 1.5-22.7 M raw rows/call |
| holders for a mint | `holder_state FINAL WHERE mint = ?` + `holder_book_meta` | `holder_state` | tuple() | `(mint, owner)` prefix | the mint's owners (1 granule per part, ≤ 3 parts after weekly OPTIMIZE) | 1.6 M rows over 22 % duplicates |
| classifier / mint classification per day | st_background from `mint_daily` priced/uniq columns | `mint_daily` | 1 month | day scan | ~90 k rows/day | 55 M raw rows/call, 39 s |
| slot-window consistency, recount, catch-up, gap-heal probe, shed ranges | st_background | `trades_recent` | 1-3 day partitions | `(slot, …)` range | the slots asked for | 17x worse on month partitions without it (ft-1 T1 d) |
| historical analytics (a month of trades) | st_background, `max_threads 1` | `pulse.trades` one month partition | 1 | full partition scan | 550 M rows, ~50 min | same, plus Blob |
| repair / backfill | st_background → `pulse_repair.<table>` | one partition | 1 | | one unit at a time; never during archive export | lightweight DELETE / DROP + re-insert from Blob |
| search by name/symbol | `token_card` ngram/bloom | `token_card` | tuple() | skip index | **UNKNOWN selectivity** (measure with `EXPLAIN indexes = 1` in Phase 1) | not in the top 25 |

Placement rule: interactive (`st_interactive`, 8 s, 1.5 GB, 40 M rows) touches `trades` only with a mint predicate and a slot/time bound from the mint's card; every other product question is a rollup or candle read. Background (`st_background`, 1 thread, priority 10) owns partition scans. Nothing reads Blob.

---

## G. Physical schema

For every table: ENGINE, PARTITION BY, ORDER BY, PRIMARY KEY, TTL, CODEC, INDEXES, STORAGE POLICY, and why. Milestone B replaces `ReplacingMergeTree`/`AggregatingMergeTree` with the `Replicated*` variants (`'/clickhouse/tables/{shard}/{database}/{table}', '{replica}'`).

### G.1 `pulse.trades`

```sql
CREATE TABLE pulse.trades_v3
(
    block_time              DateTime64(3, 'UTC') CODEC(Delta, ZSTD(1)),
    slot                    UInt64               CODEC(Delta, ZSTD(1)),
    mint                    String               CODEC(ZSTD(1)),
    sig_hash                UInt64               CODEC(ZSTD(1)),
    event_index             UInt16               CODEC(T64, ZSTD(1)),
    tx_index                UInt32 DEFAULT 4294967295 CODEC(T64, ZSTD(1)),
    signature               String               CODEC(ZSTD(1)),
    trader                  String               CODEC(ZSTD(1)),
    creator                 String               CODEC(ZSTD(1)),
    pool                    String DEFAULT ''    CODEC(ZSTD(1)),
    side                    Enum8('buy' = 1, 'sell' = 2),
    venue                   LowCardinality(String),
    ix_name                 LowCardinality(String),
    sol_amount_lamports     UInt64 CODEC(T64, ZSTD(1)),
    token_amount_raw        UInt64 CODEC(T64, ZSTD(1)),
    token_decimals          UInt8,  token_decimals_known UInt8,  token_decimals_authority UInt8,
    token_decimals_source   LowCardinality(String),
    fee_lamports            UInt64 CODEC(T64, ZSTD(1)),
    creator_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    buyback_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    network_fee_lamports    UInt64 CODEC(T64, ZSTD(1)),
    counted_tip_lamports    UInt64 CODEC(T64, ZSTD(1)),
    router_fee_gross_lamports UInt64 CODEC(T64, ZSTD(1)),
    is_mayhem               UInt8,
    virtual_sol_reserves    UInt64 CODEC(T64, ZSTD(1)),
    virtual_token_reserves  UInt64 CODEC(T64, ZSTD(1)),
    real_sol_reserves       UInt64 CODEC(T64, ZSTD(1)),
    real_token_reserves     UInt64 CODEC(T64, ZSTD(1)),
    quote_mint              String DEFAULT ''    CODEC(ZSTD(1)),
    quote_amount_raw        UInt64 DEFAULT 0 CODEC(T64, ZSTD(1)),
    quote_decimals          UInt8  DEFAULT 0,
    quote_virtual_reserve_raw UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_real_reserve_raw  UInt128 DEFAULT 0 CODEC(ZSTD(1)),
    quote_usd               Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    sol_usd                 Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    quote_path              LowCardinality(String) DEFAULT '',
    quote_trust             LowCardinality(String) DEFAULT '',
    pre_price_sol           Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    post_price_sol          Float64 DEFAULT 0 CODEC(Gorilla, ZSTD(1)),
    ohlc_side_pool          UInt8 DEFAULT 0,
    ohlc_main               UInt8 DEFAULT 2,
    lane                    LowCardinality(String) DEFAULT 'live',      -- live | unconfirmed | gap_heal | history_walk | history_heal | catch_up | restart_replay | redrive | repair
    writer_epoch            UInt64 DEFAULT 0,
    ingest_version          UInt64,                                     -- (writer_epoch << 32) | chunk_seq
    is_deleted              UInt8 DEFAULT 0,
    ingest_time             DateTime64(3, 'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1))
)
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMM(block_time)
ORDER BY (mint, slot, sig_hash, event_index)
PRIMARY KEY (mint, slot)
TTL toDateTime(block_time) + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 8192,
         non_replicated_deduplication_window = 10000,
         ttl_only_drop_parts = 1,
         max_bytes_to_merge_at_max_space_in_pool = 64424509440,   -- 60 GiB: a month can reach one part
         max_suspicious_broken_parts = 1000;
-- storage policy: default (local P30). No TTL TO VOLUME. No skipping indexes. No age-forced merges (see compaction rule).
```

| Choice | Why (evidence) |
|---|---|
| `ORDER BY (mint, slot, sig_hash, event_index)` | CURRENT QUERY PATTERN: 94.8 % of trades calls / 98.8 % of bytes carry `mint = ?`; 70 % of those bytes also carry a slot/time bound; the tape orders by slot within a mint; slot-window shapes are ~1,100 calls/day. → CURRENT READ AMPLIFICATION: bloom-admitted granules across every partition, 5-45 M rows per single-mint read, 8.7 M even when bounded. → PROPOSED ORDER: mint prefix makes the primary index select the mint's own key range; `slot` second serves both the bound (`slot >= create_slot`) and the tape order; `sig_hash`/`event_index` complete the dedup key. → EXPECTED PRUNING: parts whose `(mint, slot)` range covers the mint x one granule each (ft-1 T1: 8,192 rows per part touched). → EXPECTED IMPROVEMENT: ft-1 same-moment replay 14-250x fewer rows (counters 3.16 M → 134 k, ATH old mints 33.5 M → 133 k, tape 480 k → 33 k), p95 12.6 s → 0.44 s |
| `PRIMARY KEY (mint, slot)` | halves primary-key memory versus the full sort key; `sig_hash`/`event_index` are never range-filtered |
| `PARTITION BY toYYYYMM` | cost = parts touched: 19 day-parts = 155,648 rows vs 1 month-part = 8,192 rows per single-mint read (ft-1 T1); prod `transfers` (day partitions) opens 868-1,569 parts for one mint; month = ≤ 13 closed parts + the open month for a lifetime read; TTL and repair unit = one month; partition pruning by `block_time` still applies to bounded reads |
| no age-forced merge; compaction job | ft-1 T5: `min_age_to_force_merge_on_partition_only` re-merges a whole closed month when one late history-walk row lands (55 GiB, ~10 min). Rule: a background job runs `OPTIMIZE TABLE pulse.trades PARTITION <p> FINAL` off-peak when a **closed** month has > 8 parts, one partition per run, never two months in one night; the open month is left to the merge selector (10-30 parts) |
| `ReplacingMergeTree(ingest_version, is_deleted)` | 171 two-mint keys/day and 0.16 % exact duplicates need "newest decode wins"; forked rows judged after the fact need a tombstone readers honour without a mutation; `FINAL` on 24.8 drops `is_deleted = 1` rows; tombstone volume is tiny (≤ 400 rows/day at today's phantom rate) so no `CLEANUP` pass is needed |
| TTL 13 months by part + Parquet export first | product retention **UNKNOWN**; 13 months is the disk model's ceiling; nothing has ever been deleted today (dust back to 2024); the archive keeps the option of older history at $0.018/GB |
| codecs | measured ratios without codecs: `signature` 1.02, `trader` 1.35, numerics 1.1-1.35; under the mint sort ZSTD gives `mint` 36x, `trader` 2.9x, `signature` 1.36x (ft-1); Delta on `block_time`/`slot` (monotone within a mint), T64 on amounts/fees, Gorilla on Float64 prices; whole-table 173 → ~105 B/row measured on ft-1 (ZSTD, no FixedString) |
| `lane`, `writer_epoch`, `ingest_version`, `is_deleted` | attribution per row; version ordering; tombstones |
| `index_granularity 8192` | the floor per part is one granule regardless; smaller granularity would only shrink the 8,192-row floor for mints with < 8,192 trades (p50 is 7) at the cost of 8x more marks: an experiment for later, not a decision now |
| no skipping indexes | `idx_mint` redundant; `idx_trader` replaced by the projection on `trader_pnl_daily`; a `minmax(slot)` cannot skip on mint-sorted parts (ft-1) |

Cutover name: `EXCHANGE TABLES pulse.trades AND pulse.trades_v3` (ft-1 T6: MVs stay attached to the *name*; must be re-proven on a 24.8 image in Phase 0, else `RENAME` + re-attach the four MVs from prepared statements).

### G.2 `pulse.trades_recent`

```sql
CREATE TABLE pulse.trades_recent AS pulse.trades_v3
ENGINE = ReplacingMergeTree(ingest_version, is_deleted)
PARTITION BY toYYYYMMDD(block_time)
ORDER BY (slot, sig_hash, event_index)
TTL toDateTime(block_time) + INTERVAL 3 DAY DELETE
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;
CREATE MATERIALIZED VIEW pulse.trades_recent_mv TO pulse.trades_recent AS
SELECT * FROM pulse.trades_v3 WHERE block_time >= now() - INTERVAL 3 DAY;
```
Why: ft-1 T1(d): a 2,000-slot window reads 1.5 M rows on day partitions and 25.8 M rows (3,155 of 4,906 marks) on month partitions of a mint-sorted table; a `minmax(slot)` index cannot help because every granule of a mint-sorted part spans the whole slot range. Note: migration 0093 defines `trades_recent` as `RMT(block_time)` keyed on `signature`; the final table is re-cut to the `trades_v3` schema (`sig_hash`, `ingest_version`, `is_deleted`) so the writer's door probes and the slot-window readers see one row model. Readers: F5 slot-landed, J3 consistency band, J7 recount band, gap-heal coverage probe, shed-redrive ranges, boot window, restart catch-up (routing already exists in `trades_recent.rs`, 0093). Cost: ~60 M rows / ~10 GiB, one part per flush.

### G.3 `pulse.transfers`

Same as `trades_v3`: `ReplacingMergeTree(ingest_version, is_deleted)`, `PARTITION BY toYYYYMM(block_time)`, `ORDER BY (mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)`, ZSTD on strings, TTL 13 months, single tier, compaction rule. Precondition: the transfers writer is repaired first (4.5 M/day vs 8-17 M in August), otherwise the table stays partial whatever its layout.

### G.4 Candles

```sql
CREATE TABLE pulse.candles_1s
( mint String CODEC(ZSTD(1)), ts DateTime CODEC(Delta, ZSTD(1)),
  open  AggregateFunction(argMin, Float64, Tuple(UInt64, Int32)),  high SimpleAggregateFunction(max, Float64),
  low   SimpleAggregateFunction(min, Float64),                     close AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
  vol_sol SimpleAggregateFunction(sum, Float64), vol_token SimpleAggregateFunction(sum, Float64),
  trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  formula_version SimpleAggregateFunction(max, UInt16) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMMDD(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 30 DAY DELETE
SETTINGS index_granularity = 8192, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000,
         min_age_to_force_merge_seconds = 21600, min_age_to_force_merge_on_partition_only = 1;   -- a closed day collapses after 6 h; late 1 s rows are rare and the day is small
-- candles_1s_mv: today's 0127 body + `127 AS formula_version`, FROM pulse.trades_v3 WHERE is_deleted = 0

CREATE TABLE pulse.candles_1m AS pulse.candles_1s
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 4096, ttl_only_drop_parts = 1, non_replicated_deduplication_window = 10000;   -- compaction job, not age rule (a month of 1 m is ~30 M rows; a late fold would rewrite it)
-- candles_1m_mv: today's 0015 body (chained FROM pulse.candles_1s) + max(formula_version)

CREATE TABLE pulse.candles_1h
( mint String CODEC(ZSTD(1)), ts DateTime CODEC(Delta, ZSTD(1)),
  open Float64, high Float64, low Float64, close Float64, vol_sol Float64, vol_token Float64,
  trades UInt64, buys UInt64, sells UInt64, formula_version UInt16, built_at DateTime )
ENGINE = ReplacingMergeTree(built_at) PARTITION BY toYYYYMM(ts) ORDER BY (mint, ts)
TTL ts + INTERVAL 25 MONTH DELETE SETTINGS index_granularity = 1024, ttl_only_drop_parts = 1;
-- st_background job every 5 min: INSERT INTO candles_1h SELECT mint, toStartOfHour(ts), argMinMerge(open), max(high), min(low), argMaxMerge(close), sum(vol_sol), sum(vol_token), sum(trades), sum(buys), sum(sells), max(formula_version), now()
--   FROM pulse.candles_1m WHERE ts >= toStartOfHour(last_built) - INTERVAL 2 HOUR AND ts < toStartOfHour(now()) GROUP BY mint, toStartOfHour(ts);   (RMT: a re-run replaces)
```
Why 1 h exists: measured demand (§C2 candles); why no 5 m/15 m rungs: fold cost ≤ 15 rows per bar once 1 m is month-partitioned, and every MV rung is a part per flush.

### G.5 Rollups

```sql
CREATE TABLE pulse.mint_daily
( mint String CODEC(ZSTD(1)), day Date,
  min_slot SimpleAggregateFunction(min, UInt64), max_slot SimpleAggregateFunction(max, UInt64),
  first_sig AggregateFunction(argMin, String, Tuple(UInt64, Int32)), first_time AggregateFunction(argMin, DateTime64(3,'UTC'), Tuple(UInt64, Int32)),
  last_sig  AggregateFunction(argMax, String, Tuple(UInt64, Int32)), last_price AggregateFunction(argMax, Float64, Tuple(UInt64, Int32)),
  trades SimpleAggregateFunction(sum, UInt64), buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  priced_trades SimpleAggregateFunction(sum, UInt64), priced_buys SimpleAggregateFunction(sum, UInt64), priced_sells SimpleAggregateFunction(sum, UInt64),
  vol_lamports SimpleAggregateFunction(sum, UInt64), fees_lamports SimpleAggregateFunction(sum, UInt64),
  exec_fee_lamports SimpleAggregateFunction(sum, UInt128),
  high_price SimpleAggregateFunction(max, Float64),                -- maxIf(price, ohlc_eligible): the same eligibility as candles → ATH = max over days
  uniq_traders AggregateFunction(uniqCombined64, String) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, day)
SETTINGS index_granularity = 1024, non_replicated_deduplication_window = 10000,
         min_age_to_force_merge_seconds = 3600, min_age_to_force_merge_on_partition_only = 1;   -- closed months are small (≤ 3 M rows): the age rule is safe here
-- NO TTL: ~90 k rows/day ≈ 5 GiB/year; it is the lifetime answer for counters, bounds, fees, exec-fee, first/last and ATH
-- mint_daily_mv: FROM pulse.trades_v3 WHERE is_deleted = 0; the same ordinal as candles (slot, tx_index | hash30(sig), event_index); NO block_time cutover predicate

CREATE TABLE pulse.trader_pnl_daily
( mint String CODEC(ZSTD(1)), trader String CODEC(ZSTD(1)), day Date,
  buy_lamports SimpleAggregateFunction(sum, UInt64), sell_lamports SimpleAggregateFunction(sum, UInt64),
  buy_tokens_raw SimpleAggregateFunction(sum, UInt64), sell_tokens_raw SimpleAggregateFunction(sum, UInt64),
  buys SimpleAggregateFunction(sum, UInt64), sells SimpleAggregateFunction(sum, UInt64),
  first_trade SimpleAggregateFunction(min, DateTime), last_trade SimpleAggregateFunction(max, DateTime),
  PROJECTION p_by_trader (SELECT * ORDER BY (trader, day, mint)) )
ENGINE = AggregatingMergeTree PARTITION BY toYYYYMM(day) ORDER BY (mint, trader, day)
TTL day + INTERVAL 13 MONTH DELETE
SETTINGS index_granularity = 4096, non_replicated_deduplication_window = 10000;
-- the projection lives inside the same parts: zero extra parts per flush; readers GROUP BY trader re-sum SimpleAggregateFunction columns correctly across unmerged rows
```
`mint_price_summary` and its MV are retired: ATH = `max(high_price)`, first/last = `min(day)`/`max(day)` over `mint_daily` (≤ 400 rows per mint = 1-2 granules).

### G.6 `pulse.holder_state`

```sql
CREATE TABLE pulse.holder_state
( mint String CODEC(ZSTD(1)), owner String CODEC(ZSTD(1)), balance_raw UInt64 CODEC(T64, ZSTD(1)), slot UInt64 CODEC(Delta, ZSTD(1)),
  boot_epoch UInt32, ver UInt64, source LowCardinality(String), writer_epoch UInt64 DEFAULT 0, is_deleted UInt8 DEFAULT 0,
  ingest_time DateTime64(3,'UTC') MATERIALIZED now64(3) CODEC(Delta, ZSTD(1)) )
ENGINE = ReplacingMergeTree(ver, is_deleted) PARTITION BY tuple() ORDER BY (mint, owner)
TTL toDateTime(ingest_time) + INTERVAL 7 DAY DELETE WHERE balance_raw = 0
SETTINGS index_granularity = 2048, non_replicated_deduplication_window = 10000;
-- weekly OPTIMIZE TABLE pulse.holder_state FINAL (8.7 GiB, single thread, off-peak). No hash partitioning (ft-1 T4: one block → 32 parts).
```

### G.7 State / lookup tables

`token_card`, `creates`, `coverage`, `holder_book_meta`, `graduations`, `cohorts`, `holder_snapshots`, `wallet_links`, `pools`, `dex_checked`, `exec_fee_inflated`, `creator_launch_history`: engine and keys unchanged (`ReplacingMergeTree(version)`); rebuilt with `PARTITION BY tuple()`, `index_granularity = 512` (1,024 for `creates`, `cohorts`, `wallet_links` > 3 M rows), `min_age_to_force_merge_seconds = 300`, `min_age_to_force_merge_on_partition_only = 0` (steady state ≤ 3 parts), `CODEC(ZSTD(3))` on `creates.uri/name/symbol`, `token_card.uri/description/image_url`, `cohorts.detail`. `creates` keeps `p_by_creator` and gains `PROJECTION p_by_slot (SELECT mint, slot, venue, block_time ORDER BY (slot, mint))`; the slot-window pager uses `LIMIT 1 BY mint` instead of `FINAL`. Expected point read: ≤ 3 parts x 512 ≈ 1.5 k rows (today 8.5-157 k). The indexer's own 220 k/day `coverage` and 124 k/day `creates` lookups are served from its in-process/Redis cache; ClickHouse remains the durable copy.

### G.8 Quarantine, ledgers, ops

```sql
-- trades_unpriced: mint first (every reader filters mint), day partitions, 30 d
ORDER BY (mint, reason, slot, sig_hash, event_index)
-- txs_undecodable: append-only facts; claims are a ledger
CREATE TABLE pulse.txs_undecodable_claims (venue LowCardinality(String), window_start DateTime64(3,'UTC'), claimed_by String, claimed_at DateTime64(3,'UTC'), outcome LowCardinality(String))
ENGINE = ReplacingMergeTree(claimed_at) ORDER BY (venue, window_start);       -- claim = INSERT; read = ORDER BY claimed_at DESC LIMIT 1 BY venue, window_start
-- slot ledger: every slot, from the stream's status frames
CREATE TABLE pulse.slot_ledger (slot UInt64, expected UInt32, landed UInt32, status Enum8('pending'=0,'ok'=1,'missing'=2,'forked'=3,'written_off'=4), judged_at DateTime, ver UInt64)
ENGINE = ReplacingMergeTree(ver) PARTITION BY intDiv(slot, 2000000) ORDER BY slot TTL judged_at + INTERVAL 30 DAY DELETE;   -- ~9 days per partition, inserts slot-sequential
-- ops
CREATE TABLE ops.ch_repair_log (ts DateTime, table LowCardinality(String), unit String, reason LowCardinality(String), rows_before UInt64, rows_after UInt64, duration_ms UInt32, actor LowCardinality(String), outcome LowCardinality(String))
ENGINE = MergeTree PARTITION BY toYYYYMM(ts) ORDER BY (ts, table);
CREATE TABLE ops.ch_parity_log (ts DateTime, check LowCardinality(String), unit String, expected Float64, actual Float64, ok UInt8) ENGINE = MergeTree PARTITION BY toYYYYMM(ts) ORDER BY (check, ts);
```
`watermark` → Redis; `slot_expected` → month partitions (or replaced by `slot_ledger`); system logs: `query_log` 14 d, `part_log` 14 d, `text_log` 7 d, `trace_log` 3 d, `processors_profile_log` off.

### G.9 Users and profiles

| User | Profile | Limits |
|---|---|---|
| `st_writer` | `st_writer` | `deduplicate_blocks_in_dependent_materialized_views = 1`, `max_insert_block_size 1048576`, `max_execution_time 300` |
| `st_interactive` | `st_interactive` (exists) | priority 1, 8 s (constraint 1..30), 1.5 GB/query, 6 GB/user, 40 M rows, 2 GiB, 24 concurrent, `cancel_http_readonly_queries_on_client_close = 1` |
| `st_background` | `st_background` (exists) | priority 10, 1 thread, 300 s (1,800 for repair/compaction), 400 MB (2 GB repair), 120 M rows, 4 concurrent |
| `ops_mcp_ro`, `st_ai_ro` | readonly 2 | 30 s, 4 GB |
| `default` | nobody | `<min>1</min>` on `max_execution_time`, `max_memory_usage_for_user 6e9` |

Server: `max_server_memory_usage_to_ram_ratio 0.75` with the pod limit at 28 Gi (page cache no longer charged against the 20 GB cap that peaks at 95 %); mark cache 1 GiB after part churn falls; `background_pool_size 16` x ratio 2 (the live 64 must be explained: **UNKNOWN** override, REV §43.8).

---

## H. Candle architecture (exact flow)

What exists today: two rungs (1 s day-partitioned, 1 m day-partitioned) with `candles_1m_mv` chained from `candles_1s` (0015) and `mint_price_summary_mv` chained from `candles_1s`; 14 API resolutions folded at read; the open bucket from `LiveBarBook` over WS; FE polls `/candles` every 2 s. What is correct: the fold arithmetic (1 m == 1 s on 9,724/9,724 buckets; counts/volumes match raw; OHLC matches raw for everything folded after the 09-29 18:00 formula). What is expensive: 1 m reads at 100 parts / 650-700 k rows per call because of 366 day partitions (1 h: 25 k calls/6 d; 1 d: 3 k calls at p95 747 ms); one part per flush in both rungs and the summary; lightweight deletes at 3.5-10 s; the Blob re-seed. What is broken: formula versioning (eight in-place `MODIFY QUERY` since 0009; history is a patchwork), `candle_day_trust` ends 08-26, repair queue 13 k deep and unattempted, phantom rows folded.

```
trades_v3 INSERT (rows of Confirmed slots; one block per 5 s flush)
  └─ candles_1s_mv (formula 127 + formula_version) ─▶ candles_1s (AMT, day, 30 d)
        └─ candles_1m_mv (0015 body, chained) ─▶ candles_1m (AMT, MONTH, 13 mo)
              └─ every 5 min: st_background job ─▶ candles_1h (RMT(built_at), month, 25 mo)
read: 1S ← 1 s · 5S/15S/30S fold 1 s · 1 ← 1 m · 3/5/15/30 fold 1 m · 60 ← 1 h (+ current hour folded from 1 m) · 240/360/720/1440 fold 1 h
open bucket: LiveBarBook (WS frames), unchanged; /candles poll served from the RAM ring for the settled prefix
gaps: not stored; carry_unpriced_bars on read (unchanged)
```

Costs (arithmetic on measured inputs): parts/day 1 s 17.3 k, 1 m 17.3 k, 1 h 288; bytes/day 1 s ~430 MiB, 1 m ~33 MiB, 1 h ~3 MiB; 1 m chart 650 k → ~300-2 k rows; 1 d chart 649 k → ≤ 7.2 k rows; merge amplification unchanged for 1 s (14x) and lower for 1 m (month partitions, fewer parts). Removed: `mint_price_summary` (17 k parts/day, 56x amp), the 5 m/15 m rungs PROP proposed (≈ 52 k parts/day), lightweight deletes, the Blob re-seed.

Correctness rules: (1) a formula change = `MODIFY QUERY` + `formula_version` bump + an explicit rebuild of the window the product wants re-stated (`pulse_repair.candles_1s` from `trades_v3` per day → `REPLACE PARTITION`; `pulse_repair.candles_1m` from the repaired 1 s per month → `REPLACE PARTITION`; the 1 h job re-runs the range); history outside that window keeps its `formula_version` and the API can expose it; (2) `REPLACE PARTITION` does not fire MVs (ft-1 T5) so every rung is rebuilt explicitly, finest first; (3) the trust ledger becomes a parity check (1 m vs 1 s per day sampled; 1 h vs 1 m per hour) writing `ops.ch_parity_log` with an alert, and does not gate reads; (4) late rows (history walks) are additive and need no repair; (5) forked rows never reach the MV (Confirmed gate); the residual `unconfirmed` rows judged forked later are tombstoned in `trades_v3` and their (mint, day) cells are queued for the next partition rebuild of that day/month, rate-limited, logged.

Rejected alternatives: refreshable/scheduled 1 s and 1 m (adds ≥ 30 s staleness the bots and terminal would see); SummingMergeTree (no ordinal for open/close); application-written closed candles as the primary path (the MV is auditable against `trades_ohlc` by test); versioned candle rows with `argMax` at read (every bar read pays the version merge; partition swap is cheaper for whole days).

---

## I. Storage architecture

| Decision | FINAL | Evidence |
|---|---|---|
| Serving tier | one local Premium SSD tier (`default` policy) for every serving table; `hot_cold` and the 45 GiB Blob cache retired in Phase 5 | Blob cost $3.2/month storage vs P30 +$68/month; Blob NetworkError 3.1 % of 51 M requests (Azure side); 4.6 ms/GET (CH timer; 23-25 ms Azure server latency); 77-84 % of Blob egress inside killed queries; cache admits ~22 GB/7 d; dust engine (§C #2) |
| Disk | P30 1 TiB (5,000 IOPS / 200 MB/s) before Phase 3 (online expand, as P10 → P20 was done 08-26); by month 9-12 at flat volume: 2 TiB. Premium SSD v2 needs a **zonal** node pool (chpoole4 has no zone): either a new zonal pool for ClickHouse (the milestone-B replica is the natural moment) or P40 (2 TiB, $285) | single-tier footprint after Phase 3 ≈ 375 GiB, ~1.0 TiB at +12 months flat (REV §38.1); disk is today's saturated resource, reads fall ~90 % after Phase 3 |
| Retention | raw trades/transfers 13 months online (TTL by part), Parquet archive of each month to `ch-archive` before the drop; candles 1 s 30 d, 1 m 13 mo, 1 h 25 mo; rollups: `mint_daily` no TTL, `trader_pnl_daily` 13 mo; `holder_state` zero-balance 7 d | product requirement **UNKNOWN**; a 6-month raw window keeps the P30 for ~2 years; the archive is readable with `azureBlobStorage(...)` for audits |
| Blob | `ch-backups` (nightly incremental + weekly full, 14 d, soft-delete + versioning) and `ch-archive` only | no backups exist |
| Cache | none for serving data (nothing is remote); page cache of the node (18-22 GB) is the read cache; `mark_cache_size` 1 GiB after part churn falls | 2 GiB mark cache "full" of dead entries today (7.07 M files, trades needs 27.7 MB) |
| Compaction | closed `trades`/`transfers`/`candles_1m` partitions: `OPTIMIZE PARTITION FINAL` by the compaction job when parts > 8 (one partition per off-peak run); `candles_1s`, `mint_daily`, state tables: age rule | ft-1 T5 (age rule re-merges a whole month on one late row) |
| Fallback if the disk budget is refused | PROP's hot/cold two-table design **with** month partitions, one part per partition written once by a nightly job, and without the `Merge` view's `FINAL` semantics (readers must query hot and cold explicitly by date) | REV §35 |

---

## J. Correctness and repair

Principle: derived data is a pure function of confirmed, deduplicated, versioned raw rows; nothing is ever corrected in place on a serving table.

| Case | How it is handled | Where it is visible |
|---|---|---|
| duplicate trade (same chunk re-sent) | rejected by the deduplication token at the table and at every MV target (`deduplicate_blocks_in_dependent_materialized_views = 1`, window 10,000) | `ClickHouseProfileEvents_DuplicatedInsertedBlocks` per table; writer `dedup_outcome_total{outcome="token_rejected"}` |
| duplicate trade (same key, different chunk: a re-decode, a heal that re-fetched a slot already written) | a higher `ingest_version` for the same key; merges keep the newest; readers use `LIMIT 1 BY key ORDER BY ingest_version DESC` or `FINAL`; **the MV targets have already folded the first copy**, so the writer's pre-flush door (`RecentTradeKeys` + committed-frontier probe, today's mechanism, now backed by `trades_recent` instead of a slot-first scan) must still drop known keys before the INSERT; the residual is caught by the parity job and repaired by partition rebuild | `dedup_outcome_total{outcome="door_dropped"}`; `ops.ch_parity_log` |
| **token invariant** (from the ft-1 T2 hazard) | one sealed chunk = one block = one token; `chunk_seq` is persisted with the chunk's row-set fingerprint before the send; a chunk is never re-sealed with a different row set under the same token; a partially committed attempt (network error after the server accepted) is re-sent byte-identical; an attempt whose row set must change (e.g. after a crash mid-seal) gets a new `chunk_seq` and passes the door again | boot assertion; `writer_chunk_reseal_total` (must be 0 except after crashes) |
| missing trade / missing slot | `slot_ledger`: expected (BlockMeta count filtered by our programs) vs landed; `missing` after 60 s → gap-heal replays the slot range from the chain with tokens; `written_off` after N attempts raises an alert | `slot_ledger` status counts; `st_indexer_slot_ledger_missing_slots` |
| forked slot | primary: rows of a slot are held until `SlotStatus::Confirmed`; `Skipped`/`Dead` rows are dropped before any INSERT. Residual (rows released after the 30 s fail-open with `lane = 'unconfirmed'`, later judged forked): a tombstone version (`is_deleted = 1`) is written for each row; the (mint, day) cells they touched are queued for the next partition rebuild of that day/month; the parity job verifies | `forked_rows_dropped_total`, `unconfirmed_rows_total`, `phantom_rows_total{judged, repaired}` |
| late trade (heal, history walk, catch-up) | inserted into its month partition with tokens; additive folds are correct (argMin/argMax carry the ordinal); a late row into a closed month is a small part until the compaction job collapses it | `ch_late_rows_total{lane, age_bucket}` |
| bad decoder result / incorrect decimals / incorrect price | a re-decode writes a higher `ingest_version` (raw rows self-correct); derived tables: the affected (table, partition) units are rebuilt from raw into `pulse_repair.*` and swapped (`REPLACE PARTITION`), finest rung first; a decoder change that affects a whole period is declared as a REPROCESS window by the operator and rebuilt month by month on `st_background`; `formula_version` on candle rungs records which formula each bucket carries | `ops.ch_repair_log` |
| incorrect market cap | market cap = price x supply is computed by the API/indexer from `mint_daily.last_price` (or the live card) and `token_card.supply_raw`; a wrong supply is a `token_card` version, a wrong price is a candle/rollup rebuild as above; nothing is stored as "market cap" in ClickHouse | |
| historical correction (formula change on candles, rollup body change) | `MODIFY QUERY` + `formula_version` bump + rebuild of the window the product funds, from local raw rows (never from Blob); rungs rebuilt finest → coarsest; the 1 h job re-runs | `ops.ch_repair_log`, `formula_version` per bucket |
| backfill of a new mint's history | history walk writes old days through the old-partition lane with tokens into the same table; MVs fold them (additive); no repair needed; partition compaction bounds the parts | `ch_late_rows_total{lane="history_walk"}` |
| rollup drift detected | parity job (hourly, 100 random (mint, day) cells; 20 mints for 1 m vs 1 s; 20 mints for holder_state vs meta) writes `ops.ch_parity_log` and alerts on `disagree > 0`; drift is repaired by partition rebuild (month of `mint_daily` = ~90 k mints x days ≈ 3 M rows, rebuilt from one month of `trades` ≈ 550 M rows at 1 thread ≈ 50 min-1.5 h) | `ClickHouseRollupParity` alert |

Repair workflow (all tables):

```
1. INSERT INTO pulse_repair.<table> SELECT <the table's MV body> FROM pulse.trades_v3 WHERE <partition> AND is_deleted = 0      (st_background, max_threads 1, priority 10, max_execution_time 1800, one unit at a time, never during the archive export or the compaction job)
2. verify: count() and the table's additive sums (trades, vol) within the parity tolerance; sampled key diff vs the serving partition
3. ALTER TABLE pulse.<table> REPLACE PARTITION <p> FROM pulse_repair.<table>      (atomic; old parts detach → dropped after 24 h)
4. cascade: candles_1s day → candles_1m month → candles_1h job for the hours; mint_daily / trader_pnl_daily month
5. INSERT INTO ops.ch_repair_log
never: DELETE, ALTER UPDATE, DROP PARTITION + reinsert on a serving table; never a read of the Parquet archive for repair
```

The gate/ledger machinery of the current program (`mint_daily_backfill_ledger`, fold-confirm, trust verifier, `rollup_repair`, `candle_repair_queue`) is not retired on day one: it runs in shadow for 14 days after Phase 2 (tokens + Confirmed gate) and is retired when `rollup_answer_total{reason IN (gate_closed, zero_flag_off)}` and the parity job both show zero disagreement; the parity job and its alert stay permanently.

---

## K. Operations

| Concern | FINAL | Evidence for the choice |
|---|---|---|
| Backups | `clickhouse-backup` sidecar (already in `k8s/frankfurt/data/clickhouse.yaml`, never deployed): nightly incremental + weekly full to Blob `ch-backups`, 14-day retention; Blob soft-delete 14 d + versioning on `trenchchcold`; weekly Azure disk snapshot (4 kept); **restore drill into staging before any DDL**, then quarterly | no backup exists: RPO 65 d hot, infinite for Blob-resident data |
| HA | milestone A: single node; RTO = PVC re-attach (~5-10 min) or restore (hours). Milestone B (trigger: first successful restore drill AND Phase 3 done): 3-pod ClickHouse Keeper on three nodes, tables converted to `Replicated*` (24.8 `convert_to_replicated` flag file per table, one restart each), `clickhouse-1` (E4ps_v6 + P30) as async replica (`insert_quorum = 0`), interactive reads via a service with `load_balancing = first_or_random` and a lag check (`ReplicasMaxAbsoluteDelay < 30 s` else writer), PDB relaxed so nodes can drain | the pod cannot be moved today (PDB `minAvailable 1`, single pool, 8 cordons in 10 d, cluster `Failed`); every node-image upgrade is blocked; +$331/month |
| Deploys (indexer) | preStop drain, grace 180 s, readiness on cursor load, spill file replay; RollingUpdate kept | channel abandoned on stop today; 48 pods in 30 d |
| Deploys (ClickHouse) | config changes via the StatefulSet (orphan-recreate when the immutable PVC template blocks `apply`), one pod roll (2-3 min); the indexer spills to disk meanwhile (2 GiB ≈ 1 h) instead of dropping after 25 s | today a 25 s ClickHouse blip drops rows |
| Rollback | every phase in §N has a flag or a `RENAME`/`EXCHANGE` back; old tables kept 7 days after each swap; `max_table_size_to_drop` raised only for the scheduled drop | |
| Repair | §J workflow; `ops.ch_repair_log` is the audit trail; the compaction job and the archive export are the only other writers of DDL-level operations, each single-partition, off-peak, mutually exclusive | |
| Capacity actions | disk 70 % warn / 80 % page; P30 → 2 TiB decision at 60 %; E4ps → E8ps when CPU p95 > 2.5 cores for a week | |
| Runbooks to write | restore drill; cutover (`EXCHANGE` or `RENAME` + MV re-attach); compaction job; archive export; adding a chain (`pulse_<chain>` from DDL templates); replica promotion | |

---

## L. Observability

> **Status 2026-10-02:** alerts of P3 merged to dev; live scoreboard (P4a, PR st#3007) and app-side metrics (P4b, PR st#3003) open. The authoritative list of every metric, its source, why it exists and its baseline is `TELEMETRY.md`; this section stays the design intent.

Metrics (name → source → why):

- Ingestion: `st_indexer_ch_inserts_total{table,outcome}` (exists), `st_indexer_ch_insert_rows_total{table,lane}`, `st_indexer_ch_insert_duration_seconds{table}`, `st_indexer_ch_flush_reason_total{table,reason=age|rows}`, `st_indexer_writer_queue_fill_ratio`, `st_indexer_writer_spilled_rows_total{lane}`, `st_indexer_writer_dropped_rows_total{producer}` (replaces silent `try_send`), `st_indexer_dedup_outcome_total{lane,outcome}`, `st_indexer_writer_chunk_reseal_total`, `st_indexer_slot_status_lag_seconds{status}` (Processed → Confirmed), `st_indexer_forked_rows_dropped_total{venue}`, `st_indexer_unconfirmed_rows_total`, `st_indexer_slot_ledger_missing_slots`, `st_indexer_phantom_rows_total{judged,repaired}`.
- Storage/merges (ClickHouse exporter `:9363`, exist): `PartsActive`, `MaxPartCountForPartition`, `TotalPartsOfMergeTreeTables`, `DiskUsed_default`/`DiskAvailable_default`, `Merge`, `MergedRows`, `MergedUncompressedBytes`, `BackgroundMergesAndMutationsPoolTask`, `PartMutation`, `DuplicatedInsertedBlocks`; from `ops.ch_parts_hourly`/`ch_storage_snapshot` exported as gauges: `ch_table_parts{table}`, `ch_partition_parts_max{table}`, `ch_merge_write_amplification{table}`.
- Queries: `Query`, `SelectQuery`, `FailedQuery`, `SelectedBytes/Rows`, `MemoryTracking`; per lane and shape from `ops.ch_query_shapes_hourly` keyed on `log_comment` (every client sets `shape=<id> lane=<lane>`): `ch_query_duration_quantile{lane,shape,q}`, `ch_query_read_rows{lane,shape}`; error metrics `ClickHouseErrorMetric_TIMEOUT_EXCEEDED`, `TOO_MANY_BYTES`, `TOO_MANY_ROWS`, `MEMORY_LIMIT_EXCEEDED`, `READONLY`, `CANNOT_PARSE_INPUT_ASSERTION_FAILED`.
- Data quality: `ops.ch_parity_log` → `ch_parity_disagree_total{check}`; `ch_candle_missing_buckets`; `ch_late_rows_total{lane,age_bucket}`; `ch_repair_units_total{table,reason,outcome}`; `ch_formula_version{rung}`.
- Disk/node (node-exporter, exist): `node_disk_io_time_seconds_total`, `node_disk_read_bytes_total`, `node_disk_reads_completed_total` for the data device.
- Replication (milestone B): `ReplicasMaxAbsoluteDelay`, `ReplicasMaxQueueSize`, `ReplicatedPartFailedFetches`, Keeper `zk_*`.
- Backups: `clickhouse_backup_last_backup_end`, `clickhouse_backup_last_backup_size`.

Alerts (expression sketch → threshold → severity): `ClickHouseDiskUsageHigh` > 70 % 30 m warn / > 80 % page; `ClickHouseDiskBusy` io_time > 0.7 for 30 m warn; `ClickHousePartsPerPartitionHigh` > 150 warn; `ClickHouseNewPartsRateHigh` > 2x 7-day baseline for 30 m warn (would have caught 09-26); `ClickHouseFlushContract` inserts/h per table > 1.5 x 3600/age_s warn; `ClickHouseMergeBacklog` > 48/64 for 15 m warn; `ClickHouseMutationBacklog` > 0 for 15 m warn (target 0 mutations); `ClickHouseDeletesPerDay` > 0 warn; `ClickHouseInsertLatencyHigh` p95 > 500 ms 10 m warn; `ClickHouseInsertFailures` > 0 page; `ClickHouseWriterSpilling` > 0 5 m page; `ClickHouseWriterDropping` > 0 page; `ClickHouseQueryTimeouts` > 100/h warn (target < 5); `ClickHouseInteractiveP95` > 250 ms 15 m warn, p99 > 2 s page; `ClickHouseMemoryNearCap` > 0.9 10 m warn; `ClickHouseReadonlyRejections` > 10/h warn; `ClickHouseInsertParseErrors` > 0 warn; `ClickHouseBackupStale` > 26 h page; `ClickHouseMissingSlots` > 0 15 m warn; `ClickHousePhantomUnrepaired` > 0 30 m warn; `ClickHouseUnconfirmedRows` > 1 % of rows 15 m warn; `ClickHouseSlotStatusLag` p95 > 10 s warn; `ClickHouseRollupParity` disagree > 0 warn; `ClickHouseCandleMissing` > 0 30 m warn; `ClickHouseReplicaLag` > 60 s page (B); `ClickHouseKeeperQuorum` < 2 page (B); `ClickHouseDeadman` page.

Dashboards: extend `clickhouse-workload` with parts/partition heatmap per table, insert cadence and flush reason per table, merge write amplification, lane p50/p95/p99 by shape, timeouts by shape, disk util/IOPS vs provisioned, repair and parity logs, data-quality panel (missing slots, forked dropped, unconfirmed, duplicates, formula versions), backup age.

---

## M. Cost and capacity model

### M.1 Cost (USD/month; measured = Azure Cost Management last 30 d and Retail Prices API 2026-09-30, `evidence/clickhouse-2026-09-30/audit-infra.md` and REV `infra.md` §7-8; estimates marked)

| Line | CURRENT (measured) | FINAL now (Phase 3-5) | FINAL at 2 TiB (month 9-12, estimate) | FINAL + replica (milestone B, estimate) |
|---|---|---|---|---|
| ClickHouse VM E4ps_v6 | $177 | $161 (list) | $161 | $322 (x2) |
| data disk | P20 $81 | **P30 $149** | P40 $285 or PSSD v2 2 TiB ≈ $206 (zonal pool required) | + P30 $149 |
| OS disks | $24 (incl. 9 orphaned surge disks) | $22 | $22 | $44 |
| Blob storage | $3 (189 GB Hot) | $4-8 (backups 200-400 GB) + ~$1 per 60 GB of Parquet archive | $10 | $12 |
| Blob operations | $22 (1.72 M GETs/day) | ~$0.5 (backup PUT/GET only) | $0.5 | $1 |
| egress | $53 internet (**UNKNOWN** source pod) + $11 intra-region (Blob reads) | $53 + ~$0 | $53 | $55 |
| snapshots | $8 | $15 (1 TiB, 4 weekly) | $25 | $40 |
| Keeper | 0 | 0 | 0 | ~$0 (3 small pods on existing pools) |
| **total** | **≈ $380** | **≈ $410** | **≈ $470-550** | **≈ $740-800** |

Where the money moves: −$22 Blob reads, −$11 intra-region egress, +$68 P30; the disk is the only growing line and it grows with the retention decision. Engineering cost not in the table: FINAL removes the nightly copy job, the staging table, the `Merge` view and the late-row lane that PROP carried, and removes the Blob failure class from the serving path.

### M.2 Capacity (measured basis: 15-21 M trades/day, 18.2 M on 09-29; Jun 88 M → Jul 300 M → Aug 560 M → Sep 536 M rows/month; 105 B/row on the mint-first table with ZSTD measured on ft-1 (173 B/row today); transfers 107 B/row; candles 1 s 430 MiB/day; `trader_pnl_daily` 115 MiB/day; `mint_daily` 14 MiB/day; holder_state +240 M raw rows/month gross)

| | after Phase 3 | +3 mo | +6 mo | +12 mo flat | +12 mo at 2x | +12 mo at 5x |
|---|---|---|---|---|---|---|
| trades (13 mo) | 185 GiB | 240 | 295 | 400 GiB | 760 | 1.8 TiB |
| trades_recent | 10 | 10 | 10 | 10 | 20 | 50 |
| transfers (writer repaired to ~8 M/day) | 40 | 115 | 190 | 330 | 640 | 1.6 TiB |
| candles 1 s + 1 m + 1 h | 18 | 21 | 25 | 32 | 65 | 160 |
| mint_daily (no TTL) + trader_pnl_daily x2 | 22 | 45 | 70 | 115 | 230 | 570 |
| holder_state + holder tables | 12 | 16 | 20 | 28 | 55 | 140 |
| state, quarantine, ledgers, ops, logs | 18 | 19 | 20 | 22 | 35 | 70 |
| scratch (largest month x 1.2) + compaction headroom | 70 | 70 | 70 | 70 | 140 | 350 |
| **total** | **≈ 375 GiB** | **≈ 535** | **≈ 700** | **≈ 1.0 TiB** | **≈ 1.9 TiB** | **≈ 4.7 TiB** |
| disk (≤ 75 % used) | P30 | P30 | P30 | 2 TiB | 4 TiB PSSD v2 | 8 TiB + second node |
| reads/day | < 6 TB (from 51-67) | | | ~7 TB | ~12 TB | ~30 TB |
| CPU (4 vCPU) | ~0.7 avg / 1.3 p95 (from 1.43 / 2.28) | | | ~0.9 / 1.6 | ~1.5 / 2.5 | E8ps_v6 |
| disk I/O | < 500 IOPS / < 30 MB/s (from 2,010 / 140) | | | | fits P30/P40 | PSSD v2 10-20 k IOPS |
| parts/day | ≈ 200 k at 5 s (from 300-700 k) | | | | ~250 k (rows-bound flushes) | ~300 k |
| write throughput | 225 rows/s avg; peak **UNKNOWN** (aggregate `slot_expected` per slot in Phase 0) | | | | 450 | 1,100 |
| merge workload | ≈ 90 GB/day writes (from 150-426) | | | | 180 | 450 |

First bottleneck: the data disk size at ~month 9-12 at flat volume (P30 → 2 TiB), which is a retention decision; CPU stays under 2 cores p95 until ~3x; the single node's availability posture (restore-from-backup) is the first *operational* limit and is what milestone B addresses. Distributed ClickHouse is not needed before a second Solana-scale chain or ~5x.

---

## N. Migration plan (staged, no data loss)

Every phase: change, expected impact, validation, rollback, risk. No phase depends on a number the previous phase did not produce. Nothing is dropped until its replacement has served production for 7 days.

**Phase 0 — Baseline and safety (1 week, no user-visible change).** (a) Backups: `ch-backups` container, SOPS secrets, deploy the sidecar (StatefulSet orphan-recreate + one pod roll at the quietest hour; take an `az snapshot` first), Blob soft-delete 14 d + versioning, one full backup, **restore into staging and count rows** — the hard gate. (b) Alerts: flush contract, new-part rate, timeouts, readonly rejections, parse errors, backup age, disk busy. (c) `log_comment = shape=<id> lane=<lane>` on every st-indexer and st-api statement (client change only). (d) Engine proofs on a **24.8.14.39** lab image (ft-1 ran 25.3): token dedup through the chained MVs including the non-identical-rechunk case; `EXCHANGE TABLES` with four MVs attached under concurrent inserts; `REPLACE PARTITION` not firing MVs; open-month part count under 17 k flushes/day (unmeasured); the age-rule re-merge cost on a real 50 GiB partition (extrapolated today). (e) Add the `slots` filter behind a log-only flag and measure Processed → Confirmed lag (**UNKNOWN**). (f) Aggregate `slot_expected` to a per-slot peak (**UNKNOWN**). (g) Before-benchmark: 24 h of `ops.v_ch_top_shapes_daily`, disk, timeouts. Rollback: n/a. Risk: the orphan-recreate restarts ClickHouse once (2-3 min; the indexer drops after ~25 s until Phase 2 — accept one gap-heal).

**Phase 1 — Low-risk fixes (1-2 weeks, flags and small-table swaps).** Users `st_writer`/`st_interactive`/`st_background` bound; `<min>1</min>` and `max_memory_usage_for_user 6e9` on `default`; cancel-on-close in every profile; the Code-164 caller (`transfers_backfill::traded_filter_sql`, already fixed on prod by `506617379`) kept at 0 by the `READONLY` alert and the URL-options rule for every > 8 KiB statement; the `CANNOT_PARSE_INPUT` insert found via `text_log`; rollup coverage (`mint_daily_mv` extended with exec-fee, priced counts, `high_price`, `last_price`, `uniq_traders`; fee tier re-cut with `MODIFY QUERY` + rebuild of the affected days via `pulse_repair` + `REPLACE PARTITION`); counters, exec-fee, bounds, ATH, first/last switched to the rollup; the descending-deadline ladder removed; the two zero-result families removed; small-table rebuilds (`CREATE ... AS` + `INSERT SELECT` + `EXCHANGE`, minutes each) at granularity 512/1,024 with forced merges and `creates.p_by_slot`; small-table inserters 30 s, `slot_expected` 30 s, `watermark` → Redis; `processors_profile_log` off, logs 14 d; drop the 1,144 detached directories; stop the `candles_1m` Blob re-seed. Expected: reads 51-67 → ~15-20 TB/day; kills → < 500/day; point reads → < 3 k rows/call; parts −40 %; Code 164 → 0. Validation: `ops.v_ch_top_shapes_daily` per family; `ClickHouseErrorMetric_READONLY` = 0; `rollup_answer_total{gate_closed}` trend. Rollback: each item a flag or `EXCHANGE` back.

**Phase 2 — Ingestion contract (1-2 weeks, writer code).** Sequence-based durable tokens on every inserter with the one-chunk-one-block invariant; MV dedup in the `st_writer` profile; dedup window 10,000 on every MV target and small table; INSERT timeouts; spill queue + fill/spill/drop metrics; preStop drain + grace 180 s + readiness on cursor load; the Confirmed gate behind `CH_CONFIRMED_GATE` (on only after Phase 0's lag measurement is acceptable; 30 s fail-open); `slot_ledger` written from slot status; `trades_recent` (0093) provisioned and seeded (three boots) so the slot-window readers are ready before Phase 3; the door probes re-pointed at `trades_recent`. Expected: duplicate folds → 0 on a 24 h cohort; rows lost per deploy → 0; phantom rows → ~0; `gate_closed + zero_flag_off` → 0. Validation: `DuplicatedInsertedBlocks` per target after a forced replay; a restart drill with a known slot range; `forked_rows_dropped_total` vs J7 over a week (J7 stays as the independent check). Rollback: per-feature kill switches. Risk: medium (writer code); the gate's latency cost.

**Phase 3 — Trades storage (P30 first; 1 day of work, 6-8 h of copy, ≤ 2 min writer pause).** (a) P20 → P30 online. (b) `pulse.trades_v3` empty (§G.1). (c) Copy oldest months first from the Blob-resident partitions (each month read once, sequentially, `st_background`, off-peak; **copy rate is an estimate**: the ft-1 figure came from filtered fills; measure the first month and re-plan), `OPTIMIZE PARTITION FINAL` per month, parity per month (`count()`, `uniqExact(mint, slot, sig_hash, event_index)`; this also answers the August-duplicate question, REV §43.5); (d) copy the hot days; (e) **shadow reads**: for 24 h route a canary share of interactive single-mint reads to `trades_v3` behind a flag and compare row counts and latency per shape; (f) pause the writer (standby handover), copy the delta by slot range, `EXCHANGE TABLES pulse.trades AND pulse.trades_v3` (or `RENAME` + re-attach the four MVs from prepared statements, per the Phase 0 proof), set `CH_TRADES_MINT_ORDERED = 1`, resume; (g) keep `trades_old` 7 days (raise `max_table_size_to_drop` for the scheduled drop only), then drop; the Blob partitions go with it. Expected: single-mint rows/call 8.7-20 M → ≤ 0.12 M; kills → < 50/day; trades read bytes −90 %; disk busy < 25 %; 0 Blob GETs from trades; trades 283 → ~185 GiB. Validation: the §O table, first hour and first 24 h; `trades_recent` served/fallback counters. Rollback: `EXCHANGE`/`RENAME` back, re-attach MVs, flag off, < 5 min; the delta written to `trades_v3` in between is copied back by slot range. Risk: medium; mitigations: backup < 24 h, ft-1 rehearsal (0092 runbook), the Phase 0 24.8 proofs, the canary.

**Phase 4 — Derived tables (2-3 weeks, built beside the old objects, switched by read flags).** `candles_1m_v2` (month partitions) seeded from the old `candles_1m` locally, MV re-pointed; `formula_version` on both rungs; `candles_1h` + job; `mint_price_summary` MV dropped and its readers moved to `mint_daily`; `trader_pnl_daily` TTL 13 mo + `p_by_trader` (`ALTER ADD PROJECTION` + `MATERIALIZE`), then `idx_trader` and `idx_mint` dropped from trades; `txs_undecodable_claims` ledger; partition-swap repair job + `ops.ch_repair_log` + parity job + `ops.ch_parity_log`; candle history re-stated under formula 127 for the funded window (local data only); `holder_state` rebuilt beside (`RMT(ver, is_deleted)`, TTL, weekly OPTIMIZE) and `EXCHANGE`d. The gate/ledger machinery runs in shadow through this phase. Expected: mutations 0, deletes 0, 1 m/1 h/1 d chart rows 650-700 k → < 8 k, wallet 9 M → < 50 k rows, parts/day ≈ 200 k, no Blob reads from candles. Validation: candle parity 1 m vs 1 s (1,000 random cells); `MutatePart` rate 0; `ops.v_ch_top_shapes_daily`. Rollback: read flags per rung; old tables until Phase 7.

**Phase 5 — Transfers, single tier, Blob retirement (1-2 weeks).** Transfers writer repaired (source defect) then `transfers_v3` by the Phase 3 procedure; `hot_cold` removed from every table; the 45 GiB cache freed; monthly Parquet archive job + 13-month TTLs enabled; `ch-cold` drained (archive first), then deleted; weekly disk snapshots. Expected: transfers per-mint reads 12 M → ~10 k rows; Blob GETs from serving = 0. Validation: `AzureGetObject` = backup traffic only; `system.parts` per disk = `default` only. Rollback: the policy can be re-attached; the archive is additive.

**Phase 6 — Replica + Keeper (trigger: restore drill passed and Phase 3 done).** Keeper (3 pods, own PDB, three nodes), `convert_to_replicated` per table (one restart each), `clickhouse-1` on E4ps_v6 + P30 (zonal pool if PSSD v2 is the 2 TiB choice), interactive reads via the service with a lag check, ClickHouse PDB relaxed. Validation: `ReplicasMaxAbsoluteDelay < 10 s`; a drain of the writer node with reads unaffected. Rollback: the non-replicated tables stay until verified.

**Phase 7 — Decommission (after 7 clean days on each replacement).** `trades_old`, `transfers_old`, old `candles_1m`, `candles_1m_backfill_*`, `mint_price_summary` + MV, `trade_rollup_5m`, `idx_mint`/`idx_trader`, `watermark`, the 9 empty tables, the gate/ledger tables once the parity run is clean, the `hot_cold` policy and `blob_cached` disk from `storage.xml`, `clickhouse-static-pv.yaml`, obsolete migration records; the ops collector's hourly DDL replaced by one `CREATE ... IF NOT EXISTS` at boot.

---

## O. Validation (what to measure after rollout)

| Family / metric | CURRENT (09-30) | after Phase 1 | after Phase 3 | after Phase 4/5 |
|---|---|---|---|---|
| counter rebuild per mint | 22 k calls, 26 TB, 8.7-20 M rows/call, p95 15 s, 2,600 kills | < 2 k calls, p95 < 1 s | rows/call < 150 k, p95 < 0.5 s | same |
| exec-fee / min-max slot / ATH raw | 27 k + 7.3 k + 2 k calls, 17 TB | 0 raw (rollup) | | |
| tape | 441 calls, 35 M rows/call, p95 3.8 s | | < 100 k rows/call, p95 < 100 ms | |
| top traders per mint / wallet | 4.6 M / 9 M rows/call | | < 200 k | < 50 k (projection) |
| classifier | 731 calls, 5.2 TB, p95 17-39 s | from `mint_daily`: < 0.1 TB, p95 < 5 s | | |
| creates FINAL page | 4.2 M rows/call | < 20 k (projection + LIMIT 1 BY) | | |
| point lookups | 1.02 M calls, 8.5-157 k rows/call, 3.2 TB | < 3 k rows/call, < 0.3 TB | | |
| 1 s / 1 m / 1 h / 1 d chart | 18 k / 46 k / 667 k / 649 k rows | | | < 2 k / < 2 k / < 2 k / < 8 k; p95 < 30 ms |
| Code 164 / Code 27 per day | 5,051 (14 h) / 257 | 0 / 0 | | |
| SELECT bytes/day | 51-67 TB + 16 TB killed | < 20 TB | < 6 TB | < 5 TB |
| rows read / rows returned | 4,547-4,794x | < 800x | < 100x | < 50x |
| SELECT p50 / p95 / p99 | 7 / 129 / 948 ms | 5 / 80 / 500 | 4 / 40 / 300 | 4 / 30 / 200 |
| Code 159 per day | ~2,100-2,900 | < 500 | < 50 | < 10 |
| Azure GETs / bytes per day | 1.2-1.7 M / 2.1-2.3 TB | 0.5 M | < 50 k (copy traffic) | backups only |
| new parts / day (pulse) | 300 k steady, 700 k regressed | < 200 k | | ≈ 200 k at 5 s (< 150 k at 10 s) |
| merge write bytes / day | 150-426 GB | | | < 90 GB |
| MutatePart events / day | 30-180 k | | | 0 |
| active parts | 7,225 | < 5,000 | < 3,500 | < 3,000 |
| trades on disk | 283 GiB | 283 | ~185 GiB | ~185 + transfers ~40 |
| disk busy avg / p95 | 65 % / 87 % | < 45 % | < 25 % | < 20 % |
| insert p95 (trades) | 106 ms | ≤ 110 | ≤ 110 | ≤ 110 |
| duplicate folds (parity disagree, 24 h cohort) | fork pairs + restart double-folds | | 0 (Phase 2) | 0 |
| rows dropped by the writer / 7 d | 28 counted on prod (5.70 M was staging); uncounted paths unmeasured | | 0 (Phase 2) | 0 |
| phantom rows visible | 79-131/day, never removed | | ~0 (Phase 2) | 0 |
| rollup answers refused | 42 % | < 5 % | | 0 (gate retired) |
| Processed → Confirmed lag p50 / p95 | **UNKNOWN** | measured (Phase 0) | | |
| backups / restore drill | none | nightly + drill passed | | quarterly drill |

---

## P. What we deliberately do NOT build

| Not built | Why not (evidence) |
|---|---|
| `trades_hot` / `trades_cold` / `trades_cold_staging` + `Merge` view + nightly copy (PROP §2, §4, §6) | Blob benefit $3.2/month vs 3.1 % request errors, a thrashing cache and dust; `Merge` breaks `FINAL`/tombstone semantics and read-in-order (ft-1 T3) |
| 5 m / 15 m / 1 h insert-triggered MV rungs (PROP §4.5) | +3 parts per flush; fold cost ≤ 15-60 rows per bar at read once 1 m is month-partitioned; a 1 s repair would cascade through four rungs |
| `mint_price_summary` as an MV target (CURRENT, PROP) | 56x merge amplification, 1 part per flush, covers only 1 s history since 08-20; `max(high_price)` over `mint_daily` replaces it |
| hash-partitioned `holder_state` (PROP §4.7) | one block → 32 parts (ft-1 T4); ~560 k parts/day for one table |
| `FixedString` re-encoding inside the migration (PROP §3) | five services exchange base58; ZSTD under the mint sort already gives most of the gain; measured on the new table later, if still worth ~27 % on two columns |
| a `minmax` skipping index on `slot` (TGT-09-18) | cannot skip on mint-sorted parts (ft-1: slot-window reads 223 k → 7.3 M rows with it present) |
| bounding raw reads as a lever (AUD §F.3, TGT-09-18) | 70 % of mint-filtered bytes are already bounded and still cost 8.7 M rows/call; rollup coverage + the key are the levers |
| age-forced merges on `trades`/`transfers`/`candles_1m` closed partitions (REV §30.1) | a late row re-qualifies a whole closed partition (ft-1 T5, extrapolated to 55 GiB); the threshold-driven compaction job is the bounded alternative |
| after-the-fact fork judgment as the primary mechanism (PROP §5, §7) | the loop has never closed (3,763 open phantoms since 09-10; 13 k repair queue 99 % unattempted); AMT cannot subtract |
| the gate as the default read path (CURRENT, PROP §4.6) | 42 % of rollup answers refused; retired after a clean 14-day parity run |
| `async_insert`, `Buffer` tables, query cache, uncompressed cache | the app already batches; Buffer loses data on crash and does not reduce parts below the buffer flush rate; per-mint reads do not repeat within the cache window |
| Distributed tables, sharding, a second shard for Solana | every product read is single-mint; CPU p95 2.3 of 4 cores today and ~1.3 after Phase 3; only a second Solana-scale chain or ~5x justifies it |
| Keeper + replica now | backups first; the replica is triggered by the first successful restore drill, not by a product event and not before the data can be restored |
| a raw-event spool in ClickHouse | nobody has asked for replay-from-raw; if wanted, spool gRPC frames to Blob files, not into MergeTree |
| a second sort copy of `trades` (projection or table by trader) | doubles 283 GiB and every merge; `trader_pnl_daily.p_by_trader` serves the wallet shape from 10 GiB |
| ClickHouse 25.x upgrade as a prerequisite | the design uses only 24.8 features; the upgrade happens after milestone B makes it rolling |

---

## Q. Answers to the twelve questions

1. **What are we running today?** One ClickHouse 24.8 node (E4ps_v6, P20 512 GiB at 50 %, Blob cold tier 176 GiB) with `pulse.trades` sorted `(slot, signature, event_index)` in day partitions, five sequential MV targets per flush (1 s candles → chained 1 m and summary; `mint_daily`; `trader_pnl_daily`), a single writer at 5 s batches with a content-hash dedup token, no slot-status frames, no replica, no Keeper, no backups, one plaintext user on the `default` profile for every service (§B).
2. **How are we reading today?** 1.46 M SELECTs/day, 90 % of bytes from the indexer's own background jobs, 77 % of bytes as single-mint scans of the slot-sorted table, 1.02 M point lookups paying parts x 8,192, charts folding 14 resolutions from 1 s/1 m with 1 m at 650-700 k rows per call, 4,500-4,800 rows read per row returned, 2,900 kills/day (§B.3, §F).
3. **What is slow/expensive/broken?** §C: the key (52 TB/day, every kill), the Blob dust engine, uncompressed base58 columns, part churn without a contract, forks and drops entering/leaving the writer, mutations as queue and repair, point-lookup tables tuned for scans, day-partitioned 1 m candles, a gate that refuses 42 % of rollup answers, no backups, a table growing 240 M rows/month unbounded, a transfers writer at 30 % of its August rate.
4. **What should the physical schema be?** §G: `trades_v3` `ReplacingMergeTree(ingest_version, is_deleted)`, month partitions, `ORDER BY (mint, slot, sig_hash, event_index)`, `PRIMARY KEY (mint, slot)`, ZSTD/T64/Delta/Gorilla, 13-month TTL by part, one local tier; `trades_recent` slot-ordered 3 d; `transfers` alike; candles 1 s (day) / 1 m (month) / 1 h (job); `mint_daily` lifetime extended; `trader_pnl_daily` + `p_by_trader`; `holder_state` with tombstones and zero-balance TTL; state tables at 512/1,024 with forced merges; claim ledger; slot ledger.
5. **Why each ORDER BY and PARTITION BY?** §G.1 table: 98.8 % of trades bytes filter by mint → mint prefix; slot second for bounds and tape order; month partitions because on a mint-first key the read floor is parts touched (19 day-parts = 155,648 rows vs 1 month-part = 8,192, ft-1 T1; prod `transfers` opens 868-1,569 parts per mint); day on 1 s (30 d TTL, small); month on 1 m (366 partitions → 650 k rows per chart today); tuple() on state tables; `(slot, …)` on `trades_recent` because a slot window on a mint-sorted month reads 25.8 M rows.
6. **How should trades be ingested?** §E: Processed to Redis/WS unchanged; ClickHouse lane gated on Confirmed slot status with a 30 s fail-open; 5 s / 20 k batches; sequence-based durable tokens with the one-chunk-one-block invariant; MV dedup in the writer profile; spill queue, never drop; preStop drain; INSERT timeouts; one pooled client; `slot_ledger` for every slot.
7. **How should candles be generated?** §H: 1 s MV from confirmed trades → 1 m chained MV (month partitions) → 1 h scheduled rollup; every other resolution folded at read; open bucket in memory; `formula_version` on every rung; repair by partition swap finest first; no deletes, no Blob.
8. **How should historical data be stored?** §I: one local Premium SSD tier (P30 now, 2 TiB by month 9-12), 13 months online by month partition, Parquet export to Blob before the TTL drop, Blob otherwise for backups only; compaction of closed months by a threshold job.
9. **How should repairs work?** §J: raw rows self-correct by version; derived tables are rebuilt per partition into `pulse_repair.*` and swapped with `REPLACE PARTITION`, finest rung first, logged in `ops.ch_repair_log`; forks are prevented at ingest and the residual is tombstoned; drift is detected by an hourly parity job, never auto-mutated; the gate is retired after a clean 14-day shadow run.
10. **How should we migrate safely?** §N: backups and a restore drill first; flags and small-table swaps; the ingestion contract with `trades_recent` in place before the key change; one 6-8 h online copy with per-month parity, a 24 h canary of shadow reads, a ≤ 2 min writer pause and an `EXCHANGE`/`RENAME` rollback; derived tables built beside the old ones and switched by flags; Blob retired last; nothing dropped before 7 clean days.
11. **What should we deliberately not build?** §P.
12. **What should we measure after rollout?** §O and §L: per-shape rows/call and p95 via `log_comment`, kills/day, bytes/day, parts/day and merge writes, mutations (0), Blob GETs from serving (0), duplicate folds (0), rows dropped (0), phantom rows (0), rollup answers refused (0), Processed → Confirmed lag, disk busy, backup age, parity disagreements.

---

## Final Architectural Decisions

```
TRADE STORAGE
  CURRENT   pulse.trades RMT(block_time), day partitions, ORDER BY (slot, signature, event_index), 60 d TTL to Blob, idx_mint/idx_trader blooms, no codecs; 1.76 B rows / 283 GiB
  DECISION  pulse.trades_v3 RMT(ingest_version, is_deleted), MONTH partitions, ORDER BY (mint, slot, sig_hash, event_index), PK (mint, slot), ZSTD/T64/Delta/Gorilla, 13-month TTL by part, single local tier, no skipping indexes; trades_recent (slot-ordered, 3 d) beside it
  WHY       98.8 % of trades bytes filter by mint; on a mint-first key cost = parts touched, so month partitions and compacted closed months; signature is never a filter; versions order re-decodes; tombstones honour forks without mutations
  EVIDENCE  REV Part 3 (re-verified 10-01), AUD/REV EXPLAIN on prod, ft-1 A/B (0092 runbook) 14-250x, ft-1 T1 19x day→month, prod transfers 868-1,569 parts per mint
  MIGRATION Phase 3: P30, month-by-month copy with parity, hot days, 24 h shadow-read canary, ≤ 2 min pause, EXCHANGE/RENAME, 7-day retention of the old table

HOT / COLD
  CURRENT   hot_cold policy: TTL move to Blob after 60 d, prefer_not_to_merge, 45 GiB cache on the data disk; 3,300 frozen Blob parts
  DECISION  no object storage in the serving path; Blob = backups + Parquet archive; hot_cold and the cache retired (Phase 5); P30 now, 2 TiB by month 9-12
  WHY       Blob's benefit is $3.2/month; its cost is a 3.1 % error rate, a useless cache, a dust engine, and 77-84 % of its egress inside killed queries; PROP's Merge view breaks FINAL/read-in-order
  EVIDENCE  infra.md §5/§8, storage-and-data.md §3, ft-1 T3, Retail Prices
  MIGRATION Phase 3 drains trades from Blob; Phase 5 transfers + policy removal + archive job

CANDLES
  CURRENT   candles_1s (MV, day, 30 d) → candles_1m (chained MV, DAY partitions, 365 d) and mint_price_summary (chained); 14 resolutions folded at read; repairs by lightweight DELETE + Blob re-seed; formula patchwork
  DECISION  keep 1 s → 1 m chain; candles_1m month partitions; candles_1h as a 5-min scheduled RMT rollup; formula_version on every rung; partition-swap repair; no 5 m/15 m rungs; mint_price_summary retired
  WHY       fold arithmetic is exact; 1 m/1 h/1 d charts read 650-700 k rows only because of 366 day partitions; 1 h is the third most requested resolution; each MV rung is a part per flush
  EVIDENCE  correctness.md §1-2 (9,724/9,724), query-forensics §8.2, resolution counts re-measured 10-01, part_log
  MIGRATION Phase 4: candles_1m_v2 seeded locally, MV re-pointed, 1 h job, read flags per rung

ROLLUPS
  CURRENT   mint_daily (cutover 08-07, fee tier closed), trader_pnl_daily (90 d, no trader path), mint_price_summary (1 s-derived), gate refusing 42 % of answers
  DECISION  mint_daily lifetime (no TTL) with exec-fee, priced counts, high_price, last_price, uniq_traders and the candle ordinal; trader_pnl_daily 13 mo + p_by_trader; summary retired; gate retired after a clean 14-day parity run; parity job permanent
  WHY       folds match raw exactly; the rollup answers 75,000x cheaper than the raw probe; the gate exists to distrust a fold that is right by construction once inserts are idempotent and confirmed
  EVIDENCE  correctness.md §3-5, query-forensics #5/#14, infra.md §4 (rollup_answer_total)
  MIGRATION Phase 1 (MV extension + fee-tier re-cut via pulse_repair), Phase 4 (projection, retirement)

INGESTION
  CURRENT   Processed stream, no slots filter; 5 s / 5,000-row live batches; content-hash token on trades/transfers only; 100 k channel that saturates (438,684 events/5 d on prod; 28 counted drops/7 d); no preStop; no INSERT timeout
  DECISION  slots filter + Confirmed gate on the ClickHouse lane (30 s fail-open); sequence-based durable tokens on every inserter with the one-chunk-one-block invariant; MV dedup in the writer profile; 5 s / 20 k live, 30 s state tables, 60 s ledgers; spill queue; preStop drain; timeouts; pooled client; slot_ledger
  WHY       forks and replays must not reach an AMT that cannot subtract; the drop path must become a metric; the cadence must be a contract
  EVIDENCE  code-trace.md A2/C, infra.md §4, ft-1 T2, the 09-26..29 cadence regression, F-041/F-153/F-156 and F-159..F-166 (§C3)
  MIGRATION Phase 2, behind per-feature kill switches; the gate enabled only after Phase 0 measures its lag

CORRECTNESS / REPAIR
  CURRENT   lightweight DELETE on candles, ALTER UPDATE claim lock, DROP PARTITION + Blob re-seed, per-cell rollup repair, J7 sampling 0.14 % of slots, ledgers that never close
  DECISION  no mutations on serving tables; REPLACE PARTITION from pulse_repair.* finest rung first; claim ledger; slot_ledger judging every slot; tombstones for residual forks; hourly parity job + alert; ops.ch_repair_log / ops.ch_parity_log
  WHY       mutations rewrite parts and never close the loop; partition swap is atomic and auditable
  EVIDENCE  part_log MutatePart 142 k visits/day, correctness.md §7/§12, ft-1 T5 (REPLACE does not fire MVs)
  MIGRATION Phase 4

STATE TABLES / HOLDER STATE
  CURRENT   granularity 8,192, 5-14 parts, no TTL; holder_state 162 M rows, 22 % duplicates, 36 % zero-balance, no partition, no TTL
  DECISION  granularity 512/1,024, min_age_to_force_merge 300 s (≤ 3 parts), ZSTD(3) on text, creates.p_by_slot, indexer lookups from its cache; holder_state RMT(ver, is_deleted), tuple(), zero-balance TTL 7 d, weekly OPTIMIZE FINAL, no hash partitioning
  WHY       1.02 M point reads/day pay parts x 8,192; hash partitioning fans one block into 32 parts
  EVIDENCE  query-forensics #13/#16/#18, ft-1 T4
  MIGRATION Phase 1 (small tables, minutes each), Phase 4 (holder_state)

QUERY ARCHITECTURE
  CURRENT   one user on default (600 s, 56 concurrent), lanes emulated per query, no log_comment, st-api sends no limits, cancel-on-close 0
  DECISION  st_writer / st_interactive / st_background / ops_mcp_ro / st_ai_ro bound to profiles with <min> constraints; log_comment shape ids on every statement; cancel-on-close 1; interactive reads never touch raw trades without a mint bound; background owns partition scans
  WHY       100 % of reads are anonymous; the =0 bypass exists; timeouts are unattributable
  EVIDENCE  query-forensics §1.4, storage-and-data.md §1.6
  MIGRATION Phase 0 (log_comment), Phase 1 (users)

HA / BACKUPS
  CURRENT   no backups (RPO 65 d hot, infinite cold); pod immovable; no replica; no Keeper
  DECISION  backups first (sidecar, Blob soft-delete + versioning, restore drill, weekly snapshot); Keeper + replica when the drill passes and Phase 3 is done; async replication; interactive reads on the replica
  WHY       nothing can be restored today; the replica is an availability purchase ($331/month) that also unblocks node upgrades
  EVIDENCE  infra.md §6, cordon history, PDB
  MIGRATION Phase 0, Phase 6

COST / CAPACITY
  CURRENT   ≈ $380/month; disk 65-87 % busy; 4.2-5.6 GB/day growth; eviction line in ~45 days
  DECISION  ≈ $410/month now (P30), ≈ $470-550 at 2 TiB, ≈ $740-800 with the replica; single node to ~3x; first bottleneck = disk size at month 9-12 (a retention decision)
  WHY       reads fall ~90 % after Phase 3 so the disk stops being the saturated resource; CPU stays under 2 cores p95
  EVIDENCE  Cost Management 30 d, Retail Prices, REV §38-39, AUD §Q-R
  MIGRATION P30 before Phase 3; 2 TiB decision at 60 % disk

UNCERTAIN (experiment defined)
  Processed → Confirmed lag on this stream → Phase 0 log-only slots filter, st_indexer_slot_status_lag_seconds; gate enabled only if p95 < ~5 s
  open-month part count and merge cost under 17 k flushes/day → Phase 0 lab run on a 24.8 image with a live-cadence writer
  token dedup with non-identical re-chunking on 24.8 → Phase 0 lab proof; the one-chunk-one-block invariant is the design answer regardless
  product raw-retention requirement → decision owner: product; default 13 months; 6 months keeps the P30 for ~2 years
  peak trades/s → aggregate slot_expected per slot (Phase 0)
  source of the ~257/day CANNOT_PARSE_INPUT inserts, the $53/month egress pod, the merges-pool 64 override, the wt database → Phase 0/1 items
```
