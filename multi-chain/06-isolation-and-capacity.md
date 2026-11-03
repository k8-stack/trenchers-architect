# 06 — Isolation levels, blast radius and capacity per chain

Source: audit doc 11 B6, doc 12 §5, doc 15 §4, doc 16 §2.3/§4/§5/§6/§10.3, doc 17 §7–§9, ADR-020. All
capacity numbers are **[Modelled]** over measured inputs unless marked; production has never run above 872
frames/s (5-min max), so ceilings are not capacity. Robinhood's own rate (15 trades/s, 0.123 core, 381 MB)
is the 2026-09-14 ft-1 measurement, **stale** (X1 refreshes it).

## 1. The principle

**A processing model does not set cross-chain blast radius; the shared stores do** (doc 15 §4). Of the 32
failure rows a second chain widens, process-per-chain + chain-first identity + per-chain provider budgets
remove **12**; **20 remain in shared stores** and are Phase 0/1 items fixed once for all chains. Raw volume
does not decide: Robinhood ≈ 7 % of Solana's trade rows (Sept) = 31 frame-equivalents/s of 437/s. Failure
domain and ClickHouse/Redis headroom decide.

## 2. The isolation dial (ADR-020)

| Level | What is per chain | What is shared | Marginal infra / month (Modelled, list prices ±25 %) | Rows removed | Status |
|---|---|---|---|---|---|
| **I0** | nothing: one process, `chain` as a column | everything | ≈ $20 (Robinhood-like) | 0 of 32 | rejected: a Solana OOM takes Robinhood down; 100 k Robinhood tokens ≈ +2.7 GB in a pod with 3.9 GiB headroom |
| **I1 (default)** | `st-indexerd` process (own heap, recv task, lanes, DDL writer, leader lease + warm standby), provider budget + breaker, family database `pulse_evm` on CH B, chain-first keys in new tables, `{chain}:` prefix on channels/keys, `chain` column in Postgres | Postgres pool, Redis bus, CH A (trading), CH B (wallet_tracker + pulse_evm), ws-server, edge, secrets | **$135–149** (D4 node + share of CH B, which `wallet_tracker` needs anyway) | 12 of 32 | **adopted** |
| **I2** | + own Redis, own ClickHouse server, own ws pods | Postgres, edge, secrets, provider | ≈ +$390 per chain over I1 ($284 with own Redis alone) | 13 more (leaves 7: FM-IN-10, BX-08, BX-13, BX-15, SO-01, SO-03, SO-09) | **trigger-gated on T-chain**: ≥ 4 chains, any chain > 50 % of Solana's rate, or a cross-chain incident |

Memory, not CPU, decides how many chains one process can hold: one Solana-like chain is 16.1 GB RSS in a
20 GiB pod and 2.77 GB of Redis mirror; a second Solana-like chain cannot share the process (36.2 GB vs the
21.5 GB limit) or the Redis instance (3.39 + 2.77 vs 3.985 GB). A Robinhood-like chain is ≈ 2 GB RSS and
0.35 GB of mirror (59 % of the 0.59 GB Redis headroom left on 10-29 — which is why the mirror must leave the
bus instance, R-03, before any chain is added).

## 3. The 20 rows that stay in shared planes at I1, and the one fix for each

| # | FM row | Plane | Fix (same under every architecture option) | I2 would |
|---|---|---|---|---|
| 1 | FM-IN-10 single provider per chain, no EVM failover | provider | second endpoint/vendor per chain; breaker (R-35, ADR-036) | – |
| 2 | FM-IX-15 shared CH concurrency and RPC budgets | CH, RPC | lane users/profiles bound (R-14, ADR-033) | remove CH half |
| 3 | FM-BX-08 persist-after-land | PG pool | transactional record + durable intent (R-07) | – |
| 4 | FM-BX-13 more bots on the 20-connection pool | PG pool | per-service budgets (R-05, ADR-034) | – |
| 5 | FM-BX-15 second botd replica double-runs | manifest | Postgres lease (R-06/R-07) | – |
| 6 | FM-PS-01 CH disk full | CH disk | tenant move, PVC, retention (R-01, R-15) | per-chain disk |
| 7 | FM-PS-02 no CH backup | CH | backup + restore drill (R-02) | – |
| 8 | FM-PS-03 one writer path | CH | S2 writer decoupled (R-22) | per-chain writer |
| 9 | FM-PS-04 MV fan-out parts | CH | fan-out and part-rate reduction (R-14) | separate server |
| 10 | FM-PS-05 shared user and slot cap | CH | lane users (R-14) | separate server |
| 11 | FM-PS-06 shared memory budget | CH | manifest/live drift fixed, `max_server_memory` (PA-07-12) | separate server |
| 12 | FM-RM-01 Redis full | Redis | mirror out, cold-prune (R-03) | separate Redis |
| 13 | FM-RM-02 `swap:idem` fails open | Redis | fail closed, then Postgres authority (R-06) | – (authority, not capacity) |
| 14 | FM-RM-03 restart without AOF | Redis | nothing durable left in Redis (R-06) | separate Redis |
| 15 | FM-RM-08 registry flush and hot-key rewrite | Redis | mirror isolation (R-03) | separate Redis |
| 16 | FM-RM-09 Redis unauthenticated | Redis | ACL users + NetworkPolicy (R-04, ADR-035) | – |
| 17 | FM-SO-01 candle flood / over-tight edge rule | edge | per-route budgets, origin shedding; never a tight per-IP rule (R-13) | – |
| 18 | FM-SO-03 one 89-key Secret | secrets | split per service; EVM keys in their own Secret (R-12) | – |
| 19 | FM-SO-09 alerts have no chain label | monitoring | `chain` on every metric and alert (R-16) | – |
| 20 | FM-WS-05 every pod receives the whole firehose | WS | publisher-side per-bucket routing (R-23) | per-chain ws pods |

