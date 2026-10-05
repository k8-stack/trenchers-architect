# Code references (solana-terminal @ af9b3b44b05186db2997391a9e24e7b6ce1b4baf, deployed 2026-10-05 08:21 UTC)
NOTE: the 24 h measurement window (2026-10-04 08:00 -> 10-05 08:00 UTC) ran on the PREVIOUS image c26c8d420 (deployed 10-04 07:43).
`git diff --stat c26c8d420 af9b3b44b`: NO change in ch_bounds.rs / mint_daily.rs / rollup_repair.rs; gap_heal.rs changed (Q-F1 fixed
15 s rebuild deadline replaces the 3-15 s ladder; #3048 handover), trade_backfill.rs +215, persistence/clickhouse.rs +538.

crates/st-indexer/src/trade_backfill.rs
- 4170-4206  rebuild_counters_sql_bounded (the SQL; floor = RawBound, ceiling = RawCeiling)
- 4354-4375  raw_rebuild_counters -> shape COUNTERS_REBUILD, Lane::Background (the ONLY issuer of the shape)
- 4428-4447  bound_shadow_sql; 4455-4545 maybe_shadow_bound -> shape COUNTERS_BOUND_SHADOW
- 4589-4626  rebuild_counters (outcome metric st_indexer_history_rebuild_total{lane="trade_backfill"})
- 4628-4795  rebuild_counters_inner: door 1 mint_daily::counters, door 2 counters_without_fees, then
             post_write = verify_post_write_enabled() && written_recently(mint) (4733-4734);
             trigger = PostWrite | Sampled | None (4735-4740);
             Answered + trigger -> raw read WITH ceiling (4747-4750); Unavailable -> raw read WITHOUT ceiling (4763-4766)
- 4317-4343  choose_rebuilt: agree -> rollup tuple; disagree -> RAW tuple; verification failed -> apply nothing
- 4846-4858  registry.set_cumulative_counters(tx+1, buys, sells, vol, fees) (the consumer)
- 5088-5105  rebuild_counters_for_with_deadline (gap healer door)
- callers: 10630 (coverage lane NeedsRebuild, deadline None=60 s, COVERAGE_REBUILD_MAX_PER_SWEEP=1 line 191),
           11024 (rebuild_after_durable_coverage, main walk settle), 11748 (history-heal finish)
- 1194-1207  should_attempt_rebuild / cooldown 300 s doubling to 6 h (228, 232) -- coverage lane only
- 7636-7659  send_writer_batch stamps note_mint_written at ACCEPT (before the dedup door)
crates/st-indexer/src/gap_heal.rs
- 139 REBUILD_BUDGET_PER_SWEEP=10; 171 REBUILD_FIXED_DEADLINE=15 s; 184 wall 20 s; 270 TOUCHED_CAP=4096; 385 cadence 30 s
- 3605-3625 note_touched: stamps note_mint_written(now) for EVERY touched AND every REQUEUED mint
- 6436-6535 sweep rebuild section; 6522-6534 requeue ("each requeued mint is re-stamped written now, so a mint the breaker or budget keeps skipping is verified forever")
crates/st-indexer/src/ch_bounds.rs
- 128-130 flag table; 538-549 verify_post_write_enabled (CH_SHADOW_VERIFY_POST_WRITE default on)
- 1119 RECENT_WRITE_SECS=3600; 1125 WRITTEN_LEDGER_CAP=16384; 1160-1183 note_mint_written; 1224-1228 written_recently
- 1233-1241 verification_trigger; 1284-1293 compare_tuples (integer-exact)
crates/st-indexer/src/mint_daily.rs
- 521 FEE_MODEL_MIN_CUTOVER=20260814 (prod baked cutover 2026-08-07 -> fee tier closed by construction)
- 2329-2362 RollupUnavailable / ZeroBlock (every refusal reason); 2385-2418 metric labels; 2425-2431 permits_raw_read_with
- 2454-2463 CH_ZERO_AUTHORITATIVE default off; 2782-2832 fetch_one (Disabled / GateClosed by verdict / GateClosed by per-mint distrust / QueryError)
- 3105-3130 counters (Tier::CountersAndFees); 3179-3210 counters_without_fees (Tier::History)
crates/st-indexer/src/persistence/clickhouse.rs
- 4449, 4550 old-partition lane stamps at commit; 17494-17507 live lane stamps history-writer mints at commit
crates/st-indexer/src/registry/mod.rs
- 15768-15835 set_cumulative_counters: RAISE-ONLY (`if tx <= existing.tx_count { return false }`), then fanout PulseEvent::Trade / Migrated
crates/st-indexer/src/rollup_repair.rs
- 1-60 module doc; 2386 note_post_write (per (mint, day) verification of walk-written days; a second, narrower mechanism)

# Disclosure
One spot-check SELECT (31-disagree-spotcheck.txt, first statement: `mint IN (4 mints)` on pulse.trades with no slot bound)
read ~509 M rows / ~60 GiB and ran ~135 s on prod at default priority. Read-only, completed, not repeated.
