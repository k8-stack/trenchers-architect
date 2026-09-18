# ClickHouse Target Architecture and Remediation Program (2026-09-18)

**Source of truth for the ClickHouse data path going forward. Supersedes the recommendation sections of [clickhouse-production-architecture-2026-09-16.md](clickhouse-production-architecture-2026-09-16.md) (the audit; its measurements stand) and the layout choice in `migrations/clickhouse/0048` as first drafted (which this document corrects). Where any earlier document disagrees with production, production wins; where two measurements disagreed, the discrepancy is stated and resolved below.**

| | |
|---|---|
| **Evidence window** | 2026-09-10 → 2026-09-18 06:00 UTC: `ops.*` rollup (197 h), `system.query_log`/`part_log`/`parts` live, Prometheus recording rules, `az` control plane, the deployed code at `main@c7c2fcd00`, the two parked branches (TRE-4217, TRE-4218) and the 0048 draft |
| **Production footprint of this document** | none; nothing changed to write it |
| **Verdict** | **READY WITH CONDITIONS** (§22). The layout migration is right but must be preceded by backups, query bounding and ingestion fixes, in that order, because the measurements show the re-sort on its own does not deliver what the 0048 draft claimed |

Labels: **FACT** (read from a system table, metric, manifest or source) · **MEASURED** (a number over a stated window) · **MODEL** (arithmetic on measured inputs, assumptions stated) · **DECISION**.

---

## 1. Executive summary

**Root cause, in one sentence.** `pulse.trades` is physically laid out for the one query that runs three times a day (`WHERE slot > ?`, the restart catch-up) and against the 114,000 a day that pay for everything (`WHERE mint = ?`), and every layer above it — rollups, bounds, cache, ingestion — was built to survive that layout rather than replace it.

What the evidence adds beyond the 09-16 audit, and what it changes:

1. **Mint-ordering is necessary but not sufficient.** `pulse.transfers` is already `ORDER BY (mint, …)` and has 1,180 parts; an unbounded `WHERE mint = ?` on it selects **793 of 1,180 parts, one granule each** (FACT, `EXPLAIN indexes=1`). A mint-first primary key stops reading 8,192 rows per *matching* granule but still reads one granule from every part whose key range spans the mint — which on a chain-time table is every part. Re-sorting `trades` as the 0048 draft proposed would cut rows read per unbounded query from ~15 M to ~5 M (MODEL, §6.3) and *raise* parts touched from ~210 to ~1,600, i.e. Blob GETs would go up, not down. **The layout fix only pays when queries are bounded to the mint's partitions and cold parts are compacted to one per partition.** Those are therefore the load-bearing changes; the re-sort is the multiplier.
2. **Timeouts are a latency problem, not a bandwidth problem.** Each Blob GET costs **25.3 ms of connection setup + 4.7 ms of read** (FACT, 43.6 M GETs since restart). The background lane is single-threaded by design; a query that touches 200 cold parts serialises ~6 s of Blob round-trips before it reads a byte of data. That is the 60 s deadline mechanism, and it is why bounding (parts touched → single digits) matters more than any cache size.
3. **The cache cannot converge by construction.** Cache evictions are **0 MiB/s while 50 MiB/s is read from Blob** (FACT, 6 h rate at 06:00 UTC): the background lane runs in passive mode (`read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`), so its misses are never inserted. Blob reads are structural under this setting; a bigger cache changes nothing until the reads are bounded, after which the cold working set becomes small enough to cache in normal mode.
4. **There are no backups.** The `clickhouse-backup` sidecar in the manifest is not in the running pod, the `ch-backups` container does not exist in `trenchchcold`, and the account has **no soft delete and no versioning** (FACT, `az`). A wrong `DROP`/`ALTER … DELETE`, a lifecycle rule, or a PVC loss is unrecoverable today. This gates every destructive step of the program.
5. **The write side is a separate defect with a cheap fix.** 931 k parts/day from a 1 s flush timer across 19 inserters; `mint_price_summary` (86 MiB) rewritten 255×/day, `wallet_links` 581×, `coverage` 391×. A 5 s timer for the firehose tables and 30 s for the status tables brings parts to ~120 k/day and merge bytes down ~5× (MODEL §11) with no consumer noticing (the tightest consumer is the 90 s candle-ring fence).
6. **The rollup that should answer the #1 query is closed by construction** (`fee_model_current=0`: MV cutover 08-07 < fee floor 08-14, 15 pre-epoch ledger days) and its zero-row answers are treated as "unknown", which is the other half of the unbounded-scan volume.

The program (§17) is seven phases in dependency order — backups and safety first, then the three app-level changes that remove ~85% of the bytes (cancel-on-close, fee-free rollup counters, authoritative zero + bounding), then ingestion, then the layout migration under a real backup, then cache mode and boundary tuning, then scale triggers. Every phase has a measurable gate on the `ops.*` rollup that already runs in prod.

---

## 2. The system as it actually runs

```mermaid
flowchart TB
  subgraph write [Write path]
    LS[Helius LaserStream] --> IDX[st-indexerd registry]
    IDX -->|"19 Inserters, flush every 1 s\n(216 rows/flush trades; 1-28 rows for 14 status tables)"| T[(pulse.trades\nReplacingMergeTree(block_time)\nPARTITION BY day · ORDER BY slot,signature,event_index\nidx_mint bloom G4 · idx_trader bloom G4\nTTL 60 d TO VOLUME cold)]
    T -->|MV| C1[(candles_1s)] -->|MV| C1M[(candles_1m)]
    C1 -->|MV| MPS[(mint_price_summary)]
    T -->|"MV, block_time >= 2026-08-07"| MD[(mint_daily)]
    T -->|MV| PNL[(trader_pnl_daily)]
    T -->|"merges: 527 k/day, 556 GiB/day"| T
    T -->|"TTL move, 3 parts/day"| BLOB[(Azure Blob trenchchcold/ch-cold\nHot LRS · 160 GiB · 2,511 parts\nno soft delete · no versioning · no backups)]
  end
  subgraph read [Read path]
    REC[reconcilers: coverage probe, rebuild_counters,\ncohort bundle scan, ATH seed, pro-trader] -->|"background lane: priority 10, max_threads 1,\nPASSIVE cache, 60 s deadline"| Q{{query}}
    TERM[terminal: tape, candles, holders, traders] -->|"interactive lane: priority 1, 4 threads"| Q
    API[st-api point lookups] -->|unlaned| Q
    Q -->|"rollup first (History tier open,\nCounters tier CLOSED)"| MD
    Q -->|"fallback on None/zero: raw scan\n114 k/day single-mint, 91 TiB/day"| T
    T -->|"hot parts: 251, 99 GiB\nP20 SSD 63% busy"| SSD[(local P20 512 GiB)]
    T -->|"cold parts: 1,365, 138 GiB\n~161-217 parts touched per query"| CACHE[(SLRU cache 45 GiB\non the SAME SSD\nevictions: 0)]
    CACHE -->|"miss (passive lane never inserts)\n50 MiB/s, 24 GET/s, 25 ms init + 4.7 ms read each"| BLOB
  end
  subgraph fail [Failure loop]
    Q -->|"60 s deadline: 2,200-3,300/day\n(read 11-17 TiB, 2-4 TiB Blob)"| TO[Code 159]
    TO -->|"client already gave up at 5-15 s;\nserver ran on; caller retries next sweep\n(exponential backoff up to 2 h)"| REC
  end
```

Facts the diagram encodes that the previous documents did not: the cache is *static* (0 evictions) because only the interactive lane populates it; the failure loop is bounded by the callers' backoff (so it does not amplify, but it also never converges); and `mint_daily`'s counters tier is closed while its history tier answers 44 k probes/day at 17 ms.

---

## 3. Production evidence (baseline the program is judged against)

All MEASURED unless marked.

### 3.1 Reads on `pulse.trades`, 24 h to 2026-09-18 06:00 UTC, by query family

