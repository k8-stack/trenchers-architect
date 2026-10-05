# ClickHouse workload map (redesign Step 1)

**Written:** 2026-10-05 · **Status:** Step 1 complete for the four highest-priority areas; stopped here as instructed
**Plan:** `01-redesign-plan.md` (step A1) · **Brief:** `redesign/00-BRIEF.md`
**Scope of this step:** decide what work should exist. No schema, sort key, partition, index, projection, view or production query was changed or designed.
**Evidence:** `evidence/2026-10-05-A1/{counters,exec-fee,coverage,ops}/` (every SQL and PromQL with raw output, and code references at the deployed commit). Summary numbers below were re-checked independently against `ops.ch_query_shapes_hourly` and Prometheus.

**Measurement window:** 2026-10-04 08:00 → 2026-10-05 08:00 UTC, unless stated. That window ran indexer image `c26c8d42`. Image `af9b3b44b` (which carries Q-F1) went live at 08:21 UTC on 10-05; the code paths analysed here are the same in both except the gap healer's rebuild deadline. Code references are `file:line` at `af9b3b44b`.

Labels used: **MEASURED** (a production number or code read at the deployed commit), **INFERRED** (reasoned from measured facts), **UNKNOWN** (checked and not determinable; what was checked is stated).

---

## 1. Executive summary

The four areas cover **50.4 of 68.7 TB/day (73 %)** of all ClickHouse reads. None of that work is a user asking a question. Each area turned out to be something other than what we believed.

1. **Counters rebuild (26.4 TB/day, 38 % of all reads) is not caused by the rollup safety gate.** 99.9 % of its calls are a *verification*: the rollup already answered, and the indexer then re-derives the token's whole lifetime from raw trades to check that answer. Only 24 calls a day are real gate fallbacks. The check agrees 97.3 % of the time, most disagreements are 1 to 5 trades, and in three of four large disagreements examined the raw side was the wrong one. Verdict: **FIX UPSTREAM** (the verify policy and how mints get marked for it).

2. **The "36.5 % of rollup answers refused" figure is misleading.** 69 % of it is one door (the fee tier) that is closed by construction in production and immediately re-asked through a second door that serves 99.95 %. The gate itself is open and healthy. This scoreboard metric needs redefining before it is used as an acceptance criterion.

3. **Exec fee (7.8 TB/day steady state) re-reads a number the indexer already computed.** "Global Fees Paid" is added to the token card for every trade at ingestion. The query exists because the in-memory card loses that total. 97 % of calls change nothing; most of the rest restore a lost value. Verdict: **FIX UPSTREAM** (make the total durable). The 9.8 TB figure included a 16-hour episode in which a safety bound switched itself off and every call ran unbounded.

4. **"Coverage lookups" (9.0 TB/day) are mostly one hidden query that buys nothing.** 90 % of the bytes are a per-pool scan of raw trades (2,936 calls, 8.1 TB, 700 killed at a 5-second limit) that decides whether to backfill a pool's history. That backfill never started once in seven days. It retries every 5 minutes with no backoff, and it grew from 0.8 to 6 TB/day in five days. Verdict: **FIX UPSTREAM**. The terminal's completeness check (233 k calls/day) sweeps about 2,000 pre-warmed rooms for about 12 viewers and asks for rows this same process wrote. Verdict: **MOVE TO MEMORY**.

5. **The "ops and monitoring" lane (4.9 TB) is not monitoring.** It is the ops MCP's read-only user, used for ad-hoc analysis by agent sessions. 83 % of that day's bytes were one 48-minute scripted sweep. Real monitoring (rollup job, scoreboard, burn ledger) costs about 31 GB/day, 0.05 % of reads. The problem is that ad-hoc analysis on production has no byte limit and no attribution. Verdict: **FIX UPSTREAM** at the tool.

**What this means for the redesign.** If the upstream fixes in §7 were made, roughly **45 TB/day of the 68.7 TB would no longer be read**, with no schema change (INFERRED; arithmetic in §4). About 3,700 of the roughly 4,000 lost queries a day belong to these same families. The schema work in later steps should be sized for the workload that remains, not for today's.

**Corrections to what the plan assumed** (`01-redesign-plan.md` §6):
- H1 "counters rebuild is driven by gate refusals": **refuted**. It is driven by post-write verification.
- H11 "our own measurement is too expensive": **refuted**. Measurement is 31 GB/day; the cost is unbounded ad-hoc analysis.
- H3 "the indexer asks ClickHouse what it already knows": **confirmed** for terminal completeness and for tokens born live; the larger cost was a different query (pool probe).
- H2 "exec fee rides inside the counter rebuild": **partly**. It is triggered by the coverage sweep when a token settles, not by every counter rebuild.

---

## 2. Reader breakdown

SELECTs, trailing 24 h to 2026-10-05 07:00 UTC (`evidence/2026-10-05-dashboard/lanes.txt`):

| Reader | Calls/day | TB/day | Share | Lost queries/day |
|---|---:|---:|---:|---:|
| Indexer background jobs | 1,042,762 | 58.41 | 85.0 % | 3,936 |
| "Ops" lane (the ops MCP read-only user; see §3D) | 2,209 | 4.91 | 7.1 % | 10 |
| Users: terminal, charts, API | 476,849 | 4.69 | 6.8 % | 71 |
| Everything else (unlaned 0.59, AI 0.13, writer 0.01) | 17,800 | 0.73 | 1.1 % | 0 |
| **Total** | 1,539,620 | 68.74 | | 4,017 |

How the four areas sit inside it (window 10-04 08:00 → 10-05 08:00):

| Area | TB/day | Calls/day | Killed/day | Lane |
|---|---:|---:|---:|---|
| Counters rebuild (+ bound shadow 0.26) | 26.70 | 20,236 | 2,875 | background |
| Coverage lookups (`coverage_lookup` 9.00 + `terminal_completeness` 0.53 + coverage arm of `mint_daily_counters` 0.81) | 10.34 | 357,442 | 709 | background + users |
| Exec fee | 7.83 | 34,840 | 147 | background |
| Ops MCP ad-hoc + unlaned one-off | 5.50 | 2,410 | ~10 | ops, unlaned |
| **Four areas** | **50.4** | | **~3,740** | |

---

## 3. The four investigations

### 3A. Counters rebuild

**Verdict: FIX UPSTREAM.**

