A1 workload map - coverage / completeness lookups. Evidence index.
Run 2026-10-05 08:46-09:10 UTC. Read-only. Window for all 24 h numbers: 2026-10-04 08:00 -> 2026-10-05 08:00 UTC (system.query_log).
Deployed st-indexerd image tag (= sha): af9b3b44b05186db2997391a9e24e7b6ce1b4baf (kubectl get deploy st-indexerd).
All file:line below are at that sha in /home/anand/TrenchersAI/solana-terminal (git show <sha>:<path>). Frontend refs: trenchers_fe origin/main 14b65713 (local ref, not fetched).

FILES
01 window + query_log columns (partitions column exists)       02 families by normalized hash (THE split)
03 indexer env (non-secret)                                    04 pool_coverage samples
05 pool_coverage per (mint,pool)                               06 pool_coverage distribution
07 failures by exception code                                  08 pool_coverage gap between repeat calls
09 pool_coverage hourly                                        10 prom quote-asset backfill outcomes 24h
11 pulse.coverage rows of the most-probed pool mints           12 prom backfill state / raw-read labels / client failures
13 prom restarts + walk_requested hourly                       14 prom pool-walk outcomes 7d
15 indexer log: legacy scheduler, max_inflight=1               16 terminal_completeness per mint
17 terminal_completeness gap between calls                     18 pulse.coverage rows written 24h
19 pulse.coverage part_log 24h                                 20 terminal_completeness top mints
21 terminal_completeness burstiness                            22 prom status frames + terminal HTTP routes
23 prom rooms / viewers                                        24 cost table per hash
25 cost table per shape                                        26 mint_daily_counters by hash
27 ask rate per mint, other arms                               28 unfloored probe top mints
29 coverage versions per mint                                  30 new mints vs coverage rows
31 prom rollup answers (coverage read)                         32 one pool answer vs proven birth
33 daily trend 09-29..10-05

CODE REFERENCES (@af9b3b44)
shape ids: crates/st-common/src/ch_shapes.rs:219 (COVERAGE_LOOKUP), :227 (MINT_DAILY_COUNTERS), :407 (TERMINAL_COMPLETENESS)
coverage_lookup call sites (8): crates/st-indexer/src/trade_backfill.rs:2211 (zero-confirm floored), :2258 (raw coverage probe), :2426 (oldest_covered), :2497 (newest_covered_signature),
   :5892 (pool_coverage_and_venue), :7734 (prior_coverage);  cohort_backfill.rs:1703 (earliest_trade_slot), :1997 (earliest_held_slot)
terminal_completeness: terminal/completeness.rs:110-117 build_coverage_sql, :124-150 fetch_coverage (new Client per call :128-133)
mint_daily coverage arm: mint_daily.rs:2839 coverage_with_deadline -> fetch_one :2781 (gate :2795, per-mint trust :2805)
trade_backfill.rs:
  :162 VISIBLE_PER_COL=120  :187 COVERAGE_POLL_MAX_PER_SWEEP=128  :198 POINT_PROBE_MAX_SECS=5  :238 PROBE_RETRY_SECS=300  :283 SETTLED_TTL_SECS=86400  :304 CREATE_SLACK_SLOTS=150
  :457 DETERMINISTIC_SCHEDULER_WRITER_RESERVATION_READY=false (fuse; the legacy sweep is the live scheduler; log line in file 15)
  :612 deep_history_missing  :646 forward_history_missing  :1256 coverage_reached_birth
  :2033 coverage_gated  :2097 coverage_durable (never floored; result becomes pulse.coverage.have_from)  :2119 coverage_for_scheduling
  :2141-2283 coverage_query: rollup first (:2161), zero-confirm floored (:2199-2230), raw (:2253-2270)
  :2333 coverage_probe_sql_floored
  :5838-5849 pool_coverage_sql_bounded (pulse.trades WHERE mint=? AND pool=? + lifecycle bound)  :5874 pool_coverage_and_venue  :5917 pool_probe  :5968 pool_probe_for
  :6168 ensure_pool_settled_birth  :6812 pool_walk_step
  :7709 PriorCoverage  :7721 prior_coverage_sql  :7730 prior_coverage  :7768 monotonic_reached_birth  :7797 enqueue_coverage  :7908 maybe_send_coverage (change-gated on last_cov_sent)
  :9822 pool_history_missing (min_slot must EQUAL proven birth)  :9831 proven_birth  :9964 history_decision_traced
  :10092 settled_is_current (in-RAM DashMap, 24 h TTL)
  legacy sweep loop :11900-12230: visible set :11934-11940, fresh request clears settled :11985-12003, probe :12047-12069, pool probe :12074-12078,
     PoolWalk skipped when progress.len() >= max_inflight :12088-12090 (BEFORE the walk_pool_address count :12091), CoverageOnly settle :12110-12143
quote_asset_backfill.rs:1-41 (module doc), :83 mode() (default primary_pool), :188 pool_walk_target
registry/mod.rs:20497 adopt_quote_asset (requests the walk only when the card is NOT already in the registry :20533), :3536-3547 history_complete doc,
   :5101-5102 from_create sets seen_create=true, history_complete=true, :27507 set_history_complete (one-way)
terminal/resync.rs:101-116 ResyncConfig default (status_cadence 5 s, status_budget 32), :284 StatusFacts (in-RAM memo per room), :527 publish_status_if_changed,
   :766-831 start_status_push (reads coverage for every live room whose remembered verdict is not complete; :808-812 complete = never re-read), :836 status_frame
terminal/rooms.rs:2930 mints() (all live rooms, viewer or not), :1330-1351 room cap;  terminal/prewarm.rs:25 DEFAULT_MAX_ROOMS=2000
terminal/adoption.rs:61-85 classify_adoption (card history_complete wins);  http_server.rs:4763 build_status, :4772-4800 status_response (uses card.history_complete)
bin/st-indexerd.rs:24093 start_status_push (after the standby wait at ~:22880)
writer.rs:1585-1600 CoverageRecord
frontend (origin/main 14b65713): src/lib/tradingview/terminal-candle-coverage.ts:140 watchTerminalCandleCoverage (the only consumer; opened terminal only),
   src/components/terminal/tradingview-chart.tsx:593-630 (badge state complete / preparing / stalled from adoption), src/lib/tradingview/pulse-candles.ts:157 terminalHistoryIsComplete, :2871 fetchTerminalStatus
