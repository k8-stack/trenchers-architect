# 14 — Indexer processing-model alternatives

Status: DRAFT · Date: 2026-10-29 · Author: stream 14 (wave 2, brief PHASE 1B "compare viable alternatives") ·
Sources: backend `st-wt-audit-main` @ `d0dc05d9a` (prod `5a5c9f8a6`; docs 03/04 verified the delta does not touch the indexer), the wave-1
documents `02`, `03`, `04`, `05` of this package (their finding IDs are cited, their numbers are not re-measured), and the prior proposals
`architect/data-platform/ingestion-architecture.md`, `adr/ADR-011-state-builder-persistence.md`, `adr/ADR-017-hot-lane.md`,
`adr/ADR-004-streaming-architecture.md`. Working arithmetic: `evidence/14-alternatives/model.md`.

Nothing was compiled, run, queried or benchmarked for this document. Every number is either copied from a wave-1 document (doc + section or
finding ID given) or derived from those numbers by arithmetic shown in section 2 and in `model.md`, and then labelled **[Modelled]**.
No broker, storage engine or database is chosen here; that is docs 15-17.

## Summary

1. **The measured problem is recovery and catch-up shaped, not steady-throughput shaped.** The pod averages 2.52 of 7 cores with no CPU
   throttling (05 §2.1), the lane queues were empty until 10-26, and the 59,001 saturation events and 117-296 s p99 lag of 10-27/28 coincide
   with 7+ restarts, not with organic traffic (PA-03-02). 17 indexerd pods ran in 72 h (05 §4.4); boot is 227 s; 6 of 24 handovers froze for
   more than 18 s (PA-03-11, PA-03-13). Any alternative is judged first on how it behaves after a freeze.
2. **Lane 0 and the whole-process CPU envelope are almost the same number, so fixing lane 0 alone is not enough.** [Modelled] Lane 0 caps the
   design at about 1,556 frames/s (3.6x the 72 h mean, 2.25x the peak hour) because it carries 43% of updates at 1.31 ms. The process CPU
   envelope is 1,217-1,750 frames/s (7 cores at 5.75 or 4.00 ms per frame). Balancing the lanes lifts the lane bound to about 3,345 frames/s
   but the process then hits the CPU envelope first, unless per-frame cost falls. The marginal cost per frame (handler is only 1.06 ms of the
   4.0-5.75 ms) is the single most decisive unmeasured number (experiment E1).
3. **A 3x burst of the 72 h mean is survivable today; a 3x burst of the peak hour is not.** [Modelled] 3x mean = 1,312 frames/s puts lane 0 at
   84% and the CPU at 5.2-7.5 cores. 3x peak hour = 2,070 frames/s overloads lane 0 (133%) and the CPU (8.3-11.9 cores); lag then grows at
   0.18-0.70 s per second of burst, and today the whole socket stalls, not just the slow part.
4. **One hot token alone is unlikely to saturate a lane; the real hot-token damage path is the publication stage and lane-0 router traffic.**
   [Modelled] A lane has 500-1,140 updates/s of headroom, about the whole system's current rate. But the shared 16,384 broadcast buffer lags
   (5.14 M drops in 7 d, PA-04-08) and a hot token inside router-wrapped transactions lands on lane 0 (headroom 502/s).
5. **Memory is where a different state model pays most.** Only 73,169 of 600,158 cards (12.2%) have a 24 h trade ring (03 §4.1); all 600k
   cost the same ~15.2 KB upper bound (PA-03-04). A parked (compact) state for inactive cards could free 2.5-7.3 GB of live heap
   (4.4-12.9 GB RSS at the measured 1.77 retention) **[Modelled upper bound; depends on an unmeasured bytes-per-card split, E5]**. It does
   not need actors to get that.
6. **The per-mint ordering contract is already broken by the router (8,792 multi-mint out-of-order fills in 7 d, PA-03-15).** Whatever is
   chosen must state a multi-mint rule; only "decompose a multi-mint transaction into per-mint events before partitioning" keeps per-mint
   order, and it needs the parse stage to be separable from state, which it is not today (03 §5.2: parse arms consult registry maps).
7. **Ranking (section 9):** (2) incremental fixes first, in a fixed order; (6) hybrid with explicit stage boundaries as the target shape,
   built on (3) a keyed partition pool plus a tiered card store; (5) a durable event log only as a later step gated on a determinism test (E9);
   (4) actor-per-token is not recommended as the general model (its benefit is parking, which is separable); (1) as-is is not acceptable
   because the catch-up tail is measured.
8. **Prior proposals:** ADR-011's direction (local checkpoint + cursor + warm standby) is confirmed, several of its context claims are stale
   (resume and standby exist now), and its 60 s boot target is far from 227 s with the dominant boot component unmeasured. ADR-017's hot
   lane premise (in-process hops are milliseconds) is confirmed by 02 §9 numbers. ingestion-architecture §5.2 Q3 (lane 0 for multi-token)
   is refuted: it copies the measured bottleneck.

## Scope and method

In scope: the processing model between provider frames and the four consumers of state (card store, ClickHouse writer, Redis publishers,
rooms/board), as the brief's PHASE 1B asks. Out of scope: the provider (02), CH/Redis/Postgres design (06, 07, 15-17), the WS tier (08).

Method: take the measured per-unit costs from docs 03-05, compute ceilings and sensitivities, compare six candidates on the brief's twelve
criteria, and name the experiment that would settle each quantity the arithmetic cannot. The six candidates are those in the task brief
(numbered 1-6 below). Candidate 2 is a bundle of five separable fixes and is evaluated both as a bundle and per fix.

Evidence labels follow CONVENTIONS §3. **[Verified]** here means "verified by the cited wave-1 document at the cited section"; this stream did
not re-read the code, except where it says so. **[Modelled]** is a new label for this document only: a derived number whose inputs are
[Verified] and whose assumptions are stated. It is weaker than [Verified] and stronger than [Hypothesis]; it is not a measurement.

## 1. Fact base (everything the arithmetic uses)

