Decision for workload-map §6 question 13 (Anand's list: Q8): dev ratio ("this dev migrated X of Y tokens").
Run 2026-10-06, read-only. Prod image af9b3b44b. Step 1 evidence: ../../2026-10-05-step1b/cohorts/dev-*.

1. ClickHouse cost, trailing 24 h (ops.ch_query_shapes_hourly, shape ILIKE dev/creator):
   dev_ratio      background  24,245 calls  1,465 GB  0.70 M rows/call
   dev_tokens     interactive    796 calls     76 GB  1.44 M rows/call   (Dev Tokens panel, KEEP in Step 1)
   creator_repair background  12,494 calls     74 GB
   dev_lifetime   background     468 calls    1.4 GB
   Step 1 (10-04/05): fast lane 24,980 calls 1,179 GB; 300 s sweep 576 calls 285 GB (reads nearly all of pulse.creates twice per sweep);
   non-birth list 23 calls 35 GB; the answer changed 63,268 times that day, asked 139,579 creator-times; 1,077 never-resolvable creators = half the asks; 37 lost queries.

2. Prometheus (prod, now and 7 d max):
   st_indexer_dev_ratio_cards by scope: lifetime 0 (7 d max 0), window 354 (max 406), unknown 4 (max 98).
   st_indexer_dev_lifetime_fills_total 7 d: filled 0, truncated 38,694, reused 10,136, rpc_error 88, breaker_tripped 17. 24 h: filled 0, truncated 3,287.
   st_indexer_dev_ratio_fast_painted_total 24 h: 59,567.

3. Indexer log 2026-10-05T17:09:56Z: "dev-lifetime: fill failed ... pump_fun: rpc error -32600 Too many accounts requested (10000001 pubkeys),
   Please use getProgramAccountsV2 with pagination". Helius refuses the classic pump.fun getProgramAccounts that dev_lifetime.rs relies on
   (its own doc marks this read "UNVERIFIED on Helius"). Same sweep log: lifetime_rows=43 cards_lifetime=0.
   DEV_LIFETIME_* not set on prod (defaults: enabled, 1,500 credits/h). Whether refused calls are billed: UNKNOWN.

4. pulse.creator_launch_history FINAL: 54,919 rows / creators, complete=1: 0, last filled_at 2026-10-05 08:23:59.

5. Consumers: Trenches row badge + tooltip (scope-aware: "window" / "lifetime" / unknown), token detail page, two Trenches filters
   (dev migrations, dev pairs created), Dev Tokens tab label. No bot reads it: no reference to creator_stats / creator_mints_* in
   st-sniper, st-botd, st-engine, st-ai, st-api at af9b3b44b; only the signal frame and lab feature store carry it.
   FE (trenchers_fe 549af3a4f) src/lib/dev-ratio.ts: unknown prints "0/1" on the Trenches card (owner's call 2026-10-01), tooltip says unknown.

6. Accuracy sample (dev_lifetime.rs module doc, 80 on-screen creators vs chain, 2026-09-23): right 35; too few (pre-window launches) 8;
   too many (on-chain creator changed after launch) 7; nothing shown 30 (create row keyed to the launching wallet, e.g. a launch service,
   while the card names the curve's current creator). Identity mismatch = 37 of 80; pre-window history = 8 of 80.
   Window start: pulse.creates 2026-06-12 (pump.fun), most venues 2026-07-02, trench 2026-08-13.

7. Costing a one-time lifetime baseline (Anand's question, 2026-10-06):
   Helius docs (fetched 2026-10-06): getProgramAccountsV2 = 1 credit per call, limit 1..10,000 accounts per page, cursor paginationKey,
   pages may be short when filtered ("always continue until paginationKey is null"), changedSinceSlot supported. Classic getProgramAccounts = 10 credits.
   Prod error proves the pump.fun program has > 10,000,000 accounts.
   pulse.creates (full scan of 3 columns, prod): pump.fun rows 3,718,376 since 2026-06-12 (rows from the synthetic 2025-09-01 StonkFun stamp aside),
   772,459 distinct pump.fun creators in the window, 49,667 pump.fun creates/day over the last 7 days.
   Known limit (dev_lifetime.rs doc): a pump.fun curve in the legacy layout (created before the program recorded a creator and never
   migrated to the newer layout) names no creator, so a scan cannot attribute it. Share: UNKNOWN (countable in the scan by account size).