| family (regex on query text) | calls | shapes | bytes read | avg rows/call | avg parts/call | Blob | failed | p95 |
|---|---|---|---|---|---|---|---|---|
| **single-mint** `WHERE mint = ?` | **113,986** | 53 | **90.9 TiB** | 13.8 M | 161 | **4.21 TiB** | 2,873 | 5.0 s |
| multi-mint `WHERE mint IN (…)` | 2,634 | 66 | 3.0 TiB | 13.5 M | 35 | 0.87 GiB | 17 | 10.5 s |
| time-only (`block_time >=` / partition list, no mint) | 378 | 117 | 535 GiB | 19.1 M | 25 | 28 GiB | 5 | 17.5 s |
| other | 1,201 | 110 | 452 GiB | 16.4 M | 18 | 1 GiB | 6 | 1.1 s |
| trader-keyed (`PREWHERE trader IN`) | 148 | 1 | 143 GiB | 9.1 M | 10 | 0 | 0 | 8.4 s |
| catch-up `WHERE slot > ?` | 3 | 3 | 669 MiB | 2.0 M | 541 | 598 MiB | 1 | 7.6 s |

Single-mint is 95.6% of bytes and 96% of failures. The table's sort key serves the 3-call family.

### 3.2 Daily totals (`ops.v_ch_trades_scans_daily`)

| day | unbounded calls | failed | read | Blob | wall-hours | bounded calls | read | Blob |
|---|---|---|---|---|---|---|---|---|
| 09-14 | 73,983 | 2,515 | 75.1 TiB | 4.26 TiB | 53.8 | 35,460 | 5.3 TiB | 19 GiB |
| 09-15 | 74,600 | 3,225 | 77.3 TiB | 4.27 TiB | 63.0 | 35,641 | 8.1 TiB | 32 GiB |
| 09-16 | 68,650 | 2,445 | 71.3 TiB | 3.83 TiB | 52.7 | 29,487 | 6.8 TiB | 16 GiB |
| 09-17 | 66,098* | 2,224* | 69.7 TiB* | 3.41 TiB* | 48.2* | 26,503* | 4.4 TiB* | 30 GiB* |

\* to 20:00 UTC. Bounded reads cost 100× less wall time per call than unbounded ones (2–4 h vs ~50 h/day at a third the call count). The overnight dip on 09-18 (33 MiB/s Blob, 508 timeouts/6 h) is the daily cycle, not a change: nothing on the read path has been altered.

### 3.3 The top shapes (24 h, `SelectedParts`/`SelectedMarks` from `query_log`)

| shape | source | calls | avg rows | avg parts | avg marks | avg GETs | avg ms | what it needs |
|---|---|---|---|---|---|---|---|---|
| `min(slot),max(slot),count()` coverage probe (5 s deadline) | trade_backfill | 30,696 | 15.9 M | 209 | 2,025 | 0† | 718 | one rollup row |
| `count/countIf/sum … LIMIT 1 BY sig` rebuild_counters | trade_backfill | 30,421 | 14.9 M | 209 | 1,895 | 9 | 989 | one rollup row |
| `groupUniqArray(trader) … GROUP BY slot HAVING uniqExact ≥ 4` bundle scan | cohort_backfill | 12,583 | 22.6 M | 217 | 2,862 | 26 | 4,479 | the mint's buys in its first slots |
| `max(price_expr)` ATH seed | trade_backfill | 2,842 | 17.4 M | 214 | 2,208 | 94 | 2,145 | one `mint_price_summary` row |
| `min(slot)` cohort birth probe | cohort_backfill | 2,280 | 14.5 M | 207 | 1,844 | 0 | 1,452 | one `creates`/rollup row |
| per-trader sums for a mint, unbounded | terminal | 1,968 | 17.6 M | 214 | 2,244 | 1 | 533 | the mint's rows |
| per-trader sums for a mint, 7 d | terminal | 1,970 | 4.6 M | 31 | 599 | 0 | 304 | the mint's rows, 7 d |
| card refresh `mint IN (…)` 24 h | terminal | 904 | 24.6 M | 71 | 3,112 | 0 | 4,425 | those mints' rows, 24 h |
| tape, 72 h, `LIMIT 1 BY` | terminal | 680 | 5.0 M | 17 | 647 | 0 | 297 | ≤ a few thousand rows |
| launch-window buys `slot BETWEEN` (bounded) | cohort_backfill | 1,817 | **9.7 k** | **1** | **1** | 0 | **48** | exactly what it reads |
| exists-check `mint = ? AND block_time BETWEEN` (bounded) | terminal | 8,982 | 275 k | 3 | 35 | 0 | 14 | one row |

† the coverage probe's GETs are ~0 because its 5 s deadline kills it before the cold parts are reached; its 1,003 timeouts/day are where its Blob bytes hide.

The last two rows are the control group: **a bounded single-mint query on today's layout touches 1–3 parts and answers in 14–48 ms.** Everything above them is the same table, the same bloom filter, and no bound.

### 3.4 Storage and parts (FACT, `system.parts` 2026-09-18)

| | trades | transfers |
|---|---|---|
| rows / on disk / raw | 1.50 B / 238 GiB / 413 GiB (1.74×) | 299 M / 30 GiB / 72 GiB |
| partitions (daily) | 484 (451 on Blob) | 852 |
| active parts | 1,632: **601 with ≥ 1 granule, 1,031 smaller than a granule** (440 k rows in all) | 1,172 (1,146 cold) |
| cold parts with ≥ 1 granule | 374 | — |
| worst partition | 20260731: 293 parts, 3.35 KiB … 683 MiB | — |
| column weight | `signature` 121.6 GiB (51%, compresses 1.02× under LZ4), `trader` 45.9 GiB, `mint` 10.2 GiB (63 GiB raw) | |
| data by month | ≤ 2026-05: < 40 k rows/month; 06: 76 M; 07: 496 M; 08: 645 M; 09 (16 d): 284 M → **18–21 M rows/day, ~2.8 GiB/day on disk** | |

### 3.5 Mint lifecycle (FACT, `mint_daily`, 3.29 M mints)

| | p50 | p90 | p99 | p99.9 | max |
|---|---|---|---|---|---|
| distinct days with trades | 1 | 2 | 11 | 45 | 312 |
| span first→last day | 1 | — | 60 | — | — |
| trades per mint | 16 | 419 | 7,052 | — | — |

**95.4% of mints trade on ≤ 3 days; 98.3% on ≤ 7.** A bound derived from the mint's own lifetime confines almost every query to a handful of daily partitions.

### 3.6 Blob, cache, disk, writes

| signal | value |
|---|---|
| Blob GET cost | 25.3 ms connection init + 4.7 ms read, 1.27 MiB per GET (43.6 M GETs / 23 d) |
| Blob traffic | 3.3 M GETs, 4.4 TiB/day at baseline; 33 MiB/s overnight, 53 MiB/s daytime |
| cache | 45 GiB, full, **0 MiB/s evicted** vs 50 MiB/s read from source → passive lane never inserts; byte hit ratio 0.72–0.82 is the interactive lane's share |
| data disk (P20: 2,300 IOPS, 150 MB/s) | 1,961 read IOPS avg, 145 MiB/s, 63–66% busy; the cache is read back from this same disk at 139–148 MiB/s |
| writes | 931 k new parts/day (12/s now); merges 527 k/day, 556 GiB/day for 13.5 GiB new (41× by bytes, 106× by rows); per table: `mint_price_summary` 255×, `wallet_links` 581×, `coverage` 391×, `trades_unpriced` 197×, `candles_1m` 80×, `candles_1s` 49×, `shed_ranges` 149× |
| node | E4ps_v6 (4 vCPU / 32 GB); CH RSS 4.4–5.3 GiB, page cache ~24 GiB, CPU 1.4 cores avg |
| capacity | 301 GiB free, −4.3 GiB/day → ~70 days |
| protection | **no backups, no `ch-backups` container, no soft delete, no versioning, single Premium_LRS PVC (`clickhouse-data-restored`)** |

---

## 4. Root cause tree

