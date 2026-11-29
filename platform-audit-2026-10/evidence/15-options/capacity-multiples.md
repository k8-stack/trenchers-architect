# Capacity multiples used in doc 15 (all [Modelled]; inputs from doc 05 baseline and doc 14 section 2)

Reference: 72 h mean 437.4 frames/s (F1), peak hour 690/s, trough 273/s, 5-minute max 872/s. Peak hour = 1.58x mean; R2 = 3 x peak hour = 2,070/s = 4.73x mean.

| Bound | frames/s | x mean | x peak hour | Source / arithmetic |
|---|---:|---:|---:|---|
| Lane 0, current mix | 1,556 | 3.56 | 2.26 | doc 14 2.1 (763/s / 0.434 share / 1.129 updates per tx) |
| Lanes balanced (2a) | 3,345 | 7.65 | 4.85 | doc 14 2.1 (4 x 944 / 1.129) |
| Lanes balanced at 80% | 2,700 | 6.17 | 3.91 | doc 14 2.1 |
| Process CPU, 7 cores, 5.75 ms/frame | 1,217 | 2.78 | 1.76 | 7 / 0.00575 |
| Process CPU, 7 cores, 4.00 ms/frame | 1,750 | 4.00 | 2.54 | 7 / 0.004 |
| 13 usable cores (16-vCPU node, Redis and sweeps taking 2.8 of 15.8 allocatable), 5.75 ms | 2,261 | 5.17 | 3.28 | 13 / 0.00575 |
| 13 usable cores, 4.00 ms | 3,250 | 7.43 | 4.71 | 13 / 0.004 |
| 15 cores, 5.75 / 4.00 ms | 2,609 / 3,750 | 5.96 / 8.57 | 3.78 / 5.43 | |
| R2 demand | 2,070 | 4.73 | 3.00 | 3 x 690; needs 8.3 cores at 4.00 ms, 11.9 at 5.75 ms |

Assumptions: CPU scales linearly with frames (it does not exactly: sweeps and snapshots are time-driven, doc 14 2.2), marginal CPU per frame is between 1.2 ms (handler only) and 5.75 ms (E1 unrun), 13 usable cores is a judgement.

Robinhood in frame-equivalents (doc 11 B6.1: 7% of Solana trade rows, September, stale): 0.07 x 437 = 31 fe/s now; 0.07 x 2,070 = 145 fe/s at R2; sensitivity chain #3 at 30%: 131 fe/s now, 621 fe/s at R2. Equal per-event cost is a Judgement (EVM needs receipt fetch per block, doc 11 B1.1, so the cost per row differs in kind). Rows: 237 rows/s / 437 frames/s = 0.542 rows per frame; 7% => 16.6 rows/s now.

Other stores at R2 (linear scaling, upper bound): Redis input 27.76 MB/s x 4.73 = 131 MB/s (output 67 MB/s) [Hypothesis that this nears one Redis thread's network limit; per-channel bytes are Unknown, doc 05 4.1]; `pulse.trades` 4.04 GiB/day x 4.73 = 19.1 GiB/day, a 60-day hot window = 1.12 TB against a 1.08 TB local disk; organic new parts 48 GB/day x 4.73 = 227 GB/day; indexer cards: Robinhood at 100k tokens = 1.52 GB live / 2.69 GB RSS at 15.2 KB/card and 1.77x (doc 14 F14), against 16.1 of 20 GiB used today.

Event Hubs sizing (ADR-004 figures, stale 09-14): 1.32 MB/s peak canonical x 4.73 = 6.2 MB/s => 7 TU at 1 MB/s per TU on Standard; quota 10 hubs per namespace / 4 topics per chain = 2 chains per namespace (not re-verified against current Azure limits).