**What it produces.** A token's lifetime totals (trade count, buys, sells, SOL and USD volume, venue fees), applied raise-only to the in-memory token card (`registry.set_cumulative_counters`, `registry/mod.rs:15768`). These are the Txns / Volume / Buys / Sells figures on token cards (INFERRED; the screen itself was not traced). A card adopted mid-life, or one that missed trades in a gap, starts low; the rebuild raises it.

**The real causal chain (MEASURED):**

```text
a heal / backfill writer accepts rows for a mint
        ↓
the mint is stamped "recently written" for 3,600 s          ch_bounds.rs:1119
        ↓
the mint's next counter rebuild asks the rollup (pulse.mint_daily)
        ↓
the rollup answers
        ↓
because the mint is stamped and CH_SHADOW_VERIFY_POST_WRITE=1,
the indexer re-derives the mint's WHOLE LIFETIME from pulse.trades
to check the rollup's answer                                 counters_rebuild
```

The chain the brief asked about (rollup → gate refuses → raw rebuild) accounts for **24 of 20,026 calls a day**.

**Calls by trigger (MEASURED, 24 h):**

| Trigger | Calls | TB | Killed |
|---|---:|---:|---:|
| Post-write verify + 1 % sample (rollup answered; raw read checks it) | 20,002 | 26.43 | 2,875 |
| Gate-refused fallback (rollup could not answer) | 24 | 0.007 | 0 |
| Bound shadow (`counters_bound_shadow`, 1 % sample of raw reads) | 210 | 0.26 | 0 |

By caller: the gap healer 7,039 calls / 17.8 TB / 2,474 killed (30 s sweeps, up to 10 rebuilds, 15 s deadline); the 60-second lanes (coverage commit, walk settle, heal finish) 12,987 calls / 8.7 TB / 401 killed. Of 47,050 counter rebuilds requested that day, 37 % were verified against raw and 63 % trusted the rollup.

**Where the bytes go (MEASURED).** The scan covers the mint's life, so cost follows the mint's age:

| Scan window | Calls | TB | Killed |
|---|---:|---:|---:|
| < 1 day | 14,590 | 0.84 | 0 |
| 1 to 3 days | 917 | 2.00 | 19 |
| 3 to 7 days | 636 | 3.50 | 162 |
| 7 to 30 days | 913 | 5.51 | 537 |
| ≥ 30 days | 2,831 | 14.57 | 2,157 |

Scans wider than 3 days are 22 % of calls, 89 % of bytes and 2,856 of 2,875 kills. Killed statements alone read 17.2 TB and return nothing. **583 mints never succeeded once**: 2,414 calls and 14.5 TB (55 % of the family), re-tried all day.

**What the check buys (MEASURED).**
- 17,005 post-write verifications recorded a verdict: 16,142 agree, 469 disagree (2.8 %), 394 error. Seven-day rate 2.6 %.
- Of 473 logged disagreements (252 mints): 373 are off by 1 to 5 trades; 40 are off by more than 100.
- Four large ones were checked by hand. In three, the rollup matched the unbounded raw count and the bounded raw read was wrong, because the mint's lifecycle floor cut real history (for example rollup 232,780, unbounded raw 232,766, bounded raw 2,843). One was a genuine 4-row inflation in 288 k.
- Nothing repairs a disagreement (`st_indexer_rollup_repair_total` = 0), so the same mints disagree repeatedly (one mint 15 times that day).
- The writers this check guards inserted about 15,300 trade rows that day, 0.07 % of 21.3 M. That is about 1.3 lifetime scans and 1.7 GB read per heal-inserted row.

**Why mints get marked (MEASURED in code).**
- The backfill writer door stamps every mint at *accept*, before the dedup filter decides whether any row is new (`trade_backfill.rs:7646-7654`).
- The gap healer stamps every touched mint (`gap_heal.rs:3605-3612`) and stamps again on requeue (`gap_heal.rs:6522`, agent-reported), so a mint whose scan cannot finish in time is re-marked and re-verified indefinitely.

**The gate (MEASURED).** `st_indexer_rollup_answer_total`, 24 h:

| Read | Outcome | Count | Leads to a raw counters scan? |
|---|---|---:|---|
| `counters` (fee door) | unavailable, `gate_closed` | 47,031 | No. The second door answers. |
| `counters_without_fees` | served | 47,006 | (triggers the verify when the mint is stamped) |
| `counters_without_fees` | unavailable, `zero_flag_off` | 25 | Yes: the only real fallbacks |
| `coverage` | unavailable, `zero_flag_off` | 19,064 | No: coverage family (§3C) |
| `earliest_slot` / `earliest_floor` | unavailable | ~1,760 | No |

The fee door is closed because production's baked fee-model cutover (2026-08-07) predates the code's minimum (2026-08-14); it is permanent and harmless here. The zero refusals are a flag that is off (`CH_ZERO_AUTHORITATIVE=0`). The day-grained gate is open with no drifted, inflated, unconfirmed or unledgered days.

**Five product questions.**
1. *Who needs it?* Nobody directly. The user-facing need (correct lifetime counters on a card that missed trades) is met by the rollup read. The raw scan is an internal audit of that read.
2. *What answer?* "Does the rollup's lifetime total for this mint equal the deduplicated raw total?"
3. *How fresh?* Not time-critical. It runs minutes after a heal; a killed check just retries.
4. *Change versus ask?* Asked 20,026 times a day; changes the applied result 475 times, mostly by 1 to 5 trades and partly wrongly.
5. *Should it exist?* Not in this form.

**What should change upstream** (direction only; no design in this step):
1. Verify only what the writer actually wrote (the days the healed rows landed in), not the mint's lifetime. A per-(mint, day) verify already exists for walk-written days (`rollup_repair::note_post_write`). INFERRED saving: about 23.3 TB/day (4,380 wide calls would cost like the < 1 day bucket, about 58 MB each).
2. Mark a mint only when rows were really inserted, and stop re-marking on requeue. MEASURED exposure: 14.5 TB on mints that never succeed.
3. Or switch the policy off or sample it: `CH_SHADOW_VERIFY_POST_WRITE=0` is an existing flag and removes about 26.2 TB/day. What is given up: on about 250 mints a day a card could be raised by typically 1 to 5 extra trades. This is a product and risk decision (§6).
4. Fix the lifecycle floor for adopted and old mints. It makes the raw side wrong in the large disagreements. A correctness fix, not a byte saving.