```text
SYMPTOM                      MECHANISM                                   ROOT CAUSE                                  ARCHITECTURAL CONSEQUENCE
2,200-3,300 timeouts/day  →  single-threaded query serialises            R1 sort key = slot, reads keyed by mint;  → the raw table must be ordered by the read key,
                             200 × (25 ms init + 4.7 ms) Blob GETs         bloom filter selects ~1% of ALL granules    AND reads must be confined to the mint's partitions,
4.4 TiB/day Blob reads    →  those GETs, in passive-cache mode                                                          AND cold parts must be compacted (one granule per part
SSD 63-66% busy           →  cache read-back + merges on one disk                                                       is the floor for an unbounded query)
                                                                          R2 rollup counters tier closed by         → rollups must be the authoritative fast path with an
30 k rebuild_counters     →  counters() returns None → raw scan            construction (fee epoch vs cutover)         explicit UNKNOWN/ZERO/NONZERO contract; "no rows" must
scans/day                                                                                                              be a KNOWN ZERO when the gate is open
30 k coverage probes/day  →  rollup zero → treated as unknown → raw scan  R3 zero == unknown in the read layer
12.6 k bundle scans/day   →  whole-history rule, unfloored                R4 no lifecycle bound on raw fallbacks     → every raw fallback carries [create_slot, ∞) or the
                                                                                                                       rollup's [min_slot, max_slot]; unbounded is ops-only
16.7 TiB/day read by      →  server runs to 60 s after client left       R5 cancel_http_readonly_queries_on_        → set per query (1 line)
queries nobody receives                                                    client_close = 0
931 k parts/day, 41×      →  1 s flush across 19 inserters; single-      R6 flush timer sized for 3 tables in      → 5 s firehose / 30 s status; bucket-partition the
merge amplification          partition Aggregating rollups re-merged        2025; MV fan-out ×6                         single-partition rollups
unrecoverable data        →  nothing copies parts anywhere               R7 backups never deployed; no soft delete → gate for every destructive step
```

---

## 5. Workload model and Pareto

Rows read per day by query family (24 h, all tables): `trades` single-mint 90.9 TiB (86% of all bytes on the server), `trades` other families 4.7 TiB, `candles_1s` 1.4 TiB, st-api point tables (`creates`, `coverage`, `graduations`, `holder_book_meta`) 2.1 TiB across 830 k calls (4 ms each; not a problem), everything else < 1 TiB.

Pareto on `trades` bytes: the five reconciler shapes in §3.3 are **80.5 TiB of 95.6 TiB** (84%). The terminal's unbounded per-trader aggregate is 2.6 TiB; the card refresh 0.7 TiB; time-only ad-hoc/AI queries 0.5 TiB across 117 distinct shapes.

Classification the target design is built on:

| class | calls/day | bounded today | can use a rollup | needs raw | tolerates eventual consistency | interactive |
|---|---|---|---|---|---|---|
| coverage probe (min/max slot, count) | 30.7 k | when anchored (scheduling) / never (durable) | **yes** (`mint_daily`, History tier, open) | only when rollup incomplete | yes (probe is re-run every sweep) | no |
| rebuild_counters | 30.4 k | no | **yes** (four legs History tier; fee leg after gate repair) | only for fee leg until repaired | yes | no |
| cohort bundle scan | 12.6 k | no | partly (`creates` slot anchor) | yes (needs per-slot signature counts) | yes | no |
| cohort birth probe `min(slot)` | 2.3 k | no | **yes** (`coverage.have_from`, `mint_daily.min_slot`) | rarely | yes | no |
| ATH seed | 2.8 k | no | **yes** (`mint_price_summary`, once backfilled) | for pre-summary mints | yes | no |
| per-trader for a mint (unbounded / 7 d) | 3.9 k | half | no (needs per-trader per-mint sums; `trader_pnl_daily` covers ≥ 08-08) | yes | yes (panel) | yes |
| tape 72 h / exists-check / launch buys | 11.5 k | **yes** | no | yes | — | yes |
| card refresh `mint IN`, 24 h | 0.9 k | yes (24 h) | partly (`mint_daily` volumes) | yes for price/liq | yes | yes |
| time-only ad hoc (ops/AI) | 0.4 k | mostly | no | yes | yes | no |
| trader-keyed (pro-trader, 90 d) | 0.15 k | yes (90 d) | `trader_pnl_daily` | yes | yes | no |
| catch-up `slot >` | 3 | yes (slot) | no | yes | no | no |

**Design reading of the table:** 76 k of the 114 k single-mint calls a day want *one rollup row* and are on the raw table only because the rollup returns `None` (closed tier or zero-as-unknown). Of the remainder, every shape except the ops/AI ad-hoc class can be bounded by the mint's lifecycle. Genuinely unbounded raw reads are ~400/day.

---

## 6. Read amplification, quantified

### 6.1 Today

| shape | logical rows needed | rows read | amplification | parts needed (MODEL) | parts touched |
|---|---|---|---|---|---|
| coverage probe | 1 (rollup) or the mint's rows (median 14) | 15.9 M | ~10⁶ | 1 (rollup) / ≤ 3 partitions × parts | 209 |
| rebuild_counters | 1 | 14.9 M | ~10⁶ | 1 | 209 |
| bundle scan | the mint's buys (median 140) | 22.6 M | ~1.6 × 10⁵ | ≤ 3 partitions × parts | 217 |
| ATH seed | 1 | 17.4 M | ~10⁷ | 1 | 214 |
| per-trader, unbounded | the mint's rows | 17.6 M | ~10⁵ | life partitions | 214 |
| tape (bounded) | ~thousands | 5.0 M | ~10³ | 3 days × ~6 hot parts | 17 |
| launch buys (bounded, slot range) | tens | 9.7 k | ~10² | 1 | 1 |

Hot vs cold: of the 4.4 TiB/day Blob bytes, 3.2 TiB come from queries that then fail. Of the 91 TiB single-mint bytes, ~11.5 TiB are cache read-back (local SSD), ~4.2 TiB Blob, the rest page cache / hot parts.

### 6.2 Why the bloom filter cannot do better (MODEL, confirmed by `SelectedMarks`)

1.5 B rows / (8,192 × granularity 4) = 45,800 index blocks; at FPR 0.01 that is ~458 false blocks × 32,768 rows = **15 M rows per query before a single true row**. Observed `SelectedMarks` 1,844–2,862 (×8,192 = 15–23 M rows). Matches to within the true-positive term. Lowering FPR to 0.001 and granularity to 1 would cut the floor ~40× (to ~0.4 M rows) but leaves the true-block amplification (8,192 rows read per matching row) and the parts count untouched, and needs a `MATERIALIZE INDEX` mutation across the cold tier. It is the fallback if the migration is refused; it is not the design.

### 6.3 What each layout does to the two query kinds (MODEL, anchored on the `transfers` experiment)

| layout | unbounded single-mint: parts touched / rows | bounded single-mint (≤ 3 partitions): parts / rows | catch-up `slot >` | trader-keyed |
|---|---|---|---|---|
| today: `ORDER BY slot`, bloom on mint, 1,632 parts | ~210 / 15–22 M | 1–3 / ≤ 275 k (measured) | PK range, ~2 M rows | bloom + 90 d partitions, ~10 parts |
| **re-sort only** (0048 draft): `ORDER BY mint…`, same 1,632 parts | **~1,600 / ~5.4 M** (601 parts × 8,192 + 440 k in tiny parts) — GETs ×8 | ~30 / ~8 k (parts of 3 hot partitions × 1 granule) | minmax skip on slot → newest parts, ~20–40 M rows once per restart | unchanged (bloom) |
| re-sort + cold compaction (1 part per cold partition) | ~484 / ~4.0 M | 3 / ~25 k | same | unchanged |
| re-sort + compaction + **lifecycle bound** (the target) | n/a (ops-only, ≤ 484 parts) | **≤ 3 / ≤ 25 k, typically 1 / 8 k** | same | unchanged |
| today's layout + lifecycle bound only (Phase 2 alone) | n/a | ≤ 3 partitions × ~6 parts, bloom inside: ~18 parts / ~0.5–2 M rows | unchanged | unchanged |

Reading: the bound is worth ~100× on today's layout by itself (the measured tape/exists-check/launch-buy shapes are the proof); the re-sort is worth a further ~60× on the bounded shapes (granule-exact instead of bloom-approximate inside the partitions) and is what makes the residual unbounded/ops reads tolerable (5 M rows, not 22 M). Compaction is what stops the re-sort from multiplying GETs.

---

## 7. Write amplification and the part explosion

MEASURED (part_log, 24 h): 931 k `NewPart`, 527 k `MergeParts`, 556 GiB merged for 13.5 GiB inserted. The mechanism is exact, not approximate:

- `st-indexerd`'s writer flushes each of its 19 `Inserter`s on **1,000 ms** (`CH_WRITER_MAX_BATCH_AGE_MS` default) or 5,000 rows. At ~216 trades/s the trades batch is ~216 rows, so the size threshold never trips; **every table flushes on the timer, once a second**, including 14 tables that insert 1–28 rows a second (`shed_ranges` 1, `dex_checked` 1, `fee_claims` 1, `coverage` 2, `creates` 5, `token_card` 5, `cohorts` 3, `wallet_links` 4 …).
- Each trades flush creates one part in `trades` **and one in each of `candles_1s`, `mint_daily`, `trader_pnl_daily`, then `candles_1m` and `mint_price_summary`** via the chained MVs: 86,390 flushes → 86,390 parts in each of those five tables (FACT: `new_parts` 86,384–86,390 for `candles_1s`, `candles_1m`, `mint_price_summary`).
- The single-partition `AggregatingMergeTree` rollups (`mint_price_summary`, `token_card`, `cohorts`, `coverage`, `wallet_links`) merge every new 68-row part into a table whose whole content is one partition, so the merge selector eventually rewrites the entire table many times a day: 88.8 GiB/day of merges for an 86 MiB table (255×).

Consequences beyond disk time: 12 new parts/s is the parts-bomb input (`PartsOutdated` 8,347; the 07-23 outage mechanism), and `insert_deduplicate=1` with a 1,000-block dedup window covers only ~16 min of trades flushes at 1 s.

---

## 8. Rollup / MV correctness (why the fast path is not trusted)

FACT from `mint_daily.rs` and the live gauges (`gate_open=1`, `worst_fold_ratio=100`, `unledgered=drifted=unfolded=inflated=0`, `fee_model_current=0`):

1. **History tier** (`min_slot`/`max_slot`/`argMin`/`argMax`/`trades`/`buys`/`sells`) is complete: every pre-cutover day is ledgered from `trades FINAL`, every live day folds ≥ 100% of dedup rows, and the completeness verdict is re-derived every 5 min and fails closed. It *is* trusted for the coverage probe (44 k rollup reads/day).
2. **Counters tier** additionally requires `fees_current = baked_cutover ≥ 20260814 AND pre-epoch ledger days = 0`. Prod's cutover is baked at `2026-08-07` in the MV DDL and 15 ledger days carry `done_at < 2026-08-13 08:33:28`. The tier can never open without re-cutting the MV and re-seeding 08-07…08-13 plus those 15 days. Until then `counters()` is `None` for every mint — 30 k raw scans/day for tx/buy/sell/volume numbers that do not depend on the fee model at all.
3. **Zero semantics.** `coverage_with_deadline`, `counters`, `earliest_slot` all return `None` when the aggregate is 0, with the comment "a zero count remains indistinguishable from an unbackfilled mint". That was true before the machine-checked gate existed; it is false now: with `gate_open=1`, every pre-cutover day is ledgered and every live day is fold-verified, so a mint with no rollup rows has no rows in `trades` **except** rows younger than the writer's flush + MV fold (≤ 1 s today, ≤ 5 s after §11) and rows the history walker inserts into pre-cutover days later (the MV's `block_time >=` cutover excludes them; the fold-drift gauge catches the day at the next 5-min refresh). 14.7% of coverage probes are for mints with zero rows *now*; far more were zero at probe time (they are brand-new mints probed at birth).
4. **Replay inflation.** The MV folds raw inserted blocks; a gRPC replay in a non-identical block double-counts sum legs. Insert-block dedup (`insert_deduplication_token`, window 1,000) prevents identical-block replays; the old-partition lane pre-filters existing keys since #1623. The `worst_fold_ratio` and `inflated_days` gauges exist precisely to catch the residual; both are clean.

**DECISION — explicit answer states.** Every rollup read returns one of:

| state | when | caller action |
|---|---|---|
| `NONZERO(v)` | gate admits the tier, rows > 0 | use `v`; no raw read |
| `ZERO` | gate admits the tier, rows = 0, **and** the mint's `created_at` (anchored) is older than `max(flush_interval × 2, 30 s)` | **authoritative**: counters 0, coverage none, birth probe none; no raw read |
| `UNKNOWN` | gate closed for the tier, or mint unanchored, or mint younger than the window | raw read permitted, **bounded** per §9 |
| `INCOMPLETE` | gate open but `drifted_backfill_days > 0` or `unfolded_live_days > 0` for a day inside the mint's [first, last] | raw read permitted, bounded; result not persisted |
| `ERROR` | query error / timeout | retry per existing backoff; no raw read in the same sweep |

`ZERO` is the state that removes the negative-lookup scans; `INCOMPLETE` is what keeps the old caution where it is actually warranted. The counters tier gets a fee-free sibling (`counters_without_fees`, History tier; the parked TRE-4217 implementation) so that R2 stops sending every rebuild to the raw table while the fee gate is repaired operationally.

---

## 9. Query bounding: the correctness contract

**Bound.** For a raw read on `pulse.trades` keyed by `mint`:

```sql
WHERE mint = ? AND slot >= {lo} [AND slot <= {hi}]
```