| ID | Fact | Value | Source |
|---|---|---|---|
| F1 | Stream-A frames/s, 72 h: mean / p50 / p95 / p99 / 5-min max | 437 / 423 / 662 / 764 / 872 | 05 §1.1 |
| F2 | Peak hour (10-27 19:41-20:41Z) / trough hour | 690 frames/s / 273 frames/s | 05 §1.1 |
| F3 | Handler updates/s by lane (16:04-17:04Z 10-29) | 261 / 126 / 128 / 86 = 602 | 03 §8.1 |
| F4 | Mean handler cost by lane, ms/update | 1.31 / 0.79 / 0.94 / 0.87 | 03 §8.1 |
| F5 | tx classes per s | single_mint 399, multi_mint 117, no_mint 17 (533 tx/s) | 03 §8.1 |
| F6 | Lane 0 7-day peak / mean | 0.96 core / 0.18 core | 03 summary 2 |
| F7 | Pod CPU mean / p99 / max; limit | 2.52 / 3.70 / 4.14 cores; 7 | 05 §2.1 |
| F8 | CPU per frame: 72 h / peak hour / flood window | 5.75 / 4.00 / 7.38 ms (boot work inflates the first and third) | 05 §2.1 |
| F9 | CFS throttling | 6.6e-5 of periods; 1.65 s in 72 h | 05 §2.1 |
| F10 | Ingest runtime workers / read / board | 6 / 1 / 1; four lane tasks, recv task, writer, ~22 periodic tasks, rooms share the 6 | 03 §1.1 |
| F11 | Lane queue / overflow | 4 x 4096, `send().await` on full, stalls the single recv task and every lane | 03 §1.2, PA-03-02 |
| F12 | Saturation events 10-27/28; p99 ingest lag in those windows | 59,001; 117-296 s | PA-03-02 |
| F13 | Baseline p99 wire lag / queue wait / ingest lag | 66 ms / 87 ms / 2.45 s | 02 §9, summary |
| F14 | Cards; live heap; RSS; retention; per-card bound | 600,158; 9.09 GB; 16.09 GB; 1.77x; 15.2 KB | 03 §4.2, §7.1 |
| F15 | Side state: 24 h rings / holder books / signals trackers | 73,169 / 20,108 / 20,034 | 03 §4.1 |
| F16 | Evictions in 7 d: emergency / budget / cold | 419,777 / 8,167 / 276 | PA-03-06 |
| F17 | OOMKills 7 d; max memory.current | 5; 19.97 GiB of 20 GiB | PA-03-04 |
| F18 | Registry fills / parsed events / trade rows per s | 252 / 316.7 (82.08 M per 72 h) / 237 | 03 §8.1, 05 §1.3 |
| F19 | Parser calls per frame; match rate | 17.0; 4.1% | 05 §1.3 |
| F20 | Allocation | 1.89 M allocs/s, 1.56 GB/s (process-wide; handler share Unknown) | 03 §8.1, PA-03-09 |
| F21 | Slow handler calls (>=50 ms) 7 d; share overlapping a registry sweep | 96,117; ~30% (cold_card_prune, budget_evict, board_pages) | PA-03-07 |
| F22 | Longest synchronous sweep passes | holder_book_evict 124-251 s; cold prune 1.87 s; board_pages 1.76 s | 03 §8.3 |
| F23 | Handovers 7 d: n / median freeze / >18 s / worst / with slot gaps | 24 / 5.6 s / 6 / 268.8 s / 7 (78-163 slots) | PA-03-11 |
| F24 | Standby boot | 227-229 s on 10-29 (141.5 s on 09-29 at 858k cards) | PA-03-13 |
| F25 | Indexerd pods in 72 h | 17 | 05 §4.4, PA-05-20 |
| F26 | Out-of-order fills 7 d | 17,759 of 152.4 M; multi_mint 3,374 + 5,418 = 8,792; single_mint 3,821 | 03 §6.3, PA-03-15 |
| F27 | Rooms | 2,000 pre-warm + 29 viewed; max 4,529; 14 resolutions per room | PA-04-06, PA-03-19 |
| F28 | Indexer events produced / published per 72 h | 474.78 M / 390.67 M (1,832 / 1,507 per s) | 05 §4.2 |
| F29 | Broadcast lag drops | 5.14 M in 7 d; buffer 16,384; each lag sends a global resync | PA-04-08 |
| F30 | CH writer channel peak fill | 3.8% of 100,000 in 7 d; trades batch age 5 s; p50/p99 CH-visible 4.1 s / 10 s | 04 summary, §3.1 |
| F31 | Crash loses | up to 5 s of buffered rows plus all RAM-only derived state (rooms, memory tail, trader books, counter overlay) | PA-04-09 |
| F32 | Provider replay | no ack/sequence; `from_slot` only if boot anchored; 24 h vs 48 h inconsistent; >20 min old replays are finalized-only | PA-02-01, PA-02-06, 02 §5 |
| F33 | Registry dedup | none by signature; per-card anchor and exact-counter overlay refuse some duplicates (24,142 in 7 d) | PA-03-14, 03 §6.2 |
| F34 | Provider bytes per venue tx | 8.39 KB (1.217 TB / 145.1 M; both overlap-counted) | derived from 05 §1.2 |
| F35 | Largest object sizes | `registry/mod.rs` 81,571 lines; bin 52,525 lines; handler 4,500 lines | 03 "what changed" |
| F36 | Open: marginal CPU per frame; per-mint rate distribution; bytes per card; boot decomposition | Unknown | 03 §14 gaps, PA-03-20 |

## 2. Models: what the current design can and cannot carry

All of section 2 is [Modelled]. Assumptions common to all: the 16:04-17:04Z lane mix (F3-F5) holds at other rates; handler cost per update is
constant with load; a lane worker is one synchronous thread (F10); queues are not the limit before the process stalls. Where a statement
depends on a number that is not measured the sensitivity is shown.

### 2.1 Lane capacity

| Lane | Updates/s | ms/update | Busy cores | Ceiling (1000/ms) | Headroom at this hour |
|---|---:|---:|---:|---:|---:|
| 0 | 261 | 1.31 | 0.342 | 763/s | 2.92x |
| 1 | 126 | 0.79 | 0.100 | 1,266/s | 10.0x |
| 2 | 128 | 0.94 | 0.120 | 1,064/s | 8.3x |
| 3 | 86 | 0.87 | 0.075 | 1,149/s | 13.4x |
| all | 601 | 1.059 mean | 0.637 | | |

- Mix-limited total ceiling = 763 / 0.434 = **1,757 updates/s = 1,556 frames/s** (updates per tx = 602/533 = 1.129). That is 3.56x the 72 h
  mean, 2.25x the peak hour, 1.78x the 5-min maximum (F1, F2).
- If the lanes were perfectly balanced the lane bound would be 4 x 944 = 3,776 updates/s = 3,345 frames/s (2.15x higher). Real balance would be
  worse (hash skew, hot tokens); 80% efficiency gives ~2,700 frames/s.
- The 7-day lane-0 peak of 0.96 core (F6) is the catch-up regime, i.e. lane 0 already reached its ceiling in production.
- Handler CPU is 0.637 core of a 2.52-core process (25%), or 1.2 ms of the 5.75 ms per frame (21%) / 4.0 ms at the peak hour (30%) [the
  numerator and denominator come from different windows, so this is indicative]. The other 75% is tonic decode, writer HTTP, Redis publishing,
  rooms, board, snapshot, sweeps, read plane, boot. CPU per registry fill is 2.52 cores / 249 fills/s = 10.1 ms, of which the handler is 1.06 ms.

### 2.2 Process CPU envelope

Seven cores at 4.00-5.75 ms per frame = **1,750-1,217 frames/s** (2.5-1.8x peak hour). The lower bound treats all CPU as proportional to frames
(it is not: sweeps, snapshot and board are time-driven), so the true envelope is somewhere between the handler-only bound (7 cores / 1.2 ms =
5,800 frames/s, which ignores everything else) and 1,217. Where in that range is **[Unknown]** and decides which fixes matter (E1).
Six ingest workers cut the envelope by up to 1/7 for work that must run on the ingest runtime.

### 2.3 3x bursts

| Scenario | Frames/s | Updates/s | Lane 0 load vs 763 | CPU at 4.00 / 5.75 ms | Result today |
|---|---:|---:|---:|---|---|
| 72 h mean | 437 | 494 | 28% | 1.7 / 2.5 cores (measured 2.52) | stable |
| Peak hour | 690 | 779 | 44% | 2.8 / 4.0 cores | stable |
| 3x mean | 1,312 | 1,482 | **84%** | 5.2 / 7.5 cores | lane-stable; CPU borderline at the pessimistic end |
| 3x peak hour | 2,070 | 2,338 | **133%** | 8.3 / 11.9 cores | lane 0 overloaded and CPU overloaded |

