# Cost model for doc 15 (all [Modelled]; list-price assumptions, not quotes)

Nothing here was priced from the Azure API. The only measured cost inputs are doc 05 section 4.8 (Azure MTD $5,308.82 through 10-28; infra-only excluding GitHub and Foundry $2.8k/month; seven-day mean $147.2/day = $4.4k/month with GitHub and Foundry; the README's $3.8k/month `ops_overview` figure is not reproduced, PA-05-17) and doc 01 (three D4pls_v6 nodes at $108-126/month each, from `architect/apparm.md`, [Inferred]).

## Price assumptions (A-n), Germany West Central, pay-as-you-go list, no reservation, no credits
| ID | Item | Assumed $/month | Basis |
|---|---|---|---|
| A-1 | D4ps_v6 (4 vCPU, 16 GiB, arm64) | 130 | doc 01 D4pls_v6 range $108-126 plus a margin for 2x memory; verify in the pricing calculator |
| A-2 | D8ps_v6 | 260 | 2 x A-1 (linear); live `dataarm8` |
| A-3 | D16ps_v6 | 520 | 4 x A-1 (linear) |
| A-4 | E4ps_v6 (4 vCPU, 32 GiB) | 175 | between A-1 and A-2; live `chpoole4` |
| A-5 | Premium SSD P30, 1 TiB | 135 | list price recalled, not looked up |
| A-6 | Blob hot / cool | 0.02 / 0.01 per GB-month | list price recalled; operations and egress ignored |
| A-7 | Event Hubs Standard | 150-250 total | ADR-004 range ($120-250 at S1-S2), rescaled upward for 7-9 TU |
| A-8 | Event Hubs Premium | 975 per PU | ADR-004 |
| A-9 | Self-hosted Redpanda, 3 brokers | 3 x A-1 + 3 x 20 disk = 450 | ADR-004 fallback; excludes operator time |

## Per-option deltas against today's run-rate
Unit: $/month added. "R1" = Solana at today's traffic + Robinhood (one extra chain). "R2" = R1 + Solana at 3x the peak hour (2,070 frames/s, 4.73x the 72 h mean), which needs 8.3-11.9 cores of indexer work (doc 14 2.3) and so a 16-vCPU node (A-3 minus A-2 = +260) in A, B and D; C spreads the same cores over K=2 state processes (2 x D8 = +260, A-2 for the second one).

| Item | A | B | C | D | Arithmetic |
|---|---:|---:|---:|---:|---|
| Robinhood indexer process on its own node (ft-1 measured 1.19 cores / 5.9 GiB incl. its CH, doc 11 B6.1) | 130 | 130 | 130 | 130 | A-1 |
| Redis registry mirror moved off the bus Redis (doc 06 option 2): co-locate on `dataarm8` (54% mem requests of 30.5 GiB) or own node | 0-130 | 0-130 | 0 (mirror removed by PVC checkpoint, ADR-011) | 0-130 | 0 or A-1 |
| Warm state standby (permanent, tails the log) | - | - | 260 | - | A-2; today the standby exists only during handover |
| Broker | - | - | 150-250 (Standard) or 975 (Premium) | - | A-7 / A-8 |
| Raw spool (ADR-013), 446 GB/day (doc 05 4.8 Helius LaserStream transfer) x 7 d hot + 23 d cool | - | - | 55-165 | - | hot 3.12 TB x 20 = 62; cool 10.26 TB x 10 = 103; total 165 uncompressed; /3 if 3x compression (Hypothesis) = 55 |
| Extra stateless nodes for sink / state-split pods (`apparm` memory limits are 254-299% of allocatable, doc 01) | - | - | 130 | - | A-1 |
| **R1 total** | **130-260** | **130-260** | **725-935** (Standard); **1,550-1,660** (Premium) | **130-260** | sums |
| R2 uplift | +260 | +260 | +260 (second state process) +50-100 (7-9 TU instead of 2) | +260 (only if E1 shows CPU-bound) | R2 CPU 8.3-11.9 cores |
| **R2 total** | **390-520** | **390-520** | **1,035-1,295** (Standard) | **130-520** | |
| Optional, C only: ClickHouse second replica + 3 Keeper (ADR-005) | - | - | 440 | - | A-4 + A-5 + 130 for Keeper pods = 440 |

Percentages of the run-rate. Three denominators, because the run-rate is itself uncertain (PA-05-17): $2.8k (infra only), $3.8k (README), $4.4k (7-day mean incl. GitHub and Foundry).
| $ delta | of 2.8k | of 3.8k | of 4.4k |
|---:|---:|---:|---:|
| 130 | 4.6% | 3.4% | 3.0% |
| 260 | 9.3% | 6.8% | 5.9% |
| 520 | 18.6% | 13.7% | 11.8% |
| 935 | 33.4% | 24.6% | 21.2% |
| 1,295 | 46.3% | 34.1% | 29.4% |
| 1,660 | 59.3% | 43.7% | 37.7% |
| 2,100 | 75.0% | 55.3% | 47.7% |

## Common to every option (not an option cost)
ClickHouse backup to a separate account (902 GiB: cool Blob at A-6 = about $9-18/month plus restore drills), moving `wallet_tracker` (207 GiB, +150 GB/day) off the trading volume (A-4 + A-5 = 310, shared with the EVM family DB if chosen), Postgres compute step and pool budgets (price unknown, Supabase), Redis authentication. These come from docs 06/07 and are required by any option; they are listed in doc 15 section 3 so they are not charged to a processing model.

## Not modelled
Engineer time (the 2026-09 review estimated 60-90 engineer-weeks for the whole rev-2 programme, an [Inference] by that reviewer, not re-derived); provider contracts (Helius is 83% RPC credits, doc 05; the Robinhood provider price is [Unknown], doc 11 PA-11-12); egress; Azure credits and reservation status.