- `lo = create_slot` from `pulse.creates` when the registry says `creation_anchored` (the CREATE instruction's slot, chain truth). **No trade of a mint can precede its create instruction on Solana**, so no slack is needed on the low side. If the anchor is provisional (adopted mid-life, derived from the earliest trade seen), `lo` is **not** applied; the query runs unbounded in the background lane, rate-limited by the existing scan memo (6 h) and backoff.
- `hi = mint_daily.max_slot` when the rollup state is `NONZERO` and the mint is **dormant**: no registry trade for it in the last `DORMANT_SECS` (default 24 h) and the rollup's last day < today. Otherwise `hi` is omitted (the mint may still be trading). Late-arriving rows for a dormant mint can only come from the history walker, which writes older slots (below `hi`), or from a replay (identical rows).
- Reorgs: the writer ingests confirmed/finalised slots; a reorg cannot produce a trade with `slot < create_slot`. Backfills write historical rows whose slots lie inside `[lo, hi]` by definition of `lo`.
- Wrong creation metadata: the only way `lo` is too high is an anchored `creates` row with a slot later than the true create — which would also make `coverage.have_from < birth_slot`, the existing cross-check the durable probe keeps unfloored *specifically* to detect. That probe stays unfloored (§5 "durable" row); it is 1 per mint per settle, not 30 k/day.
- Missing anchor → `UNKNOWN` → unbounded, as today.
- Historical/ops queries → the `ops` lane, explicitly unbounded, `max_threads 4`, normal cache mode, not passive.

**Proof obligation** (shadow mode, §21): for 14 days, 1% of bounded calls also run the unbounded form; any row-set difference on an anchored mint is a P0 that disables the bound by flag. Expected disagreement: 0.

Partition effect: with `slot` the second key column, `lo` prunes by the partition minmax on `block_time`? No — partition pruning needs `block_time`; `slot` prunes by the primary key inside each part. Both are emitted: the app derives `block_time >= created_at - 10 min` (slot→time is monotonic; 10 min covers clock skew between `creates.block_time` and the trade's block time) alongside `slot >= create_slot`. The time predicate prunes partitions (days), the slot predicate prunes granules.

---

## 10. Target data layout (DECISION)

### 10.1 `pulse.trades`

```sql
CREATE TABLE pulse.trades
(   -- columns, codecs, defaults: identical to today, plus:
    `signature` String CODEC(ZSTD(1)),          -- 51% of the table at 1.02x under LZ4; ZSTD(1) measured ~1.25-1.4x on base58 on 24.8 (verify in the copy; keep LZ4 if < 1.15x)
    INDEX idx_trader trader TYPE bloom_filter(0.01) GRANULARITY 4,   -- kept: trader-keyed reads are scattered under any mint-first order
    INDEX idx_slot   slot   TYPE minmax GRANULARITY 1                -- for the catch-up query; parts are chain-contiguous so this is exact at part level
)
ENGINE = ReplacingMergeTree(block_time)
PARTITION BY toYYYYMMDD(block_time)              -- unchanged: TTL-by-part, catch-up pruning, merge-sized parts (20 M rows/day)
ORDER BY (mint, slot, signature, event_index)    -- the read key first; the dedup key is a superset of today's, functionally identical
TTL toDateTime(block_time) + toIntervalDay(60) TO VOLUME 'cold'
SETTINGS storage_policy = 'hot_cold', ttl_only_drop_parts = 1, non_replicated_deduplication_window = 1000, index_granularity = 8192;
```

Why not the alternatives (§8 of the brief):

| option | verdict | reason (evidence) |
|---|---|---|
| A. one re-sorted table + rollups as fast path + bounded fallback | **chosen** | every measured shape except the 3/day catch-up and 148/day trader-keyed reads is mint-first; those two keep their existing mechanisms (minmax on slot; bloom on trader) with no regression in parts touched (§6.3) |
| B. raw table + `(mint, slot)` projection (0036) | rejected | covers only the two slot probes (~20 TiB) which the rollup answers anyway once §8 lands; `deduplicate_merge_projection_mode='rebuild'` on 18.7 k merges/day; leaves the base table wrong |
| C. raw + derived query tables | already exists and is kept | `mint_daily`, `candles_*`, `trader_pnl_daily`, `mint_price_summary` are the derived tables; the defect was trust, not absence |
| D. hot operational + cold analytical tables | rejected | the storage policy already splits hot/cold physically; splitting the *name* forces every reader to `UNION` two tables and doubles the query surface; nothing in the workload reads "cold only" |
| E. multiple purpose-built tables | rejected | 53 single-mint shapes are one access pattern; the 117 ad-hoc time-only shapes are ops/AI and do not justify a table |
| monthly partitions for cold data | rejected | 600 M-row parts (100 GiB) would sit at the merge ceiling and the 60 d TTL would move whole months (local hot window 60–90 d, ~150 GiB); daily + compaction gives 484 cold parts, which bounded queries never see and ops queries can afford (~4 M rows) |

Partition count is the one cost the layout leaves for unbounded readers; it is paid only by the ~400/day ops/AI class and is bounded at ~484 parts × 1 granule ≈ 4 M rows ≈ the size of *one* bounded query today.

### 10.2 `pulse.transfers`

Already mint-first. Needs only the cold compaction (1,146 cold parts → 852) and the same lifecycle bound in its one reader (`ch_transfers_sql`, `LIMIT 20000`, 365 calls/day, 650 GETs/call today).

### 10.3 Single-partition rollups

`mint_price_summary`, `token_card`, `cohorts`, `coverage`, `wallet_links`, `holder_book_meta`: `PARTITION BY cityHash64(mint) % 16` (point reads still prune: the partition expression is computable from the `mint = ?` constant). Each merge then rewrites 1/16 of the table. Deferred to Phase 6 (after ingestion fixes shrink the part rate; measure whether it is still needed).

### 10.4 What stays exactly as is

`candles_1s`/`candles_1m`/`trader_pnl_daily`/`mint_daily` keys (mint-first, cheap, measured 13–71 ms), TTLs, the hot/cold policy, `move_factor 0.10`, `prefer_not_to_merge` on cold (cold parts will be compacted *before* they move, §17 Phase 5), the profiles and constraints.

---

## 11. Target ingestion architecture

| knob | today | target | why this number |
|---|---|---|---|
| `CH_WRITER_MAX_BATCH_AGE_MS` (firehose tables: `trades`, `transfers`, `holder_state`, `wt.fills`) | 1,000 | **5,000** | trades ≈ 1,100 rows/flush (still < 5,000 row cap); the tightest consumer of ClickHouse freshness is the candle ring's 90 s settle fence and the 300 s staleness alert; the live bar and tape come from the WS room, not ClickHouse |
| status tables (`shed_ranges`, `dex_checked`, `fee_claims`, `coverage`, `creates`, `cohorts`, `wallet_links`, `holder_book_meta`, `watermark`, `token_boosts`, `graduations`, `holder_snapshots`, `dex_orders`, `wallet_transfers`) | 1,000 | **30,000** | 1–28 rows/s; their readers are point lookups on `ORDER BY mint` tables that tolerate 30 s (the cohort sweep is 30 s, coverage recheck 600 s); requires a per-table period override in the writer (small change; `CH_WRITER_STATUS_BATCH_AGE_MS`) |
| dedup window | 1,000 blocks | unchanged | at 5 s that is ~83 min of trades flushes, 5× today's cover |

MODEL of the result (part_log baseline → target):

| | today | 5 s only | 5 s + 30 s status |
|---|---|---|---|
| trades-family parts/day (6 tables × flushes) | 518 k | 104 k | 104 k |
| status-table parts/day | ~300 k | ~60 k | ~10 k |
| other (transfers, holder_state, wt) | ~110 k | ~25 k | ~25 k |
| **total parts/day** | **931 k** | **~190 k** | **~140 k** |
| merge bytes/day (scales ~linearly with part count for these sizes) | 556 GiB | ~115 GiB | ~85 GiB |
| rows per part, trades | 216 | ~1,100 | ~1,100 |
| data-loss window on crash | 1 s | 5 s (covered by the gap healer) | 30 s for status rows (all idempotent, re-derived by reconcilers) |

Not chosen: `async_insert` (server-side batching would add a second buffering layer with its own semantics for the dedup token; the client already batches), Kafka (nothing to solve), fewer MVs (they are the fast path).

---

## 12. Target storage architecture (SSD, cache, Blob)

**Primary lever = bytes never read; secondary = cheaper unavoidable cold reads; tertiary = residency.** The evidence orders them: bounding + rollups remove ~85% of bytes (§5); compaction and connection reuse make the remaining cold reads ~10× cheaper per part; only then does residency matter.

- **Local SSD (P20, 512 GiB).** Keep. After Phases 1–5 the disk serves hot parts and merges only; modelled busy < 20%. Required headroom: 50 GiB (`move_factor` line) + 45 GiB cache refill + one partition rewrite (5 GiB) → keep ≥ 110 GiB free; today 301 GiB. Growth 2.8 GiB/day of trades + ~1.5 GiB other → ~2 years before the 80% line without any TTL change.
- **Cache (45 GiB SLRU).** Do not resize now. After bounding, measure the daily cold touched set from `ops.ch_query_shapes_hourly.azure_bytes` (expected: single-digit GiB/day = re-opened old mints' granules). Size rule: `max_size = 3 × (daily cold touched set) + 5 GiB`, floor 20 GiB, ceiling 60 GiB (the §5 invariant of the tiering doc: cache + hot parts must never push free space under the `move_factor` line). Then **switch the background lane from passive to normal caching** (drop `read_from_filesystem_cache_if_exists_otherwise_bypass_cache=1`) so cold granules converge; revert by flag if `FilesystemCacheEvictedBytes` rate rises above the Blob read rate (thrash signature).
- **Blob (Hot LRS).** Keep Hot (retrieval-free; GETs are $0.0044/10 k). Fix the per-GET cost: 25 ms init per read buffer means no connection reuse across reads of one query; test `remote_filesystem_read_prefetch` + `max_download_threads` and the Azure SDK connection pool (`azure.max_connections` is not exposed in 24.8; measure `ReadBufferFromAzureInitMicroseconds/AzureGetObject` after upgrading to 24.12 LTS in Phase 6). Enable **soft delete (14 d) and blob versioning** on `trenchchcold` — parts are immutable objects, so versioning costs ~nothing and turns a bad `DROP`/`DELETE` into a recoverable event. Never a lifecycle rule on `ch-cold` (tiering doc §12.7).
- **Hot/cold boundary (60 d).** Keep. After bounding, reads follow mint life (p99 span 60 d), so a 60 d hot window covers ~99% of *raw* reads locally; the rollups cover the rest. 30 d would push 09-16 → 08-17 (~90 GiB) to Blob and add cold reads for the 11-day-p99 mints re-opened late; 90 d buys nothing the measurements ask for and spends 90 GiB of the headroom. Revisit with the `v_ch_partition_age_daily` view after Phase 5: if > 5% of partition reads are > 60 d and they are interactive, extend to 90 d.

---

## 13. Reliability architecture

Current: single pod, single Premium_LRS PVC, no replication, **no backups, no soft delete, no versioning**. Every failure mode below is stated with today's outcome and the target.

| failure | today | target (after Phase 0b) |
|---|---|---|
| PVC loss / disk corruption | hot 60 d of `trades` + every rollup + every point table lost; cold parts survive but are unreachable without the metadata on the PVC (`blob` disk metadata lives under `/var/lib/clickhouse/disks/blob/`) → **total loss** | restore from `clickhouse-backup` (hourly incremental, daily full to `ch-backups`, Cool tier): RPO ≤ 1 h, RTO ≈ 240 GiB / 100 MB/s ≈ 45 min + attach ≈ 1 h; plus a nightly Azure disk snapshot of the PVC as the second line (the disk is literally named `clickhouse-data-restored`, i.e. this has been needed before) |
| node loss | pod reschedules onto the single `chpoole4` node when it returns (no other node has the taint/selector) → minutes to hours | same, plus the PVC can be re-attached in-zone; document the pool-recreate path |
| bad `ALTER … DELETE` / `DROP` | unrecoverable (no soft delete) | soft delete 14 d + versioning on the account; `max_table_size_to_drop` stays 50 GB |
| Blob outage | cold reads fail; hot path unaffected; the writer never blocks (TTL moves retry) | same; bounded queries make cold reads rare, so an outage degrades ops/AI queries only |
| cache corruption | rescanned at boot (`load_metadata_threads 8`) | same |
| partial migration failure (Phase 5) | n/a | every step is per-partition and idempotent; old table stays attached 7 d; `EXCHANGE` back is one statement |
| bad schema deployment | `ensure_schema` fails closed at boot | same; migration record + drift gate |
| bad app query deployment | timeouts, backoff | shadow mode + kill flag per bound (§21) |

Restore is not "done" until the quarterly drill in `clickhouse-backup-restore.md` §7 has run into staging and the row counts match; the first drill is a Phase 0b gate.

---

## 14. Migration architecture (0048, corrected)

**Preconditions (hard):** backups live and one restore drill passed; Phases 1–3 deployed for ≥ 7 days (disk busy < 35%, timeouts < 300/day); ≥ 150 GiB free on the PVC; a 4-hour window; `SYSTEM STOP MOVES` on both tables for the duration.

1. **Prove the swap mechanics** on scratch tables: `EXCHANGE TABLES` must keep the three `trades` MVs on the *name*. Script in 0048 §0. If they follow the UUID, the swap is `DETACH` MVs → `EXCHANGE` → `ATTACH`, inside a ≤ 10 s writer pause.
2. **Create `pulse.trades_v2`** with the §10.1 DDL. `EXPLAIN indexes=1` a single-mint query against the empty table to confirm the PrimaryKey stage keys on `mint`.
3. **Copy, oldest partition first, one at a time:**
   `INSERT INTO trades_v2 SELECT * FROM trades WHERE _partition_id = 'YYYYMMDD' SETTINGS max_threads=2, max_insert_threads=2, max_execution_speed_bytes=104857600` → `OPTIMIZE TABLE trades_v2 PARTITION 'YYYYMMDD' FINAL SETTINGS optimize_throw_if_noop=0` (compacts to one part *while it is still on the hot volume*, where merges are allowed) → for partitions older than 60 d: `ALTER TABLE trades_v2 MOVE PARTITION 'YYYYMMDD' TO VOLUME 'cold'`. Record `rows_in`, `rows_out`, `parts_out` per partition. Expect `rows_out ≤ rows_in` by ReplacingMergeTree dedup only (measured 0.06% on the 08-06 compaction); anything else aborts.
   Resource model: 138 GiB read from Blob at ~1.3 MiB/GET (~110 k GETs, ~1 h at 30 GET/s with 4 threads), 99 GiB from local, 240 GiB written locally then 138 GiB uploaded; ~3–5 h total at the 100 MiB/s ceiling; peak extra local usage ≈ 2 partitions (~10 GiB) because each cold partition moves before the next copies.
4. **Today and yesterday last**; record `X = max(slot)` in `trades_v2`.
5. **Validation before the swap:** per-partition `count()` and `uniq(slot, signature, event_index)` equal between tables (dedup-adjusted); `sum(sol_amount_lamports)` per partition equal; the ten top shapes from §3.3 run against both tables for 50 sampled mints with identical results; `EXPLAIN` on the catch-up query shows the `idx_slot` stage bounding to today's parts.
6. `EXCHANGE TABLES pulse.trades AND pulse.trades_v2`.
7. **Delta:** rows the writer landed in the old table after `X`: `INSERT INTO pulse._trades_delta SELECT * FROM pulse.trades_v2 WHERE slot > X` (a table with the new DDL and no MVs) then `ALTER TABLE pulse.trades ATTACH PARTITION '<today>' FROM pulse._trades_delta` — `ATTACH PARTITION FROM` fires no MV, so candles are not double-folded; overlap with rows the writer wrote to the new table after the swap collapses under the dedup key.
8. `SYSTEM START MOVES`; verify the four audited shapes' `EXPLAIN` (PrimaryKey stage keyed on `mint`, granules in the tens), candle fold rate unchanged across the swap (`InsertedRows` on `candles_1s`), the next st-indexerd restart's catch-up completes.
9. **Keep `trades_v2` (the old table) attached 7 days.** Rollback at any time in that week: `EXCHANGE` back + a reverse delta. Then `DROP` (raise `max_table_size_to_drop` for the statement).
10. Same procedure, without the re-sort, for `transfers` cold compaction (`OPTIMIZE PARTITION FINAL` under `STOP MOVES` per tiering doc §12.3).

Post-cutover monitoring (24 h): `ops.v_ch_top_shapes_daily` rows-read-per-row-out for the bounded shapes < 1,000; `clickhouse:blob_get_object:rate1h` < 2/s; `clickhouse:data_disk_busy:ratio10m` < 0.25; `PartsActive` for `trades` ≈ partitions + hot parts (< 600).

---

## 15. Scaling model

Assumptions (MODEL): rows/day scale with trade volume; background read volume scales with visible-token count (registry pages) not with rows; interactive reads scale with users. Per-query cost after the program: bounded single-mint ≈ 1–3 parts, 8–25 k rows, ≈ 5–20 ms; rollup point reads ≈ 4–17 ms.

| scale | rows/day | trades on disk (60 d hot / total after 1 y) | background qps (today 2.2) | est. CPU cores busy (4 today) | SSD | Blob GET/s | first limit |
|---|---|---|---|---|---|---|---|
| 1× | 20 M | 170 GiB / 1 TiB | 2.2 → 2.2 | ~0.6 | P20 fine | < 2 | none |
| 2× | 40 M | 340 GiB / 2 TiB | 4.4 | ~1.2 | P20 at 60 d → **P30** (1 TiB) or hot window 45 d | < 4 | local disk capacity |
| 5× | 100 M | 850 GiB / 5 TiB | 11 | ~3 | P30 + hot 30 d, or P40 | ~10 | **CPU on E4** → E8ps_v6 (8 vCPU/64 GB) |
| 10× | 200 M | 1.7 TiB / 10 TiB | 22 | ~6 | P40/P50 (2–4 TiB) | ~20 | E8 saturates; merges at 200 M rows/day need > 8 cores → **E16 or a second node** |

Triggers (each is a recording rule that exists or is a one-line addition):
- **add cores (vertical)**: `sum(rate(container_cpu…clickhouse))` > 60% of limit for 7 d, or background p99 > 1 s with bounded queries.
- **bigger disk / shorter hot window**: `clickhouse:disk_days_to_full:7d` < 90.
- **second table / database per chain**: a new chain's indexer writes to `pulse_<chain>.*` on the same node (schemas are chain-agnostic; `venue` is already a column); separate node when the combined CPU trigger fires.
- **shard within a chain**: not before 10×; the workload is mint-keyed, so a `cityHash64(mint)` shard key is natural if ever needed; distributed ClickHouse is not justified by anything measured.
- **replica**: when RTO < 30 min is required or read qps > 100 (interactive p99 protection), add one replica with ClickHouse Keeper; the backup/restore path (§13) is the prerequisite, not the alternative.

---

## 16. Cost model (list prices, Germany West Central; MODEL)

| item | today | target |
|---|---|---|
| node E4ps_v6 (4 vCPU, 32 GB) | ~$95/mo | same |
| P20 512 GiB Premium SSD | ~$73/mo | same |
| Blob storage 160 GiB Hot LRS | ~$3/mo | ~$3 (compaction: fewer objects; same bytes) |
| Blob GETs 3.3 M/day | ~$44/mo | < $2/mo |
| backups (`ch-backups`, Cool, ~250 GiB + 30 d incrementals) | $0 (none) | ~$8/mo |
| soft delete + versioning | $0 | < $2/mo (immutable objects) |
| disk snapshots (nightly, 30 d) | $0 | ~$10/mo |
| **total** | **~$215/mo** | **~$190/mo** |

The economics that matter: the server spends **64 wall-hours/day** of query time on the background lane and its failures (§3.2), i.e. 2.7 queries' worth of wall clock at all times, and 12 of every 1,000 background reads fail. Per successful query the infrastructure costs ~$4.1 per million today; after the program the same $190 serves the same queries with ~0 failures and ~15× fewer bytes, so cost per *useful* query falls by the failure rate and the headroom (2× traffic on the same node) is where the saving shows. The Blob bill was never the problem; the audit's conclusion stands.

---

## 17. Phased execution plan (dependency-ordered)

| phase | change | why now | prerequisite | expected impact | risk | validation | rollback | window |
|---|---|---|---|---|---|---|---|---|
| **0a — observability** (done) | `ops.*` rollup, 27 rules, dashboard (#2321) | baseline must exist before any change | — | — | — | 197 h banked | — | none |
| **0b — safety** | enable soft delete (14 d) + versioning on `trenchchcold`; create `ch-backups`; re-apply the StatefulSet with the `clickhouse-backup` sidecar and roll the pod; nightly PVC snapshot; first restore drill into staging | every later phase mutates or rewrites data | a pod restart (10-min startup budget; documented) | RPO 1 h; recoverable deletes | pod restart = cache refill burst (documented ClickHouseDiskFull24h caveat) | `ClickHouseBackupSidecarAbsent` clear; backup age < 1 h; drill row counts match | remove sidecar; nothing else to undo | 30-min restart window |
| **1 — read-path quick wins** (TRE-4217 as parked, parts 1–2) | `cancel_http_readonly_queries_on_client_close=1` on both lanes; `counters_without_fees()` on the History tier | zero data risk, ~35 TiB/day and ~16 TiB/day of failed reads removed; makes every later measurement cleaner | 0a | timeouts ↓ (server cancels at client's 5–15 s), rebuild scans → 0 while `gate_open=1`, Blob −2.5 TiB/day | fee correction paused until Phase 3b (documented) | `v_ch_top_shapes_daily`: rebuild shape gone; `outcome=timeout` avg duration ≤ 15 s | revert PR | none (dev → staging soak → main) |
| **2 — authoritative zero + bounding** (new code on top of TRE-4217 part 3) | §8 state model in `mint_daily.rs`; §9 bounds in coverage probe (scheduling), bundle scan, birth probe, ATH fallback, terminal per-trader and card refresh; the durable coverage probe stays unfloored but is gated behind `ZERO` | this is where ~55 of the ~70 TiB/day unbounded bytes go; independent of the layout | 1; 14-day **shadow mode** (§21) | unbounded single-mint calls 114 k → < 5 k/day; Blob → < 0.5 TiB/day; timeouts → < 100/day | a wrong bound silently drops rows → shadow compare + kill flag per bound | `v_ch_trades_scans_daily.bounded=0` < 5 k; shadow disagreement = 0 | flags (`CH_BOUND_*=0`) | none |
| **3a — ingestion** (TRE-4218 as parked + per-table status period) | 5 s firehose / 30 s status flush; `LowInsertBatchRows` → 200; parts-rate/Blob/disk alerts | independent of 1–2; halves disk write load before the copy in 5 | 0a | parts 931 k → ~140 k/day; merges −80% | 5–30 s later visibility for status rows (no consumer within that) | `clickhouse:parts_created:rate15m` < 2.5/s; `v_ch_writes_daily` amplification < 10× | env revert | rollout restart of st-indexerd |
| **3b — fee gate repair** (ops) | `ALTER TABLE mint_daily_mv MODIFY QUERY … >= '2026-08-14'`; one boot with `CH_MINT_DAILY_BACKFILL=1` + `CH_MINT_DAILY_REBUILD_DAYS=<15 days>`; unset; `TERMINAL_ATH_SUMMARY_READ` backfill + flip | restores fee correction and the ATH fast path | 1 (so the raw-scan storm while the gate is closed is small) | `fee_model_current=1`; ATH candle reads −1.4 TiB/day | global gate closes during reseed (documented; one day at a time, off-peak) | gauges; `stale_fee_model_days_sql()=0` | `CH_MINT_DAILY_READ=0` during; data is rebuilt deterministically | off-peak, ~2 h |
| **4 — cold compaction of `transfers`** | `OPTIMIZE PARTITION FINAL` under `STOP MOVES` for the 852 partitions with > 1 cold part | rehearses the mechanics of 5 on the small table; removes 650 GETs/call on the transfers reader | 0b, 3a | transfers parts 1,172 → ~860 | none beyond I/O | parts count; reader GETs/call | none needed (idempotent) | off-peak, ~1 h |
| **5 — re-sort + compaction of `trades`** (0048, §14) | as §14 | the multiplier: bounded shapes go from bloom-approximate to granule-exact; ops queries from 22 M to ~4 M rows | 0b (drill passed), 1–3 soaked ≥ 7 d, disk busy < 35% | rows/row-out < 1,000 on all bounded shapes; Blob GETs < 2/s; disk < 20% | copy competes with prod for ~4 h; swap mechanics | §14 step 5 + 8 | `EXCHANGE` back within 7 d | 4-h window |
| **6 — cache and boundary tuning** | background lane → normal cache mode; cache size by the §12 rule; bucket-partition the single-partition rollups; 24.12 LTS upgrade (Blob connection reuse) | only measurable after 2 and 5 | 5 | cold working set resident; per-GET cost | thrash if the rule is wrong → eviction-rate check | `cache_byte_hit_ratio` > 0.9; evictions < Blob rate | flag back to passive; `max_size` back to 45 Gi | restart for `max_size` |
| **7 — scale validation** | replay 2×/5× read load against staging (`CH_READ_ONLY` borrow of prod) with bounded shapes; confirm the §15 triggers fire in Grafana | proves the headroom claim | 5 | trigger thresholds tuned | none | p99 at 5× < 2× p99 at 1× | — | staging only |

Owner: st-indexer for 1–3a (code), ops for 0b/3b/4/5/6 (windows), monitoring for gates. Phase 2 is the only phase that needs the shadow period; everything before it is a flag or a manifest.

---

## 18. Go / no-go gates (each is a query on `ops.*` or a recording rule; basis stated)

| gate | metric | pass | basis |
|---|---|---|---|
| Phase 1 exit | `v_ch_top_shapes_daily` rebuild shape calls on `trades` | 0 while `gate_open=1` | the History tier is complete; any residual means the gate closed |
| | failed-query avg duration (`outcome='timeout'`) | ≤ 15 s | the client budgets are 5–15 s |
| Phase 2 exit | `v_ch_trades_scans_daily.bounded=0` calls | < 5,000/day | the measured ops/AI/unanchored residual is ~400–2,000 |
| | shadow disagreement (§21) | 0 rows over 14 d on anchored mints | a bound must never drop data |
| | timeouts (Code 159) | < 100/day | today's bounded shapes never time out |
| Phase 3a exit | `clickhouse:parts_created:rate15m` | < 2.5/s | 931 k → 140 k/day model |
| | `v_ch_writes_daily.write_amplification` (all tables) | < 10× | 5× fewer parts ≈ 5× fewer merge bytes |
| Phase 5 exit | rows read per row returned, bounded shapes | < 1,000 | one granule per matched range |
| | `clickhouse:blob_get_object:rate1h` | < 2/s daytime | 484 cold parts × ops queries only |
| | `clickhouse:data_disk_busy:ratio10m` | < 0.25 | leaves 3× headroom for refills/backfills |
| | background p99 (`ops` rollup) | < 1 s | the 5 s probe budget at p99.9 |
| Reliability | backup age; restore drill | < 1 h; passed in the last 90 d | RPO stated in §13 |

---

## 19. Validation plan (before/after, same instrument)

For each phase, the 24 h before and the 24 h after, from `ops.ch_query_shapes_hourly` (all lanes, all outcomes) and the recording rules: per shape p50/p95/p99, calls, timeouts, rows read, bytes read, `SelectedParts` (add to the rollup in Phase 0a-bis: one column), Blob bytes/GETs, CPU, memory, disk IOPS/throughput, merge bytes, `PartsActive`. The pass is not "faster"; it is **rows read and parts touched fell by the modelled factor** (§6.3) and latency followed.

---

## 20. Rollback plan

| phase | rollback | time |
|---|---|---|
| 0b | remove sidecar from the StatefulSet, roll pod; leave soft delete/versioning on | 15 min |
| 1 | revert PR / `CH_QUERY_LANES=0` (drops every lane setting incl. cancel-on-close) | one deploy |
| 2 | per-bound kill flags (`CH_BOUND_COVERAGE=0`, `CH_BOUND_BUNDLE=0`, `CH_ZERO_AUTHORITATIVE=0`) read at boot; shadow auto-disables on first disagreement | pod restart |
| 3a | env revert (`CH_WRITER_MAX_BATCH_AGE_MS`, status period) | rollout |
| 3b | `CH_MINT_DAILY_READ=0` for the duration; days are re-seeded deterministically | none |
| 4 | none required (compaction is idempotent, dedup-only) | — |
| 5 | `EXCHANGE TABLES` back + reverse delta, any time in 7 days; the old table is untouched | 5 min |
| 6 | flag back to passive; `max_size` back to 45 Gi (restart) | 15 min |

---

## 21. Shadow / experimental validation

- **Rollup zero (Phase 2):** for every `ZERO` answer, 1% sampled: also run the bounded raw probe; count `ZERO` answers whose raw probe returned rows (must be 0 for mints older than the window). Metric `st_indexer_rollup_zero_disagreements_total`; alert at > 0/day; auto-disable `CH_ZERO_AUTHORITATIVE` at > 3/day.
- **Bounds (Phase 2):** 1% sampled bounded calls also run unbounded in the background lane (rate-limited to ≤ 200/day); compare row sets (coverage: min/max/count; bundle: buyer sets); any difference on an anchored mint → alert + auto-disable that bound.
- **Layout (Phase 5):** §14 step 5 equivalence on 50 mints × 10 shapes before the swap; after the swap, 24 h of `ops.*` before/after.
- **Acceptable disagreement:** 0 for anchored mints; for unanchored mints the comparison is informational (bounds are not applied there).

---

## 22. What not to do (and why the data says so)

| tempting change | why it looks right | why the evidence does not support it | what it fails to solve |
|---|---|---|---|
| bigger SSD (P30) or bigger cache | disk is busy, cache is full | the disk is busy serving *false-positive* granules and the cache has 0 evictions because the background lane never inserts; residency is the tertiary lever | parts touched, latency per GET, timeouts |
| extend the hot window (90 d+) | fewer Blob reads | reads are age-uniform today only because they are unbounded; after bounding they follow mint life (p99 60 d) | the scan itself |
| disable TTL / keep everything local | no cold reads | 240 GiB now, +2.8 GiB/day; loses the only physical tier separation that works | cost/time on the same disk |
| re-sort `trades` **without** bounding + compaction (the 0048 draft) | "the read key first" | `transfers` proves one granule per part: 1,600 parts touched, 8× the GETs, ~5 M rows per unbounded query | parts touched; Blob latency |
| the 0036 narrow projection instead of the re-sort | no rewrite | covers 2 of 10 shapes; rebuild on 18.7 k merges/day; base table stays wrong | 80% of the bytes |
| bloom retune (0.001, G1) as the fix | cheap | removes the FP floor (~15 M rows) but not the 8,192-per-match amplification or the parts count | half the rows, none of the GETs |
| more replicas / distributed ClickHouse | "scale" | the box is 34% CPU; replicas copy the same wrong layout; nothing in the workload needs cross-node parallelism | everything |
| Kafka / a queue in front of the writer | batching | the writer already batches; the problem is one number (the timer); a queue adds a failure domain | nothing |
| raise `max_execution_time` above 60 s | fewer timeouts | timeouts are the symptom; the client has already left at 15 s; longer deadlines read more Blob for nobody | Blob bytes on failed queries |
| hide/silence `LowInsertBatchRows` | it never clears | it never clears because 14 status tables flush every second; fix the timer, lower the threshold to 200 | part explosion |
| increase merge concurrency | merges are behind | merges are not behind (`Merge`=0 most of the time); they are *too many* | write amplification |
| `async_insert` | fewer parts | double buffering with a second dedup semantics; the client timer is the actual knob | — |
| monthly partitions | fewer parts for unbounded reads | 100 GiB parts, merges at the ceiling, 90-day hot window by accident | ops reads only, which are ~400/day |
| delete history to "improve the metrics" | fewer partitions | 2024-05→2026-05 is < 200 k rows in total; deleting it changes nothing measurable | — |

---

## 23. Final architecture

```mermaid
flowchart LR
  subgraph ingest [Ingestion]
    IDX[st-indexerd writer\nfirehose tables flush 5 s · status tables 30 s\n~140 k parts/day] --> T
  end
  subgraph raw [Raw layer]
    T[(pulse.trades\nORDER BY mint, slot, signature, event_index\nPARTITION BY day · TTL 60 d → cold\nidx_trader bloom · idx_slot minmax\ncold: one part per partition)]
    TR[(pulse.transfers · mint-first · compacted cold)]
  end
  subgraph rollups [Authoritative fast path]
    MD[(mint_daily · History + Counters tiers OPEN\nanswer states: NONZERO / ZERO / UNKNOWN / INCOMPLETE)]
    MPS[(mint_price_summary · backfilled)]
    C[(candles_1s / 1m)]
    PNL[(trader_pnl_daily)]
  end
  T -->|MV| MD & C & PNL
  C -->|MV| MPS
  subgraph query [Query routing]
    R[reconcilers] -->|"1. rollup"| MD
    R -->|"2. ZERO → stop"| Z((known zero))
    R -->|"3. UNKNOWN/INCOMPLETE → raw, bounded\nslot ≥ create_slot, block_time ≥ created_at−10m\n[slot ≤ max_slot when dormant]\ncancel on client close"| T
    O[ops / AI] -->|"unbounded, ops lane, 4 threads, normal cache"| T
    U[terminal] -->|"interactive, bounded by window"| T & C & PNL
  end
  subgraph storage [Storage]
    T --> SSD[(P20: hot 60 d + rollups + cache ≥110 GiB free)]
    T -->|"TTL, compacted"| BLOB[(Blob Hot LRS · soft delete 14 d · versioning\nch-backups: hourly incr / daily full)]
    BLOB --> CACHE[(SLRU cache · sized 3× daily cold touched set\nbackground lane populates)]
  end
  subgraph guard [Guards]
    S[shadow compare: bound vs unbounded, ZERO vs raw\n0 disagreements or auto-disable]
    G[gates on ops.* rollup + recording rules]
  end
```

---

## 24. Final decision

**READY WITH CONDITIONS.**

The evidence supports every element of the target: the read key, the rollup-first routing with an explicit zero state, lifecycle bounding, the flush timer, cold compaction, and the re-sort. It does **not** support the order in which the parked work was drafted (re-sort as "the fix"). The conditions:

1. **Backups and Blob protection before any rewrite** (Phase 0b, including one passed restore drill). Today a single wrong statement is unrecoverable.
2. **Bounding and authoritative-zero go before the layout change and run in shadow for 14 days** with zero disagreements. They remove ~85% of the bytes on their own and are what make the re-sort pay instead of multiplying GETs.
3. **Ingestion fix before the copy** so the copy runs on a disk with headroom.
4. **The 0048 procedure is amended** to compact each partition on the hot volume before it moves, and its expected-effect table replaced by §6.3.

Executed in that order, the program takes the system from 114 k unbounded scans and 2,500–3,300 timeouts a day to a few hundred deliberate ops reads and single-digit timeouts, on the same node, the same disk, and a smaller bill — with every step measured on the instrument that is already running.