At 3x peak hour, lane-bound: offered 2,070 vs capacity 1,556 frames/s, lag grows 0.33 s per s of burst (196 s after 10 min, 587 s after
30 min); CPU-bound at 1,750 or 1,217 the growth is 0.18 or 0.70 s per s. Because the single recv task blocks on a full lane (F11), the lag
applies to every mint, and the BlockMeta broadcast waits behind it (03 §9.1).

### 2.4 Catch-up after a freeze (the measured failure)

The 10-28 knob flip froze ingest for 268.8 s with `gap_slots` 0 (PA-03-12), so the new leader replayed the whole freeze from H+1. At the 72 h
mean rate that is 437.4 x 268.8 = 117.6k frames = 132.8k updates, 57.7k of them on lane 0 [assumes the freeze-time rate equals the 72 h mean].

| Bound | Drain rate | Catch-up time after resume |
|---|---|---|
| Current, lane 0 | 1,757 up/s - 494 arriving = 1,263/s | **105 s** |
| Balanced lanes | 3,776 - 494 = 3,282/s | **40 s** |
| Current, process CPU | 1,217..1,750 frames/s - 437 | **90-150 s** |

The three bounds are within a factor of 1.7 of each other for the *current* code, and the CPU bound is as tight as the lane bound. The observed
p99 ingest lag of 296 s (10-28 11:42Z window, PA-03-02) is consistent with the 269 s freeze plus a short drain; **the freeze itself, not the
drain, is the larger part of the lag** [Modelled; the lag histogram is 6 h resolution]. Balancing lanes helps the 105 s tail; it does not touch
the 269 s, which is a ClickHouse-DDL/cutover coupling (PA-03-12), a processing-model-independent defect for docs 15/17.

### 2.5 Memory model

Measured: 600,158 cards, live heap 9.09 GB = 15.2 KB per card as an upper bound (the same heap also holds rings, holder books, candle ring,
snapshot buffers and read plane), RSS 16.09 GB = 1.77x live (F14). Active proxy: 73,169 cards have a 24 h trade ring (F15), 12.2%. A fill rate
of 252/s over 73,169 gives 0.0034 fills/s per card on average, so almost every card is idle in any second.

| Assumed card share s of the 15.2 KB | Per card | Saving if the 527k cards without a ring held a 1.35 KB parked form | RSS effect at 1.77x |
|---|---:|---:|---:|
| 0.4 | 6.1 KB | 2.5 GB | 4.4 GB |
| 0.6 | 9.1 KB | 4.1 GB | 7.2 GB |
| 1.0 (upper bound) | 15.2 KB | 7.3 GB | 12.9 GB |

[Modelled upper bounds.] 1.35 KB is the median gzipped snapshot field from the prior package (03 §4.2), used as a stand-in for any compact
form; parked cards still need a board/page index entry (the three BTreeMap column indexes pin cards for 7 days, 03 §4.4), and the
saving is gross of that. The retention ratio need not stay 1.77x. Bytes per card is **[Unknown]** until E5. Compare with the 10-27 flood: the
pod reached 20.39 GB (05 §4.5) with ~5-8 GB live (project memory); headroom, not scheduling, is what failed.

### 2.6 Publication-stage load

The indexer produced 1,832 events/s and published 1,507/s (F28). Room frames are 998/s of that (room_trades 213 + room_bar 344 + room_stats 297 +
room_cohorts 144), 54%, i.e. **3.96 room frames per registry fill**, all for 2,029 rooms of which 29 are viewed. The 16,384-entry broadcast
channel is shared by every consumer and lags into a global resync (F29). This stage, not the fold, is where per-mint fairness is absent
today.

## 3. The brief's three questions, for the design as it stands

Answers restate 03 §9 with the model attached; evidence classes are theirs.

**Can one hot token degrade the whole indexer?** Yes, by two mechanisms; the lane one is rarer than assumed. (a) *Lane*: a token's single-mint
txs go to lane `fnv(mint) % 4`; the lane has 502-1,140 updates/s of headroom (lane 0: 763-261; lane 1: 1,266-126) which equals 0.8-1.9x the
entire system's current update rate, so a single token needs an unprecedented rate to saturate a lane **[Modelled; no hot-token event isolated
in 7 d, PA-03-03, PA-03-20]**. When it does, the lane's neighbours (1/4 of mints) share fate and the recv task stalls all lanes (PA-03-02).
(b) *Publication*: a hot token's fills fan out to rooms and `PulseEvent` channels that are shared; the broadcast lag counter is nonzero every
day (F29). (c) *Lane 0*: if the hot token trades through routers (multi-mint), its traffic joins the 117 multi-mint tx/s on the 763/s lane.

**Can a launch burst degrade it?** The path per launch is linear (card allocation ~15 KB, adoption fence shared hold, index insert, snapshot
dirty, durable write); at the 0.39 creates/s baseline a 100x burst is 39/s = 0.6 MB/s of new cards, which the 600k cap and the evictor absorb
(03 §9.2). Lane 0 is hit only if the burst's transactions are router-wrapped. No launch-burst event exists in the window **[Unknown]**.
Pre-warm rooms and the Discover boards are the multiplier on publication (F27).

**Can a large inactive registry degrade it?** Yes through memory floor (the process sits at the 75% soft tier, F16), O(N) sweeps on shared
workers (F21-F22) and boot (F24), not through lane CPU. Under 2.5, ~88% of cards are inactive by the ring proxy.

Under each alternative the same three questions are answered in section 6 (matrix rows R14-R16).

## 4. The six candidates

Each candidate is described by what changes relative to the code as it stands, then scored in section 6. Diagram legend for sections 4.3,
4.4 and 4.6: **solid = connection that exists today (doc 03 §12, verified); dashed = proposed or inferred, not built**.

### 4.1 Candidate 1 — Current four-lane sharded design as is

Four lane workers over one recv task, bounded 4096 queues with `send().await`, shared DashMap registry with ~30 side maps and three
`RwLock`ed indexes, sweeps and rooms on the same 6 workers, one leader pod, shadow-standby cutover when offered (03 §1-§3, §10).
Strengths [Verified]: simple, strict FIFO per lane, no inter-thread hand-off for a fill, CH writer and rooms already decoupled by non-blocking
channels (F30, 03 §2), output loss counted and repaid by frontier/gap_heal. Weaknesses [Verified]: F11-F12, F21-F24, F26.

### 4.2 Candidate 2 — Current design with the proven bottlenecks fixed

Five separable changes, each tied to a finding. The order matters (section 9).

| Fix | Change | Evidence it is the right target | What it does not fix |
|---|---|---|---|
| 2a Lane-0 split | Route multi-mint and no-mint txs by a stable key (e.g. primary mint, or signature hash) instead of lane 0; keep control frames and BlockMeta on a control path | F3-F6, PA-03-01; lane bound 1,556 -> up to 3,345 frames/s [Modelled] | per-mint order for the secondary mint stays as weak as today (F26); CPU envelope (2.2) |
| 2b Bounded send with explicit shed/spill | Replace `send().await` by `try_send`; on full, route that lane's item to a bounded per-lane spill (disk, as `ch_wal` does) or pause only if the global byte budget is exhausted; never drop money-path updates silently | PA-03-02; the in-code policy is "never drop" (`laser.rs:2152-2172`), and `gap_heal` writes ClickHouse only, never the registry (02 §6), so a plain drop would leave cards behind | Needs a replay or spill source for the registry; **shedding without one is data loss** |
| 2c Evictor tiers corrected | Relabel the soft tier (>=75%) so `emergency` means the hard tier; stop treating pressure-TTL eviction as steady state; raise or remove the cap only with a heap that fits | PA-03-06 (419,777 emergency vs 8,167 budget); eviction destroys state (thin re-adoption, prior F-122) | Does not reduce bytes per card; real fix is parking (4.4/6) |
| 2d Sweeps off ingest workers | Run `recompute_all_cards`, `holder_book_evict` (<=251 s), cold prune, `board_pages` on a dedicated runtime or bounded-chunk with yield | PA-03-07/08: 30% of 96,117 slow handler calls overlap them | DashMap shard contention remains (readers still take shard locks) |
| 2e Allocator and parse fixes | Enable the existing `jemalloc` feature or tune glibc further; reuse the handler's resolved key table in all parsers; add a program-id pre-dispatch (17 parser calls/frame, 4.1% match) | PA-03-09, F19, F20; RSS/live 1.77x (PA-03-04) | Handler share of allocations is Unknown (F36); gain is a [Hypothesis] until E4 |

