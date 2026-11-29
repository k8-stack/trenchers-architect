# 16 — Capacity planning, forecasts and cost

Status: DRAFT · 2026-10-30 · stream 16 (wave 3, brief PHASE 10) · Sources: docs 01-12 and 14 of this package (finding IDs cited, numbers not re-measured except where stated),
`architect/data-platform/scaling-and-capacity-model.md` (rev 2) and `adr/ADR-012-scaling-triggers.md`, 72 h window 2026-10-26 17:30Z to 2026-10-29 17:30Z, cliff clock 2026-10-29 18:35Z.
Model files: `evidence/16-capacity/` (`inputs.csv`, `assumptions.csv`, `scenarios.csv`, `costs.csv`, `recovery.csv`, `spike_shared.csv`, `cliffs.csv`, `prom-queries.md`, `model.py`).
`15-architecture-options.md` did not exist when this was written; triggers are tied to doc 14 candidates (C1-C6, fixes 2a-2e) and to ADR-012 T-numbers.

Nothing was compiled, benchmarked or changed. The only new telemetry is 8 read-only queries (`prom-queries.md`: ClickHouse pod CPU/memory, which doc 05 lacks, and instant refreshes of PVC, Redis memory and Helius).
`model.py` is pure arithmetic over the CSV inputs (no network); it is the recompute path for every Modelled number below.

## Label discipline in this document

- **Measured** = a number copied from a wave-1 document or the queries in `prom-queries.md`, with doc section or ID. Nothing else carries this label.
- **Modelled** = arithmetic over Measured inputs and named assumptions (`A_*`, `P_*`); the arithmetic is shown or is a row in `scenarios.csv`. A Modelled number is not capacity.
- **Projected** = a Measured trend extended in time under a stated growth assumption.
- **Assumption** = an input nobody has measured. The ones most likely to be wrong are collected in section 11.
- Capacity ceilings from doc 14 (lane 0 1,556 frames/s; CPU envelope 1,217-1,750 frames/s) are **Modelled**; production has never run above 872 frames/s (5-min max, 05 §1.1). Experiment E1 (doc 14 §10) has not run. Nothing here says the system can carry those rates.

## Summary

1. **Four cliffs are dated by the Measured trend, not by the traffic model** (section 3). At 2026-10-29 18:35Z: ClickHouse local disk has 484.7 GB free (597.2 GB used of 1,081.9) and grows 163 GB/day while the `wallet_tracker` backfill runs, so it is full in 2.97 days (about 2026-11-01 17:50Z; 90% on about 11-01 02:00Z). Redis has 0.59 GB below `maxmemory` and grows 0.21-0.34 GB/day: full 2026-10-31 12:20Z to 11-01 14:15Z. Helius: 69.95 M credits left, exhaustion in 7.95 days at the cycle rate (about 2026-11-06 17:20Z). Indexer memory has no date: one pod reached 20.39 of 21.47 GB (95%) in the 10-27 flood and its lifetime highwater was 19.97 of 20 GiB.
2. **Traffic is not what is closing these cliffs.** Frames fell 30% in 14 days (05 §1.1). Disk is the `wallet_tracker` backfill (07 PA-07-02), Redis is the registry mirror (06 PA-06-01), Helius is background RPC at 83% of credits (05 PA-05-19). Ending or pacing those three sources moves the dates far more than any traffic change.
3. **The first traffic-driven limit is ClickHouse CPU, not the indexer.** CH pod CPU p50 0.94, p99 3.10, max 3.77 cores against a 4-core limit (new queries N1-N3). Modelled saturation at 1.3-1.4x the current Solana load. Lane 0 does not bind before 3.6x, and the CPU envelope not before 2.8x (doc 14).
4. **Memory, not CPU, decides how many chains one indexer process can hold.** One Solana-like chain is 16.1 GB RSS in a 20 GiB pod and 2.77 GB of Redis mirror. A second Solana-like chain cannot share the process (36 GB RSS vs 21.5 GB limit) or the Redis instance (3.39 + 2.77 GB vs 3.98 GB maxmemory). A Robinhood-like chain is small: Modelled 0.35 GB of Redis mirror (59% of the 0.59 GB headroom left) and about 2 GB of process RSS.
5. **Single-chain spikes**: on the shared design a 3x-peak-hour Solana spike (2,096 frames/s offered) makes every chain wait. Modelled head-of-line lag after 30 min is 625-1,301 s on the shared process. On an isolated design it confines to the spiking chain. The spike of a Robinhood-like chain at 10x (150 trades/s) is harmless to the indexer (714 frames/s-equivalent, 59% of the pessimistic CPU bound) and costs ClickHouse about 1.1-1.3x of its CPU limit.
6. **Recovery**: a 1 h provider outage at the mean rate is a 1.58 M-frame backlog, 24-34 min to drain (Modelled, 780-1,119 frames/s of headroom). 30 min: 12-17 min. 6 h: 141-202 min (2.3-3.4 h) at the mean, 4.8-7.9 h if the outage ends at peak-hour arrival. All of it assumes the provider replays from `from_slot`, which in prod holds only if the boot was anchored (02 PA-02-01); otherwise the band is skipped and RPC healers refill ClickHouse only.
7. **Cost**: infra-only Azure is $2.9k/month (Measured billed, 10-01..10-28 scaled to 31 days, includes staging; GitHub $1.3k and Foundry $1.4k excluded). Modelled marginal infra per added chain: Robinhood-like on shared stores about $20/month, as an isolated node about $149-284/month; Solana-like about $0.95k/month (node $270 + ClickHouse node+disk $325 + Redis $135 + storage and egress), provider contracts excluded and Unknown.
8. **A 10x Solana is not reachable by adding nodes to the current design**: 6 indexer processes at 70% planning utilization (singleton leader today), 22 ClickHouse p99 cores, Redis main thread at 1.2 of 1.0 (65 k ops/s Modelled), botd at 205% of its node; Modelled infra about $12.2k/month. It is a different architecture, not a bigger one.
9. **Rev 2 of the capacity model**: keep the equations, chain classes, the "scale by trigger" policy and the user-axis analysis; correct nine baseline values; retire the "platform cost nearly flat to 25 chains" claim and the broker cost lines until docs 15/17 choose a broker (section 10).

## Scope and method

In scope: PHASE 10 of the brief: one workload model, nine scenario families, per-scenario resource estimates, first bottleneck, trigger multiples, near-term cliffs, cost.
Out of scope: choosing an architecture (docs 15/17), implementation sequencing, user-axis modelling beyond what the measurements support.

Method:
1. Take the Measured baseline from doc 05 (table "Baseline table for docs 14 to 16"), docs 03/04/06/07/08/09/10/11/14, and eight new queries.
2. Express every chain as a stream with a frame-equivalent rate F (frames/s of Solana Stream A) and a trade-row rate T (rows/s into `pulse.trades`). Solana: F = 437.4, T = 237.3 (ratio 0.5425 rows per frame). Robinhood-like: T = 15 rows/s (Sept, stale), F-equivalent = T / 0.5425 = 27.6 for lane arithmetic only; its CPU and memory use the ft-1 evm-indexer measurement instead (section 2.3).
3. Scale each resource by a named rule (section 2.4). Write the rules as `assumptions.csv` rows; compute in `model.py`; emit `scenarios.csv`.
4. Each scenario lists utilization = demand / capacity per resource. The first bottleneck is the resource with the highest utilization after separating "already over" (cliffs) from "traffic-driven".
5. Cost = billed infra baseline + modelled node deltas at list prices + egress and storage deltas.

Caveats from doc 05 that carry through: frames, trade rows and CPU are all per 72 h with 17 indexer restarts in the window; CPU per frame (5.75 ms) is inflated by boot work, 4.00 ms is the peak-hour value. The model uses both as a range.

## 1. Inputs (Measured)

Full list: `evidence/16-capacity/inputs.csv`. The ones the arguments below lean on:

| ID | Quantity | Value | Source |
|---|---|---|---|
| M1 | Frames/s mean / peak hour / trough / 5-min max | 437.4 / 689.6 / 273 / 871.9 | 05 §1.1 |
| M2 | Trade rows/s mean / peak hour | 237.3 / 287.8 | 05 baseline table |
| M3 | Parsed events/s; rt events produced / published per s | 316.7; 1,832 / 1,507 | 05 §1.3; 14 F28 |
| M4 | Indexer CPU per frame | 5.75 ms (72 h) / 4.00 ms (peak hour); mean 2.52 cores of 7 | 05 §2.1 |
| M5 | Lane 0 ceiling; CPU envelope | 1,556 frames/s [Modelled]; 1,217-1,750 [Modelled] | 14 §2.1-2.2 |
| M6 | Cards; live heap; RSS; ratio; per-card bound | 600,158; 9.09 GB; 16.09 GB; 1.77; 15.2 KB | 03 §7.1 |
| M7 | Single-pod memory peak (flood); limit | 20.39 GB; 21.47 GB (20 GiB) | 05 §4.5; 01 |
| M8 | ClickHouse CPU p50 / p99 / max (72 h, 5-min) | 0.939 / 3.098 / 3.767 cores; limit 4 | N1-N3 (new) |
| M9 | ClickHouse working set p50 / max | 24.17 / 25.23 GB vs 24 Gi (25.77 GB) limit; includes page cache | N4-N5 (new); `max_server_memory_usage` 20e9, resident 6.76 GiB (07 PA-07-12) |
| M10 | CH new-part bytes, organic | 145 GB per 72 h = 48 GB/day (before merges) | 05 §3.2 |
| M11 | CH background writes / new data; MV fan-out of one trade row | 8.3x; 5.9x over 14 MVs | 07 PA-07-13 |
| M12 | CH SELECT read bytes; share from background lane | 24.8 TB/day; 65% | 05 §3.3; 04 PA-04-07 |
| M13 | CH PVC used / total / free | 597.2 / 1,081.9 / 484.7 GB (18:35Z) | N6 + 05 §3.4 |
| M14 | CH growth: organic between cleanups; `wallet_tracker` burst | +13 GB/day; about +150 GB/day (PVC +144.5 GB in 24 h) | 05 §3.4; README; 07 PA-07-02 |
| M15 | Permanent (no-TTL) new bytes: trades, pnl, mint_daily | 4.3 + 1.4 + 1.5 = 7.2 GB/day | 07 A3 (trades 4.4, pnl 1.3, mint_daily 1.3 last 24 h; 4.0 GiB/day trades 05 §3.4) |
| M16 | Redis commands mean / max; in / out | 8,887 / 18,387 per s; 27.76 / 14.22 MB/s | 05 §4.1 |
| M17 | Redis main thread; memory used / maxmemory | 0.165 core; 3.393 / 3.985 GB | 06; N7 |
| M18 | Redis registry mirror (`registry:snapshot` + `registry:ledger`) | 1.09 + 1.68 = 2.77 GB (81.5% of memory) | 06 PA-06-01 |
| M19 | Redis growth | 0.34 GB/day (7 d); 0.21 (24 h); 0.31 (72 h) | 06; README |
| M20 | WS sessions p50/max; egress; share uncompressed pulse | 21 / 35; 425.6 GB per 72 h = 1.64 MB/s; 92.3% | 05 §4.3 |
| M21 | WS pods; CPU per pod; room:events ingest per pod | 2; 0.15-0.18 core of 1; 1.2 k msg/s | 08 summary 1, 10 |
| M22 | WS egress elasticity: peak hour vs mean | 1.92 vs 1.64 MB/s at 1.58x frames (26 vs 21 sessions) | 05 §4.3 W2 |
| M23 | botd CPU p50 / max; limit; signals | 2.92 / 5.27 cores; limit 8 (node 7.82); 239 signals/s | 05 §4.7; 04 |
| M24 | Helius cycle: used / limit / per day / exhaustion | 130.05 M / 200 M / 8.82 M (RPC 7.34 M, LaserStream 1.32 M) / 7.95 d | `helius_usage` 18:35Z (N8) |
| M25 | Helius LaserStream: transfer; credits per GB | 6.576 TB; 19.446 M / 6,576 GB = 2,957 credits/GB | derived from N8 |
| M26 | Azure billed 10-01..10-28; by line | $5,308.82 MTD; VMs 1,383.22; Storage 540.68; Bandwidth 238.38; Foundry 1,373.81; GitHub 1,306.85 | 05 §4.8 |
| M27 | Postgres | 20 server connections in the pooler; app pool maxima 176 client conns | 07 summary 4 |
| M28 | st-api | 8.5 req/s; 2.2 M requests/72 h; pool 18 per pod | 05 §4.6; 10 |
| M29 | Robinhood (ft-1, 2026-09-14, stale) | 15 trades/s (45.6 peak minute); evm-indexer 0.123 core, 381 MB; ~145 tx/s, 101.5 ms blocks | rev2 §1.3; 11 B7 |
| M30 | Handover freeze / boot | median 5.6 s; tail 268.8 s; boot 227 s | 03 §10.3 |

Reconciliations used here: the CH PVC figure (590.8 GB at about 18:05Z in doc 05) rises to 597.2 GB at 18:35Z (+6.4 GB in 30 min), which is 307 GB/day on that half hour. A 30-min slope is noise (merges); the model uses the 24 h and 7 d figures.

## 2. The workload model

### 2.1 Equations (all Modelled; recomputed by `model.py`)

```
F_c  = frame-equivalent rate of chain c            [frames/s]       Solana 437.4 x m ; RH-like T_c / 0.5425
T_c  = trade-row rate                              [rows/s]         Solana-like T = 0.5425 F
parsed_ev   = F x 0.7241                           (316.7 / 437.4)
updates     = F x 1.129                            (doc 14 §2.1: 602 / 533)
rt_produced = T x 7.72                             (1,832 / 237.3; includes 3.96 room frames per fill, 14 §2.6)
CH rows/s   = T x 5.9 (trade fan-out over MVs, M11) + F x 0.8997 (non-trade tables: 393.6 rows/s / 437.4)
CH new GB/day (organic) = 0.2023 x T               (48.0 GB/day / 237.3)
CH permanent GB/day     = 0.0303 x T               (7.2 / 237.3)
CH disk write MB/s      = (1 + 8.3) x new GB/day x 1000 / 86,400
indexer cores = F x 5.75 ms (pessimistic) or F x 4.00 ms (optimistic); RH-like cores = 0.123 x T/15
Redis ops, in, out = baseline x (0.7 x F/437.4 + 0.3)           (A_redis_scale_share = 0.7)
Redis memory add = 4.62 KB/card x cards                          (2.77 GB / 600,158)
WS egress = 1.64 MB/s x (F/437.4)^0.35 x (1 + 0.30 x sum other-chain min(T_c/T_sol,1))
Helius credits/day = 1.32 M x F_sol/437.4 + 7.34 M x (0.7 + 0.3 F/437.4)
botd cores = 2.92 x (0.5 + 0.5 x T/237.3)
CH CPU p99 = 3.098 x (0.35 x T/237.3 + 0.65 x (1 + 0.5 x (F/437.4 - 1)))
```

### 2.2 Named assumptions (full list in `assumptions.csv`)

| Name | Value | Why / evidence | Confidence |
|---|---|---|---|
| A_redis_scale_share | 0.7 of Redis ops and bytes scale with frames | PUBLISH 3,022/s and EVALSHA follow the event flow; HSET 3,275/s source is unattributed (05 Q6); input per frame doubled 10-15 to 10-29 with falling frames (05 PA-05-04), so proportionality is weak | Low |
| A_card_exp | cards (and RSS) grow as traffic^0.5 in sustained scenarios; transient peaks keep cards fixed | cards follow the eviction budget, not load (rev2 §3; 03 PA-03-06); sensitivity at exponent 1.0 is in `scenarios.csv` column `idx_mem_util_cardexp1` | Low |
| A_ch_write_cpu_share | 35% of CH CPU scales with trade rows (writes, merges, MVs); 65% reads, half of which scale with traffic | no split measured; reads are 65% background by bytes (M12). Alternative "all CPU proportional to T" is `ch_cpu_p99_util_prop` | Low |
| A_util | 70% planning utilization for node sizing | convention; the ADR-012 triggers use 60-70% | Medium |
| A_rh_T | 15 trades/s for Robinhood-like | 2026-09-14 measurement; October activity Unknown (11 B7) | Low (45 days stale) |
| A_rh_cpu / A_rh_mem_gb | 0.123 core per 15 trades/s; 2.0 GB | ft-1 evm-indexer 123 m / 381 MB; memory raised to the 75 k cards x 15.2 KB x 1.77 = 2.0 GB bound | Medium / Low |
| A_rh_cards | 75,000 | rev2 §3 class C assumption | Low |
| A_other_chain_session_share | 30% of sessions also subscribe to each other chain | no product data | Low |
| A_helius_rpc_scale_share | 30% of RPC credits scale with frames | RPC is mostly background/st-api (05 PA-05-19); ingestion healers are 0.06 M/day (02 §6) | Low |
| A_botd_prop_share | 50% of botd CPU is proportional to signals | 577 tasks are a fixed cost; split unmeasured | Low |
| A_redis_op_us | 18.6 us of main-thread time per op (0.165 core / 8,887 ops/s) | 06; ignores the 10-44 ms snapshot script stall (06 PA-06-05) | Medium |
| P_D4 / D8 / E4 / F8 / P30 | $135 / $270 / $190 / $260 / $135 per month | **Assumed Azure list prices, not verified, +-25%.** Cross-check: nodes of the current pools at these prices (excluding the 7-hour-old `wbfimp` pool) sum to $1.42-1.65 k vs billed VM line $1,531/month scaled to 31 days; D4pls_v6 at $108-126 per `apparm.md` (01 §1) | Medium |
| P_blob_gb | $0.0184 per GB-month | Assumed cold object storage list price | Low |
| P_egress_gb | $0.0621 per GB | derived: billed Bandwidth $238.38 over 28 days scaled to 31 = $264.0 divided by WS egress 4,251 GB/month. It attributes all bandwidth to WS; it is an upper bound per GB | Medium |
| P_helius_per_M | $5.00 per M credits overage, **placeholder** | plan price and overage rate not in any source read. Replace from the invoice | Unknown |

### 2.3 Chain stream definitions used

| Stream | Meaning | F-equivalent | T | Process CPU | Process RSS | Redis mirror |
|---|---|---|---|---|---|---|
| SOL | Solana, mean | 437.4 | 237.3 | 1.75-2.52 cores | 16.1 GB | 2.77 GB (in place) |
| RH | Robinhood-like, Sept rate | 27.6 | 15 | 0.123 core | 2.0 GB | 75 k cards x 4.62 KB = 0.35 GB |
| C3 | chain #3 at Solana-like rate (stress case) | 437.4 | 237.3 | as SOL | 16.1 GB | 2.77 GB |
| C3b | chain #3 as rev2 class B EVM (150 ev/s = 0.25x of class A) | 109.4 | 59.3 | 0.63-0.44 cores | 8.0 GB (cards^0.5) | 1.39 GB |
| C4 | chain #4 at Robinhood-like rate | 27.6 | 15 | 0.123 core | 2.0 GB | 0.35 GB |