**Siblings.** `counters_bound_shadow` (0.26 TB): REMOVE together with the bounded raw read it guards; until then it is the only thing that catches wrong floors. `mint_daily_counters` (1.45 TB, 148,521 calls): KEEP; it is the rollup doing its job (its coverage arm is judged in §3C).

**UNKNOWN.** How often the card itself changes (the apply result is not counted by any metric). How many stamped mints really received a new row. Whether the new image changes the healer's share (in the first 36 minutes after the 08:21 deploy there were no healer rebuilds; re-measure after 24 h before quoting 26 TB as current). Why `rollup_repair` shows no activity despite about 470 disagreements a day. The true split of the 250 disagreeing mints between real inflation and floor artefact (four were checked).

---

### 3B. Exec fee

**Verdict: FIX UPSTREAM.**

**What it is.** The token's "Global Fees Paid": what traders spent to get executed on the token (network fee, counted tips and terminal fees, counted share of the router fee). One cumulative number per token. It is a different quantity from venue fees. The three fee legs exist in `pulse.trades` only from 2026-09-16 (0 % of rows on 09-15, 95.7 % on 09-17), so nothing before that date is recoverable by any query.

**Who consumes it (MEASURED in code).**
- Indexer HTTP `GET /pulse/token/{mint}`; board and terminal-room WebSocket frames; the server-side pulse filter.
- Frontend: the Trenches "F" pill, the token header and info drawer, and a user filter.
- Bots: the buy gate `min_global_fees_paid_sol`. An unknown or zero value blocks the buy. 48 of 2,610 bots use it (20 users): 13 running live with floors of 1 to 200 SOL, 29 paper, 6 dormant.
- The AI service can set that floor.

**Lifecycle (MEASURED).**

```text
LIVE PATH (already exists):
every trade at ingestion → add its fee to the card           registry/mod.rs:35078

THE QUERY:
coverage sweep settles a mint (reached_birth = true)
        ↓
rebuild_exec_fees_sql_bounded: sum the fee legs over pulse.trades
for the mint's whole life, deduplicated                      trade_backfill.rs:4084-4131
        ↓
one number
        ↓
raise-only write to the card (a lower value is refused and only counted)
        ↓
side effect: one row into pulse.exec_fee_inflated (no reader)
```

A settled mint is skipped for 24 h, but the "settled" map is process-local, so every restart re-opens every mint. A failed read or a card that moved during the query leaves the mint unsettled and it is retried.

**What the calls achieve (MEASURED, `st_indexer_exec_fee_rebuild_total`, 24 h):**

| Outcome | Calls | Share |
|---|---:|---:|
| unchanged | 27,011 | 77.5 % |
| refused_lower (no write) | 6,832 | 19.6 % |
| raised | 816 | 2.3 % |
| query_failed | 147 | 0.4 % |
| absent | 25 | 0.1 % |

97 % of calls write nothing. The 816 raises covered 653 mints; 624 of them were cards holding under 0.01 SOL, that is cards that had lost their total. 97 mints were raised more than once in the day. One example was raised from about 0 to 409.5 SOL three times in one day (four scans of about 31.5 GB each), and none of that mint's durable `pulse.token_card` rows held the raised value.

**Where the bytes go (MEASURED).**

| Age of the mint | Calls | Mints | TB | Killed |
|---|---:|---:|---:|---:|
| < 1 day | 32,317 | 31,670 | 0.37 | 0 |
| 1 to 14 days | 1,525 | 884 | 2.91 | 1 |
| ≥ 14 days | 998 | 543 | 4.55 | 146 |

1,234 calls (3.5 %) read 91 % of the bytes. All 147 kills are the 60-second limit, on old mints, and a killed read leaves the mint unsettled so it is retried. 419 mints have a start bound before 09-16: 823 calls and 4.16 TB, part of which reads rows whose fee legs are all zero.

**The 9.8 TB figure.** From 10-03 16:00 to 10-04 07:43 the rebuild bound was tripped ("off until restart" after one shadow disagreement, `ch_bounds.rs:573-596`) and every call ran unbounded: 23,505 calls and 23.95 TB in about 16 hours. Steady state with the bound on is 7 to 8 TB/day.

**Could it be computed once?** It already is, per trade, at ingestion. The writer also stamps the three legs on every live trade row. `pulse.token_card.global_fees_paid_lamports` exists since migration 0139 (10-03). What is missing is a durable copy that actually tracks the card: the docs admit re-adoption gaps, and the example above shows a raise that did not reach `token_card`. `pulse.mint_daily` carries only venue fees, not these legs.

**Five product questions.**
1. *Who needs it?* Viewers of the fee pill and "Global Fees Paid", users of the fee filter, and 48 bots with a fee floor.
2. *What answer?* One cumulative SOL total per token, from 09-16 onward.
3. *How fresh?* Live per trade, which ingestion already provides. The query adds no freshness; its result lands minutes to 24 h later.
4. *Change versus ask?* Asked 34,840 times a day; a write follows 2.3 % of the time, and about three quarters of those writes restore a value the card had lost.
5. *Should it exist?* Not as a recurring raw scan. A token's fee total should not be re-read from raw trades because memory forgot it.

**What should change upstream.** Make the card's total durable across eviction, re-adoption and restart. Then the recurring scan has nothing to do: essentially all 7.8 TB/day and the 147 kills go (INFERRED). Floor estimate if only the no-op and repeat calls went: 5 to 6 TB/day.

**`pulse.exec_fee_inflated`: REMOVE** (stop writing), unless someone commits to the manual repair its design doc describes. 76,901 mints are marked inflated (711 SOL in total). It costs about 4,300 parts and 34,700 rows a day and has no code reader.

**UNKNOWN.** Why cards reset to about 0 (eviction, snapshot miss or re-adoption was not traced). Whether a reconcile raise ever writes a `token_card` image (one mint says no). Why 954 mints are re-asked every 2 to 3 hours (raced plus failed explains only part). What tripped the bound on 10-03. Whether the deployed frontend matches the local checkout that was read (dated 09-17).

---

### 3C. Coverage lookups

`coverage_lookup` is not one query. It is 8 call sites and 7 statements, and the old query card had filed its most expensive arm as a footnote.