Overlaps: 2a + 2e raise the CPU envelope and the lane bound together; 2a alone moves the bottleneck from lane 0 to the process CPU (2.2).

### 4.3 Candidate 3 — Fixed worker pool over a partitioned queue keyed by mint, with a control lane

```mermaid
flowchart LR
  RX[recv task<br/>decode + route] --> R{route}
  R -->|BlockMeta, accounts, CREATE-class, control| CL[control lane<br/>priority, ordered]
  R -->|tx keyed by primary mint| P0[partition 0 .. P-1<br/>bounded FIFO each, P = 32..64]
  CL --> W[worker pool N<br/>a worker leases one non-empty partition at a time]
  P0 --> W
  W --> REG[(shared card store<br/>DashMap as today)]
  W -->|try_send 100k| CH[CH writer]
  W -->|fan-out| PUB[publication, unchanged]
  RX -. "slot barrier = marker item per partition, ~2.5 slots/s x P" .-> P0
  P0 -. "overflow: per-partition spill, global byte budget" .-> SP[(local spill)]
```

Legend: solid = components that exist today; dashed = proposed behaviour not present today. Partition leasing is per-partition mutual
exclusion (one worker at a time), which keeps per-key FIFO while letting idle workers take any non-empty partition.

What changes: partitions P >> lanes (32-64), workers lease whole partitions (work-conserving), a priority control lane for BlockMeta and
cross-token frames, per-partition bounds with a global byte budget so the recv loop does not stop for one hot partition. The fold, the
registry and the handler body are unchanged. Per-lane handler state (slot-time cache, Pyth gate, `StreamAHandlerDeps::for_lane`, 03 §1.2)
must become per-worker or shared. Slot barriers cost P marker items per slot: 2.5 slots/s x 64 = 160 items/s [Modelled], negligible against
602 updates/s.

### 4.4 Candidate 4 — Actor per active token, parked state for inactive tokens

```mermaid
flowchart LR
  RX[recv + decode] --> RT[router: mailbox directory<br/>mint -> Sender]
  RT -->|one message per involved mint| A1[token actor A<br/>owns TokenState]
  RT --> A2[token actor B]
  RT -->|cold mint: spawn + unpark| PK[(parked store<br/>compact card per inactive mint)]
  A1 -. "idle T: serialise + exit" .-> PK
  A1 -. "state deltas" .-> AGG[aggregator: boards, indexes,<br/>signals, global fees]
  A1 --> CH[CH writer]
  A1 --> PUB[room + pulse publication]
  AGG --> PUB
```

Legend: solid = the actor-to-writer/publication edges mirror edges that exist today at the handler; dashed = new in this candidate.
Rooms already work this way for 2,029 mints (a task per viewed or pre-warm mint, mailbox 1,024, drop-newest; 03 §2, PA-03-19).

What changes: the card moves from a shared DashMap entry to exclusive ownership by a task; a multi-mint tx is delivered as one message per mint;
the three column indexes, signals, global fees and router attribution move to an aggregator that consumes deltas; parking serialises idle
cards. Feasibility signal [Verified metric]: the read runtime held 46k-102k alive tasks on four pods without scheduler failure (03 §1.3; the
failure was memory), so 73k active-token tasks is within what tokio carried, at a memory price per task that is **[Unknown]**.

### 4.5 Candidate 5 — Event-loop / stream-processing design

One ordered, partitioned log of decoded canonical events; the state builder is one single-threaded event loop per partition owning a key range,
with a checkpoint of `(cursor, state)`; ClickHouse, Redis, rooms and boards are independent projections with their own cursors (ADR-003,
ADR-004, ADR-011 describe this family; ADR-017 splits a hot in-memory lane from the durable lane). "Stateless-ish projections" means the
projection can be rebuilt from the log; the fold itself is stateful.

Requirements the code must meet (each checked against wave-1 facts):

| Requirement | Today | Source |
|---|---|---|
| Fold is a deterministic function of the log | Not shown. Parse arms use registry state (`pumpswap_pools`, `pending_pumpswap`, `bc_pda_cache`, `evicted_markets`, quote book); exact counters read a CH BASE; wall-clock fallback in `minimal_filters` mode | 03 §5.1-5.2, §4.1, §2.3 [Inferred]; E9 |
| Idempotent apply by event identity | Partial: key `(slot, signature, event_index)` for rows; per-card anchor and counter overlay dedupe, registry has no signature set | F33, 03 §6 |
| A replay source that is complete | Provider: conditional, window inconsistent, finalized-only beyond 20 min; ClickHouse holds trades but not account/holder frames | F32, 02 §5, §8 |
| Cursor shared by state and projections | Persist frontier is slot-based and CH-oriented; Redis snapshot has its own clock | 04 §3.6, 03 §10.5 |

### 4.6 Candidate 6 — Hybrid with explicit stage boundaries

```mermaid
flowchart LR
  subgraph S1[Stage 1 ingest]
    RX[recv task] --> RING[byte-bounded ring<br/>never blocks socket]
  end
  subgraph S2[Stage 2 decode]
    DEC[decode pool: program-id dispatch<br/>pure where possible]
  end
  subgraph S3[Stage 3 state compute]
    PART[P keyed partitions<br/>+ control lane] --> FOLD[fold workers] --> CARDS[(tiered card store<br/>active in RAM / parked)]
  end
  subgraph S4[Stage 4 persistence]
    WQ[writer queue 100k + WAL spill] --> CHW[CH writer]
  end
  subgraph S5[Stage 5 publication]
    DQ[per-consumer queues<br/>coalescing, per-mint fairness] --> PUBS[Redis bridges / rooms / board]
  end
  RING -. "bound: bytes; full -> spill/replay" .-> DEC
  DEC -. "bound: items per partition; control priority" .-> PART
  FOLD -. "try_send; full -> frontier + gap_heal (exists)" .-> WQ
  FOLD -. "state delta event; shed order: prewarm rooms first" .-> DQ
  RING -. "optional durable tap (ADR-013/017)" .-> LOG[(durable event log - docs 15-17)]
```

Legend: dashed = proposed stage boundaries and their bounds (none exist as separate stages today, except the writer queue and the WAL which
exist; the edge `FOLD -> WQ` is the existing `try_send`). The durable log is drawn dashed on purpose: whether and where it exists is a docs 15-17
decision; the stages work without it using the spill and the existing frontier/gap_heal repair.