Why two options for chain #3: the brief asks for several concurrent chains. A Solana-like second chain is an upper stress, not a prediction. Rev 2 expected the next chains to be class B EVM (BSC 1,120 logs/s, Base 310 logs/s chain-wide, 15% DEX-relevant), so S3b uses 0.25x.

### 2.4 Design variants

- **Shared**: one indexer process, one Redis, one ClickHouse, one set of lanes holds all chains (what exists today for one chain; the multi-chain code does not exist, 11 Summary 5, 06 PA-06-09). Chain frames add to the same lanes and cards.
- **Isolated**: one indexer process per chain on its own node with its own lanes and memory; Redis instance per added chain; ClickHouse and WS shared. This follows the ft-1 precedent (a sibling stack on its own D4ps_v6 node, 11 B6.2).

## 3. The four near-term cliffs (capacity facts, not instructions)

All dates use the cliff clock 2026-10-29 18:35Z and are **Projected** from the stated slope. They are not capacity; when the slope changes the date moves. "Cheapest headroom" is the smallest change in the relevant quantity that moves the date, stated as a size, not as an implementation step.

### 3.1 ClickHouse local disk

| Case | Free now | Growth/day | Full in | Date (Projected) | 90% filled |
|---|---|---|---|---|---|
| `wallet_tracker` burst continues (150) + organic (13) | 484.7 GB | 163 GB | 2.97 d | 2026-11-01 17:50Z | 2.31 d, 11-01 02:00Z |
| Burst doubles (300 + 13) | 484.7 | 313 | 1.55 d | 2026-10-31 07:45Z | 1.20 d |
| Burst ends, organic only (13) | 484.7 | 13 | 37.3 d | 2026-12-05 | 29.0 d |

- Free = 1,081.9 GB (`system.disks`) minus 597.2 GB (PVC, N6). Measured: +144.5 GB in the 24 h to 10-29 18:10Z (05 §3.4); `wallet_tracker` 211 GiB, no tiering, 140 GiB modified in 24 h (README, 07 PA-07-02). The end of the walker backlog is not visible from ClickHouse (07 "Measurements not available").
- Trigger T4 (disk above 70% = 757 GB used) fires in about 1.0 day at 163 GB/day.
- Merges need working space and a full disk is a known deadlock (memory note `ch-full-disk-deadlock`); the 90% column is the practical limit.
- **Headroom sizes**: the burst is 92% of the growth: ending it restores 37 days. An online expansion from 1 TiB to 2 TiB adds 1,024 GiB (1,100 GB): 484.7 + 1,100 = 1,585 GB free = 9.7 days at 163 GB/day. List price delta P30 to P40 about +$124/month (Assumed prices). Past expansions were online with 0 restarts (memory `clickhouse-p20-disk-expand`).

### 3.2 Redis memory

| Slope | Headroom (3.985 - 3.393) | Full in | Date (Projected) |
|---|---|---|---|
| 0.34 GB/day (7 d, 06) | 0.592 GB | 1.74 d | 2026-10-31 12:20Z |
| 0.31 GB/day (72 h) | 0.592 | 1.93 d | 2026-10-31 16:55Z |
| 0.21 GB/day (24 h) | 0.592 | 2.82 d | 2026-11-01 14:15Z |

- The registry mirror is 2.77 GB (81.5%). `noeviction` turns `SET NX` into an error and `swap_idempotency::claim` fails open (06 PA-06-02, 12 PA-12-01); so this cliff is a money-guard cliff, not only a capacity one.
- **Headroom sizes**: the container limit is 6.5 Gi = 6.98 GB; the rev 2 rule (ADR-012 T2) is `maxmemory <= limit / 1.7` = 4.1 GB, so only +0.12 GB exists without changing the limit. Each +1 GB of `maxmemory` needs +1.7 GB of limit. Raising `maxmemory` to 5.0 GB (limit 8.5 GB) gives 1.6 GB of headroom = 4.7 days at 0.34 GB/day. The node (`dataarm8`, 30.5 GiB allocatable) runs at 64% memory, so +2 GiB of limit fits physically (Modelled from 01 §1); the limit sum is already 112% of allocatable.
- A new Robinhood-like chain on this instance would take 0.35 GB of the 0.59 GB, bringing the date forward by about 1 day at 0.34 GB/day. A Solana-like chain cannot be added to this Redis (section 6).

### 3.3 Helius credits

| Item | Value |
|---|---|
| Used / limit / remaining | 130.05 M / 200 M / 69.95 M (65.0% at 49.2% of the cycle) |
| Cycle rate | 8.82 M/day; RPC 7.34 M, LaserStream 1.32 M |
| Exhaustion | 7.95 d from 18:35Z = **2026-11-06 17:20Z** (cycle ends 11-14) |
| Projected total at cycle end | 264.06 M = 132% of the plan; over by 64.06 M |
| Daily budget to finish the cycle at 200 M | 69.95 M / 15.23 d = 4.59 M/day |
| RPC reduction needed (LaserStream fixed at 1.32 M/day) | (7.34 - 3.27) / 7.34 = **55%** of RPC credits |

- RPC is 108.3 M credits for 47.59 M requests (2.28 credits/request, 37.3 req/s). The ingestion healers are 0.06 M credits/day (02 §6); RPC is background jobs and st-api (05 PA-05-19, 02 PA-02-05). The `RpcCreditBurnRateCeiling` alert (3 M/day) is exceeded 2.4x.
- Overage price and the plan fee are **Unknown**. Overage at the placeholder $5 per M credits would be $320 for this cycle (64.06 M x $5): this is not a fact.
- **Headroom sizes**: 64 M extra credits, or 55% less RPC. Recovery paths use the same RPC (12 PA-12-04): a credit event during a ClickHouse recovery removes the healer and the buy-status oracle at once.

### 3.4 Indexer memory

| Fact | Value |
|---|---|
| Steady RSS on the current pod | 15.77 GB at 18:05Z (73% of 21.47 GB); 16.09 GB (75%) at the 03 snapshot |
| Peak in 10-27 flood | 20.39 GB single pod = 94.9% of the limit; lifetime highwater 19.97 GiB of 20 GiB (03 PA-03-04) |
| Burst already seen above steady | 20.39 - 16.09 = 4.30 GB |
| Headroom at steady / at flood peak | 5.38 GB / 1.08 GB |
| OOMKills 7 d | 5 (03) |

- The prompt's "96% of limit" is not reproduced; the Measured values are 94.9% (peak, 05) and 99.8% (highwater, 03). Both say the same thing: one repeat of the 10-27 burst leaves about 1 GB.
- The card cap (600 k) keeps the steady RSS flat by evicting (419,777 emergency evictions in 7 d, 03 PA-03-06); memory is held by losing state, not by sizing.
- No date: it is a burst-exposure number, not a trend. Memory per pod follows cards 9.3 GiB at 452 k, 13.4 GiB at 590 k, 14.6-16.1 GiB at 600 k (03 §7.3).
- **Headroom sizes**: the node has about 11 GiB physically free (30.5 GiB allocatable at 64% used, Modelled). A limit of 24 GiB (+4 GiB, +4.3 GB) would raise flood-peak headroom from 1.08 to 5.4 GB. Doc 14 models parking of inactive cards as 2.5-7.3 GB live (4.4-12.9 GB RSS), unmeasured until E5.

### 3.5 The four cliffs together (12 PA-12-03)

Order by date: Redis (10-31 12:20Z to 11-01 14:15Z), ClickHouse disk (11-01 17:50Z), Helius (11-06 17:20Z), Azure startup credit (about December, outside this model). The first two are within 24 h of each other at the pessimistic end. Redis and ClickHouse recoveries each need the other: the registry mirror rebuild reads ClickHouse; a full disk blocks ClickHouse writes that the indexer needs to replay (06, 07, 12). They are not independent.

## 4. Scenario results

All rows are in `scenarios.csv` (37 columns). Utilization = Modelled demand / Measured or Modelled capacity. 1.00 = full. "idx mem" uses A_card_exp 0.5 (and exponent 1.0 in the CSV). "CH CPU" is p99 cores / 4 under the 35/65 split (all-proportional in the CSV). Cells above 1.00 mean the current design cannot carry the scenario without the change named in section 7.

### 4.1 Scenario matrix, events and processing

