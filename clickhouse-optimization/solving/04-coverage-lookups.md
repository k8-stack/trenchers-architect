# Issue 4 · Coverage and completeness lookups
**Linear:** [TRE-6190](https://linear.app/trenchersai/issue/TRE-6190) (related: TRE-6074, TRE-6086)

**Status:** **CLOSED 2026-10-25** (TRE-6190 Done; reconcile clean 10-22..10-24 after st#3909; step C not needed). Previous status: **LIVE, ~0.3 TB/day** (from 9.4). All parts in production since 2026-10-12 (§19); flags cleaned 10-16 (st#3534). 10-17 zero trip (CH OOM x17 + async table load skipped views) acked via #3588 (live 10-18); zero-guard self-heal #3594 and fold proof #3595 merged 10-18; #3595 prod steps A and B done 10-20, step C via st#3686, then close TRE-6190. Linear TRE-6190. The line below is the original 10-07 status, kept for history.
**Status (2026-10-07):** RESEARCH DONE (read-only). 10-08: D1 re-triggered in production by the d40111e62 deploy (§12).
**Owner:** Anand · **Opened:** 2026-10-07
**This file is self-contained.** A new session needs only this file and its evidence folder `evidence/04-coverage/`. Start at `00-INDEX.md`, which lists every query, script, code line and source. §11 holds the rules for working on this issue.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `f123c8b45` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §8 says how to settle it.

**Deployed image:** st-indexerd and st-api run `f123c8b45` (rolled out 2026-10-06 18:32:50Z). Before that: `af9b3b44b` (10-05 08:21Z) and `c26c8d420` (10-04 07:43Z). The coverage code is identical in `af9b3b44b` and `f123c8b45` (MEASURED, `30-code-references.txt`).

**Windows:**
- Standard window: **2026-10-06 07:00 → 10-07 07:00 UTC**.
- Comparison: the A1 window, 10-04 08:00 → 10-05 08:00 (`../evidence/2026-10-05-A1/coverage/`).
- Query history only goes back to 10-02, so the trend covers 10-02 to 10-07.

**Related issues:**
- Issue 1 (`01-counters-exact-and-cheap.md`): part C's exact card shares one defect with this issue (D1) and is the vehicle for phase 5.
- Issue 3 (`03-phantom-forked-trades.md`): its confirmation gate changes what "in flight" means for the zero rule (phase 4).

---

## 1. The problem in plain words

Before the indexer acts on a token, it asks ClickHouse "what trade history do we already hold for it?" in seven different ways. Each ask exists to protect a real decision:
- spend RPC credits on a history walk;
- write the durable coverage row;
- show "full history loaded" on the chart;
- rebuild a launch cohort.

Almost every ask is about something the indexer either wrote itself seconds earlier, or that cannot change. Three questions go to the big raw trades table (1.9 billion rows, sorted by slot, not by token). The answer they buy is one row.

| Per day (standard window) | Calls | Read | Killed | What it is for | What it buys today |
|---|---:|---:|---:|---|---|
| Pool probe (quote-asset cards) | 1,503 | **4.09 TB** | **495** | whether to walk an adopted card's primary pool | **nothing: no pool walk has ever started** |
| Cohort birth scan (raw, unfloored) | 2,325 | **2.20 TB** | 0 | earliest trade of a token with no create row | 98.3 % find nothing; the hits are tokens whose first trade landed seconds earlier |
| Unfloored mint coverage probe | 1,363 | **1.29 TB** | 4 | durable bounds of a visible token | 95 % are tokens that first traded today, which the indexer itself just wrote |
| Rollup coverage read (`mint_daily_counters` arm) | 97,926 | 0.99 TB | 5 | the same bounds from the rollup | re-asked after every deploy (the settled state lives only in RAM) |
| `terminal_completeness` | 271,837 | 0.73 TB | 0 | "full history" verdict pushed to rooms | ~2,000 pre-warmed rooms for ~11 viewers; 67 % of calls ask about a row that does not exist |
| Coverage-table point reads (prior, cohort, launch probe) | 40,905 | 0.11 TB | 0 | values the indexer itself wrote | the indexer is the only writer |
| Floored zero-confirm | 33,053 | ~0 | 0 | proves a rollup "zero" | keeps the zero honest cheaply |
| **Total** | **~449,000** | **~9.4 TB** | **~504** | | |

`coverage_lookup` alone: 76,831 calls, 5.49 TB, 499 killed (MEASURED, `01-…`).

The numbers moved because of three changes, none of which was a fix:
- **Calls doubled:** the cheap arms grew. The launch-window probe added in `af9b3b44b` and more rollup zero answers drove the growth.
- **Bytes fell:** the pool probe halved, because cards stopped being evicted and re-adopted. Budget evictions went to 0 after 10-05.
- **One day of 17.8 TB:** on 10-05 a schema statement at deploy time switched off the cheap zero-confirm for every older token. The unfloored probe read 10.9 TB that day (§2.2, defect D1).

**Requirements (`redesign/DECISIONS.md`):**
- C1: correctness is non-negotiable.
- C5: restarts, duplicates, phantoms and repairs are handled without full rebuilds.
- C7: never present partial history as complete.
- C2/C4: optimize the work, not the SQL; no new table unless justified.
- Decision 12 (in force): cohorts are a stored fact, computed once, and unknown never passes a bot cap.

Decision 5 (quote-asset pool history) was **skipped** by Anand, so nothing here assumes "live-only". Workload-map questions 7 (`CH_ZERO_AUTHORITATIVE`) and 9 (re-probe after every deploy) are answered from evidence in §5.2 and §5.3.

---

## 2. Live metrics (MEASURED)

### 2.1 Cost table per statement (standard window, `01-cost-per-hash-24h.txt`, `20-…`)

| Arm (hash) | Table | Calls | TB | Rows/call | p50 / p95 / p99 ms | Killed | Parts avg (p95) | Partitions avg (max) | Zero-row share |
|---|---|---:|---:|---:|---|---:|---|---|---:|
| Pool probe `609493496697812899` | trades | 1,503 | 4.085 | 43.5 M | 2,836 / 5,001 / 5,015 | 495 | 158 (381) | 54 (151) | 0 |
| Pool probe, no bound `16389557400168765737` | trades | 7 | 0.006 | 17.5 M | 629 / 2,627 | 0 | 238 | 111 | 0 |
| Unfloored mint probe `6421796252461947740` | trades | 1,363 | 1.286 | 17.8 M | 1,052 / 1,678 / 2,909 | 4 | 237 (254) | 112 (132) | 0 |
| Floored probe / zero-confirm `15163968441040966627` | trades | 33,053 | 0.000 | 270 | 4 / 7 / 14 | 0 | 0 | 0 (2) | 0 |
| Cohort `have_from` (earliest-trade + launch probe) `18155510452545523578` | coverage | 29,060 | 0.076 | 48 k | 6 / 27 / 49 | 0 | 7.6 | 1 | 0.46 |
| `prior_coverage` `12984914113831991533` | coverage | 11,845 | 0.032 | 48.7 k | 6 / 17 / 36 | 0 | 7.9 | 1 | 0 |
| `terminal_completeness` `9357563112033748167` | coverage | 271,837 | 0.727 | 48.7 k | 4 / 8 / 14 | 0 | 7.5 | 1 | **0.727** |
| Rollup coverage `16343612425245415784` (`mint_daily_counters`) | mint_daily | 97,926 | 0.991 | 187 k | 17 / 40 / 91 | 5 | 45 (49) | 18 | 0 |
| Cohort birth unfloored `2047730818414740887` (shape `cohort_birth`) | trades | 2,325 | 2.195 | 17.8 M | | | | | |

The other `mint_daily_counters` hashes (counters 42,160 calls / 0.45 TB, earliest_slot 13,497 / 0.13 TB, earliest_floor 3,797 / 0.06 TB) belong to issue 1 and Decision 12. They are not counted here.

### 2.2 Trend by day (`02-…`, `03-…`)

| Day | Pool calls / TB / killed | Unfloored calls / TB | Zero-confirm | Cohort `have_from` | `prior_coverage` | `terminal_completeness` |
|---|---|---|---:|---:|---:|---:|
| 10-02 | 725 / 1.75 / 157 | 501 / 0.45 | 16,506 | 4,192 | 3,150 | 129,070 |
| 10-03 | 1,489 / 3.81 / 344 | 972 / 0.88 | 22,833 | 7,081 | 5,673 | 272,064 |
| 10-04 | 2,128 / 6.06 / 498 | 748 / 0.69 | 14,819 | 8,751 | 6,134 | 228,005 |
| **10-05** | 2,509 / 6.81 / 734 | **11,730 / 10.91** | **6,277** | 21,454 | 9,417 | 237,410 |
| 10-06 | 1,628 / 4.54 / 551 | 1,260 / 1.19 | 31,487 | 29,399 | 12,130 | 267,676 |

**Why the numbers moved (MEASURED unless marked):**

1. **The 10-05 spike (10.9 TB) is defect D1.**
   - At the `af9b3b44b` boot (10-05 08:24:03-04) the indexer ran `CREATE MATERIALIZED VIEW IF NOT EXISTS pulse.mint_daily_mv` and then `ALTER TABLE pulse.mint_daily_mv MODIFY QUERY` (`13-…`). That moved the view's `metadata_modification_time` to 10-05.
   - The zero rule derives its "last day the rollup does not provably hold" from that timestamp (`mint_daily.rs:2542`, `:2588`). The result: every day 08-14..10-05 counts as uncovered, and the floor becomes 20261005.
   - From 08:24 to midnight, every rollup "zero" lost its cheap floored confirm and ran the unfloored scan instead. Hourly: zero-confirm 0, unfloored up to 1,429/h; the `by_design` label went from ~4/h to ~1,356/h (`12-…`).
   - After midnight, tokens born 10-06 are past the floor, so the cheap path came back. **Every token born on or before 10-05 is still blocked, permanently** (~219 unfloored probes/day now).
   - Why the MODIFY ran at that boot and not at the 10-04 or 10-06 boots is UNKNOWN (U6).
2. **Pool probe halved (2,936 → 1,503 calls).**
   - Adoption-time walk requests fell: 847 in the 24 h to 10-05 07:00, then 196, then 58 (`26-…`).
   - Card budget evictions went from 65,000-75,000/day to **0** after `af9b3b44b`. Emergency evictions went 177,000 (10-04/05) → 3,600 → 140.
   - Fewer evictions mean fewer re-adoptions, so fewer probes. Which code change stopped budget evictions is UNKNOWN (U7). This is a side effect, not a fix: the probe per adoption is unchanged.
3. **Calls doubled.**
   - The cohort `have_from` read tripled: `probe_launch_window` / `earliest_held_slot` are new in `af9b3b44b` (`cohort_backfill.rs:1989`, `:2049`; absent at `c26c8d420`).
   - `prior_coverage` doubled.
   - Zero-confirm doubled: 34,837 rollup zeros/day (`23-…`).
   - Coverage rows written rose from 48,000 to 55,000 a day (`15-…`).

### 2.3 Outcome counters (Prometheus, `10-…`, `11-…`, `23-…`)

**Quote-asset walk:**
- 7 days: `walk_requested` 2,073, `walk_held_no_decoder` 522, `walk_held_no_primary` 70; **`walk_pool_address` 0, `walk_pool_birth_reached` 0**.
- 24 h: requested 59, no decoder 73.
- `fill_written` 45,474 a day: the live and repair fills for these cards still land.

**Zero shadow** (`st_indexer_rollup_shadow_total{check="zero_vs_raw"}`; it samples 1 % of would-serve zeros, max 200/day): 198 agree / **0 disagree** in 7 days; 283 / 0 over the retained range. `st_indexer_rollup_zero_disagreements_total` = 0 on every pod. Guard `zero_authoritative` not tripped.

**Coverage reads:**
- Rollup answers per day: served 62,815, zero with flag off 34,837.
- Raw-read bounds: zero_confirm 33,562, unanchored 1,152, lifecycle_rollup 1,122, lifecycle 381, by_design 219.
- Birth probe: by_design 2,321 and **zero_confirm 0**, so not one cohort birth scan qualified for the cheap path.

**Rooms** (`16-…`):

| Measure | Value |
|---|---|
| Active rooms | avg 1,984 (cap 2,000) |
| Viewers | avg 11.2 (max 17) |
| Rooms created | 80,869/day |
| LRU evictions | 78,885/day |
| Status frames pushed | 163,342/day |
| Terminal HTTP `/status` | 448/day |
| Terminal HTTP `/open` | 228/day |

### 2.4 Who the completeness reads are for (`17-…`, `19-…`)

- 271,837 calls over 77,076 distinct mints: 3.5 calls per mint, p99 14.
- 38,746 mints never had a row; they account for 183,408 calls (67 %).
- Split by token age:

| | Mints | Calls | Age at first ask |
|---|---:|---:|---|
| Created since 09-29, **no coverage row** (born live) | 35,726 | 173,459 | 0.2 h |
| Created since 09-29, row exists | 32,336 | 47,126 | 1.2 h |
| Older, no row | 3,020 | 9,949 | |
| Older, row exists | 5,994 | 41,303 | |

For the born-live tokens the card already says "history complete" (`registry/mod.rs` from_create; HTTP `/status` answers `adoption: complete`). The lane keeps reading them because its "complete" memo is keyed on the coverage row, not the card (§3.4).

---

## 3. How it works today (MEASURED, code at `f123c8b45`, lines in `30-code-references.txt`)

### 3.1 What a coverage row is

`pulse.coverage`:
- Engine `ReplacingMergeTree(updated_at) ORDER BY mint`; no partition, no TTL; 2.76 M rows, 2.56 M mints, 167 MiB (`14-…`).
- A row says: "the trade backfill probed this mint; `pulse.trades` held rows from `have_from` to `have_to`; `reached_birth = 1` means the oldest row is within 150 slots of the anchored create".
- **Only one producer:** `trade_backfill.rs:7802` `enqueue_coverage`, which sends `WriterEvent::CoverageDurable` with a commit acknowledgement. No other crate, tool or SQL file inserts into it (grep at `f123c8b45`).
- `pulse.trades` has a move-to-cold TTL only, no delete, so `have_from` never moves later by itself. The code comments that mention a "30-day trades TTL" are stale (D6).

### 3.2 The coverage sweep (legacy scheduler, the live one)

- **Inputs:** every 30 s the sweep builds a visible set: 120 rows each of final-stretch, migrated and new, plus terminal interest, drained Redis pending requests, and fresh requests such as adoption.
- **Skips:** mints with an in-flight heal, mints settled in the last 24 h (`settled` map in RAM, `SETTLED_TTL_SECS`), and mints probed in the last 300 s.
- **Per remaining mint, up to 80 per sweep:**
  1. `coverage_durable` → `coverage_query` (`:2144`):
     - Read the rollup (`mint_daily.rs:2839`, 187 k rows/call because `mint_daily` is month-partitioned: issue 1 §5.4).
     - Served → done.
     - Zero, flag off → if the mint is anchored and born after the floor day, run a floored confirm (270 rows). An empty confirm answers.
     - Otherwise run the **unfloored raw probe** (17.8 M rows). Durable probes never floor, because `have_from` must describe real rows.
  2. For quote-asset cards only: `pool_probe_for` → `pool_coverage_and_venue` (43.5 M rows) + `prior_coverage`.
  3. `history_decision`:
     - Walk → takes the single in-flight slot (`TRADE_BACKFILL_MAX_INFLIGHT=1`).
     - PoolWalk → same slot.
     - CoverageOnly → writes or refreshes the coverage row after the writer acknowledges it, then settles the mint for 24 h.
- **Restart behaviour:** `settled`, `probed` and the probe-failure ledger are all in RAM. Every rollout (about 10 in 6 days, `kubectl get rs`) re-probes every visible mint. That is workload-map question 9: an accident of where the map lives, not a requirement. §5.3 makes it free instead of persisting it.
- **Leadership:** the sweep and the status lane are spawned after the leader lock is won (`st-indexerd.rs:22562-22892` before `:24093`, `:25316`; INFERRED leader-only). Production runs 1 replica with RollingUpdate, so a surge pod waits as standby.

**Who the unfloored probe is for** (`28-…`): 1,308 mints.
- 1,243 first traded on or after 10-06; 65 have no trades yet; **0 have older history**.
- 1,035 have **no create row** at all, though 965 end in `pump`. So they are unanchored, and the floor cannot apply. Why so many young tokens have no create row is UNKNOWN (U8).
- 178 have a create row on or before 10-05 and are blocked by D1.

### 3.3 The pool probe

**Trigger:**
- A trade arrives on a known quote asset's pool (mSOL, JitoSOL, WEN, PEAQ, xStocks and similar) whose card is not in the registry.
- The card is adopted, which sends a walk request on the fresh channel. That clears any `settled` stamp.
- The sweep probes it.

**Decision** (`:9964-9990`): PoolWalk if `cov.cnt > 0 && decodable && pool_history_missing`.
- `pool_history_missing` is true whenever no birth is proven.
- 174 of the 255 probed mints have coverage `birth_slot = 0` and only 37 have a provable birth (`27-…`). So for decodable venues the answer is "walk" nearly every time, and the same every time: 314 pairs, p50 3 calls each (`25-…`).

**Why no walk ever starts** (MEASURED code, INFERRED in effect):
- At `:12088` a PoolWalk decision meets `progress.len() >= max_inflight` and the code `continue`s **before** the `walk_pool_address` counter.
- With one slot, shared by every mint walk and every CoverageOnly entry waiting for its acknowledgement (~50,000 rows a day), the slot is practically never free at that moment.
- The mint is not settled, so it is probed again on its next appearance. No metric shows slot occupancy (U2).

**Failure path:**
- A failed or killed pool read returns `Err` → `continue` with only the 300 s `probed` stamp.
- The exponential failure ledger (`coverage_gated`, `:2033`) covers the mint probe, not the pool read.
- 68 pairs never answered in 24 h: 382 calls, 1.86 TB (`25-…`).

**If a walk did start:** up to 30,000 Helius credits per card per day (`quote_asset_backfill.rs:248`).

**What the product actually holds for these cards today:**
- Everything stored since first sighting (median first stored day 09-06, Decision 5 evidence), plus live and repair fills (45,000 a day).
- No pre-sighting history has ever been delivered.
- **Bots cannot enter these cards** (adoption sets `seen_create = false`, `migration_witnessed = false`).
- About 36 user chart-history loads a day (Decision 5 evidence, 7 days).

### 3.4 Terminal completeness

**Push lane** (`terminal/resync.rs:764-833`):
- Every 5 s, up to 32 mints from `rooms.mints()`: all live rooms, with or without a viewer. Rooms are pre-warmed (cap 2,000, `prewarm.rs`) and churn about 40 times a day.
- A mint whose remembered verdict is `complete` is never re-read. Any other mint is read (`completeness.rs:124`, a new HTTP client per call) and pushed only if the facts changed.
- The memo is dropped when the room closes, so each new room is one read plus one frame.

**The push and HTTP answers disagree (defect D2):**
- The pushed frame computes `adoption = classify_adoption(true, status.is_complete(), Some(cov.reached_birth))` (`resync.rs:835-845`). The card's `history_complete` flag is not used.
- HTTP `/status` and `/open` compute `classify_adoption(card present, card.history_complete, cov.reached_birth)` (`http_server.rs:4770-4800`).

| Token | Push says | HTTP says | Frontend (`trenchers_fe` 530aa5908) |
|---|---|---|---|
| Born live, no row | `partial`, birth_slot 0 | `complete` | push → "stalled" (renders nothing, watcher stops); HTTP → "complete" (no badge). Same pixels, different meaning |
| Adopted, card present, no row yet | `partial`, birth_slot 0 | `live_only` | push → **"stalled": hides a real "Preparing full history…" and stops the watcher**; HTTP → "preparing" |
| Row, not reached birth | `partial` | `partial` | same |
| Row reached birth | `complete` | `complete` | same |

**Who consumes the frames:**
- Only an opened terminal (`terminal-candle-coverage.ts`). It always seeds from `/open` or `/status`, then listens for pushes with a 15 s safety poll.
- Room frames go out by Redis PUBLISH, which keeps nothing (`resync.rs:262-317`). A frame for a room nobody is subscribed to reaches nobody.
- No bot or trading path reads completeness.

### 3.5 Cohort reads that touch coverage

**`earliest_trade_slot`** (`cohort_backfill.rs:1696`). It runs only when the token has no create row. In order:
1. Coverage `have_from`.
2. Rollup `earliest_slot`.
3. If the rollup zero is unproven and the mint is anchored, a floored confirm.
4. Otherwise the unfloored `min(slot)` scan, memoized 6 h, including a `None`.

In 24 h: 2,292 mints scanned, **zero-confirm 0** (all unanchored or born on or before the floor day), and only 40 found rows (`21-…`).

**`probe_launch_window`** (new in `af9b3b44b`): coverage `have_from`, then the rollup, never raw.

### 3.6 What the indexer already knows in memory (MEASURED / INFERRED)

- **Every coverage row it ever wrote** (sole writer, with acknowledgement). It keeps none of them: `last_cov_sent` lives only in the per-walk `MintProgress` while the walk lasts.
- **The card:** create slot and `creation_anchored`, `history_complete` (set at a live create, one-way), `seen_create`, `tx_count`, venue, primary pool (`quote_asset_backfill::pool_walk_target`).
- **Writer acknowledgements** for trade inserts (`TradeFlush`, durable acks). Issue 1 part C (branch `origin/feat/counters-exact`, not deployed) adds per-insert sequence numbers, an in-flight set per mint, and a boot bulk read of `mint_daily` that gives each card its durable base.
- **Rooms and their viewer counts** (`rt_room_viewers`, fed by ws interest, `ST_ROOM_INTEREST_WS=1`).

---

## 4. What must stay exact (invariants)

| # | Invariant | Consumer if wrong |
|---|---|---|
| I1 | A coverage row's `have_from`/`have_to` describe real `pulse.trades` rows, read unfloored or from an equivalent exact source; `reached_birth` never claims a birth the store does not hold, never regresses on a proven birth (`monotonic_reached_birth`), and is never derived from an unanchored create | cohorts (sniper/bundler window), chart depth, completeness badge |
| I2 | A "no history missing" decision is never made on partial knowledge; a false "missing" costs at most a redundant walk | counters, charts, cohorts silently short (C7) |
| I3 | A zero answer ("this token has no stored trades") is given only when no row exists, **including rows still in the writer's batch or held by a gate** | coverage row with `have_from = 0`, a cohort memoized as "no trades" for 6 h |
| I4 | "Complete history" is shown only when it is true; "preparing" is shown only when completion can still arrive (C7) | the chart badge, the first-paint refresh |
| I5 | Pool-walk behaviour for quote-asset cards stays what it is unless the product decides otherwise (Decision 5 skipped) | Helius credits, chart history of those cards |
| I6 | All of the above hold across restart, leader handover, repair writes (gap heal, chain catch-up), and out-of-band writers (the `unpriced_reprice` tool, one-shot backfills) | |

---

## 5. Options researched and ranked

### 5.1 Pool probe: 4.09 TB, 495 kills, buys nothing

| # | Option | Correctness | Reads/day | Reuses | Verdict |
|---|---|---|---:|---|---|
| **A** | **Probe only when a walk could start.** Before any read, check in memory: mode `primary_pool`, a free in-flight slot, the primary pool's venue decodable (registry), no proven birth (from the coverage map, §5.4). If any check fails, skip without settling, exactly as today's `continue`. Put the pool read in the same failure ledger as the mint probe | Identical decisions: today a PoolWalk that meets a busy slot is dropped, and A drops it before paying. When a slot is free, the same read runs as today. Restart: nothing persisted, so nothing to go stale | ~0 while the slot is busy; one read per walk actually started | `coverage_gated` ledger, registry pool info, coverage map | **1 (PROPOSED)** |
| B | Remove the pool walk and probe (Decision 5 proposal, live-only) | Matches today's delivered product exactly (0 walks ever) | 0 | | Needs Anand: Decision 5 was skipped. Do it only on his answer |
| C | Memoize per (mint, pool) in RAM, invalidated by writer acks for that pool | Exact per process; re-pays ~255 reads (~1 TB) per boot; the 68 never-answering pairs still time out | ~300 per boot | | Inferior to A |
| D | Make the walk actually run (its own slot and credit budget) | Changes the product (spends up to ~16 M credits/day across ~540 cards, ESTIMATE) | 1 per walk | | Only if the Decision 5 answer is "deep history wanted" |
| E | Keep it as it is | Same decisions | 1,500, 4 TB, 495 kills; growing with re-adoption | | Rejected |

Why A is safe even though it keeps the walk alive: it never decides anything differently from today. It only stops paying for decisions that are thrown away. If Anand later answers Decision 5 with "live-only", B deletes the code. If he answers "deep", D gives the walk a slot, and A's gate then lets the read run once per walk.

### 5.2 Zero answers, the unfloored probe and the cohort birth scan (3.5 TB): `CH_ZERO_AUTHORITATIVE` (question 7)

**Correction of the earlier verdict (MEASURED):**
- Workload-map §3C and Decision 12 said these scans run "because `CH_ZERO_AUTHORITATIVE=0`".
- They do not. Of 1,363 unfloored probes, 1,152 are **unanchored** mints and 219 are anchored mints blocked by D1. The cohort birth scan qualified for the floored path **0** times (`23-…`).
- `zero_authority` (`mint_daily.rs:2633`) refuses an unanchored mint, or one born on or before the floor day, **whatever the flag says**.
- Turning the flag on today therefore removes only the ~33,000 floored confirms (~0 bytes) and saves ~0 TB.

**Is turning it on safe?** Yes for what it covers:
- 283 of 283 sampled zeros agreed over the retained range (198 / 0 in 7 days).
- The disagreement counter is 0.
- The "113 cases" were explained (next block).

But on its own it is pointless.

**The 113 cases explained (`22-…`, `21-…`):**
- In the 10-04 window, 114 cohort birth scans found trades for a token whose rollup had just said zero.
- **All 114** are tokens whose earliest stored trade is the very trade that made them visible: earliest stored slot = the launch-window slot read seconds later, first trading day = the scan day.
- The same holds for 40 of 2,292 in the standard window (38 tokens with 1 to 3 trades).
- They are **first-trade races**: the rollup was read before that trade was committed, or while it was still in the writer's 5 s batch, and the raw scan ran after.
- They are not rollup errors, and no older history was missed.
- The same mechanism means a scan that also runs before the commit returns "no trades" and is **memoized for 6 h** (`cohort_backfill.rs:1657`; D5, INFERRED hazard, size UNKNOWN U5).

**What actually decides a zero exactly.** A token has no stored trades exactly when both hold:
- (a) the rollup holds every day (no uncovered day); and
- (b) no row for that token is in flight: not in the writer's batch, not in an insert in progress, not held by a confirmation gate.

The anchor and the 30 s age window are stand-ins for (b): "a born-old token can't have rows in flight". The indexer can answer (b) directly. Every trade row goes through its one writer queue (`persistence/clickhouse.rs`), and issue 1 part C already records per-mint in-flight sequence numbers.

| # | Option | Correctness | Saves | Verdict |
|---|---|---|---|---|
| **Z1** | **Fix the day-coverage floor (D1).** Derive "days the rollup provably holds" from durable facts: the view's first creation (persisted once, e.g. in the existing ledger as a sentinel row) plus the ledger plus the fold-confirm screen that already gates every view-owned day. A `MODIFY QUERY` changes what future inserts fold; it opens no hole (INFERRED, ClickHouse semantics; X3 verifies) | Same rule, with true inputs. Today's floor is 20261005; the true floor is 0, because the ledger holds 08-07..08-13 and every later day is view-owned and fold-confirmed (`13-…`) | the 219/day blocked-anchored probes (~0.2 TB/day), and on every future deploy that re-runs the MODIFY, the 10 TB day; **unparks issue 1's `uncovered_history` cards** | **1 (PROPOSED), do first** |
| **Z2** | **Replace anchor + age with "no row in flight" from the writer** (any token, anchored or not), under the existing shadow and trip budget; then enable `CH_ZERO_AUTHORITATIVE` with the new rule | Exact by construction once Z1 holds: rollup complete per day plus nothing in flight. The race cases are exactly the in-flight case. With issue 3's gate on, held rows count as in flight | unfloored probe 1.29 TB, cohort birth scan 2.20 TB, 33,000 confirms; removes the 6 h wrong-`None` hazard | **2 (PROPOSED)**, after Z1 and part C's in-flight tracking |
| Z3 | Turn `CH_ZERO_AUTHORITATIVE=1` as it is | Safe (shadow clean) | ~0 TB | Harmless, but not the fix; skip |
| Z4 | Anchor more tokens (find why 1,035 young `pump` tokens a day have no create row, U8) | Correct, if it is a create-ingest gap | part of the unfloored probe | Investigate as a possible upstream defect; not needed once Z2 lands |

### 5.3 Durable bounds for the sweep (rollup coverage arm 0.99 TB, plus re-probe after every deploy)

| # | Option | Correctness across restart / handover / repairs | Reads/day | Verdict |
|---|---|---|---:|---|
| **S1** | **Card durable bounds in memory.** Extend issue 1 part C's exact card (boot bulk base from `mint_daily` + committed deltas from writer acks + in-flight overlay) with `min_slot`/`max_slot` next to the count it already keeps. The coverage probe answers from the card; the rollup point read runs only for a card part C cannot make exact (parked), and parks without querying | Exactly part C's guarantee. Repair writes go through the writer and arrive as committed deltas. Out-of-band writers are corrected through part C's `note_rollup_rewrite` path. Restart: the boot bulk read rebuilds every card in 16 reads, so re-probing after a deploy costs nothing. **This dissolves question 9** | ~0 (16 bulk reads per boot) | **1 (PROPOSED)**, depends on part C shipping (its read-storm fix `cardfix2` is pending) |
| S2 | Persist the `settled` map (Redis or a table) | Survives restart; a second store to keep consistent | still pays the first probe per mint per 24 h | Not needed if S1 lands |
| S3 | Table organization only (issue 1 §5.4: `mint_daily` without month partitions or with small granules, 187 k → ~8 k rows per point read, ESTIMATE) | Unchanged | 0.99 → ~0.05 TB | **Interim, and needed anyway** for the parked cards and the other `mint_daily` reads (schema step) |
| S4 | Keep | Correct | 0.99 TB | Rejected |

### 5.4 Coverage-row reads (`terminal_completeness` 0.73 TB, `prior_coverage`, cohort `have_from`, launch probe: ~0.84 TB, ~313,000 calls)

| # | Option | Restart | Leader handover | Repair writes | Reads/day | Verdict |
|---|---|---|---|---|---:|---|
| **M1** | **Coverage map in the indexer:** `mint → newest (birth_slot, have_from, have_to, reached_birth, updated_at)`, written on the writer's `CoverageDurable` acknowledgement (sole producer, MEASURED); a miss reads through once and caches the answer, **including "no row"** (exact, because only this process writes rows and it updates the map when it does); bounded LRU (an evicted entry re-reads) | Empty map → one read per mint, the same answer as today | The new leader re-reads entries it cached during the old leader's step-down drain window once, after the drain bound, so a late flush from the old leader is picked up | Repairs write trades, not coverage rows. A row written out of band is impossible today (grep); if a tool ever writes one, it must go through the writer | one per distinct mint per process: ≤ ~77,000 on a full-churn day (~0.2 TB) | **1 (PROPOSED)** |
| **M2** | **Status lane only for rooms with a viewer**, and an immediate read when a viewer joins | A pushed frame for a viewerless room reaches nobody (PUBLISH, no retention) and the frontend seeds every open from `/open` or `/status`, so nobody can observe the difference. **Not a product decision (answers workload-map question 6)** | | | with M1: ~0 | **1 (PROPOSED)**, together with M1 |
| **M3** | **One verdict for push and HTTP:** the pushed frame uses the card flag exactly as `/status` (fixes D2); a born-live token is `complete` and stops being re-read | | | | removes the 173,000 calls/day on born-live tokens even without M1 | **1 (PROPOSED)** |
| M4 | Redis mirror of the map | Survives restart; shared | Shared | | ~0 | Not needed: a miss costs 4 ms once |
| M5 | Bulk-load the whole table at boot (2.76 M rows) | | | | 1 read per boot | Rejected: ~300 MB of indexer RAM (ESTIMATE) on a pod near its limit, for answers mostly never asked |

`prior_coverage` and the cohort `have_from` reads take their answer from M1 too: it is the same row the indexer wrote.

### 5.5 Why not a new table or a new column

Every option reuses something that exists:
- writer acknowledgements;
- the card;
- the rollup;
- the backfill ledger, for one sentinel row in Z1, and only if a durable view-creation day is chosen over recomputing it;
- the room viewer counts.

Nothing needs a new ClickHouse table (C4).

---

## 6. The plan, in phases (PROPOSED)

Each phase lists change, proof, validation, rollback and dependencies. Every behaviour change is behind its own flag, default off.

### Phase 0 · Observe (measurement only)

**Change:** new counters, no behaviour change.
- `trade_backfill_pool_walk_slot_busy_total`: the PoolWalk decisions dropped at `:12088` (U2).
- Pool-read failures by outcome.
- `coverage_map_shadow_total{agree|disagree}`: build the map from acknowledgements, compare it with every ClickHouse completeness read, and serve nothing from it.
- Zero rule Z2 in shadow: `zero_rule_shadow_total{would_serve, raw_agrees}`, sampled like today's shadow, plus a full count of would-serve zeros.
- Status-lane reads by `viewed` / `unviewed`.
- Push-vs-HTTP adoption disagreement count.
- The 6 h scan memo: count `None` results whose mint has a trade in flight (U5).

**Proof:**
- `slot_busy` ≈ the number of PoolWalk decisions, and `walk_pool_address` stays 0.
- Map shadow 100 % agree over 7 days, including one rollout.
- Z2 shadow: every disagreement is attributable to an in-flight row; 0 otherwise.

**Rollback:** none needed. **Depends on:** nothing.

### Phase 1 · Fix the day-coverage floor (Z1, defect D1)

**Change:** the floor comes from the view's first-creation day, the ledger and the fold-confirm screen, not `metadata_modification_time`. Experiment X3 first.

**Proof:**
- `ch_raw_read{shape="coverage",bound="by_design"}` falls from ~219/day to the confirm-non-empty residue.
- `zero_confirm` rises accordingly.
- On staging, issue 1's `uncovered_history` parking falls.

**Validation:**
- On the testing cluster, run `MODIFY QUERY` on the view and check the floor does not move.
- Compare per-day fold ratios for 08-14..10-05 with raw dedup counts (the fold-confirm already does this).

**Rollback:** flag back to the metadata day. **Timing:** before or with #3216's production deploy, because 0141 re-runs `MODIFY QUERY` (§12 R-0141). **Depends on:** coordinate with issue 1, which has the same function on `feat/counters-exact` (`mint_daily.rs:3340`). Fix it once, in the shared code.

### Phase 2 · Coverage map + viewed-only lane + one verdict (M1, M2, M3)

**Change:** M1, M2, M3. HTTP `/status`, the push lane, `prior_coverage`, cohort `have_from` and the launch probe read the map.

**Proof:**
- `terminal_completeness` calls fall from ~272,000 to ≲ 1,000/day.
- The coverage-row point reads fall from ~41,000 to the miss count.
- Map shadow stays at 100 %.
- Status frames fall from 163,000/day to viewed rooms only.
- No change in `/status` answers (diff the shadow against HTTP for the same mints).

**Validation:**
- Lab or testing cluster: restart mid-walk; leader handover with a coverage row written in the drain window.
- Check the badge states on the four cases in §3.4.

**Rollback:** flags, which fall back to the ClickHouse read. **Depends on:** nothing. Can run in parallel with phase 1.

### Phase 3 · Pool probe gate (A) + failure ledger

**Change:** A, using M1 for the proven-birth check.

**Proof:**
- Pool probe calls fall from ~1,500 to ~0/day; its kills fall from ~495 to 0.
- `walk_requested`, `held_no_decoder` and `held_no_primary` stay unchanged.
- `walk_pool_address` is unchanged (0) unless a slot is free, in which case a walk starts exactly as it could today.

**Rollback:** flag. **Depends on:** phase 2 (or keep the `prior_coverage` read). Decision 5 decides what follows (B or D).

### Phase 4 · Exact zero (Z2), then `CH_ZERO_AUTHORITATIVE`

**Change:** the zero rule becomes "day coverage complete (phase 1) + no row of this mint in flight in the writer or the issue-3 gate". Shadow for ≥ 7 days with the existing trip budget (3/day). Then serve.

**Proof:**
- The unfloored probe falls from ~1,360 to ~0/day.
- The cohort birth scan falls from ~2,300 to only tokens whose zero is not provable.
- Zero-confirm falls from ~33,000 to ~0.
- Shadow 0 disagreements; trip guard never fires.
- Coverage rows with `have_from = 0` but trades present: 0 (bounded check per day).

**Rollback:** flag (and the trip guard self-disables in-process).

**Depends on:**
- Phase 1.
- Issue 1 part C's in-flight sequence tracking (or an equivalent per-mint pending counter in the writer).
- With issue 3's gate on, gate-held rows must count as in flight (otherwise a held first trade reads as "no trades").
- Phantom rows do not affect zero answers: they are folded into both the raw table and the rollup at insert.

### Phase 5 · Sweep bounds from the card (S1); S3 in the schema step

**Change:** S1 on top of issue 1 part C.

**Proof:**
- The `mint_daily_counters` coverage read falls from ~98,000 to the parked-card residue.
- A deploy causes no re-probe burst: hourly coverage-lookup calls flat across a rollout (compare `24-…`).

**Rollback:** flag. **Depends on:** part C in production, with its read-storm fix. S3 belongs to the schema redesign (issue 1 §5.4).

```text
Phase 0 ──┬─► Phase 1 (floor fix, shared with issue 1) ──► Phase 4 (exact zero; needs part C in-flight + issue 3 gate awareness)
          ├─► Phase 2 (coverage map, viewed-only, one verdict) ──► Phase 3 (pool gate) ──► Decision 5 → B or D
          └─────────────────────────────────────────────────────► Phase 5 (card bounds, after issue 1 part C)
```

---

## 7. Expected effect (ESTIMATE from measured rates)

| Arm | Today (calls / TB / killed per day) | After | Phase |
|---|---|---|---|
| Pool probe | 1,503 / 4.09 / 495 | ~0 / ~0 / 0 | 3 |
| Cohort birth scan (unfloored) | 2,325 / 2.20 / 0 | ≲ 100 / ≲ 0.1 | 4 |
| Unfloored mint probe | 1,363 / 1.29 / 4 | ≲ 50 / ≲ 0.05 | 1 + 4 |
| Rollup coverage read | 97,926 / 0.99 / 5 | parked cards only; ≲ 0.05 with S3 | 5 (+ schema) |
| `terminal_completeness` | 271,837 / 0.73 / 0 | ≲ 1,000 / ~0 | 2 |
| Coverage-row point reads | 40,905 / 0.11 | misses only | 2 |
| Zero-confirm | 33,053 / ~0 | ~0 | 4 |
| **Total** | **~449,000 / ~9.4 TB / ~504** | **≲ 0.2 TB / ~0 kills** | |
| Status frames | 163,000 (to nobody, mostly) | viewed rooms only | 2 |
| Re-probe burst per deploy | every visible mint | none | 5 |
| Badge correctness | push hides "preparing" for adopted tokens | push = HTTP | 2 |

---

## 8. Unknowns and the experiment that settles each

| # | Unknown | Checked so far | How to settle |
|---|---|---|---|
| U1 | Whether a coverage row is ever written outside the writer | grep at `f123c8b45`: only `enqueue_coverage` (tests aside) | Phase 0 map shadow (any disagreement = an outside writer or a bug) |
| U2 | How often a PoolWalk decision meets a busy slot (the exact reason no walk starts) | code path + 0 `walk_pool_address` in 8 days; Loki unavailable (MCP auth) | Phase 0 `slot_busy` counter; or Loki `"walks its primary pool"` = 0 lines |
| U3 | Whether `MODIFY QUERY` on the rollup view can drop or double-fold inserts racing it (Z1's premise) | ClickHouse semantics only (INFERRED) | X3: testing cluster, insert at a high rate while running `MODIFY QUERY`, then compare raw dedup vs rollup |
| U4 | Leader handover drain bound for late coverage flushes | step-down drain exists (`st-indexerd.rs:5744`); value not read | read the constant; phase 2 handover test |
| U5 | How often the cohort scan memoizes a wrong `None` (first trade in flight) | 40 hits/day found rows; misses are invisible | Phase 0 counter; or a bounded daily check of memoized-`None` mints against `mint_daily` |
| U6 | Why the view's MODIFY ran at the `af9b3b44b` boot but not at the 10-04 or 10-06 boots | query_log DDL since 10-02 (`13-…`) | read the boot migration runner at `af9b3b44b`; matters because each re-run re-creates D1 until phase 1 |
| U7 | Which change stopped card budget evictions after 10-05 (and so cut re-adoptions) | `card_evictions_total{reason}` per day (`26-…`) | diff registry eviction code `c26c8d420..af9b3b44b`; if eviction returns, pool reads return with it (phase 3 makes that harmless) |
| U8 | Why ~1,035 young tokens a day (mostly `…pump`) trade with no create row | `28-…` | sample 20 against the chain (`getSignaturesForAddress` of the mint, oldest); if creates are missed, that is a create-ingest defect for its own issue |
| U9 | Venue of the primary pool available in RAM (A's decodability check without the trades read) | `pool_walk_target` names the pool; venue source not read | read `quote_asset_backfill::pool_walk_target` and the pool registry; else keep one cached venue per pool |

**Experiments:**
- **X1:** phase 0 itself.
- **X2:** the phase 2 handover test.
- **X3:** U3.
- **X4:** a lab replay of a first-trade race: send a create plus first trade, probe during the writer's batch, and check the Z2 verdict.

---

## 9. Defects found (verified unless marked; to be filed in `architect/redesign/FINDINGS.md` when Anand says. Not filed here)

| # | Defect | Evidence |
|---|---|---|
| D1 | The rollup's day-coverage floor uses the view's `metadata_modification_time` (and issue 1's 0141 will re-trigger it at #3216's prod boot, §12 R-0141). One `MODIFY QUERY` (10-05 08:24) declared every day 08-14..10-05 uncovered: the floored zero-confirm switched off for every token born on or before 10-05, 10.9 TB of unfloored probes on 10-05 (~219/day since), and issue 1 part C parks every such card as `uncovered_history` | `13-…`, `03-…`, `12-…`; `mint_daily.rs:2542-2620`; branch `mint_daily.rs:3340` |
| D2 | The pushed status frame ignores the card's `history_complete`. Born-live tokens are pushed as `partial`/birth 0, and adopted live-only tokens as `partial`, which the frontend renders as "stalled": it hides a true "preparing" badge and stops the watcher. HTTP answers correctly | `resync.rs:835-845` vs `http_server.rs:4770-4800`; FE `pulse-candles.ts:157-200` |
| D3 | Pool reads have no failure backoff (68 pairs never answered: 1.86 TB/day) and run even when their only actionable outcome cannot be taken | `25-…`; `trade_backfill.rs:12047-12090`, `:5917` |
| D4 | The status lane reads ClickHouse for viewerless rooms, and re-reads born-live tokens forever because its "complete" memo ignores the card flag (173,000 calls/day) | `16-…`, `19-…`; `resync.rs:764-833` |
| D5 | INFERRED: the cohort earliest-trade scan memoizes `None` for 6 h even when it ran before the token's first trade was committed | `21-…`, `22-…`; `cohort_backfill.rs:1657`, `:1696` |
| D6 | Stale comments: "30-day trades TTL" (`cohort_backfill.rs` `rollup_confirm_after`, `trade_backfill.rs` `monotonic_reached_birth`); production `pulse.trades` only moves to cold at 60 days | `14-…` |

---

## 10. Product decisions (genuine, for Anand)

**P1 = Decision 5 (still skipped): do quote-asset cards (mSOL, JitoSOL, xStocks, ~255 a day probed) need trade history from before Trenchers first saw them?**
- Today none is delivered and none ever has been: 0 walks since the feature shipped on 09-30.
- Bots cannot enter these cards. Users load their chart history ~36 times a day.
- Phase 3 keeps exactly today's behaviour at ~0 cost, so this decision is no longer urgent.
- It only decides the end state: delete the walk code (live-only, the recommended answer) or build the walk properly with its own slot and credit budget (up to ~30,000 credits per card per day).

**Not product decisions** (settled by evidence here):
- **Question 6** (badge for unviewed rooms): frames to viewerless rooms reach nobody; the frontend seeds every open itself.
- **Question 7** (`CH_ZERO_AUTHORITATIVE`): safe, but saves ~0 as it stands; the gain needs Z1 + Z2.
- **Question 9** (re-probe after every deploy): an accident of in-RAM state; S1 makes it free.
- The coverage map, the floor fix, the push/HTTP unification.

---

## 11. Rules for working on this issue

- Correctness first (C1, C7). Never serve a zero, a "complete" or a "no history missing" that is not proven. A cache is allowed only where the indexer is the sole writer, or where a miss degrades to today's exact read.
- Do not ask Anand to choose an implementation that code, metrics or production can answer. Only §10 goes to him.
- **Production is read-only.**
  - ClickHouse: `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"` (or `evidence/04-coverage/chq.sh <file> < sql`).
  - No data-table read unless it is bounded, `EXPLAIN ESTIMATE` ran first, and it stays under 2 GB / 20 M rows.
  - `pulse.coverage` (167 MiB), `pulse.creates` (1.3 GiB) and `pulse.mint_daily` point reads by `mint` are cheap.
  - In `ops.ch_query_shapes_hourly`, never alias a column with its own name.
  - Prometheus: port-forward `svc/monitoring-kube-prometheus-prometheus` (namespace `monitoring`) to a local port, filter `namespace="trenchers"`, stop the port-forward after (`pq.sh`).
- **Code:** read-only at the deployed image tag (`kubectl … get deploy st-indexerd`; `f123c8b45` on 2026-10-07; check it, it changes) via `git -C /home/anand/TrenchersAI/solana-terminal show/grep`.
  - Never checkout, pull or modify that repo. Never run cargo.
  - Issue 1's branches (`origin/feat/counters-exact*`) and issue 3's (`feat/phantom-observe*`, `feat/confirm-all-tables`) are read-only from here. Changes to shared code (the zero floor) are coordinated with issue 1.
- **Frontend:** `trenchers_fe`, read-only; say which commit you read.
- **Keep this file current:** every new measurement goes into `evidence/04-coverage/` and this file in the same turn. Commit in `/home/anand/TrenchersAI/architect` without a Co-Authored-By Claude trailer, and only when asked.

---

## 12. History

- **2026-10-05, workload map §3C (A1 evidence):**
  - Verdicts: pool coverage FIX UPSTREAM (8.1 TB, 700 kills, walk never starts); unfloored probe FIX UPSTREAM "because `CH_ZERO_AUTHORITATIVE=0`"; completeness MOVE TO MEMORY.
  - The push/HTTP inconsistency was noted, but not verified.
- **2026-10-05/06, Decisions:** Decision 5 (quote-asset pool history) skipped by Anand. Decision 12 (cohorts) in force; it attributed `cohort_birth` raw probes to the zero flag.
- **2026-10-07, this issue:**
  - **Corrected:** neither the unfloored probe nor the cohort birth scan is caused by the flag (they are unanchored or D1-blocked).
  - **The "113" explained:** first-trade races, not rollup errors.
  - **The 10-05 spike traced** to the view's `MODIFY QUERY` moving the coverage floor (D1, which also parks issue 1's cards).
  - **Push/HTTP inconsistency verified** (D2), with a user-visible effect on adopted tokens.
  - **Pool-probe halving traced** to the end of card budget evictions, not to any fix.
  - Plan in six phases (0-5).
- **2026-10-08 ~12:00 UTC, R-0141 HAPPENED (MEASURED, `33-d1-retrigger-2026-10-08.txt`, `32-…`):**
  - Production now runs `d40111e62` (promotion PR st#3237; ReplicaSets 10-08 10:10:31Z and 11:11:56Z). Flags live: `CH_MINT_DAILY_FP=1`, `CARD_COUNTERS_EXACT=1`, `ST_SLOT_STATUS=1`, `CH_CONFIRMED_GATE=1`, `CH_ZERO_AUTHORITATIVE=0`.
  - At 10:13:05 the boot ran `ALTER TABLE pulse.mint_daily_mv MODIFY QUERY` (0141) and created `pulse.mint_daily_gfee_mv` (issue 2). `mint_daily_mv.metadata_modification_time` = 2026-10-08 10:13:05. `zero_floor()` in `d40111e62` still reads it (`mint_daily.rs:2610`, `:2627`), so the floor is now 20261008.
  - Hourly (query_log): floored zero-confirm 959 (09:00) → 58 (10:00) → **0** (11:00); unfloored probe 40 → 98 → **297/h** (0.45 TB in 11:00 alone); raw-read `bound=by_design` 300 in the last hour (was ~9/h).
  - Issue 1 exact card: **396,728 cards parked `uncovered_history`**, 51,187 `zero_unproven`, 787 `distrusted`; only **1,372 `ready`** (Prometheus `st_indexer_card_counters_parked`, `_cards`, 11:57Z). Part C is exact for almost no existing token, exactly as predicted.
  - Expected course (INFERRED from the 10-05 precedent): high unfloored load until midnight UTC, then every token born on or before 10-08 stays on the unfloored path until phase 1 ships.
- **2026-10-07 (later), session re-brief (read-only, MEASURED):**
  - Deployed image re-checked: st-indexerd and st-api still `f123c8b45` (`kubectl get deploy`; latest ReplicaSet created 10-06 18:32:50Z). Code references in this file stay valid.
  - Issue 1 status relevant to phases 4 and 5: the card read-storm fix `cardfix2` (`865a6673c`) is merged into `origin/feat/counters-exact` at `b99a0bc2f`; PR st#3216 is OPEN, not merged, not in production. Part C's in-flight tracking and exact card are therefore not available to this issue yet. The shared `zero_floor()` (D1) is unchanged on that branch (`mint_daily.rs:3340`).
  - Issue 3: gate-every-table PR st#3221 (`f03ed8510`, base `feat/counters-exact`) OPEN; gate off in production.
  - **New risk R-0141 (MEASURED code + manifest, effect INFERRED; `31-issue1-0141-modify-query.txt`):** issue 1's migration 0141 runs `ALTER TABLE pulse.mint_daily_mv MODIFY QUERY` when `CH_MINT_DAILY_FP=1`, `CH_MINT_DAILY_MV=1` and a pinned `CH_MINT_DAILY_CUTOVER` (boundary guard permitting). Production already has `CH_MINT_DAILY_MV=1`, `CH_MINT_DAILY_CUTOVER=2026-08-07`, and #3216's manifest sets `CH_MINT_DAILY_FP=1`. The branch's `zero_floor()` still reads `metadata_modification_time` (`mint_daily.rs:2610`, `:2627` at `b99a0bc2f`). So the #3216 production boot will very likely move the floor to its deploy day (D1 again): for the rest of that day every rollup zero for an older token runs the unfloored probe (10-05 precedent: 10.9 TB, ESTIMATE of similar size), the ~219/day permanent residue grows to every token born up to the deploy day, and part C parks every card born on or before the deploy day as `uncovered_history`, so the exact card would be exact for almost no existing token in production. **Consequence for the plan:** phase 1 (Z1) should land before, or together with, #3216's production deploy, not after it.

---

## 13. Revised proposal 2026-10-08: rollup first (PROPOSED, after Anand's direction)

Anand: use the daily rollup the way issue 1 does, instead of building in-memory maps that need ClickHouse fallbacks anyway. Checked against the code and schema (MEASURED: `pulse.mint_daily` holds `min_slot`/`max_slot` per (mint, day), `32-…`):

**Rule:** `pulse.mint_daily` is the source of truth for "what history do we hold" (have_from = min `min_slot`, have_to = max `max_slot`, zero = no row). `pulse.trades` is never scanned to answer a coverage question. The indexer adds only what the rollup cannot know: "is a row for this token still on its way to the writer".

| Part | Change | Replaces | Built on |
|---|---|---|---|
| R1 floor fix (urgent) | days the rollup holds = view first-creation day + backfill ledger + fold-confirm, never `metadata_modification_time` | D1 | existing ledger, fold-confirm |
| R2 exact zero from the rollup | rollup zero is served only when (a) every day is covered (R1) and (b) a writer barrier taken after the question has committed every earlier row, with a per-mint check of the old-partition lane and of rows held by the confirmation gate; plus a guard: a token whose card shows live fills never gets a zero (falls back to today's read, counted, expected 0). Works for unanchored tokens too, so the anchor/age stand-ins go | unfloored probe 1.29 TB, cohort birth scan 2.20 TB, zero-confirm, D5 | `TradeFlush` barrier (exists, `32-…`), issue 3 gate control rows; not part C. The barrier must not force a flush per question (tiny parts): wait for the next natural flush, or one barrier per sweep |
| R3 one verdict + watched rooms only | push frame uses the card flag like `/status`; status lane only for rooms with a viewer, plus one read when a viewer joins | D2, D4; 272 k completeness calls | existing room viewer counts |
| R4 pool check only when a walk can start | move the busy-slot check before the read; failure back-off | D3; 4.09 TB, 495 kills | existing ledger. The rollup has no pool column, so it cannot answer this; Decision 5 decides delete vs build |
| R5 rollup layout (schema step, shared with issue 1 §5.4) | `mint_daily` without month partitions, small granules: ~187 k → ~8 k rows per point read (ESTIMATE) | rollup coverage arm 0.99 TB | step 5 |
| R6 (after issue 1 part C is healthy) | card's boot bulk read also carries min/max slot, so a deploy does not re-ask every token | re-probe after deploy | issue 1 part C |

Dropped from the 10-07 plan: M1 (in-memory coverage map) is not needed once R3 removes the unwatched and born-live reads; the remaining coverage-table point reads are ~0.11 TB/day at 4-6 ms. Z2's dependency on part C's per-insert sequence tracking is replaced by the writer barrier.

New unknowns: U10 whether the live path hands a trade to the writer before the card/visible set shows the token (if not, the card guard in R2 covers it; X4 checks it); U11 whether a mint-scoped barrier can see rows held by the confirmation gate at `d40111e62` (read `slot_gate.rs`).

Expected (ESTIMATE): ~9.4 TB/day → ~1.1 TB after R1-R4 (rollup arm 0.99 TB still on today's layout) → ~0.2 TB after R5; kills ~500 → ~0.

### 13.1 Build status (Anand 2026-10-08: "approving, do this end to end")

| Part | State |
|---|---|
| R1 floor fix | **Already built by issue 1's session:** st#3245 (`fix/counters-prod-followups`) MERGED into dev 2026-10-08 11:58:46Z. New module `mint_daily_mv_since.rs` persists the MV coverage start in the 0094 ledger (`~mint_daily_mv_since`), never moved by a same-cutover `MODIFY QUERY`; prod manifest seeds `CH_MINT_DAILY_MV_SINCE=20260813:137c0b37-f606-4a61-a6ad-5ea42071e769`. Verified (MEASURED 10-08): the uuid equals prod `system.tables.uuid` of `pulse.mint_daily_mv`; the backfill ledger holds every day through 20260813, so `zero_floor_day(20260807, 20260813, ledger)` = 0, i.e. the true floor. Not in production until dev → main promotion and deploy (Anand). Issue 4 does not rebuild it. |
| R2 exact zero from the rollup | **PR st#3250 open into dev** (branch `feat/coverage-zero-exact`, head `d8fe51826`), task CI green, Greptile 5/5 with 0 open findings; awaits code-owner review, not merged. Flag `CH_ZERO_EXACT=off|shadow|on`, default off, no manifest change. Rule: (a) days covered (`zero_floor()`; unanchored needs floor 0; blocked when tripped, floor unknown, or old-day write fold off), not during a cutover drain (`cutover::drained()`); (b) nothing in flight: parked PumpSwap fills incl. buckets being drained (new `take_bucket_in_transit`), then writer FIFO question `WriterEvent::MintTradesPending` (live batch, old-partition lane, confirmation gate held/released/awaiting finality; never flushes), then a per-mint insert-fence watch across a rollup re-read; (c) card `tx_count > 0` refuses the zero (`card_conflict`). On: zero/rows served without raw read, pending defers (no coverage row, no cohort memo). Shadow: decides after today's read and charges disagreements to the zero trip budget. Sites: `trade_backfill::coverage_query` (durable and scheduling) and `cohort_backfill::earliest_trade_slot`. U10: live path updates the card BEFORE handing the row to the writer (`bin/st-indexerd.rs:18037` vs `:18065`), closed by (c). U11: yes, the gate lives in the writer task and the question asks `WriterGate::holds_mint`. Next: Anand merges, then `CH_ZERO_EXACT=shadow` for 7 days (expect 0 `disagree`, 0 `card_conflict`), then `on`. Task CI scratch branch `ci/cov-zero` still to clean after merge. |
| R3 one verdict + watched rooms only | **PR st#3251 open into dev** (head `22b1ed784`, task CI green, Greptile 5/5, 0 open threads; not merged). Flags default OFF: `ST_STATUS_ONE_VERDICT` (push uses `adoption_verdict`, the `/status` rule; terminal memo keys on it, so born-live tokens are read once), `ST_STATUS_VIEWED_ONLY` (+ `ST_STATUS_VIEWED_REREAD_SECS`=30; viewed = room:interest viewer key or terminal interest; immediate read+push on a first socket viewer; refused while `ST_ROOM_INTEREST_WS` is off). Metrics `st_indexer_status_lane_reads_total{room}`, `_skipped_unviewed_total`, `_first_viewer_total`, `st_indexer_status_adoption_disagreements_total{push,http}` (D2 shadow while flag off). Prod input on (`ST_ROOM_INTEREST_WS=1`, `WS_ROOM_INTEREST_PUBLISH=1`, checked 10-08). No frontend change (`trenchers_fe` `4467d36aa`). Rollout: watch shadow, then ONE_VERDICT, then VIEWED_ONLY. |
| R4 pool check gate + back-off | **PR st#3248** (`fix/coverage-pool-probe-gate` → dev, head `f30417c47`), task CI green, Greptile 5/5 with 0 open; not merged. Flags default off: `TRADE_BACKFILL_POOL_PROBE_GATE` and `TRADE_BACKFILL_POOL_PROBE_BACKOFF`. Correction to option A: a busy slot alone does NOT allow skipping, because the same read also decides `CoverageOnly`, which settles without a slot. So the gate skips only when the decision is known to be `PoolWalk`: the same (mint, pool) was read in this process within 24 h under the same anchor (rows + decodable venue), a fresh `prior_coverage` shows no proven birth, and the writer proved at boot that every `pulse.trades` TTL rule is a move. U9: the venue is NOT in RAM (`quote_leg::last_primary` holds only the pool; `pool_topology` buffers and drains), so the gate remembers it from its own last read. The back-off is per (mint, pool) in its own ledger (300 s doubling to 2 h). Metrics: `st_indexer_trade_backfill_pool_walk_slot_busy_total{decided}` (counted with the flag off, answering U2), `_pool_probe_skipped_total{reason}`, `_pool_probe_gate_read_total{reason}`, `_pool_probe_failures_total{outcome}`. The deterministic scheduler cannot run (const false): it gets the back-off but not the gate. |
| R5 rollup layout | schema step (issue 1 §5.4), not built here |
| R6 card min/max slot | after issue 1 part C is healthy in prod |

**R4 correction (st#3248, 2026-10-08):** a busy slot alone is not a reason to skip the pool read, because the same read also decides `CoverageOnly` (writes the coverage row and settles the card for 24 h, no slot needed). The gate skips only when the decision is already known to be `PoolWalk` (slot busy + this process's own read of that (mint, pool) within 24 h found rows and a decodable venue + a fresh cheap `prior_coverage` read proves no birth + `pulse.trades` has no delete TTL). Revised ESTIMATE: about one pool read per pair per process per day instead of ~4.8, i.e. ~314 reads, ~0.85 TB/day (at ~2.7 GB per read) instead of 4.09 TB, plus the back-off on the 68 never-answering pairs; not ~0. Reaching ~0 needs Decision 5 = live-only (delete the walk). U9 answered: the pool venue is not held in RAM (`parsers/quote_leg.rs:404-436` stores pool and time only).

**R2 review note (st#3250 @ `d8fe51826`, read 2026-10-08):** U10 answered: the live path updates the card before the row reaches the writer (`bin/st-indexerd.rs:18037` `handle_trade` before `:18065` `send_trade_and_stamp`), so the card check is required, and R2 reads it last. U11 answered: the new `WriterEvent::MintTradesPending` is answered inside the writer task and calls `WriterGate::holds_mint` (`confirmed_gate.rs:787`), so gate-held rows count as in flight; it never flushes. Follow-up (not a correctness defect, same as today's racing `None`): on `Pending` the cohort lane returns `None` without memoizing, and `cohort_from_ch`'s caller (`cohort_backfill.rs` ~:5203) may then spend an RPC oldest-walk for that mint; better to skip the RPC walk for a pending mint and retry next round. Decide after shadow data shows how often `Pending` happens.

**Flags (Anand 2026-10-08):** added to the three PRs' prod and staging manifests: `CH_ZERO_EXACT=shadow` (#3250 head `0b257a6da`), R3 both `1` (#3251), R4 both `1` (#3248). Anand chose shadow-first for the zero gate.

**2026-10-08 ~18:00Z:** st#3248, #3250, #3251 MERGED into dev (17:57-17:58Z, by Anand's account) at their pre-flag heads, flags default off. The flag commits were pushed seconds later and missed the merge, so they moved to **st#3253** (`feat/coverage-flags-on`, config + doc only): `CH_ZERO_EXACT=shadow`, R3 and R4 flags `1`, prod and staging.

**2026-10-08/09, promotion st#3249 review (MEASURED from the PR):** three unresolved Greptile threads.
- **Ours (R1):** P1 "Coverage seed never runs" (`persistence/clickhouse.rs:12670`): when the schema fingerprint matches, `CH_SCHEMA_FINGERPRINT_SKIP` accepts a Verify pass without Execute, both `mint_daily_mv_since::note_boot` calls are skipped, so the `CH_MINT_DAILY_MV_SINCE` seed is never applied and the floor stays at the moved metadata day. This would leave production parked after the promotion. Fix being built: branch `fix/mv-since-seed-on-verify` off dev.
- **Not ours:** P1 "Disabled repairs start writing" (`rollup_repair.rs:2604`, issue 1's repair budget from #3245) and P0 "Changes lack stated requirements" (the promotion description table). Left to their owners.
- Failing CI on #3249: one test, `terminal::memory_tail::tests::should_serve_the_birth_bar_of_a_mint_created_in_the_first_noted_second` (2 vs 3); none of #3248/#3250/#3251 touched memory_tail; not ours. `kubectl diff` reports the same 8 drifted manifests on #3249 and on our #3253: dev ahead of the cluster, pre-existing.

**2026-10-08 ~20:00Z, seed-on-Verify fixed:** st#3254 (merged 18:49Z; on a fingerprint-matched Verify pass `mint_daily_mv_since::write_due_at_verify` forces Execute when a record or seed write is due, so the record is written at the existing `note_boot` site before any MV DDL; an Execute-pass MODIFY QUERY now blocks an automatic record of the moved day) and follow-up st#3256 (merged 19:56Z; logs the probe's read failures; Greptile 5/5, 0 open). Re-checked 2026-10-09: prod `pulse.mint_daily_mv` uuid `137c0b37-f606-4a61-a6ad-5ea42071e769` = the dev manifest seed, metadata day 20261008. Expected on the promotion boot (INFERRED from code): seed 20260813 recorded, floor = 0 (ledger holds every day through 20260813). The other #3249 repair-budget finding was fixed by issue 1 in st#3255. All issue 4 task CIs cleaned (cov-zero, cov-status, cov-pool, cov-seed, cov-seed-log).

## 14. Production result after the promotion (MEASURED 2026-10-09 ~08:00Z, `evidence/04-coverage/40-post-deploy-2026-10-09.txt`)

Image `a5d85a8b6` (#3249 merged 10-08 19:55Z; pod started 20:57:55Z, ready, 0 restarts) carries #3245, #3248, #3250, #3251, #3253, #3254, #3256; flags live as in the manifests.

| Part | Result |
|---|---|
| R1 floor | **Works.** Record 20260813 `seed`; zero-confirm 0/h → 1,000-2,350/h; by_design 9/h; exact cards parked `uncovered_history` 396,728 → **0**, ready 1,372 → **400,437** |
| R3 status | **Works.** completeness ~12,000/h → ~160-300/h; 226,574 unviewed reads skipped vs 3,076 viewed in 10 h; push/HTTP disagreements 0 |
| R2 zero (shadow) | disagree **0** (agree 524), but **card_conflict 4,666** in 10 h: the guard uses `tx_count > 0` and a genesis create seeds `tx_count = 1`, so untraded created tokens look traded. Safe, but on-mode would save little. Fix before `on` (I4-T07). Pending 8,922 / 10 h |
| R4 pool | **Partial.** ~1,000 calls/day remain, 63 % time out; the gate learns facts only from a successful read, so it rarely applies (276 skips + 50 back-off in 10 h) (I4-T08) |

Remaining coverage-family reads, 2026-10-09 00:00-07:00 (7 h): pool 290 calls 0.80 TB (182 failed), unfloored probe 393 / 0.73 TB (avg 33 M rows, up from 17.8 M), cohort birth 442 / 0.43 TB, rollup coverage 25,305 / 0.27 TB, everything else ~0.04 TB. Total 2.28 TB / 7 h vs 5.56 TB in 10-08 13:00-20:00 (that window includes the D1 re-trigger). ESTIMATE per day now ≈ 7.8 TB; the R2 (shadow) and R4 savings are not realized yet.

**2026-10-09, I4-T07 fix (PR st#3289 into dev, `fix/zero-exact-card-guard`):** the card guard now means "the card has seen a real trade fill" (`TokenRegistry::card_shows_trade_fills`): a per-process live-fill mark (`zero_exact::LiveFillMarks`, fixed 4 MiB two-probe bit filter beside the card, armed only when `CH_ZERO_EXACT` is not off, fail-closed unarmed) set right before each `update_with_trade` fold in `handle_trade_with_leg` and before the PumpSwap fill's counters move (so before commit and before the row is sent), OR card `buy_count`/`sell_count` > 0. `tx_count` is never read. Card fields were rejected as the only signal: the exact counters' projection (`exact_counters::apply_value`) can hold a re-delivered fill out of `buy_count`, and rebuilds, door merges, eviction and restore rewrite cards; the mark sits outside all of them. **Pending is genuine (MEASURED):** 24 h writer answers pending 11,026 / parked 2 / clear 6,155; 539 anchored raw probes 08:30-09:00Z: 308 of mints whose first trade (302 in the create's own second, the creator's buy) was in the 20 s before the probe, probe median 1.04 s after it, row inserted median 3.7 s after it (p90 5.7 s, `ingest_time`), 305 inserted after the probe; 164 had no trade yet (the old card_conflict population), 67 traded first after. The legacy sweep probes New-column cards ~1 s after creation. Not a defect; possible saving: delay the first probe of a new card by ~10 s (not built). After deploy expect `card_conflict` near 0; re-run the 7-day shadow (I4-M03).

**2026-10-09, I4-T08 fix (PR st#3292 into dev, `fix/pool-gate-facts-from-acks`):** the pool gate now learns "the pool holds rows" and "its newest row's venue" from `pulse.trades` rows the writer ACKNOWLEDGED (new module `pool_ack_facts`; live batch `flush_rows` Ok arm and the old-partition lane), for watched pairs only, without the heavy read. The venue is refreshed on every acknowledged row; it vouches only when no failed or in-flight insert is at or above it and its block time is more than 10 min after both the leader-term start and the pair's registration. Read facts are refreshed the same way, and facts are re-taken after the cheap `prior_coverage` read. The skip rule is unchanged (busy slot + `history_decision_traced` = `PoolWalk` + no proven birth + no-delete-TTL proof). Sub-flag `TRADE_BACKFILL_POOL_PROBE_GATE_ACKS` (default off; `1` in prod and staging manifests). Metrics `_pool_probe_facts_learned_total{source}`, `_pool_probe_gate_skips_total{source}`. ESTIMATE (query_log + `pulse.trades`, 10-09 00:00-09:20Z): 180 of 216 repeat probes had a qualifying acknowledged trade before them, so after one first read per pair per process ~83 % of repeat probes skip; ~1,000 reads/day to ~400, ~2.7 to ~1.1 TB/day. Back-off cap left at 2 h (with ack facts a timing-out pair stops paying on a busy slot anyway).

## 15. Status check 2026-10-10 06:00Z (MEASURED, `evidence/04-coverage/41-check-2026-10-10.txt`)

- Prod image `34c733a7b` (pod 10-10 04:11Z, ready, 0 restarts); flags as before (`CH_ZERO_EXACT=shadow`, R3 and R4 on). The two fixes **st#3289 (R2 card guard) and st#3292 (R4 ack facts) are NOT merged** (review required, Greptile 5/5); promotion #3308 open.
- R1 record still `20260813 seed`; zero-confirm 33,970/day; R3 completeness 18,183 calls / 0.05 TB per day (was 271,837 / 0.73).
- Last 24 h, coverage family ≈ 10.4 TB: pool probe 1,251 calls 3.73 TB (795 failed); unfloored probe 1,515 / 2.87 TB (avg 34 M rows, was 17.8 M); cohort birth 1,886 / 1.83 TB; rollup coverage 100,520 / 1.02 TB; plus NEW variants with `ohlc_side_pool = 0` (another team's side-pool change, TRE-6026): coverage probe hash 16740267880460655851 (87 calls, 62 M rows, 0.31 TB, 52 failed) and cohort scans 2969544477135712438 / 3657164587707792212. The savings of R2 (shadow) and R4's fix are not realized yet; R2 must also cover the new side-pool variants (to check before `on`).
- **2026-10-10, owner decision: `CH_ZERO_EXACT=on`** added to st#3289's prod and staging manifests (with the card-guard fix; #3292 already sets `TRADE_BACKFILL_POOL_PROBE_GATE_ACKS=1`). Shadow evidence at the time (MEASURED, prod Prometheus over 33 h): agree 1,912 (coverage 776, cohort_birth 1,136), disagree 0, rollup zero disagreements 0. Known gap: the 14,344 answers the old `tx_count` guard blocked were never compared, and in `on` the raw read is skipped, so no live comparison runs. Rollback = `shadow`.
- **2026-10-10 ~07:30Z:** st#3289 (head `801a344c8`) and st#3292 (head `e9a9266a6`) re-merged with dev after conflicts (registry fold marks; writer insert/loss refactor). On #3292 the new pool-withdrawal failure arms of both insert paths now answer the in-flight marks with `note_failed`. Both: Greptile 5/5, 0 unresolved, mergeable, awaiting code owner. Task CI: all tests pass except `quote_canonical::tests::should_never_evict_an_entry_refreshed_after_it_was_ranked`, which fails identically on both branches and on a re-run; it comes from dev commit `d52073d37` (another session), not issue 4.

## 16. After st#3289 + st#3292 deployed (MEASURED 2026-10-10 ~12:10Z, `evidence/04-coverage/42-post-deploy-2026-10-10.txt`)

Prod image `637e92744` (pod 10:59:11Z), `CH_ZERO_EXACT=on`, pool gate + back-off + acks on.

| | Before (06:00-10:00Z, per hour) | First hour after (11:00Z) |
|---|---:|---:|
| Unfloored token scan (both variants) | 72-122 | **10** |
| Cohort birth scan (both variants) | 52-79 | **4** |
| Pool probe | 48-90 | 72 (gate warming up) |
| R2 verdicts (1 h) | | zero 428, pending 978, rows 8, card_conflict **6** (was ~466/h), raw avoided 1,414 |

- **I4-M09 spot check, day 1: PASS.** 200 mints created 2026-10-10 that the indexer asked about 11:10-11:40Z: raw `pulse.trades` rows vs `mint_daily` trades, identical for all 200 (175 with trades, 25 without); 0 with a rollup below raw.
- Pool gate first hour: 84 reads with `no_facts`, 7.6 `slot_busy` skips, 51 timeouts; facts learned ack 55, read 30. Facts need a registered pair plus an acknowledged row more than 10 min into the leader term, so skips should rise; re-check after 24 h (I4-M08).

## 17. Decision 5 approved: live-only (Anand 2026-10-10)

Measured before the decision (2026-10-10, `evidence/04-coverage/43-pool-now.txt`): pool probe 72 calls (11:00Z) and 38 (12:00Z) with 42 and 19 timeouts; gate 2 h: `no_facts` 105 reads, `birth_proven` 6, skips 27; quote-asset walks: requested 207 / 24 h, `walk_pool_address` 0 (never since 09-30); `fill_written` 25,665 / 24 h. Decision: delete the pool walk and the pool probe; keep live, gap-repair and catch-up fills of the primary pool; quote-asset cards are "tracked since first sighting" and must never show "preparing". The R4 gate (#3248, #3292) becomes dead code and is removed with it.

**Build 2026-10-10 (PR st#3334 into dev, `feat/quote-asset-live-only`, head `52025f05f`; not merged).** Decision 5 implemented end to end:
- Trade backfill decides `CoverageOnly` for every adopted quote-asset card in every mode, both schedulers (`history_decision_traced`); the sweep still writes/refreshes its coverage row from the mint probe and rebuilds counters. Adoption requests no walk (it still hands the card to the trade backfill once, which can only answer with that coverage pass).
- Deleted: `PoolWalk`/`PoolProbe`, `pool_probe_for`, `pool_coverage_and_venue`, `pool_walk_step`, credit budget + Redis ledger, hole ledger, R4 gate (`TRADE_BACKFILL_POOL_PROBE_GATE`/`_BACKOFF`/`_GATE_ACKS`, module `pool_ack_facts` and its writer hooks, boot "no DELETE TTL" proof), their metrics and the `walk_*` outcomes; env removed from prod and staging manifests. Repair (gap heal, chain catch-up, seven-day) keeps the `primary_pool` admit rule; `skip` untouched.
- Terminal: `/status`, `/open` and the pushed frame answer a live-only card without a proven birth `partial` + `birth_slot 0` (`adoption::live_only_view`), which `trenchers_fe` dev `702a073c5` renders as "stalled" (no "preparing" badge, watcher stops); no FE change. Known limit: a cold (evicted) card keeps the general rule.
- Nothing else waited on the walk (exact counters park on the rollup floor, cohorts ignore `reached_birth`, fee/ATH facets only stay partial). Pre-existing gap found, not changed: a viewer opening a quote asset with NO card and NO stored rows gets a dormant-shell mint walk (`TERMINAL_ADOPT_DORMANT`, default on), not gated as a quote asset.
- Task CI green except the known dev failure `quote_canonical::tests::should_never_evict_an_entry_refreshed_after_it_was_ranked`; Greptile 5/5, 0 open. Before deploy (MEASURED 10-10): pool probe 14 to 72 calls/hour, about half failing. Expected after deploy: 0 (check `query_log` for `argMax(venue, slot)` + `pool = ?` on `pulse.trades`).

**2026-10-10, R2 self-check built (st#3336, `feat/zero-exact-verify` into dev, not merged; Anand approved):** the exact zero now checks itself. (1) The daily reconciliation passes each day's mismatching cells to `zero_exact_verify::on_reconciled_day` before the repair hand-over: a cell where `mint_daily` holds 0 trades while raw has trades trips the zero authority and writes a durable latch (`~zero_trip` in the 0094 ledger, read at boot and every 300 s; until read, every rollup-zero path is blocked; reset `CH_ZERO_EXACT_TRIP_ACK=<ver>`). Excused only when proven harmless (day at or before `zero_floor()`, or a mint the repair ledger was rewriting); unprovable cells page as `kind="zero_unconfirmed"` without latching; partial under-counts page only. (2) `CH_ZERO_EXACT_VERIFY=1` (prod + staging): bottom-k sample of 200 served zeros a day, verified ~02:00 UTC next day on the leader with one `pulse.trades` read per partition day (MEASURED 2026-10-10: 200 mints, one day partition, 18.97 M rows, 1.18 GiB, 1.2 s); wrong = traded and stored (`greatest(block_time, ingest_time)`) more than 120 s before the answer (margin: writer batch age 5 s + 1 s grace, gate hold 30 s + RPC backup, insert; rows in flight are the rule's own check). (3) Alerts `ZeroExactWrongZeroServed`, `ZeroExactRollupUndercount` (critical), `ZeroExactVerifyUnverified`, `ZeroExactAuthorityTripped`, `ZeroExactVerifyStale` (warning), promtool-tested. **Trust baseline (MEASURED prod 2026-10-10):** reconcile days 10-08 and 10-09 clean, 10-01..10-07 mismatched on first pass (repaired), 30 history-sweep days clean; Prometheus 6 days: 3,717,938 cell comparisons agree / 2,984 disagree, `missing_in_rollup` 0; all 688 logged mismatch cells are over-counts (rollup above raw by 1-10 trades), 0 under-counts. I4-M09 becomes automatic after deploy.

## 18. R5 mint_daily re-layout (built 2026-10-10, PR st#3337 into dev, flag OFF; production switch awaits Anand)

**Layout (MEASURED).** `pulse.mint_daily` without the month partition, `index_granularity = 1024`, same `ORDER BY (mint, day)`, columns and settings; first/last states stay in the table (C4: counters reads never read those columns). Production's table copied once (read-only) into a 24.8.14.39 scratch server; 1,000 one-token reads sampled from 24 h of prod `query_log` and replayed per layout: rows per read 137,651 (today's layout) / 26,625 (month + 1,024) / 25,941 (flat 4,096) / 17,303 (flat 2,048) / **11,705 (flat 1,024)**, and **2,141** on the table the switch itself produced (5 parts); KB per read 7,649 to 647 (128); p50 11 to 3 ms (2). Projected (ESTIMATE): one-token shapes 1.84 to ~0.16 TB/day (~0.03 once parts merge), bulk card reads ~0.35 to ~0.04 TB/day. Cost: `WHERE day = X` reads lose month pruning (0.97 M to 8.1 M rows, ~50/day, ~+0.01 TB/day); the operator-only `ALTER ... DELETE WHERE day` 3.5 to 17 s.

**Switch.** `CH_MINT_DAILY_RELAYOUT` (`0` in prod and staging manifests; `1` = flat, `revert` = back). Runs in the leader's takeover Execute schema pass, before any writer of the table starts: staging copy with a marker, STOP MERGES, part snapshot S + block B, row-for-row copy, per-day row-digest verification, `EXCHANGE TABLES` (views follow the name, MEASURED on 24.8 and 25.3, so no view is re-created: the `mint_daily_mv_since` uuid seed and the zero floor stay valid), late parts above B copied once (content dedup token, `late=done` marker), old table kept as `mint_daily_prev_<layout>`. Recovery reads state back; an exchange left unfinished fails the schema pass so no writer starts; one 540 s deadline bounds the pass. Merged argMin/argMax cells cannot verify a copy: two reads of the same table disagree on `first_sig` for 619 of 81,602 cells of one day (pre-existing tie-breaking, 0022 header).

**Rehearsed** (module SQL replayed statement for statement): 24.8 prod copy with a concurrent writer, and crash/lost-reply/late-copy-crash/revert variants: totals exact every time; ft-1 25.3 own table: 1,284,061 cells identical, 38.7 s. ft-1 now runs the flat layout (`mint_daily_prev_month8192` kept); ft-1 ClickHouse was scaled back to 0 (ft-1 was powered off by ops when I started).

**Partition dependencies found:** none partition-level (no DROP/MOVE/ATTACH/OPTIMIZE PARTITION on mint_daily); the reconciliation and fee-fold change detection read `pulse.trades` parts, not mint_daily; day-scoped reads and the backfill parts guard keep working (costs above). Production runbook: st-indexerd.md "`pulse.mint_daily` re-layout".

**2026-10-12, R5 switch ON (Anand: "lets turn on new table layout into production and staging right now"):** st#3337 now sets `CH_MINT_DAILY_RELAYOUT=1` in prod and staging manifests (merged with dev; Greptile local 5/5 after fixing the runbook text and the mixed_part recovery day check). Staging switches first (deploys from dev); production at the next main promotion. Production pre-checks (MEASURED 06:20Z, `evidence/04-coverage/44-relayout-prechecks-2026-10-12.txt`): only `pulse.mint_daily` (month, 8192, 9,543,361 rows, 2.08 GiB, 53 parts / 20 partitions); 0 pending mutations; 176.6 GiB free on default; no repair binaries; `CH_MINT_DAILY_BACKFILL=0`, rebuild days unset. Baseline for the after-check (days < today-1): 9,341,982 cells, 1,885,425,714 trades, fp sum 1923980156644427813, gfee sum 367254419577725, days 2024-08-20..2026-10-10; one-token coverage read over 24 h: 97,064 reads, avg 236,521 rows / 12,679 KiB, p50 22 ms.

## 19. All parts live in production (MEASURED 2026-10-12 ~12:45Z, `evidence/04-coverage/45-relayout-after-2026-10-12.txt`)

Promotion #3411 (11:52Z) deployed image `cdf46151d` (pod 12:18:24Z, ready, 0 restarts) with #3334 (live-only), #3336 (zero self-check), #3337 (re-layout), #3412.
- **R5 switch done:** `pulse.mint_daily` = no partition, granularity 1024; `pulse.mint_daily_prev_month8192` kept. Days < 2026-10-11, new vs kept: trades 1,885,424,563 = 1,885,424,563; fp equal; gfee equal; cells 7,207,846 = 7,207,846. (The 06:20Z baseline differs by -1,151 trades in BOTH tables: reconciliation repairs between baseline and switch, not the switch.)
- **One-token coverage read** (hash 16343612425245415784) since 12:25Z: 2,099 reads, avg **2,638 rows / 167 KiB, p50 3 ms** (was 225,920-236,521 rows / ~12,400 KiB, p50 21-22 ms): ~90x fewer rows.
- **Pool probe:** last call 12:21:05Z (old pod draining), none after: 0.
- Task CIs cleaned: cov-d5, cov-verify, cov-relayout, cov-zero2, cov-pool2, cov-seedfix.

**Same-day checks 2026-10-12 ~14:30Z (MEASURED, `evidence/04-coverage/46-day-check-2026-10-12.txt`):**
- Spot check on the flat layout: 200 mints created 10-12 that the indexer asked about 12:30-13:30Z; raw `pulse.trades` rows = `mint_daily` trades for all 200 (184 with trades); 0 rollup-below-raw, 0 above.
- Issue 4 read arms (coverage_lookup, terminal_completeness, the coverage rollup read, cohort first-trade scans; the cohort lane's launch-buyer reads `3657164587707792212` / `11012939590871382548` excluded, they are issue 5): 24 h before the switch deploy 160,499 calls, **8.04 TB, 1,012 failed**; 1.74 h after: 17,527 calls, 24.6 GB, 1 failed, i.e. **~0.34 TB/day and ~14 failed/day** (ESTIMATE by rate). Against the 2026-10-07 baseline of ~9.4 TB/day and ~500 killed/day.

- **2026-10-16, I4-T-CLEAN: PR st#3534 open** (`chore/coverage-cleanup` into dev, head `3e8b54f1c`, merged with dev `6f0eaf2f4`; PR Greptile 5/5, 0 open). Flags removed: `CH_ZERO_EXACT`, `CH_ZERO_EXACT_VERIFY`, `ST_STATUS_ONE_VERDICT`, `ST_STATUS_VIEWED_ONLY`, and `CH_MINT_DAILY_RELAYOUT` with the whole switch (staging checked read-only 2026-10-16: flat, 1024), leaving a boot guard that fails the schema pass on a half-finished switch and a drop of `pulse.mint_daily_prev_month8192` (still present in prod and staging; dropped by the first takeover of this code, irreversible). Kept with evidence: `CH_ZERO_AUTHORITATIVE` (prod 24 h authoritative zeros: coverage 1,169, earliest_slot 526, counters_without_fees 313, reads the exact rule does not cover), the floored zero-confirm and raw fallback (reachable after every `Blocked`). Decision 5 leftover closed: a dormant viewer shell of a quote asset (anchor or known quote leg) keeps its coverage pass without the walk-trigger sentinel. Local Greptile 5/5; task CI fmt + clippy green, workspace tests blocked by an unrelated dev break in st-sniper (#3519, fix #3532).

## 20. End-to-end check 2026-10-16 ~11:00Z (MEASURED, `evidence/04-coverage/47-end-to-end-2026-10-16.txt`)

- Prod image `68b8d6966` (pod 10-15 20:40Z, ready, 0 restarts) contains every issue 4 PR (#3245, #3250, #3251, #3254, #3256, #3289, #3334, #3336, #3337, #3412). Flags: `CH_ZERO_EXACT=on`, `CH_ZERO_EXACT_VERIFY=1`, `ST_STATUS_ONE_VERDICT=1`, `ST_STATUS_VIEWED_ONLY=1`, `CH_MINT_DAILY_RELAYOUT=1`, MV_SINCE seed; `CH_ZERO_AUTHORITATIVE=1` (set by another session since). Pool flags gone.
- Layout: `pulse.mint_daily` flat / 1024; backup `mint_daily_prev_month8192` still present. Coverage-start record 20260813 seed; no `~zero_trip` record.
- **Self-check (#3336):** `zero_exact_verify_total` 4 days: ok 800, wrong 0, unverified 0; last verified day 20261015, run 9 h ago, sample 200. Reconcile undercount 0, last reconciled day 20261015, trip not latched; no ZeroExact / relayout alerts firing.
- Exact cards: 419,710 ready, 3 parked (`zero_unproven`).
- R2 verdicts 24 h: coverage zero 8,957, pending 39,131, rows 199, card_conflict 81; cohort zero 10, pending 1,787, rows 38.
- **Reads, 24 h, issue 4 arms (launch-buyer reads excluded):** 175,991 calls, **0.317 TB, 1 failed** (coverage_lookup 216 GB, mint_daily coverage read 48 GB, terminal_completeness 44 GB, cohort first-trade 9 GB). Pool probe 0; unfloored probe 31; first-trade scan 9; one-token coverage read avg 8,048 rows. Baseline 2026-10-07: ~9.4 TB/day, ~500 killed/day.
- Cleanup (I4-T-CLEAN): 3 commits local in `st-wt-cov-cleanup`, never pushed; agent resumed to merge dev and open the PR.

## 21. Cleanup live (MEASURED 2026-10-16 ~16:40Z, `evidence/04-coverage/48-cleanup-live-2026-10-16.txt`)

- st#3534 merged 13:35Z (head c1daf7f43), in main, live in prod image `ebd949373` (pod 16:24:47Z, ready, 0 restarts). The five flags are gone from the prod deployment.
- Backup dropped by the boot pass: `DROP TABLE IF EXISTS pulse.mint_daily_prev_month8192 SYNC` at 16:27:42Z; `st_indexer_mint_daily_relayout_total{outcome="dropped_kept_month"}` 1; guard gauge `schema_ok{migration="mint_daily_relayout"}` 1. Only `pulse.mint_daily` (flat, 1024) remains.
- After deploy: pool probe 0; unfloored 6; coverage read avg 8,669 rows; zero rule serving (10 min: zero 71, pending 245, card_conflict 1); trip not latched; no ZeroExact/relayout alerts.
- #3534 merged before its last Greptile fix landed (finding "Startup failure can hide alert"). Follow-up **st#3559** (Loki alert `ClickHouseMintDailyRelayoutHalfFinished` on the refusal log line, pinned by a test), local Greptile 5/5; reply posted on the #3534 thread.
- dev does not compile on its own right now (`manual_timing` specified twice, `crates/st-sniper/src/bot_engine.rs` ~60830/60832, another session's merge); blocks every dev PR's test build, including #3559. Not issue 4.
- Task CI `cov-cleanup` cleaned.

## 22. 2026-10-17: the zero guard TRIPPED (MEASURED, `evidence/04-coverage/49-close-2026-10-17.txt`, `50-loki-reconcile-1016.txt`)

- #3559 merged 10-16 18:44Z, live in prod `f16360f82` (pod 10-17 09:02Z); `ClickHouseMintDailyRelayoutHalfFinished` loaded in configmap `loki-alert-rules`.
- **Trip:** the 02:01Z reconciliation of day 20261016 found 1,125 of 103,292 cells where `mint_daily` held FEWER trades than canonical raw rows (23 with zero rollup trades, 1,101 partial, `missing_in_rollup` 14). It latched `~zero_trip` (ver 1792202486708) and `ZeroExactAuthorityTripped` fires. All 1,127 cells were handed to repair; reconciliation re-ran 10-12..10-16 at 09:15-09:33Z: all clean.
- **Root cause (not an issue 4 change):** `system.query_views_log` 10-16: `pulse.mint_daily_mv` failed 9 times and `pulse.mint_daily_gfee_mv` 9 times between 17:32 and 20:49Z with `MEMORY_LIMIT_EXCEEDED` (user limit 11.18 GiB) inside the views' AggregatingTransform. The writer's insert failed (241) and its retry with the same `insert_deduplication_token` finished (e.g. query st-indexer:trades:tb2:6394e2e9…:1640, 17:32:06 and :08 failed, 17:32:13 finished), with `deduplicate_blocks_in_dependent_materialized_views=1`; yet the rollup still lost those rows. INFERRED: on retry the trades block is deduplicated and at least one view's block into the shared target `mint_daily` is deduplicated too (both views write to the same table), so the failed view's rows are never folded. This is a rollup-writer defect (issues 1/2: the views and the writer), caught by issue 4's reconciliation tie as designed.
- **Cost while tripped:** 02:02Z to ~09:40Z: issue 4 arms 46,153 calls, **13.18 TB**, 12,043 unfloored probes (vs 0.47 TB / 6 h before the trip): with the zero authority latched, every rollup zero falls back to the raw scan (~41 TB/day if left).
- Next: acknowledge the trip (cells repaired, re-reconciled clean) with `CH_ZERO_EXACT_TRIP_ACK=1792202486708` (Anand's go, manifest PR); root-cause fix for view failures under memory pressure goes to the rollup-writer owner.
- **2026-10-17 actions (Anand: "lets start, make it really really great"):** (1) restart: PR **st#3588** (`CH_ZERO_EXACT_TRIP_ACK=1792202486708`, opened 09:44Z by issue 1's session; ours not duplicated). Issue 1's RCA adds: the failed inserts ran NO views, so candles_*, trader_pnl_daily and mint_price_summary also miss those rows (not repaired). (2) agent B, branch `feat/zero-guard-selfheal`: per-mint distrust after failed/ambiguous inserts, trip scoped to unexplained under-counts, safe self-clear after repair + clean re-reconcile, cost alarm while tripped. (3) agent A, branch `fix/rollup-views-no-silent-skip`: prove why retried inserts were not folded (ft-1 reproduction), fix the fold guarantee for every view, repair steps for the other tables of 10-16.

### 22a. Root cause of the 10-16 fold loss (MEASURED + reproduced 2026-10-17; PR st#3595, branch `fix/rollup-views-no-silent-skip`, TRE-6190 / TRE-6074)

- **Not the dedup token.** ClickHouse was OOM-killed 17 times on 10-16 (16:29 to 20:49 UTC, `clickhouse-0` restartCount 17, OOMKilled, limit 24Gi; no restart on any other day since 10-10). The server runs `async_load_databases=1` (image default): right after "Ready for connections" an INSERT into `pulse.trades` runs only the views already loaded. `query_log`: 6 inserts OK with `views=[]` (17:57:25-28, 20:00:27-32, 12,038 rows), 2 with a partial set (16:49:26, 17:05:49). Upstream ClickHouse issue 72589 (fixed 2025, not in 24.8). Same-token retries DO re-run every view (part_log of `...6394e2e9...:1640`); they double-folded the targets with no dedup window (`candles_q_*`, `candles_usd_*`, `mint_price_summary`). Batches lost after a partial commit were replayed by the gap healer only for rows missing from `pulse.trades`. The 241s were the shared `trenchers` user pool exhausted by readers (`cohort_rederive` 4 GB peaks); views peaked at 4-8 MB.
- **Reproduced on 24.8.14.39 (ft-1 scratch pods):** 28 inserts OK with `views=[]` during a 2 s async load (trades 1,143, views 1,115); same tokens re-sent after load: every windowed view 1,143, no double; `async_load_databases=0`: 1,148/1,148. View failing on attempts 1-2: windowed targets exactly once, unwindowed 3x.
- **10-16 damage still open (2026-10-15 exact in every check):** `trader_pnl_daily` 880 mints short 10,928 trades; `candles_1s` 726 mints short 9,743; `candles_usd_1s` +30,130 on 1,551 mints; `candles_q_1s` +2,295 / -792. `mint_daily` already repaired.
- **Fix (PR st#3595, head 8801dd591 with dev merged, Greptile 5/5, 0 open threads, CI green except the pre-existing cluster-drift check):** `async_load_databases=false` (`loading.xml`, frankfurt + staging, hand-applied); dedup window on the 5 unwindowed targets (+ a migration test); writer fold proof (`fold_proof.rs`: probe before/after each trades insert, same-token re-drive on restart/loading within 120 s and only with every target windowed, hold may-have-landed batches, durable hand-off to the mint_daily ledger + candle queue + a single summary-refold worker, unproven reported ambiguous, `trades_recent` read guard); `bin/fold_settle` for `trader_pnl_daily` (per-trader check, shared `trader_pnl_rewrite` claim with the quote repair bins, durable per-cell intents, TTL guard); alerts `TradesFoldUnproven`, `ClickHouseAsyncTableLoadingOn`, `ClickHouseViewTargetUnwindowed`; `CH_FOLD_PROOF=0` off switch.
- **Anand's go needed (production writes, exact steps in the PR body):** A) patch configmap + StatefulSet mount for `loading.xml` (restarts ClickHouse; do NOT apply the whole manifest, it carries the unapplied 48Gi/40e9 change); B) `INSERT ... SELECT` of 2,166 candle keys into `pulse.candle_repair_queue` (baseline on 10-15: 4); C) `bin/fold_settle` for 20261016 (881 mints, dry run then `APPLY=1`; first `APPLY` waits a 310 s claim quiet).
- **Open:** the OOM itself (24Gi pod vs 20e9 server cap) and the shared reader/writer user pool: separate follow-up.

## 23. 2026-10-17: the zero guard improved (BUILT, PR st#3594 into dev, branch `feat/zero-guard-selfheal`, clone `st-wt-cov-zguard`; evidence `evidence/04-coverage/51-zero-guard-selfheal-2026-10-17.txt`)

Anand: "make it really really great". One PR into dev; never merged by the agent. Root cause of the views skipping on retry stays with `fix/rollup-views-no-silent-skip` (agent A); writer changes here are one additive line after each existing fence taint.

- **Step 1, per-mint distrust (closes the wrong-zero window).** Every ambiguous `pulse.trades` insert (error, timeout, attempts > 1, failed pool withdrawal; live lane, old lane, old-lane fold) calls `InsertFenceGuard::distrust_cells()` right after `taint()`. Every `(mint, day)` cell of the batch becomes repair-ledger EVIDENCE: trigger `insert_ambiguous`, durable in 0094 at once, kept across a restart. The mint gets no rollup answer and no exact zero (`fetch_one` answers `GateClosed`, so the rule answers `Blocked`) until a fenced verification agrees or the repair rewrites the cell. Other mints are unaffected. MEASURED (prod `system.query_log`, 14 d): failed trades inserts on 3 days (15 / 1 / 15), so this is rare.
- **Step 2, scoped trip.** A short cell that is itself a recorded write failure (`insert_ambiguous` / `unfolded`) is `zero_explained` / `partial_explained`: counted, warned, repaired, no global latch. A short cell with no recorded cause still trips globally.
- **Step 3, self-heal.** A reconcile trip is a latched trip under its own sentinel `~zero_trip_reconcile`, keyed by cause day. The leader clears it only when all hold:
  - (a) the repair ledger holds no cell of the cause day;
  - (b) the day re-reconciles clean after the trip (the reconciliation re-takes it on request);
  - (c) no manual record is active, no own trip is in flight or pending, and every later unexplained finding's day is repaired and clean too.

  On clear it writes `clear:auto:<ver>:<reason>` (audit kept), logs at warn, counts `st_indexer_zero_exact_trip_autocleared_total`, and re-arms atomically and forward. `verify_wrong` stays manual, and `CH_ZERO_EXACT_TRIP_ACK` is unchanged.
- **Step 4, cost alarm.** `ZeroExactRawFallbackWhileTripped` (critical): `blocked_day` above 2 a minute over 30 min while tripped for the whole 30 min (prod 10-17 was ~26 a minute). Plus `ZeroExactInsertAmbiguousShort` and `ZeroExactRollupUndercountExplained` (warnings). promtool tests pass.
- **A repeat of 10-16** costs no global stop: no trip, and only the ~1.1 k affected mints fall back to raw reads until their cells are repaired. No wrong zero can be served from a recorded ambiguous insert. If the cause were unknown, the trip clears itself after the repairs (~2 h at 600/h) plus one clean ~2-4 GB pass, instead of needing a manual deploy.
- **Residual:** a hard crash between the note and the durable write (ms) loses the distrust; the nightly reconciliation then trips as before.
- **Final design changes from review (Greptile, 17 local rounds plus 6 hosted).**
  - A reconcile trip lives under `~zero_trip_reconcile`, keyed by cause day, so it never hides a `verify_wrong` record under `~zero_trip`.
  - A clear is its own row (`~zero_trip_clear`, or `~zero_trip_clear_legacy` for old-key reconcile trips) naming the exact trip `ver`, written only under the plan's leadership term.
  - The leader re-arms only from a fresh latch read under `REARM_LOCK`; the sticky and tripped bits are decided in one CAS on the state word.
  - Pending trip writes are kept per key.
  - Unexplained later findings are durable (`~zero_unexplained`, written after any trip); a failed write fails the day.
  - The cost alarm is matched per pod.
- **Status at handback (2026-10-17 ~15:30Z).** PR st#3594 head `6156930b6`. Hosted Greptile 5/5, 0 open threads; ci.yml lint, test, gate-check and promtool all pass. Two checks are red for reasons outside this PR:
  - `kubectl diff` (repo vs cluster): 11 manifests, live prod drift.
  - promtool needed a sync of the `ClickHouseMintDailyRelayoutUnfinished` test annotations, which dev had broken; done in this PR and stated in its description.

  Merge is BLOCKED only on code-owner review. Not merged, not deployed.

**2026-10-17 read volume (MEASURED, `evidence/04-coverage/52-reads-2026-10-17.txt`):** all ClickHouse reads 70.68 TB (10-13..10-16: 46.85 / 59.94 / 38.00 / 40.83). `coverage_lookup` 34.97 TB, almost all from one statement: the unfloored token probe `16740267880460655851` (`min/max/count FROM pulse.trades WHERE mint = ? AND ohlc_side_pool = 0`), 33,228 calls, 34.82 TB, ~19.8 M rows each. Hourly coverage reads 0.01 TB at 00:00-01:00, then 1.3-1.9 TB every hour from 02:00Z, exactly when the zero trip latched (02:01Z). Before the trip the coverage arm was 0.2-0.98 TB/day (10-13..10-16). So the trip alone added ~35 TB; still running 10-18 until the #3588 ack reaches production. The rest of the day (~36 TB) is the usual mix: ATH lookups 16.2 TB (issue 7), cohort backfill 3.2, transfers backfill 2.4, cohort birth 2.2, tape pages 1.4, counters rebuild 1.2.

## 24. #3595 production steps (Anand approved 2026-10-20 "run all three"; `evidence/04-coverage/54-prod-steps-2026-10-20.txt`)

- **A done 10:14-10:16Z:** configmap `clickhouse-config` gained `loading.xml` (`async_load_databases=false`), mounted by a JSON patch on StatefulSet `clickhouse`; clickhouse-0 restarted once (back 10:15:56Z), `system.server_settings` now 0; st-indexerd stayed ready, 0 restarts.
- **B done 10:16Z:** dry run 2,166 keys (matches the PR); 2,166 rows `reason='operator'` queued in `pulse.candle_repair_queue` for 20261016; the leader's candle worker rebuilds and verifies.
- **C pending:** `fold_settle` is not in the image and the laptop had 0 GB free (building would risk other sessions). PR **st#3686** ships the binary in the st-indexerd image; after deploy run it in the pod (dry run, then `APPLY=1`, day 20261016).
- **2026-10-20 step C:** `fold_settle` shipped (#3686) and write log on (#3689), live in prod `8762a1ee6` (12:10Z). Nomination exceeded the per-query 3.73 GiB limit, so it ran read-only in 8 hash buckets: 881 mints / 7,655 trader rows (equals #3595's figure) passed as `FOLD_SETTLE_MINTS`. Dry run: 881 checked, 881 stale (880 pnl<raw, 1 pnl>raw). APPLY stopped twice with nothing written: the lane holder check `settle::pnl_owner_is_sql` is `Nullable(UInt8)` (scalar subquery) and its readers decode a plain u8, reading the null-marker byte as "not held". Fix PR **st#3694** (`ifNull(.., 0)`), also fixes the T7 phantom repair's holder check. Step B verified: 1 mint differs on 10-16 after 2,166 repairs (baseline ~4).

## 2026-10-24 close-out check (MEASURED)

- **Live:** every issue-4 PR is in the production image `b0aa816e5` (promotion #3879), including #3694 (lane holder check) and the follow-ups #3827 and #3859. All deployments are at full replicas.
- **Step C no longer needed.** A read-only re-run of the 8-bucket nomination for 20261016 finds 0 (mint, trader) rows where `pulse.trader_pnl_daily` differs from raw `pulse.trades`. That covers 103,292 mints and 4,243,172 PnL rows, with all buckets succeeding. Something else rewrote the day after 10-20 (INFERRED: the issue 11 rebuild or a fold-proof settle), so `fold_settle APPLY` was never run and does not need to be.
- **Zero answers (prod metrics):**
  - `zero_exact_on` 1, `trip_latched` 0;
  - last reconcile day 20261022, result 1; last verify day 20261023;
  - undercount 0 over 3 days, autocleared 0;
  - `card_conflict` 467 over 3 days. That is the guard refusing a zero when the live card shows fills (the safe direction); 10-09 had 4,666 in 10 h.
- **Verdict:** issue 4 can close. Left: Linear TRE-6190 to Done, memory, and clone cleanup.

## 2026-10-25 re-check: close BLOCKED on the daily reconcile (MEASURED)

- **Still live.** Prod is `77c133bc2` (#3918). Every issue-4, #3694, #3827 and #3859 commit is in it, and all replicas are ready. `wt.token_identity`: 5,197 inserts in 24 h, 0 errors.
- **Reconcile stopped after 20261022.** `pulse.mint_daily_repair_pending` has `~reconcile` records through 20261022 only; 10-22 is `mismatch`, gauge result 1 = over-count only. 20261023 and 20261024 are sealed and have no record. `st_indexer_counters_reconcile_days_total{outcome="error"}` is 199 since the 10-24 13:27Z pod start, all `high="tracked"`, 0 ok.
- **Cause.** ClickHouse returns code 47 `Unknown identifier 'ingest_time'`. The `ATH_DAILY_HIGH` leg (issue 7, live 10-23) reads `(SELECT *, <priced> FROM pulse.trades ...)`, and `*` omits the MATERIALIZED `ingest_time` that the copy key needs. I reproduced it with `EXPLAIN` on production; the fixed statement plans.
- **Why it blocks the close.** The reconcile is the check that catches a rollup under-count, which is what a wrong "zero trades" would come from. Since 10-23 it has been blind; only the sampled served-zero verify ran (verify day 20261024, undercount counter 0).
- **Fix: already merged by another session.** st#3909 (TRE-6074) merged to dev 10-25 05:54Z. Not in prod yet; promotion st#3941 (dev -> main) is open. My duplicate branch was deleted unpushed.
- **To close:**
  1. #3941 merged and deployed.
  2. `~reconcile` records for 20261023 and 20261024 appear, with `undercount` 0 and no trip.
  3. Then TRE-6190 to Done.

## 2026-10-25 CLOSED (MEASURED)

- Prod `e33aaefad` (#3941) carries #3909.
- `~reconcile` records: 20261022 clean (10:28Z, re-run), 20261023 clean (10:33Z), 20261024 clean (10:37Z).
- `trip_latched` 0, undercount 0 over 1 d, last result 0.
- Errors since the deploy: one socket timeout (code 209, 10:11Z, retried).
- TRE-6190 was already Done; closing evidence added as a comment.

## 2026-10-25 13:20Z read check after close (MEASURED)

- **Reads, last 24 h:**
  - `coverage_lookup` 95,413 calls, 1.49 TB, 805 failed;
  - `token_completeness` 0.049 TB;
  - `terminal_completeness` 0.038 TB;
  - `zero_exact_verify` 0.001 TB.
- **By day, `coverage_lookup`:** 10-21 0.48, 10-22 0.32, 10-23 0.33, 10-24 0.30, 10-25 1.35 TB so far (10-20 2.26 TB, the CH-restart day).
- **The excess is one statement,** the durable unfloored probe `16740267880460655851`:
  - 931 calls, 1.23 TB, 771 timeouts (code 159 at the 5 s cap);
  - about 23.9 M rows read per call;
  - 0–10 probes/h before 05:00Z, 100–150/h after;
  - `coverage_probe_backoff_total` 65k–150k/h from 06:00Z.
- **Cause:** 379 of the 414 probed mints (92 %) are in the rollup repair ledger. A mint under repair cannot answer zero from the rollup, so the durable probe falls back to raw (correct by design). The ledger filled from two sources:
  - `insert_ambiguous` cells for 20261025: 835 today, from 05:00Z. Baseline: 0 on 10-21..10-24, 729 on the 10-20 restart day.
  - The reconcile catch-up after st#3909: 33,274 `reconcile` rows for July/August days, from 08:00Z.
- **Backlog at 13:20Z:** 18,619 cells, 13,868 mints, draining about 2,000/h, so about 9 h more (ESTIMATE). The extra reads should stop when it drains: about 0.15–0.2 TB/h now, so about 1.5–2 TB more in total (ESTIMATE). `counters_rebuild` is +0.4 TB/h for the same reason.
- **Open questions:**
  1. Why `insert_ambiguous` started at 05:00Z (write-log / writer side, issue 10).
  2. A cheaper probe for mints under repair (the floored scheduling probe, or wait for the repair). Recorded as a follow-up, not built.

## 2026-10-25 root cause of the post-close read surge (MEASURED unless marked)

The chain:

1. **`chart_1s` burst** from the st-indexerd pod 10.224.0.108 (its terminal chart path, `lane=interactive`):
   - 05:52–05:55Z: 28,487 queries, only 2,218 distinct texts (each about 13 times), about 600 mints. Baseline is about 1,400 per 8 min.
   - 07:18–07:36Z: 125,595 queries.
   - Trigger UNKNOWN. No indexer warning; no st-api or ws-server rollout at 05:52; no frontend GitHub deployment found. INFERRED: a client resubscribe or retry wave.
2. **User limit reached.** User `trenchers` hit `max_concurrent_queries_for_user = 56`. Code 202 rejections: 4,683 at 05:50–05:55Z and 13,180 at 07:20–07:35Z, including writer `INSERT INTO trades`. Reads and the writer share one ClickHouse user, so chart reads can lock the writer out.
3. **Ambiguous inserts.** Rejected inserts were retried and succeeded. `insert_outcome_is_ambiguous` treats any success after more than one attempt as ambiguous. `rollup_insert_ambiguous_cells_total` went 0 (10-20..10-25 05:30) → 857 (05:30–06:30) → 518 (06:30–07:30) → 0. Those cells were distrusted and queued as `insert_ambiguous` repairs (day 20261025).
4. **Reconcile catch-up after st#3909** (from 08:00Z) added 33,274 `reconcile` repair rows for July/August days.
5. **Raw probes.** A distrusted or under-repair mint cannot answer from the rollup, so the durable unfloored probe runs: 1.3 GB, 5 s timeout, 100–150/h.
   - `coverage_lookup` 0.30 → 1.37 TB/day.
   - Also `counters_rebuild` +0.4 TB/h.
   - Tape timeouts: "serving empty tape" on big mints, user-facing.

Fixes, not built:

- **(a)** A separate ClickHouse user for the writer, so reads cannot take its slots. This was already a suggested follow-up.
- **(b)** Find and stop the `chart_1s` storm (issue 8, TRE chart reads).
- **(c)** Do not run the unfloored durable probe for a mint that is only under repair.

## 2026-10-25 regression in my st#3827: stale cached identity width

- **What happened:** migration 0186 (another session) swapped `wt.token_identity` to the 0050 shape (`UInt128`, `ORDER BY (mint, chain)`) at 11:50:39Z. The current pod started at 11:47:51Z and had already cached the `UInt64` width.
- **Effect:** every logged identity write since 12:00Z fails with code 33 and is quarantined (0 of 223 ok).
- **Fix needed:** re-read the width after a failed logged write, or periodically. Short term, a pod restart re-reads it (needs Anand's OK).
