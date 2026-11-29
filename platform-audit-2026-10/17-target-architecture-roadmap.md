# 17 — Target architecture and implementation roadmap (Phase 11)

Status: DRAFT · Date: 2026-10-30 · Author: stream 17 (wave 3, brief PHASE 11) · Sources: documents 01–16 of this package (finding IDs cited, numbers not re-measured), `EVIDENCE.md` section 8 (inconsistencies I-01..I-18), `architect/data-platform/` rev 2 (README, migration-plan, architecture-decisions, ADR-001..017). 72 h baseline window W1 = 2026-10-26 17:30Z to 2026-10-29 17:30Z; cliff clock 2026-10-29 18:35Z (doc 16).

Nothing was queried, compiled, run or changed for this document. It synthesises. Labels: **[Measured]** = a wave-1/2/3 document verified it (doc + ID given); **[Modelled]** = derived from measured inputs by stated arithmetic (docs 14–16); **[Judgement]** = my assessment, said so. CONVENTIONS section 3 labels are used where a claim is not a number. Diagram polarity (task rule, same as doc 15): **solid = verified and kept; dashed = new or changed**. Legends are under every diagram. ADRs live in `adr/ADR-018..036` (rev 2 used 001..017).

## Executive summary (for Anand; plain language; read this page only if you read nothing else)