| Arm | Table really read | Calls | GB | Killed | Verdict |
|---|---|---:|---:|---:|---|
| `pool_coverage` | `pulse.trades` | 2,936 | 8,117.6 | 700 | **FIX UPSTREAM** |
| Unfloored mint probe | `pulse.trades` | 912 | 842.0 | 0 | **FIX UPSTREAM** |
| Floored / zero-confirm probe | `pulse.trades` | 18,914 | 0.4 | 0 | KEEP (disappears with the flag in §6) |
| Cohort earliest-trade | `pulse.coverage` | 9,228 | 21.4 | 0 | MOVE TO MEMORY |
| `prior_coverage` | `pulse.coverage` | 7,096 | 16.6 | 0 | MOVE TO MEMORY |
| **`coverage_lookup` total** | | 39,088 | 8,999.9 | 700 | |
| `terminal_completeness` | `pulse.coverage` | 233,453 | 527.4 | 0 | **MOVE TO MEMORY** |
| Coverage arm of `mint_daily_counters` | `pulse.mint_daily` | 84,901 | 808.5 | 9 | MOVE TO MEMORY for tokens born live; KEEP for the rest |

**What "coverage" means (MEASURED).** A `pulse.coverage` row asserts: "at this time the trade backfill probed this mint and `pulse.trades` held rows from slot A to slot B; `reached_birth = 1` means the oldest row is within 150 slots of the token's create slot". The only writer is the trade backfill, with a commit acknowledgement per row. The table is effectively write-once per mint (2.36 M of 2.48 M mints have one version). In memory, the card's `history_complete` flag is already set at a live create.

**The invariants** (the question the brief asked):

| Family | The invariant the indexer is trying to hold |
|---|---|
| `pool_coverage` | Before paying RPC credits to walk an adopted quote-asset card's primary pool, know the pool's oldest row in `pulse.trades` and its venue. |
| Mint coverage probe | Before settling a visible token (writing its coverage row) or starting a paid walk, know the earliest and latest slot and the row count ClickHouse durably holds, against the create slot. |
| `terminal_completeness` | Before telling an open terminal "full history loaded", know the newest coverage row for that mint. |
| `prior_coverage`, cohort earliest-trade | Before writing a row that could regress `reached_birth`, or reconstructing a cohort, know what `pulse.coverage` already holds. |

**If the answer is wrong.** Mint probe, false "complete": the token settles for 24 h with no walk, and counters, chart depth and the sniper/bundler cohorts are silently short. False "missing": a redundant paid RPC walk. Terminal completeness: only the chart's "preparing" badge and one chart refetch; no bot or trading path reads it. Pool coverage: nothing, today, because no walk starts.

#### `pool_coverage`: 8.1 TB/day for a decision that never changes

- **Trigger (MEASURED).** A trade arrives for a known quote asset (mSOL, jupSOL, RNDR, the xStocks and similar, about 460 mints) whose card is not in the registry; the card is adopted and a backfill is requested (905 a day). The sweep then probes the mint and its primary pool.
- **The query.** `min(slot), max(slot), count(), argMax(venue, slot)` from `pulse.trades` for one mint and pool, bounded only below by the mint's lifecycle floor, which for these assets is months back. Per call: 43.7 M rows, 2.76 GB, 143 parts, 48 partitions (max 118).
- **The decision it feeds.** Walk the pool only if its oldest slot differs from the proven birth and the venue is decodable.
- **What happened in 7 days (MEASURED, re-checked).** `walk_requested` 2,006; `walk_held_no_decoder` 372; `walk_held_no_primary` 71; **`walk_pool_address` 0, `walk_pool_birth_reached` 0.** No pool walk started. One pair checked by hand returns the same answer on each of its 30 calls a day.
- **Kills.** 700 server-side kills at exactly 5.00 s and 682 matching client timeouts. Killed calls read 3.56 TB. A timed-out pair is retried every 300 s with no backoff (the failure ledger covers only the mint probe). 83 pairs never answered once: 509 calls, 2.7 TB.
- **Trend.** 0.81 TB on 09-30, the day it shipped; 6.06 TB on 10-04; distinct mints 150 → 381.
- **Should it exist?** Not in this form. Whether these assets need pool history at all is a product question (§6).

#### Mint coverage probe

Three steps per unsettled visible mint, every 30 s sweep:
1. Read the rollup (`pulse.mint_daily`): 84,901 calls; 64,937 served, 19,064 answered "zero, but the zero-authority flag is off".
2. A cheap floored confirm on raw trades: 18,914 calls, 387 rows each.
3. An unfloored raw scan when the confirm is non-empty or the mint is unanchored: 912 calls, 0.84 TB, 110 partitions per call.

72 % of the mints whose coverage row was written that day were *created* that day: the indexer wrote their trades minutes earlier, then asked ClickHouse for their bounds. The 24 h "settled" map is in memory only, so every deploy re-probes everything.

#### `terminal_completeness`: 233,453 calls for about 12 viewers

- **Trigger (MEASURED).** A status push lane, every 5 s, up to 32 room slots per tick, for every live room whose remembered verdict is not "complete". Rooms are pre-warmed, not opened by viewers: 1,350 to 2,000 active rooms against an average of 11 to 12 viewers. HTTP `/status` and `/open` are 980 calls a day, 0.4 % of the family.
- **The query.** The newest `pulse.coverage` row for one mint, with a new client per call.
- **What it finds.** 69.4 % of calls return no row. 68 % repeat with the same answer as the previous call. 25,654 mints were absent on every call (148,517 calls, 64 % of the family). The answer changed 10,937 times in the day, each mint once.
- **What the indexer already has.** It is the sole writer of `pulse.coverage` and receives a commit acknowledgement for every row. No structure keeps "latest coverage row per mint".

**Cheapest reliable mechanism (judged against the invariants):**

| Mechanism | Restart | Two-pod cutover | Heal writes old data |
|---|---|---|---|
| In-memory map of the latest coverage row, updated on the writer's commit acknowledgement, reading through to ClickHouse on a miss | Safe: an empty map means one read per mint, the same answer as today | Safe if the lanes are leader-only (INFERRED for the status lane; not proven for the trade backfill) | Safe: heals write trades, not coverage rows |
| Card flag `history_complete` as a shortcut | Lost by design; falls back to the read | Same | One-way, never regresses |
| Redis | Survives | Shared | Second store to keep consistent |
| Writer metadata (first and last acked slot per mint) | Lost | Per pod | Exact only for mints this process wrote from birth |
| Keep the ClickHouse read | Safe | Safe | Safe; costs 2.2 TB/day |

The in-memory map with read-through preserves each invariant, because a miss degrades to exactly today's query. For the mint probe, memory is exact only for tokens born live in this process; the rollup read stays for adopted and restored tokens.