| Scenario (design) | F frames/s | T rows/s | Parsed ev/s | Handler upd/s | Idx cores (5.75 / 4.00 ms) | Lane 0 | CPU env (1,217) | Idx mem |
|---|---|---|---|---|---|---|---|---|
| S0 Solana mean | 437 | 237 | 317 | 494 | 2.52 / 1.75 | 0.28 | 0.36 | 0.75 |
| S1 Solana peak hour (1 h) | 690 | 288 | 499 | 779 | 3.97 / 2.76 | 0.44 | 0.57 | 0.75 |
| S2 Sol + RH (shared) | 465 | 252 | 337 | 525 | 2.64 / 1.87 | 0.30 | 0.38 | 0.84 |
| S2 Sol + RH (isolated) | 465 | 252 | 337 | 525 | 2.64 / 1.87 | 0.28 | 0.36 | 0.75 |
| S3 4 chains, #3 Sol-like (shared) | 930 | 505 | 673 | 1,050 | 5.28 / 3.75 | 0.60 | 0.76 | **1.68** |
| S3 4 chains (isolated) | 930 | 505 | 673 | 1,050 | 5.28 / 3.75 | 0.28 | 0.36 | 0.75 |
| S3b 4 chains, #3 class B (shared) | 602 | 327 | 436 | 680 | 3.39 / 2.43 | 0.39 | 0.49 | **1.31** |
| S4a Solana x3 mean | 1,312 | 712 | 950 | 1,482 | 7.55 / 5.25 | 0.84 | **1.08** | **1.30** |
| S4b Solana x10 mean | 4,374 | 2,373 | 3,167 | 4,938 | 25.2 / 17.5 | **2.81** | **3.59** | **2.37** |
| S4c Solana x3 peak hour (1 h) | 2,069 | 863 | 1,497 | 2,336 | 11.9 / 8.3 | **1.33** | **1.70** | 0.75 |
| S5a Sol spike x3 peak + RH (shared, 30 min) | 2,097 | 878 | 1,518 | 2,367 | 12.0 / 8.4 | **1.35** | **1.72** | 0.84 |
| S5b RH spike x10 + Sol (shared) | 714 | 387 | 517 | 806 | 3.75 / 2.98 | 0.46 | 0.59 | 0.84 |

Reading notes:
- Cores above 7 (S4a pessimistic 7.55; S4b; S4c; S5a) exceed the pod limit; S4a at 4.00 ms is 5.25 cores, below it. This is the same bracket as doc 14 §2.3.
- Idx mem for the chain scenarios is the busiest process. In S3 shared the single process would hold 36.2 GB RSS. In S4a it is 27.9 GB at exponent 0.5, 36.2 GB at exponent 1.0 (idx mem 2.25).
- S1, S4c and S5a are hour-scale or 30-min transients; cards (memory) do not change within them, so memory stays at the steady value. ClickHouse and Redis state would not either.
- Measured sanity points: S0 is the 72 h mean (2.52 cores Measured). S1 is the Measured peak hour; the 3.97 cores use 5.75 ms and are an upper bound, the Measured peak-hour CPU was 9,930 core-s / 3,600 s = 2.76 cores (matches the 4.00 ms column).

### 4.2 ClickHouse

