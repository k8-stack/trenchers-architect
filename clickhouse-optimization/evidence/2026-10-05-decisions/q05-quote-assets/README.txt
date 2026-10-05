Decision 5 (quote-asset cards: deep pool history vs live-only). Evidence, 2026-10-05 ~13:45-14:05 UTC. Read-only.
Prod image af9b3b44b. Code refs at that sha in solana-terminal.

1. Quote-asset mint set = distinct mints of the pool probe (normalized_query_hash 609493496697812899) over 7 days: 543 mints (qa_mints.txt).

2. Pool probe per day (query_log, QueryFinish + ExceptionWhileProcessing):
   date        calls  failed  TB
   2026-09-30   498     60   0.81
   2026-10-01  1343    241   2.78
   2026-10-02  1516    256   3.54
   2026-10-03  1489    344   3.80
   2026-10-04  2128    498   6.06
   2026-10-05  1679    453   4.48   (partial day, to ~14:00 UTC)
   Total since ship: 21.5 TB, 1,852 failed (killed at 5 s).

3. All reads touching the 543 mints, 7 days, QueryFinish only, by lane and shape (first base58 literal in the query; approximate):
   background coverage_lookup 8,727 GB; unlaned pre-P2 (same background statements: pool probe 3,690 GB, counters 1,557 GB, exec fee 1,170 GB, ...) 7,559 GB;
   counters_rebuild 2,275 GB; exec_fee 1,138 GB; ath_seed 246 GB; cohort_backfill 176 GB; mint_daily_counters 172 GB; candle_repair 297 GB; cohort_birth 30 GB; creates_lookup 42 GB (20,804 calls); graduations_lookup 24 GB (14,857 calls)
   interactive (users + rooms + canary): terminal_pools 44 GB (134), top_traders 22 GB (6), terminal_completeness 21 GB (8,113), search_mint_in 13 GB (452 calls, 77 mints), tape_page 12 GB (11 calls, 4 mints), chart_1m 4.4 GB (253 calls, 45 mints), chart_1s 3.1 GB (1,769 calls, 43 mints)
   => ~21 TB/7 d background vs ~0.13 TB/7 d interactive. User history loads (chart_1m) ~36/day across all quote assets.

4. Stored history already held (pulse.mint_daily, 543 mints; EXPLAIN ESTIMATE 6.87 M rows, 874 granules):
   first stored day p10 / p50 / p90 = 2026-06-21 / 2026-09-06 / 2026-09-30; earliest 2025-02-21
   days with trades p50 / p90 = 10 / 41; 3,334,259 trades stored; median 1,017 per mint.

5. Backfill outcomes (Prometheus st_indexer_quote_asset_backfill_total, from ../../2026-10-05-A1/coverage/10 and 14):
   24 h: walk_requested 905, fill_written 15,113, fill_refused_side_pool 73,086, walk_held_no_decoder 93, walk_held_no_primary 10,
         walk_pool_address 0, walk_pool_birth_reached 0.
   7 d:  walk_requested 2,002, fill_written 67,599, walk_pool_address 0, walk_pool_birth_reached 0.
   fill_written comes from the gap heal and chain catch-up (they call quote_asset_backfill::walked_fill:
   gap_heal.rs:2682, :5906; chain_catchup.rs:2771, :2864, :3036, :3069; history_venues.rs:1337), not from a deep walk.

6. Code (af9b3b44b):
   quote_asset_backfill.rs:1-41 module doc; :83 mode() default primary_pool; QUOTE_ASSET_BACKFILL_MODE not set on prod st-indexerd.
   :353 walked_fill_verdict: Skip mode -> RefuseSkip for EVERY walker, including gap heal and catch-up. So today's `skip`
        switch would also stop repairing live-era holes: not acceptable as is.
   :188 pool_walk_target -> None in skip mode; trade_backfill.rs:5968 pool_probe_for runs no read when None.
   :248 DEFAULT_POOL_WALK_CREDITS_PER_DAY = 30,000 per card (SPYx primary ~100k-200k credits).
   trade_backfill.rs:12088 PoolWalk skipped while progress.len() >= max_inflight (=1, legacy scheduler): why no walk ever started.
   registry/mod.rs:20497 adopt_quote_asset: seen_create=false, migration_witnessed=false, phase=Migrated, migration_anchored=false;
        requests the walk only when the card is not in the registry (re-adoption after eviction asks again).
   Bots: launch entry needs seen_create, migration entry needs migration_witnessed (R3-R4 §2.2): no bot can enter a quote-asset card.