This is the brief's Option B. In stage terms it is: Candidate 2 (fixes) + Candidate 3 (keyed pool, control lane) + a parse/apply split (the 17
parser calls and key-table builds move to a decode pool that can run on any worker) + a publication stage fed by compact state deltas
instead of `Arc<TokenState>` into one shared broadcast + a tiered card store (parking, without actors). Each stage has one bound and one
overload policy (section 6, R7).

## 5. Facts that decide between the candidates

### 5.1 The multi-mint ordering rule

43% of updates go to lane 0, 117 of 533 tx/s are multi-mint (F3, F5). Any keyed design must say where a tx touching mints A and B goes.

| Rule | Per-mint order | Cost | Seen in |
|---|---|---|---|
| Pin to one lane/partition (today: lane 0) | Broken for every mint that also has single-mint txs (8,792 multi-mint OOO fills in 7 d) | one hot lane | 1 |
| Key by primary mint | Preserved for the primary; broken for the secondary (same as today for it) | none; need a primary-mint rule | 2a, 3 |
| Decompose: decode once, emit one event per mint into each mint's partition | Preserved for both | needs a stateless decode; mints in one tx become independent events (no cross-mint atomicity, which the fold does not use: the card is the unit of consistency, 03 §5.3) | 4, 5, 6 (full form) |

Decomposition is the only fully correct rule. It requires the parse stage not to depend on card state (not true today, 03 §5.2: PumpSwap
orientation and parking, DAMM native adoption, DLMM birth guards, quote book). The practical path is in two steps: key by primary mint first (2a/3), and
move registry-dependent decisions behind a narrow "decode context" read interface before decomposing.

### 5.2 Shedding needs a repayment source

The lane queue is the only back-pressuring queue; every output is fire-and-forget with a counted drop (03 §2). The ingest path "never drops"
(F11). Replacing the stall with a drop is only safe when a source can repay the registry: provider replay is conditional on an anchored boot
(PA-02-01); `gap_heal` repays ClickHouse only (02 §6); ClickHouse holds trades (not holder/account frames). So the real fix for HOL is a bounded
**spill** (local disk, as the CH WAL does) or a larger byte-bounded ring plus `from_slot` replay, not shedding (2b, stage 1 in 4.6). Under both,
what is shed first is outputs: pre-warm rooms (54% of produced events are room frames, 2.6) before fold or persist.

### 5.3 Where the recovery cost lives

Boot is 227 s (F24). The prior decomposition (09-29) put hydrate at 16 + 27 s of 141 s; the rest is not decomposed and no decomposition exists for
the 227 s [Unknown, PA-03-13; E10]. So the processing model cannot be credited with the boot reduction yet. What is known: a freeze caused by a
`CH_*` DDL flip is 269 s with the cutover aborted (PA-03-12); the planned-deploy median is 5.6 s (F23). Candidate 4's lazy un-parking and
candidate 5/6's checkpoint-plus-cursor attack the O(N) portion; the DDL coupling is attacked by a stage boundary at the writer (the fold can run while
the CH projection waits, spilling to the existing WAL of 48 GiB) in 6 and 5, not by 2, 3 or 4.

### 5.4 What parking and what concurrency each buy

Mean per-token rate is 0.0034 fills/s over the ring-holding set; a lane has about as much headroom as the whole system's rate. Therefore
"actor per token" buys isolation for a hypothetical hot token (rare) and per-token mailboxes (useful for correctness), while "tiered/parked
state" buys memory (4.4-12.9 GB RSS, unmeasured share). They are separable; candidate 4 bundles them at the highest cost in the table.

## 6. Comparison against the brief's criteria

Ratings are relative to candidate 1 ("=" same, "+" better, "-" worse, "++" much better). Numbers are [Modelled] from section 2 unless a source is
given. "Cost" is the changed surface and a T-shirt size from the files involved (F35), not an effort estimate in days.

| # | Criterion | 1 Current | 2 Fixed | 3 Keyed pool | 4 Actor per token | 5 Event log | 6 Hybrid |
|---|---|---|---|---|---|---|---|
| R1 | Scheduling overhead | 4 sync tasks pinned to workers; none per update | = (2a adds none) | + lease per partition; atomic ops per batch, << 1.06 ms/update | - one wake per message, one task per active mint (≈73k); wake cost µs vs 1 ms handler | - log append/read per event + group commit | = to 3; plus a decode-pool hand-off per frame |
| R2 | Allocation overhead | 3,140 allocs, 2.6 MB per update (process-wide upper bound, F20) | + via 2e (key-table reuse, pre-dispatch, allocator) [gain Hypothesis, E4] | = | - card moved into a task/mailbox, per-message boxes; cards still cloned per write | - serialise/deserialise per event | + 2e, pre-dispatch in the decode pool; card clone per write unchanged |
| R3 | Memory per active token | ~15.2 KB (upper bound, F14) | = | = | ≈ card + task + mailbox; task bytes Unknown (E5) | = card + checkpoint/log buffers | = card (active) |
| R4 | Memory per inactive token | ~15.2 KB until evicted (then 0 but state lost) | = (2c only relabels) | = | parked: ~1.35 KB gz snapshot-size stand-in | parked or evicted-with-rebuild | parked ~1.35 KB + index entry |
| R5 | Total state RAM at 600k cards | 9.09 GB live / 16.09 GB RSS | = (allocator may cut RSS; Hypothesis) | = | −2.5..−7.3 GB live [Modelled s=0.4..1.0] | −2.5..−7.3 GB if parked | −2.5..−7.3 GB live |
| R6 | Tail latency, steady | p99 ingest lag 2.45 s, wire 66 ms, queue wait 87 ms (F13) | = | = (+ lower queue wait under skew) | = (hop is µs) | + sub-ms with local log; broker hop 5-20 ms per ADR-017 not acceptable on this path | = to 3 |
| R7 | Fairness / tail under burst | none: one full lane stalls the socket and every lane (F11) | + lane-0 split removes the 43% hotspot | ++ P=32-64 partitions: a full partition blocks ≤1/P of mints; recv continues via spill | ++ per-mint mailbox | ++ lag is per-consumer offset, ingest never blocked | ++ each stage has its own bound and shed order |
| R8 | Hot-token behaviour | lane (1/4 of mints) shares fate; no per-mint isolation | = | ≤1/P of mints share fate; hot token capped at one worker ≈ 945 up/s | isolated task; neighbours unaffected | isolated per partition | like 3, plus publication-stage coalescing |
| R9 | Ordering: per mint | FIFO for single-mint; multi-mint broken (F26) | = (primary-mint rule: primary fixed) | = to 2 | strict mailbox FIFO if multi-mint is decomposed | total per partition by `(slot, tx, idx)` | = 3 now; strict after decomposition (5.1) |
| R10 | Ordering: per slot / global | BlockMeta broadcast in lane order; no global order | = | slot barrier = P markers per slot | slot barrier via aggregator | `HeightMarker` completeness protocol (ADR-014) | like 3; HeightMarker when a log exists |
| R11 | State isolation | shared maps, shared locks, shared sweeps | = (sweeps moved by 2d) | = | + card exclusive; shared indexes move to aggregator | + per partition | + stage-level isolation (a slow publisher cannot hold the fold) |
| R12 | Backpressure and overload | stall socket; outputs drop silently; broadcast lag → global resync (F29) | + 2b spill; but stall persists without a repayment source (5.2) | + per-partition bound, spill, global budget | mailbox bound; slow actor drops or blocks upstream | lag, not loss (bounded by log retention) | + each stage bounded; prewarm rooms shed first |
| R13 | 10-27 flood profile (read-plane fan-in → memory; then restart cascade, catch-up) | memory fails first; catch-up 105 s, lag 117-296 s | catch-up 40-150 s (E1 decides); memory flat unless 2e | catch-up 40-150 s; memory unchanged | memory headroom +2.5..7.3 GB live; catch-up as 3 | replay from checkpoint, lag as offset; read plane still shares process unless split | all of 2 + 3 + parking; read plane isolation is still a separate decision (docs 15/17) |
| R14 | Hot token can degrade whole indexer? | Yes: via lane 0 / lane / broadcast (3) | Reduced: lane 0 fixed; broadcast unchanged | Reduced to 1/P of mints + publication | No for fold; publication unchanged unless staged | No for fold; per-consumer lag | No: fold and publication isolated |
| R15 | Launch burst can degrade? | Memory + lane 0 if router-wrapped | Reduced (2a) | Reduced | Spawn rate cost per new actor Unknown | Absorbed as lag | Absorbed as lag/spill |
| R16 | Large inactive registry can degrade? | Yes: memory floor, sweeps, boot (F21-F24) | Sweeps off workers (2d); memory floor stays | = 2 | No: inactive = parked, sweeps iterate the active set only | Checkpoint size O(N) unless parked | No if parked; sweeps over active set |
| R17 | Cancellation / shutdown | synchronous call finishes; drain 3 s per lane; 20 s zombie guard; observed 18 s (03 §11) | = | drain per partition; same budget; more queues | drain 73k mailboxes + park all: unbounded without a budget; natural checkpoint | checkpoint then stop; no drain needed beyond offset commit | bounded per stage; checkpoint optional |
| R18 | Handover freeze | median 5.6 s, tail 269 s (F23) | = (2b helps catch-up only) | catch-up 40-150 s after the freeze | lazy un-park shortens boot (O(N) part) | warm standby tails log; DDL does not block fold | writer stage decouples DDL from fold |
| R19 | Recovery and replay | frontier resume + CH replay; RAM-only state lost (F31); registry has no dedup (F33) | = | = | parked store = a checkpoint of idle state; active state still lost | strongest, needs determinism (E9) and a complete source (F32) | spill + frontier now; checkpoint + log when docs 15/17 add them |
| R20 | Horizontal scaling path | none: singleton leader, vertical only | none | partition key enables key-range sharding later (ADR-011 "revisit when") | per-mint ownership enables sharding; aggregator is the choke | partitions → processes natural | via 3's key; aggregator for cross-token |
| R21 | Operational complexity | lowest known | low: flags, one runtime | medium: P, leases, per-partition metrics | high: 73k tasks, parking policy, mailbox metrics | high: log, checkpoints, offsets, projections | medium-high: five stages, five sets of metrics |
| R22 | Implementation cost and migration risk from the code as it stands | none | S per fix (2a is the largest: routing + ordering decision); each behind a flag | M: router + lane worker + per-lane handler state in `laser.rs`/`st-indexerd.rs`; fold untouched | XL: the 94-field card, ~30 side maps and 81,571-line `registry/mod.rs` assume shared maps | XL: determinism, idempotency, log, checkpoint, projection rebuild | L, staged; every stage is individually shippable |

