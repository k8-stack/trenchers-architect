# Counters research (R1), 2026-10-06 — evidence index
Code: solana-terminal @ af9b3b44b (deployed st-indexerd image, checked 08:56 UTC). Prod CH 24.8.14.39, --readonly 1. Prometheus via 19132 (stopped).
Every query and its raw output is in the numbered files. Helpers: chq.sh, pq.sh.

| File | Content |
|---|---|
| 10-version-ddl.txt | version(), pulse.trades engine_full + indexes (bloom idx_mint GRANULARITY 4) |
| 11-commitment-lag-public-rpc.txt | getSlot processed/confirmed/finalized, 15 samples (public RPC) |
| 20-prom-forks-doors.txt | phantom audit, recount, fork reinclusions, dedup doors, unjudged, inserts, late frames |
| 21-prom-evictions.txt | evictions per day / hourly, card_count trend, cap 600k |
| 22-prom-post-write.txt | mint_day_vs_raw = 0 in 7 d; walk skip reason; helius calls by lane (no walk lane) |
| 23-prom-rates-lag.txt | fills/s mean and 1-min peak; ingest lag histogram |
| 30-ch-day-identity.txt | mint_daily_confirmed; rollup sum = physical rows per day |
| 31-ch-fork-twins-hour.txt | one bounded hour (523k rows est.): rows vs distinct ids vs keys |
| 40-ch-cell-check-estimates.txt | EXPLAIN ESTIMATE of (mint, day) cell check on trades + lifetime mint_daily reads; shapes bytes/row |
| 41-ch-day-partition-columns.txt | column sizes of one trades day partition; mint_daily column sizes |
| 42-ch-partitions-touched.txt | part_log: partitions inserted into on 10-05 |
| 50-ch-trade-key-breaks.txt | fork_reinclusion pairs per day, kept-later/earlier, slot gap quantiles |
| 51-fork-pair-canonical-sample.txt | 40 random pairs (10-05): which copy is in the finalized chain (public RPC getBlocks) |

## Code and external references
- SDK internal slot sub: ~/.cargo/registry/src/*/helius-laserstream-0.4.1/src/client.rs:102-113 (filter_by_commitment: Some(true), i.e. only request commitment), :195-216 (internal slot updates swallowed), :133-140 (Processed reconnect rewinds 31 slots).
- Proto: laserstream-core-proto-9.3.0/proto/geyser.proto:64-72 SlotStatus {PROCESSED, CONFIRMED, FINALIZED, FIRST_SHRED_RECEIVED, COMPLETED, CREATED_BANK, DEAD}; :138-141 SubscribeRequestFilterSlots {filter_by_commitment, interslot_updates}; :223-228 SubscribeUpdateSlot {slot, parent, status, dead_error}. Same in yellowstone-grpc-proto-12.4.0 :28-36, :105-108, :197-202.
- Cargo.lock @af9b3b44b: helius-laserstream 0.4.1, yellowstone-grpc-client 13.1.0, yellowstone-grpc-proto 12.4.0.
- PR #3037 (merged to dev 2026-10-05 07:58Z, in af9b3b44b): the ~400 ms BlockMeta hold was REMOVED before merge ("Nothing waits"); it adds a per-slot Clock store (trade_block_time.rs), no row hold.
- Writer live flush: persistence/clickhouse.rs:19256-19272 (push + should_flush by rows/age); commit site :17452-17520 (self.rows = post-door rows; rollup fence keyed by rollup_cell :17446-17449; history_writer_mints stamp :17505); rollup_cell definition :2965; history_writer_mints :2444-2448 (requires flushed_max_slot > 0, so the first batch after boot is never stamped).
- note_post_write feed: trade_backfill.rs:1223-1242 (written_days only from per-mint walk confirmations :8118-8142), called at :11038 and :11752; walks held by hot-horizon guard :9836-9870.
- Helius billing: https://www.helius.dev/docs/billing/plans ("2 credits per 0.1 MB (uncompressed)").
- LaserStream slots filter: https://www.helius.dev/docs/laserstream/grpc ; https://www.helius.dev/docs/grpc/slot-and-block-monitoring (filterByCommitment:false = all levels).
- Yellowstone confirmed buffering: https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions ("buffer the incoming updates ... release them once ... confirmed or finalized"); dead slots definition same page.
- Yellowstone CHANGELOG (missing Confirmed/Finalized message fixes, parent field): https://github.com/rpcpool/yellowstone-grpc/blob/master/CHANGELOG.md
- CollapsingMergeTree: https://clickhouse.com/docs/en/engines/table-engines/mergetree-family/collapsingmergetree
- Insert dedup and MVs: https://clickhouse.com/docs/guides/developer/deduplicating-inserts-on-retries
