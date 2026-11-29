# ADR-033: ClickHouse workload lanes and a CPU budget, worked before the indexer fixes

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; new (adds a sequencing decision to doc 15's recommendation)  
**Relates to:** ADR-018, ADR-027, ADR-023; doc 16 PA-16-02, section 12; doc 07 Part A; doc 04 PA-04-07  
**Rev-2 position:** New. Rev 2's ADR-005 chose topology (1 shard x 2 replicas + Keeper) and 'no point lookups at scale' and the lane profiles; it did not budget CPU per workload. Doc 16 found the first traffic-driven limit is ClickHouse CPU.

## Context
- ClickHouse pod CPU over 72 h at 5-minute resolution: p50 0.939, p99 3.098, max 3.767 of 4 cores; modelled saturation at 1.29-1.43x the Solana mean; at the max 5-minute it is at 94% (PA-16-02).
- One `trenchers` user (profile `default`, 56 slots) carries writers, interactive reads, background reads and AI reads; lane profiles `st_interactive`/`st_background` exist but are not bound to users; 66 refusals at 12:00Z and 701 on 10-27 01:00Z (PA-07-04).
- 65% of read bytes (10.5 of 16.1 TiB/24 h; W1 mean 24.8 TB/day all users) come from the indexer's own background lane: `candle_backfill` about 4.2 TiB/day-eq, `cohort_rederive`, `ath_candle_floor` (17.4 TB/7 d), `api_kol_day_chunk` (1.56 TB/7 d); `tape_page` interactive 6.5 TiB/day-eq at about 2 GB/query (PA-04-07, PA-07-16, PA-10-09).
- 35.2% of per-mint rollup answers fall back to raw `pulse.trades` scans (threshold 30%) (PA-07-09).
- Write side: `trades` insert fans out 5.9x over 14 MVs (p50 644 ms); background writes 8.3x new data (merge 1,030 + mutate 498 vs new 184 GB per 24 h); candle repair mutations 460-498 GB/day; 22.8 k parts/h of which 9.5 k from five small tables; `trades_marks` 15.3 rows per trade (PA-07-13/-14, PA-04-04, PA-05-08).
- R2 (3x peak hour) needs 9.71 p99 cores (2.43-2.82x the limit): about three ClickHouse nodes of work today's way (doc 16 section 4.2).
- The CPU split (35% write / 65% read, half of reads scale) is an assumption; X5 measures it (doc 16 assumption 1).

## Decision
1. Before indexer fixes 2a/2b ship, ClickHouse CPU headroom is a Phase 1 entry condition: target p99 <= 2.4 of 4 cores and no 5-minute max above 3.0 for 7 days.
2. Run X5 first: `system.query_log` ProfileEvents `OSCPUVirtualTimeMicroseconds` by user and query shape over 24 h, plus hourly `asynchronous_metrics`. The ordering below is by evidence and X5 may reorder it.
3. Bind lane profiles to users: separate users for writers, interactive reads, background lanes and AI reads, each with its own slots, memory and `max_execution_time`; refusals of background lanes before interactive.
4. Give each background lane an explicit budget (bytes per hour or CPU seconds): `candle_backfill`, `cohort_rederive`, `ath_candle_floor`, `api_kol_day_chunk`, `holder_backfill`, wallet-tracker walkers (after the second server).
5. Remove the raw-scan fallback for open-day rollup answers by serving them from the indexer's fold or a Redis hot set (doc 07 Part C); closed days are immutable and cacheable.
6. End candle-repair mutations after the repair program; the `txs_undecodable` state machine moves off `ALTER UPDATE`.
7. Batch the five small tables that TRE-4218 did not reach (`token_completeness`, `creates`, `dex_checked`, `coverage`, `watermark`) and use async insert where shape allows.
8. Review `trades_marks` readers; reduce 15.3 rows per trade where no reader needs them.
9. Fix manifest/live drift (live 20 GB / 24 Gi vs main 40 GB / 48 Gi) before any resize; never apply the main file as is.
10. The replica/Keeper step (ADR-005) is taken only if this ADR's work is exhausted and T-chcpu still fires.

## Alternatives considered
- Buy a bigger ClickHouse node first: moves the cliff, keeps the waste (65% background reads, 8.3x write amplification).
- Add replicas now: doubles cost, does not reduce work per query; not a backup.
- Sequence indexer fixes first (doc 15): they raise the write rate into a server at 77% p99 and make the cliff nearer.
- Shard by chain: I2; premature at 7% volume.

## Consequences
- Positive: restores 1.3-1.4x of traffic headroom without hardware; reduces cost per trade and per user.
- Positive: interactive latency protected from background work.
- Negative: background lanes slow down (repair, backfill, cohorts) and D2 rollup repair is delayed.
- Negative: gate reads (bots) depend on counters; budget mistakes could starve them.
- Negative: results depend on X5; a wrong split would move effort.

## Invariants at risk
- D2 (rollup identity) when candle repair mutations stop; bots read counters for gates, so interactive and gate reads must not be starved.
- W1/W3 on the writer path when part rates change.

## Rollback
- User/profile bindings and lane budgets are configuration; revert the setting. No schema change.

## How to validate safely in production
- `system.query_log` by user and lane before/after (X5); ft-1 ClickHouse benchmark harness for query shapes.
- One lane per change; watch refused queries, p99 latency of interactive reads, and CH CPU p99.

## Evidence
- PA-16-02, PA-07-04, PA-07-09, PA-07-12, PA-07-13, PA-07-14, PA-07-16, PA-04-04, PA-04-07, PA-04-13, PA-05-08, PA-10-09, PA-01-02, FM-PS-04, FM-PS-05, FM-PS-06, FM-IX-15, PA-17-02.
- Doc 16 sections 4.2, 12.2; doc 07 A5, A6, A10.

## Acceptance criteria
- CH p99 CPU <= 2.4 of 4 cores and no 5-minute max above 3.0 for 7 days; refused queries 0 at the daily peak.
- Raw-scan share < 10% (`ClickHouseRawScanShareHigh` clear); background lanes within their budgets.
- Interactive read p99 latency not worse than baseline during a background lane run.
- Part rate down (22.8 k/h target <= 14 k/h) and merges/mutations per day down; mutations from candle repair = 0 after the program.
- X5 result recorded and the order of work confirmed or revised in this ADR.

## Revisit when
- T-chcpu fires after the work (then replica/second node).
- X5 shows CPU is dominated by the `wallet_tracker` walker (then R-15 alone may suffice).
- Traffic returns to the 10-26 level (frames 50.1 M/day vs 36.5 M).