### 6.1 Per-candidate verdict lines

- **1:** The measured catch-up (105 s lane-bound, p99 lag 296 s) and the RSS (16.1 of 20 GiB; 5 OOMKills) are not acceptable as a steady state.
- **2:** Highest value per unit risk; moves the bottleneck from lane 0 to the process CPU, so it must include 2d and 2e or its gain is capped
  near 1,217-1,750 frames/s (2.2).
- **3:** Fairness and the HOL fix; the right shape for the state stage; does not change memory, publication or recovery.
- **4:** Correctness-friendly mailbox model and the best isolation, but the benefit that matters measurably (memory) is obtainable without it.
- **5:** Largest recovery and replay improvement; throughput is not the problem; blocked on determinism and a complete replay source.
- **6:** The only candidate that addresses all three measured failure classes (HOL/catch-up, memory floor, publication lag) and can be reached by
  shipping 2, 3 and parking first.

## 7. The 10-27 flood and a 3x burst, per candidate

The 10-27 episode had two parts (05 §4.5, PA-03-05, PA-03-02): (A) a read-plane flood of 431,922 `/candles` requests in 95 min (75.8/s)
pushed read-runtime tasks to 46k-102k and one pod to 20.39 GB (94.9% of the limit); frames were at the daily floor (404/s), CPU 2.98 cores;
(B) six pod starts in 76 min, each with a 141-229 s boot and a replay, producing the saturation (59,001 events) and the lag.

| Part | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|
| A memory: live-heap headroom gained | 0 | 0 (allocator: RSS ratio gain Hypothesis) | 0 | up to 2.5-7.3 GB live | up to 2.5-7.3 GB if parked | up to 2.5-7.3 GB |
| A read tasks bounded | #4049 only (PA-03-05) | = | = | = | = | = (read-plane isolation is outside the processing model) |
| B catch-up per restart | 105 s lane-bound | 40-150 s | 40-150 s | 40-150 s | checkpoint+cursor shortens replay; boot O(N) shrinks | spill/ring absorb; 40-150 s |
| B restarts per 72 h | 17 (unchanged by any model; driven by deploys and OOM) | OOMs fall only if RSS falls | = | OOMs fall with memory | = | = |

3x burst, per candidate (2.3 numbers): candidate 1 stalls the socket at 3x peak hour; 2 is CPU-bound at 1,217-1,750 frames/s so a 3x peak hour
still overloads it; 3/4/5/6 stop the global stall but are bound by the same CPU, and only 5/6 degrade as bounded lag plus ordered shedding
of pre-warm rooms (54% of produced events, 3.96 room frames per fill) rather than by stalling. **No alternative removes the CPU bound at 3x
peak hour; that needs less work per frame (2e, rooms off the fold thread) or more cores/processes (partitioning enables the latter).**

## 8. Prior proposals, confirmed or refuted