**Expected effect (INFERRED).** `pool_coverage` 8.12 TB → about 0 and 700 kills → 0. Unfloored probe 0.84 TB → about 0. Rollup coverage arm 0.81 → about 0.23 TB. `terminal_completeness` 527 GB → at most 145 GB (one read per distinct mint), or about 2 GB if only viewed rooms are read. Area total 10.3 TB → 0.25 to 0.4 TB/day.

**UNKNOWN.** Why no pool walk ever starts (candidates in code: the single in-flight slot is always busy, or the decision is coverage-only; no metric for slot occupancy). Why adopted cards leave the registry and are re-adopted about twice a day. Whether the trade backfill is strictly leader-only during cutover. How often `reached_birth` flips 0 → 1 for a mint that already had a row.

**Observation, not verified live and not filed:** the pushed status frame builds its verdict from the coverage row only, while HTTP `/status` uses the card flag. For a token born live with no coverage row, the push appears to say "partial", which the frontend renders as "stalled", where `/status` says "complete".

---

### 3D. Unnamed "ops" and unlaned statements

**All identified. None is monitoring.**

**How a statement gets its lane (MEASURED, rollup SQL).** First match wins: database user `ops_mcp_ro` → `ops`; user `st_ai_ro` → `ai`; a `lane=` stamp in `log_comment` → that lane; priority 1 → interactive, 10 → background; otherwise `unlaned`.

| Statement(s) | What it is | Who runs it | Cadence | Cost that day | Who uses the result | Verdict |
|---|---|---|---|---:|---|---|
| Hashes `1548…`, `1808…`, `5376…`, `1769…` and four prototypes | One scripted "ATH / wick outlier" sweep over `pulse.candles_1m`, paged by hash bucket; each page reads ~70 M rows, 365 partitions, returns ~80 to 100 rows | The ops MCP `ch_query` tool, from an agent session. Token label "This is for prakhar" made 1,693 of 1,739 MCP calls since the tool's last restart (INFERRED attribution: the database sees one shared user) | One-off, 06:04 to 06:52 UTC on 10-05 | 4.06 TB in one hour (83 % of the lane) | That session only | **FIX UPSTREAM** (the tool) |
| 35 further `ops_mcp_ro` statements, 1 to 4 calls each | Fee and tip audits on `pulse.trades`, pool joins, reserve quantiles | Same tool | One-off, 10-04 evening and 10-05 early | ~0.69 TB | That session only | **FIX UPSTREAM** (the tool) |
| Hash `1050…` (unlaned, 0.59 TB) | A "trade visibility lag" probe: `max(ingest_time)` with no partition bound; each call read 1.84 billion rows and 500 partitions | A Claude Code session on Anand's laptop through kubectl exec, 40 loop iterations in 140 s on 10-04 12:30 | One-off | 0.59 TB | Nobody after the session | **REMOVE** (bound it if repeated) |
| `ai` lane: `ai_token_summary`, `ai_token_traders`, `ai_pulse_window`, `ai_migrations` | Token facts for AI chat tools | st-api for the AI service (`st-api/src/routes/internal_ai.rs`) | User-driven, ~1,000 a day | 0.13 TB; 91 GB from one statement that counts 30 days of trades | AI chat answers | **KEEP**; **PRECOMPUTE or CACHE** the 30-day count |
| Burn ledger | Folds `system.query_log` hourly, exports `st_indexer_ch_burn_*` | st-indexerd, 300 s tick | Recurring | ~4 GB/day | 5 alerts, the workload dashboard | **KEEP** |
| Scoreboard exporter | Reads `ops.ch_scoreboard_*` | st-indexerd, 300 s tick | Recurring | 0.23 GB/day | ~40 recording rules, the scoreboard dashboard | **KEEP** (give it a shape name; today it stamps `unattributed`) |
| Rollup CronJob (hourly folds and the daily duplicate and fork checks) | Fills `ops.ch_*` | CronJob `clickhouse-workload-rollup` | Hourly; checks daily | ~26 GB/day; the two daily checks 4.6 GB and ~12 s | Scoreboard; three of its tables had no reader in 3 days | **KEEP** |

**Facts that matter (MEASURED).**
- Real steady-state monitoring is about **31 GB/day, 0.05 % of reads**. The measurement added on 10-02 is 13.7 GB/day of that.
- There is no ClickHouse exporter and no Grafana panel that queries ClickHouse (0 of 42 dashboards).
- `ops_mcp_ro` reads carry no `log_comment`, no byte or row read limit, and no priority. The only limits are 30 s and 501 result rows. Over seven days it read 87 to 4,166 GB/day (median ~709), with 8 to 65 failed calls a day.
- Every expensive statement in these lanes is one-off. As a class, ad-hoc analysis on production is a daily event.

**Five product questions (the class "ad-hoc analysis on production").**
1. *Who needs it?* Engineers and their agent sessions, investigating.
2. *What answer?* Varies; exploratory.
3. *How fresh?* Rarely needs to be live. Most of these questions would be answered equally well from a copy.
4. *Change versus ask?* Not applicable.
5. *Should it exist?* Yes as an activity; not unbounded, unattributed and at normal priority on the serving node.

**What should change upstream (options at the tool; not applied):** stamp `log_comment` with `lane=ops`, a shape and the caller's token label; add read byte and row limits; run at background priority; cap concurrency; or point it at a non-production copy.

**UNRESOLVED.** Which person or session ran each MCP burst: the database sees one shared user with no comment, the MCP audit log records only mutating calls, and its stats give per-token totals only since the last restart. The purpose of the ATH sweep is inferred from its SQL text. Readers of the three unread `ops.ch_*` tables beyond the 3-day window checked.

---

## 4. Query-family verdict table

### 4.1 Verdicts

