# Working arithmetic for doc 14 (all [Modelled]; inputs cite docs 02-05)

Inputs (measured): lane updates/s 261/126/128/86 (sum 601; doc 03 s8.1 says 602), mean cost ms 1.31/0.79/0.94/0.87, tx classes 399+117+17 = 533 tx/s
(16:04-17:04Z 2026-10-29); frames 437.4/s mean, 690/s peak hour, 872/s 5-min max (doc 05 s1.1); CPU 2.515 cores mean, 5.75 ms/frame, 4.00 ms/frame
peak hour (doc 05 s2.1); limits 7 CPU, 6 ingest workers (doc 03 s1.1).

| Step | Arithmetic | Result |
|---|---|---|
| Handler busy per lane (cores) | 261*1.31, 126*0.79, 128*0.94, 86*0.87 (ms/s) | 0.342 / 0.100 / 0.120 / 0.075 = 0.637 |
| Mean handler cost | 0.637 core / 601 updates/s | 1.059 ms/update |
| Lane ceilings (updates/s) | 1000 / cost | 763 / 1266 / 1064 / 1149 |
| Headroom before each lane saturates (same mix) | ceiling / current | 2.92x / 10.0x / 8.3x / 13.4x |
| Lane-0 share of updates | 261/601 | 0.434 |
| Mix-limited total ceiling | 763 / 0.434 | 1,757 updates/s |
| updates per tx | 602/533 | 1.129 |
| Mix-limited ceiling in tx (=frames) | 1,757 / 1.129 | 1,556 frames/s (3.56x mean, 2.25x peak hour, 1.78x 5-min max) |
| Balanced 4 lanes | 4 * 1000/1.059 | 3,776 updates/s = 3,345 frames/s |
| Process CPU envelope | 7 cores / (4.00 ms .. 5.75 ms) | 1,750 .. 1,217 frames/s |
| 3x mean | 3*437.4 = 1,312 fps; *1.129 = 1,482 up/s; lane 0 0.434*1,482 | 644 up/s = 84% of 763; CPU 5.2 .. 7.5 cores |
| 3x peak hour | 3*690 = 2,070 fps; 2,338 up/s; lane 0 | 1,015 up/s = 133% of 763; CPU 8.3 .. 11.9 cores |
| Lag growth, 3x peak, lane-bound | (2,070-1,556)/1,556 | 0.33 s of lag per s of burst |
| Lag growth, 3x peak, CPU-bound | (2,070-1,750)/1,750 .. (2,070-1,217)/1,217 | 0.18 .. 0.70 s per s |
| Catch-up after 268.8 s freeze (10-28) | backlog 437.4*268.8 = 117.6k frames; drain = cap - 437.4 | lane-0 bound 105 s; balanced 40 s; CPU-bound 90 .. 150 s |
| Room frames produced | (55.3+89.2+77.0+37.3) M / 259,200 s | 998 /s = 54% of 1,832 events/s produced; 3.96 per registry fill (252/s) |
| Events produced / published per s | 474.78 M, 390.67 M / 259,200 | 1,832 / 1,507 |
| CPU per registry fill | 2.52 cores / 249 fills/s | 10.1 ms (all-in); handler 1.06 ms = 10% |
| Cards with a 24 h ring | 73,169 / 600,158 | 12.2% (proxy for "active"; Inferred) |
| Parked-card saving, card share s of 15.2 KB | 527k * (s*15.2 KB - 1.35 KB) | s=0.4: 2.5 GB; 0.6: 4.1 GB; 1.0: 7.3 GB live; x1.77 retention = 4.4 / 7.2 / 12.9 GB RSS upper bound |
| Per-active-token fill rate | 252 fills/s / 73,169 | 0.0034 /s mean |
| Provider bytes per venue tx | 1.217 TB / 145.1 M | 8.39 KB (overlap-consistent ratio) |
| Lane queues full | 4 * 4096 * 8.39 KB | 137 MB wire-size (decoded protobuf larger; Hypothesis) |
| Replay credit cost, 1 h | 19.4 M credits / 6,576 GB = 2,950 credits/GB; 1 h = 446/24 = 18.6 GB | ~55 k credits (0.04% of 130 M cycle) |