| Prior claim | Verdict | New fact |
|---|---|---|
| ADR-011 context: 857,558 cards, ~16 KB/card, +43% in two days from eviction policy | Confirmed in kind, stale in size | 600,158 cards, 15.2 KB upper bound, the cap and `emergency` tier are now the steady evictor (PA-03-06) |
| ADR-011 context: "resume disabled, every deploy is an outage, HTTP binds after hydrate" | Partly superseded | `ST_RESUME_FROM_FRONTIER=1` is on; shadow-standby cutover exists; planned freeze median 5.6 s (F23, PA-02-01); tail 6/24 >18 s still holds |
| ADR-011 decision 1-3: local PVC checkpoint every 60 s with cursor; boot target ≤60 s; mirror to Blob | Direction confirmed; target unproven | Boot is 227 s and the dominant part is undecomposed (F24). A full-card checkpoint at the 1.35 KB stand-in is 0.8 GB per pass = 13 MB/s sustained over 60 s [Modelled]; serialisation CPU is unmeasured |
| ADR-011 decision 4: leader + warm standby, promote ≤10 s | Confirmed as achievable | Planned median already 5.6 s; failures come from aborted cutover (`aborted_schema`, `aborted_no_standby`), which a checkpoint does not fix by itself |
| ADR-011 decision 6: explicit eviction, rehydrate on demand | Confirmed and sharpened | eviction today destroys state (thin re-adoption); parking keeps it (4.4/6) |
| ADR-011 decision 7: holder/cohort state lives in the builder, CH gets compact snapshots | Supported | `holder_state` 423 rows/s written for 1,865 reads/day with trust off (PA-04-05) |
| ADR-011 "revisit when": shard per-token folds by key range, aggregator for cross-token | Confirmed as the scaling path | A keyed partition pool (3) is the prerequisite; the board/indexes/cohorts are the aggregator's inputs |
| ADR-017: our server hops are <5 ms median; a broker hop (5-20 ms) would dominate on the display path | Confirmed | handler 0.79-1.31 ms; wire p99 66 ms, queue p99 87 ms (F13); room frames add ~3.96 per fill |
| ADR-017: hot lane with sequence + gap detection, durable lane async | Confirmed as the target shape for publication | today every output lags or drops without sequence-gap repair except rooms/signals (F29, 04 §5.2) |
| ADR-017: ingest in a separate process from state | Not supported by throughput data | 8.39 KB/tx x 437/s = 3.7 MB/s is not a constraint; the process split buys isolation of memory only if the read plane and state also separate, a docs 15/17 decision |
| ingestion-architecture §5.2 Q3: N decode lanes by token-key hash, lane 0 for multi-token tx "as today" | **Refuted** | lane 0 is the measured bottleneck (PA-03-01) |
| ingestion-architecture §5.2 Q1: byte-bounded ring, never block the provider, drop-oldest with CoverageGap | Supported with a change | today there is no ring (the socket is the buffer); drop-oldest turns slowness into permanent card divergence unless repaid (5.2) → spill, not drop |
| ingestion-architecture §5.3: salt hot keys `token#k` with per-token sequence | Not needed for state | a single mint is capped at one worker ≈ 945 up/s, above any observed per-mint rate (unmeasured, E3); salting would force a reorder buffer into the fold |
| "VenueDecoder plugins — pure" | Refuted for today's code | parse arms depend on registry maps (03 §5.2); purity is a refactor, not a given |
| ingestion-architecture §1: ingest p99 ≤50 ms to producer send | Not measured | no stage-level latency histogram below the lane queue (PA-03-20) |

## 9. Ranked recommendation and what docs 15-17 carry forward

### 9.1 Ranking

| Rank | Candidate | Why (decisive facts) | Gate |
|---|---|---|---|
| 1 | **2 incremental fixes, in order 2d → 2e → 2a → 2b → 2c** | F21-F22 (sweeps) and F19-F20 (17 calls/frame, 1.89 M allocs/s) cheapen every candidate; 2a without them only moves the bottleneck to the CPU (2.2); each is flag-gated and independent | E1, E4 |
| 2 | **6 hybrid, reached by 3 + parking + publication stage** | the only candidate that covers HOL/catch-up (R7, 2.4), memory floor (2.5) and publication lag (F29) together | E1, E5, E7 |
| 3 | 3 keyed pool + control lane | the state-stage shape of 6; M cost; fold untouched | E2 (multi-mint rule) |
| 4 | 5 durable event log + checkpoint | largest recovery gain (R19, R18), but throughput is not binding, and determinism is unproven | E9, E10; docs 15-17 |
| 5 | 4 actor per token | memory benefit is separable, XL rewrite of an 81k-line registry, isolation gain unmeasured | not recommended as the general model |
| 6 | 1 as is | catch-up 105 s lane-bound, p99 lag 296 s observed, RSS 80% of limit, 5 OOMKills | – |

Rooms stay as actors: they are the one place the actor model already runs (2,029 tasks), with a measured drop-newest policy that is correct
for a lossy view.

### 9.2 Carry forward to docs 15 / 16 / 17

1. **Stage boundaries (6):** ingest ring → decode → keyed state partitions + control lane → persistence → publication; each with one bound, one overload
   policy, one lag metric (R12). Docs 15/17 decide the technology of each hand-off; this doc only requires that the state stage be keyed by mint.
2. **Tiered card store:** active cards in RAM, parked cards compact, lazy un-park; memory sizing in doc 16 uses the sensitivity table in 2.5 until E5.
3. **Multi-mint rule:** primary-mint first, decomposition after the parse stage is separated from registry state (5.1).
4. **Capacity model inputs for doc 16:** lane ceiling 763/s (lane 0) / ~944/s (balanced); mix-limited 1,556 frames/s; CPU envelope 1,217-1,750
   frames/s; marginal cost per frame **pending E1**; memory 15.2 KB/card upper bound; 3.96 room frames per fill; 1,832 events/s produced.
5. **Recovery:** local checkpoint with cursor (ADR-011) is the right direction; its feasibility for doc 17 needs the boot decomposition (E10)
   and the determinism result (E9) first. The CH-DDL coupling (PA-03-12) is independent of the processing model and must be solved on its own.
6. **Prerequisite observability (all alternatives):** per-mint and per-partition event rate, event-loop lag, malloc_trim duration, bytes per
   structure (PA-03-20), per-stage latency histogram.
7. **Do not carry:** actor-per-token as the default, salted keys for the state fold, ingest-as-separate-process justified by throughput, any
   broker or storage choice.

## 10. Experiments (all read-only or on ft-1/staging; none run for this document)

Prod is not touched. Staging never connects to Helius (project rule); replays use a tee recording or ft-1's existing prod tee sink.