| Query family | Cost/day | Consumer | Verdict | Reason | Expected after (INFERRED) |
|---|---:|---|---|---|---:|
| `counters_rebuild` | 26.44 TB | The indexer, auditing its own rollup read | **FIX UPSTREAM** | 99.9 % are post-write verifications of an answer already served; lifetime scans; marks set before dedup and re-set on requeue | 0.3 TB (scoped verify) to 3 TB |
| `counters_bound_shadow` | 0.26 TB | The indexer | **REMOVE** with the bounded raw read it guards | Sampled check of the lifecycle floor | 0 |
| `mint_daily_counters` (counters arm) | 0.47 TB | Token cards | **KEEP** | The rollup doing its job | 0.47 TB |
| `exec_fee` | 7.83 TB | Fee pill, filter, 48 bots (through the card) | **FIX UPSTREAM** | Re-reads a total ingestion already computed; exists because the card forgets it | ~0 |
| writes to `pulse.exec_fee_inflated` | 4.3 k parts | Nobody | **REMOVE** | No reader; repair never built | 0 |
| `coverage_lookup` / pool arm | 8.12 TB | Nobody today | **FIX UPSTREAM** | Gates a pool walk that did not start once in 7 days; retried every 5 min | ~0 |
| `coverage_lookup` / unfloored mint probe | 0.84 TB | Backfill scheduler | **FIX UPSTREAM** | Runs because the zero-authority flag is off or the mint is unanchored | ~0 |
| `coverage_lookup` / zero-confirm | 0.4 GB | Backfill scheduler | **KEEP** | Cheap | same |
| `coverage_lookup` / prior + cohort arms | 38 GB | Backfill, cohort lane | **MOVE TO MEMORY** | Rows this process wrote | ~0 |
| `mint_daily_counters` (coverage arm) | 0.81 TB | Backfill scheduler | **MOVE TO MEMORY** (born live) / **KEEP** (adopted, restored) | 72 % of settles are same-day-born mints | 0.23 TB |
| `terminal_completeness` | 0.53 TB | Chart "preparing" badge | **MOVE TO MEMORY** | 233 k calls for ~12 viewers; sole writer is this process | 2 to 145 GB |
| Ops MCP ad-hoc (`ops` lane) | 4.91 TB that day; median ~0.7 | Engineers' agent sessions | **FIX UPSTREAM** (tool limits, attribution, or a copy) | Unbounded, unattributed, on the serving node | < 0.1 TB on prod |
| Unlaned freshness loop | 0.59 TB | Nobody | **REMOVE** | One-off unbounded probe | 0 |
| `ai_*` (AI chat tools) | 0.13 TB | AI chat | **KEEP**; **PRECOMPUTE/CACHE** one count | User-facing | 0.04 TB |
| Burn ledger, scoreboard exporter, rollup CronJob | 0.03 TB | Alerts and dashboards | **KEEP** | Cheap and used | same |
| **Sum of the four areas** | **50.4 TB** | | | | **~1.5 to 5 TB** |

So roughly **45 TB/day** would no longer be read. That is a forecast from measured shares, not a measurement, and it depends on the decisions in §6.

### 4.2 Workload map fields (Step 1E)

Values are for the measurement window. "n/m" = not measured.

**Counters group**

| Field | `counters_rebuild` | `counters_bound_shadow` | `mint_daily_counters` |
|---|---|---|---|
| Reader | indexer, background | indexer, background | indexer, background |
| Code owner | `st-indexer/src/trade_backfill.rs:4589` (`rebuild_counters`), `ch_bounds.rs` | same | `st-indexer/src/mint_daily.rs` |
| Trigger | gap healer 30 s sweep; coverage commit; walk settle; heal finish; then "mint stamped in last 3,600 s" | 1 % of raw reads | every counter rebuild; coverage sweep |
| Product use case | audit of the rollup read behind card counters | audit of the lifecycle floor | lifetime counters and coverage bounds |
| Tables read | `pulse.trades` | `pulse.trades` | `pulse.mint_daily` |
| Frequency/day | 20,026 | 210 | 148,521 |
| Bytes/day | 26.44 TB | 0.26 TB | 1.45 TB |
| Rows read/call | 10.77 M | 18.09 M | 171 k |
| Rows returned/call | 0.856 | 1 | 0.999 |
| p50 / p95 / p99 ms | 16 / 15,011 / 60,006 | 1,142 / 3,975 / 7,511 | 16 / 44 / 92 |
| Killed/day | 2,875 | 0 | 13 |
| Parts/query avg (p95) | 44.4 (297) | 194 (258) | 41.7 (47) |
| Partitions/query avg (p95, max) | 11.6 (94, 128) | 90.1 (115, 119) | 17.1 (18, 19) |
| Required freshness | minutes; not time-critical | none | at rebuild time |
| How often the answer changes | applied result differs 475×/day, mostly 1 to 5 trades | 2 disagreements in 7 d | with every trade |
| Current source of truth | `pulse.mint_daily` (rollup); raw trades as referee | raw trades | `pulse.mint_daily` |
| Why ClickHouse | the only durable copy of raw trades | same | the rollup lives there |
| Should it exist? | not in this form | no, once the bounded raw read goes | yes |
| Direction | FIX UPSTREAM | REMOVE | KEEP |
| Evidence | `counters/13`, `/24`, `/40`, `/01`, `/30`, `/31` | `counters/40`, `/04` | `counters/40` |

**Exec fee and coverage group**