| Scenario (design) | CH rows/s | CH CPU p99 cores | CH CPU util (split / proportional) | New GB/day | Disk write MB/s (incl. merges) | Permanent GB/day | Local growth GB/day (organic) |
|---|---|---|---|---|---|---|---|
| S0 | 1,793 | 3.10 | 0.77 / 0.77 | 48.3 | 5.2 | 7.2 | 13.0 |
| S1 (1 h) | 2,319 | 3.91 | **0.98** / 0.94 | 58.6 | 6.3 | 8.7 | 15.8 |
| S2 | 1,907 | 3.23 | 0.81 / 0.82 | 51.4 | 5.5 | 7.7 | 13.8 |
| S3 (Sol-like #3) | 3,814 | 5.45 | **1.36 / 1.65** | 102.8 | 11.1 | 15.3 | 27.6 |
| S3b (class B #3) | 2,469 | 3.89 | **0.97 / 1.07** | 66.5 | 7.2 | 9.9 | 17.9 |
| S4a x3 | 5,380 | 7.28 | **1.82 / 2.32** | 145.0 | 15.6 | 21.6 | 39.0 |
| S4b x10 | 17,935 | 21.9 | **5.48 / 7.75** | 483.3 | 52.0 | 72.0 | 130.0 |
| S4c x3 peak (1 h) | 6,956 | 9.71 | **2.43 / 2.82** | 175.9 | 18.9 | 26.2 | 47.3 |
| S5b RH x10 | 2,927 | 4.42 | **1.11 / 1.26** | 78.9 | 8.5 | 11.8 | 21.2 |

- Disk bandwidth is not close to a limit: 52 MB/s at x10 vs a 200 MB/s Assumed P30 limit; it is the CPU and the merge volume that bind. Measured: all-in written bytes today (new + merges + mutations) are 184 + 1,528 GB per 24 h = 19.8 MB/s (07 A6), which includes the `wallet_tracker` burst. The model's 5.2 MB/s is the `pulse` share only; the difference is the walker.
- Inserts: the trades writer flushes on a 5 s age (about 1,000 rows each, 0.22 flush/s, about 17 parts per flush); the batch limit is 5,000 rows, reached at about 1,087 rows/s = 4.6x the current trade rate (Modelled from 04 and 05 §3.1). Below that rate the part creation rate is age-bound, not rate-bound, and a new chain with its own writer adds about the same part rate regardless of its volume: Modelled upper bound +6.3 parts/s per chain (22.8 k parts/h now, 04). Small-table parts, like `mint_daily` at 0.66 parts/s, are the load, not rows (05 §3.2).
- CH memory is not a usable saturation signal here: the working set includes page cache (M9) and `max_server_memory_usage` is 20 GB with 6.76 GiB resident. The Measured sign of memory pressure is error counts: `wt_walker` MEMORY_LIMIT_EXCEEDED 17 in 7 d, `trenchers` Code 202 66 at 12:00Z (07 A4). No multiple is given for it. [Unknown]
- Reads: the Modelled CPU assumes half the read CPU scales with traffic. If reads do not scale with chain traffic (interactive reads follow viewed mints; 47% of bytes) the CPU utilization in S2 and S3b falls toward the write-only values (not computed separately).

### 4.3 Redis

| Scenario (design) | Ops/s | In MB/s | Out MB/s | Main-thread util | Memory util (used+mirror)/3.985 GB |
|---|---|---|---|---|---|
| S0 | 8,887 | 27.8 | 14.2 | 0.17 | 0.85 |
| S1 (1 h) | 12,474 | 39.0 | 20.0 | 0.23 | 0.85 |
| S2 shared / isolated | 9,280 | 29.0 | 14.8 | 0.17 | **0.94** / 0.85 |
| S3 shared / isolated | 15,895 | 49.6 | 25.4 | 0.30 | **1.72** / 0.85 (+ 3 more Redis instances) |
| S3b shared / isolated | 11,229 | 35.1 | 18.0 | 0.21 | **1.37** / 0.85 |
| S4a x3 | 21,329 | 66.6 | 34.1 | 0.40 | 0.85 |
| S4b x10 | 64,875 | 202.6 | 103.8 | **1.20** | 0.85 |
| S4c x3 peak (1 h) | 32,090 | 100.2 | 51.3 | 0.60 | 0.85 |
| S5b RH x10 | 12,820 | 40.0 | 20.5 | 0.24 | **0.94** |

- Redis CPU is not the constraint until about 8x (m* = 8.3 on the 0.7 share). The Lua snapshot script is 69% of command CPU and stalls pub/sub for 10-44 ms per call (06 PA-06-05); that stall grows with the number of dirty cards, so the real knee comes earlier. The model cannot place it [Unknown].
- Memory is the Redis constraint, entirely through the mirror (4.62 KB/card, Modelled from M18/M6). Memory util in the isolated column assumes each added chain has its own Redis instance.
- Output: each ws-server pod receives the whole `room:events` firehose (08 PA-08-10), so Redis egress scales with pods x firehose, not with sessions. At 3 pods the baseline output would be 21 MB/s (Modelled x 1.5).

### 4.4 WebSocket, bots, provider

| Scenario | WS egress MB/s | GB/month | ws msgs/pod/s | ws CPU/pod (limit 1) | botd cores (limit 7.82 node) | Signals/s | Helius M credits/day (budget 6.67) |
|---|---|---|---|---|---|---|---|
| S0 | 1.64 | 4,251 | 1,200 | 0.17 | 2.92 | 239 | 8.66 (1.30) |
| S1 (1 h) | 1.92 | 4,977 | 1,892 | 0.27 | 3.23 | 290 | 10.69 (1.60) |
| S2 | 1.71 | 4,433 | 1,276 | 0.18 | 2.99 | 254 | 8.80 (1.32) |
| S3 (Sol-like #3) | 2.86 | 7,406 | 2,552 | 0.36 | 4.56 | 508 | 12.46 (1.87) |
| S3b | 2.04 | 5,291 | 1,652 | 0.23 | 3.47 | 329 | 9.82 (1.47) |
| S4a x3 | 2.41 | 6,247 | 3,600 | 0.51 | 5.88 | 717 | 15.7 (2.36) |
| S4b x10 | 3.67 | 9,513 | 12,000 | 1.70 | 16.1 | 2,390 | 40.4 (6.05) |
| S4c x3 peak (1 h) | 2.83 | 7,336 | 5,676 | 0.80 | 6.80 | 870 | 21.8 (3.27) |
| S5b RH x10 | 2.32 | 6,014 | 1,959 | 0.28 | 3.84 | 390 | 10.05 (1.51) |

- WS egress is sub-linear by construction (exponent 0.35, taken from the single peak-hour sample M22); the model has no per-message cost, so egress is the weakest number in this table. Doc 08 PA-08-11: 92% of bytes are uncompressed `pulse` msgpack, so a compressed form is the largest single lever on this line (the `bot` deflate plane is 26.4 GB vs 392.9 GB uncompressed pulse in 72 h; the deflate ratio on pulse is not measured, A/B pending).
- botd cores at S4a (5.88) and S4c (6.80) approach the 7.82-core node; the limit is 8. botd is a singleton with the Recreate strategy and a known scaling audit (09, `architect/botd-scaling`).
- Helius utilization here is the daily credit budget (200 M / 30 d = 6.67 M); S0 is already 1.30 because of the background RPC. Chains on a second provider (Robinhood) add their own contracts, [Unknown].

### 4.5 Postgres and st-api

Postgres is not a traffic-multiplied resource in these scenarios; the user axis moves it. Modelled with the Measured top-route times (05 §4.6: 113,254 s of handler time over 1.55 M requests = 73 ms mean for the seven heaviest routes): 8.5 req/s x 0.073 s = **0.6 busy connections on average** for st-api. The pool is 18 per pod and the pooler has 20 server connections (07). So the pool is not throughput-bound at this rate; it is bound by the tail: one position-card statement held 5.4 of 36 connections on average over 42 min (10 PA-10-01), and the 120 s `statement_timeout` is the multiplier. To reach 20 busy server connections from the mean alone, st-api would need about 33x the request rate (Modelled, assumes constant per-request DB time and no tail). Chain count does not change this except through per-user rows and bot facts, which the model does not size. Doc 07 PA-07-06 (pool arithmetic: 176 client conns on 20 server conns) stands.

## 5. Single-chain spike: shared vs isolated

### 5.1 Solana spike at 3x peak hour (2,069 frames/s) with Robinhood alongside

Offered load in frame-equivalents: 2,069 + 27.6 = 2,096/s. Capacity (Modelled): 1,217 (CPU, pessimistic) to 1,556 (lane 0). Head-of-line lag at the end of the spike = backlog / capacity; after the spike ends the queue drains at capacity minus the mean arrival of both chains (465 frames/s).

| Spike length | Backlog | Lag at end (CPU / lane) | Drain after spike |
|---|---|---|---|
| 15 min | 0.49-0.79 M frames | 313-650 s | 7.4-17.5 min |
| 30 min | 0.97-1.58 M | 625-1,301 s | 14.9-35.1 min |
| 60 min | 1.95-3.17 M | 1,250-2,602 s | 29.7-70.2 min |

- **Shared**: the recv task blocks on a full lane (03 PA-03-02), so the lag applies to every mint and every chain, including Robinhood. Doc 14 gives 0.33 s of lag per second of burst for the lane-bound case, consistent with 625 s over 1,800 s.
- **Isolated** (process per chain): Solana alone sees the same lag (625-1,301 s at 30 min: the isolation does not help the spiking chain); Robinhood sees none. Cost of the isolation: one node ($135).
- Neither design is safe against 3x peak hour on the indexer: that needs less work per frame (doc 14 fixes 2d/2e) or more cores through partitioning (candidate 3). 
- Downstream, ClickHouse CPU is at 2.46x (split) to 2.87x (proportional) of its limit under the same spike, so a CH-side failure precedes the indexer one in minutes, not hours.

### 5.2 Robinhood spike at 10x (150 trades/s) with Solana at the mean

Frame-equivalents 714/s: lane 0 0.46, CPU 0.59. **Shared**: no indexer lag expected; the cost is Redis memory (0.94 with the RH mirror) and ClickHouse (CPU 1.11-1.26). **Isolated**: Redis unchanged, same ClickHouse effect, and the RH process itself is 1.23 cores (Modelled 0.123 x 10). The 5-min peak of Robinhood in Sept was 3x its mean (45.6 vs 15 rows/s); 10x is not an observed value.

## 6. Several concurrent chains

Count and rates (assumptions, section 2.3): **four chains** — SOL (mean), RH (Sept rate), #3 and #4. Two variants for #3: Solana-like (S3, stress) and class B EVM at 0.25x (S3b, the rev 2 expectation); #4 is Robinhood-like in both.

| Item | S3 shared | S3 isolated | S3b shared | S3b isolated |
|---|---|---|---|---|
| Aggregate F / T | 930 / 505 | same | 602 / 327 | same |
| Indexer processes (current code allows 1 leader) | 2 needed (A_util 0.7) | 4 (one per chain) | 1 | 4 (one per chain) |
| Largest process RSS | 36.2 GB (> 21.5 GB limit) | 16.1 GB | 28.1 GB (> limit) | 16.1 GB |
| Redis mirror total | 6.5 GB (3.39 + 2.77 + 0.35 + 0.35 vs 3.985) | per instance | 5.5 GB | per instance |
| CH CPU p99 | 5.45 cores (1.36-1.65x) | same | 3.89 (0.97-1.07x) | same |
| Lane 0 (shared process) | 0.60 | 0.28 (per process) | 0.39 | 0.28 |
| First bottleneck | indexer memory and Redis memory at the moment chain #3 is stateful | ClickHouse CPU | Redis memory (1.37), then ClickHouse CPU | ClickHouse CPU |

- Memory is the reason a shared process fails: 36.2 GB vs the 21.47 GB limit, while CPU (5.28 cores pessimistic) would still fit under 7. This is the same conclusion as doc 14 §2.5: state, not throughput.
- Failure-domain note: S3 shared holds four chains behind one recv task. The 10-27 incident class (a read-plane or restart cascade) then takes all chains down together (12 cross-chain table, 11 B6.2).
- ClickHouse is the same instance in every variant here; it is over its CPU in S3 and at 97-107% in S3b before any chain-specific tuning. No scenario with a second busy chain fits without a ClickHouse change.

## 7. High growth: x3 and x10 of the mean, x3 of the peak

| Scenario | Lane 0 | CPU env | Idx mem | CH CPU | Redis ops | botd | Helius | First bottleneck (traffic-driven) |
|---|---|---|---|---|---|---|---|---|
| S4a x3 mean (1,312 f/s) | 0.84 | 1.08 | 1.30 | 1.82 | 0.40 | 0.75 | 2.36 | ClickHouse CPU (m* 1.3-1.4), then indexer memory (m* 1.1-1.8), then CPU envelope (2.8) |
| S4c x3 peak (2,069 f/s, hour-scale) | 1.33 | 1.70 | 0.75 | 2.43 | 0.60 | 0.87 | 3.27 | ClickHouse CPU, then lane 0 (1.33) |
| S4b x10 mean (4,374 f/s) | 2.81 | 3.59 | 2.37 | 5.48 | 1.20 | 2.05 | 6.05 | all of them; ClickHouse first (5.5 cores of p99 demand) |

Cost (Modelled, list prices, billed baseline $2.9k): S4a $5.1k/month; S4b $12.2k/month (indexer processes 6, CH nodes 6 x ($190 + $135), botd node +2); S4c $6.9k. These assume the architecture can partition the indexer (it cannot today: singleton leader) and that ClickHouse can be split by node (it is one pod with no replica, 07 PA-07-01). So they are cost of capacity, not cost of a plan.

## 8. One chain in degraded mode, and recovery from a backlog

Arithmetic follows doc 14 §2.4: backlog B = arrival x outage; drain rate = capacity - arrival; catch-up time = B / drain. Capacity range 1,217 (CPU, pessimistic) to 1,556 (lane 0) frames/s; middle 1,483 shown. `recovery.csv` has all rows.

| Event | Arrival | Backlog | Drain rate (frames/s) | Catch-up (min) | Catch-up (h) |
|---|---|---|---|---|---|
| Provider down 1 h | mean 437 | 1.575 M | 780 / 1,046 / 1,119 | 33.7 / 25.1 / 23.5 | 0.56 / 0.42 / 0.39 |
| Provider down 1 h | peak-hour 690 | 2.483 M | 527 / 793 / 866 | 78.5 / 52.2 / 47.8 | 1.31 / 0.87 / 0.80 |
| Outage 30 min | mean | 0.787 M | 780 / 1,046 / 1,119 | 16.8 / 12.5 / 11.7 | 0.28 / 0.21 / 0.20 |
| Outage 30 min | peak-hour | 1.241 M | 527 / 793 / 866 | 39.2 / 26.1 / 23.9 | 0.65 / 0.43 / 0.40 |
| Outage 6 h | mean | 9.448 M | 780 / 1,046 / 1,119 | 202 / 151 / 141 | 3.37 / 2.51 / 2.35 |
| Outage 6 h | peak-hour | 14.896 M | 527 / 793 / 866 | 471 / 313 / 287 | 7.85 / 5.22 / 4.78 |

(Columns: pessimistic CPU 1,217 / middle 1,483 / lane 0 1,556.)

Conditions, all Measured or code facts, that the arithmetic does not include:
1. **Replay must exist.** Prod pins `ST_RESUME_FROM_SLOT=0` and replays on a reconnect only if the boot was anchored by a handover or frontier (02 PA-02-01). The vendor says replay is for up to 24 h or 48 h (documents disagree, 02 PA-02-06) and replays older than about 20 minutes are finalized-only (02 §5). Both outages here (30 min, 6 h) have a band older than 20 min, so the replay would lack fork rows and be finalized-only, which is safer for phantoms but not what live frames carry.
2. **If replay is unavailable**, the band is skipped. Healers refill ClickHouse only (`gap_heal`, `chain_catchup`), never the registry (02 §6, 14 PA-14-07). RPC cost, Modelled: 2.5 slots/s x 21,600 s = 54,000 slots for 6 h, at 1-10 credits per slot (A, from 2.28 credits per request, 05 §4.8) = 0.054-0.54 M credits = 0.08-0.8% of the 69.95 M remaining. The time is [Unknown]: the paced block-walk rate is not Measured.
3. **Drain capacity has never been measured.** The 5-min max is 872 frames/s. Catch-up needs 1,217-1,556. A replay at that rate means 660-844 trade rows/s into ClickHouse (batch limit 5,000 rows reached at 1,087 rows/s, so no regime change) and Redis ops at 2.8-3.6x the mean for the proportional share. Doc 14 E1 settles it.
4. **Freezes.** The measured handover tail of 268.8 s is 5.1 times the median and is a ClickHouse DDL coupling, not a drain problem (03 PA-03-12). It adds directly to every row above.
5. **During the catch-up the shared design couples chains.** At the capacity limit the whole process is busy; any other chain on the same lanes waits (section 5). With a process per chain, the other chains are unaffected except for shared ClickHouse (CPU at 0.8-1.1x already).
6. **Degraded mode, one chain's provider down (1 h)**: on the isolated design the chain's data stops and the other chains run at full rate; cost is 1.58 M frames to drain afterwards. On the shared design the other chains run at full rate too (no frames arrive from the downed provider), so the coupling shows only during the catch-up, as in item 5. Backlog is carried at the provider, so indexer memory does not grow with it (the socket is the buffer, 14 §5.2).

## 9. Storage growth and retention

All Projected from M10-M15 with the growth stated.

| Scenario | Permanent new GB/day | TB per year | 12-month cost at P_blob ($/month at year end) | Local organic GB/day |
|---|---|---|---|---|
| S0 | 7.2 | 2.63 | $0 (baseline) | 13.0 |
| S2 (+RH) | 7.7 | 2.79 | +$3 | 13.8 |
| S3 (Sol-like #3) | 15.3 | 5.59 | +$54 | 27.6 |
| S3b | 9.9 | 3.62 | +$18 | 17.9 |
| S4a x3 | 21.6 | 7.88 | +$97 | 39.0 |
| S4b x10 | 72.0 | 26.28 | +$435 | 130.0 |

- Permanent set = `trades` (60 d local, then cold; no deletion), `trader_pnl_daily`, `mint_daily`. TTL-bounded tables (`trades_marks` 30 d delete, `transfers_v2` 30 d, `transfers` 45 d, candles 30 d / 365 d) have a steady stock, not growth. Their stock today: `trades_marks` 52 GB, `transfers_v2` 54.7 GB, `transfers` 38 GB, `candles_*` about 49 GB, which scale with T and with the TTL window.
- Local-disk retention: the `pulse` tables that are local-only (marks, 1 s candles, state tables) set the local disk floor. The 13 GB/day organic local growth (05 §3.4) between cleanups is not a TTL steady state; the TTL steady state is unknown. [Unknown] A 12-month retention of the permanent set on blob is cheap; the cost is merges and local residency, not bytes.
- The `wallet_tracker` database (211 GiB, no TTL, no tiering) is a separate tenant and is not scaled by chain count in this model.
- ClickHouse backup: none exists (07 PA-07-01); a retention requirement of "recoverable" is not met by any size above.

## 10. Cost model

### 10.1 Baseline and calibration

| Item | Value | Label |
|---|---|---|
| Azure MTD through 10-28 | $5,308.82 (VMs 1,383.22; Foundry Models 1,373.81; GitHub 1,306.85; Storage 540.68; Load Balancer 258.77; Bandwidth 238.38; other 207.1) | Measured, cache stale (05 §4.8) |
| Infra-only (excl. GitHub, Foundry) | $2,628.2 / 28 d x 31 = **$2,910/month** | Measured, scaled; includes staging (`stagingarm`, `stgdata`, staging managed RG $195 MTD) |
| README / `ops_overview` run-rate | $3.8k/month | Measured by another tool; not reproduced (05 PA-05-17). 05 gives $4.4k with GitHub and Foundry, $2.8k without |
| Modelled node list sum (excluding `wbfimp`) | 2 x D4pls + D8ps + F8als + E4ps + 4 unknown-size nodes = $1.42-1.65k | Modelled vs Measured VM $1,531: within 8% |
| Helius plan fee | Unknown | not in any source; `plan: professional_plus_5_v4` only |

Scenario totals below = $2,910 + modelled deltas + the Helius placeholder; so the S0 row ($3.2k) is **not** a measurement. It is $2.9k Measured plus $0.3k placeholder overage; compare with README $3.8k only after the Helius invoice is added in.

### 10.2 Totals per scenario (USD/month, list prices, Assumed)

| Scenario | Design | Indexer nodes | CH nodes | Redis | botd | Storage (yr-end) | WS egress | Helius placeholder | **Total** |
|---|---|---|---|---|---|---|---|---|---|
| S0 | single | 0 | 0 | 0 | 0 | 0 | 0 | 299 | 3,209 |
| S1 (1 h only) | single | 0 | 0 | 0 | 0 | 10 | 46 | 604 | 3,569 |
| S2 | shared | 0 | 0 | 0 | 0 | 3 | 11 | 320 | 3,244 |
| S2 | isolated | 135 | 0 | 135 | 0 | 3 | 11 | 320 | 3,514 |
| S3 | shared | 270 | 325 | 135 | 0 | 54 | 196 | 869 | 4,759 |
| S3 | isolated | 540 | 325 | 405 | 0 | 54 | 196 | 869 | 5,299 |
| S3b | shared | 0 | 0 | 135 | 0 | 18 | 65 | 473 | 3,600 |
| S3b | isolated | 405 | 0 | 405 | 0 | 18 | 65 | 473 | 4,275 |
| S4a x3 | single | 270 | 325 | 0 | 0 | 97 | 124 | 1,356 | 5,081 |
| S4b x10 | single | 1,350 | 1,625 | 0 | 520 | 435 | 327 | 5,054 | 12,221 |
| S4c x3 peak (sustained, not a month's reality) | single | 540 | 650 | 0 | 260 | 128 | 191 | 2,269 | 6,948 |
| S5b RH x10 | shared / isolated | 0 / 135 | 325 | 0 / 135 | 0 | 31 | 109 | 508 | 3,882 / 4,152 |

Sizing rules (in `model.py`): indexer node = ceil(F / (0.7 x 1,217)) per process, one D8ps_v6 per Solana-like stream beyond the first, D4ps_v6 for streams under 0.5x Solana; ClickHouse node = ceil(CH CPU p99 / 4) with disk added; Redis instance = ceil((used + mirror)/3.985) for shared, one D4ps_v6 per added chain for isolated; botd node = ceil(cores/6.26) F8als. S1, S4c and S5 are hour-scale transients and the monthly figure is the cost of provisioning for them, not a bill.

### 10.3 Cost per chain (Modelled, monthly, excluding provider contracts)

| Chain type | Design | Node | Redis | CH | Storage + egress | Total | Note |
|---|---|---|---|---|---|---|---|
| Robinhood-like (15 trades/s) | shared stores, process on an existing node | about $6 | 0.35 GB of mirror | 6.3% of the write load (T 15 vs 237.3) | $3 + $11 | **about $20** | uses 59% of Redis headroom; ClickHouse CPU +0.13 cores |
| Robinhood-like | isolated node + own small Redis | $135 | $135 | shared | $14 | **$284** ($149 without a separate Redis) | ft-1 precedent: 1 node |
| Class B EVM (0.25x) + a Robinhood-like #4 | shared | 0 | $135 (mirrors 1.39 + 0.35 GB force a second instance) | 0 (CH at 0.97-1.07x) | $83 | **$218 for both chains** | S3b total delta |
| Solana-like (1.0x) | shared (needs partitioning) | $270 | $135 | $325 | about $48 + $170 | **about $0.95 k** | S3 minus S2, less the RH-like #4 share; one process cannot hold it |
| Solana-like | isolated | $270 | $135 | $325 | about $220 | **about $0.95 k** | |

Plus per chain, Unknown: the provider contract. LaserStream is 1.32 M of the 6.67 M/day budget (20%); a second Solana-like stream on the same plan would add 1.32 M credits/day and its RPC. For Robinhood the vendor is Alchemy or similar (11); price Unknown.

### 10.4 What is linear in chains and what is not

- Linear per Solana-like chain: process RSS (16 GB), Redis mirror (2.77 GB), ClickHouse CPU (about 3 cores of p99), provider credits. Rev 2 expected the platform cost to be nearly flat from 1 to 25 chains; today's state hosting (mirror in Redis, per-card RSS) removes that property for Solana-like chains. For Robinhood-like chains (about 1.4-6% of Solana's load) it holds: marginal cost is tens of dollars on shared stores.
- Linear in sessions: WS egress at $0.062/GB. One concurrent 24/7 session costs 78 KB/s x 2.592 M s = 202 GB = **$12.5/month**. At 21 sessions that is $264 (the whole bandwidth line). At 100 sessions $1.25 k, at 1,000 $12.5 k, before any compression. ADR-012 T10 (300 sessions per pod) and T11 (50 MB/s) are far; the money crosses long before the capacity.

## 11. Assumptions most likely to be wrong

| Rank | Assumption | Why it may be wrong | What settles it | Effect if wrong |
|---|---|---|---|---|
| 1 | ClickHouse CPU split (35% write, 65% read, half of reads scale) | no split measured; read CPU may be dominated by background candle/cohort jobs that are off or on a schedule | `system.query_log` CPU by lane (read-only SELECT on `ProfileEvents`), 24 h | the "first bottleneck is ClickHouse CPU" ranking could shift to the indexer at 2.8x |
| 2 | Capacity ceilings 1,217-1,556 frames/s | Modelled, never run above 872 | doc 14 E1 on ft-1 | every recovery time and the CPU/lane multiples |
| 3 | Cards and RSS grow as traffic^0.5 | bytes per card unknown (E5), cap is 600 k | E5 heap profile, E6 active set | idx mem 1.30 at x3 could be 2.25 |
| 4 | Redis 0.7 share proportional to frames | input per frame doubled with falling frames (PA-05-04); HSET source unknown | `CLIENT LIST` `tot-net-in` sampled 3x per 60 s (read-only) | Redis ops/bandwidth rows |
| 5 | Robinhood: 15 trades/s, 0.123 core, 0.38-2.0 GB | 45 days old; the 150x holder write amplification was a design waste, not chain size (rev 2 T17) | re-measure ft-1 or Alchemy log rate | RH per-chain cost, Redis headroom use |
| 6 | Azure list prices (+-25%) and egress $0.062/GB | not verified against the price sheet; bandwidth may include non-WS egress | `azure_cost` by meter, price sheet | all $ above |
| 7 | WS egress exponent 0.35 | one sample (peak hour, 26 vs 21 sessions) | `ws_egress_bytes_total` against frames at 5-min resolution over 14 d | egress at x3/x10 |
| 8 | Helius overage $5/M and plan fee | no source | invoice | the Helius column is a placeholder |
| 9 | 30% of sessions subscribe to each other chain | no product data | PostHog events | WS egress in S2/S3 |
| 10 | Drain rate during catch-up is ceiling minus arrival | provider replay speed, writer/CH back-pressure, and gap_heal coupling not measured | E1 plus a staged replay | all recovery times |

## 12. First bottleneck and the multiple at which the next change is justified

### 12.1 First bottleneck per scenario

"Overall" includes the dated cliffs (3). "Traffic-driven" assumes the cliffs are cleared and ranks Modelled utilization.

| Scenario | First overall | First traffic-driven | Second |
|---|---|---|---|
| S0 Solana mean | CH local disk (2.97 d) | ClickHouse CPU (0.77 p99; 0.97 at max) | Helius credits (1.30 of daily budget); indexer memory burst headroom (1.08 GB) |
| S1 Solana peak hour | CH local disk | ClickHouse CPU (0.98) | Redis main thread no (0.23); lane 0 0.44 |
| S2 Solana + Robinhood, shared | Redis memory (0.94, then full ~1 day sooner) | Redis memory | ClickHouse CPU 0.81 |
| S2 isolated | CH local disk | ClickHouse CPU 0.81 | Helius |
| S3 4 chains, #3 Solana-like, shared | indexer memory (1.68) at chain-#3 start | indexer memory and Redis memory (1.72) | ClickHouse CPU (1.36-1.65) |
| S3 isolated | ClickHouse CPU (1.36-1.65) | ClickHouse CPU | Helius, Redis instance count |
| S3b 4 chains, #3 class B, shared | Redis memory (1.37) | Redis memory | indexer memory (1.31), ClickHouse CPU 0.97-1.07 |
| S4a Solana x3 mean | ClickHouse CPU (1.82-2.32) | ClickHouse CPU | indexer memory (1.30), CPU envelope (1.08), Helius (2.36) |
| S4b Solana x10 | ClickHouse CPU (5.5-7.8) | all exceeded; ClickHouse first | lane 0 (2.81), Redis main thread (1.20), botd (2.05) |
| S4c Solana x3 peak (hour-scale) | ClickHouse CPU (2.43-2.82) | ClickHouse CPU | lane 0 (1.33), CPU envelope (1.70) |
| S5a Solana spike with RH | lane 0 and CPU on the shared recv task (1.35 / 1.72) | same | ClickHouse CPU (2.46) |
| S5b RH x10 | Redis memory (0.94) | ClickHouse CPU (1.11-1.26) | none |
| Recovery from 30 min / 6 h | provider replay anchor (condition, not a rate) | indexer CPU envelope during drain | ClickHouse CPU during drain (CH at 0.8x + 1.4-1.9x write rate) |
| One chain degraded 1 h | provider replay anchor | same | ClickHouse |

Postgres (20 server connections) is not the first bottleneck in any traffic scenario here (4.5). It is the first bottleneck of the user axis, which is outside the scenario list (10 PA-10-01).

### 12.2 Traffic multiples at which each resource saturates (Solana only, mean basis; Modelled)

m* = traffic multiple of the 72 h mean at which Modelled utilization reaches 1.00.

| Resource | m* | Basis | Already over today? |
|---|---|---|---|
| Helius credits | below 1 | 8.66 M/day vs 6.67 M/day budget | yes (1.30) |
| ClickHouse CPU p99 (4 cores) | 1.29-1.43; at max 1.06 | M8 and rules in 2.1 | at 94% of its limit in the max 5-min |
| Indexer memory with a 4.3 GB burst | 1.07-1.14 (exponent 0.5-1 on steady) | M6, M7 | burst headroom 1.08 GB |
| Indexer memory without burst | 1.33-1.78 | exponent 1 / 0.5 | no |
| Planning utilization 70% of CPU envelope | 1.95 | doc 14 | no |
| CPU envelope (pessimistic / optimistic) | 2.78 / 4.00 | doc 14 §2.2 | no |
| Lane 0 | 3.56 | doc 14 §2.1 | no |
| botd at 80% of the node | 3.3 | 4.4 | no |
| ws-server pod CPU (1 core) | 5.9 | M21 | no |
| Redis main thread | 8.3 | A_redis_op_us | no |
| Postgres pool, mean-throughput basis | about 33 | 4.5 | no (tail-bound today) |

### 12.3 Where the next architectural change becomes justified

Tied to doc 14 candidates (`15-architecture-options.md` not available) and ADR-012 triggers. Which option is chosen is docs 15/17.

| Multiple / event | Resource | Change that becomes justified | Doc 14 / ADR-012 hook |
|---|---|---|---|
| now (m 1.0-1.3) | ClickHouse CPU 0.77 p99 / 0.94 max; local disk 3 d | read-path and background-job reduction on ClickHouse (doc 07 PA-07-04, PA-07-13), separate `wallet_tracker` storage | T4 disk 70% fires in about 1 day; T1 not fired (0.05% errors) |
| now | Redis memory | take the registry mirror out of the bus instance | T2 fired (06 PA-06-01) |
| m ≈ 1.1-1.8 | indexer memory | tiered card store / parking, and the corrected evictor tiers | doc 14 2c, candidate 6 parking; T7 not near (3 M cards) |
| any second Solana-like chain | indexer RSS, Redis mirror | process per chain; mirror off Redis | candidate 6 stage boundaries; ADR-012 T7 |
| m ≈ 2.0-2.8 | CPU envelope | work per frame down: sweeps off workers, parser pre-dispatch, allocator | doc 14 fixes 2d, 2e, then 2a |
| m ≈ 3.0-3.5 | lane 0, CPU | keyed partition pool with a control lane | candidate 3; T8 (ingest lag 3 s for 30 min) |
| burst of a peak-hour 3x | recv-task head-of-line | bounded spill / ring so the socket never blocks | doc 14 2b, candidate 6 stage 1; PA-14-03 |
| m ≈ 3.3 | botd | the botd scaling option (Option E in `architect/botd-scaling`) | 09, memory `botd-scaling-audit` |
| m ≈ 6-8 | Redis main thread / ops | shard the bus by chain | T15 (100 k msg/s or 50% core) |
| m ≈ 10 | all | none of the above is enough together; this is a different design | doc 14 candidate 5 (event log) + doc 15 |
| sessions above about 100 | WS egress cost ($1.25 k/month) | compression of `pulse` frames | PA-08-11; T11 is far (50 MB/s) |
| outage exposure above about 1 h | replay anchor | durable event log or spill | candidate 5, PA-14-07 |

## 13. What is kept, corrected, retired from rev 2 (`scaling-and-capacity-model.md`) and ADR-012

**Keep**
- The equation set (§2) and chain classes A/B/C (§3) as the structure; the principle "an N-chain platform is one elephant plus a tail".
- ADR-012: scale by measured trigger, with metric, threshold, duration and a named action; the trigger table's form; tickets not pages. Triggers T2, T3, T4, T7, T8, T10, T11, T15, T17 remain meaningful with the values in 12.3.
- The user-axis analysis (§6) and the Postgres sections (§1.6, §4.4, T18): confirmed by 07 and 10 (pool 20 server connections, auth reads per request).
- The conclusion that state RAM is bounded by eviction/parking policy (T7, ADR-011).

**Correct** (Measured today vs rev 2):

| Item | Rev 2 (2026-09-14) | Now | Source |
|---|---|---|---|
| Trade rows/s | 469/s (24 h) | 237/s (and rev 2's own 19.4-21.4 M rows/day is 225-248/s: its 469/s is internally inconsistent with it) | 05 §1.1, §3.4 |
| `holder_state` rows | 729/s | 305/s (79.16 M/72 h) | 05 §1.4 |
| Cards / process RSS | 857,558; 12.4-14.1 GB; limit 26 Gi | 600,158; 16.1 GB; limit 20 GiB | 03 §7 |
| Provider | 504 GB/day; 182.5 M LaserStream credits (67.9%); 134% of plan | 446 GB/day; 19.4 M LaserStream credits; RPC 83%; projected 132% | 05 §4.8 |
| Redis | 14.8 k cmd/s; 44.7 in / 6.0 out MB/s; 1.46 GB | 8.9 k; 27.8 / 14.2; 3.39 GB, mirror 2.77 GB | 05 §4.1, 06 |
| WS | 34 sessions; 3.39 MB/s; 100 KB/s per session | 21 p50; 1.64 MB/s; 78 KB/s | 05 §4.3 |
| ClickHouse disk | 504 GiB at 37.5% | 597 of 1,082 GB (55%), `wallet_tracker` tenant added 10-11 | 05, 07 |
| ClickHouse reads | 1.08 M SELECT/day; timeouts 0.23% | about 2.07 M/day; 24.8 TB/day; error rate 0.05% (all codes); T1 no longer fired | 05 §3.3 |
| Class A CH hot bytes/day | 4.5 GiB all local | trades 4.0 GiB/day; all organic about 48 GB/day new parts (before merges); permanent 7.2 GB/day | 05, 07 |
| LaserStream billing | 12 credits/MB | 2.96 credits/MB (19.446 M / 6.576 M MB) | N8 |
| Redis stance | mirror moved off Redis in the target; Redis is `redis-rt` only | mirror still in Redis and is the cliff | 06 |
| Peak factor | 5x assumed 1-min | Measured 5-min: max/mean 2.0 (872/437), hourly 2.5 (peak/trough) | 05 §1.1 |

**Retire**
- "The platform part of the cost is nearly flat from 1 to 25 chains" (§4.3): true only for chains whose state is small and parked; it is not true of the current Solana state model.
- The Event Hubs / broker cost lines and the S2-S5 25-chain scenario set as near-term planning inputs: a broker is not chosen (docs 15/17); the numbers stay as a long-range sketch only.
- The 5x peak factor and the "ClickHouse 4.5 GiB/day" class-A line.
- ADR-012 "Triggers already fired" list as a status: T1 no longer fires; T17 is recorded for the old Robinhood lane only.
- Rev 2's statement that Helius is 134% of plan as a current fact (it is 132% projected, with a different composition).

## 14. Findings

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-16-01 | P1 | Open [Projected] | Four capacity cliffs have dates: Redis full 10-31 12:20Z to 11-01 14:15Z, ClickHouse local disk 11-01 17:50Z (90% at 02:00Z) while the `wallet_tracker` burst runs, Helius 11-06 17:20Z (needs -55% RPC credits), indexer memory 1.08 GB headroom at the flood peak | `cliffs.csv`; §3; 05, 06, 07; N6-N8 |
| PA-16-02 | P1 | Open [Modelled] | ClickHouse CPU is the first traffic-driven limit: p99 3.10 and max 3.77 of 4 cores today; saturation at 1.3-1.4x the Solana load, before the indexer (2.8x/3.6x) | N1-N3; §4.2, §12.2 |
| PA-16-03 | P1 | Open [Modelled] | The Redis registry mirror (4.62 KB/card, 2.77 GB) makes a second Solana-like chain impossible on the shared instance and puts 59% of the remaining 0.59 GB headroom behind a Robinhood-like chain | 06 PA-06-01; §3.2, §6 |
| PA-16-04 | P1 | Open [Modelled] | One indexer process cannot hold two Solana-like chains: 36.2 GB RSS vs a 21.5 GB limit; the constraint is memory, not CPU (5.28 cores pessimistic) | 03 §7; 14 §2.5; `scenarios.csv` S3 |
| PA-16-05 | P2 | Open [Modelled] | Shared-lane spike: a 3x-peak Solana spike gives every chain 625-1,301 s of head-of-line lag after 30 min and 15-35 min to drain; process isolation confines it to the spiking chain but does not shorten it | 03 PA-03-02; 14; `spike_shared.csv` |
| PA-16-06 | P2 | Open [Modelled] | Recovery arithmetic: 1 h outage 24-34 min at the mean (48-79 min from peak-hour arrival); 6 h outage 2.4-3.4 h (4.8-7.9 h from peak); depends on an anchored boot for replay and on drain rates never measured above 872 frames/s | `recovery.csv`; 02 PA-02-01, PA-02-06; 14 E1 |
| PA-16-07 | P2 | Open [Modelled] | Cost per chain: Robinhood-like about $20/month on shared stores, $149-284 isolated; Solana-like about $0.95 k; provider contracts Unknown; baseline $2.9k infra-only, README $3.8k unreconciled | §10; 05 PA-05-17 |
| PA-16-08 | P2 | Open [Modelled] | WS egress is the first money line on the user axis: $12.5 per concurrent session-month, 92% uncompressed pulse; $1.25 k at 100 sessions, $12.5 k at 1,000 | 05 §4.3; 08 PA-08-11; §10.4 |
| PA-16-09 | P2 | Open [Modelled] | A 10x Solana is a different architecture: 6 indexer processes, 22 ClickHouse p99 cores, Redis main thread 1.2, botd 2.05x its node; about $12.2k/month; none partitionable on the current singletons | §7; `costs.csv` |
| PA-16-10 | P2 | Open | The chain-count-independent part of recovery is the replay anchor: prod resumes `from_slot` only on an anchored boot, so a 6 h outage is either a 2-3 h replay or a skipped band refilled into ClickHouse only | 02 PA-02-01; §8 |
| PA-16-11 | P3 | Open | Rev 2 baseline needs nine corrections and its flat-cost-to-25-chains claim is retired; its own trade-row rate (469/s) disagrees with its rows/day (225-248/s) | §13; rev 2 §1.1 |
| PA-16-12 | P3 | Open | Postgres is tail-bound, not throughput-bound: st-api needs 0.6 busy connections on average against 20 server connections; the first PG limit is one 120 s statement, not request rate | §4.5; 10 PA-10-01; 07 PA-07-06 |
| PA-16-13 | P3 | Open | Model uncertainty is concentrated in ten assumptions (§11); the ClickHouse CPU split and the unrun ceiling experiment E1 can each change a first-bottleneck call | §11 |

## Measurements not available (and the safe way to collect each)

| Needed | Why not available | Safe way |
|---|---|---|
| ClickHouse CPU by query lane / by background job | `ProfileEvents` split not pulled; CPU is pod-level only | `SELECT lane, sum(ProfileEvents['OSCPUVirtualTimeMicroseconds']) FROM system.query_log` in-pod, 24 h, SELECT only |
| Drain rate above 872 frames/s | prod never ran above it | doc 14 E1 on ft-1 with a tee recording |
| Provider replay speed and anchor rate | not logged as a rate | `resume_subscribes{from_slot}` vs `{disabled}` counters over 30 d; a staged reconnect on staging is unsafe (staging shares the cluster, 12 PA-12-05), use the lab cluster |
| Redis bytes per channel/client | no app counter; exec denied in some audits | `CLIENT LIST` `tot-net-in/out` sampled 3x at 60 s |
| Robinhood October rate and CPU | all figures are 2026-09-14 | re-measure ft-1 (read-only) or Alchemy log rate for the 4663 chain |
| Helius plan fee and overage | not exposed by the usage API | invoice / billing console |
| Azure by node pool and meter | API returns resource groups | `az consumption usage` by VMSS tag |
| End of `wallet_tracker` backfill | not visible in ClickHouse | walker `watermarks` + owner |
| CH memory saturation | working set includes page cache | `system.asynchronous_metrics` `MemoryResident`, `MemoryTracking` sampled hourly |
| Bytes per card | process-wide heap counters only | doc 14 E5 |

## Unresolved questions

1. When does the `wallet_tracker` walker finish? It decides whether the disk date is 11-01 or December (3.1 / 3.2 cases).
2. Is the Redis growth (0.21-0.34 GB/day) the mirror, the `botd:watching` keys (16 MB/s per 06) or caches? A split changes which headroom action matters.
3. What is the October Robinhood trade rate, and does the product intend trading (writes) on it? Writes add botd and signing load not modelled here (11 Part C).
4. What are the real Azure list prices for the SKUs in the pools, and what are the four unknown node SKUs (`obsd4`, `labdchpool`, `stagingarm`, `stgdata`)?
5. Which shape does the next real chain have: Solana-like (stress S3) or class B (S3b)? The cost per chain differs by 4x.
6. Is the ClickHouse CPU p99 of 3.1 cores caused by the `wallet_tracker` backfill (started 10-11, not in rev 2)? If so the m* for CH CPU is much higher once it ends.

## Reproducible commands/queries (read-only)

```
# recompute every Modelled number (pure arithmetic, no network)
python3 architect/platform-audit-2026-10/evidence/16-capacity/model.py
# new telemetry (MCP prom_query, instant; PromQL in evidence/16-capacity/prom-queries.md)
quantile_over_time(0.99,(sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",pod="clickhouse-0",container="clickhouse"}[5m])))[72h:5m] @ 1793295000)   # expect ~3.10
kubelet_volume_stats_used_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"}                                                                          # 597e9 at 18:35Z 10-29
redis_memory_used_bytes{namespace="trenchers"}                                                                                                                # 3.39e9
helius_usage (MCP)                                                                                                                                              # daysToExhaustion 7.95
# the cliff clock: re-run the last three and recompute days = free / slope
```

Files written: `/home/anand/TrenchersAI/architect/platform-audit-2026-10/16-capacity-and-cost.md` and `/home/anand/TrenchersAI/architect/platform-audit-2026-10/evidence/16-capacity/{inputs,assumptions,scenarios,costs,recovery,spike_shared,cliffs}.csv`, `prom-queries.md`, `model.py`.
