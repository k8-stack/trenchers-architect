# 15 — Architecture options (Phase 9): four target architectures, compared

Status: DRAFT · Date: 2026-10-30 · Author: stream 15 (wave 3, brief PHASE 9) · Sources: wave-1/2 documents 01-12 and 14 of this package (windows and SHAs as stated there; backend `d0dc05d9a`, prod `5a5c9f8a6`), the prior package `architect/data-platform/` rev 2 (`target-architecture.md`, `architecture-decisions.md`, `architecture-review.md`, ADR-001/-002/-003/-004/-006/-009/-011/-014/-015/-017). Working files: `evidence/15-options/cost-model.md`, `capacity-multiples.md`, `scoring.csv`.

No telemetry was pulled, no code was run, nothing was compiled. The pinned tree was not opened: every mechanism cited was already traced by a wave-1 document. Every number is copied from a cited document or derived from those numbers by arithmetic shown here or in `evidence/15-options/`. Labels per CONVENTIONS section 3 plus the label introduced by doc 14: **[Measured]** = a wave-1 document verified it from code or telemetry (doc + section or finding ID given); **[Modelled]** = derived from measured inputs and stated assumptions (arithmetic shown); **[Judgement]** = my assessment with no direct measurement, said so each time.

## Summary

1. Four systems are compared: **A** incremental evolution (doc 14 candidate 2 plus the fixes of docs 06-10, chain #2 as a second process with namespaced keys); **B** modular partitioned processing (doc 14 candidate 6: ring, decode, keyed partition pool, tiered card store, persistence stage, publication stage; per-chain worker pools over shared stores); **C** durable event log / stream processing (candidate 5 plus ADR-003/-004: raw spool, canonical log, out-of-process state, independent sink/bots/WS consumers); **D** "A now, B's seams reserved": A's fixes in doc 14's order, plus only those B elements the evidence supports (keyed routing, control lane, spill, parking, `ChainEvent` identity, a `DecodeContext` read interface), with explicit triggers for the rest of B and for C. D is added because the evidence asks for a path, not an end state (section 7).
2. **The choice among A, B, C decides only 3 of the 20 highest-ranked failure modes** (FM-IN-12, FM-IX-06, FM-IX-12 at ranks 16, 18, 19; FM-IX-02 at rank 17 only partly). The other 17, including every one of the top 15, are fixed or not by changes that are identical in all options: Redis authentication and mirror isolation, money/security state in Postgres with fail-closed guards, Postgres pool budgets, ClickHouse backup and placement, secrets and network isolation, persist atomicity (section 3, PA-15-01). The options are therefore judged on the remaining dimensions, and none of them is a substitute for section 3.
3. **A processing model does not set cross-chain blast radius; the shared stores do.** Of the 32 failure rows doc 12 section 5 marks as widened by a second chain, process-per-chain, chain-first identity and per-chain provider budgets remove 12; the remaining 20 live in shared ClickHouse, Redis, Postgres pool, secrets and the edge, and none of A, B, C changes them (PA-15-02, [Inferred] from doc 12's own "why" column). Chain #2 at about 7% of Solana's trade rows ([Measured] September, stale, doc 11 B6.1) is about 31 frame-equivalents/s against a 437/s mean: volume is not the reason to isolate; failure domain is.
4. **Throughput does not separate the options at the traffic the business can plausibly reach soon.** All four share the same CPU envelope on a 7-core pod: 1,217-1,750 frames/s = 2.8-4.0x the 72 h mean, 1.8-2.5x the peak hour ([Modelled], doc 14 section 2.2). B and D change what happens past that point (bounded lag instead of a socket stall), and a 16-vCPU node moves it to 5.2-7.4x; only C and a later key-range split of B/D remove it (PA-15-05). The projected requirement assumed is Solana at 3x its peak hour (2,070 frames/s, 4.73x the mean) plus Robinhood plus a third chain, section 2.
5. **Option C is blocked by two preconditions no document has established**: the fold being replay-deterministic (doc 14 E9, never run) and a complete replay source (doc 02 PA-02-01/-06, F32). The adapter-side log it needs ("normalise before the log", ADR-003) also needs a parse stage independent of registry state, which the code does not have (doc 03 section 5.2). Measured load gives no reason for a broker: Redis main thread 16.5% of one core at 8.9k commands/s, ws-server 0.15-0.18 core per pod, indexer 2.52 of 7 cores (docs 05, 06, 08). C costs +$725-935/month on Standard Event Hubs, +$1.55-1.66k on Premium, against $0.13-0.52k for A, B, D ([Modelled], list-price assumptions A-1..A-9 in `cost-model.md`; run-rate itself uncertain: $2.8k / $3.8k / $4.4k depending on definition, PA-05-17).
6. Scored on 15 criteria (Judgement-weighted, `scoring.csv`): B 102, D 96, A 88, C 80 of 140. Re-weighted towards scale (throughput, horizontal scaling and recovery up, cost and complexity down): B 107, D 96, C 95, A 82. B is the best end state if everything it promises is free; it is not free (migration risk L, doc 14 R22), and its gain over D is exactly what experiments E1, E2, E5, E8 would show.
7. **Recommendation: D.** Execute section 3 first; then doc 14's order (2d, 2e, 2a, 2b, 2c) behind flags; add B's keyed pool, parking and writer/publication decoupling when E1/E5/E8 say the CPU or memory ceiling is real; run Robinhood as a second process with family-namespaced stores (shared Postgres with a `chain` column, `pulse_evm` on the second ClickHouse server that `wallet_tracker` must move to anyway, prefixed bus channels); do not build a broker until a named trigger fires (section 10). The three deciding facts: PA-15-01 (17 of top 20 are option-independent), PA-15-04 (C is blocked by E9 and an incomplete replay source), PA-15-03 (no measured throughput requirement for a broker).
8. What is Judgement and not Measured or Modelled: the 15 criterion scores and weights, the projected-requirement multipliers other than the ones taken from doc 14, per-option operational complexity and developer productivity, the "13 usable cores" figure, EVM per-event cost equal to Solana's, broker hop latency (no measurement exists), and every price (assumptions, not quotes).

## Scope and method

In scope: brief PHASE 9, "at least three materially different options", each evaluated against the fifteen criteria listed there, with measured facts separated from modelled estimates, plus cost, migration risk expressed as production invariants, first-bottleneck traffic multiple, and positioning against the prior proposals. Out of scope: final numeric capacity per scenario (doc 16), the roadmap and acceptance criteria (doc 17), a broker or database product choice beyond what is needed to price an option.

Method: read docs 01-12 and 14 (docs 13, 16, 17 do not exist yet), took the doc 05 baseline table as the only source of measured volume, took doc 14's candidates and unit costs as the processing-model inputs, took doc 12's top-20, cascades and cross-chain table as the failure inputs, took doc 11's identity model and Part C as the multi-chain inputs, and positioned each option against `architect/data-platform/` rev 2.

`architect/multi-chain-data-platform-final-architecture.md` was looked for in the architect root and **is not there** (as doc 11 said). Copies exist only under `architect/.claude/worktrees/agent-*/`; I did not rely on them. Its decisions are known here only through `architect/data-platform/` (the same package, rev 2) and the memory notes doc 11 cites.

Limits: the doc 05 window includes the 10-27 flood and 17 indexerd restarts (so CPU per frame is inflated by boot work); Robinhood volume is the September ft-1 figure; no document measured marginal CPU per frame above 872 frames/s (E1 unrun); parking gain depends on bytes per card (E5 unrun). Scores and weights are my judgement and are published (`scoring.csv`) so a reviewer can change them.

## Findings

### 1. The requirement the options are judged against

The brief asks for the simplest architecture that meets actual and projected requirements. "Actual" is the doc 05 baseline. "Projected" is stated here as an explicit assumption set; R2 is the only one that drives sizing.

| ID | Requirement | Value | Label / source |
|---|---|---|---|
| R0 | Solana now: frames/s mean / p95 / peak hour / 5-min max | 437 / 662 / 690 / 872 | [Measured] doc 05 1.1 |
| R0 | Solana trade rows, CH ingest | 237 rows/s = 20.5 M/day; 0.542 rows per frame | [Measured] doc 05 baseline table; ratio [Modelled] |
| R0 | Indexer CPU / memory | 2.52 cores mean (limit 7); 14.8 GiB p50, 19.2 GiB p99 (limit 20 GiB); 5 OOMKills in 7 d | [Measured] doc 05 2.1, PA-03-04 |
| R0 | Redis / WS / bots | 8.9k commands/s, 27.8 MB/s in; 21-35 `/ws` sessions, 1.64 MB/s egress; 577 bot tasks, 3,002 bot trades in 72 h | [Measured] docs 05, 08, 09 |
| R0 | Frame trend | falling about 30% in 14 days (50.1 M to 36.5 M per day) | [Measured] doc 05 1.1 |
| R1 | 12-month planning case | Solana mean x2 (874 frames/s), Robinhood live at 7% of Solana trade rows, WS sessions x10 | [Judgement]; the 14-day trend points down, so x2 is generous |
| R2 | Stress case used to size options | **Solana 3x peak hour = 2,070 frames/s = 4.73x the mean**, needing 8.3-11.9 cores of indexer work (4.00-5.75 ms/frame) | [Modelled] doc 14 2.3; arithmetic `capacity-multiples.md` |
| R2 | Robinhood | 7% of Solana: 31 frame-equivalents/s now, 145/s at R2 (sensitivity 30%: 131 now, 621 at R2) | [Modelled]; 7% is September, stale (doc 11 B6.1); equal per-event cost is [Judgement] because EVM needs a receipt fetch per block (doc 11 B1.1) |
| R2 | Chain #3 | an EVM L2 at 30% of Solana: 131 fe/s now, 621 at R2 | [Judgement] |
| R2 | Recovery | after a 269 s freeze at the mean rate, drain within 40-150 s (doc 14 2.4); a 3x-peak backlog proportionally longer | [Modelled] |

Not covered by any measurement: WS sessions above 47 (the 7-day peak), per-chain Redis bytes, any hot-token event. Those are in "Measurements not available".

### 2. Reading guide to the four options

Each option is a full system: ingest, processing model, persistence, Redis/messaging, serving, WS, execution, multi-chain seam. Diagrams follow CONVENTIONS section 4 with the task's polarity: **solid arrow or plain box = exists today and is kept; dashed arrow or dashed box = new or changed**. One diagram per option (the single-plane-per-diagram rule is relaxed deliberately: the point is to see the whole system differ). Costs are $/month deltas on the run-rate with price assumptions A-1..A-9 in `evidence/15-options/cost-model.md`.

Production invariants used in the migration tables: **I1-I12** are doc 09's (I1 no double execution, I2 no lost fill, I3 ledger = chain, I4 one owner per bot, I5 stale signals do not drive entries, I6 commands at most once and in order, I7 funds reserved before spend, I8 exit possible while a position is open, I9 paper never touches chain, I10 facts delivered once, I11 deploy does not strand a trade, I12 persist atomic per fill). **D1-D8** are doc 12's (D1 every parsed trade stored exactly once, D2 rollup identity, D3 every live frame reaches the browser or the browser knows it did not, D4 security state fails closed, D5 detection, D6 rebuildable from backup or replay, D7 chain-correct identity, D8 per-mint fills applied in on-chain order). **W1-W6** are data invariants taken from docs 02/03/04/07: W1 trades row identity `(mint, slot, signature, event_index)` with idempotent re-insert and `CH_LIVE_LANE_DEDUP` (docs 04, 07); W2 the confirmed-slot gate holds rows until the slot is confirmed (PA-02-03); W3 a dropped CH row is noted in the frontier and repaid by `gap_heal`, which writes ClickHouse only (PA-03-16, doc 02 section 6); W4 the exact-counter overlay and per-card anchor refuse duplicates the registry cannot dedupe (PA-03-14, 24,142 refusals in 7 d); W5 one indexer leader per epoch (leader epoch row in Postgres, PA-04-12); W6 the 100,000-entry writer queue plus 48 GiB WAL never blocks the fold (PA-03-16, PA-04-09).

Proof patterns the codebase already has, referenced as P1-P6: **P1** tee replay on ft-1 or staging (docs 02, 14 E1; staging tee is a 25% sample, st#3429, and staging never connects to Helius); **P2** shadow-standby cutover with `aborted_*` reasons (doc 03 PA-03-11/-12); **P3** env-flag-gated cutover (`CH_*`, `ST_RESUME_FROM_FRONTIER`, `ST_BOARD_PAGES`; doc 04 prod config); **P4** shadow routing counters (`st_indexer_ingest_tx_route_would_lane_total`, doc 03 section 14, doc 14 E2); **P5** previous-table relayout with refill (`*_relayout_next`, doc 05 3.2, PA-05-10); **P6** per-card digest comparison (doc 14 E9; the harness does not exist yet) and scratch databases in ClickHouse (`scratch_*`, doc 07 PA-07-03).

### 3. What the options do not decide: the common Stage 0

[Inferred] Mapping doc 12's top 20 to the option that touches it. "Common" means the same change is required in A, B, C and D, and no processing model substitutes for it.

| Rank | ID | Failure | Fixed by | Option-dependent? |
|---:|---|---|---|---|
| 1 | FM-SO-01 | candles flood and over-tight edge rule | edge rule policy, per-route budgets (doc 10) | no |
| 2 | FM-RM-09 | Redis unauthenticated, flat network | auth, NetworkPolicies (docs 01, 06) | no |
| 3 | FM-BX-02 | buy re-sign after blockhash expiry | status-read semantics (doc 09 PA-09-03) | no |
| 4 | FM-SO-03 | one shared 89-key Secret | split Secrets (doc 01 PA-01-03) | no |
| 5 | FM-BX-08 | persist-after-land | transactional `record_buy`/`record_sell` (I12) | no |
| 6 | FM-PS-01 | CH disk full in about 3 days | backup, `wallet_tracker` placement (doc 07 PA-07-01/-02) | no |
| 7 | FM-PS-09 | PG pool, 176-254 clients over 20 server connections | per-service budgets, auth cache (docs 07, 10) | no |
| 8 | FM-RM-02 | `swap:idem` fails open on Redis error | fail closed, then Postgres authority (doc 06) | no |
| 9 | FM-PS-10 | PG restart with cold cache | pool/cache design (doc 07 PA-07-05) | no |
| 10-12 | FM-SO-04/-06/-14 | privileges, no NetworkPolicy, Supabase exposure | security audit | no |
| 13 | FM-RM-01 | Redis memory full under `noeviction` | isolate/shrink the mirror (doc 06 options 2, 2b) | no (C removes the mirror by a different route) |
| 14 | FM-SO-05 | admin surfaces without source ranges | LB ranges | no |
| 15 | FM-WS-04 | unnumbered frame classes | doc 08 closing item (a) | no |
| 16 | FM-IN-12 | processed-commitment phantoms reach live consumers | gate the live path (PA-02-03) | **yes**: A needs an explicit extra gate; B's publication stage and C's height markers make it structural |
| 17 | FM-IX-02 | read-runtime task accumulation | read-plane shedding, isolation of HTTP from the fold | partly: isolation of the read plane is outside the processing model (doc 14 section 7) |
| 18 | FM-IX-06 | HOL blocking | 2a/2b (A), keyed pool (B, D), log (C) | **yes** |
| 19 | FM-IX-12 | `CH_*` flip, 269 s no-writer window | decouple the fold from the CH DDL (writer stage + WAL spill) | **yes**: A's 2a-2e do not touch it (PA-14-02); B stage 4, C sink, D seam 2 do |
| 20 | FM-PS-14 | position-card recompute saturates the pool | query fix, pool budget | no |

17 of 20 are option-independent [Inferred from the "fixed by" column; each is Measured in its source doc]. The cascade with the largest blast radius (Redis full, three money/security guards off at once, doc 12 section 4 cascade 1) and the pool-collapse cascade (cascade 4) are entirely in the common set. **Sequencing constraint inside the common set [Inferred]:** moving `swap:idem`, `auth:revoked` and `botcmd` authority to Postgres (doc 06 option 4) before the pool is budgeted (PA-07-06) would turn a Postgres pool collapse (cascade 4) into a money-guard failure. The pool budget comes first, or the guards fail closed in the meantime.

Every option below assumes this Stage 0 is done, and none of the option costs include it. Its price is in `cost-model.md` ("Common to every option").

### 4. The multi-chain seam: isolation level, decided once for all options

Doc 11 B6.2 gave the axes; this is the decision with numbers. The three settings on the isolation dial:

| Setting | Meaning | Marginal infra per added chain | Doc 12 "widened" rows remaining (of 32) |
|---|---|---:|---:|
| I0 | one process, one set of stores, `chain` as a column/prefix | about 0 (more heap in the same pod: Robinhood at 100k tokens = 1.52 GB live, 2.69 GB RSS, [Modelled] 15.2 KB/card x 1.77, against 16.1 of 20 GiB used) | 32 |
| **I1** | **process per chain; shared Postgres (`chain` column), shared Redis bus with `{chain}:` prefix, CH family database per VM family on a shared server, per-chain provider budget and breaker, chain-first keys in new tables** | **$130 (A-1)** + share of the second CH server | **20** |
| I2 | I1 plus per-chain Redis, per-chain ClickHouse server, per-chain ws pods | about $130 + 130 + 195 + 65 = $520 (A-1 twice, E4 + small disk, a ws pod share) | 7 |

How the 32 move (all [Inferred]; the categorisation is mine, the rows and their "why" are doc 12 section 5): process-per-chain removes FM-IX-01, -06, -08, -12, -13 (heap, HOL, poison event, shared DDL writer, shared 16,384 broadcast buffer); chain-first identity removes FM-IN-04, -13, FM-IX-09, FM-PS-08, FM-RM-12, FM-BX-20; a per-chain provider budget removes FM-IN-09. That is 12, leaving 20: FM-IN-10, FM-IX-15, FM-BX-08/-13/-15, FM-PS-01..06, FM-RM-01/-02/-03/-08/-09, FM-SO-01/-03/-09, FM-WS-05. I2 would additionally remove the six ClickHouse rows, the five Redis rows, FM-WS-05 and FM-IX-15, leaving 7.

Decision, and why I1 and not I2 as the default [Judgement supported by Measured inputs]: (a) volume does not justify per-chain stores (31 fe/s now; ft-1's whole lane used 1.19 cores and 5.9 GiB including its own ClickHouse, doc 11 B6.1); (b) the prior review already classed per-chain ClickHouse clusters by default as unnecessary (`architecture-review.md` section 4); (c) ClickHouse separation is wanted anyway for another reason: `wallet_tracker` (207 GiB, +150 GB/day, 23% of local bytes) must leave the trading volume (PA-07-02, Part C of doc 07), and the EVM family database can sit on that second server at no extra server cost; (d) the Redis mirror, not the bus, is what fills Redis (PA-06-01), and the EVM lane has no mirror yet, so a per-chain Redis buys nothing until it does; (e) the 20 remaining rows are mostly Stage 0 items (auth, secrets, pool budgets, backup) that are fixed once for all chains rather than per chain. I2 is a trigger-gated escape (section 10), not a default: at five chains it costs 5 x 520 = $2,600 against I1's 5 x 130 + one shared second ClickHouse (about $310) = $960 ([Modelled], A-1..A-5).

Identity: `(chain, family-canonical address)` per doc 11 B1; `event_id = blake3_128(chain || tx_ref || position || ordinal || kind)` per ADR-014 and doc 11 B1.1; ordering key `ChainCursor` per chain, no cross-chain order. **Deferral rule [Inferred from doc 11 B1.3]:** Solana base58 and EVM `0x...` strings cannot collide, so chain #2 (Robinhood, an EVM family) needs chain-first keys in its **own** tables (`pulse_evm`, prefixed Redis, `chain` column in Postgres bot tables) but does **not** require relaying out the existing Solana `pulse.*` rollups. The relayout is required only when a second EVM chain appears (address collision, doc 11 B1.3 candles/holder rows). That defers a relayout that needs a previous table and a refill (the `*_relayout_next` tables wrote 102.5 M + 35.9 M + 10.2 M + 3.9 M rows in 72 h, doc 05 3.2; how much of the +144 GB/24 h disk jump they caused, versus the `wallet_tracker` burst, is not separable, PA-05-10 vs PA-07-02) to the point where it is forced. It is a trade: Solana tables would stay chain-less; a Solana-aware query that forgets the family prefix is a correctness risk guarded only by the type of the identifier.

The EVM adapter boundary is as in doc 11 B2: below `ChainEvent` per VM family (transport, decode, discovery, finality tracker), above it chain-neutral; execution and signing are a separate adapter family. Doc 11 Part C questions 1-3, 5-8 and 12 (scope, read vs write, venues, parity, latency promise, reorg stance, counters tier, chain #3 family) change option costs and are listed in the unresolved questions; no option below needs them answered to start Stage 0 or the Solana fixes.

### 5. Option A: incremental evolution

**Definition.** Keep the shape the code has today and correct the proven bottlenecks, in the order doc 14 section 9.1 fixed: 2d sweeps off the ingest workers, 2e parser pre-dispatch / key-table reuse / allocator, 2a lane-0 split by primary mint, 2b `try_send` with bounded spill, 2c evictor tiers. Apply docs 06/07/08/09/10 fixes as Stage 0 (section 3). Add Robinhood as a second `st-indexerd` process with the EVM adapter reconciled onto main (ADR-015), writing `pulse_evm`, with prefixed Redis channels and a `chain` column in Postgres.

| Plane | Option A |
|---|---|
| Ingest | unchanged: one LaserStream subscription at processed commitment + `helius-ams` failover, `from_slot` frontier resume (docs 02, 03). Robinhood: WSS `newHeads` + `eth_getBlockReceipts` by range in its own process, own provider budget and breaker |
| Processing model | four ordered lanes over one shared `TokenRegistry`, one recv task; fixes 2a-2e; sweeps off ingest workers; spill instead of stall once 2b lands |
| Persistence | ClickHouse unchanged for `pulse.*` (writer queue 100k + 48 GiB WAL); backup added; `wallet_tracker` and `pulse_evm` on a second server; Postgres keeps money, gets idempotency/auth/command authority; `chain` column added to bot tables |
| Redis / messaging | pub/sub bus unchanged; registry mirror (2.77 GB, 81.5% of memory) moved to its own instance or shrunk by cold-prune; auth enabled; no broker (doc 06 option 7: "No") |
| Serving | indexerd keeps terminal HTTP (candles 731,242 and snapshot 174,927 requests in 72 h, doc 05 4.6) with read-plane shedding; st-api gets pool budgets and an auth cache (docs 07, 10) |
| WS | unchanged architecture (doc 08: "no new delivery architecture is indicated"); number the unnumbered classes, cut per-pod firehose ingress |
| Execution | botd single replica, Recreate; I-series fixes (persist atomic, status-read semantics, sell breaker); EVM execution deferred until doc 11 Part C Q2 |
| Multi-chain seam | namespacing + second lane: process per chain, family database, prefixed channels, shared Postgres/Redis bus (isolation I1, section 4) |

```mermaid
flowchart LR
  HEL[Helius LaserStream A + ams failover] --> IDX[st-indexerd Solana<br/>4 lanes, shared registry, terminal HTTP]
  IDX --> CHW[CH writer: 100k queue + 48 GiB WAL]
  CHW --> CH[(ClickHouse A: pulse, trading volume)]
  IDX --> BUS[(Redis bus: pub/sub, cache)]
  IDX -.-> MIR[(Redis mirror: own instance)]
  BUS --> WSS[st-ws-server x2]
  WSS --> FE[Browsers]
  BUS --> BOTD[st-botd x1]
  BOTD --> PG[(Postgres)]
  API[st-api x2-3] --> PG
  API -.-> PG2[swap idem, auth revoked, command authority in Postgres]
  ALC[EVM provider: newHeads + receipts] -.-> RIDX[st-indexerd robinhood<br/>EVM adapter, own process]
  RIDX -.-> CHB[(ClickHouse B: pulse_evm + wallet_tracker)]
  RIDX -.-> BUS
  CH -.-> BKP[(backup, separate account)]
```
Legend: solid = exists today and is kept; dashed = new or changed. Redis mirror, backup, second ClickHouse server, Postgres authority and the Robinhood process are the new parts; the Solana processing model is the existing one with flag-gated fixes.

**Evaluation (every PHASE 9 criterion).**

| Criterion | Assessment | Label |
|---|---|---|
| End-to-end latency | Unchanged from baseline: p99 wire lag 66 ms, queue wait 87 ms, ingest lag 2.45 s (doc 02 section 9); CH-visible p50 4.1 s / p99 10 s set by the 5 s batch age (doc 04); publish-stamp to `ws_sent` p50 4-25 ms (doc 08); browser `client_received` p95 2.88 s, cause not separable (PA-08-13). 2a trims queue wait under skew. In a burst the lag grows 0.18-0.70 s per second of burst because the recv task stalls every lane (doc 14 2.3). | Measured (baseline), Modelled (burst) |
| Throughput and burst | Ceiling = process CPU, 1,217-1,750 frames/s on 7 cores (2.8-4.0x mean, 1.8-2.5x peak hour); 2a lifts the lane bound from 1,556 to at most 3,345 but the CPU binds first (PA-14-01). R2 (2,070/s) needs about 13 usable cores: 2,261-3,250 frames/s on a 16-vCPU node (`capacity-multiples.md`). Without 2b the overload mode is still a global stall; with it, spill. | Modelled |
| Correctness and ordering | Per-mint FIFO for single-mint transactions (399 of 533 tx/s); primary-mint rule fixes the primary mint of multi-mint transactions; the secondary stays as broken as today (8,792 out-of-order multi-mint fills in 7 d, D8, PA-03-15). No signature dedupe in the registry; W4 overlay is the only defence (PA-03-14). 2b is only safe with a repayment source because `gap_heal` repays ClickHouse only (PA-14-07). | Measured (today), Modelled (rule) |
| Recovery and replay | Unchanged: frontier resume + `from_slot` replay (conditional, PA-02-01), RAM-only derived state lost on crash (rooms, memory tail, trader books, counter overlay, F31), boot 227 s with no decomposition (PA-03-13), freeze up to 269 s from the `CH_*` DDL coupling (PA-03-12) which A's five fixes do not touch (PA-14-02). Catch-up after a freeze 40-150 s. | Measured, Modelled |
| Horizontal scalability | None: one leader, vertical only (D8 to D16). A key-range split is not enabled by A. | Measured (singleton), Judgement |
| CPU and memory efficiency | 2d/2e remove synchronous sweeps (30% of 96,117 slow handler calls overlap them) and cut 17 parser calls per frame at 4.1% match; gain in cores is a Hypothesis until E1/E4. Memory floor stays: 600,158 cards x 15.2 KB, RSS/live 1.77, 16.1 of 20 GiB; 2c only relabels tiers (419,777 "emergency" evictions vs 8,167 "budget"). A second chain must be a second process: 100k Robinhood tokens add 2.69 GB RSS to a pod with 3.9 GiB of headroom. | Measured, Modelled |
| Redis and DB load | Redis main instance falls to about 0.6 GB once the 2.77 GB mirror leaves; the 10-44 ms flush script (69% of command CPU, PA-06-05) leaves the bus (doc 06 option 2). Postgres gains `swap:idem`/`auth:revoked`/`botcmd` authority at trivial rates (`botcmd` 2,270 entries/day = 0.026/s) but only after the pool is budgeted (section 3). | Measured (inputs), Modelled |
| Network egress | No change: LaserStream 446 GB/day, Redis 7.2 TB in / 3.69 TB out per 72 h, WS 425.6 GB per 72 h (92% uncompressed pulse msgpack). Not discriminating between options. | Measured |
| Storage growth | No change from the processing model: `pulse.trades` +4.04 GiB/day, organic new parts about 48 GB/day. At R2 (linear) trades are 19.1 GiB/day and a 60-day hot window is 1.12 TB against a 1.08 TB local disk, so tiering or retention decides, not the option. Robinhood at about 1 M rows/day x 184 B/row = 0.18 GB/day if it avoids the ft-1 holder-snapshot rewrite (300x trade bytes, PA-11-16). | Measured, Modelled |
| Operational complexity | Lowest known: one extra Redis pod, one extra indexer process per chain, seven fixes each behind a flag. Open: alerts carry no chain label (FM-SO-09). | Judgement |
| Infrastructure cost | R1 +$130-260/month (Robinhood node $130; mirror co-located $0 or own node $130); R2 +$390-520 (16-vCPU node +$260). 3.4-6.8% / 10.3-13.7% of $3.8k. | Modelled |
| Migration risk | Low per step, many steps; table below. | Judgement over Measured invariants |
| Multi-chain isolation | I1: process per chain, 20 of 32 widened rows remain (section 4). A Robinhood failure cannot OOM or stall Solana; a Redis, CH or pool failure still hits both. | Inferred |
| Developer productivity | Small diffs in known files (`laser.rs`, `registry` sweeps, parser entry); no new abstraction; the 81,571-line `registry/mod.rs` is touched only for sweeps. Risk: two indexer flavours drifting unless ADR-015 single trunk holds. | Judgement |
| Failure blast radius | Solana indexer failure still stops all Solana consumers (one leader, no ring, shared broadcast buffer lag 5.14 M drops/7 d, PA-04-08). Robinhood failure is contained to its process. Shared planes unchanged. | Measured (current), Judgement |

**First bottleneck.** Memory at today's traffic (RSS 80% of limit, five OOMKills in 7 d; PA-03-04); then process CPU at 2.8-4.0x the mean; ClickHouse disk and Redis bytes follow at R2 (section 9).

**Migration steps, invariants at risk, proof.**

| Step | Change | Invariants at risk | How it is proven safe |
|---|---|---|---|
| A1 | Redis mirror to its own instance / cold-prune | W5 (the Lua fence is no longer atomic with the lock, doc 06 option 2), D6 (boot hydrate path), D4 if the move reorders auth state | P3 flag for mirror target; dual-write to both and compare `HLEN` + sampled field digests for 24 h; P2 shadow standby boots from the new mirror before taking the lease; staging restart via P1 |
| A2 | Pool budget, then `swap:idem`/`auth:revoked`/`botcmd` authority to Postgres | I1, I6, I7, I12, D4; FM-PS-09 | shadow claim in Postgres while Redis stays authoritative, count disagreements; fail-closed flag; canary by user flag; remove the Redis path only after zero disagreements over an agreed period |
| A3 | 2d: sweeps off ingest workers | W4 (counter overlay), card eviction semantics | P1 with E1 harness; slow-handler count (96,117 per 7 d) before and after |
| A4 | 2e: pre-dispatch, key-table reuse, allocator | D1 (a skipped parser loses events), W1 | dual dispatch on the tee, per-venue `decode_funnel{parsed}` and event sets must be identical (zero diff gate); E4 for the allocator (RSS/live <= 1.35) |
| A5 | 2a: primary-mint routing | D8, W4 | P4 would-lane counters (E2), then per-class flag; out-of-order fill rate (17,759 per 152.4 M baseline) must not rise |
| A6 | 2b: `try_send` + bounded spill | D1, W3, W6, I5 (old frames replayed after spill), W4 | P1 fault injection (stall the fold, spill depth bounded, drain order), card digests equal to an unstalled run (needs P6 harness); never shed money-path updates |
| A7 | 2c: evictor tier relabel | W4 (eviction destroys state), exact-counter distrust | eviction counters by tier; thin re-adoption rate before and after |
| A8 | Robinhood process (ADR-015 reconcile of ft-1) | D7, D1, W1 for `pulse_evm`, FM-IN-13 reorg | registry `enabled=false` dark run into a scratch DB; compare with ft-1 for 7 days; reorg injection from recorded heights; no user exposure until parity gates |
| A9 | `chain` column on bot tables | I1 (unique `(bot_id, mint, side, slot)`), I2 | nullable column, backfill `solana`, new unique index built concurrently and violations counted before enforcing; migration-collision CI (ADR-015) |

### 6. Option B: modular partitioned processing

**Definition.** Doc 14 candidate 6 in full: five stages, each with one bound and one overload policy: (1) a byte-bounded ring that never blocks the socket, (2) a decode pool with program-id dispatch behind a `DecodeContext` read interface, (3) a keyed partition pool (P = 32-64) with leased partitions and a priority control lane over a tiered card store (active in RAM, parked compact), (4) a persistence stage whose writer queue plus WAL decouples the fold from ClickHouse DDL, (5) a publication stage with per-consumer coalescing queues and per-mint fairness. Includes A1-A9 as prerequisites.

**Decision asked by the task: per-chain worker pools over shared stores, or per-chain stores?** Per-chain worker pools (one process per chain, each with its own ring, partitions, pool and standby) **over shared stores at isolation I1**: shared Postgres with a `chain` column, shared Redis bus with `{chain}:` prefix and a per-chain mirror if and when that chain has one, ClickHouse family database per VM family on the second server (shared by EVM chains), chain-first keys in every new table. Justification is section 4: 12 of 32 widened rows are removed by process-per-chain plus identity; the extra 13 that per-chain stores would remove cost about $390 more per chain ([Modelled] 520 - 130) to protect against failures the measured volume (7%) does not make likelier. Per-chain worker pools also fit B naturally because the keyed partition pool is per process.

| Plane | Option B |
|---|---|
| Ingest | ring + spill in front of decode, so the socket never stalls (doc 14 4.6); provider `from_slot` replay refills the ring on restart where anchored; per-chain adapter |
| Processing model | stage 2 decode pool; stage 3 partitions leased by workers, one worker per partition at a time (per-key FIFO, work-conserving), control lane for BlockMeta/accounts; per-lane handler state (slot-time cache, Pyth gate) becomes per-worker; card store tiered; multi-mint: key by primary mint first, decompose per mint after `DecodeContext` exists |
| Persistence | stage 4: fold `try_send`s to the writer; the writer pauses on DDL while the WAL spools (48 GiB); same ClickHouse, same W1/W3 repayment; Postgres as A |
| Redis / messaging | as A (mirror isolated, bus pub/sub, no broker); stage 5 coalesces and sheds pre-warm rooms first (54% of produced events are room frames, 3.96 per fill, for 29 viewed rooms, doc 14 2.6) |
| Serving | as A; indexer HTTP read plane should leave the process (separate decision, doc 14 section 7) |
| WS | as A plus fed by compact state deltas from stage 5 instead of `Arc<TokenState>` on one shared 16,384 broadcast |
| Execution | as A |
| Multi-chain seam | process per chain, per-process partitions, shared stores I1; `ChainEvent` at the stage 2/3 boundary |

```mermaid
flowchart LR
  HEL[Helius LaserStream A] --> RING[Stage 1 ring: byte-bounded, spill]
  RING -.-> DEC[Stage 2 decode pool + DecodeContext]
  DEC -.-> PART[Stage 3 keyed partitions P=32-64 + control lane]
  PART -.-> FOLD[fold workers lease partitions]
  FOLD -.-> CARDS[(tiered card store: active RAM / parked)]
  FOLD -.-> WQ[Stage 4 writer queue + WAL, decoupled from DDL]
  WQ --> CH[(ClickHouse A)]
  FOLD -.-> DQ[Stage 5 per-consumer queues, coalescing, per-mint fairness]
  DQ --> BUS[(Redis bus)]
  IDXH[terminal HTTP read plane] -.-> CARDS
  BUS --> WSS[st-ws-server x2]
  WSS --> FE[Browsers]
  BUS --> BOTD[st-botd x1]
  BOTD --> PG[(Postgres)]
  ALC[EVM provider] -.-> REV[Robinhood worker pool: own ring, partitions, pool]
  REV -.-> CHB[(ClickHouse B: pulse_evm)]
  REV -.-> BUS
  CARDS -.-> MIR[(mirror / checkpoint)]
```
Legend: solid = exists today and kept (ClickHouse, bus, ws-server, botd, Postgres, the writer-to-ClickHouse edge); dashed = new or changed. Doc 14's own caveat applies: the stage bounds are dashed on purpose; none exist as separate stages today except the writer queue and WAL.

**Evaluation.**

| Criterion | Assessment | Label |
|---|---|---|
| End-to-end latency | Steady state equal to A (in-process hops are sub-ms to ms; handler 0.79-1.31 ms, doc 14 F4). Two extra hand-offs (ring, decode pool) add scheduling cost per frame that is not measured, expected well below the 1.06 ms handler (doc 14 R1, Judgement). Under burst: lag is bounded per stage instead of a global stall. | Measured (baseline), Judgement (hand-off cost) |
| Throughput and burst | Lane bound removed (P >> 4, work-conserving); one hot mint is capped at one worker, about 945 updates/s, above any observed per-mint rate (E3 unrun). The CPU bound remains: 5.2-7.4x the mean on 13 usable cores, 2.8-4.0x on 7 (`capacity-multiples.md`). B survives R2 on a 16-vCPU node; it does not exceed A's CPU ceiling per core. | Modelled |
| Correctness and ordering | Per-mint FIFO via per-partition leases; slot barrier = P markers per slot (2.5 slots/s x 64 = 160 items/s, negligible); strict per-mint order for both mints only after decomposition, which needs a parse stage independent of registry state (PA-14-05). Until then equal to A. | Modelled |
| Recovery and replay | Ring + spill absorb a freeze up to the spill budget; catch-up 40-150 s; writer stage decouples the 269 s DDL freeze (PA-03-12) from the fold (PA-14-02). Parked cards are a checkpoint of idle state; active state is still lost on crash. Boot reduction cannot be credited until E10 decomposes the 227 s. | Modelled, Unknown (boot) |
| Horizontal scalability | Not horizontal itself; the keyed partition is the prerequisite for a key-range split into two processes (ADR-011 "revisit when") with an aggregator for boards/cohorts. That split doubles the ceiling for another XL step. | Judgement |
| CPU and memory efficiency | Parking: 2.5-7.3 GB live (4.4-12.9 GB RSS) if the 527k cards without a 24 h ring hold a 1.35 KB parked form; the bytes-per-card split is Unknown (E5). Decode pool pre-dispatch removes redundant parser work (gain Hypothesis, E4). Cost: cards still cloned per write; un-park p99 times rate must stay under 5% of one worker (E7). | Modelled upper bounds |
| Redis and DB load | As A, plus stage 5 can shed pre-warm room frames and coalesce: Redis input 27.8 MB/s (7.2 TB/72 h) with 7.17 TB unattributed (doc 05 4.1); at R2 linear scaling 131 MB/s in, possibly near one Redis thread's network limit [Hypothesis]. Fairness at the producer is B's strongest Redis lever; D can get most of it with a config change. | Hypothesis |
| Network egress | Not discriminating; coalescing may trim Redis and ws-server ingress (ws-server discards 87% of `ws_received`, PA-08-10) but that is also fixable by interest filtering at source. | Judgement |
| Storage growth | As A. | Modelled |
| Operational complexity | Higher than A: five stages with five sets of metrics, partition leases, spill sizing, per-partition lag. Medium-high per doc 14 R21. | Judgement |
| Infrastructure cost | Same node plan as A: R1 +$130-260; R2 +$390-520. The cost of B is engineering, not Azure. | Modelled |
| Migration risk | L (doc 14 R22). Seven steps beyond A, table below; `registry/mod.rs` is 81,571 lines and parse arms read registry maps (03 section 5.2). | Measured (size), Judgement |
| Multi-chain isolation | I1, same 20 of 32 as A. Per-process partitions add intra-chain fairness. | Inferred |
| Developer productivity | Worse than A during the migration (stage contracts, `DecodeContext` refactor of 17 parsers), better afterwards (stage-level tests, one bound per stage). | Judgement |
| Failure blast radius | Smaller than A inside Solana: a full partition blocks at most 1/P of mints; a slow publisher cannot hold the fold; a DDL flip cannot stop the fold. The Redis/CH/Postgres planes unchanged. | Modelled |

**First bottleneck.** CPU at 5.2-7.4x the mean on a 16-vCPU node (2.8-4.0x on today's 7 cores); then the next step is a key-range split. Memory moves from the first to a later bottleneck only if E5 confirms the parking gain.

**Migration steps beyond A1-A9.**

| Step | Change | Invariants at risk | How it is proven safe |
|---|---|---|---|
| B1 | name and bound the stages, metrics only | W6 | P3 flags; per-stage depth/lag metrics for a week before behaviour changes |
| B2 | keyed partition pool + leases + control lane + slot barrier | D8, D1 (barrier ordering with BlockMeta), W2 (confirmed gate reads slot state), I5 (lag), per-lane handler state | P4 shadow routing; P6 digests on the same recording between 4-lane and pooled runs (>= 99.99% of cards identical, E9 criterion); a P2 shadow standby running the pooled build and writing to scratch tables before it takes the lease |
| B3 | tiered card store (parking) | W4 and D2 (counters), board column indexes pinning cards for 7 days (doc 03 4.4), read latency of 145k token-card lookups/day | read-only shadow parked store populated in parallel and compared at each would-be un-park; E7 offline; per-tier flag |
| B4 | decode pool + `DecodeContext` | D1 (PumpSwap orientation, DAMM adoption, DLMM birth guards, quote book) | dual decode on the tee, event sets identical (zero-diff gate) |
| B5 | publication stage | D3, I10, `useq`/`seq`/`bar_seq` chains | dual-publish to shadow channels, compare sequence chains; `ws_room_frames_total{verdict}` baselines (374 M ok, 201 M unsequenced, gap 0, reset 29.1 k) must not regress; E8 |
| B6 | multi-mint decomposition | D8 strict, W4 | out-of-order counter for both mints falls to the single-mint level (3,821 per 7 d) or below; digest compare |
| B7 | writer stage decoupled from DDL | W1, W2, W3, W6, D1 | knob flip rehearsed on ft-1/staging with `gap_slots` required to stay 0 and spill depth bounded; P3 flag |

### 7. Option C: durable event log / stream processing

**Definition.** Doc 14 candidate 5 plus the rev-2 ADRs as written: the adapter normalises, dedupes and tags commitment, then writes a raw spool (ADR-013, Blob) and a canonical log (ADR-003/-004, Event Hubs Standard or Premium by bake-off, Redpanda Community 3 brokers as fallback; topics `evt/ctl/rt/dlq.{chain}.v1`, partitions 8/4/2). `st-state` per chain is an event loop per partition owning a key range, checkpointing `(cursor, state)` to a PVC mirrored to Blob (ADR-011) with a permanent warm standby; `st-sink` writes the confirmed view only with a `sink_batches` ledger; bots and display consume an in-cluster sequenced hot lane (ADR-017); Redis shrinks to disposable `redis-rt` (ADR-002).

| Plane | Option C |
|---|---|
| Ingest | `st-ingest-{svm,evm}` per chain: provider sessions, decode, event identity, dedupe, finality tracker; raw spool written from the socket tap; producer spool when the broker rejects |
| Processing model | out-of-process `st-state`, one event loop per key-range partition, checkpoint + cursor, replay to live edge before taking the lease; cross-token outputs (boards, cohorts) advance on complete heights via an aggregator |
| Persistence | `st-sink` per chain, confirmed-only, deterministic row versions, rollup partition rebuild on non-live insert; ClickHouse 1 shard x 2 replicas + 3 Keeper (ADR-005, optional here); backups |
| Redis / messaging | broker for durable lane; hot lane gRPC for display and bots; Redis only `redis-rt` pub/sub and caches; mirror removed (PVC checkpoint replaces it); money/security in Postgres |
| Serving | `st-market` read models from the checkpoint + `rt.{chain}` deltas (ADR-008); separable from C |
| WS | relays consuming `rt` frames; unchanged protocol |
| Execution | bots consume the hot lane; Postgres intents (ADR-017 decision 6) |
| Multi-chain seam | topic and sink per chain; lag and replay isolated per chain by construction; shared brokers/namespace as a new shared plane |

```mermaid
flowchart LR
  HEL[Helius LaserStream A] --> ING[st-ingest-svm: decode, event_id, dedupe, finality]
  ING -.-> SPL[(raw spool, Blob)]
  ING -.-> LOG[(canonical log evt/ctl.solana.v1)]
  ING -.-> HOT[hot lane: sequenced gRPC]
  LOG -.-> ST[st-state K partitions + warm standby]
  HOT -.-> ST
  ST -.-> CKP[(checkpoint PVC + Blob)]
  LOG -.-> SINK[st-sink confirmed-only]
  SINK --> CH[(ClickHouse A)]
  ST -.-> BUS[(redis-rt: pub/sub only)]
  BUS --> WSS[st-ws-server x2]
  WSS --> FE[Browsers]
  HOT -.-> BOTD[st-botd x1]
  BOTD --> PG[(Postgres: money, intents, epochs)]
  ALC[EVM provider] -.-> INGE[st-ingest-evm]
  INGE -.-> LOGE[(evt/ctl.robinhood.v1)]
  LOGE -.-> STE[st-state robinhood]
  LOGE -.-> SINKE[st-sink robinhood]
  SINKE -.-> CHB[(ClickHouse B: pulse_evm)]
```
Legend: solid = exists today and kept (ClickHouse, ws-server, browsers, botd, Postgres); dashed = new or changed, which in C is almost every processing edge.

**Evaluation.**

| Criterion | Assessment | Label |
|---|---|---|
| End-to-end latency | In-process hops today are milliseconds (doc 14 section 8 confirms ADR-017's premise). A broker hop is cited at 5-20 ms (ADR-017) and about 10 ms end to end on Premium at 1 MB/s (vendor benchmark, review section 5.1); no measurement exists in this environment. For ClickHouse the hop is invisible: 20 ms against a 5 s batch age is 0.4% [Modelled]. For display, C needs the hot lane so the broker is off the path, which means two delivery lanes per consumer, with gap detection and log fill. The state process moves behind a network hop from ingest. | Unknown (broker), Modelled (CH), Judgement |
| Throughput and burst | Ingest is never blocked by consumers; lag is a consumer offset. State capacity scales with partitions: K processes x the same per-process CPU ceiling (1,217-1,750 frames/s each on 7 cores). R2 needs 8.3-11.9 cores of state work, spread over K=2 state processes of 7 cores each. Broker at R2: 1.32 MB/s x 4.73 = 6.2 MB/s = 7 Standard TU [Modelled on ADR-004's stale 09-14 figure]. | Modelled |
| Correctness and ordering | Best on paper: total order per partition by `(slot, tx, idx)`, idempotent apply by `event_id`, `HeightMarker` completeness, confirmed-only sink, `sink_batches` ledger. **Unproven**: the fold is not shown to be a deterministic function of the log (parse arms read `pumpswap_pools`, `pending_pumpswap`, `bc_pda_cache`, `evicted_markets`, quote book; exact counters read a CH base; wall-clock fallback in `minimal_filters` mode; doc 14 4.5, E9 never run) and registry-dependent parse decisions would have to be logged as enrichment events for the log to be canonical. | Measured (code), Unknown (E9) |
| Recovery and replay | Strongest in principle: checkpoint + cursor, 7-day log, 30-day spool beyond provider replay (24 h vs 48 h inconsistent, finalized-only beyond 20 min, PA-02-06). ADR-011's boot target is 60 s; measured boot is 227 s with no decomposition (PA-03-13, E10). A full-card checkpoint at the 1.35 KB stand-in is 0.8 GB per pass = 13 MB/s sustained over 60 s, serialisation CPU unmeasured (doc 14 section 8). A permanent warm standby replaces the handover window but duplicates about 9 GB of live heap. | Modelled, Unknown |
| Horizontal scalability | Best: partitions map to processes; the aggregator for cross-token outputs is the choke (doc 14 R20). Standard Event Hubs limits (10 hubs per namespace, 4 topics per chain = 2 chains per namespace; ADR-004, not re-verified since 09-14) force a second namespace or Premium at chain #3. | Modelled, Unknown (current quotas) |
| CPU and memory efficiency | Worse per event: serialise/deserialise and log append per event, a second full copy of state on the standby, hot lane plus log. Parking is still possible but is a separate item. Retention check: 7 days at 1.32 MB/s = 798 GB; whether Standard's per-TU storage allowance covers it is **not verified** and would force Premium. | Judgement, Modelled, Unknown |
| Redis and DB load | Removes the 2.77 GB mirror entirely (PVC checkpoint instead), so Redis main falls to about 0.6 GB as in A, and the 10-44 ms flush script disappears. Postgres gets epochs, intents, `botcmd` authority as in A. Broker adds no Redis load. | Modelled |
| Network egress | Spool: 446 GB/day to Blob (same bytes as the provider transfer, 3.12 TB per 7 days uncompressed; compression ratio unknown). Zone placement unknown (`topology.kubernetes.io/zone` reports 0, doc 01), so inter-zone charges cannot be assessed. | Measured (input), Unknown (zones) |
| Storage growth | +3.12 TB hot (7 d) and +10.26 TB cool (23 d) for the spool, $55-165/month; log 798 GB at 7 days. ClickHouse growth unchanged by option. | Modelled |
| Operational complexity | Highest: broker, spool, canonical schema evolution (buf), `st-state` + standby, `st-sink`, hot lane, checkpoint mirror, reconciliation jobs `log<->CH` and `state<->CH`: about seven new runtime parts against one in A. | Judgement |
| Infrastructure cost | R1 +$725-935/month on Standard (broker $150-250, spool $55-165, standby $260, one extra stateless node $130, Robinhood $130); +$1,550-1,660 on Premium; R2 adds about $310-360; with the ADR-005 replica and Keeper +$440. 19-25% (Standard) to 44% (Premium) of $3.8k; 33% to 59% of the infra-only $2.8k. | Modelled (A-1..A-9) |
| Migration risk | XL (doc 14 R22): determinism, idempotency, log, checkpoint, projection rebuild, bots on a new lane. Table below. The step that moves the fold is reversible only until the old fold is deleted. | Judgement over Measured invariants |
| Multi-chain isolation | Strongest processing isolation: per-chain topics, sinks and state, lag and replay per chain. New shared plane: the namespace/broker, plus the same I1 shared stores: 20 of 32 widened rows remain, and one is added (broker outage). | Inferred |
| Developer productivity | Lowest: two delivery lanes, schema contract with breaking-change policy, replay tooling, distributed debugging; the prior review itself estimated 60-90 engineer-weeks for the whole rev-2 programme (an Inference by that reviewer). | Judgement |
| Failure blast radius | Ingest/state/sink fail independently, and a CH outage becomes lag not drops (W3 becomes offset lag). Against that: broker as a shared single plane for all chains, hot-lane/log divergence, and the standby/aggregator as new singletons. | Judgement |

**First bottleneck.** Not CPU. In order: (1) the E9 determinism result and the completeness of the replay source (gating, not capacity); (2) the aggregator for boards and cohorts (single process); (3) Event Hubs hub quota at chain #3 on Standard (2 chains per namespace), or Premium at $975/PU.

**Migration steps, invariants at risk, proof.**

| Step | Change | Invariants at risk | How it is proven safe |
|---|---|---|---|
| C1 | `ChainEvent` + `event_id` minted at the adapter | W1, D1, D7; sort key moves from `(slot, signature, event_index)` to `event_id` | dual-compute `event_id` beside the existing key and check 1:1 over 7 days on the tee; no ClickHouse schema change until the diff is zero |
| C2 | raw spool tap to Blob, best-effort and droppable | W6 (the tap must never block the socket); the tee tap point already exists | P1; frame-loss counter and socket stall time must be zero |
| C3 | produce to the log in shadow | D1 | reconcile produced events with the funnel `stored` and CH inserts (the existing reconciliation is 0.13%, doc 05 section 5 row 5) hourly; broker-outage drill with the producer spool |
| C4 | `st-sink` writes scratch tables, then flips | W1, W2 (confirmed-only by FinalityGate), W3 (log replay replaces `gap_heal` for the log window), D1, D2 | P6 scratch databases; row digests vs the live writer for >= 7 days; P3 flip with the live writer still running for rollback |
| C5 | `st-state` out of process with checkpoint | W4 (counters read a CH base), D2, I5, determinism (E9) | both fold paths run; per-card digests >= 99.99% (E9 criterion); P2-style cutover with a standby; this is the XL step |
| C6 | bots move from Redis signals to the hot lane | I5, I6, I4, I1, I2, I10 | dual-subscribe in paper mode (I9 keeps paper off chain), compare decisions for weeks; the gate-paused mechanism exists for the cutover moment; live only after equal decisions |
| C7 | retire the in-process fold and the mirror | D6 | irreversible without a rebuild from checkpoint + log; do last |

### 8. Option D: A now, B's seams reserved

**Why a fourth option.** Doc 14 ranks candidate 2 first and candidate 6 second "reached by 3 + parking + publication stage", with gates E1, E5, E7 unrun. Doc 12 shows the top failures are mostly outside the processing model (section 3). Doc 11 shows chain #2 is a failure-domain question at 7% volume. Together that argues for committing to a sequence with explicit triggers and only the seams that pay for themselves, rather than choosing an end state whose benefit depends on numbers nobody has measured. D is therefore a different decision procedure, and a different system from B: it deliberately does **not** build B's decode pool as a separate stage, B's publication stage, multi-mint decomposition, per-chain stores or any broker.

D = Stage 0 (section 3) + Option A's fixes in doc 14's order + Robinhood as a second process at isolation I1 (section 4) + seven seams, each valuable on its own and each cutting a later B or C step:

| Seam | What | Why it earns its place now | B or C step it makes cheaper |
|---|---|---|---|
| S1 | `ChainEvent` + `event_id` as an in-process type at the adapter boundary, dual-computed beside today's row key | required for EVM anyway (doc 11 B1.1; ft-1's `(block_number, log_index)` insert-once loses to an orphan/canonical swap, doc 11 B1.3 and A7); no broker | C1, B4 |
| S2 | writer decoupled from `CH_*` DDL: fold keeps running, WAL spools, writer resumes | the 269 s freeze is the larger part of the 296 s lag and no processing fix touches it (PA-14-02); the WAL (48 GiB) exists | B7, C4 |
| S3 | router keyed by `(chain, primary mint)` with P = 32 partitions assigned **statically** to the 4 workers (8 each); no leasing, no work conservation, no slot-barrier markers | 2a needs a key rule anyway; a partition key rather than a lane id is what a later work-conserving pool or key-range split needs; hash skew across 4 workers is accepted until E1/E3 say otherwise | B2 (leasing, barrier) |
| S4 | byte-bounded ring + bounded spill with a written shed order (pre-warm rooms first, never money-path updates) | 2b; spill sizing at R2 (overload of 2,070 - 1,750 = 320 frames/s x 11.8 KB per frame = 3.8 MB/s) is 2.3 GB per 10 min and 13.6 GB per hour [Modelled: 446 GB/day / (437.4 x 86,400) = 11.8 KB per frame], inside the 48 GiB WAL class of disk | B1, C2 |
| S5 | `DecodeContext`: parse arms read registry state only through one read interface (behaviour-preserving refactor of the 17 parsers' registry reads) | prerequisite for decomposition (PA-14-05), for a decode pool and for any canonical log; it also makes E9 testable | B4, B6, C1, C5 |
| S6 | parked card store: read-only shadow first, live only after E5/E6/E7 | the one memory lever that does not need actors (PA-14-06, PA-14-10) | B3 |
| S7 | publication: stop folding and publishing pre-warm rooms nobody views (config), coalesce at the bridge; no new stage | 54% of produced events are room frames for 29 viewed rooms (doc 14 2.6); Redis input is the largest byte mover (doc 05) | B5 |

```mermaid
flowchart LR
  HEL[Helius LaserStream A + ams failover] --> RING[ring + spill, shed order]
  RING -.-> ROUTE[router: key = chain + primary mint, P=32]
  ROUTE -.-> IDX[st-indexerd Solana: 4 workers, static partition sets, DecodeContext]
  IDX -.-> CARDS[(card store: active RAM, parked shadow then live)]
  IDX -.-> WQ[writer queue + WAL, decoupled from DDL]
  WQ --> CH[(ClickHouse A)]
  IDX --> BUS[(Redis bus)]
  IDX -.-> MIR[(Redis mirror: own instance)]
  BUS --> WSS[st-ws-server x2]
  WSS --> FE[Browsers]
  BUS --> BOTD[st-botd x1]
  BOTD --> PG[(Postgres: money authority)]
  API[st-api] --> PG
  ALC[EVM provider] -.-> RIDX[st-indexerd robinhood: ChainEvent in-process]
  RIDX -.-> CHB[(ClickHouse B: pulse_evm + wallet_tracker)]
  RIDX -.-> BUS
  CH -.-> BKP[(backup)]
  TAP[tee tap] -. option: spool, only after E9 .-> SPL[(raw spool)]
```
Legend: solid = exists today and kept; dashed = new or changed. The raw spool edge is a dotted option, not part of D until the determinism result exists.

**Evaluation (relative to A and B; absolute numbers as in sections 5 and 6).**

| Criterion | Assessment | Label |
|---|---|---|
| End-to-end latency | As A in steady state; bounded lag in a burst because the ring spills instead of stalling the socket. | Measured (baseline), Modelled |
| Throughput and burst | Same CPU ceiling as A and B (2.8-4.0x on 7 cores, 5.2-7.4x on 13); the lane-0 pinning of multi-mint traffic is gone (S3; hash skew across 4 static workers remains, E1/E3); overload mode is spill (2.3 GB per 10 min at R2 excess). R2 on a 16-vCPU node only if E1 shows the 4.00-5.75 ms/frame range binds. | Modelled |
| Correctness and ordering | As A plus `event_id` identity (S1) and a defined multi-mint rule (primary-mint first); strict per-mint decomposition is deferred until S5 and E2 show it is needed (8,792 out-of-order fills in 7 d, 1.2e-4 of fills). | Measured, Modelled |
| Recovery and replay | Catch-up 40-150 s as A/B; DDL freeze removed by S2; boot unchanged until E10; no replay source beyond provider `from_slot` + `gap_heal` until the spool decision; RAM-only state still lost on crash. | Modelled |
| Horizontal scalability | Not horizontal; S3 keeps the key-range split open without committing to it. | Judgement |
| CPU and memory efficiency | A's fixes; parking only where E5/E6/E7 say (up to 2.5-7.3 GB live); no decode-pool hand-off. | Modelled |
| Redis and DB load | As A, plus S7 which attacks the largest Redis byte stream by config (room frames 998/s of 1,832/s produced). The gain is a Hypothesis until per-channel bytes are counted. | Hypothesis |
| Network egress | Not discriminating. | Judgement |
| Storage growth | As A. | Modelled |
| Operational complexity | A plus ring/spill and per-partition metrics: low-moderate. | Judgement |
| Infrastructure cost | R1 +$130-260; R2 +$130-520 depending on E1 (the 16-vCPU node is bought only on evidence). 3.4-6.8% of $3.8k at R1. | Modelled |
| Migration risk | A's table plus S1-S7 below; every step is behaviour-preserving or flag-gated, none moves state out of process. | Judgement |
| Multi-chain isolation | I1: 20 of 32 widened rows remain, with the same escape triggers as A/B (section 10). | Inferred |
| Developer productivity | Close to A; S5 is the one large refactor, and it pays for itself in later steps. | Judgement |
| Failure blast radius | Between A and B: DDL freeze (FM-IX-12) and HOL (FM-IX-06) are structurally removed; publication still shares one process, so FM-IX-13 improves only by shedding pre-warm rooms. | Judgement |

**First bottleneck.** Memory at today's traffic (until S6 or the allocator fix lands), then CPU at 2.8-4.0x (7 cores) / 5.2-7.4x (13 cores). The triggers in section 10 say when the next structural step (B2/B3/B5, a key-range split, or the log) becomes justified.

**Migration steps beyond A1-A9 (S3 and S4 are extensions of A5 and A6, not extra steps).**

| Step | Change | Invariants at risk | How it is proven safe |
|---|---|---|---|
| S1 | dual-compute `event_id` | W1, D7 | 1:1 against the existing key for 7 days; identical to C1 without the broker |
| S2 | writer decoupled from DDL | W1, W2, W3, W6, D1 | rehearsed knob flip on ft-1/staging; `gap_slots` stays 0; spill depth bounded; P3 flag |
| S3, S4 | extend A5 and A6 (key = partition, ring in front of the router); same invariants as A5/A6 (D8, W4, I5, D1, W3, W6), no new ones | as above | A5's P4 shadow routing and OOO counters; A6's fault injection; P6 digests between lane and partition runs |
| S5 | `DecodeContext` | D1 | behaviour-preserving refactor; dual decode on the tee, zero-diff event sets |
| S6 | parking | W4, D2 | B3's shadow-then-live |
| S7 | stop publishing pre-warm rooms without viewers | D3, I10 | `ws_room_frames_total{verdict}` baselines; `rt_events_total{hop}` produced/published ratio (474.8 M / 390.7 M) tracked; a flag per room class |

### 9. Cross-option comparison

#### 9.1 First bottleneck, by traffic multiple

Multiples are of the 72 h mean (437 frames/s). All [Modelled] from `capacity-multiples.md`; E1 (marginal CPU per frame above 872 frames/s) has not run, so the CPU range 4.00-5.75 ms/frame is a bracket, not a confidence interval.

| | A | B | C | D |
|---|---|---|---|---|
| Lane bound | 1,556 frames/s (3.6x); up to 3,345 (7.7x) after 2a | removed (P >> 4, leased) | n/a | lane-0 pinning removed, 4 static workers (skew accepted) |
| CPU bound, 7 cores | 1,217-1,750 (2.8-4.0x) | same | 1,217-1,750 per state process | same |
| CPU bound, 13 usable cores | 2,261-3,250 (5.2-7.4x) | same, work-conserving | K x per-process | same |
| Meets R2 (2,070 frames/s, 4.73x) | only on the larger node | only on the larger node | with K = 2 | only on the larger node |
| Behaviour past the bound | recv task stalls every lane; lag +0.18-0.70 s per second (until 2b) | bounded per stage; spill; shed pre-warm rooms | consumer offset lag | bounded spill |
| Next structural step | a split needs S3/B2 first (not in A) | key-range split + aggregator | more partitions/processes | B2 leasing, then split, on trigger |
| **First bottleneck (ordered)** | memory (today, 80% of limit) > CPU 2.8-4.0x | CPU 5.2-7.4x (memory only if E5 fails) | determinism and replay source (gating) > aggregator > hub quota at chain #3 | memory (until S6/allocator) > CPU 2.8-4.0x |

Other planes at R2, the same for every option (linear scaling, upper bounds, [Modelled] unless stated): Redis input 27.8 to 131 MB/s and output 14.2 to 67 MB/s [Hypothesis that one Redis thread nears its network limit; per-channel bytes are Unknown, doc 05 4.1]; `pulse.trades` 4.04 to 19.1 GiB/day, a 60-day hot window 1.12 TB vs the 1.08 TB local disk; organic new parts 48 to 227 GB/day; Postgres pool of 20 server connections unchanged; Helius RPC already 83% of credits with 7.9 days to exhaustion (PA-02-05). **At R2 the indexer is not the first system to fail in any option**: ClickHouse storage, Redis bytes and the Postgres pool come first, which is why section 3 precedes the options.

Robinhood adds 31 frame-equivalents/s now (145 at R2, 621 for chain #3 at 30%): 0.07 and 0.33 of the Solana mean in a separate process, so it moves no option's first bottleneck; it moves ClickHouse write parts and Redis keys, the shared planes.

#### 9.2 Migration exposure

Step-invariant pairs (a crude size measure; derived from the tables in sections 5-8, C counts A1, A2, A8, A9 because the in-process fold fixes A3-A7 are not needed once the fold moves, D counts S3 and S4 as extensions of A5 and A6):

| Option | Steps | Pairs | Distinct invariants | Steps that change an ordering, state-storage, identity, parse or delivery mechanism | Last fully reversible step |
|---|---:|---:|---:|---|---|
| A | 9 | 24 | 16 | A5 (routing), A6 (spill), A7 (eviction), A8 (identity) | all (each behind a flag) |
| B | 16 | 41 | 20 | A5-A8 plus B2 (leasing + barrier), B3 (parking), B4 (decode), B5 (publication), B6 (decomposition), B7 | all, while the old paths stay |
| C | 11 | 33 | 19 | C1, C4, C5, C6, C7 (all five) | C6; C7 deletes the old fold |
| D | 14 | 36 | 20 | A5-A8 plus S1 (identity), S6 (parking, shadow first) | all |

The count does not rank the risk; the "mechanism" column does. B and C each change five or more mechanisms; D changes the same four as A plus two that are shadowed first. Invariants with the highest exposure in every option are W4 (exact counter overlay and eviction semantics, 4-6 steps) and D1 (4-6 steps); in C also I4/I5/I6/I10 because bots change lanes (C6), the only step in any option that touches bot ordering and ownership.

#### 9.3 Cross-chain blast radius by option (doc 12 section 5, 32 widened rows)

| Option | Isolation | Rows remaining widened | Added | Notes |
|---|---|---:|---|---|
| A | I1 | 20 | 0 | |
| B | I1 | 20 | 0 | intra-process fairness only; per-process partitions |
| C | I1 + per-chain topics | 20 | 1 (broker/namespace as a shared plane) | lag and replay isolation per chain, outside the 32 |
| D | I1 | 20 | 0 | |
| any | I2 | 7 | 0 | +$390/chain over I1; trigger-gated |

The processing model changes none of the 20. That is the single most useful number for the isolation question: *per-chain stores, not per-chain processing models, move the count.*

#### 9.4 Cost summary

| | Option | R1 (Solana + Robinhood, today's traffic) | R2 (3x peak hour) | % of $3.8k (R1 / R2) | % of $2.8k - $4.4k (R1 / R2) |
|---|---|---:|---:|---|---|
| A | incremental | +130-260 | +390-520 | 3.4-6.8 / 10.3-13.7 | 3.0-9.3 / 8.9-18.6 |
| B | modular partitioned | +130-260 | +390-520 | same as A | same as A |
| C | log (Standard Event Hubs) | +725-935 | +1,035-1,295 | 19.1-24.6 / 27.2-34.1 | 16.5-33.4 / 23.5-46.3 |
| C | log (Premium) | +1,550-1,660 | +1,860-2,020 | 40.8-43.7 / 48.9-53.2 | 35.2-59.3 / 42.3-72.1 |
| C | + CH replica + Keeper | +440 on either | | | |
| D | staged | +130-260 | +130-520 (the node only if E1 requires) | 3.4-6.8 / 3.4-13.7 | 3.0-9.3 / 3.0-18.6 |

All [Modelled]; price assumptions A-1..A-9 in `cost-model.md` are list-price recollections, not quotes, and exclude engineer time, provider contracts (Robinhood provider price Unknown, PA-11-12), discounts and credits. Uncertainty on the baseline: PA-05-17 (README $3.8k not reproduced; $2.8k infra-only, $4.4k with GitHub and Foundry). On any of the three denominators, A, B and D are within a node or two; C is a different order of spend. C's recurring component is also dominated by two items the evidence does not support buying yet: a permanent warm standby (+$260) and the broker.

#### 9.5 The Phase 7 cascades, option by option

Doc 12 section 4 drew five cascades. Which option changes which link [Inferred]:

| Cascade (doc 12 section 4) | A | B | C | D |
|---|---|---|---|---|
| 1. Redis full, three money/security guards off | Stage 0 (A1, A2) | same | mirror removed by PVC checkpoint (C7) but A2 still needed for the guards | same as A |
| 2. CH disk full, drops, gaps, healers write the same full store | backup + placement (Stage 0); W3 repay unchanged | same; writer stage keeps the fold running | the sink stalls as consumer lag while the 7-day log lasts, instead of drops (W3 becomes offset lag); beyond 7 days the spool is the only source | WAL spill (48 GiB class, bytes per hour [Unknown], so the time it covers is not known) keeps the fold running; same W3 |
| 3. Candle flood, read tasks, OOM, restarts, catch-up, lane saturation, stale signals | read-plane shedding (#4049 live); 2a/2b shorten catch-up to 40-150 s; I5 stale-frame gate in botd is a separate fix (PA-09-09) | catch-up bounded per stage; parking widens memory headroom 2.5-7.3 GB | standby tails the log, so promotion needs no registry rebuild; the read plane is still in whichever process serves it unless `st-market` is built | A's plus S2/S4/S6; the DDL leg of the chain is removed |
| 4. Pool collapse, auth, money routes | Stage 0 | same | same (Postgres is still the authority for intents and epochs, so C raises dependence on the pool) | same as A |
| 5. Deploy skew, botd crash loop | Stage 0 (probe/manifest alignment) | same | same | same |

C is better on cascade 2 and on the registry-rebuild leg of cascade 3, and nowhere else. Cascade 4 gets slightly worse under C: more state (epochs, intents, `botcmd`) moves to the pool that already fails.

#### 9.6 Scenarios (a preview for doc 16; none is a capacity measurement)

Frame rates are [Modelled] from the doc 05 baseline; CPU cores are frames/s x 4.00-5.75 ms (E1 unrun).

| Scenario | Frames/s | Cores needed | Result per option |
|---|---:|---:|---|
| S0 now (mean / peak hour / 5-min max) | 437 / 690 / 872 | 1.7-2.5 / 2.8-4.0 / 3.5-5.0 | all: within 7 cores; memory (RSS 80% of limit) is the live constraint, not CPU |
| S1 Solana mean x2, peak hour x2 (R1) | 874 / 1,380 | 3.5-5.0 / 5.5-7.9 | peak hour at the pessimistic 5.75 ms needs 7.9 cores > 7: A, B, D reach the CPU bound; E1 decides. C is unaffected only after the fold is split |
| S2 R2: peak hour x3 | 2,070 | 8.3-11.9 | A: lane 0 at 133% and CPU over limit (doc 14 2.3), needs the larger node plus 2a/2b; B, D: bounded lag on 7 cores, carried on the larger node; C: K = 2 |
| S3 Robinhood in its own process, 7% | 31 | 0.1-0.2 | negligible in every option; shared stores take the load |
| S4 single-chain spike: Robinhood launch burst x10 | 306 | 1.2-1.8 | contained in its process in A, B, C, D; shared ClickHouse parts, Redis keys and Postgres pool see it |
| S5 chain degraded (provider down or sequencer stalled) | 0 on that chain | – | A, B, C, D: Solana unaffected at the process level; healers compete for the shared RPC budget only if one key serves both (PA-11-12); the freshness alert must be chain-head-relative (doc 11 B5) |
| S6 backlog recovery after the 269 s DDL freeze, drain time = freeze x arrival / (capacity - arrival) | 437 or 690 arriving | – | at the mean: 105 s (lane bound), 90-151 s (CPU bound); at the peak hour: 214 s (lane), 175-352 s (CPU), 118 s on 13 cores. With S2 the 269 s freeze does not occur; the planned-deploy freeze (median 5.6 s) drains in 1-7 s |
| S7 high growth: Solana x5 mean, two EVM chains at 30% | 2,185 + 2 x 131 | 8.7-12.6 + 1.0-1.5 | A, B, D: second-process split or a larger node; ClickHouse and Redis fail first (9.1). C: partitions per chain; broker 7.4 MB/s (1.32 x 2,447 / 437) is 8 Standard TU, within limits, hub quota forces a second namespace |

#### 9.7 What Robinhood changes per option

| Robinhood fact (doc 11) | A | B | C | D |
|---|---|---|---|---|
| Replay is a block-range query on an archive endpoint (`eth_getLogs`, `eth_getBlockReceipts`); WSS has no replay | the EVM adapter re-walks from its own cursor; ft-1's heal ranges "never walked" must be built | same | the log adds a second replay source for the EVM lane, which already has one (the provider archive); the spool is not needed for replay on this chain | same as A |
| Reorgs / `removed:true`, depth-N views, sequencer soft finality | built in the adapter plus an in-process marker (ADR-009) | marker flows through stages | `HeightMarker` on the ctl topic is the natural carrier | S1 carries the marker in-process |
| 10 blocks/s, 4.63 logs/tx, 750 logs/s unfiltered; venue-filtered cost Unknown | one process; filter by factory/venue topics | same | one topic set per chain | same as A |
| Within-tx log index needs receipts, which changes the provider cost model | per-chain budget and breaker in the process | same | same | same |
| ft-1 holder snapshots wrote 300x trade bytes | do not port the pattern; holder state lives in the process (ADR-011 d7) | same | in `st-state` | same as A |
| Execution (nonce, gas, replacement, approvals) | separate adapter family; I1/I2 need EVM variants (FM-BX-02 partly, FM-BX-20) | same | same, bots on the hot lane | same as A |

For this chain the argument for a log is weaker than for Solana: the provider already is a complete, block-addressed replay source (doc 11 B4), whereas Solana's provider replay is conditional (PA-02-01). A log therefore buys the EVM lane less than it would buy the Solana lane, and the Solana lane is where E9 is untested.

### 10. Matrix, scoring and sensitivity

Scores 1-5 (5 best; for complexity, cost, migration risk and "simplest" higher is better) on the fifteen PHASE 9 criteria, with the basis in the evaluation tables above. Weights are Judgement: correctness, blast radius and migration risk 3; recovery, throughput, latency, CPU/memory, isolation, complexity, cost 2; the rest 1. File: `evidence/15-options/scoring.csv`.

| Criterion | w | A | B | C | D | Decided by |
|---|---:|---:|---:|---:|---:|---|
| Latency | 2 | 4 | 4 | 3 | 4 | Judgement: broker hop unmeasured |
| Throughput and burst | 2 | 2 | 4 | 4 | 3 | Modelled: stall vs bounded |
| Correctness and ordering | 3 | 3 | 4 | 3 | 3 | Modelled; C blocked on E9 |
| Recovery and replay | 2 | 2 | 3 | 4 | 3 | Modelled; C unproven (E9, E10) |
| Horizontal scalability | 1 | 1 | 4 | 5 | 3 | Modelled |
| CPU and memory efficiency | 2 | 3 | 5 | 3 | 4 | Modelled; parking gain unmeasured (E5) |
| Redis and DB load | 1 | 3 | 4 | 4 | 3 | Judgement/Hypothesis |
| Network egress | 1 | 3 | 3 | 3 | 3 | not discriminating |
| Storage growth | 1 | 3 | 3 | 2 | 3 | Modelled (spool) |
| Operational complexity | 2 | 4 | 3 | 1 | 4 | Judgement |
| Infrastructure cost | 2 | 4 | 4 | 1 | 4 | Modelled |
| Migration risk | 3 | 4 | 3 | 1 | 4 | Judgement over invariant list |
| Multi-chain isolation | 2 | 3 | 3 | 4 | 3 | Modelled/Inferred |
| Developer productivity | 1 | 4 | 3 | 2 | 4 | Judgement |
| Failure blast radius | 3 | 3 | 4 | 4 | 3 | Judgement |
| **Weighted total (max 140)** | | **88** | **102** | **80** | **96** | |
| Re-weighted for scale (throughput, horizontal, recovery 3; complexity, cost, productivity 1; migration 2; max 145) | | 82 | 107 | 95 | 96 | |
| Technical merit only (cost, complexity, migration, productivity removed; max 100) | | 56 | 76 | 71 | 64 | |
| Unweighted (max 75) | | 46 | 54 | 44 | 51 | |

Reading it honestly: **B is the best end state on technical merit under every weighting**, C overtakes A when scale is weighted and ties D, and D beats A in every weighting that includes any B-type benefit. D is below B because it deliberately stops short of B's decode pool, publication stage, leased pool and decomposition. The scores do not include option value: D can become B or reach C's log without redoing work (the S1-S7 seams), B cannot cheaply become D's cheaper position once its migration has started, and C's cost is mostly sunk before its first benefit. The scores also do not include the 17 of 20 option-independent failure rows, which no weighting of these fifteen criteria reflects and which decide *sequence*, not option.

### 11. Positioning against the prior proposals

`architect/data-platform/` rev 2 (target architecture, 17 ADRs, independent review) is essentially **Option C plus** `st-market`, multi-region edges, ClickHouse replicas and a control-plane distribution scheme. What this audit finds against it, with the doc 14 section 8 verdicts as the base:

| Prior claim or component | Verdict now | Evidence that changed or confirms |
|---|---|---|
| "Both lanes write ClickHouse directly; Redis is not between chain and ClickHouse" (target-architecture 1.1) | Confirmed | docs 03, 04, 06; Redis is the bus and the mirror, not the pipeline |
| "No durable boundary between decoded and consumed; every deploy is a hole" (1.2 #1) | Partly superseded | resume is on (`ST_RESUME_FROM_FRONTIER=1`), standby cutover exists, planned freeze median 5.6 s (PA-02-01, PA-03-11); the tail is the DDL coupling (269 s) and restart catch-up, which S2/2b address without a log |
| Raw spool + canonical log at the adapter (ADR-003/-013, ADR-004) | **Deferred: trigger-gated, not "required before a production multi-chain UI"** (review section 4) | no measured throughput case (docs 05, 06, 08); E9 never run; parse depends on registry (03 section 5.2); provider replay conditional (PA-02-01) |
| Event Hubs Standard/Premium vs Redpanda (ADR-004) | Not decided here; if a trigger fires, re-run the bake-off with this audit's rate (6.2 MB/s at R2) and the retention check (798 GB at 7 days) | quotas and prices not re-verified since 09-14 |
| `st-state` out of process with PVC checkpoint (ADR-011) | Direction confirmed, target unproven, deferred | boot is 227 s and undecomposed (PA-03-13, E10); 60 s target unreached; checkpoint cost 13 MB/s sustained, CPU unmeasured |
| Redis disposable `redis-rt`; money in Postgres (ADR-002) | **Confirmed and strengthened; first in order** | doc 06: mirror = 81.5% of memory; swap:idem fails open; 9.12 M `-OOM` replies |
| ClickHouse 1x2 + Keeper, backups first (ADR-005) | Backups and placement now; replica on trigger | no backup (PA-07-01); wallet_tracker burst (PA-07-02); per-chain CH clusters by default are "do not build" in the review and stay so |
| One process per chain, registry, `(chain, address)` identity (ADR-006) | Confirmed; this audit adds the deferral rule for Solana relayouts | doc 11 B1.3 |
| Reorg handling: HeightMarker, confirmed-only CH on every chain (ADR-009) | Confirmed for the EVM chain before any user-facing exposure | doc 11 B5; none of it exists in main for either chain |
| Event identity and completeness (ADR-014) | Confirmed; adopted early as S1 | doc 11 B1.1 |
| Single trunk (ADR-015) | Confirmed; A8 depends on it | doc 11 summary 5: 317 vs 11,004 commits of divergence |
| Hot lane (ADR-017) | Premise confirmed (hops are ms); **not needed unless the fold leaves the process (C)** | docs 14 section 8, 08 |
| `st-market` read models (ADR-008) | Separable from the processing choice; pursue as the read-plane isolation decision | doc 14 section 7; terminal HTTP is served by the ingest process (doc 05 4.6) |
| "Do not build yet": Kafka/Strimzi, NATS as system of record, Flink, lake, Redis Cluster, per-chain CH by default, service mesh | Confirmed | consistent with D |
| Review "required before a production multi-chain UI": canonical log, `st-state` split, `st-sink`, CH replicas, log<->CH reconciliation | **Challenged**; these become trigger-gated | PA-15-01, PA-15-03, PA-15-04 |

What stays true of the prior package is mostly its principles (correctness first, money in Postgres, isolation by chain, replayability as a goal, operational economy) and its identity/finality design. What this audit changes is *when* the log is built: from "before a multi-chain UI" to "when a named trigger fires", on the grounds that the measured workload, the unproven determinism and the 7% chain do not require it, and that principle 6 of the prior package itself (every component must remove more operational risk than it introduces at our team size) cuts against it.

### 12. Recommendation

**Adopt Option D as the architecture of record, with B as the named destination for the processing model and C as a trigger-gated option.**

Sequence (the detailed roadmap is doc 17):
1. Section 3 first, in the order the cascades imply: pool budget and auth cache, then money/security authority to Postgres (fail closed in the interim), Redis authentication and mirror isolation, ClickHouse backup and `wallet_tracker` placement, persist atomicity, secrets and NetworkPolicies.
2. Doc 14's order behind flags: 2d, 2e, 2a, 2b, 2c; with S2 (writer decoupled from DDL) early because it is the only change that removes the 269 s freeze.
3. Run E1, E3, E5, E6, E7, E10 (ft-1 or staging, read-only SELECTs for E3/E6) before committing to B2 (leased pool), B3 (live parking) or a larger node.
4. Robinhood as a process at isolation I1, registry-enabled dark first, with S1 identity, ADR-009 finality before any user exposure, and the doc 11 Part C answers in hand for execution.
5. Revisit the triggers quarterly or on any alert listed below.

**The three facts that decide it.**
1. **PA-15-01: 17 of the top-20 failure rows, including all of the top 15, are fixed identically in every option.** The processing model decides ranks 16, 18, 19 (and 17 in part). A choice that spends its first quarter on a log or a state split while Redis is unauthenticated and 85% full, the money guard fails open, ClickHouse has no backup and fills in about three days, and a 20-connection pool serves 176-254 clients would be fixing the wrong layer first.
2. **PA-15-04 and PA-15-05: C is blocked and B's extra over D is unmeasured.** C needs E9 (fold determinism, never run) and a complete replay source (provider replay conditional and inconsistent, `gap_heal` repays ClickHouse only) and a parse stage that does not read registry state (it does today). B's gain over D rests on E1 (marginal CPU per frame), E5 (bytes per card) and E2/E8, none run. The seams S1-S7 are worth doing regardless and make either step cheaper.
3. **PA-15-03: no measured throughput requirement justifies a broker**, and the failure is catch-up and restart shaped, not steady-throughput shaped. Indexer CPU 2.52 of 7 cores with 6.6e-5 throttling; Redis main thread 16.5% of one core; ws-server 0.15-0.18 core per pod; 17 indexerd restarts in 72 h; the freeze (269 s) is a ClickHouse DDL coupling that no log removes better than a decoupled writer stage does.

**What would change the recommendation (triggers, each measurable):**

| Trigger | Threshold (initial proposal; Judgement) | Moves to |
|---|---|---|
| T-cpu | indexerd CPU p99 > 70% of limit for 3 days, or inbound frames p95 > 1,000/s, or E1 shows marginal cost near 5.75 ms/frame and R2 is on the plan | B2 (leased pool) and a 16-vCPU node; then the key-range split |
| T-mem | RSS p99 > 85% of the limit after the allocator fix, or E5/E6 show >= 2.5 GB live recoverable | S6 live (parking) |
| T-lag | ingest lag p99 > 10 s for 3 days with no restart in the window, or a second hot-token event isolated by E3 | B2, B5 |
| T-pub | Redis input > 70 MB/s sustained, or broadcast lag drops > 1 M/day | B5 (publication stage) before any broker |
| T-det | E9 passes (>= 99.99% card digests identical) **and** a product requirement for replay (backfill tenants, a second independent state consumer, RPO below the ClickHouse batch age) | C1-C4 (spool + log + sink), not C5 |
| T-chain | 4 or more chains, or any chain above 50% of Solana's rate, or a hot EVM chain starving Solana (cross-chain incident) | I2 for that chain; re-run the broker bake-off if the log trigger also holds |
| T-product | doc 11 Part C answers: trading on Robinhood on day one, same-latency promise, or soft-finality display | adds an EVM execution seam and ADR-009 finality work earlier; the processing choice is unchanged |
| T-quota | Event Hubs quota at chain #3 (if C is chosen) | second namespace vs Premium decision |

What would **not** change it: a different weighting of the fifteen criteria (B stays best end state, D best staged path, C last under base weighting); a 7% to 20% change in Robinhood volume (still a process-isolation question); a better CPU-per-frame result (it moves T-cpu out, not the option).

**Which parts of this recommendation are Judgement and how they could be wrong.** The scores and weights; the isolation default (I1); the "13 usable cores"; equal EVM cost per event; the claim that parking is worth doing (depends on E5); the trigger thresholds. If E9 passes early and the product wants replay tenants, C's cost-benefit changes quickly and the S1-S5 seams are exactly what lets it start.

### 13. ADR list for doc 17

New ADRs to write under this package (`adr/ADR-A<nn>`; names provisional), with the prior ADR each touches:

| ADR | Decision | Touches |
|---|---|---|
| A01 | Processing model: staged convergence D, destination B, trigger table (section 12) | supersedes the sequencing of ADR-003/-004/-011 |
| A02 | No broker until T-det/T-chain/T-pub; if one is built, produce in shadow first (C1-C3) and use the bake-off gate | ADR-004 (deferred, not reversed) |
| A03 | Chain seam: process per chain, family database, `{chain}:` prefix, `chain` column, deferral rule for Solana relayouts, isolation I1 default and I2 triggers | ADR-006, ADR-015 |
| A04 | Money/security state authority is Postgres; Redis guards fail closed; sequencing after pool budgets | ADR-002 (confirmed) |
| A05 | Redis split: bus vs mirror; `allkeys-lru` on the bus once nothing durable remains | ADR-002 |
| A06 | Overload policy per stage: spill not drop, shed order (pre-warm rooms first), money-path never shed; repayment source for the registry | new (doc 14 PA-14-07) |
| A07 | Multi-mint ordering rule: primary-mint first, decomposition after `DecodeContext` | new (PA-14-05) |
| A08 | Card tiering / parking, gated on E5/E6/E7 | ADR-011 decision 6 |
| A09 | EVM finality and reorg stance (T0/T1/T2 views, confirmed-only CH, `removed:true`), pending doc 11 Part C Q7/Q8 | ADR-009 |
| A10 | ClickHouse placement: backups first; `wallet_tracker` and `pulse_evm` on a second server; replica only on trigger; chain-first keys policy for new tables | ADR-005, ADR-010 |
| A11 | Read-plane isolation: terminal HTTP out of the ingest process (`st-market` path) | ADR-008 |
| A12 | Execution adapter seam for EVM (nonce, gas, replacement semantics; I1-I12 restated per chain), pending Part C Q2 | ADR-006, doc 09 |
| A13 | Chain label on every metric and alert, per-chain budgets and breakers | new (FM-SO-09) |
| A14 | Raw spool: build only after E9; best-effort tap, droppable, never blocks the socket | ADR-013 |

Doc 17 should also carry the experiment list E1-E10 from doc 14 with owners, and make the ordering constraint of section 3 explicit.

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-15-01 | P1 | Open [Inferred] | 17 of the top-20 failure rows (all of the top 15) are fixed identically in every option; the processing model decides ranks 16, 18, 19 and part of 17. Stage 0 comes before any option | section 3; doc 12 section 2 |
| PA-15-02 | P1 | Open [Inferred] | Cross-chain blast radius is set by shared stores, not by the processing model: 32 widened rows fall to 20 under process-per-chain + chain-first identity + per-chain provider budgets (I1), to 7 only with per-chain CH/Redis/ws (I2, +$390/chain); A, B, C, D all land at 20 | section 4, 9.3; doc 12 section 5 |
| PA-15-03 | P2 | Open [Measured inputs] | No measured throughput requirement justifies a broker: Redis main thread 16.5% of a core at 8.9k commands/s, ws-server 0.15-0.18 core per pod, indexer 2.52 of 7 cores with 6.6e-5 throttling; the measured failure is restart/catch-up shaped | docs 05, 06 section 9 option 7, 08, 14 summary 1 |
| PA-15-04 | P1 | Open | Option C is blocked by three unestablished preconditions: fold determinism (E9 never run), a complete replay source (provider replay conditional, `gap_heal` repays ClickHouse only), and parse independent of registry state | section 7; docs 02 PA-02-01/-06, 03 section 5.2, 14 4.5 |
| PA-15-05 | P2 | Open [Modelled] | A, B, C(per process) and D share one CPU ceiling (1,217-1,750 frames/s on 7 cores, 5.2-7.4x the mean on 13 usable cores); B and D change overload behaviour and memory, not per-core throughput; R2 (4.73x the mean) needs the larger node or K = 2 state processes | section 9.1; `capacity-multiples.md`; PA-14-01 |
| PA-15-06 | P2 | Open [Judgement over Inferred] | Chain #2 needs family-namespaced stores and chain-first keys in its own tables, not a relayout of the Solana rollups; the relayout is forced only by a second EVM chain. Trade-off: Solana tables stay chain-less | section 4; doc 11 B1.3 |
| PA-15-07 | P2 | Open [Modelled] | Cost deltas on the $3.8k run-rate (itself $2.8k-$4.4k by definition): A/B/D +$130-260 (R1), +$390-520 (R2); C +$725-935 (Standard) / +$1,550-1,660 (Premium), +$440 more with CH replica and Keeper | section 9.4; `cost-model.md`; PA-05-17 |
| PA-15-08 | P1 | Open [Inferred] | Ordering constraint inside Stage 0: moving `swap:idem`/`auth:revoked`/`botcmd` authority to Postgres before the pool is budgeted converts a pool collapse (cascade 4) into a money-guard failure | section 3; doc 12 section 4; PA-07-06, PA-06-02 |
| PA-15-09 | P2 | Open [Modelled] | The 269 s `CH_*` freeze, the larger part of the 296 s ingest lag, is untouched by A's five fixes; it needs the writer decoupled from DDL (S2/B7), independent of the processing model | section 8; PA-14-02, PA-03-12 |
| PA-15-10 | P2 | Open [Modelled/Hypothesis] | At R2 the indexer is not the first system to fail in any option: Redis bytes (131 MB/s in, Hypothesis), ClickHouse local disk (1.12 TB hot vs 1.08 TB), the 20-connection Postgres pool and Helius credits come first | section 9.1; docs 05, 06, 07 |
| PA-15-11 | P2 | Open [Unknown] | Event Hubs sizing is unverified: 7 days at 1.32 MB/s is 798 GB, and whether Standard's per-TU storage allowance covers it, the 10-hub/namespace quota (2 chains per namespace at 4 topics each) and prices have not been checked since 09-14 | section 7; ADR-004 |
| PA-15-12 | P3 | Open | `architect/multi-chain-data-platform-final-architecture.md` is not in the architect root; only copies in `architect/.claude/worktrees/agent-*/` | Scope and method |
| PA-15-13 | P2 | Open | The rev-2 review's "required before a production multi-chain UI" list (canonical log, `st-state` split, `st-sink`, CH replicas, reconciliations) should be re-labelled trigger-gated; identity (ADR-014) and finality (ADR-009) stay required before EVM user exposure | section 11 |
| PA-15-14 | P3 | Open [Judgement] | Criterion scores and weights are published, not derived; ranking B > D > A > C holds under base, scale-heavy, technical-only and unweighted views, with C = D within 1 point under the scale-heavy weighting | section 10; `scoring.csv` |

## Measurements not available (and the safe way to collect each)

| Needed | Why not available | Safe way |
|---|---|---|
| Marginal CPU per frame above 872 frames/s (decides which bound binds, A/B/D ceiling) | prod never ran above it | E1: tee recording replay at 1x-4x on ft-1/staging with prod limits (doc 14 section 10); confirm the sink receives 100%, not the 25% staging sample |
| Per-mint rate distribution; hot-token frequency | no per-mint counter | E3: ClickHouse `SELECT` on `pulse.trades`, 7 days (query below) |
| Bytes per card, active-set size by horizon, park/un-park cost | `st_heap_*` is process-wide | E5 heap profile on staging; E6 distinct-mint `SELECT`; E7 offline serialise/deserialise of the snapshot form |
| Fold determinism | never tested | E9: same recording twice from the same checkpoint, per-card digests |
| Boot decomposition at 600k cards | stages not logged individually | E10: staged restart with stage timestamps |
| Broker produce/consume latency in this region and tier | no broker exists | ADR-004 bake-off gate (p99 produce <= 50 ms, consume lag p99 <= 250 ms at 5x peak), only if T-det/T-chain fire |
| Event Hubs retention/storage allowance, hub quotas, current prices; every Azure price used here | not looked up | Azure pricing calculator and service-limits pages, read-only; replace A-1..A-9 |
| Robinhood volume in October; EVM CPU per event; EVM provider price | only September ft-1 figures | one day of venue-filtered `eth_getLogs`/receipts on the candidate provider (doc 11 B4); ft-1 per-lane CPU |
| Per-channel Redis bytes | no counter | read-only `CLIENT LIST` sampling 3 x 60 s; later `rt_publish_bytes_total{hop}` (doc 05 section 6) |
| WS behaviour at 10x-100x sessions | sessions peak 47 | testing cluster synthetic load (doc 08 caveat); not in prod |
| Azure cost by node pool | API returns resource groups | `az consumption usage` outside this MCP (PA-05-17) |
| Spill bytes per frame at overload | 11.8 KB/frame is a mean including non-frame bytes | measure in E1 on the ring prototype |

## Unresolved questions

1. Doc 11 Part C, as it changes this comparison: Q2 (read vs write on Robinhood: decides the execution seam and I1-I12 per chain), Q5-Q6 (parity and latency promise: decides whether 1-3 s is acceptable and whether soft-finality display exists), Q7-Q8 (reorg stance and counters tier: decides ADR-A09), Q9 (history from genesis: decides replay needs), Q12 (chain #3 family: a non-EVM, non-SVM family changes the adapter test), Q14 (provider budget), Q15 (ownership of the lane).
2. Is there a product requirement for replay tenants, backfill tenants or a second independent state consumer (T-det)? Without one, C has no customer.
3. Which registry-dependent parse decisions (PumpSwap orientation, native adoption, DLMM birth guards, quote book) can sit behind `DecodeContext` without behaviour change (doc 14 unresolved Q3)?
4. Does the ops team accept I1 (process per chain, shared stores) as the default, given that 20 of 32 widened rows remain and are Stage 0 items? Who owns the on-call surface per chain (FM-SO-09: alerts have no chain label)?
5. What dominates the 227 s boot (E10)? Until it is known, no option can claim a boot reduction.
6. Is a 16-vCPU node acceptable on the `dataarm8` pool (the pool also hosts Redis today, doc 01), or does the mirror move off first?
7. Is `wallet_tracker` expected to stay on ClickHouse, and does the second server have an owner (doc 07 Part C)?
8. Does the Helius budget (83% RPC credits, 7.9 days to exhaustion) leave room for healers after a Robinhood incident, and does Robinhood need its own provider contract before launch (PA-11-12)?

## Reproducible commands/queries (read-only)

Nothing below was executed against production for this document. The arithmetic was run locally (Python, no network) and its inputs are doc 05/14 values.

```
# 1. Recompute every multiple and cost figure used here (no network). Expected: lane 3.56x mean, CPU 2.78x-4.00x,
#    13-core 5.17x-7.43x, R2 2,070 frames/s = 4.73x, R2 cores 8.28-11.90, Redis 131 MB/s, trades 19.1 GiB/day,
#    C Standard 725-935, Premium 1,550-1,660, spill 3.8 MB/s => 2.27 GB per 10 min.
python3 - <<'PY'
mean=437.4; peak=690
for n,f in [("cpu_lo",7/0.00575),("cpu_hi",7/0.004),("13c_lo",13/0.00575),("13c_hi",13/0.004)]: print(n,round(f),round(f/mean,2))
r2=3*peak; print("R2",r2,round(r2/mean,2),"cores",round(r2*0.004,2),round(r2*0.00575,2))
kb=446e9/86400/mean/1000; ex=(r2-1750)*kb/1000; print("KB/frame",round(kb,1),"MB/s",round(ex,2),"GB/10min",round(ex*600/1000,2))
PY
# 2. The claim "the multi-chain final doc is not in the architect root" (expect no output from the first, hits only under .claude/worktrees from the second)
ls /home/anand/TrenchersAI/architect | grep -i multi-chain-data-platform-final
find /home/anand/TrenchersAI/architect -name 'multi-chain-data-platform-final*' -not -path '*/.git/*' 2>/dev/null | head
# 3. Baseline inputs (Prometheus via the ops MCP; window W1 10-26 17:30Z .. 10-29 17:30Z, evaluated @ 1793295000)
sum(increase(st_indexer_stream_tx_frames_total{namespace="trenchers"}[72h] @ 1793295000))      # 113,387,799
sum(rate(container_cpu_usage_seconds_total{namespace="trenchers",container="st-indexerd"}[5m])) # 2.5 cores mean
sum(increase(redis_net_input_bytes_total[72h] @ 1793295000))                                   # 7.196e12
# 4. E3 (ClickHouse SELECT only): busiest minute per mint over 7 days; decision threshold 30,000-68,000 per minute
SELECT mint, max(c) AS max_per_min FROM (SELECT mint, toStartOfMinute(block_time) m, count() c FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY mint, m) GROUP BY mint ORDER BY max_per_min DESC LIMIT 100
# 5. E6 (SELECT only): active mints by hour over 7 days, 168 rows, to compare with 73,169 rings and 600,158 cards
SELECT toStartOfHour(block_time) h, uniqExact(mint) FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY h ORDER BY h
```

Interpretation: if query 4 returns a maximum well below 30,000 per minute for every mint, no hot-token mechanism beyond static partitioning is needed (S3 is enough, B2 leasing is deferred); if query 5 shows far fewer than 73,169 mints active in any hour, the parking saving (S6) is at the upper end of doc 14's 2.5-7.3 GB range.