| ID | Question | Inputs | Procedure | Acceptance / what it settles |
|---|---|---|---|---|
| E1 | Marginal CPU per frame, lane and process ceilings | 60 min tee recording at full rate (staging tee is a 25% sample, st#3429, so confirm the ft-1 sink receives 100% or record at the tee and rescale), one indexerd build with prod limits (7 CPU / 20 GiB), `ST_INGEST_WORKER_LANES=4` | replay at 1x, 2x, 3x, 4x; record per-lane busy, queue wait, process CPU, RSS, `queue_saturated` | knee per lane within ±15% of 763/s (lane 0); marginal ms/frame within 1.2-5.75 ms; settles which of 2a/2e matters; selects the 2.2 envelope |
| E2 | How much of multi-mint traffic would change lane under each rule | `st_indexer_ingest_tx_route_would_lane_total` (exists, 03 §14) plus a 1 h recording classified offline | read the counter over 7 d; offline compute primary-mint distribution | share of multi-mint tx whose mints' hash lanes differ; sizes the OOO impact of 2a vs decomposition |
| E3 | Per-mint rate distribution; is a hot token real | CH `pulse.trades` GROUP BY mint, 1-min bucket, 7 d, read-only | top-100 mints by max trades/min | p99.99 per-mint updates/s vs 500-1,140/s lane headroom; decides whether any hot-token mechanism beyond partitioning is needed |
| E4 | Allocator and parser pre-dispatch gain | staging pod under tee with `jemalloc` build; pod with pre-dispatch flag | A/B 6 h each | RSS/live ≤1.35 (vs 1.77) and handler p99 not worse by >10%; allocs/update measured with a heap profiler (handler share) |
| E5 | Bytes per card and per structure | heap profile on a staging pod after hydrate | `dhat`-class counters by type: card, ring, holder book, room, snapshot buffer | components sum to ≥90% of `st_heap_live_bytes`; fills in column "s" of 2.5 |
| E6 | Active-set size by horizon | CH: distinct mint with ≥1 trade in trailing 1 h / 6 h / 24 h, hourly for 7 d; board-page reads from the HTTP log | read-only SELECT | active fraction vs 12.2% ring proxy; cards read by pages vs merely held |
| E7 | Park/un-park cost | offline: serialise/deserialise 600k cards from the Redis snapshot form | time per card at p50/p99 | un-park p99 × un-park rate (from E6) ≤ 5% of one worker |
| E8 | Publication fairness | replay with one synthetic slow consumer and one hot mint | measure broadcast lag, resyncs, per-mint drops | candidate 6 stage: zero global resyncs; lag confined to the slow consumer |
| E9 | Is the fold replay-deterministic | same recording twice from the same checkpoint | compare per-card digests | ≥99.99% cards identical; list the non-deterministic fields (wall clock, CH BASE reads, registry-dependent parse); decides candidate 5 |
| E10 | Boot decomposition | `boot_ms` stage timestamps from one staged restart at 600k cards | log each stage | sum of stages = boot_ms ±5%; fixes which of hydrate, CH replay, DDL, holder ledger dominates the 227 s |

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-14-01 | P1 | Open [Modelled] | Lane 0 bound (1,556 frames/s) and process CPU envelope (1,217-1,750 frames/s) nearly coincide; balancing lanes alone does not raise capacity unless CPU per frame falls | §2.1-2.2; 03 §8.1; 05 §2.1 |
| PA-14-02 | P1 | Open [Modelled] | Catch-up after a 269 s freeze is 105 s lane-bound, 40 s balanced, 90-150 s CPU-bound; the freeze itself (DDL coupling) is the larger part of the 296 s lag | §2.4; PA-03-02, PA-03-12 |
| PA-14-03 | P1 | Open [Modelled] | A 3x burst of the peak hour overloads lane 0 (133%) and the CPU (8.3-11.9 cores); a 3x burst of the mean does not; no candidate removes the CPU bound without less work per frame or more cores | §2.3, §7 |
| PA-14-04 | P2 | Open | The hot-token path is the publication stage and lane-0 router traffic more than a lane: lane headroom 502-1,140 updates/s vs system rate 602/s; 5.14 M broadcast drops in 7 d | §3; PA-04-08; PA-03-03 |
| PA-14-05 | P1 | Open | Multi-mint ordering: only decomposition keeps per-mint order, and it requires a parse stage independent of registry state, which is not true today | §5.1; PA-03-15; 03 §5.2 |
| PA-14-06 | P2 | Open [Modelled] | Parking inactive cards (88% have no 24 h ring) bounds a 2.5-7.3 GB live-heap (4.4-12.9 GB RSS) saving; the bytes-per-card split is unmeasured | §2.5; PA-03-04; E5 |
| PA-14-07 | P2 | Open | Shedding at the lane queue without a repayment source is data loss for the registry (gap_heal writes ClickHouse only); the fix is bounded spill or ring + replay, not drop | §5.2; 02 §6; PA-02-01 |
| PA-14-08 | P2 | Open [Modelled] | 54% of indexer-produced events are room frames (3.96 per registry fill) for 29 viewed rooms; rooms are the first thing to shed under overload and today run inline | §2.6; F27, F28; PA-04-06 |
| PA-14-09 | P2 | Open | Boot (227 s) has no decomposition; the processing model cannot be credited with a boot reduction until E10 | §5.3; PA-03-13 |
| PA-14-10 | P2 | Open | Candidate 4 bundles two separable ideas (isolation, parking); the memory benefit does not need actors, the isolation benefit is for a hot token not observed | §5.4; F15, F18 |
| PA-14-11 | P2 | Open | ADR-011 context is partly stale (resume, standby exist); ingestion-architecture Q3 (lane 0 for multi-token) is refuted; "pure VenueDecoder" is not true of the current parse | §8 |
| PA-14-12 | P3 | Open | The measurements needed to choose between candidates are missing: marginal CPU/frame, per-mint rate, bytes/card, boot decomposition, handler share of allocations | §10; PA-03-20 |

## Measurements not available (and the safe way to collect each)

| Needed | Why not available | Safe way |
|---|---|---|
| Marginal CPU per frame at higher load | prod has never run above 872 frames/s | E1 on ft-1 with a recording |
| Per-mint event rate; hot-token frequency | no per-mint counter (PA-03-20) | E3 CH SELECT on `pulse.trades` |
| Bytes per card, per ring, per room | `st_heap_*` is process-wide | E5 staging heap profile |
| Active-set size by horizon | not exported | E6 CH distinct-mint SELECT |
| Handler share of allocations | process-wide counters only | E4 profiler on staging |
| Boot decomposition at 600k cards | stages not logged individually | E10 |
| Cost of a room per fill | PA-04-06 | E8/E5 |
| Determinism of the fold | never tested | E9 |
| Freeze-time arrival rate | 6 h histogram resolution | rerun lag series at 60 s over 10-27 11:00-14:00Z (03) |

## Unresolved questions

1. What is the marginal CPU per frame above today's load (E1), and is it near 1.2 ms or near 5.75 ms? This decides the ranking among 2a, 2d, 2e.
2. How many cards are read by a board/page path versus merely held by the 7-day column pin (E6)? This bounds how many can be parked.
3. Which registry-dependent decisions in the parse arms (PumpSwap orientation, native adoption, DLMM birth guards, quote book) can move behind
   a read interface so decode can run anywhere (5.1)?
4. Is the fold replay-deterministic (E9)? Without it candidate 5 and ADR-011's boot-by-replay are unsound.
5. Is the staging tee a 25% sample on the ft-1 sink too? A bench that replays a 25% sample misstates the lane mix.
6. What produces the other ~70% of slow handler calls that overlap no sweep (PA-03 unresolved Q3)? If it is allocator or DashMap contention, 2d
   will not remove it.
7. What dominates the 227 s boot (E10)?

## Reproducible commands/queries (read-only)

Only inputs from docs 03/05 are re-used; nothing here was executed for this document. Windows as in the cited docs.

```
# lane model inputs (doc 03 s8.1; 1 h window offset 1 h)
sum by (lane)(rate(st_indexer_ingest_handler_updates_lane_total{namespace="trenchers"}[1h] offset 1h))
sum by (lane)(rate(st_indexer_ingest_handler_busy_seconds_lane_total{namespace="trenchers"}[1h] offset 1h))
# E2: where would multi-mint txs go under another rule (counter exists, doc 03 s14)
sum by (class)(increase(st_indexer_ingest_tx_route_total{namespace="trenchers"}[7d]))
sum by (lane)(increase(st_indexer_ingest_tx_route_would_lane_total{namespace="trenchers"}[7d]))
# frames, CPU, rooms and events per s for the 72 h baseline (doc 05 baseline table)
sum(rate(st_indexer_stream_tx_frames_total{namespace="trenchers"}[5m]))
sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",container="st-indexerd"}[5m]))
sum by (type)(increase(rt_events_total{namespace="trenchers",job="st-indexerd",hop="produced"}[72h] @ 1793295000))
# E3 (ClickHouse, SELECT only, pulse.trades): busiest minute per mint, 7 d
SELECT mint, max(c) AS max_per_min FROM (SELECT mint, toStartOfMinute(block_time) m, count() c FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY mint, m) GROUP BY mint ORDER BY max_per_min DESC LIMIT 100
# E6 (SELECT only): active mints by horizon
SELECT toStartOfHour(block_time) h, uniqExact(mint) FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY h ORDER BY h
```

Expected shape: E3 returns the 100 busiest minutes by token (expect a heavy tail; the decision threshold is 500-1,140 updates/s sustained, i.e.
30,000-68,000 per minute, far above anything a normal token does); E6 returns 168 rows of hourly distinct-mint counts (compare to 73,169 rings and
600,158 cards).