| Field | `exec_fee` | `coverage_lookup` pool arm | `coverage_lookup` unfloored probe | `terminal_completeness` | `mint_daily_counters` coverage arm |
|---|---|---|---|---|---|
| Reader | indexer, background | indexer, background | indexer, background | indexer, on behalf of terminals | indexer, background |
| Code owner | `trade_backfill.rs:4084-4131` | `trade_backfill.rs:5838`, `:12074` | `trade_backfill.rs` (coverage probe) | `terminal/completeness.rs:110-150`, `terminal/resync.rs:766-831` | `mint_daily.rs` (`coverage_durable`) |
| Trigger | coverage sweep settles a mint | adoption of a quote-asset card; retry every 300 s | rollup zero with flag off, or unanchored mint | 5 s status lane, ≤ 32 rooms/tick over pre-warmed rooms | 30 s sweep over unsettled visible mints |
| Product use case | "Global Fees Paid" on cards; bot fee floor | decide whether to walk a pool's history | decide settle or walk | chart "preparing full history" badge | decide settle or walk |
| Tables read | `pulse.trades` | `pulse.trades` | `pulse.trades` | `pulse.coverage` | `pulse.mint_daily` |
| Frequency/day | 34,840 | 2,936 | 912 | 233,453 | 84,901 |
| Bytes/day | 7.83 TB | 8.12 TB | 0.84 TB | 0.53 TB | 0.81 TB |
| Rows read/call | 1.67 M finished; 111 M killed | 43.7 M | 17.5 M | 40.6 k | 174.9 k |
| Rows returned/call | 1 | 1 | 1 | 0.306 | 1 |
| p50 / p95 / p99 ms | 9 / 450 / 9,040 | 2,267 / 5,001 / 5,006 | 993 / 1,488 / 1,916 | 3 / 8 / 14 | 16 / 31 / 57 |
| Killed/day | 147 | 700 | 0 | 0 | 9 |
| Parts/query avg (p95) | 6 (21); killed 337 (521) | 142.7 (342) | 233.1 (251) | 6.8 (9) | 43.1 |
| Partitions/query avg (max) | 2.2 (113); killed 75.5 | 47.8 (118) | 110.6 (116) | 1 | 17.9 |
| Required freshness | live per trade (met by ingestion, not by this query) | minutes | at settle time | seconds; frontend tolerates 15 s | at settle time |
| How often the answer changes | 816 raises/day (2.3 %) | 0 walks in 7 d; decision constant | ~1 per mint lifetime | 10,937 flips/day, each mint once | 48,339 coverage rows/day |
| Current source of truth | the card (memory), fed at ingestion | raw trades | raw trades | `pulse.coverage` | `pulse.mint_daily` |
| Why ClickHouse | the card forgets; raw trades carry the legs | no per-pool first slot kept anywhere | rollup would not vouch for "zero" | nobody keeps the latest row in memory | durable bounds for adopted mints |
| Should it exist? | no, as a recurring scan | no, in this form | no | no, as a hot-path query | yes for adopted/restored; no for born-live |
| Direction | FIX UPSTREAM | FIX UPSTREAM | FIX UPSTREAM | MOVE TO MEMORY | MOVE TO MEMORY / KEEP |
| Evidence | `exec-fee/01`, `/02`, `/04`, `/07`, `/08` | `coverage/05`, `/06`, `/07`, `/14`, `/33` | `coverage/24`, `/28` | `coverage/16`, `/20`, `/22`, `/23` | `coverage/26`, `/30`, `/31` |

**Ops group**

| Field | Ops MCP sweep (4 hashes) | Unlaned freshness loop | `ai_token_summary` (heavy hash) | Rollup CronJob + burn ledger + exporter |
|---|---|---|---|---|
| Reader | ops MCP `ch_query`, user `ops_mcp_ro` | kubectl exec, user `trenchers` | st-api for the AI service | CronJob; st-indexerd |
| Code owner | `trenchers-ops/src/lib/mcp/clickhouse.ts` (the tool); SQL written ad hoc | none (shell loop in a session) | `st-api/src/routes/internal_ai.rs:1861` | `k8s/frankfurt/data/clickhouse-workload-rollup.yaml`; `st-indexer/src/ch_burn_ledger.rs`, `ch_scoreboard.rs` |
| Trigger | a person's agent session | a person's agent session | AI chat tool call | hourly / 300 s |
| Product use case | exploratory audit | exploratory probe | AI answers about a token | alerts and scoreboard |
| Tables read | `pulse.candles_1m`, `mint_price_summary`, `token_card` | `pulse.trades` | `pulse.trades` | `system.query_log`, `part_log`, `ops.*`, one day of `pulse.trades` |
| Frequency/day | 915 on 10-05 only | 40 on 10-04 only | ~670 | ~2,900 |
| Bytes/day | 3.63 TB (one-off) | 0.59 TB (one-off) | 0.09 TB | 0.03 TB |
| Rows read/call | 68 to 74 M | 1,842 M | 7.1 M | small |
| Rows returned/call | 79 to 98 | 1 | 1 | n/a (inserts) |
| p50 / p95 / p99 ms | ~1,850 / ~3,300 / ~5,200 | 2,976 / 4,047 / 11,018 | 222 / 785 / 1,296 | n/m |
| Killed/day | 8 timeouts in the burst hour | 0 | 0 | 0 |
| Parts/query | ~700 | 1,663 | 69 | n/m |
| Partitions/query | 365 | 500 | 31 | 1 for the daily checks |
| Required freshness | none | none | minutes | hourly |
| How often the answer changes | n/a | n/a | with trades | n/a |
| Current source of truth | n/a | an ingest-lag metric may already answer it (INFERRED) | raw trades | system logs |
| Why ClickHouse | convenience: the only place the data is | convenience | no rollup with the 30-day count | the logs live there |
| Should it exist? | as an activity yes; not unbounded on prod | no | yes | yes |
| Direction | FIX UPSTREAM (tool) | REMOVE | KEEP; PRECOMPUTE/CACHE | KEEP |
| Evidence | `ops/11b-cost-table-compact.txt`, `ops/00-README-sources.txt` | same | same | `ops/20-consumers-dashboards-alerts.txt` |

---

## 5. Root-cause candidates

Queries that are symptoms. Each line is the upstream behaviour, then what it costs. These are candidates to fix at the cause, not queries to tune.

| # | Upstream behaviour | Symptom in ClickHouse | Cost/day |
|---|---|---|---:|
| RC1 | The post-write verify re-derives a mint's whole lifetime when only a few healed rows were written | `counters_rebuild` wide scans | 23.6 TB, 2,856 kills |
| RC2 | Mints are marked "recently written" at accept, before dedup, and re-marked on every requeue | the same mints verified all day; 583 never finish | 14.5 TB (inside RC1) |
| RC3 | The lifecycle floor is wrong for adopted and old mints, so the bounded raw read under-counts; disagreements are never repaired | repeated false disagreements; the "referee" is the wrong side | correctness; feeds RC1 |
| RC4 | Heal and backfill writers can re-insert rows the rollup then folds twice | the reason a verify exists at all | ~15,300 rows/day drive 20 k scans |
| RC5 | The token card loses its "Global Fees Paid" total (eviction, re-adoption, restart); the durable copy does not track it | `exec_fee` re-reads raw trades | 7.8 TB, 147 kills |
| RC6 | "Settled" state for exec fee and coverage lives only in process memory | every deploy re-opens every mint | part of RC5 and of the coverage probe |
| RC7 | A safety bound switches itself off for the whole process "until restart" after one disagreement | 16 hours of unbounded exec-fee scans on 10-03/04 | 23.95 TB in one episode |
| RC8 | The pool probe gates a walk that never starts, and a timed-out probe is retried every 5 min with no backoff | `coverage_lookup` pool arm; growing 7× in five days | 8.1 TB, 700 kills |
| RC9 | `CH_ZERO_AUTHORITATIVE=0`: the rollup will not vouch for "no rows" | 19,064 refusals → confirm reads → 912 unfloored raw scans | 0.84 TB |
| RC10 | The status lane polls ClickHouse for ~2,000 pre-warmed rooms, for rows this process wrote | `terminal_completeness` | 0.53 TB, 233 k calls |
| RC11 | The ops MCP read path has no byte limit, no attribution and normal priority | bursts of multi-TB ad-hoc scans on the serving node | 0.1 to 4.2 TB (median 0.7) |
| RC12 | The scoreboard's "rollup refused" ratio counts a door that is closed by construction | the 36.5 % figure misleads; it is our metric's defect | no bytes; wrong signal |