**What the audit found, in four sentences.** Traffic is not what is hurting us: Solana frames fell about 30% in 14 days. What is hurting us is four things that grow regardless of traffic (a ClickHouse disk, a Redis memory budget, a Helius credit budget and one indexer pod's memory), plus a set of money-path and security gaps that are independent of any architecture choice (17 of the 20 worst failure modes are fixed the same way whichever design we pick, doc 15 PA-15-01). The first system that traffic growth will break is **ClickHouse CPU**, at about 1.3–1.4 times today's Solana load (p99 3.10 of 4 cores; doc 16 PA-16-02), not the indexer (2.8 times and up). No broker, no new database and no rewrite is justified by any number we measured.

**Dated cliffs (from 10-29 18:35Z, so one day closer today):** Redis full 10-31 12:20Z to 11-01 14:15Z; ClickHouse local disk full 11-01 17:50Z (90% at 02:00Z) while the `wallet_tracker` backfill runs; Helius credits exhausted 11-06 17:20Z.

**Five things to do this week** (recommendations; the audit changed nothing, and each is reversible; Phase 0 in section 10 gives the ten fields for each):
1. **Stop the ClickHouse disk cliff.** The `wallet_tracker` import jobs write about 150 GB a day onto the trading volume. Ask the walker owner to pause or pace it now and give an end date; if it cannot pause, expand the PVC online (past expansions had 0 restarts; about +$124/month at assumed list prices). R-01.
2. **Give Redis days of headroom without making it worse, then make the swap guard fail closed.** Raise `maxmemory` and the container limit together (keep the 1.7x rule), do not turn on AOF, and push cold-prune (TRE-5451) or the mirror move. Only after headroom exists, make `swap:idem` fail closed, because failing closed on a full Redis would otherwise block every manual swap. R-03, R-06.
3. **Close the two money-path holes that need no redesign.** Make a failed buy status read return "unknown" instead of "not landed" (today it can re-sign and buy twice, PA-09-03), and do not apply main's botd manifest until the image that serves `/startupz` is deployed (PA-09-12). R-07, R-09.
4. **Cut background Helius RPC by about 55%.** 83% of credits go to background lanes (cohort_backfill, wt_walk, holder_book, transfers_backfill); the same RPC decides whether a buy landed. Pace the lanes and reserve the status oracle. R-08.
5. **Stop the Postgres pool collapse.** Bound the position-card recompute (up to 99,786 rows, 120 s) and the per-bot tuner scan, add an auth cache, and fix the one-character holder-walk SQL bug (`OFFSET 0SETTINGS`, fails every 5 minutes, 288 a day). R-05, R-10.

Also inside two weeks: Redis auth with network policies (staged, R-04), ClickHouse backup to a separate account with one restore drill (R-02), numbering the unsequenced frame classes (R-11).

**Five architectural decisions** (each has an ADR):
1. **Option D now, B as the destination, C only on a named trigger.** Keep the current processing model, fix the proven bottlenecks in doc 14's order behind flags, reserve B's seams (ADR-018). **No broker** until a measured trigger fires (ADR-019).
2. **Postgres is the authority for money and security state; Redis becomes a disposable bus; the 2.77 GB registry mirror leaves the bus instance** (ADR-021, ADR-022). The Postgres pool gets per-service budgets first (ADR-034), otherwise the move turns a pool collapse into a money-guard failure.
3. **ClickHouse is the first scaling constraint, so it is worked on before the indexer:** lane users and budgets, less background reading, less write fan-out, a second server for `wallet_tracker` (and later the EVM database), and a backup (ADR-027, ADR-033). Needs experiment X5 to confirm the CPU split.
4. **A new chain is a new process with chain-first keys in its own tables** (isolation level I1), the family database on the second ClickHouse server, and no relayout of Solana tables until a second EVM chain exists (ADR-020). Robinhood starts read-only and dark.
5. **Every delivered frame carries `(chain, stream, epoch, seq)` and every stage exposes the same five counters** (ADR-032, ADR-030). Trades, marks and per-user facts are never coalesced; replaceable state may be.

**Five questions only you can answer** (they change the roadmap; section 13 shows both branches, and until answered the roadmap takes the safe branch):
1. **Robinhood scope (doc 11 Part C Q1+Q2):** is it Robinhood Chain only, and is day one read-only (pulse, tokens, holders) or also trading from our wallets? Trading adds an EVM execution adapter and invariants I1–I12 per chain.
2. **Launch parity and venues (Q3+Q5):** which venues (Pons only, or Uniswap v3/v4 and the other launchpads) and which Solana features must exist on Robinhood at launch?
3. **Latency and finality promise (Q6+Q7+Q8):** is 1–3 seconds acceptable, do we show soft-finality data with correction frames, and are counters provisional or confirmed-only?
4. **Provider and budget (Q14):** which RPC vendors may we pay, at what monthly ceiling, and is a self-hosted node ever acceptable? Also: what do we do about the Helius plan (upgrade versus cut 55% of RPC)?
5. **Ownership (Q15 plus walker):** who owns the Robinhood lane after the merge, and who owns the `wallet_tracker` walker (end date, disk quota)? Several Phase 0 items need a named owner.

## Reconciliation of cross-document inconsistencies (EVIDENCE section 8) and of docs 15 and 16

Severity scale used in this document (I-05): findings keep the `PA-nn-nn` severity of their own document, but **each mechanism gets one severity, the higher of the PA and FM ratings where doc 12 has weighed likelihood, blast radius and detectability**, because doc 12 is the only document that did that weighing and P0 here means "money, custody or data loss is possible and nothing would tell us". Ordering inside a phase follows doc 12's rank.

| ID | Chosen value | Why |
|---|---|---|
| I-01 incident start | Pool saturation symptoms from about 17:05–17:25Z, paging from 17:40Z, timeout bursts 17:13/17:19/17:48–17:52Z (PA-05-15, doc 10, docs 07/09) | Metrics-first clock; every W1 window ending 17:30Z has an incident tail of up to 25 minutes, which does not move 72 h quantiles visibly |
| I-02 Redis headroom | 3.393 of 3.985 GB used at 10-29 18:00Z = 85.1%; headroom 0.59 GB; slope 0.21 (24 h), 0.31 (72 h), 0.34 (7 d) GB/day; full 10-31 12:20Z to 11-01 14:15Z (doc 16 sec 3.2). "89% of 3,800 mb" is dropped: 3,800 MiB = 3.98 GB, so it is the same 85% | One byte figure at one timestamp; the 14-day 0.08 GB/day slope predates the 10-26 loss of the sawtooth |
| I-03 CH disk | Kubelet used 597.2 GB of 1,081.9 GB (55%), free 484.7 GB at 10-29 18:35Z; growth 163 GB/day (150 burst + 13 organic); full 11-01 17:50Z, 90% at 11-01 02:00Z (doc 16 sec 3.1). `df` (445–453 GB free of 1,008 G) and `system.parts` (902 GiB incl. blob tier) are different definitions and are used only for per-database splits | One definition (kubelet) for time-to-full |
| I-04 drift alerts | Prod = `candles_1m` only; `trader_pnl_daily` and the second candles_1m instance are staging (doc 04 `j9-alerts.txt`); the `trader_pnl_daily` prod gauge flickered 1 then 0 (doc 07) | Doc 04 carried the namespace label; the 17:50Z listing probably mixed namespaces [Inferred]; roadmap does not depend on the count |
| I-05 severities | Holder-walk SQL **P1** (PA-04-01 verified live and silent; FM-IX-14 P1; PA-07-11 P2 undercounts a dead lane); `swap:idem` **P0** (FM-RM-02); Redis unauthenticated **P0** (FM-RM-09; PA-06-13 P3 describes only client naming and `timeout 0`, PA-01-04 P1 describes only the missing NetworkPolicies, together they are the P0); pool **P0** (FM-PS-09); buy double-execution and persist-after-land **P0** (FM-BX-02/-08); no CH backup **P0** (FM-PS-02, likelihood rare, cost total); Redis full **P0** (FM-RM-01); CH disk **P0** (FM-PS-01) | Rule above |
| I-06 tape_page bytes | About 2 GB per query on average (1.9 GiB over 1,751 queries / 12 h; about 2.4 GB over 2,741 calls); 7.2 GB is one statement | Averages agree; cite the average and its window |
| I-07 indexer memory | GiB against the 20 GiB limit: steady 15.77–16.09 GB RSS (14.7–15.0 GiB), flood peak 20.39 GB (18.99 GiB, 95% of 21.47 GB = 20 GiB), lifetime highwater 19.97 GiB; burst headroom at the flood peak about 1.08 GB | Docs 14–16 normalisation |
| I-08 lane-0 units | Ceilings are in frames/s (1,556 lane-0, 1,217–1,750 CPU) and updates/s (about 760 for lane 0); conversion 602 updates per 437.4 frames = 1.38 in W1 (1.129 updates per tx in doc 14) | Doc 16 keeps both explicit |
| I-09 CH write amplification | One table: trades fan-out 5.9x over 14 MVs (PA-07-13); about 4.8 MV rows per trade (PA-04-13); `trades_marks` 15.3 rows per trade (PA-05-08); all-in background writes 8.3x new data (1,528 vs 184 GB per 24 h); parts 22.8 k/h total, 9.5 k/h from small tables, 17 parts per trades flush | Measure named every time |
| I-10 CH read volume | 24.8 TB/day all users (W1 mean) for capacity; 65% from the indexer's background lane (PA-04-07, 16.1 TiB = 17.7 TB window of 10-28/29); tape_page 33% | Doc 05 W1 for capacity, others as shares |
| I-11 restarts | indexerd: 17 pods in 72 h (pod series), 24 handovers in 7 d, 5 OOMKills in 7 d; botd: about 21 pod replacements in 7 d (doc 09, distinct pod series, includes the 10-29 loop) versus 2.0 container restarts in 72 h (doc 05, in-place `increase`). The two botd numbers count different things (new pod after a Recreate roll versus restart of one container) so they do not contradict each other [Inferred; settle with `count(count by (pod)(kube_pod_container_info{container="st-botd"}))` over 7 d and the restart counter] | Drain-race exposure uses 21 pod replacements |
| I-12 rooms | Peak 4,529 reached (cap 2,000 plus headroom), steady 2,029 of 2,000 plus 29 viewed, 430 k evictions/7 d | State both with window |
| I-13 Helius | 130.05 M of 200 M used at 18:35Z, 8.82 M/day, 7.95 days, exhaustion 11-06 17:20Z, projected 264 M (132%); RPC cut needed 55% (doc 16 sec 3.3) | PA-05-19 arithmetic |
| I-14 PersistTradeFailed | The 62 lines at 17:48Z are paper (`paper=true`, synthetic signatures); 0 live in 24 h; 265 in W1 is not a money-loss figure until paper and live are split; the code path is shared with live, so the risk is real (PA-09-01/-04) | Doc 09 |
| I-15..I-18 | I-15 counts follow EVIDENCE section 4 (03 has 7 P1 incl. one Mitigated, 07 has 6); I-16 cosmetic; I-17 PA-03-21 dropped from open counts; I-18 all dates in this document are the 10-29 clock and move a day closer per day | Bookkeeping |

**Reconciling doc 15 with doc 16 (what changes in ranking and sequencing).** Doc 15 scored the options when it did not have ClickHouse pod CPU. Doc 16 found p50 0.94, p99 3.10, max 3.77 of 4 cores, saturating at 1.3–1.4x the Solana load, before the indexer's CPU envelope (2.8x), lane 0 (3.6x) or memory with burst (1.07–1.14x on a 4.3 GB burst). Effect:
- **Ranking: unchanged (D, destination B, C gated).** All four options write to the same single ClickHouse. The finding is therefore option-independent, which is the same logic PA-15-01 applied to the top 20 failure modes. It also strengthens PA-15-10 (the indexer is not the first system to fail) and moves a ClickHouse step to the front.
- **Sequencing: changed.** Doc 15 listed doc 14's order (2d, 2e, 2a, 2b, 2c) as step 2 immediately after Stage 0. Here, ClickHouse CPU headroom (R-14, R-15) precedes the indexer fixes in Phase 1, and the first indexer step is the DDL decoupling S2 (R-22) because the 269 s freeze also creates the catch-up burst that ClickHouse must absorb. 2a/2b are not allowed to ship before the ClickHouse headroom exit criterion, because they raise the indexer's ceiling and so the write rate into a ClickHouse that is already at 77% p99.
- **Added trigger T-chcpu** (ClickHouse p99 above 3.2 of 4 cores for 3 days, or any 5-minute max above 3.7). At the 72 h window it is within 3% of firing; it is a Phase 1 entry condition, not a future trigger.
- **Robinhood gating:** doc 16 S3b shows 0.97–1.07 of ClickHouse CPU with a class-B third chain; Robinhood alone adds about 0.13 cores. The EVM database belongs on the second server, so the dark lane (R-33) waits for R-15.
- **R2 (3x peak hour) needs 9.71 ClickHouse p99 cores (2.43–2.82x its limit)**, i.e. about three ClickHouse nodes of work. Doc 15 priced R2 as "a 16-vCPU indexer node" only. So R2 cannot be reached by an indexer node; it needs less work per trade in ClickHouse first and, if the triggers still fire, replicas (ADR-005 trigger) after.
- **Parking (S6) value drops in rank, headroom framing stays:** memory binds at 1.07–1.14x only with a 4.3 GB burst; the cheaper first action is the 24 GiB limit (+4 GiB, node has about 11 GiB free) while E5 runs.

**Cost baseline reconciliation (doc 15's three definitions, doc 16's $2.9k, ops_overview $3.8k).**
- **Planning denominator: $2.9k per month infra-only.** It is billed infra for 10-01..10-28 ($2,628.2: VMs 1,383, storage 541, bandwidth 238, load balancer 259, other 207) scaled to 31 days = $2,910. Doc 05's $2.8k is the same figure scaled to 30 days (2,628.2 / 28 x 30 = $2,816) [Verified arithmetic]. It includes staging.
- **$3.8k** (ops_overview / README) is not reproduced from line items (PA-05-17). Keep it as "the run-rate the owner sees"; do not use it as a denominator.
- **$4.4k** (doc 05, with GitHub and Foundry) is not reproduced here either: the 28-day line items are infra 2,628 + GitHub 1,307 + Foundry 1,374 = $5,309 month to date. Not used.
- Doc 15 percentages were against $3.8k and are therefore about 24% too small: restated against $2.9k, A/B/D at R1 (+$130–260) are 4.5–9.0%, at R2 (+$390–520) 13.4–17.9%; C Standard (+$725–935) is 25–32%, C Premium (+$1,550–1,660) is 53–57%.
- Doc 15 priced Robinhood at I1 as $130 plus a share of the second ClickHouse server. Doc 16: node $135 (isolated D4ps), second ClickHouse server about $325 with disk, which the `wallet_tracker` move needs anyway. Robinhood's incremental at I1 is therefore **$135–149 per month**, plus provider contract (Unknown, PA-11-12); doc 16's $20 per month is the shared-process, shared-store case that I1 rejects for failure-domain reasons.

## Scope and method

In scope: brief PHASE 11, the ten deliverables, per-change ten fields, sequenced roadmap, ADRs, unresolved risks. Out of scope: re-measuring anything, writing code, choosing vendors or prices.

Method: take doc 15's recommendation (D to B, C gated) as the starting point; apply doc 16's cliffs and first bottleneck; take doc 14's order and experiments; take doc 12's top 20 and cross-chain table for the common stage 0 and the isolation diagram; adopt doc 13 Part 7 verbatim; branch doc 11 Part C; take doc 09's I1–I12, doc 07 Part C, doc 06's verdict and order, doc 08's frame classes; then check every ADR against rev 2 so each states what it supersedes, confirms or retires. The Required invariants used: **I1–I12** (doc 09), **D1–D8** and **W1–W6** (doc 15 section 2). Proof patterns P1–P6 (doc 15 section 2): P1 tee replay on ft-1 or staging; P2 shadow-standby cutover with `aborted_*`; P3 env-flag cutover; P4 shadow routing counters; P5 previous-table relayout with refill; P6 per-card digest compare and scratch databases. Two additions for this document: **P7 dual-write compare** (write to old and new, compare counts and sampled digests, old stays authoritative) and **P8 canary by user flag** (platform flags and per-user flags exist: `platform_set_user_flag`).

**Validation environment warning (PA-12-05).** Staging shares the AKS control plane, network, Prometheus, the prod tee and, per the security audit, secret values with prod. Fault-injection drills in this plan run on the **lab cluster** or ft-1, not staging. Staging never connects to Helius, and its tee is a 25% sample (st#3429); replays that need 100% use a recording.

## 1. End-to-end target architecture (deliverable 1)

The target is Option D with B as destination (doc 15 section 8, 12). The shape is today's shape with five structural changes: money and security state out of Redis into Postgres; the registry mirror off the bus instance; a second ClickHouse server plus a backup; a ring-and-spill in front of the indexer's routers and a writer decoupled from DDL; a process per additional chain with chain-first keys. No broker. Everything else is unchanged or flag-gated.

```mermaid
flowchart LR
  HEL[Helius LaserStream A + ams failover] --> RING[ring + bounded spill<br/>shed order written]
  RING -.-> ROUTE[router key = chain + primary mint<br/>P=32 static over 4 workers]
  ROUTE -.-> IDX[st-indexerd Solana<br/>DecodeContext, ChainEvent in-process]
  IDX -.-> CARDS[(card store<br/>active RAM, parked shadow)]
  IDX -.-> WQ[writer queue + WAL<br/>decoupled from CH_* DDL]
  WQ --> CH[(ClickHouse A<br/>pulse, trading volume)]
  IDX --> BUS[(Redis bus<br/>pub/sub + TTL caches only)]
  IDX -.-> MIR[(redis-mirror<br/>own instance, boot cache)]
  BUS --> WSS[st-ws-server x2]
  WSS --> FE[Browsers]
  BUS --> BOTD[st-botd x1<br/>Postgres lease]
  BOTD --> PG[(Postgres<br/>money, intents, epochs, botcmd, revocation)]
  API[st-api x2 + pool budget + auth cache] --> PG
  API --> CH
  WSS -.-> PG
  PRV[EVM provider newHeads + receipts] -.-> RIDX[st-indexerd robinhood<br/>EVM adapter, own process]
  RIDX -.-> CHB[(ClickHouse B<br/>pulse_evm + wallet_tracker)]
  RIDX -.-> BUS
  WT[wallet-tracker walker] -.-> CHB
  CH -.-> BKP[(backup, separate account)]
  CHB -.-> BKP
  OBS[ev_* counters + ledgers + sampled traces] -.-> IDX
  OBS -.-> RIDX
```
Legend: solid = exists today and is kept; dashed = new or changed. Not drawn: Cloudflare, st-ai, st-mcpd, st-labd (unchanged apart from pool budgets and NetworkPolicies, R-05, R-12). The raw spool and canonical log are deliberately absent: they are trigger-gated (T-det) and not part of the target until then (ADR-031).

**What is kept, what is changed, what is refused (one line each).**
- Kept: LaserStream + `from_slot` resume + `gap_heal`; four-worker fold over one registry; ClickHouse as history; Redis pub/sub for frames; ws-server architecture (doc 08: "no new delivery architecture is indicated"); botd single replica; the writer queue + 48 GiB WAL.
- Changed: authority for `swap:idem`, `auth:revoked`, `botcmd`, bot ownership to Postgres; mirror to its own instance; `wallet_tracker` off the trading volume; backup; DDL decoupled from the writer; ring/spill; the key rule for multi-mint; chain identity and processes.
- Refused (no measured number supports it): broker (PA-15-03), `st-state` out of process, canonical log, per-chain ClickHouse or Redis by default, regional WS fan-out, a ledger microservice (doc 07 Part C), actor-per-token (PA-14-10), a second socket.

### 1.1 Register of new things and why the current approach cannot meet the requirement

The brief forbids a new broker, database, service or abstraction without that paragraph. Every new thing in the target, and the sentence for each:

| New thing | Why the current approach cannot meet the requirement |
|---|---|
| Second ClickHouse server (same product) | `wallet_tracker` is 23% of local bytes and +150 GB/day on the trading disk, has a different recovery objective and is not tiered; ClickHouse CPU p99 is 3.10 of 4 cores. Moving a tenant by storage policy does not move its CPU, merges or memory (PA-07-02, PA-16-02). Needed anyway; the EVM family database rides on it |
| Backup target in a separate account | There is no backup (PA-07-01); a replica is not a backup and is not built. Nothing in the running system can recover a dropped table or a bad mutation (`candles_*` take 460–498 GB/day of mutations) |
| `redis-mirror` instance (same product) | One event loop, one `noeviction` budget and one fork serve the bus and a 2.77 GB mirror; a flush script of 10–44 ms is 69% of command CPU and stalls every PUBLISH (PA-06-05). There is no per-key isolation inside one Redis (doc 06 option 9) |
| Postgres tables/queue for `swap:idem`, `auth:revoked`, `botcmd`, bot lease | The Redis guards fail open or are refused when full and are lost on restart (no AOF); AOF caused the 2026-06 OOM and cannot be enabled on an 820 MB hash rewritten each second (ADR-002). Rates are trivial (`botcmd` 0.026/s) |
| Small ws-server Postgres read pool (revocation lookup) | `auth:revoked` is the only security tombstone ws-server reads, and it has no Postgres client (`account_state.rs:78-80`). Authority must be durable; a Redis-only copy is the failure we are removing |
| Ring + bounded spill (abstraction) | `send().await` on a full 4,096-item lane queue stalls the single recv task and every lane (PA-03-02); `gap_heal` repays ClickHouse only (PA-14-07), so a plain drop loses registry state. The writer already uses a queue + WAL, so this applies a proven pattern |
| Router key `(chain, primary mint)` over static partitions | Lane 0 carries 43% of updates at 1.31 ms and multi-mint transactions (PA-03-01); 8,792 out-of-order multi-mint fills in 7 d (PA-03-15). A partition key, not a lane id, is what any later split needs |
| `DecodeContext` read interface | Parse arms read registry maps (`pumpswap_pools`, `pending_pumpswap`, `bc_pda_cache`, `evicted_markets`, quote book), so no decode pool, no decomposition and no determinism test (E9) is possible (PA-14-05) |
| `ChainEvent` + `event_id` (type) | `TokenMint(Pubkey)` cannot carry an EVM address; ft-1's `(block_number, log_index)` insert-once loses a canonical trade after an orphan swap (PA-11-02, PA-11-05) |
| Chain adapter traits (abstraction) | Nothing in main separates transport, decode, discovery and finality per VM family; the 24 Solana-specific assumptions (doc 11 A6) live in the core types |
| Process per chain | A second chain in the same process shares heap (15.2 KB per card), recv task, lane 0, DDL writer and broadcast buffer (FM-IX-01/-06/-08/-12/-13); 100k Robinhood tokens add about 2.69 GB RSS to a pod with 3.9 GiB of headroom |
| `ev_*` counters, ledgers, hash-sampled traces | 15.3% of `pulse.trades` bypasses `writer_sent` (PA-13-02); the browser leg is 4.8% sampled; no `chain` label anywhere; Tempo is down. Loss cannot be stated today beyond 0.3% at the commit end |
| Per-chain provider budget and breaker | One Helius key couples recovery and execution (PA-12-04); an EVM provider adds its own CU limits (PA-11-12) |
| Publisher-side room routing (per-bucket channels) | Every ws pod receives and discards 91% of `room:events` (PA-08-10); adding pods adds ingress without removing it |

## 2. Indexer architecture and processing boundaries (deliverable 2)

Choice (doc 14 ranking, doc 15 recommendation): candidate 2 first (fixes in order), reaching candidate 6's stage boundaries only where a trigger fires; candidates 3, 4, 5 are not adopted as models. The single most decisive unmeasured number is the marginal CPU per frame above 872 frames/s (E1).

```mermaid
flowchart LR
  A[Stage 1 receive<br/>ring: byte-bounded, spill, never blocks the socket] -.-> B[Stage 2 route + parse<br/>key = chain + primary mint]
  B -.-> C[Stage 3 fold<br/>4 workers, static partition sets, control lane for BlockMeta/accounts]
  C -.-> D[Stage 4 persistence<br/>writer queue 100k + WAL 48 GiB, DDL-independent]
  C -.-> E[Stage 5 publication<br/>bridge: coalesce replaceable, shed pre-warm rooms first]
  C -.-> F[(Cards: active RAM / parked shadow)]
  D --> G[(ClickHouse)]
  E --> H[(Redis bus)]
  C -.-> I[mirror checkpoint to redis-mirror<br/>epoch from Postgres]
  J[read plane: terminal HTTP] -.-> F
```
Legend: solid = exists today; dashed = new or changed. Stages 3 and 5 share one process (no separate publication stage until T-pub fires). The read plane leaves the process in Phase 2 (ADR-028).

| Stage | Bound | Overload policy | Lag/health metric | Today | Target change | Phase |
|---|---|---|---|---|---|---|
| 1 receive | byte-bounded ring (size set from E1; spill at 3.8 MB/s excess at R2) | spill to disk; never drop money-path updates; shed order: pre-warm room folds, then replaceable publication, then nothing else | ring depth, spill bytes, socket stall time | `send().await` stalls recv (PA-03-02) | ring + spill (2b) | 1 |
| 2 route | per-partition queue | partition full blocks only that partition's mints | per-partition depth/age | 4 lanes + lane 0 for multi-mint | key `(chain, primary mint)`, P=32 static, 8 per worker (2a) | 1 |
| 3 fold | worker CPU | control lane never queued behind trades | per-worker busy, per-lane queue wait | sweeps run on ingest workers (30% of 96,117 slow calls) | sweeps off workers (2d), parse pre-dispatch (2e) | 1 |
| 4 persist | 100k queue + WAL | pause on DDL, spool to WAL, repay via `gap_heal` | writer queue fill, WAL bytes, freshness | 269 s freeze on `CH_*` flip (PA-03-12) | writer pauses instead of fold (S2) | 1 |
| 5 publish | broadcast 16,384 | coalesce per ADR-032 classes; lag drops counted per type | lag drops per type, produced/published ratio | 5.14 M lag drops/7 d, 54% of events are room frames | stop folding pre-warm rooms nobody views (S7); no new stage | 1 (S7), 2 (stage on T-pub) |
| cards | RSS | evictor tiers relabelled (2c); parking only after E5/E6/E7 | RSS/live, eviction by tier | 419,777 "emergency" evictions | tiers (2c), 24 GiB limit, parking shadow | 1 / 2 |

**Ordering and identity rules.** Per-mint order = FIFO inside a partition. Multi-mint transactions go to the primary mint's partition; the secondary mint stays as weak as today (8,792 out-of-order in 7 d, 1.2e-4 of fills) until `DecodeContext` exists and E2 shows the decomposition is needed (ADR-024). Every parsed event also gets `event_id` computed beside the existing row key for 7 days (S1) so the 1:1 check precedes any key change.

**Restart, handover and state.** Leader + warm standby remain (P2 shadow cutover). The CH_* flip rule is operational until S2 ships: no `CH_*` change outside a planned window (FM-IX-12). RAM-only derived state (rooms, memory tail, trader books, counter overlay) is still lost on crash (F31); this is accepted until a checkpoint is justified by T-det/E10. Boot 227 s is undecomposed (E10) and no stage is credited with a boot reduction.

**Refused here, with the number that refuses it:** a leased work-conserving pool (B2) until T-cpu/T-lag, because lane bound 1,556 and CPU envelope 1,217–1,750 frames/s nearly coincide (PA-14-01) so balancing alone moves the bottleneck to CPU; a decode pool (B4) because a 4.1% match rate is fixed by pre-dispatch; actor-per-token (PA-14-10).

## 3. Chain-adapter interface and normalisation model (deliverable 3)

Boundary (doc 11 B2, tested against both chains): below `ChainEvent` everything is per VM family (transport, decode, discovery, finality); above it everything is chain-neutral with a `chain` field. Execution and signing are a separate adapter family (they differ entirely). The Solana adapter may stay its own implementation (ADR-006 decision 4).

**Identity (doc 11 B1).** `ChainId` = registry slug (`solana`, `robinhood`) plus `vm_family` plus `chain_ref` (EVM chain id 4663, Solana genesis hash) verified at boot against the provider (closes ft-1 gap: wrong URL silently indexes another chain, PA-11-09). `AssetId = (chain, asset_ref)` (Solana base58 case-sensitive; EVM 20-byte lowercase hex; native = reserved `native`). `AccountId = (chain, address)`. `PoolId = (chain, venue_id, pool_ref)` where `pool_ref` can be an address, a bytes32 Uniswap v4 PoolId, or a curve address. `TxRef` is a 64-byte signature or 32-byte hash. `UserWallet = (user_id, vm_family, address)`. Amounts are raw unsigned integers (UInt64 lamports; UInt256/Decimal(76,0) EVM) with `decimals` on every row.

**Trait sketch (prose and pseudocode only; not compilable and not a code proposal).**

```
ChainDescriptor            // static registry entry, loaded and verified at boot
  chain: ChainId; vm_family: Svm|Evm; chain_ref; finality_tiers: [T0 soft, T1 depth-N, T2 posted/finalized]
  ordering: ChainCursor kind; provider_budget; breaker policy

Transport                  // per family; owns the provider session
  connect(cursor) -> FrameStream           // Solana: LaserStream from_slot; EVM: newHeads WSS + range replay
  replay(range|cursor) -> FrameStream      // EVM: eth_getBlockReceipts/eth_getLogs by block range
  health() -> {connected, last_block, lag_vs_head, reconnects}   // exposes the adapter_* metrics of doc 13 7.6

VenueDecoder (shared trait, impl per family)
  matches(frame) -> bool                   // program-id / topic0 pre-dispatch (2e)
  decode(frame, ctx: &DecodeContext) -> [ChainEvent]
  // ctx is READ-ONLY: pool lookup, quote book, card exists, native adoption state.
  // Decoders never mutate registry state (this is what makes E9 and decomposition possible).

Discovery                  // per family and venue (token lifecycle is a venue concern)
  discover(event) -> TokenBorn | PoolInitialized | None

FinalityTracker            // per family
  observe(frame|header) -> [HeightMarker {Confirmed|Final|Dead|Undo|CoverageGap}]
  // Solana: slot status stream. EVM: parent-hash + depth + `removed:true` + posted batch.

ChainEvent                 // the neutral boundary type; immutable
  chain; event_id (blake3_128 of chain || tx_ref || position || ordinal || kind)
  cursor: ChainCursor (SVM: slot, tx_index, ix_path, ordinal | EVM: block_number, tx_index, log_index_in_block, ordinal)
  block_ref (slot | number+hash+parent), tx_ref, kind, payload (typed), tier (T0/T1/T2), observed_at

ExecutionAdapter (separate family; not part of ingestion)
  build(intent) -> UnsignedTx ; simulate ; sign(wallet policy) ; submit
  status(tx) -> Landed | Failed | NotLanded(proven) | Unknown      // NEVER collapse transport errors to NotLanded (I1, PA-09-03)
  fee_model ; nonce_or_blockhash_policy ; replacement_semantics
```

**Position rule (doc 11 B1.1).** For EVM, `position` is the log index **within its transaction receipt** (needs `eth_getBlockReceipts`; a bare `eth_getLogs` response does not guarantee it without grouping by `transactionHash`). ft-1's `(block_number, log_index)` insert-once is replaced by `event_id`. `removed:true` logs are honoured, not ignored.

**Normalisation (what every adapter must produce and what is derived).**

| Layer | Content | Owner |
|---|---|---|
| Per-chain events | fills, creates, migrations, transfers, balance deltas, pool state, finality markers | adapter (below `ChainEvent`) |
| Neutral facts | `Fill{asset, quote_asset, side, base_raw, quote_raw, price_native}`, `Create`, `Migrate`, `Transfer`, `HolderDelta` | chain-neutral fold |
| Enrichment | USD price, metadata. Must be logged as an event or its inputs recorded so a rerun is deterministic (`quote_usd.rs:446` is non-deterministic across reruns on EVM) | enrichment stage, logged |
| Per-chain derivation | price from synthetic reserves (SVM) vs pool ratio/curve (EVM); holder balances from account updates (SVM) vs `Transfer` events (EVM; do not port the ft-1 snapshot rewrite, 300x trade bytes, PA-11-16) | per venue |
| Ordering | total order per chain only; no cross-chain order exists or is promised; cross-chain views (a wallet's PnL in USD) are computed at read time from per-chain per-height facts | read side |

**Adapter requirements (adopted from doc 13 7.6):** `adapter_connected`, `adapter_last_block`, `adapter_reconnects_total`, `adapter_replay_requests_total{kind}`; `adapter_expected_blocks_total` and `adapter_received_blocks_total`; the provider's own claim of what it should have sent when it has one; declared unit conversion and identity as info gauges; an `rpc_sample_reconcile` job at 1 in N blocks; every row tagged `chain`, `adapter`, `lane`; fail closed on an unknown chain.

**Finality views per consumer (doc 11 B5, ADR-026).** Live price: T0, latest wins. Candles and sink: ClickHouse never gets provisional rows (confirmed-only; on Solana the confirmed-slot gate exists, PA-02-03; on EVM depth-N T1). Counters: provisional with a `corrected` frame or confirmed-only (Part C Q8; default confirmed-only). Bot triggers: T0 only if the product accepts it (default: not for EVM). Accounting final: T2 posted plus receipt `status`.

## 4. Data ownership and persistence (deliverable 4)

From doc 07 Part C. "Stay" is the answer wherever the evidence does not support moving a family.

```mermaid
flowchart TB
  subgraph PG[Postgres - correctness database]
    PG1[bot ledger: bot_trades, positions, bots, claims, tx attempts]
    PG2[wallet balances, deposits, fee ledger, points, rakeback]
    PG3[order_intents, swap idempotency, revocation, botcmd queue, bot lease, leader epochs]
    PG4[flags, whitelist, config]
  end
  subgraph CHA[ClickHouse A - trading volume]
    A1[pulse.trades, candles, mint_daily, trader_pnl_daily]
    A2[token_card, holder_state, cohorts, creates, coverage]
  end
  subgraph CHB[ClickHouse B - second server]
    B1[wallet_tracker.*, wt.*]
    B2[pulse_evm.* chain-first keys]
    B3[tracked_wallet_trades history]
  end
  subgraph RED[Redis bus - disposable]
    R1[pub/sub frames]
    R2[TTL caches, interest sets, non-money rate limits]
  end
  subgraph MIRR[redis-mirror - boot cache]
    M1[registry snapshot / ledger, byte-budgeted]
  end
  IDX[indexerd Solana] --> A1
  IDX --> A2
  IDX --> R1
  IDX -.-> M1
  RIDX[indexerd Robinhood] -.-> B2
  BOTD[botd] --> PG1
  API[st-api] --> PG2
  API -.-> PG3
  WT[wallet-tracker] -.-> B1
  PG1 -.-> BKPG[PG PITR - Supabase, verify]
  A1 -.-> BKP[(backup, separate account)]
  B1 -.-> BKP
```
Legend: solid = where the data lives today; dashed = new or moved. Postgres PITR is the owner's to verify (VND-004, Unknown).

| Data family | Where | Single writer | Backed up | Change |
|---|---|---|---|---|
| Raw trades, candles, rollups | CH A | indexer | yes (new) | stay; stop mutating candles after the repair program; 35% rollup raw-scan fallback to be read from the open-day fold (doc 07) |
| Token card, holder, creates, coverage (history) | CH A | indexer | yes | stay; point lookups (145k/day) served from the indexer's in-process state or a Redis hot set (`CH_POINT_LOOKUP_MAP` already on) |
| `wallet_tracker`, `wt` | CH B | wallet-tracker | yes | moves off the trading volume; TTL/tiering decided with owner |
| `pulse_evm` | CH B | Robinhood indexer | yes | new, chain-first sort keys |
| `tracked_wallet_trades` (14.5 GB) | Postgres today | wallet-tracker | PG | history to CH B; Postgres keeps the recent user-facing window |
| Bot ledger | Postgres | **botd owns writes** (today st-api, botd, mcpd, labd all reach it) | PITR | stay; add `chain` column (nullable, backfill `solana`) before any EVM bot |
| Wallet balances, ledger, fees | Postgres | existing repos | PITR | stay; `wallet_balances`/`wallet_token_accounts` are chain caches (bloat 9.5–22 KB/row): lower fillfactor, aggressive autovacuum |
| Idempotency, intent, revocation, botcmd, lease | **Postgres (new)** | st-api / botd | PITR | from Redis (ADR-021) |
| Gate stats | Postgres today (172 updates/s) | botd | – | in-memory aggregate + periodic flush; rollup history to CH |
| Notifications (10 indexes, 4 GB) | Postgres | st-api | PITR | retention + fewer indexes |
| Snapshots, AI logs, `sol_usd_minute` | Postgres | – | – | to CH/Parquet; single SOL price source |
| Sessions, rooms, frames | Redis bus | – | none | stays ephemeral |
| Registry mirror | `redis-mirror` | indexer leader | none (rebuildable from CH `token_card`) | own instance; shrink by cold-prune; retire when E10 shows CH hydrate is fast enough |

A new database or a ledger service is **not** justified (doc 07 Part C). Three Postgres rules become ADR-034: one writing service per table, a per-service pool budget, append-only logs out of the transactional database.

## 5. Redis and messaging design with explicit durability semantics (deliverable 5)

Verdict from doc 06 section 9: option 1 is the target (Redis for ephemeral state and cache only), options 2 and 2b first (mirror out/smaller), option 4 second (Postgres authority), option 7 (broker) is **No**: 8.9 k commands/s, 27.8 MB/s in, main thread 16.5% of one core, 78 pub/sub clients, 0 reconnects in 7 d. Order of work: hygiene, then mirror, then authority, then bus policy.

**Per data path.** "May be lost" means the consumer already repairs it (keyframe, `seq`, `useq`, last value, resync).

| Data path | Today | Target store | Durability contract | Loss behaviour |
|---|---|---|---|---|
| `pulse:events`, `room:events`, `board:pulse` | Redis pub/sub | Redis pub/sub (bus) | at-most-once, no replay | **may be lost**; repaired by `seq`/keyframe/resync (ADR-032 numbering closes the unnumbered classes) |
| `price:updates`, `blockhash`, `fee`, `tip` | pub/sub | pub/sub | last value wins | may be lost |
| `signals:trades` | pub/sub, seq | pub/sub | at-most-once; botd gates on age (I5, PA-09-09) | may be lost; stale frames must not drive entries |
| `bots:events:{user}` + `rt:useq` | pub/sub + script | pub/sub, script with `pcall` | at-most-once with gap detection | may be lost **for display**; the fact itself is already a Postgres row |
| Bot side effects (bell, points, PostHog) | `bots:events:critical` pub/sub; `BOTS_FACTS_STREAM` built, **off** | **durable cursor over persisted fact rows in Postgres** (design to confirm); stream flag only as a stopgap | at-least-once, idempotent consumer | **must not be lost**; a down st-api catches up from the cursor |
| `botcmd` | Redis stream, group at `$`, no AOF, best-effort publisher | **Postgres queue** (`FOR UPDATE SKIP LOCKED`), Redis only as wake-up | at-least-once, at-most-once apply by `(issuer, command_id)`, ordered per bot | **must not be lost**; XADD rejection ceases to be a loss (182 on 10-29) |
| `swap:idem`, `swap:intent` | Redis `SET NX`, fails open | **Postgres `order_intents`** | exactly-once claim; unknown outcome = refuse | **fails closed** |
| `auth:revoked:{user}` | Redis, 15-min RDB horizon | **Postgres `account_state` authority**; Redis as a cache; ws-server reads via a small read pool | durable; check at upgrade | **fails closed** on authority error for the upgrade path (to confirm in ADR-021) |
| Leader locks (`indexer:leader` etc.) | Redis lock + Lua fence + Postgres epoch | lock stays in Redis; **fence arbiter = Postgres epoch** | mutual exclusion is advisory; correctness from the epoch | wipe on restart is a re-election |
| Bot ownership (I4) | manifest `replicas:1` only | **Postgres lease row** + manifest | at most one owner | second replica refuses to run (FM-BX-15) |
| Sole-copy cursors (`backfill7d:*`, `heal:*`, `registry:closed_mints`, `cpmm_watch`) | Redis | Postgres control tables | durable | rebuilt if absent |
| Period leaderboards | Redis zsets | Postgres award log; Redis cache | durable | rebuilt |
| Registry mirror | Redis hash 2.77 GB on the bus | **`redis-mirror`**, own `maxmemory`, own RDB, no lock key, no pub/sub | disposable, rebuildable from CH `token_card` | stale mirror = slower boot, never wrong state (epoch-checked) |
| Caches (`das`, `supply`, `chain:*`, `tokens:*`) | Redis TTL | bus Redis | TTL | cold start stampede guarded |
| Rate limits | Redis | bus Redis | money groups fail closed, others fail open | – |
| `botd:watching`, `botd:watching_doc` | rewritten every 5 s for ~800 bots, ~16 MB/s = 53% of ingress, ~80 MB resident | bus Redis, **written on change or at lower cadence** | disposable | R-24 |

**Bus instance policy.** `maxmemory-policy` stays `noeviction` until every durable item above has left; only then `allkeys-lru` is allowed (doc 06). Auth, client names, a client response timeout (PA-06-14) and byte-bounded consumers apply to both instances. AOF stays off.

**What the mirror becomes.** A boot accelerator with a byte budget (cold-prune, TRE-5451), on its own instance, carrying the leader epoch with every flush so a stale leader's write is detectable by reader comparison. It is not a checkpoint of record. If E10 shows that hydrating cards from ClickHouse `token_card` plus the frontier replay meets the boot target, the mirror is retired (doc 06 option 8). The leader fence loses same-instance Lua atomicity when the mirror moves; this is the designed risk (doc 06 6.4/6.6) and the Postgres epoch is the arbiter (ADR-022).

## 6. WebSocket distribution and recovery design (deliverable 6)

Doc 08 Phase 5 verdict: the ws tier is small and healthy on the server side (2 pods, 19–30 sessions, 0.15–0.18 core per pod, publish-to-`ws_sent` p50 4–25 ms); the tail users feel is client-side or network (browser p95 2.88 s, cause not separable, PA-08-13); **no new delivery architecture is indicated**: one socket, three planes (`/pulse` board, `/ws` rooms, per-user facts). The work is (a) close the unnumbered classes, (b) cut per-pod firehose ingress before adding pods, (c) split browser latency into causes, (d) explain the 36% reap rate. This section turns (a) and (b) into a design.

**Envelope on every delivered frame class: `(chain, stream, epoch, seq)`** (doc 13 7.5). `stream` names the unit (`board`, `room:{chain}:{mint}`, `bar:{chain}:{mint}:{res}`, `holders:{chain}:{mint}`, `user:{id}`, `signals`). `epoch` changes on every process start or room recreate (closes PA-08-15: `RoomSeqTracker` ignores `epoch`). `seq` is dense per `(stream, epoch)`. The sender never reuses a `seq` inside an epoch; a receiver that sees `seq > last + 1` records `ev_lost_total{reason=seq_gap}` and resyncs that stream only; a receiver that sees a new epoch resyncs that stream from a snapshot.

```mermaid
sequenceDiagram
  participant C as Browser
  participant W as ws-server pod
  participant I as indexer
  C->>W: subscribe room(chain, mint)
  W->>I: room:interest (pod, mint bucket)
  I-->>W: frames (chain, stream, epoch, seq)
  C->>W: GET snapshot -> state at (epoch, seq=N)
  W-->>C: deltas seq N+1, N+2 ...
  Note over C: hole at N+5 -> record seq_gap, request resync of THIS stream
  C->>W: resync(stream, epoch, last=N+4)
  W-->>C: snapshot at (epoch, M) then deltas > M
  Note over I: epoch change on restart -> client sees new epoch -> snapshot
```
Legend: all arrows are the target contract; the `/pulse` plane already implements this (snapshot + `(epoch, tick)` chained deltas, 15 s ring); `bar_seq` and `holder_seq` already implement it for those streams; the rest is new (dashed in intent).

**Frame classes, numbering and coalescing** (doc 08 section 4.1, completed with the numbering requirement):

| Class | Stream | Counter today | Required | Coalesce / sample / replace? |
|---|---|---|---|---|
| Board ticks | `board` | `(epoch, tick)` | keep | only into a larger tick that still chains (`tick = cursor+1`); never dropped; snapshot replaces |
| Room trades, `terminal_trade`, `pool_trades`, retractions | `room:{chain}:{mint}` | `seq` for trades; **none** for `terminal_trade` | add (global tape counter or `(epoch, seq)`) | **never** coalesced, sampled, reordered or dropped; overflow = refetch |
| Live candle `live_bars`, `bar_patch`, `bar_reset` | `bar:...` | `bar_seq` (the 35% "unsequenced" in `ws_room_frames_total`) | count in the relay | may supersede only within the same `(epoch, bar_seq)` chain so the skip is visible |
| Holders | `holders:...` | `holder_seq` | keep | per-chain visible supersede only |
| `marks_patch`, `dev_tokens`, `callout` | per room | **none** | add per-room-epoch counter | never superseded; deltas by id |
| `status`, `refresh`, `resync`, ACKs | control | none | per-session control seq | a newer same-kind control may replace an older one; data never replaces control |
| Per-user facts (fills, order lifecycle, bot lifecycle) | `user:{id}` | `useq`, client accepts gaps silently | client raises an anomaly and requests `user_resync` | **never** coalesced or dropped |
| Replaceable state: `price_update`, token stats, `discover_top`, bot watch card, fee/blockhash/tip, absolute balances | `price:{chain}` etc. | none needed for correctness | still carry the envelope so holes are counted | **yes**: coalesce at 100 ms (already, 5.55 M conflations/7 d); off-viewport or hidden may go to 250 ms |
| Cosmetic: `metadata_update` | board carriage | – | – | **yes**; largest frame count (307/s); slower cadence or board-only |

**Distribution design.**
- Interest routing at the publisher: the indexer already receives `room:interest` per pod; publish room frames to per-bucket channels (hash of `(chain, mint)` into B buckets) so a pod subscribes only to buckets with watchers. This removes the 91% `no_subscriber` discard (PA-08-10) and makes pod count scale-out useful. The scan is O(sessions) per frame on a single task, so the first scaling wall is that task, not memory (44–53 MB). Trigger: pods above 2 or sessions above about 300 per pod (ADR-012 T10). Redis sharded pub/sub is a doc-06 decision and not required; per-bucket plain channels are enough at these rates.
- Egress: 92.3% of 425.6 GB per 72 h is uncompressed `pulse` msgpack (PA-08-11); the deflate plane exists for `bot` frames (26.4 GB). Compress the pulse plane behind a flag per client capability; ratio is not measured (A/B pending); the money value is in section 9.
- Chain in the room key from day one: `{chain}:{token}` rooms; `max_rooms_per_session` (5) and the 2,000 warm-room cap become per-chain budgets so a hot Robinhood room cannot starve Solana frames.
- No total-session cap exists (PA-08-09): add a per-IP and a total cap with a counter before the first marketing event; no regional WS fan-out until the browser/network split shows RTT dominates.
- Recovery cost: every global `loss` refresh makes every terminal refetch everything (PA-08-06); scope the refresh to the affected stream and rate-cap it.
- Snapshot/stream watermark: include the room `seq`/`bar_seq`/`holder_seq` high-water marks in `/snapshot`, `/candles`, `/holders` so a client can prove continuity without a rehydrate (PA-08-18; whether they already do was not traced).

## 7. Failure-domain and isolation design (deliverable 7)

Doc 15 section 4: **a processing model does not set cross-chain blast radius; the shared stores do.** Of the 32 rows doc 12 marks as widened by a second chain, process-per-chain + chain-first identity + per-chain provider budgets (isolation level **I1**) remove 12; 20 remain in shared stores and are Phase 0/1 items fixed once for all chains. I2 (per-chain Redis, ClickHouse and ws pods) would remove 13 more at about $390 per chain; it is trigger-gated (T-chain).

```mermaid
flowchart TB
  subgraph SOL[Solana domain]
    SI[st-indexerd solana] 
  end
  subgraph RH[Robinhood domain]
    RI[st-indexerd robinhood] 
  end
  subgraph SH[Shared planes: the 20 rows]
    PGS[(Postgres pool: budgets per service)]
    RB[(Redis bus: auth, NetworkPolicy)]
    CHS[(ClickHouse A trading)]
    CHW[(ClickHouse B: wallet_tracker + pulse_evm)]
    WS[ws-server: per-chain room budgets]
    EDGE[edge: per-route budgets]
    SEC[secrets: split per service]
  end
  PS[provider Helius budget + breaker] --> SI
  PR[provider EVM budget + breaker] -.-> RI
  SI --> CHS
  RI -.-> CHW
  SI --> RB
  RI -.-> RB
  SI --> PGS
  RI -.-> PGS
  RB --> WS
  EDGE --> WS
  SEC -.-> SI
  SEC -.-> RI
```
Legend: solid = exists today; dashed = new or changed. Each chain has its own process, heap, receive task, lanes, DDL writer, leader lease and standby, provider budget and breaker, and chain-first keys. Everything in "Shared planes" is shared by design at I1 and carries the 20 remaining rows below.

**The 20 rows that remain in shared stores at I1, and what each option does with them.** "Fix" is the common Stage 0/1 change (identical in A, B, C and D); "C" is what option C changes; "I2" is what per-chain stores would add.

| # | FM row | Shared plane | Fix (same in every option) | Option C | I2 |
|---|---|---|---|---|---|
| 1 | FM-IN-10 single provider per chain, no EVM failover | provider | second endpoint/vendor per chain; breaker (R-35, ADR-036) | same | not store-related |
| 2 | FM-IX-15 shared CH concurrency and RPC budgets | CH, RPC | lane users/profiles bound (R-14, ADR-033) | same | per-chain CH removes the CH half |
| 3 | FM-BX-08 persist-after-land | Postgres pool | transactional record + durable intent (R-07) | same | no |
| 4 | FM-BX-13 more bots on the 20-connection pool | Postgres pool | per-service budgets (R-05, ADR-034) | worse (more state in the pool) | no |
| 5 | FM-BX-15 second botd replica double-runs bots | manifest | Postgres lease (R-07/R-06) | same | no |
| 6 | FM-PS-01 CH disk full | CH disk | tenant move, PVC, retention (R-01, R-15) | sink stalls as lag within log retention | per-chain disk |
| 7 | FM-PS-02 no CH backup | CH | backup + restore drill (R-02) | same | no |
| 8 | FM-PS-03 one writer path | CH | S2 writer decoupled (R-22) | `st-sink` per chain | per-chain writer path |
| 9 | FM-PS-04 MV fan-out parts | CH | fan-out and part-rate reduction (R-14) | same | separate server |
| 10 | FM-PS-05 shared user and slot cap | CH | lane users (R-14) | same | separate server |
| 11 | FM-PS-06 shared memory budget | CH | manifest/live drift fixed, `max_server_memory` (PA-07-12) | same | separate server |
| 12 | FM-RM-01 Redis full | Redis | mirror out, cold-prune (R-03) | mirror removed by checkpoint (C7) | separate Redis |
| 13 | FM-RM-02 `swap:idem` fails open | Redis | fail closed, then Postgres authority (R-06) | same | no (it is authority, not capacity) |
| 14 | FM-RM-03 restart without AOF | Redis | nothing durable left in Redis (R-06) | same | separate Redis |
| 15 | FM-RM-08 registry flush and hot-key rewrite | Redis | mirror isolation (R-03) | n/a | separate Redis |
| 16 | FM-RM-09 Redis unauthenticated | Redis | auth + NetworkPolicy (R-04) | same | no |
| 17 | FM-SO-01 candle flood / over-tight edge rule | edge | per-route budgets, origin shedding; never re-add a tight per-IP rule (R-13) | same | no |
| 18 | FM-SO-03 one 89-key Secret | secrets | split per service (R-12) | same | no |
| 19 | FM-SO-09 alerts have no chain label | monitoring | `chain` label on every metric and alert (R-16) | same | no |
| 20 | FM-WS-05 every pod receives the whole firehose | WS | publisher-side interest routing (R-23) | n/a | per-chain ws pods |

I2 would remove the six CH rows (#6–#11 with #2), the five Redis rows (#12–#16) and #20, leaving 7: #1, #3, #4, #5, #17, #18, #19 (doc 15 section 4 count). This is why I1 is the default and why the Stage 0 list, not the processing model, is the isolation program.

**The five cascades (doc 12 section 4) and the link this plan cuts.** (1) Redis full to money guards off: cut by R-03 (headroom) then R-06 (Postgres authority); (2) CH disk full to drops to healers writing the same full store: cut by R-01/R-15/R-22; (3) restart to catch-up to lane saturation to stale signals: shortened by R-22, R-19, R-20, plus the botd I5 age gate (PA-09-09); (4) pool collapse to auth to money routes: cut by R-05 **before** R-06; (5) deploy skew to botd crash loop: cut by R-09.

## 8. Capacity model with assumptions (deliverable 8)

Summarised from doc 16 (not re-derived). Everything here is [Modelled] unless marked [Measured]; production has never run above 872 frames/s (5-min max), so ceilings are not capacity. Model and recompute path: `evidence/16-capacity/model.py`.

**Inputs [Measured]:** Solana 437.4 frames/s mean (peak hour 689.6, trough 273, 5-min max 871.9), 237.3 trade rows/s; indexer 2.52 of 7 cores, 5.75 ms/frame (72 h) and 4.00 ms (peak hour); 600,158 cards, RSS 16.1 GB, limit 20 GiB; ClickHouse CPU p50 0.94, p99 3.10, max 3.77 of 4 cores; Redis 8,887 commands/s, 27.8 MB/s in, main thread 0.165 core; WS 21 sessions (p50), 1.64 MB/s egress; botd 2.92 cores (limit 8, node 7.82).

**Dated cliffs (10-29 18:35Z clock) [Projected]:** CH disk 484.7 GB free, 163 GB/day, full 2.97 d (11-01 17:50Z); if the burst ends, 37 d (12-05); if it doubles, 1.55 d (10-31 07:45Z). Redis 0.59 GB headroom, full 10-31 12:20Z to 11-01 14:15Z (each +1 GB `maxmemory` needs +1.7 GB limit; raising to 5.0 GB with a 8.5 GB limit buys about 4.7 days). Helius 69.95 M left at 8.82 M/day, exhausted 11-06 17:20Z, projected 264 M against 200 M; cycle ends 11-14; needs RPC down 55%. Indexer memory: no date; 1.08 GB headroom at the 10-27 flood peak; a 24 GiB limit gives 5.4 GB.

**Scenarios and first bottleneck (doc 16 section 4, 12):**

| Scenario | F frames/s | Idx cores (5.75/4.00 ms) | CH CPU p99 (util) | First traffic-driven bottleneck |
|---|---:|---|---|---|
| S0 Solana mean | 437 | 2.52 / 1.75 | 3.10 (0.77) | ClickHouse CPU; Helius already 1.30 of daily budget |
| S1 peak hour | 690 | 3.97 / 2.76 | 3.91 (0.98) | ClickHouse CPU |
| S2 Sol + Robinhood | 465 | 2.64 / 1.87 | 3.23 (0.81) | Redis memory if shared (0.94); CH 0.81 |
| S3b + class-B third chain, shared | 602 | 3.39 / 2.43 | 3.89 (0.97–1.07) | Redis memory (1.37), CH CPU |
| S4a Solana x3 mean | 1,312 | 7.55 / 5.25 | 7.28 (1.82–2.32) | ClickHouse CPU, then indexer memory (1.30), CPU envelope (1.08) |
| S4c x3 peak hour (R2) | 2,069 | 11.9 / 8.3 | 9.71 (2.43–2.82) | ClickHouse CPU, then lane 0 (1.33) |
| S4b x10 mean | 4,374 | 25.2 / 17.5 | 21.9 (5.5–7.8) | all; a different architecture |
| S5b Robinhood x10 + Solana | 714 | 3.75 / 2.98 | 4.42 (1.11–1.26) | Redis memory (0.94) then CH CPU |

**Saturation multiples m\* (of the 72 h mean):** Helius below 1 (already over); ClickHouse CPU 1.29–1.43; indexer memory with a 4.3 GB burst 1.07–1.14; CPU envelope 2.78/4.00; lane 0 3.56; botd 3.3; ws-server pod 5.9; Redis main thread 8.3; Postgres pool about 33 on mean throughput (tail-bound today).

**Assumptions most likely to be wrong (doc 16 section 11), carried as experiments:** the ClickHouse CPU split (35% write, 65% read, half of reads scale) → **X5**; capacity ceilings 1,217–1,556 → **E1**; cards grow as traffic^0.5 → **E5/E6**; Redis 0.7 share proportional to frames → CLIENT LIST sampling; Robinhood 15 trades/s and 0.123 core (45 days stale) → **X1**; Azure prices ±25%; WS egress exponent 0.35 from one sample; Helius overage unknown.

**Recovery arithmetic [Modelled]:** a 1 h provider outage at the mean is a 1.58 M-frame backlog draining in 24–34 min (780–1,119 frames/s headroom); 30 min: 12–17 min; 6 h: 141–202 min, 4.8–7.9 h from peak-hour arrival. All of it assumes the provider replays from `from_slot`, which in prod holds only if the boot was anchored (PA-02-01). A 3x-peak spike gives every chain on a shared process 625–1,301 s of head-of-line lag after 30 min; process isolation confines it to the spiking chain but does not shorten it.

**Capacity conclusions that drive the roadmap.** (1) The first limit is ClickHouse, then indexer memory under burst, then the indexer CPU envelope; hence Phase 1 order. (2) R2 is not reachable by a bigger indexer node: it needs about three ClickHouse nodes of work today's way; the lever is less ClickHouse work per trade. (3) Memory decides how many chains one indexer holds: a second Solana-like chain needs 36.2 GB RSS (limit 21.5 GB) and 2.77 GB more Redis mirror than the 0.59 GB left; a Robinhood-like chain is about 2 GB RSS and 0.35 GB mirror. (4) Postgres is tail-bound, not throughput-bound (0.6 busy connections on mean).

## 9. Cost model and major optimisation opportunities (deliverable 9)

**Baseline:** $2.9k per month infra-only (reconciliation above). All dollar figures below are [Modelled] at assumed list prices (D4 $135, D8 $270, E4 $190, F8 $260, P30 $135; ±25%, not verified against the price sheet) and exclude engineer time and provider contracts (Helius plan fee and overage, EVM provider: Unknown).

**Cost per added chain (doc 16 section 10.3, restated for I1):**

| Chain | Design | Incremental / month |
|---|---|---|
| Robinhood-like (15 trades/s Sept, stale) | I1: own process node (D4) + share of CH B (needed anyway) | **$135–149**; with its own Redis $284 (not recommended at I1) |
| Robinhood-like | shared process and stores (rejected for failure-domain reasons) | about $20 |
| Class-B EVM chain plus a Robinhood-like #4, shared | | $218 for both |
| Solana-like | needs partitioning; node + CH node/disk + Redis + egress | about $0.95 k |
| 10x Solana | different architecture | about $12.2k per month total |
| Option C broker (if ever) | Event Hubs Standard / Premium | +$725–935 / +$1,550–1,660 (= 25–32% / 53–57% of $2.9k) |

**Per-session money line:** one concurrent 24/7 session costs about $12.5 per month in egress ($0.062 per GB, upper bound: the whole $264 bandwidth line is attributed to WS). 100 sessions = $1.25k; 1,000 = $12.5k, before compression. This crosses the capacity limit long before capacity binds.

**Major optimisation opportunities, ranked by evidence strength.** Benefit numbers are targets with stated uncertainty, not predictions.

| # | Opportunity | Evidence | Expected benefit | Uncertainty | Change |
|---|---|---|---|---|---|
| 1 | **Background ClickHouse reads are 65% of read bytes** (10.5 of 16.1 TiB/24 h); `candle_backfill` about 4.2 TiB/day-eq, `tape_page` interactive 6.5 TiB/day-eq (about 2 GB/query), `ath_candle_floor` 17.4 TB/7 d; 35% of per-mint rollup answers fall back to raw scans | PA-04-07, PA-07-09, PA-07-16 | the ClickHouse CPU headroom that buys the 1.3–1.4x cliff back; target p99 ≤ 2.4 of 4 cores | share of reads that is CPU-bound unknown until X5 | R-14 |
| 2 | **Write fan-out:** `trades` insert fans out 5.9x over 14 MVs (p50 644 ms); background writes 8.3x new data; candle repair mutations 460–498 GB/day; part rate 22.8 k/h with 9.5 k/h from five small tables | PA-07-13/-14, PA-04-04, PA-04-13 | fewer parts and merges; mutations stop after the repair program; small-table batching | CPU share of merges unknown (X5) | R-14 |
| 3 | **`trades_marks` 15.3 rows per trade** (52 GB stock, 30 d TTL) | PA-05-08 | less fan-out and disk; needs consumer review of which marks are read | reader inventory not done | R-14 |
| 4 | **WS egress: 92.3% of 425.6 GB/72 h is uncompressed pulse msgpack** | PA-08-11, PA-16-08 | if the ratio is 3–5x [Hypothesis, no measurement]: $160–195 per month of the $264 line; larger as sessions grow | compress ratio unmeasured; CPU on ws-server | R-23 |
| 5 | **`botd:watching` 16 MB/s = 53% of Redis ingress, 80 MB resident** (800 bots, 37–74 KB each every 5 s) | PA-06-10 | removes about half of Redis input bytes; frees the largest unattributed mover (7.17 TB/72 h unattributed) | cadence need per consumer unknown | R-24 |
| 6 | **Helius: RPC is 83% of credits**, estimator explains about 60% of invoiced RPC; top lanes cohort_backfill, st-api `getProgramAccounts` (2.06 M credits/7 d, not user-driven), wt_walk, holder_book, transfers_backfill | PA-02-05, PA-10-07 | needs −55% RPC to finish the cycle at 200 M; overage placeholder $320 this cycle (not a fact) | plan fee/overage Unknown; attribution 40% unexplained | R-08 |
| 7 | **Registry mirror 2.77 GB** (81.5% of Redis), 69% of command CPU | PA-06-01/-05 | Redis main instance to about 0.6 GB; removes 10–44 ms stalls | fence redesign | R-03 |
| 8 | **Indexer memory:** RSS/live 1.77, 419,777 "emergency" evictions; allocator (jemalloc feature exists) | PA-03-04/-06/-09 | RSS/live ≤ 1.35 [target]; parking 2.5–7.3 GB live [upper bound, E5] | bytes per card unknown | R-18, R-21, R-27 |
| 9 | **LaserStream 446 GB/day** (2,957 credits/GB; 1.32 M credits/day): not reducible by filter without losing venues; spool would double storage | PA-05-19 | none recommended | – | – |
| 10 | **Postgres:** per-row INSERT loops, `bot_gate_stats` 172 updates/s, bloat 9.5–22 KB/row, `tracked_wallet_trades` 14.5 GB at 51.9% hit | PA-07-17..21 | lower pool pressure; cache hit | – | R-05 |
| 11 | **Staging and wbfimp pools** inside the $2.9k (staging managed RG $195 MTD; `wbfimp` 3 nodes unmanaged by repo, PA-01-07) | PA-01-07, PA-05-17 | scale-to-zero when idle | node SKUs unknown | R-01 |

**What will not save money:** a broker (adds $725–1,660 per month for no measured gain), per-chain Redis/ClickHouse at I2 (+$390 per chain), Redis HA, more ws pods before interest routing.

## 10. Phased implementation roadmap (deliverable 10)

Order is the brief's: correctness and risk reduction, then measured bottleneck removal, then architecture improvements, then multi-chain onboarding. Each change (R-nn) carries the brief's ten fields. Sizes S/M/L/XL are [Judgement]. "Owner" is a role until you name people (unresolved question 6). Every flag name below is a proposal; where the codebase already has the pattern it is named (P1–P8, section Scope).

```mermaid
gantt
  dateFormat  YYYY-MM-DD
  title Roadmap (calendar is a proposal; dates after Phase 0 move with exit criteria)
  section Phase 0 correctness
  Cliffs: disk, Redis, Helius, probe, buy fix :crit, p0a, 2026-10-30, 7d
  Pool budget, auth, authority, frames, secrets :p0b, 2026-11-02, 21d
  section Phase 1 bottlenecks
  X5 + CH headroom + second CH server :p1a, 2026-11-09, 28d
  Observability contract :p1b, 2026-11-09, 28d
  S2 writer decouple, 2d, 2e, 2a, 2b, 2c :p1c, 2026-11-23, 42d
  section Phase 2 seams
  S1, S5, S6 shadow, read plane, triggers :p2, 2026-12-21, 56d
  section Phase 3 multi-chain
  Consolidate trunk, dark lane, finality, ramp :p3, 2027-01-04, 90d
```
Legend: bars are planning aids only; the dependencies and exit criteria below, not the dates, gate each phase. Phase 3 starts only when R-15 exists and Part C Q1/Q2 are answered (section 13).

### Phase 0 — Correctness and risk reduction (entry: now; target 30 days)

**Order inside the phase (why).** Week 1 handles the dated cliffs and the two holes that need no design. Redis headroom (R-03) precedes `swap:idem` fail-closed (else a full Redis blocks every manual swap). The pool budget (R-05) precedes moving any guard to Postgres (R-06b) (PA-15-08: otherwise a pool collapse becomes a money-guard failure, cascade 4). Redis auth (R-04) is staged because all 125 clients are unnamed and use `default` with no password (PA-06-13): a one-step switch would take down every service. Credentials stored by agents are rotated before secrets are split (security audit gap extension).

#### R-01 ClickHouse disk cliff (FM-PS-01)
- **Problem:** local disk 55% used, +163 GB/day (burst 150 + organic 13), full about 11-01 17:50Z, and a full disk is a known deadlock (cleanup needs a 1 MiB reserve). `wallet_tracker` is 211 GiB on the `default` disk, never tiered, 631 GiB/day inserted by `wt_walker`, re-inserting rows merges discard (473.7 GB removed vs 122.7 GB new).
- **Evidence:** PA-07-02, PA-07-15, PA-16-01, PA-01-07, FM-PS-01, PA-12-03.
- **Why better than the alternative:** pausing or pacing the walker restores 37 days of headroom (92% of growth); a PVC expansion alone buys 9.7 days at 163 GB/day. Do both only if the walker cannot pause.
- **Benefit / uncertainty:** removes the nearest cliff; the end date of the backfill is not visible from ClickHouse (owner must give it).
- **Cost / complexity:** S (decision plus a PVC patch, +$124/month for P30→P40, assumed price); no code.
- **Dependencies:** owner of the walker (Q15); `wbfimp` Jobs are unmanaged by the repo (PA-01-07).
- **Correctness risk:** none to I1–I12; D6 improves. A paused walker leaves a watermark behind (no data loss, tenant lag).
- **Rollback:** resume the Jobs; a PVC expansion is online and not shrinkable (cost, not risk).
- **Acceptance:** free ≥ 40% and 7-day projected full date beyond 30 days; `wallet_tracker` growth ≤ 20 GB/day or off the trading disk (R-15).
- **Validate in prod safely:** watch kubelet used bytes and `system.parts` by database via the in-pod client (the MCP role cannot see `wallet_tracker`, PA-07-03); change one thing at a time.

#### R-02 ClickHouse backup and one restore drill (FM-PS-02, P0)
- **Problem:** no backup, no replica, 902 GiB on one disk; the backup manifests exist in `clickhouse.yaml` but are not what runs. 13 settled days already hold duplicate keys and `candles_*` take 460–498 GB/day of mutations; there is no way back from a bad mutation.
- **Evidence:** PA-07-01, PA-07-07, PA-07-14, FM-PS-02, PA-01-09, ADR-005.
- **Why better:** a backup in a separate account is the missing recovery objective; a replica is not a backup and costs 2x. Replica is trigger-gated (T-chcpu, T-disk).
- **Benefit / uncertainty:** D6 achieved for ClickHouse; restore time for 902 GiB unmeasured (drill settles it).
- **Cost / complexity:** M; storage in a separate account (Blob cool about $0.0184/GB-month assumed, tiered data not duplicated); bandwidth.
- **Dependencies:** R-01 first (backups cannot start on a full disk); separate Azure account/credentials (do not reuse the shared Secret, R-12).
- **Correctness risk:** backup reads add I/O on a CPU-saturated server: throttle and run at the daily trough (273 vs 437 frames/s).
- **Rollback:** disable the job; no data touched.
- **Acceptance:** `system.backups` shows daily success; a restore of one small database and one large partition to the lab cluster verified; RPO/RTO written down.
- **Validate:** restore only on the lab cluster, never staging (PA-12-05).

#### R-03 Redis headroom now, mirror out next (FM-RM-01/-08)
- **Problem:** 85.1% of `maxmemory`, +0.21–0.34 GB/day, third full event in 18 days; registry mirror 2.77 GB = 81.5%; `noeviction` makes writes `-OOM` (9.12 M served); a failed flush skips the HDEL that would shrink the mirror.
- **Evidence:** PA-06-01/-03/-05, PA-16-01, PA-12-01, FM-RM-01.
- **Why better:** raising the limit alone is the fourth raise in 18 days (option 0, "not sustainable"); isolating the mirror removes the cause and the 10–44 ms script from the bus. Do the raise as a bridge, then (a) cold-prune (TRE-5451), (b) the mirror move.
- **Benefit / uncertainty:** bridge: +1 GB `maxmemory` with +1.7 GB limit (5.0 GB / 8.5 GB gives about 4.7 days; the `dataarm8` node has about 11 GiB free but limit sum is 112% of allocatable). Move: main instance falls to about 0.6 GB [Modelled]. Fence redesign is the uncertainty.
- **Cost / complexity:** bridge S; cold-prune M; mirror instance L (one pod, 4–5 GB node memory, boot hydrate path changes, ADR-022).
- **Dependencies:** leader fence needs the Postgres epoch as arbiter once the mirror leaves the lock's instance (doc 06 6.6); stale `temp-233998.rdb` 1.14 GB removed (PA-06-12).
- **Correctness risk:** W5 (one leader per epoch), D6 (boot hydrate). Do not enable AOF (2026-06 OOM cause).
- **Rollback:** flag for mirror target (P3); dual-write both for 24 h and compare `HLEN` and sampled field digests (P7); the old key stays until verified.
- **Acceptance:** used/maxmemory ≤ 60% for 14 days; `-OOM` replies = 0; flush script p99 < 5 ms on the bus; standby boots from the new mirror before taking the lease (P2).
- **Validate:** P2 shadow standby; restart rehearsal on ft-1 or the lab cluster.

#### R-04 Redis authentication and network isolation (FM-RM-09, P0)
- **Problem:** `default` user, no password, 125 of 125 clients unnamed, flat network (zero NetworkPolicies), any pod can publish a bot command or `FLUSHALL`; no audit trail, so use cannot be detected.
- **Evidence:** PA-06-13, PA-01-04, FM-RM-09, FM-SO-06, ADR-035.
- **Why better:** ACL users per service with named clients and NetworkPolicy allow-lists close both reachability and identity; moving money state to Postgres removes the high-value targets (R-06) but not `FLUSHALL`.
- **Benefit / uncertainty:** closes the top-2 ranked row; rollout risk is the cost: each of ~12 client types must carry a secret.
- **Cost / complexity:** M; staged: (1) set client names and response timeouts (PA-06-14); (2) create ACL users beside `default`; (3) switch clients one service at a time; (4) disable `default`; (5) NetworkPolicies, staging excluded.
- **Dependencies:** R-12 (do not put a new Redis password into the shared 89-key Secret); redis-rs 0.27.6 lacks response timeouts by default.
- **Correctness risk:** an outage of the bus is an outage of frames and bot commands (I6, I10); a failed switch must be one service at a time.
- **Rollback:** `default` stays enabled until step 4; each service has the old env until accepted.
- **Acceptance:** `CLIENT LIST` shows 0 clients on `default` and 0 unnamed; a test pod outside the allow-list cannot connect.
- **Validate:** lab cluster rehearsal; canary one service (st-rt-canary) first (P8).

#### R-05 Postgres pool budgets, auth cache, bound the recompute (FM-PS-09, FM-PS-14, P0)
- **Problem:** 176 (254 at HPA max) client connections over 20 pooler server connections; acquire timeout 5 s; auth makes two uncached reads per request; one position-card statement returns up to 99,786 rows, runs to the 120 s timeout and held 5.4 of 36 connections for 42 min with `TRACKED_TRADE_DB_WRITES=0` (on data nothing uses); tuner runs a full-history query per active bot every 60 s.
- **Evidence:** PA-07-06, PA-10-01/-02/-03/-04, PA-09-02, FM-PS-09/-14, PA-16-12.
- **Why better:** the mean demand is 0.6 busy connections; the pool is tail-bound, so bounding the statements and budgeting per service fixes the cause; a bigger pool or another database does not.
- **Benefit / uncertainty:** removes cascade 4's trigger; budget numbers need the application-role view (`pg_stat_activity` is blind for the `postgres` role, PA-07-23).
- **Cost / complexity:** M (limit/paginate the recompute, per-service pool env, TTL auth cache with revocation check, idle-in-transaction timeout, move `tracked_wallet_trades` history out).
- **Dependencies:** none; precedes R-06b.
- **Correctness risk:** auth cache must not extend a revoked session: cache only the `users`/whitelist reads, revocation stays authoritative (D4).
- **Rollback:** env flags per service (P3).
- **Acceptance:** pool idle never 0 in 14 days; p99 acquire < 100 ms; no statement above 5 s on the st-api role; `StApiErrors` pool-timeout count 0.
- **Validate:** Supabase logs plus Prometheus pool gauges; flag one service at a time.

#### R-06 Money and security state authority to Postgres (FM-RM-02, FM-RM-03, FM-BX-15)
- **Problem:** `swap_idempotency::claim` fails open on any Redis error and `noeviction` makes `SET NX` an error when full; claim lost on restart (TTL 900 s); `auth:revoked` lost on restart or refused at write; `botcmd` stream without AOF, publisher best-effort (182 rejected on 10-29); second botd replica protected by the manifest only.
- **Evidence:** PA-06-02/-04/-07, PA-12-01, PA-09-07, FM-RM-02/-04, ADR-002.
- **Why better than the alternative:** AOF on this Redis is not viable (820 MB hash rewritten every second; caused the 2026-06 OOM); Sentinel/replica fencing is unsound (ADR-002 review); a Postgres row gives an exactly-once claim at 0.03/s.
- **Benefit / uncertainty:** closes P0 rows FM-RM-02 and, with R-07, FM-BX-02/-08; ws-server has no Postgres client, so the revocation read path needs a small dedicated pool (design to confirm).
- **Cost / complexity:** L, in two steps: **6a** (after R-03) `swap:idem` fails closed behind a flag with a counter for refusals; **6b** (after R-05) shadow-claim in Postgres while Redis stays authoritative, count disagreements, then flip; same for `auth:revoked` and `botcmd`; bot lease row.
- **Dependencies:** R-03, R-05; ws-server pool budget counted in R-05.
- **Correctness risk:** I1, I6, I7, I12, D4. Fail closed trades availability for safety: a Postgres outage blocks manual swaps (accepted; the pool budget limits it).
- **Rollback:** flag back to Redis authority; the Postgres rows remain.
- **Acceptance:** zero fail-open claims (counter exists); duplicate-claim disagreement count 0 for an agreed period before the Redis path is removed; killing Redis in the lab cluster does not duplicate a swap or revive a revoked session.
- **Validate:** P7 shadow claims; P8 canary by user flag; lab cluster Redis kill drill.

#### R-07 Buy double-execution, persist-after-land, sell breaker (FM-BX-02, FM-BX-08, FM-BX-15)
- **Problem:** `signature_status_searched` maps HTTP error, 429 and parse failure to `NotFound`, and the buy re-sign loop treats `NotFound` as proof of not-landed and signs again (up to 3 times); `record_buy`/`record_sell` are three auto-commits, so a landed trade can leave a RAM-only position and a committed-pending reservation, with no reconciler; no durable intent (the `bot_tx_attempts` insert is spawned and unawaited); no sell-side insufficient-balance latch (one bot at 330 consecutive failures).
- **Evidence:** PA-09-03/-04/-05/-11/-15, FM-BX-02/-08, EX-02, EX-08, I1, I2, I7, I12.
- **Why better:** returning `Unknown` and blocking re-sign is design-small and testable off prod; a full ledger service is not justified (doc 07 Part C).
- **Benefit / uncertainty:** removes the top-3 ranked row's mechanism; frequency of the status-read failure is Unknown (no cause counter), so add the counter first.
- **Cost / complexity:** M (tri-state status; one transaction per fill; awaited intent insert; latch; counter for NotFound causes; reconciler on boot for landed-unpersisted).
- **Dependencies:** pool budget R-05 so persist is not starved; exhausted-resign classification (PA-09-15) changes refunds.
- **Correctness risk:** this is the money path: I1, I2, I3, I7, I12. A too-conservative `Unknown` strands funds as committed-pending until the reconciler resolves them.
- **Rollback:** behaviour flag per path; the old classifier stays selectable.
- **Acceptance:** fault injection (status read returns 429/500/parse error) never produces a second signature; a kill between submit and persist is reconciled on boot; `PersistTradeFailed` is split paper/live (MA-19).
- **Validate:** paper bots first (I9 keeps paper off chain), then live bots by user flag at small size; staging is not isolated, use the lab cluster.

#### R-08 Helius credit budget (FM-IN-09, PA-12-04)
- **Problem:** 7.95 days to exhaustion, 132% projected; RPC is 83% of credits, mostly background lanes, and the same RPC decides whether a buy landed and feeds the healers.
- **Evidence:** PA-02-05, PA-05-19, PA-10-07, PA-16-01, ADR-036.
- **Why better:** an upgrade only if the owner prefers; pacing the four background lanes and `getProgramAccounts` callers is free and reduces demand 55%; a second vendor for status reads is Phase 1.
- **Benefit / uncertainty:** the cycle finishes at ≤ 200 M; 40% of invoiced RPC is not explained by the estimator.
- **Cost / complexity:** S–M (per-lane budget env; a reserved budget for the buy-status oracle).
- **Dependencies:** none; Q14.
- **Correctness risk:** pacing delays backfills (D2 rollup drift repair), never live ingest (LaserStream credits are separate, 1.32 M/day).
- **Rollback:** raise budgets.
- **Acceptance:** projected cycle end ≤ 190 M; `RpcCreditBurnRateCeiling` below 3 M/day for 7 days; status-oracle calls never rate-limited by the budget.
- **Validate:** `helius_usage` daily; per-lane `helius_credits_estimated_total`.

#### R-09 botd probe/manifest skew and drain budget (FM-BX-18, PA-09-12/-06)
- **Problem:** live Deployment hand-patched to `/healthz` threshold 120; main's manifest probes `/startupz`, which the running image `5a5c9f8a6` does not serve; applying main re-opens the 10-29 crash loop (0 replicas for 16 min); drain budget 35 s vs a 30 s uninterruptible confirm window.
- **Evidence:** PA-09-12, PA-09-06, PA-01-01, FM-BX-18, I11, memory botd startup-probe crash loop.
- **Why better:** deploy the image first, then apply the manifest; the drain fix is code.
- **Benefit / uncertainty:** removes a latent outage. Restart count (about 21 pod replacements/7 d) means the exposure is weekly.
- **Cost / complexity:** S (ordering rule + check) / M (abortable confirm window).
- **Dependencies:** #4109 follow-ups (deadlines, Ready test, docs) merged.
- **Correctness risk:** I11 (deploy does not strand a trade); I4.
- **Rollback:** re-patch the live probe.
- **Acceptance:** `kubectl diff` of botd shows no probe drift; a rolling restart drains with zero stranded trades in the lab cluster.
- **Validate:** apply only after the image check `git show <image>:crates/st-botd/src/http.rs | grep startupz` is non-empty.

#### R-10 Holder-walk SQL bug (PA-04-01, FM-IX-14, P1)
- **Problem:** the candidate query `... OFFSET 0SETTINGS ...` (guard lacks a leading space) is rejected every 5 minutes (288 a day); the backfill lane never gets candidates; unit test checks a different string; no alert.
- **Evidence:** PA-04-01, PA-07-11, FM-IX-14.
- **Why better:** one-character fix plus a test that executes the query text against ClickHouse syntax check (EXPLAIN) and an alert on a persistent syntax-error rate.
- **Benefit / uncertainty:** restores the holder backfill; may add ClickHouse load (background lane) — do after R-14 gating.
- **Cost / complexity:** S. **Dependencies:** R-14 (lane budget) so the revived lane does not add CPU unbounded.
- **Correctness risk:** D1/D2 improve; holder reads are `HOLDER_DURABLE_TRUST=off`, so no consumer reads it yet.
- **Rollback:** disable the lane. **Acceptance:** 0 syntax errors in 7 days; candidates > 0; lane read bytes within budget.
- **Validate:** staging/ft-1 run, then one hour in prod with the lane budget.

#### R-11 Number the unsequenced frame classes (FM-WS-04, PA-08-02/-15)
- **Problem:** `marks_patch`, `dev_tokens`, `callout`, `terminal_trade`, `status/refresh` carry no counter; Redis pub/sub has no replay; the client accepts `useq` gaps; `RoomSeqTracker` ignores `epoch`; `bar` frames are 35% "unsequenced" only because the relay does not track `bar_seq`.
- **Evidence:** PA-08-02/-15, PA-13-07, FM-WS-04, FM-RM-05, ADR-032.
- **Why better:** the pattern exists (`bar_seq`, `/pulse` ring); extending it makes loss both detectable and repairable. Another socket or transport buys nothing measured.
- **Benefit / uncertainty:** D3 achieved for these classes. The exposure is latent (0 resubscribes in 7 d), so the benefit is detection plus bounded repair.
- **Cost / complexity:** M (server counters, client gap anomaly and epoch, relay tracks `bar_seq`; FE change in `trenchers_fe`).
- **Dependencies:** none; envelope shape agreed in ADR-032.
- **Correctness risk:** D3; capability negotiation (`ROOM_CLIENT_CAPS`) so old clients ignore new fields.
- **Rollback:** capability flag.
- **Acceptance:** every class increments `ev_lost_total{reason=seq_gap}` on an injected hole; `RealtimeRoomFramesUnsequenced` falls to 0 for classes that now carry counters.
- **Validate:** st-rt-canary extended to the new classes; dual-publish compare (P7) of sequence chains.

#### R-12 Secrets split and credential rotation (FM-SO-03/-04)
- **Problem:** one 89-key Secret is `envFrom`-ed by seven Deployments including public-facing ws-server and st-ai (treasury seed, keystore master key, Privy secret); staging reportedly holds equal values; cluster-admin CI and agent permission rules.
- **Evidence:** PA-01-03, PA-01-13, FM-SO-03/-04, security-audit gap extension 10-28 (rotate agent-stored credentials first), ADR-035.
- **Why better:** per-service Secrets with only the keys each service reads; this is the security audit's first item and an isolation prerequisite for a second chain (EVM signing keys must not join the shared Secret).
- **Benefit / uncertainty:** shrinks the custody blast radius; rotation state is Unknown (owner-run).
- **Cost / complexity:** L (89 keys inventoried by consumer; rollout per service).
- **Dependencies:** owner action; coordinates with R-04.
- **Correctness risk:** a missing key breaks a service at boot; guarded services (mcpd, labd, tracker, alt-fleetd) can silently skip a roll (PA-01-13).
- **Rollback:** keep the old Secret mounted until each service is verified.
- **Acceptance:** no public-facing Deployment mounts treasury or keystore keys; `kubectl` env diff by service matches the inventory.
- **Validate:** service by service in the lab cluster.

#### R-13 Edge policy (FM-SO-01, FM-SO-05)
- **Problem:** the 10-27 candle flood fed an OOM loop; the emergency per-IP rule (40 per 10 s) then blocked 252 real IPs for 19 h because one terminal sends about 2,000 candle requests a minute; four public LoadBalancers have no source ranges; edge config is not in the repo.
- **Evidence:** FM-SO-01/-05, PA-10-19, PA-10-12, memory indexerd OOM flood 10-27 (never re-add tight per-IP `/candles` limits).
- **Why better:** shed at the origin (#4049 live), per-route budgets with a canary alert on blocks, source ranges on admin surfaces.
- **Cost / complexity:** M. **Dependencies:** owner Cloudflare token (GET-only review first).
- **Correctness risk:** false positives block real users: the rule needs a block-rate alert.
- **Rollback:** rules are config. **Acceptance:** edge rules exported to the repo; block-rate alert exists; admin LBs have ranges.
- **Validate:** read-only ruleset export, then changes during low traffic.

**Also Phase 0, zero cost:** hold `CH_*` knob flips outside planned windows (FM-IX-12); run the cheap SELECT-only experiments E3 and E6 (and X5 below) now; remove the stale `temp-233998.rdb`; set Redis client names.

**Phase 0 exit criteria (all measurable):** (1) CH free ≥ 40% and backup restore drilled; (2) Redis ≤ 60% of `maxmemory` for 14 days with the mirror isolated or byte-budgeted; (3) fail-open claim counter = 0 and `swap:idem`/`auth:revoked`/`botcmd` authority in Postgres with zero shadow disagreements; (4) pool idle never 0 for 14 days; (5) status-read fault injection never double-signs; (6) Helius projected cycle end ≤ 190 M; (7) Redis `default` user disabled and NetworkPolicies live; (8) unsequenced classes numbered; (9) shared Secret split for public-facing services. **Experiments before Phase 1:** E3, E6, X5 (all read-only SELECTs). **Reversible:** every item is flag- or rollback-able except PVC growth and rotated credentials.

### Phase 1 — Measured bottleneck removal (entry: Phase 0 exits 1–5 met; target 8–10 weeks)

**Order (why).** X5 first, because every ClickHouse ranking in doc 16 rests on an unmeasured CPU split. Then ClickHouse headroom, then S2 (it removes the 269 s freeze and its catch-up burst), then doc 14's fixes in order 2d, 2e, 2a, 2b, 2c behind flags, with the observability contract in parallel (it is the instrument that proves each fix).

#### R-14 ClickHouse CPU headroom (FM-PS-04/-05/-06, FM-IX-15; PA-16-02)
- **Problem:** p99 3.10, max 3.77 of 4 cores; saturation at 1.3–1.4x; one `trenchers` user (profile `default`, 56 slots) carries writers, interactive, background and AI reads (66 refused at 12:00Z, 701 on 10-27); 65% of read bytes are the indexer's background lane; trades fan-out 5.9x; live server is 20 GB / 24 Gi while main's manifest says 40 GB / 48 Gi (never applied; applying it strands CH, PA-01-02).
- **Evidence:** PA-16-02, PA-07-04/-09/-12/-13/-14/-16, PA-04-07/-13/-16, PA-05-08, ADR-033.
- **Why better:** the lever is less work per trade, not more nodes: R2 needs 9.71 p99 cores (about three nodes); a replica is trigger-gated.
- **Benefit / uncertainty:** target p99 ≤ 2.4 of 4 cores (60%) and no 5-minute max above 3.0; the amount that is reads versus merges is Unknown until X5, so the plan is ordered by evidence: (a) bind `st_interactive`/`st_background` profiles to users; (b) budget background lanes (`candle_backfill`, `cohort_rederive`, `ath_candle_floor`, `api_kol_day_chunk` 1.56 TB/7 d); (c) serve open-day rollup answers from the fold to remove the 35% raw-scan fallback; (d) stop candle repair mutations after the program; (e) batch the five small tables; (f) review `trades_marks` readers.
- **Cost / complexity:** M–L, mostly configuration and lane budgets; code for (c).
- **Dependencies:** X5; owner of the repair program; precedes R-19/R-20.
- **Correctness risk:** D2 (rollup identity) while mutations stop; bots read counters (gates) — do not starve interactive reads.
- **Rollback:** profile/user config; lane budgets by env (P3).
- **Acceptance:** CH p99 ≤ 2.4 cores for 7 days; refused queries 0 at peak; raw-scan share < 10%; `ClickHouseRawScanShareHigh` clear.
- **Validate:** `system.query_log` by user and lane before/after; ft-1 ClickHouse benchmark harness for query shapes; one lane at a time.

#### R-15 Second ClickHouse server (FM-PS-01/-06; ADR-027)
- **Problem:** `wallet_tracker` (23% of local bytes, different recovery objective, CPU and merges on the trading server) and the future `pulse_evm`.
- **Evidence:** PA-07-02/-03, doc 07 Part C, doc 15 section 4 (c).
- **Why better:** a storage policy cannot move CPU, merges or memory; per-chain servers by default are unjustified (rev-2 review).
- **Benefit / uncertainty:** frees the trading server from the tenant; Robinhood's database gets a home at no extra server cost. Does the walker account for the CPU? Unknown (doc 16 Q6).
- **Cost / complexity:** L (node about $190 + disk about $135, shared by two tenants; migration of 211 GiB; MCP role visibility).
- **Dependencies:** R-01, R-02; owner of the walker.
- **Correctness risk:** none to trading invariants; D6.
- **Rollback:** keep the old database read-only until the new one is verified.
- **Acceptance:** `wallet_tracker` off the trading volume; ClickHouse A growth ≤ 20 GB/day; second server backed up.
- **Validate:** copy by partition, compare row counts and sampled digests (P6), switch writers by env, then drop.

#### R-16 Observability contract (PA-13-19; ADR-030)
- **Problem:** no `chain` label anywhere; 15.3% of `pulse.trades` bypasses `writer_sent` (side-pool early return at `st-indexerd.rs:463`, RPC pool-poll direct send at `:33909`); `inserted` counts at buffer accept; 18.7 M PumpSwap fills (45% of parses) have no recorded reason; no producer-side command counter; no per-channel publish counter; browser leg 4.8% sampled.
- **Evidence:** PA-13-01..08, PA-13-10..13, PA-13-19, FM-SO-09, FM-RM-05.
- **Why better:** adopt doc 13 Part 7 verbatim: five counters per stage (`ev_in`, `ev_out`, `ev_rejected{reason}`, `ev_dup`, `ev_lost`, plus `ev_inflight`), labels `chain, adapter, plane, stage, lane, reason`, the conservation recording rule, the `(chain, stream, epoch, seq)` envelope, per-block dual-entry ledgers for every plane, an `rpc_sample_reconcile` job, 1-in-10,000 hash-sampled traces to Loki or ClickHouse (Tempo is down).
- **Benefit / uncertainty:** turns "0.3% at the commit end, unknown in the middle" into stated loss per stage; cardinality is safe (59,077 series; ≤ 8 chains).
- **Cost / complexity:** L, incremental by plane; start with `parse→registry→write→commit`.
- **Dependencies:** none; needed by every later gate.
- **Correctness risk:** metrics only, but the count point must be the same code point on every lane (rule 1) or the invariant lies.
- **Rollback:** metrics are additive. **Acceptance:** conservation alert silent for 7 days on the trade plane; reasons for the 18.7 M PumpSwap parses explained; chain label on 100% of new series.
- **Validate:** shadow recording rules first; compare with the slot ledger.

#### R-22 Writer decoupled from `CH_*` DDL — seam S2 (FM-IX-12; PA-14-02)
- **Problem:** any of about 30 `CH_*` knobs changes the DDL identity, aborts the shadow cutover (`aborted_schema`) and leaves a 4–5 min window with no ClickHouse writer and no SOL/USD publisher (observed 10-28, freeze 268.8 s); the larger part of the 296 s ingest lag.
- **Evidence:** PA-03-12, PA-14-02, PA-15-09, FM-IX-12, memory indexerd knob flip handover gap.
- **Why better than 2a–2e:** none of 2a–2e touches it; a log would not remove it either. The writer queue + WAL already exist.
- **Benefit / uncertainty:** freeze from 269 s to the planned-deploy median 5.6 s [Modelled]; catch-up drain 1–7 s.
- **Cost / complexity:** M–L. **Dependencies:** R-16 gauges; WAL bytes per hour Unknown (sizes the spill).
- **Correctness risk:** W1, W2, W3, W6, D1: the fold keeps running while rows spool.
- **Rollback:** P3 flag. **Acceptance:** a rehearsed knob flip on ft-1 with `gap_slots` = 0 and bounded spill depth; no `aborted_schema` freeze above 10 s.
- **Validate:** ft-1 rehearsal (P1), then a low-traffic window.

#### R-17..R-21 Doc 14 fixes 2d, 2e, 2a, 2b, 2c (in this order, each behind a flag)
- **R-17 (2d) sweeps off ingest workers.** Problem: `recompute_all_cards`, `holder_book_evict` (≤ 251 s), cold prune, `board_pages` run on ingest workers; 30% of 96,117 slow handler calls overlap them. Evidence: PA-03-07/-08, PA-14. Benefit: fewer ≥ 50 ms handler calls [target −50%]. Cost M. Risk: W4 (counter overlay), eviction semantics. Rollback: flag. Accept: slow-call count down ≥ 50% on the same recording. Validate: P1 with the E1 harness.
- **R-18 (2e) parser pre-dispatch, key-table reuse, allocator.** Problem: 17 parser calls per frame at 4.1% match; RSS/live 1.77; 1.89 M allocs/s. Evidence: PA-03-09, F19–F20. Benefit: RSS/live ≤ 1.35 and handler p99 not worse than +10% [E4 targets]; gain in cores is a Hypothesis until E4. Cost M. Risk: **D1** (a skipped parser loses events), W1. Rollback: flag. Accept: dual dispatch on the tee, per-venue parsed event sets identical (zero-diff gate). Validate: P1.
- **R-19 (2a) lane-0 split by primary mint (seam S3).** Problem: lane 0 carries 43% of updates at 1.31 ms and all multi-mint and no-mint txs; ceiling 1,556 frames/s; 8,792 out-of-order multi-mint fills in 7 d. Evidence: PA-03-01/-15, PA-14-01. Benefit: lane bound to at most 3,345 frames/s but CPU binds first (1,217–1,750), so the gain is overload behaviour, not throughput, until 2d/2e land. Cost M. Risk: **D8**, W4. Rollback: per-class flag. Accept: out-of-order fill rate (17,759 per 152.4 M) does not rise; would-lane counters (E2) read first. Validate: P4.
- **R-20 (2b) `try_send` + bounded spill + written shed order (seam S4).** Problem: recv task stalls every lane; lag +0.18–0.70 s per second of burst; a plain drop loses registry state since `gap_heal` repays ClickHouse only. Evidence: PA-03-02, PA-14-07. Benefit: bounded lag instead of a socket stall; spill ≈ 3.8 MB/s at R2 excess (2.3 GB/10 min). Cost L. Risk: D1, W3, W6, I5 (old frames replayed after spill); never shed money-path updates (ADR-023). Rollback: flag. Accept: stall the fold in fault injection, spill depth bounded, drain order correct, card digests equal to an unstalled run (needs P6 harness). Validate: P1 fault injection on ft-1.
- **R-21 (2c) evictor tier relabel.** Problem: 419,777 "emergency" vs 8,167 "budget" evictions; eviction destroys state (thin re-adoption). Evidence: PA-03-06. Benefit: honest tiers; raise the pod limit to 24 GiB (+4 GiB) meanwhile. Cost S. Risk: W4. Rollback: flag. Accept: eviction counters by tier match intent; thin re-adoption rate not higher. Validate: counters.
- **Common fields for R-17..R-21.** Why better than the alternative: each is separable, flag-gated and tied to a measured finding, whereas a keyed leased pool (B2) changes five mechanisms at once and its gain over D rests on E1/E5/E8, none run. Dependencies: R-14 exit (ClickHouse headroom), R-16 (proof), E1/E4 before 2e/2a. Cost per fix as listed. Validate in prod: ship dark (flag off), then canary on the standby (P2) before the leader.

#### R-23 WS egress and per-pod firehose (FM-WS-05; PA-08-10/-11)
- **Problem:** 92.3% of 425.6 GB/72 h is uncompressed pulse msgpack; every pod receives all `room:events` (1.2 k/s) and discards 91%; no total-session cap (PA-08-09).
- **Evidence:** PA-08-09/-10/-11, PA-16-08, ADR-032.
- **Why better:** compression and publisher-side routing cost less than adding pods or a regional tier; no measurement supports regional fan-out.
- **Benefit / uncertainty:** egress $160–195 per month if the ratio is 3–5x [Hypothesis]; ws ingress falls to the watched buckets only.
- **Cost / complexity:** M. **Dependencies:** R-11 (envelope). **Risk:** D3; client capability gating.
- **Rollback:** capability flag. **Acceptance:** compressed share ≥ 80% of pulse bytes, ratio measured; ws `no_subscriber` < 30% of received. **Validate:** A/B by client capability (P8).

#### R-24 `botd:watching` rewrite cut (PA-06-10)
- **Problem:** ~800 bots rewritten every 5 s, 37–74 KB each: 16 MB/s = 53% of Redis ingress, 80 MB resident. **Evidence:** PA-06-10. **Why better:** write on change or slower cadence; consumers (UI watch card) tolerate staleness (replaceable state). **Benefit:** about half of Redis input bytes [Modelled]. **Cost:** S–M. **Risk:** UI freshness only. **Rollback:** cadence env. **Accept:** `botd:watching` bytes/s down ≥ 70%; no UI complaint. **Validate:** per-channel bytes via `CLIENT LIST` sampling.

#### Also Phase 1
- **S7 (config):** stop folding and publishing pre-warm rooms nobody views (54% of produced events are room frames for 29 viewed rooms; 3.96 per fill). Gate: `ws_room_frames_total{verdict}` baselines (374 M ok, 201 M unsequenced, gap 0, reset 29.1 k) must not regress; produced/published ratio (474.8 M / 390.7 M) tracked.
- **Botd I5 stale-frame gate** (PA-09-09): reject entries on frames older than a bound; exits keep the 2 s re-eval.
- **Second provider for the buy-status oracle** (PA-12-04): separates recovery from execution credits (ADR-036).
- **Redis `botcmd` and facts (finish R-06).**
- **Postgres:** per-row INSERT loops and bloat (PA-07-18/-19).

**Phase 1 exit criteria:** CH p99 ≤ 2.4 cores for 7 days and a written T-chcpu verdict; handover freeze p99 < 10 s with a rehearsed `CH_*` flip; slow handler calls down ≥ 50%; RSS/live ≤ 1.35 and burst headroom ≥ 4 GB; conservation alert silent on trade, signal and delivery planes for 14 days; Helius cycle ≤ 190 M for two cycles. **Experiments before Phase 2:** X5, E1, E4, E10 (boot decomposition), E2 (read the would-lane counter 7 d), E3, E6. **Reversible:** all flags; the second ClickHouse server migration reversible until the old database is dropped.

### Phase 2 — Architecture improvements: B's seams, fired by triggers (entry: Phase 1 exits; target 8 weeks, then continuous)

The seams are valuable regardless (doc 15 section 8); stages beyond them fire on triggers (section 11), not on the calendar.

#### R-25 `ChainEvent` + `event_id`, dual-computed — seam S1 (FM-IN-04, FM-IN-13; PA-11-02/-05)
- **Problem:** `TokenMint(Pubkey)` cannot represent an EVM address; ft-1's `(block_number, log_index)` insert-once loses to an orphan/canonical swap; reorg re-delivery is a new duplicate source. **Evidence:** PA-11-02/-05/-06, PA-02-04, ADR-014. **Why better:** identity before the second chain is cheaper than after; no broker is needed. **Benefit:** a 7-day 1:1 check of `event_id` against today's key before any key change. **Cost:** M. **Depends:** R-16. **Risk:** W1, D7. **Rollback:** drop the computed column. **Accept:** `event_id` 1:1 with `(mint, slot, signature, event_index)` over 7 days on the tee. **Validate:** P1/P7.

#### R-26 `DecodeContext` — seam S5 (PA-14-05)
- **Problem:** parse arms read registry maps, so decomposition, a decode pool and E9 are impossible. **Why better:** behaviour-preserving refactor of the registry reads in 17 parsers; no new stage. **Benefit:** unlocks multi-mint decomposition (B6, ADR-024) and the E9 determinism test. **Cost:** L (81,571-line `registry/mod.rs` touched only at reads). **Risk:** **D1** (PumpSwap orientation, DAMM adoption, DLMM birth guards, quote book). **Rollback:** flag per parser. **Accept:** dual decode on the tee, zero-diff event sets. **Validate:** P1.

#### R-27 Parked card store — seam S6, shadow then live (PA-14-06/-10; ADR-025)
- **Gate:** E5, E6, E7 must pass first. **Problem:** 527 k of 600 k cards have no 24 h ring but cost the same 15.2 KB upper bound; memory binds at 1.07–1.14x with a 4.3 GB burst. **Benefit:** 2.5–7.3 GB live (4.4–12.9 GB RSS) [upper bound, depends on bytes per card]. **Cost:** L. **Risk:** W4, D2 (counters), board columns pin cards 7 days, 145 k token-card lookups/day. **Rollback:** per-tier flag. **Accept:** un-park p99 × rate ≤ 5% of one worker (E7); shadow store matches at each would-be un-park. **Validate:** read-only shadow populated in parallel. **Fires on:** T-mem.

#### R-28 Read-plane isolation (FM-IX-02; ADR-028)
- **Problem:** terminal HTTP (candles 731,242 and snapshot 174,927 requests/72 h) is served by the ingest process; one worker, 46 k–102 k tasks alive before OOMKill. **Evidence:** PA-03, PA-04, FM-IX-02, doc 14 section 7. **Why better:** separating the read plane from the fold removes the only way a request pattern kills ingest; `st-market` read models (ADR-008) are the path but not a prerequisite. **Benefit:** FM-IX-01 loses its trigger. **Cost:** L–XL. **Risk:** read parity (D2). **Rollback:** route flag. **Accept:** a candle flood in the lab cluster does not move ingest lag. **Validate:** P8 canary routes.

#### R-29 Triggered steps (not scheduled)
- **B2 leased work-conserving pool** (fires on T-cpu or T-lag); **B5 publication stage** (T-pub); **key-range split with aggregator** (T-cpu after B2); **multi-mint decomposition B6** (E2 shows need, R-26 done); **C1–C4 spool + log + sink in shadow** (T-det; ADR-031/019). Each requires its ten fields to be re-opened as a new ADR revision with the then-current numbers. They are listed with the invariants at risk in doc 15 sections 6–7.

**Phase 2 exit criteria:** S1 1:1 for 7 days; S5 zero-diff; S6 shadow matches with E7 pass (or a written decision not to park); read plane flood drill passed; trigger table reviewed with current numbers. **Experiments before Phase 3:** E5, E6, E7, E8 if B5 is on the list, E9 if C is on the list. **Reversible:** all (each behind a flag; old paths stay).

### Phase 3 — Multi-chain onboarding (entry: R-15 exists, R-12/R-04 done, Part C Q1 and Q2 answered; Robinhood read-only first)

Robinhood is about 7% of Solana's trade rows (September, stale); run it at isolation **I1** (process per chain; shared Postgres with a `chain` column; shared Redis bus with `{chain}:` prefix; family database on the second ClickHouse server; per-chain provider budget and breaker). The relayout of Solana's `pulse.*` rollups is deferred until a second EVM chain exists (candles/holder rows would merge equal addresses; ADR-020).

#### R-32 Reconcile `origin/robinhood` onto main (ADR-015; PA-11-08)
- **Problem:** 317 commits ahead, 11,004 behind, merge base 2026-09-09; migration number 0051 differs between trees; no chain type in main. **Why better:** a long-lived branch is the failure ADR-015 named. **Benefit:** one trunk. **Cost:** XL. **Depends:** R-25. **Risk:** migration collisions (CI check from ADR-015), D7. **Rollback:** the lane stays disabled (`enabled=false`). **Accept:** EVM crates build on main with the chain registry disabled by default; migration-collision CI green. **Validate:** dark run into a scratch database.

#### R-33 Robinhood dark read-only lane (A8; ADR-020, ADR-026)
- **Problem:** the lane is a stale sibling stack; no reorg handling; Pons is the only decoded venue; October venue mix Unknown. **Evidence:** PA-11-05/-06/-09/-10..13, FM-IN-13. **Why better:** a process per chain contains heap, receive path, DDL writer and standby (FM-IX-01/-06/-08/-12/-13). **Benefit:** a chain can fail without touching Solana. **Cost:** XL. **Depends:** R-15, R-25, R-26 (for the adapter), R-34, R-35, X1–X4. **Risk:** D1, W1, D7 for `pulse_evm`. **Rollback:** disable the registry entry. **Accept:** 7-day parity with ft-1 on trades per venue; reorg injection from recorded heights leaves no orphan rows; chain-head-relative freshness alert; no user exposure. **Validate:** dark into scratch tables (P6), then `pulse_evm`.

#### R-34 EVM finality and reorg (ADR-026; FM-IN-13)
- **Problem:** none exists in main for either chain; depth 8 (0.8 s) is a latency choice with no measured basis; `removed:true` ignored by ft-1. **Why better:** confirmed-only ClickHouse on every chain (ADR-009 confirmed). **Benefit:** no provisional rows reach history. **Cost:** L. **Depends:** X2 (7-day parent-hash histogram), Q7/Q8. **Risk:** D1, D2. **Accept:** parent-hash break and `removed` logs handled in replay from recorded heights. **Validate:** recorded-height replay on ft-1.

#### R-35 Per-chain budgets, alerts and runbooks (FM-SO-09, FM-IN-10)
- **Problem:** alerts carry no chain label; a runaway EVM `getLogs` walk burns its own CUs; single provider with no failover. **Why better:** the real shared resource is the provider quota. **Cost:** M. **Depends:** R-16. **Accept:** every alert has `chain`; breaker trips per chain; second endpoint configured. **Validate:** fault proxy on the lab cluster.

#### R-36 Exposure ramp
- Gates before any user sees EVM data: R-34 done; parity numbers; WS room budgets per chain; frame envelope live for EVM classes; the freshness alert in the pager path (test it; PA-12 section 6). Ramp: internal flag, then whitelist (`platform_whitelist`), then all, one tier per week; rollback is the flag.

#### R-37 EVM execution adapter (branch on Q2; ADR-029)
- **Not started without Q2.** Needs: nonce manager, gas/replacement semantics, Permit2/approvals, Privy (or other) EVM signing (unverified, PA-11-07), `status` tri-state (I1), I1–I12 restated per chain, FM-BX-20 (state mismatch), an EVM funding-gate (gas in ETH). All of R-06/R-07 must already hold; the unique index `(bot_id, mint, side, slot)` gains `chain` (nullable backfill `solana`, build concurrently, count violations before enforcing).

#### R-38 Solana relayout and a second EVM chain (deferred; trigger: second EVM chain)
- Relayout `candles_1m`, `mint_daily`, `holder_state`, `trades_*` to `(chain, ...)` first-key via P5 (previous table + refill); the `*_relayout_next` precedent wrote 102.5 M + 35.9 M + 10.2 M + 3.9 M rows in 72 h and its disk effect was not separable (PA-05-10). Not before.

**Phase 3 exit criteria:** Robinhood read-only live to the agreed audience with SLOs from Q6; freshness and conservation alerts per chain; no cross-chain incident in 30 days; cost per chain within $135–149 ± 25%. **Experiments before exposure:** X1 (October rate), X2 (reorg histogram), X3 (provider limits), X4 (venue-filtered volume), E9 only if T-det. **Reversible:** everything up to R-36 (disable the chain); R-37 and R-38 are not trivially reversible and are gated on explicit answers.

## 11. Experiments, triggers and gates

### 11.1 Experiments (doc 14 E1–E10 plus five this plan needs)

None has run. Prod is never the test bed. Staging is a 25% tee sample, shares the control plane with prod and never connects to Helius; heavy or fault-injecting runs use ft-1 (which receives a tee) or the lab cluster. "Owner" is a role until named.

| ID | Question / what it settles | Where and how | Owner (role) | Must run before |
|---|---|---|---|---|
| E1 | Marginal CPU per frame above 872 frames/s; lane and process knees | ft-1/lab replay of a 60 min recording at 1x–4x with prod limits (7 CPU / 20 GiB), `ST_INGEST_WORKER_LANES=4` | indexer | R-18, R-19, R-20 sizing; any larger node |
| E2 | Share of multi-mint transactions that change lane per rule | read `st_indexer_ingest_tx_route_would_lane_total` 7 d + offline classification | indexer | R-19 |
| E3 | Per-mint rate distribution; is a hot token real | ClickHouse SELECT on `pulse.trades` 7 d (query under Reproducible commands) | CH/indexer | R-19; B2 decision. Run in Phase 0 (read-only) |
| E4 | Allocator and pre-dispatch gain | staging pod under tee, jemalloc build, A/B 6 h each | indexer | R-18 acceptance |
| E5 | Bytes per card and structure | heap profile on staging after hydrate | indexer | R-27 |
| E6 | Active set by horizon | ClickHouse distinct-mint per hour 7 d | CH/indexer | R-27. Run in Phase 0 |
| E7 | Park/un-park cost | offline serialise/deserialise of 600 k cards | indexer | R-27 |
| E8 | Publication fairness (slow consumer, hot mint) | replay with synthetic slow consumer | indexer/WS | B5 |
| E9 | Is the fold replay-deterministic | same recording twice from one checkpoint; per-card digests ≥ 99.99% | indexer | any C step |
| E10 | Boot decomposition at 600 k cards | staged restart with stage timestamps on staging/lab | indexer | any boot-reduction claim; mirror retirement |
| **X1** | October Robinhood rate, venue mix and per-event CPU | public RPC read-only sampling of 200 blocks plus venue explorers; ft-1 per-lane CPU | platform | R-33 sizing; doc 16 per-chain cost |
| **X2** | Reorg and parent-hash break histogram (7 d `newHeads`) | read-only subscription, no prod impact | platform | R-34 depth choice |
| **X3** | Provider limits: `getLogs` range, CU cost, WSS limits, `safe`/`finalized` tags | provider dashboard by the account owner | platform/owner | R-33; Q14 |
| **X4** | Venue-filtered log volume per day | one day of `eth_getLogs` with topic0 filter on a test key | platform | R-33 backfill cost |
| **X5** | ClickHouse CPU by lane and by background job | in-pod `SELECT ... sum(ProfileEvents['OSCPUVirtualTimeMicroseconds']) ... FROM system.query_log` 24 h, SELECT only; plus `asynchronous_metrics` hourly | CH | R-14 ordering; doc 16 assumption 1. **Run first** |

### 11.2 Triggers (when the next structural step becomes justified)

Doc 15 T-* plus the four this plan adds. Thresholds are initial proposals [Judgement]; each names the action and the ADR it opens.

| Trigger | Threshold | Moves to |
|---|---|---|
| **T-chcpu (new)** | ClickHouse pod CPU p99 > 3.2 of 4 cores for 3 days, or any 5-min max > 3.7 | Phase 1 R-14 stays first; then second node/replica (ADR-027/033). Today p99 3.10 and max 3.77: effectively fired at the 72 h window |
| **T-disk (new)** | local disk > 70% used (757 GB) or projected full < 14 d | R-01, tiering/TTL for the tenant, PVC expansion |
| **T-redis (new)** | used/maxmemory > 75% or projected full < 14 d | R-03 (mirror cut/move) |
| **T-credits (new)** | Helius projected cycle end > 100% of plan with > 5 d left | R-08 pacing/upgrade; second vendor for status reads |
| T-cpu | indexerd CPU p99 > 70% of limit for 3 days, or inbound frames p95 > 1,000/s, or E1 near 5.75 ms/frame with R2 on the plan | B2 leased pool + 16-vCPU node; then key-range split |
| T-mem | RSS p99 > 85% of limit after the allocator fix, or E5/E6 show ≥ 2.5 GB live recoverable | R-27 live parking |
| T-lag | ingest lag p99 > 10 s for 3 days with no restart in the window, or a second hot-token event isolated by E3 | B2, B5 |
| T-pub | Redis input > 70 MB/s sustained, or broadcast lag drops > 1 M/day | B5 publication stage before any broker |
| T-det | E9 passes (≥ 99.99% digests) **and** a product requirement for replay (backfill tenants, a second independent state consumer, RPO below the batch age) | C1–C4 spool + log + sink, not C5 |
| T-chain | ≥ 4 chains, or any chain > 50% of Solana's rate, or a cross-chain incident | I2 for that chain; re-run the broker bake-off if T-det also holds |
| T-product | Part C answers: EVM trading day one, same-latency promise, soft-finality display | EVM execution seam and ADR-026 finality earlier |
| T-quota | Event Hubs hub quota at chain #3 (only if C is chosen) | second namespace vs Premium |

**Which trigger fires which Phase 2 seam:** S1 and S5 are unconditional (needed for EVM and for E9); S2 is Phase 1 (freeze); S3/S4 are 2a/2b in Phase 1; S6 on T-mem (after E5–E7); S7 is config in Phase 1; B2 on T-cpu/T-lag; B5 on T-pub (after E8); read-plane isolation unconditional in Phase 2 (FM-IX-02); C1–C4 on T-det; I2 on T-chain.

### 11.3 Gates between phases (summary)

| Gate | Needs |
|---|---|
| 0 → 1 | Phase 0 exits 1–5 (disk, Redis, authority, pool, status-read), E3/E6/X5 run |
| 1 → 2 | Phase 1 exits (CH p99 ≤ 2.4, freeze < 10 s, conservation silent 14 d), E1/E4/E10 run |
| 2 → 3 | R-15 exists; S1 1:1; Q1 and Q2 answered; X1–X4 run; provider contract decided (Q14) |
| 3 exposure | R-34 done; parity numbers; per-chain alerts proven by a synthetic page |

## 12. Positioning against rev 2 and the ADR set

Rev 2 (`architect/data-platform/`, 2026-09-14) is essentially Option C plus `st-market`, multi-region edges and replicas. This audit confirms its principles (correctness first, money in Postgres, isolation by chain, operational economy) and its identity/finality design, defers its log, and corrects its measurements (doc 16 section 13: nine baseline values, the "nearly flat cost to 25 chains" claim retired, broker cost lines retired from near-term planning).

| ADR | Decision (one line) | Rev-2 relation |
|---|---|---|
| [ADR-018](adr/ADR-018-processing-model-staged-convergence.md) | Processing model: D now, B destination, trigger table | supersedes sequencing of ADR-003/-004/-011; confirms ADR-011 direction |
| [ADR-019](adr/ADR-019-no-broker-until-trigger.md) | No broker until T-det/T-chain/T-pub; shadow first | defers ADR-004 (not reversed) |
| [ADR-020](adr/ADR-020-chain-seam-isolation-i1.md) | Chain seam: process per chain, I1 default, family DB, deferral rule | confirms ADR-006/-015; adds deferral and isolation dial |
| [ADR-021](adr/ADR-021-money-security-authority-postgres.md) | Money/security authority in Postgres; fail closed; after pool budgets | confirms and sequences ADR-002 |
| [ADR-022](adr/ADR-022-redis-split-bus-mirror.md) | Redis split: bus vs mirror; policy order | confirms ADR-002; amends its interim |
| [ADR-023](adr/ADR-023-overload-policy-spill-shed-order.md) | Overload policy per stage: spill, shed order, never money-path | new (PA-14-07) |
| [ADR-024](adr/ADR-024-multi-mint-ordering-rule.md) | Primary-mint first, decomposition after `DecodeContext` | new (PA-14-05); refutes ingestion-architecture Q3 |
| [ADR-025](adr/ADR-025-card-tiering-parking.md) | Card tiering/parking gated on E5/E6/E7 | amends ADR-011 decision 6 |
| [ADR-026](adr/ADR-026-evm-finality-reorg-stance.md) | EVM finality: T0/T1/T2 views, confirmed-only CH, `removed:true` | confirms ADR-009; pending Q7/Q8 |
| [ADR-027](adr/ADR-027-clickhouse-placement-backup.md) | Backup first; second server; replica on trigger; chain-first keys | confirms ADR-005/-010 ordering; defers replica |
| [ADR-028](adr/ADR-028-read-plane-isolation.md) | Terminal HTTP out of the ingest process | uses ADR-008 as the path |
| [ADR-029](adr/ADR-029-evm-execution-adapter-seam.md) | Execution adapter seam, tri-state status, I1–I12 per chain | extends ADR-006; pending Q2 |
| [ADR-030](adr/ADR-030-observability-contract-chain-label.md) | Observability contract (doc 13 Part 7 verbatim) and chain label | new; relates ADR rev-2 observability.md |
| [ADR-031](adr/ADR-031-raw-spool-and-log-gated.md) | Raw spool and log: only after E9; tap never blocks | defers ADR-003/-013 |
| [ADR-032](adr/ADR-032-ws-envelope-frame-classes.md) | `(chain, stream, epoch, seq)` on every class; coalescing rules | new; retires ADR-017 hot-lane need for display |
| [ADR-033](adr/ADR-033-clickhouse-workload-budget.md) | ClickHouse workload lanes and CPU budget before indexer fixes | new (PA-16-02) |
| [ADR-034](adr/ADR-034-postgres-pool-budget-single-writer.md) | Per-service pool budgets, single writer per table | new; precedes ADR-021 |
| [ADR-035](adr/ADR-035-security-isolation-redis-auth-secrets.md) | Redis auth, NetworkPolicies, Secret split | new for this package; relates security audit |
| [ADR-036](adr/ADR-036-provider-credit-budget.md) | Per-lane credit budget, reserved status-oracle budget, per-chain provider budget | new; amends scaling-triggers T-set |

**Rev-2 items this package retires or changes status for.** Retired as near-term: Event Hubs/Redpanda choice and the 25-chain cost sketch (deferred, ADR-019); `st-state` out of process (direction confirmed, target unproven, ADR-018); "canonical log required before a multi-chain UI" (relabelled trigger-gated, PA-15-13); raw spool as a prerequisite (ADR-031); hot lane ADR-017 for display (premise confirmed that hops are milliseconds, so not needed unless the fold leaves the process). Kept: ADR-001 source-of-truth ordering (with a shorter chain), ADR-005 backups-first, ADR-006, ADR-009 (confirmed-only), ADR-014 (adopted early as S1), ADR-015 single trunk (A8 depends on it), ADR-012 trigger form (T1 no longer fires; T17 recorded for the old lane only). Not re-examined: ADR-007 multi-region, ADR-016 control-plane distribution (no measurement here supports or refutes).

## 13. Branching on Part C (doc 11): what the roadmap does for each answer

Fifteen product questions are unanswered. The roadmap takes the **safe default** until answered; the table shows the branch.

| Q | Question | If answer A | If answer B | Default until answered | Roadmap effect |
|---|---|---|---|---|---|
| 1 | Scope: Robinhood Chain only? | Chain only | Also stock tokens / brokerage | Chain only | B adds asset model (non-ERC-20), KYC/jurisdiction (Q10); Phase 3 re-scoped |
| 2 | Read vs write on day one | read-only | trading (custodial/bot/user-signed) | read-only | B adds R-37 (execution adapter, Privy EVM unverified), FM-BX-20, EVM funding gate; Phase 0 R-06/R-07 are hard prerequisites |
| 3 | Venues | Pons only | + Uniswap v3/v4, other launchpads | Pons only (the decoded venue) | B adds one `VenueDecoder` per venue; X4 per venue; bytes32 `PoolId` (v4) |
| 4 | Assets / quote | ETH + USDG | WETH, other stables, non-ERC-20 | ETH + USDG | B adds quote-book entries and a USD pricing source (on-chain window or oracle) |
| 5 | Parity target at launch | pulse, candles, holders | + cohorts, bots, signals, copy-trade, wallet tracking, alerts | pulse, candles, holders | each added feature adds state (R-27 memory, cohort aggregator) and its own acceptance run |
| 6 | Latency promise | 1–3 s acceptable (ft-1: block→CH p50 2.4 s) | same as Solana (single-digit ms hops) | 1–3 s | B needs T0 soft feed and likely in-process ChainEvent only (no broker hop); sequencer-feed spike |
| 7 | Reorg stance | depth-N only | show soft-finality with correction frames | depth-N (T1) | B adds `corrected`/undo frames to ADR-032 and counters tier |
| 8 | Counters tier | confirmed-only | provisional + `corrected` | confirmed-only | B changes ADR-026 UNDO handling |
| 9 | History | from go-live | from chain genesis (2026-07-01) | from go-live | B needs X4 backfill cost and replay needs (T-det relevance) |
| 10 | Accounts | one EVM address per user across EVM chains, Solana-only users may add | KYC gating for Robinhood-branded assets | one address across EVM chains | B adds a gating layer before exposure |
| 11 | Fees | platform fee on EVM trades | none | none (read-only) | A maps to the Solana fee ledger; only with Q2 = trading |
| 12 | Chain #3/#4 family | EVM (Base, BSC, Ethereum) | non-EVM, non-SVM | EVM | B invalidates the adapter test (doc 11 B2); a third trait family; I2 sooner |
| 13 | "Environment" | production chain | testnet 46630 as staging for bots | production chain | B adds a testnet registry entry and bot paper-mode on testnet |
| 14 | Providers and budget | Alchemy only | add vendors, or self-host a Nitro node | one vendor + one backup endpoint | B (self-host) changes cost (node, disk) and removes provider-CU risk |
| 15 | Ownership of the lane | platform team | ft-1 author | platform team | B means a handover period before R-32 |

**Which answers change sequencing, not only scope:** Q2 (decides whether Phase 3 includes R-37 and whether EVM bots exist, which multiplies pool load and the I1–I12 restatement); Q6 (decides whether a broker-hop is ever acceptable on the EVM lane); Q12 (a non-EVM, non-SVM family re-opens the adapter boundary); Q14 (provider cost is an unknown input to doc 16).

## 14. What would change this recommendation

- **E9 passes early and the product wants replay tenants, backfill or a second state consumer (T-det):** C1–C4 (spool, log, sink) start in shadow; S1 and S5 are exactly what makes that cheap. The log still does not need C5 (state out of process).
- **E1 shows marginal cost near 5.75 ms/frame, or traffic returns toward the 10-26 level and R2 appears on the plan:** B2 (leased pool) and the 16-vCPU node become Phase 2 priorities (T-cpu).
- **X5 shows ClickHouse CPU is dominated by the `wallet_tracker` walker:** R-15 alone may restore the headroom and R-14's lane work shrinks; if instead reads dominate, R-14 stays and the replica trigger arrives earlier.
- **A hot-token event isolated by E3, or lag p99 above 10 s without a restart:** B2/B5 earlier.
- **A second EVM chain, or any chain above 50% of Solana's rate:** I2 for that chain and the Solana relayout (R-38).
- **Part C Q2 = trading on day one:** Phase 3 gains R-37 and the persist/intent work in R-07 becomes a hard gate for EVM, not a hygiene item.
- **A different weighting of doc 15's 15 criteria does not change it** (B stays best end state, D best staged path, C last under base weighting); a 7% to 20% change in Robinhood volume does not change it either (still a process-isolation question).
- **A measured failure of the Postgres pool after R-05** (idle 0 despite budgets) would move money authority to a dedicated small Postgres or Supabase project; it would not move it back to Redis.
- **Helius plan fee/overage turning out cheap relative to engineering time:** R-08 becomes "upgrade" instead of "pace".

## 15. Unresolved risks (explicit, as the brief's final instruction demands)

1. **Everything capacity-shaped above 872 frames/s is Modelled.** E1 has not run. Ceilings, recovery times and the ring/spill sizing may be wrong by the factor between 4.00 and 5.75 ms/frame.
2. **The ClickHouse CPU split is an assumption** (35% write, 65% read, half of reads scale). X5 can move the first-bottleneck call (doc 16 assumption 1).
3. **Replay completeness.** Prod resumes `from_slot` only on an anchored boot (PA-02-01); vendor window 24 h vs 48 h is inconsistent (PA-02-06); ">20 min old replays are finalized-only". A long outage may skip a band that only ClickHouse healers refill, never the registry (PA-14-07). No plan item closes this without a log, which is gated.
4. **18.7 M PumpSwap fills (45% of PumpSwap parses) have no recorded reason** (PA-13-03): "filters, not losses" is moderate confidence. The `holder_state` +8.9% discrepancy (PA-13-04) is open.
5. **Duplicates in storage.** 13 settled days hold duplicate keys; there is no signature dedupe in the registry or live lane (PA-02-04, PA-03-14). Owner-run repair is not applied.
6. **The Postgres authority plan creates new dependence on a pool that has just failed.** Fail-closed turns a Postgres outage into refused swaps; the ws-server revocation read path is a design to be confirmed; restart cause of the 10-29 14:54Z Postgres restart is unknown (PA-07-05) and Supabase manages the instance.
7. **Leader-fence redesign** when the mirror leaves the lock's Redis (W5) is designed on paper only (doc 06 6.6).
8. **Staging is not an isolation boundary** (PA-12-05); fault injection needs the lab cluster, whose parity with prod is not established.
9. **Money-path frequency is Unknown:** status-read `NotFound` causes, live persist failures over 7 days (Loki timed out), manual-trade persist failures (no alert). We may be fixing a rare event or a frequent one.
10. **Security items are owner-run and unknown:** Supabase Data API/anon exposure, PITR, secret rotation state, Cloudflare rules (not in repo). FM-SO-14 is Hypothetical.
11. **Browser leg is unmeasured** (4.8% sampled; p95 2.88 s unexplained) and the 36% WS reap rate has no cause (PA-08-04).
12. **Robinhood facts are stale (45 days):** rate 15 trades/s, venue mix, block time (undocumented), reorg depth, provider limits, Privy EVM support. EVM CPU per event equal to Solana's is a Judgement.
13. **Price and plan inputs are assumptions:** Azure list prices ±25%; Helius plan fee and overage Unknown; the $3.8k run-rate is unreproduced; node SKUs of four pools unknown.
14. **Schedule risk:** Phase 0 holds about 13 changes with one owner-role list; the calendar is a plan, the exit criteria are the contract. A single person on several of them is the real constraint (unresolved question 6).
15. **Rev-2 items not re-examined** (multi-region, control-plane distribution) may still matter to the business case even though no measurement here supports them.
16. **Recovery paths are coupled** (PA-12-04): a Helius credit event during a ClickHouse recovery removes both the healer and the buy-status oracle; R-08 and the second status-read vendor reduce but do not remove this.
17. **Weighted scores and trigger thresholds are Judgement** and published so a reviewer can change them.

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-17-01 | P0 | Open [Projected] | Three dated cliffs drive week one: Redis 10-31 12:20Z to 11-01 14:15Z, ClickHouse disk 11-01 17:50Z, Helius 11-06 17:20Z; each is mitigable with a size-S action | PA-16-01; sections 3, 10 R-01/-03/-08 |
| PA-17-02 | P1 | Open [Modelled] | ClickHouse CPU (p99 3.10 of 4 cores, max 3.77) is the first traffic-driven limit; Phase 1 puts CH headroom (R-14, R-15) before indexer fixes 2a–2e; ranking D→B unchanged; T-chcpu added and effectively fired | PA-16-02; PA-15-10; Reconciliation |
| PA-17-03 | P1 | Open [Inferred] | Stage 0 has a dependency order: Redis headroom → `swap:idem` fail-closed → pool budget → Postgres authority; reversing it converts a Redis cliff into blocked swaps or a pool collapse into a money-guard failure | PA-15-08; R-03, R-05, R-06 |
| PA-17-04 | P1 | Open | Redis authentication cannot be flipped in one step: 125 of 125 clients are unnamed `default` users and no client has a response timeout; a staged ACL rollout with network policies is required | PA-06-13/-14; R-04 |
| PA-17-05 | P1 | Open | Moving `auth:revoked` to Postgres leaves ws-server without a durable read path (no Postgres client, `account_state.rs:78-80`); a small dedicated read pool inside the pool budget is the proposed design | PA-06-04; ADR-021 |
| PA-17-06 | P1 | Open | The leader fence loses same-instance Lua atomicity when the mirror leaves the lock's Redis; the Postgres epoch must be the arbiter and the design is untested | doc 06 6.6; ADR-022 |
| PA-17-07 | P2 | Open | Doc 15's cost percentages used a $3.8k denominator; restated against the reproducible $2.9k they are 24% larger; Robinhood at I1 is $135–149/month, not $130 plus share and not $20 | Reconciliation; PA-05-17; doc 16 sec 10 |
| PA-17-08 | P2 | Open | R2 (3x peak hour) needs 9.71 ClickHouse p99 cores (about three nodes), so an indexer node alone cannot reach it; doc 15 priced only the indexer node | PA-16-02; doc 16 sec 4.2 |
| PA-17-09 | P1 | Open | The Robinhood dark lane is gated on R-15 (second ClickHouse server), R-25 identity and Part C Q1/Q2; the ft-1 branch is 11,004 commits behind and has no reorg handling | PA-11-05/-06/-08; R-32, R-33 |
| PA-17-10 | P2 | Open | The roadmap must branch on 15 unanswered product questions; five of them (Q1+Q2, Q3+Q5, Q6+Q7+Q8, Q14, Q15) decide scope and sequencing | doc 11 Part C; section 13 |
| PA-17-11 | P2 | Open | Cross-chain blast radius after the plan is 20 of 32 widened rows at I1, all shared-store Stage 0/1 items; 7 at I2 (+$390/chain, trigger-gated) | PA-15-02; section 7 |
| PA-17-12 | P2 | Open | Fault-injection validation must use the lab cluster or ft-1: staging shares the control plane, network, Prometheus and the prod tee | PA-12-05; Scope |
| PA-17-13 | P2 | Open | Five new triggers/gates were needed beyond doc 15's T-set (T-chcpu, T-disk, T-redis, T-credits plus the X-experiments) because the dated cliffs are not traffic-driven | PA-16-01/-02; section 11 |
| PA-17-14 | P3 | Open | Cross-document severity differences are resolved by one rule (the higher of PA and FM where doc 12 weighed likelihood, blast and detectability); EVIDENCE I-05 closed | Reconciliation |
| PA-17-15 | P3 | Open | 17 unresolved risks are listed explicitly; none is closed by this document | section 15 |

## Measurements not available (and the safe way to collect each)

| Needed | Why not available | Safe way |
|---|---|---|
| ClickHouse CPU by lane/job | not pulled | X5 (in-pod SELECT on `query_log` ProfileEvents, 24 h) |
| End date of the `wallet_tracker` backfill | not visible from ClickHouse | walker `watermarks` + owner |
| Marginal CPU/frame, drain rate above 872 frames/s | prod never ran above | E1 on ft-1/lab |
| Bytes per card; active set | process-wide counters only | E5, E6 |
| WAL bytes per hour at overload | unknown | measure in E1 on the ring prototype |
| Browser latency split | clock error, network, scheduling inseparable | split `rt_client_latency_seconds` by delivery class, network type; long-task share |
| Redis bytes per channel | no counter | `CLIENT LIST` `tot-net-in/out` sampled 3 x 60 s; later `rt_publish_bytes_total{hop}` |
| Postgres per-role activity | observation role is blind | read access as the application role in a read-only transaction, or Supabase logs |
| Live persist/NotFound frequency | Loki timed out; no cause counter | chunked hourly Loki queries; add the counter (R-07) |
| Compression ratio of pulse frames | not measured | A/B behind a capability flag (R-23) |
| October Robinhood rate, reorg depth, provider limits | stale/Unknown | X1–X4 |
| Azure cost by node pool, list prices; Helius plan/overage | API returns resource groups; not exposed | `az consumption usage` by tag; price sheet; invoice |
| ClickHouse restore time | no backup exists | R-02 restore drill on the lab cluster |
| PITR and Supabase exposure | owner-only | owner-run checks (security audit 15 section 7) |

## Unresolved questions

1. The five questions in the executive summary (Part C Q1+Q2, Q3+Q5, Q6+Q7+Q8, Q14, Q15 plus walker owner).
2. Does a product requirement for replay tenants, backfill tenants or a second independent state consumer exist (T-det)? Without one, option C has no customer.
3. Does the ops team accept I1 (process per chain, shared stores) as the default, given the 20 remaining rows, and who owns the on-call surface per chain (FM-SO-09)?
4. Is a 24 GiB indexer limit acceptable on `dataarm8` (limit sum already 112% of allocatable), or does the mirror move off first?
5. What dominates the 227 s boot (E10)? Until known, no stage claims a boot reduction.
6. Who are the owners (names) for: ClickHouse, Redis/Postgres authority, indexer, WS/FE, botd/execution, security? Phase 0 has about 13 changes and the calendar assumes more than one person.
7. What will the shape of the next chain be (Solana-like or class-B EVM)? Cost per chain differs 4x (doc 16).
8. Is the Postgres restart of 10-29 14:54Z understood by Supabase (PA-07-05), and is PITR on?
9. For `swap:idem` fail-closed: is blocking manual swaps during a Postgres outage acceptable product behaviour, or should manual swaps degrade to an in-process limiter with a stricter confirm step (ADR-002 item 4)?

## Reproducible commands/queries (read-only)

Nothing below was run for this document. Window and expected shape are stated; values come from the cited documents.

```
# 1. Cliff clock (recompute from doc 16; no network)
python3 architect/platform-audit-2026-10/evidence/16-capacity/model.py
# expect CH disk full 2.97 d at 163 GB/day from 484.7 GB free; Redis 1.74-2.82 d; Helius 7.95 d

# 2. Cost denominator (pure arithmetic)
python3 -c "x=2628.2; print(round(x/28*30), round(x/28*31))"   # 2816 2910

# 3. X5: ClickHouse CPU by user/lane (in-pod client, SELECT only; 24 h)
SELECT user, normalizeQuery(substring(query,1,80)) AS shape, sum(ProfileEvents['OSCPUVirtualTimeMicroseconds'])/1e6 AS cpu_s, count() AS n
FROM system.query_log WHERE event_time > now() - INTERVAL 24 HOUR AND type='QueryFinish' GROUP BY user, shape ORDER BY cpu_s DESC LIMIT 50
# expect: a few background shapes (candle_backfill, cohort_rederive, ath_candle_floor, api_kol_day_chunk) and tape_page dominating

# 4. E3 and E6 (ClickHouse SELECT only)
SELECT mint, max(c) AS max_per_min FROM (SELECT mint, toStartOfMinute(block_time) m, count() c FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY mint, m) GROUP BY mint ORDER BY max_per_min DESC LIMIT 100
SELECT toStartOfHour(block_time) h, uniqExact(mint) FROM pulse.trades WHERE block_time >= now() - INTERVAL 7 DAY GROUP BY h ORDER BY h
# decision: max_per_min well below 30,000 for every mint => no hot-token mechanism beyond static partitioning

# 5. Redis memory and client naming (read-only redis-cli through the audit's exec path)
INFO memory ; CLIENT LIST   # expect used/maxmemory ~0.85 on 10-29; 125 clients with name= empty

# 6. botd probe skew (read-only)
git -C /home/anand/TrenchersAI/st-wt-audit-main show 5a5c9f8a6:crates/st-botd/src/http.rs | grep -c startupz   # expect 0
kubectl --context franktrench-production-admin -n trenchers get deploy st-botd -o jsonpath='{.spec.template.spec.containers[0].startupProbe}'

# 7. Pool pressure (Prometheus via MCP; window 7 d)
min_over_time(<pool idle gauge>[1m])  # expect 0 at 15:32Z and 17:51Z on 10-29

# 8. Helius (MCP helius_usage): daysToExhaustion ~7.95 at 18:35Z 10-29; used 130.05 M of 200 M
```

Files written for this document: `17-target-architecture-roadmap.md` and `adr/ADR-018..036` in this folder.