This is why the Phase 0/1 list, not the indexer redesign, is the isolation program.

## 4. The five cascades and where a chain boundary cuts them (doc 12 §4)

(1) Redis full → money guards off: cut by R-03 then R-06, chain-independent. (2) CH disk full → drops →
healers writing the same full store: cut by R-01/R-15/R-22; CH B gives the EVM database its own disk. (3)
restart → catch-up → lane saturation → stale signals: shortened by R-22/R-19/R-20 and the botd I5 age gate;
**a process per chain confines it to the restarting chain**. (4) pool collapse → auth → money routes: cut by
R-05 before R-06. (5) deploy skew → botd crash loop: R-09.

## 5. Capacity scenarios with Robinhood (doc 16; F = Solana-frame-equivalents/s, T = trade rows/s)

| Scenario | F / T | Idx cores (5.75 / 4.00 ms) | Largest process RSS | CH CPU p99 (util of 4) | Redis mem util | First traffic-driven bottleneck |
|---|---|---|---|---|---|---|
| S0 Solana mean | 437 / 237 | 2.52 / 1.75 | 16.1 GB | 3.10 (0.77) | 0.85 | ClickHouse CPU (m* 1.29–1.43); Helius already 1.30 of daily budget |
| **S2 Sol + Robinhood, shared** | 465 / 252 | 2.64 / 1.87 | 18.1 GB | 3.23 (0.81) | **0.94** | Redis memory if the mirror stays on the bus; CH 0.81 |
| **S2 isolated (I1)** | 465 / 252 | 2.64 / 1.87 | 16.1 GB | 3.23 (0.81) | 0.85 | ClickHouse CPU |
| S3b + class-B EVM #3 + Robinhood-like #4, shared | 602 / 327 | 3.39 / 2.43 | 28.1 GB (> limit) | 3.89 (0.97–1.07) | 1.37 | Redis memory, then CH CPU |
| S3b isolated | 602 / 327 | per process | 16.1 GB | 3.89 (0.97–1.07) | per instance | ClickHouse CPU |
| S3 Solana-like #3, shared | 930 / 505 | 2 processes needed | 36.2 GB (> 21.5 GB limit) | 5.45 (1.36–1.65) | 6.5 GB vs 3.985 | indexer memory and Redis the moment chain #3 is stateful |
| S5b Robinhood ×10 (150 trades/s) + Solana mean | 714 | 3.75 / 2.98 | RH process 1.23 cores | 4.42 (1.11–1.26) | 0.94 | Redis memory, then CH CPU; **harmless to the indexer** (lane 0 0.46, CPU 0.59) |

Spike coupling (doc 16 §5): a 3× peak-hour Solana spike (2,069 frames/s) on a **shared** process gives every
chain 625–1,301 s of head-of-line lag after 30 min; **isolated**, Solana sees the same lag and Robinhood
sees none. Cost of that isolation: one node (~$135). No scenario with a second busy chain fits without a
ClickHouse change — ClickHouse is the same instance in every variant and is at 0.97–1.07× in S3b before any
tuning (hence R-14/R-15 precede Phase 3).

## 6. Cost per chain (doc 16 §10.3, Modelled monthly, provider contracts excluded and [Unknown])

| Chain type | Design | Node | Redis | CH | Storage + egress | Total |
|---|---|---|---|---|---|---|
| Robinhood-like (15 trades/s) | shared stores, process on an existing node | ~$6 | 0.35 GB of mirror | 6.3 % of write load | $3 + $11 | **≈ $20** |
| Robinhood-like | **I1**: own D4 node, shared stores, share of CH B | $135 | – | shared | $14 | **$135–149** |
| Robinhood-like | isolated with own small Redis | $135 | $135 | shared | $14 | $284 |
| Class-B EVM (0.25×) + Robinhood-like #4 | shared | 0 | $135 (mirrors force a second instance) | 0 | $83 | $218 for both |
| Solana-like | needs partitioning; node + CH node/disk + Redis + egress | $270 | $135 | $325 | ~$48 + $170 | **≈ $0.95 k** |

Rev 2's "nearly flat cost from 1 to 25 chains" is **retired** for Solana-like chains (state lives in process
RSS and the Redis mirror, both linear) and **holds** for Robinhood-like chains (tens of dollars on shared
stores). The real marginal cost of a chain is operational: a pod, alerts, dashboards, runbooks, on-call
surface, and the provider contract.

## 7. Per-chain isolation mechanisms at I1 (what each chain gets)

- its own `st-indexerd` process: heap, receive task, partitions, DDL writer, leader lease + warm standby, boot cache budget;
- its own provider budget and breaker; a second endpoint before exposure; the status oracle never shares credits with backfills (ADR-036);
- chain-first keys in its own tables (`pulse_evm.*`), prefixed channels and keys, `chain` on every metric and alert;
- per-chain WS room budgets (`max_rooms_per_session`, warm-room cap) so a hot Robinhood room cannot starve Solana frames (ADR-032 d6);
- per-chain ClickHouse lane user / quota on CH B (ADR-033 d3 extended);
- EVM keys in their own Secret (ADR-035 d3);
- a registry entry with `enabled`; disabling it stops the process and leaves Solana untouched.

Acceptance (ADR-020): a synthetic Robinhood failure in the lab cluster (OOM, provider stall, reorg) leaves
Solana ingest lag unchanged and fires no Solana alert; exhausting one chain's provider budget does not touch
the other's healers.