Legitimate product queries, for contrast: `mint_daily_counters` (counters), the AI chat tools, and the monitoring jobs. None of the four areas contained a user-facing query that needs raw trades.

Defects among these have **not** been filed in `architect/redesign/FINDINGS.md`. That ledger takes verified defects only and assigns IDs; filing is a separate action for Anand to approve.

---

## 6. Questions that need a human answer

Only what code and production evidence cannot settle.

**Product**
1. **Counters:** is a 1 to 5 trade overcount (about 0.01 %) on roughly 250 cards a day acceptable in exchange for about 26 TB/day of reads? This decides between narrowing the verify (keeps the guarantee) and sampling or switching it off.
2. **Global Fees Paid:** is "since 2026-09-16, or since first seen" acceptable as the permanent definition? If yes, history scans of older mints have no purpose.
3. **Inflated fee cards:** 76,901 cards show more than the raw trades support (711 SOL in total), and an inflated card passes a bot's fee floor wrongly. Will these be repaired? If not, the bookkeeping for it serves no one.
4. **Bots with a fee floor (13 live):** how long may the fee total be understated (which blocks buys) after a card is re-adopted: minutes, or hours?
5. **Quote-asset cards (mSOL, jupSOL, xStocks, about 460 mints):** do they need deep pool history, or is live-only acceptable? Today the read cost is paid and no history is delivered.
6. **"Preparing full history" badge:** should it be maintained for rooms nobody is viewing?

**Engineering decisions for Anand**
7. **`CH_ZERO_AUTHORITATIVE`:** turn it on in production? Its shadow shows 229 agree, 0 disagree in 7 days. It removes the 19 k refusals a day behind RC9.
8. **Ad-hoc analysis:** should it run on the production node at all, or on a copy? At minimum, limits and attribution at the ops MCP.
9. **Coverage re-verification:** is "re-probe everything after every deploy" intended, or an accident of where the settled map lives?
10. **Scoreboard:** redefine the rollup-refused metric to exclude the door that is closed by construction, so the acceptance criterion measures the gate.

---

## 7. Step 1 verdict

```text
Queries to KEEP:
  mint_daily_counters (counters arm)                      0.47 TB
  coverage_lookup / zero-confirm probe                    0.4 GB
  mint_daily_counters coverage arm, for adopted and
    restored mints only                                   ~0.23 TB
  ai_token_traders, ai_pulse_window, ai_migrations        0.03 TB
  burn ledger, scoreboard exporter, rollup CronJob,
    daily duplicate and fork checks                       0.03 TB

Queries to PRECOMPUTE:
  ai_token_summary 30-day trade count (or CACHE)          0.09 TB

Queries to CACHE:
  (none as a first choice; see MOVE TO MEMORY)

Queries to MOVE (to memory):
  terminal_completeness                                   0.53 TB, 233 k calls
  coverage_lookup / prior_coverage and cohort arms        0.04 TB
  mint_daily_counters coverage arm, for mints born live   ~0.58 TB

Queries to REMOVE:
  counters_bound_shadow (with the bounded raw read)       0.26 TB
  unlaned freshness loop                                  0.59 TB (one-off)
  writes to pulse.exec_fee_inflated                       4.3 k parts/day

Queries requiring UPSTREAM FIX:
  counters_rebuild        verify scope and marking        26.44 TB, 2,875 kills
  exec_fee                durable card total              7.83 TB, 147 kills
  coverage_lookup / pool  probe for a walk that never
                          starts; retry without backoff   8.12 TB, 700 kills
  coverage_lookup /
    unfloored probe       zero-authority flag, anchoring  0.84 TB
  ops MCP ad-hoc reads    limits, attribution, or a copy  0.1 to 4.2 TB

Queries requiring PRODUCT DECISION before the fix is chosen:
  counters_rebuild        question 1 (narrow vs sample vs off)
  exec_fee                questions 2, 3, 4
  coverage_lookup / pool  question 5
  terminal_completeness   question 6
```

**None of the four areas contains a query that the future schema must be designed around.** Every expensive statement here is the indexer auditing, re-deriving or rediscovering something, or an unbounded ad-hoc scan.

### Completion criteria

| # | Criterion | State |
|---|---|---|
| 1 | Four areas traced end to end | Done |
| 2 | Consumers known or proven unknown | Done. Counters: the card fields, with the screen INFERRED. Exec fee: routes, frames, frontend, bots. Coverage: scheduler and the chart badge. Ops: sessions; per-person attribution UNRESOLVED with what was checked |
| 3 | Triggers known | Done |
| 4 | Product requirements understood | Done, with six product questions open (§6) |
| 5 | Production costs quantified | Done (§2, §4.2) |
| 6 | Reason each query exists understood | Done |
| 7 | Preliminary verdict for each | Done (§4.1, §7) |
| 8 | Root-cause queries separated from product queries | Done (§5) |
| 9 | The 3.6 TB unnamed ops workload identified | Done: one ad-hoc sweep through the ops MCP |
| 10 | Only genuinely unresolved questions handed over | Done (§6) |
| 11 | No production data or schema changed | Confirmed: read-only |
| 12 | No schema redesign in this step | Confirmed |

### Notes on the measurement itself

- One agent ran a spot-check SELECT on production that read about 509 M rows / 60 GiB and took about 135 s (four mints, no slot bound). It was read-only, completed, and was not repeated. It is the same class of unbounded ad-hoc read §3D describes.
- The window ran the previous indexer image. Q-F1 (PR #3014) went live at 08:21 UTC on 10-05 and changes the gap healer's rebuild deadline; the counters numbers should be re-measured after 24 h on the new image.
- The frontend was read from local checkouts (dated 09-17 and 10-04), not confirmed against what is deployed.

**Stopped here.** Step 2 (access-pattern map) is not started.
