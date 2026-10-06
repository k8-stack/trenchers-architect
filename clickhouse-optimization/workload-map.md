# ClickHouse workload map (redesign Step 1)

**Written:** 2026-10-05 · **Status:** Step 1 COMPLETE (all in-scope families); stopped before Step 2 as instructed
**Plan:** `01-redesign-plan.md` (step A1) · **Brief:** `redesign/00-BRIEF.md`
**Scope of this step:** decide what work should exist. No schema, sort key, partition, index, projection, view or production query was changed or designed.
**Evidence:** `evidence/2026-10-05-A1/{counters,exec-fee,coverage,ops}/` and `evidence/2026-10-05-step1b/{backfills,cohorts,price-candles,traders-terminal,holders,point-lookups}/` (every SQL and PromQL with raw output, and code references at the deployed commit). Summary numbers below were re-checked independently against `ops.ch_query_shapes_hourly` and Prometheus.

**Measurement window:** 2026-10-04 08:00 → 2026-10-05 08:00 UTC, unless stated. That window ran indexer image `c26c8d42`. Image `af9b3b44b` (which carries Q-F1) went live at 08:21 UTC on 10-05; the code paths analysed here are the same in both except the gap healer's rebuild deadline. Code references are `file:line` at `af9b3b44b`.

Labels used: **MEASURED** (a production number or code read at the deployed commit), **INFERRED** (reasoned from measured facts), **UNKNOWN** (checked and not determinable; what was checked is stated).

---

## 1. Executive summary

Step 1 is complete. **67.9 of the 68.7 TB read each day (98.8 %) is mapped**, across ten areas and about 110 distinct statements. Every family was traced from its trigger to its consumer and split by statement, because one family name usually hides several unrelated callers.

**The headline.** Only about **2 TB/day (3 %)** is work that should stay as it is. Everything else is the indexer re-checking, re-deriving, rediscovering or retrying something, a job with no consumer, a monitor or script counted as a user, or an unbounded ad-hoc scan.

| Verdict | TB/day | Share | What it is |
|---|---:|---:|---|
| FIX UPSTREAM | 57.0 | 83 % | A cause elsewhere makes the query run: verify policies, lost in-memory state, distrusted stored answers, retry loops, an unbounded tool |
| PRECOMPUTE | 3.4 | 5 % | A running total or fixed fact re-derived from raw data on every ask |
| REMOVE | 3.2 | 5 % | No consumer, or a duplicate of another query |
| MOVE TO MEMORY | 2.7 | 4 % | The process asks ClickHouse for what it wrote or parsed itself |
| KEEP | 2.0 | 3 % | Real product reads, the working rollup reads, real monitoring |
| CACHE | 0.03 | | One negative-cache policy |

**Forecast (INFERRED from measured shares; not a measurement).** If the verdicts were carried out, daily reads would fall from 68.7 TB to roughly **4 to 7 TB**, and lost queries from about 4,000 a day to a few dozen, **before any table is redesigned**. Nearly all lost queries sit in families whose verdict is FIX UPSTREAM or REMOVE. The redesign's read target (< 5 TB) is therefore mostly a question of removing work, and the schema steps should be sized for the workload in §8, not for today's.

**What the first belief got wrong, family after family.**
- Counters rebuild is a post-write audit, not a gate fallback (§3A). The "36.5 % refused" metric is an artefact.
- Exec fee re-reads a total computed at ingestion (§3B).
- "Coverage lookups" are mostly a pool probe for a backfill that never runs (§3C).
- The "ops" lane is ad-hoc analysis through the ops MCP; monitoring is 31 GB/day (§3D).
- The transfers backfill's cost is a "did my rows land" check that has never found a loss (§3E).
- Cohort scans re-read launches whose result is already stored (§3F).
- Candle repair mostly rebuilds candles that were already right; Q-F1 made its two statements cheaper while the release made the batch dearer (§3G).
- About 70 % of "interactive" chart queries and 97 % of tape reads are our own rooms and our own canary; "search" was one scripted sweep (§3G, §3H).
- 96 % of holder reads feed lanes that have served nothing in 30 days (§3I).
- The largest point-lookup block is a retry loop on a fact that does not exist (§3J).

**Ten causes explain almost all of it** (§5): state that lives only in process memory and is lost on every restart; card eviction followed by "thin" re-adoption; stored answers the indexer wrote itself but does not trust or read back; verification and shadow lanes with no consumer and no end; retry loops on answers that cannot change; one distrust flag (`CH_ZERO_AUTHORITATIVE=0`); non-user traffic counted as user traffic; ingestion at Processed commitment; jobs that recompute everything when only the newest slice changed; and unattributed callers.

**A lesson for the plan.** Q-F1 tuned four queries on the current tables. Measured after deploy: it removed 6 % of the transfers-backfill family, and candle repair became more expensive per batch because the same release added work. This is the trap `01-redesign-plan.md` §4 now forbids, and the evidence supports the rule.

### The first four areas in detail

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

All ten areas (same window):

| Area | Section | TB/day | Removable by the verdicts (INFERRED) |
|---|---|---:|---:|
| Counters rebuild | 3A | 26.7 | ~24-26 |
| Coverage lookups | 3C | 10.3 | ~10 |
| Exec fee | 3B | 7.8 | ~7.8 |
| Ops MCP ad-hoc and unlaned one-off | 3D | 5.5 | ~5 (bursty) |
| Cohort, bundle, dev, insider | 3F | 5.2 | 4.4-4.9 |
| Transfer backfill and repair | 3E | 3.5 | 2.8 now; 3.2 when the job ends |
| Trader and terminal reads | 3H | 3.3 | ~2.9 |
| Price, ATH, candles | 3G | 3.2 | ~3.0 |
| Holder data | 3I | 1.3 | ~1.28 |
| Point lookups and identity | 3J | 1.0 | ~0.8 |
| **Mapped** | | **67.9** | **~61-64** |
| Not mapped (below the scope thresholds) | | 0.8 | |

---

## 3. The investigations

### 3A. Counters rebuild

> **Added by the R1 analysis (2026-10-05, `redesign/R1-R2-counters-and-fees.md` §2, evidence `evidence/2026-10-05-R1R2/counters/`):** the daily rollup equals the stored trade rows exactly on 10 of 10 closed days, so it is not double-folding; the ~470 daily disagreements are the two sides counting different identities (stored rows against distinct signatures, for transactions stored at two slots) plus the lifecycle floor; the copy with real errors is the in-memory card (540 trades applied twice in the window, raise-only, zero after eviction). The proposed design is in that document.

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
3. **Ruled out by requirement R1 (2026-10-05): the cost may not be removed by disabling or sampling verification.** Kept for the record: switch the policy off or sample it: `CH_SHADOW_VERIFY_POST_WRITE=0` is an existing flag and removes about 26.2 TB/day. What is given up: on about 250 mints a day a card could be raised by typically 1 to 5 extra trades. This is a product and risk decision (§6).
4. Fix the lifecycle floor for adopted and old mints. It makes the raw side wrong in the large disagreements. A correctness fix, not a byte saving.

**Siblings.** `counters_bound_shadow` (0.26 TB): REMOVE together with the bounded raw read it guards; until then it is the only thing that catches wrong floors. `mint_daily_counters` (1.45 TB, 148,521 calls): KEEP; it is the rollup doing its job (its coverage arm is judged in §3C).

**UNKNOWN.** How often the card itself changes (the apply result is not counted by any metric). How many stamped mints really received a new row. Whether the new image changes the healer's share (in the first 36 minutes after the 08:21 deploy there were no healer rebuilds; re-measure after 24 h before quoting 26 TB as current). Why `rollup_repair` shows no activity despite about 470 disagreements a day. The true split of the 250 disagreeing mints between real inflation and floor artefact (four were checked).

---

### 3B. Exec fee

> **Corrections from the R2 analysis (2026-10-05, `redesign/R1-R2-counters-and-fees.md` §3.2, evidence `evidence/2026-10-05-R1R2/fees/`):** (1) the statement below that a raised value "did not reach the durable row" is not a defect: the durable column (`pulse.token_card.global_fees_paid_lamports`, migration 0139) first existed on 2026-10-05 08:24 UTC, after this window. (2) The "76,901 inflated cards" are a measurement artefact for recent cards: in 52 of 52 sampled cases the card equalled or trailed the raw rows by block time; the check read ClickHouse 3 to 6 s behind the card. The verdict (FIX UPSTREAM, make the total durable) is unchanged.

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

### 3E to 3J · The remaining families

Six more groups, 35 families, **17.5 TB/day**. Evidence: `evidence/2026-10-05-step1b/{backfills,cohorts,price-candles,traders-terminal,holders,point-lookups}/`. Same window as above. Per-statement costs, the main outcome counters, the environment flags and the disabled-rollup code path were re-checked independently. One shape id usually hides several different statements with different callers; every family below is split by statement.

### 3E. Transfer backfill and repair jobs (3.5 TB/day)

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| `transfers_backfill` landed check (`pulse.transfers`) | 1,310 | 2,819 | **FIX UPSTREAM** | The job re-reads its own writes because the writer gives it no commit answer. It has never found a lost row (`rewalk` = 0 in 7 days). 87 % of the family |
| `transfers_backfill` trade filter (`pulse.mint_daily`) | 670 | 207 | **KEEP** (finite) | Decides which launches are in scope; ends with the job |
| `transfers_backfill` worklist (`pulse.creates`) | 670 | 205 | **KEEP** (finite) | Q-F1 already reduced it to one read per 50,000 launches |
| `creator_repair` boot walk | 5,883 | 130 | **FIX UPSTREAM** | Every restart re-walks the whole card table to rediscover damage; nothing durable records what is repaired or unrepairable |
| `consistency_jobs` (canary, candle parity, band, phantom audit, break census) | 3,340 | 92 | **KEEP** | Real monitoring with alert consumers; 0.13 % of reads |
| `persist_probe` pre-existence filters and gap-healer probes | 16,518 | 14 | **KEEP** | Cheap guard against a re-delivered trade folding twice into rollups; finds ~1 duplicate per 330 probes |

**Transfers backfill is a real one-time job (MEASURED).** A fixed historical window (2026-08-25 → 09-27), walking every launch and fetching its launch-era transfers over RPC at a capped 60,000 credits an hour. The durable cursor is at 44.5 % (623,882 of 1,401,982 launches). At the current rate the main walk ends around 10 to 11 October and the capped tail around 11 to 13 October (INFERRED). It is not "done but still reading": `done = 0`, and the loop exits when `done` is written.

**Who needs the result.** Two readers of `pulse.transfers`: the airdrop arm of cohort reconstruction for DBC-family launches (feeds Bundler %), and the new holder-flow columns (live since 08:21 on 10-05). Measured demand for the backfilled window: about 150 window-era mints a day. The backfill walks about 34,000 mints a day to pre-answer them.

**Where the 3.2 TB goes.** The landed check runs every 60 s, reads 40.7 M rows across 751 partitions to return 366 keys, and reads 53 billion rows a day to confirm 421,000 written rows. The writer already knows each commit's outcome, and an acknowledged-commit path exists for card rows; this lane does not use one.

**Q-F1 on this family (MEASURED, 08:30 to 09:50 UTC on 10-05).** Worklist 9.6 GB/h → about 0. Family 131 GB/h → 124 GB/h. Q-F1 fixed the 6 % arm.

**`creator_repair` is a per-restart cost, not a daily one.** All 5,883 calls fell in one hour: the tail of the walk begun at the 07:43 boot. A full walk was 191 GB on the old image; the indexer booted 17 times in 7 days. On the new image the first walk repaired a real backlog (40,313 cards written) that the old image could not see, and a 6-hourly recent pass now exists. 81,542 cards have no provable creator and are re-read on every boot.

**UNKNOWN.** Whether the `COHORT_RESETTLE=1` boot the arm script prescribes after `done` will be run (without it most of the backfill changes nothing users see). The exact capped tail. Holes in live transfer coverage after 09-27. Why the old creator repair never converged.

### 3F. Cohort, bundle, dev and insider jobs (5.2 TB/day)

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| `cohort_backfill` bundle-block scan | 17,152 | 1,711 | **FIX UPSTREAM** | 69 % re-scan a mint whose cohort is already stored; 95 % are for mints older than 7 days |
| `cohort_birth` raw first-trade probe | 1,573 | 1,450 | **FIX UPSTREAM** | Runs only because the rollup's "zero trades" is not trusted (`CH_ZERO_AUTHORITATIVE=0`); 92.8 % then find nothing |
| `cohort_backfill` stored-cohort read-back | 19,182 | 184 | **KEEP** | The cheap path that should make the rest unnecessary |
| `cohort_backfill` transfers airdrop scan | 356 | 161 | **REMOVE** (until the table is complete) | 53 % return nothing; reads history the transfers backfill has not finished |
| `cohort_backfill` DBC bundle scan | 356 | 36 | **FIX UPSTREAM** | Same cause as the main bundle scan |
| `cohort_birth` launch-window buys | 17,510 | 13 | **KEEP** | Cheap; doing a real one-time re-derivation (sniper window changed 5 → 2 on 10-03) |
| `dev_ratio` fast lane | 24,980 | 1,179 | **PRECOMPUTE** | One read per new token for a per-creator count that changes only when the indexer itself ingests a create or graduation |
| `dev_ratio` 300 s sweep | 576 | 285 | **PRECOMPUTE** | Reads nearly all of `pulse.creates` twice every 5 minutes for ~256 on-screen creators |
| `dev_ratio` hourly non-birth list | 23 | 35 | **FIX UPSTREAM** | Exists to subtract pool-opener rows stored as if they were creates |
| `dev_tokens` list of newest 30 | 450 | 133 | **KEEP** | A real user question (Dev Tokens panel) |
| `dev_tokens` count and mint → creator | 927 | 5 | **PRECOMPUTE** / **MOVE TO MEMORY** | Same per-creator count; the card already holds the creator |
| `insider_graph` known-funding check | 12,742 | 34 | **FIX UPSTREAM** | A guard so a re-walked wallet's empty row does not erase a stored funding amount; changes the outcome 2.6 % of the time |

**The live path already computes cohorts for tokens born while the indexer runs.** Only 1.2 % of bundle scans were for mints under an hour old. The work is for old tokens: 95 % are older than 7 days.

**Why old tokens are scanned again (MEASURED).**
- Every restore of a stored cohort marks its bundler set "stale", so the birth-window scan runs again each time the in-memory book is rebuilt. The window being scanned closed days or weeks ago.
- Books are rebuilt constantly: token cards were evicted about 243,000 times that day, 175,000 of them in one "emergency" hour at 92 % of the memory limit. An old token that trades again is re-adopted and reconstructed from scratch.
- The repeat scans return the same result: 8,174 of 8,185 same-day repeats, and 1,211 of 1,214 next-day repeats, gave the same block count.
- 1,197 mints have no create row, never "settle", are never stored, and are rescanned every 10 minutes (4,550 scans, 342 GB).

**Dev ratio.** "This dev migrated X of Y tokens", shown as a badge and used by two filters; no bot reads it. The answer changed 63,268 times that day, every one an event the indexer ingested, and was asked 139,579 creator-times. 1,077 creators that can never resolve (the card names a different wallet than the create row) account for half the asks. All 37 lost queries are fast-lane reads killed at their own 5 s limit.

**Consumers (MEASURED).** Sniper, bundler, insider and dev percentages on cards and the terminal; filters; per-wallet tags; bot entry gates (51 of 505 live bots use a cohort gate). An unmeasured cohort already renders as 0 % on most screens.

**UNKNOWN.** The exact share of rescans that add a bundler to the stored set (a log sample says 7 %; no counter exists). Why 113 mints had raw trades when the rollup said zero. Whether never-settling mints show wrong values on cards.

### 3G. Price history, all-time high and candles (3.2 TB/day of SELECTs)

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| `ath_seed` summary point read | 42,146 | 118 | **FIX UPSTREAM** | Runs after every counter rebuild; the card tracks ATH live per trade; 98.7 % of these answers change nothing |
| `ath_seed` raw trades scan | 1,909 | 1,098 | **PRECOMPUTE** | A finite backfill of peaks from before 2026-08-20, done lazily one mint at a time; the answer never changes and it does carry real information |
| `ath_candle_floor` | 16,963 | 220 | **FIX UPSTREAM** | Built as a one-time legacy conversion; fires for every newborn token's first fill |
| `candle_repair` rebuild and verify | 33 batches | 814 (+ 828 in INSERT…SELECT) | **FIX UPSTREAM** | Most rebuilds reproduce the same candle |
| `candle_trust` | 4,818 | 62 | **FIX UPSTREAM** | One old day (2026-08-25) re-verified 13 times a day, always "trusted"; benefit 51 chart reads a day |
| `chart_1m` history-floor probe | 5,054 | 256 | **PRECOMPUTE** | Reads 28 days of minute candles to learn where a token's history starts, a per-token fact that already exists |
| `chart_1m` real windows (1m to 1D) | ~11,900 | ~74 | **KEEP** | User chart reads |
| `chart_1s` room seed and reload | ~90,000 | ~190 | **MOVE TO MEMORY** | The indexer's own chart rooms re-reading the last ~2 minutes every 1 to 10 s; not a user request |
| `chart_1s` real windows and pages | ~30,000 | ~98 | **KEEP** | User chart reads |
| `chart_trades_exist` | 12,501 | 185 | **REMOVE** | 99.4 % answer "no"; 6 useful answers a day |
| `quote_price_pool` | 720 | 73 | **MOVE TO MEMORY** | Asks which pools had a fill in the last 300 s, which this process parsed itself |

**All-time high.** Shown on the terminal header and token page; bots gate on drawdown from it. It is raised live for every landed fill. The summary re-read happens once per token the first time it gets a counter rebuild, and the "seeded" stamp is in memory only, so every deploy re-arms every card. The raw scan is different: for tokens born before the summary existed, the logged peak was above the tracked one in 59 of 60 sampled raises, sometimes by 1.3× to 5.2×. So it is needed once per old token for a true lifetime high, not lazily forever (407 over-cap and 900 deferred seeds a day never complete today).

**Candle repair.** It rebuilds a (token, day) when the same signature was seen at two slots (a fork re-inclusion) or a slot was a phantom (never finalized). MEASURED:
- The writer already drops the later copy of a forked trade before insert, but still ledgers both copies, and the ledger still queues a full rebuild. In a sample of 32 fork events, 27 were stored once and 5 twice: 84 % of those rebuilds had nothing to fix.
- Phantom rows are rebuilt "as they stand" (code comment): the repair cannot remove a phantom, so the candle comes out the same.
- The independent parity sampler found 0 mismatches that day and 1 in 7 days.
- **Q-F1 before and after:** the two statements Q-F1 changed fell 54 %. The same image added USD and quote candle rebuilds, so a 32-mint batch went from 49.5 GB to 84.2 GB.

**Charts: who is really asking (MEASURED).** 41,301 HTTP candle requests against 136,981 ClickHouse candle queries. 86,742 room-seed reads plus 5,128 reloads are the indexer's own rooms. About 70 % of "interactive" chart queries are not users. Some seeds never settle: one mint was read 1,096 times in 83 minutes with zero rows every time.

**Real chart requirement (from the frontend; subagent-reported).** Resolutions 1S to 1D; default 1S; first load 1,500 buckets; scroll-back in 200-bucket steps; the live bar comes over WebSocket with a 2 s resync poll; server caps at 2,000 bars and 28 days. Half of HTTP chart requests are served partly from the in-memory ring, half fully from ClickHouse. 22 to 36 % of window reads return nothing.

**UNKNOWN.** The size of the remaining pre-08-20 population and so the end date of the ATH backfill. Why 14,108 newborn cards a day sit below their own candle max seconds after the first fill. The share of phantom repair keys that really have both copies stored. Which writer trickles rows into the 2026-08-25 partition. Why 6 windows a day have priced trades and no minute candle.

### 3H. Trader and terminal reads (3.3 TB/day)

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| `top_traders` 7-day serve | 1,227 | 900 | **REMOVE** | For 99.6 % of mints the token is younger than 7 days, so it covers the same trades as the lifetime query that always follows; the screen has no 7-day view |
| `top_traders` lifetime | 1,172 | 536 | **PRECOMPUTE** | A per-trader running total per token, re-derived from raw trades every 20 to 40 s per viewed token; two partial copies already exist |
| `trader_funders` | 1,540 | 216 | **MOVE TO MEMORY** | A wallet's funder is written once by this process; 150,421 wallet asks covered 19,096 wallets |
| `tape_page` canary arm | ~1,206 | ~310 | **MOVE TO MEMORY** | 97 % of the family is our own realtime canary, not a user |
| `tape_page` user arm | ~100 | ~10 | **KEEP** | Real first-page load for quiet tokens and wallet-filtered history |
| `terminal_marks` live tail | ~6,200 | ~435 | **MOVE TO MEMORY** | 94.7 % ask for flagged trades in the trailing ~5 minutes, re-asked every ~15 s, scanning the same rows four times per poll |
| `terminal_marks` historic ranges and point reads | ~1,700 | ~25 | **KEEP** | Real pan-back requests |
| `terminal_pools` | 3,320 | 97 | **REMOVE** (pending product answer) | No frontend code calls the route; 95 % came from three scripted sweeps |
| `search_mint_in` cold-card arm | ~37,800 | ~440 | **FIX UPSTREAM** | Not search: 95 % was one 18-minute sweep of the token route over 7,225 cold mints by an unidentified caller |
| `search_mint_in` real cold opens and text search | ~400 | ~10 | **KEEP** | The steady-state requirement |
| `pro_trader` 28-day router re-read | 4 | 99 | **FIX UPSTREAM** | The set is fed live and now stored durably; the re-read only recovers trades missed during a restart |
| `pro_trader` profitable-wallet classify | 4 | 57 | **REMOVE** | Shadow of a retired rule; its only consumer is a comparison metric nobody reads |
| `api_kol_day_chunk` | 151 | 175 | **REMOVE** (pending product answer; else PRECOMPUTE) | Recomputes KOL PnL every 10 minutes, re-reading the whole day, for numbers the UI does not show |

**Much of this "user" traffic is not users (MEASURED).**
- The `/trades` route: 57,802 requests a day against 57,356 canary tape checks. The canary polls a 200-row page every 15 s for 10 tokens; when a quiet token's in-memory tape holds fewer than 200 rows, the server reads 72 hours from ClickHouse. One mint was read 238 times in 59 minutes for 235 GB.
- The viewer gauge (average 12.5) counts rooms with any live viewer key, and the canary holds 10 rooms. Real concurrently viewed rooms are about 2 to 3 (INFERRED from the code path; not measured directly).
- The token sweep ran 06:19 to 06:37 UTC on 10-05, inside the same 48 minutes as the ops MCP sweep in §3D. The timing suggests one session ran both (INFERRED, not proven). Public indexer routes log no caller.

**Top traders, the one large real user read.** The frontend asks for 100 rows, lifetime only, on every terminal open (not only when the tab is selected), and again on live trades throttled to 20 s. 289 distinct mints a day. 4,025 HTTP asks became 1,237 queries, 2,066 cache hits and **770 shed responses (19 %)**: a stale or empty panel during a failure cooldown. Tokens above 20 M rows are 120 calls, 699 GB and 47 of the 51 lost queries; seven mints never answered once.

**What already holds the answer.** `pulse.trader_pnl_daily` has every output column per (mint, trader, day). Its read path exists but can never run: a hard-coded `false` for "has token decimal provenance" (`terminal/traders.rs:322-333`), because the rollup stores raw token sums and the read divides by a fixed 1e6. The caller holds the mint's decimals in memory. Whether that rollup is exact (it is filled by a view on insert, like the daily rollup that was known to double-count re-inserted rows) is UNKNOWN.

**UNKNOWN.** Who ran the sweeps. Whether a pool switcher or a KOL PnL leaderboard is planned. Whether a 500-row tape covers 5 minutes on the busiest tokens.

### 3I. Holder data (1.3 TB/day)

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| Reconciler "durable trust" pass (three reads: `holder_state_owners` ×2, `holder_book_meta_lookup` batch) | 8,622 | 718 | **REMOVE** | Runs in shadow mode; its result feeds only counters; 0 dev % fills in 30 days |
| Boot-hydration meta lookup (`holder_book_meta_lookup`) | 124,325 | 365 | **FIX UPSTREAM** | Hydration has never succeeded: 0 of 2.4 million attempts in 30 days; every call ends in the RPC walk anyway |
| Sticky-supply lookup (`holder_meta`) | 31,202 | 160 | **MOVE TO MEMORY** | Asks what this process already knows; 95.6 % return nothing |
| Snapshot newest-row read (`holder_meta`) | 33,336 | 80 | **KEEP** the first ask per mint; **MOVE TO MEMORY** the repeats | 51 % of calls re-ask a mint already asked; 82 % find no row |
| Cold-card holder metrics, Holders-tab book read | 7,456 | 19 | **KEEP** | User-triggered |

**About 96 % of the bytes here produce an answer nothing uses (MEASURED).**
- The "durable trust" lane was built to save an RPC call measured at 120,042 a day in August. A guard added in the same change already removed that spend: the call now runs once a day. Production runs the lane in `shadow`, which the code defines as "assess, count and compare; serve nothing". The soak has no end condition. An existing flag (`HOLDER_DURABLE_TRUST=off`) turns it off.
- The hydration lane was built to skip RPC holder walks by loading a stored book. Outcomes over 30 days: 1.36 M "not complete", 1.03 M "no meta", 0 hydrated. The walk it was meant to retire now costs about 515,000 RPC calls a day. The likely cause (INFERRED from code, not proven on data): the indexer writes a "not complete" row for the mint just before it asks, and then reads its own downgrade.

**Where holder state really lives.** In process memory, fed by the holder stream. Every screen and bot gets holder count, top-10 %, dev %, sniper %, insider % and bundler % from the in-memory card. No product path reads holder data from ClickHouse, and **no feature uses holder history** (both readers of `holder_snapshots` take the latest row only).

**Write side (for later steps, not decided here).** `pulse.holder_state` receives 54.3 M inserted rows a day and `holder_book_meta` 630,000. Their only readers are the two lanes above, neither of which serves anything.

**UNKNOWN.** Proof on data that the self-downgrade blocks hydration. Whether hydration would pass its checks if the downgrade were removed.

### 3J. Point lookups and identity reads (1.0 TB/day, 440,000 calls)

This group is 29 % of all SELECT statements and 1.4 % of bytes. It is a call-count problem.

| Arm | Calls | GB | Verdict | Reason |
|---|---:|---:|---|---|
| `graduations_lookup` graduation instant | 85,975 | 150 | **FIX UPSTREAM** | 94.8 % ask for a row that does not exist and never arrived |
| `creates_lookup` genesis | 98,814 | 311 | **FIX UPSTREAM** | 80 % are the fallback of the lane above (same stuck cards) |
| `creates_lookup` create anchor; `graduations_lookup` slot (cohort part) | ~37,900 | ~82 | **FIX UPSTREAM** | One read per cohort rebuild of a re-adopted card; 86 % of hits are tokens older than 7 days |
| `graduations_lookup` slot (transfers-backfill part) | ~38,600 | ~68 | **REMOVE** (ends with the job) | One read per mint of the one-time backfill |
| `token_card_lookup` | 146,454 | 176 | **MOVE TO MEMORY** | Read-before-write of the indexer's own row; only 9.5 % of card images take anything from the read |
| `api_identity_lookup` single mint | 9,334 | 33 | **CACHE** (exists; fix the negative policy) | 79 % re-ask 147 mints that can never have a create row (USDC and similar), once a minute per replica |
| `api_identity_lookup` multi mint | 2,974 | 97 | **KEEP** | Real misses behind a cache that already serves 99.4 % |
| `identity_lookup` on `pulse.creates` | 6,541 | 29 | **FIX UPSTREAM** | 77 % of hits are re-adopted tokens whose name the indexer's own card row already holds |
| `identity_lookup` on `wt.token_identity`; `wt_token_identity`; creates floor | 12,951 | 42 | **KEEP** | Small and legitimate |

**The hypothesis was half right.** These are immutable facts the indexer wrote. But for creates and graduations the asker is mostly not the process that just wrote the fact: 86 to 90 % of positive answers are for tokens more than 7 days old, re-adopted after eviction. And the largest block is not a lookup of a fact at all.

**The migration-anchor loop (about 172,000 calls a day).** Every 30 s, each Migrated card with no proven graduation time is checked: first `pulse.graduations`, then on a miss `pulse.creates`. 7,100 mints have no graduation row and were asked 81,530 times. **No mint went from "no row" to "row" all day.** A miss is remembered for 30 minutes in process memory, then asked again, for up to 7 days. The stated reason for retrying (a late row from a heal or replay) did not occur once: 0 late rows in either table. For the cards that do hit, the indexer's own `pulse.token_card` row already holds the graduation time, but the restore path does not copy it back.

**`token_card_lookup`.** Every card image passes a merge stage that reads the mint's latest stored row so a thinner image cannot replace a fuller one. Of 292,229 images: 68.9 % unchanged, 21.6 % had no stored row, 9.5 % used the read. The guard is real (12,205 cards lost their name on 2026-09-26 before it existed); the knowledge of which mints can have a row is already in memory.

**UNKNOWN.** Why the 7,100 Migrated cards have no graduation row. Total re-adoptions a day across all lanes (only one lane has a counter).

---

## 4. Query-family verdict table

### 4.1 Verdicts for the first four areas

Verdicts for the other six areas are in the tables at the head of §3E to §3J; the complete list by verdict is §7.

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

### 4.2 Workload map fields for the first four areas (Step 1E)

The same fields for the other six areas are in each area's evidence folder (cost tables per statement) and summarised in §3E to §3J.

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

## 5. Root causes

### 5.1 Ten causes that recur across families

These are the upstream behaviours. Each produces several of the query families above; fixing a cause retires its families together.

| # | Cause | Families it produces | TB/day behind it (overlapping) |
|---|---|---|---:|
| T1 | **"Already checked" lives only in process memory.** Settled maps, seeded stamps, miss memos, repair floors and funder caches are lost at every restart (17 boots in 7 days), so every sweep starts again | exec fee, coverage probes, ATH seed, cohort memos, migration-anchor memo, creator repair walk, sticky supply, insider guard | ~12 |
| T2 | **Card eviction, then thin re-adoption.** ~243,000 evictions that day (175,000 in one emergency hour at 92 % of the memory limit). A returning card comes back without name, birth, creator, graduation, fee total, cohort or counters, and each lane rediscovers its own fact | cohort scans, create anchor, graduation lookups, identity, exec fee restores, counter rebuilds, token-card merge reads | ~10 |
| T3 | **Stored answers the indexer wrote itself are not trusted or not read back.** Stored cohorts are marked stale on restore; the card row holds the graduation time but the restore skips it; the stored holder book has hydrated 0 of 2.4 M times; the card's fee total does not reach its durable row | cohort bundle scan, migration-anchor loop, holder hydration, exec fee | ~10 |
| T4 | **Verification, shadow and soak lanes with no consumer and no end condition** | counters post-write verify, bound shadow, holder durable-trust shadow, pro-trader shadow compare, transfers landed check, candle day-trust re-verify | ~31 |
| T5 | **Retry loops on answers that cannot change** | pool probe (every 5 min), migration anchor (every 30 min for 7 days), never-settling cohorts (every 10 min), unresolvable dev-ratio creators, USDC identity (every minute), room seeds that never settle, snapshot "no row" re-asks, killed scans that re-queue | ~14 |
| T6 | **`CH_ZERO_AUTHORITATIVE=0`:** the rollup's "zero rows" is not trusted, so a raw scan confirms it | unfloored coverage probe, `cohort_birth` raw probe, 19,000 coverage refusals a day | 2.3 |
| T7 | **Non-user traffic counted as user traffic, and callers nobody can identify** | canary tape reads, room chart seeds, scripted sweeps of public routes, ops MCP scans; the viewer gauge includes the canary | ~6 |
| T8 | **Ingestion at Processed commitment** creates fork twins and phantom rows, and writers can re-deliver rows the rollups then fold twice | candle repair, post-write verify, persist probes, consistency audits | ~28 (mostly via T4) |
| T9 | **Recompute everything when only the newest slice changed** | KOL day chunk, pro-trader 28-day re-read, dev-ratio sweep, top-traders lifetime, AI 30-day count | ~2.5 |
| T10 | **Lazy one-mint-at-a-time backfills that never finish** | ATH raw seed, launch-cohort reconstruction of old tokens, creator repair remainder | ~3 |

### 5.2 Root-cause candidates by family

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
| RC13 | The transfers backfill sends rows with no commit answer and then scans the table to see whether they arrived | `transfers_backfill` landed check | 2.8 TB |
| RC14 | Every restore of a stored cohort marks its bundler set stale | `cohort_backfill` bundle scans of already-stored cohorts | 1.3 TB |
| RC15 | Mints with no create row never settle and are rescanned every 10 minutes | `cohort_backfill` never-settling class | 0.34 TB |
| RC16 | No per-creator running count exists; unresolvable creators re-arm every 300 s | `dev_ratio` | 1.5 TB |
| RC17 | Pool-opener rows are stored in `pulse.creates` as if they were creates | `dev_ratio` non-birth list; identity misses | 35 GB |
| RC18 | The ATH "seeded" stamp is in memory only, and the summary read runs for every first counter rebuild | `ath_seed` summary arm | 0.12 TB |
| RC19 | The ATH floor conversion fires for every newborn token, not only legacy cards | `ath_candle_floor` | 0.22 TB |
| RC20 | The fork ledger queues a full candle rebuild even when the writer already dropped the twin; phantom keys are queued although a rebuild cannot remove a phantom | `candle_repair` | 0.8 TB of SELECTs + 0.8 TB of INSERT…SELECT |
| RC21 | Any late row in an old partition marks the whole day unverified | `candle_trust` | 61 GB |
| RC22 | The frontend asks "where does history start" by requesting 28 days of hourly bars | `chart_1m` history-floor probe | 0.26 TB |
| RC23 | Chart rooms fold only trades that arrive after creation and poll ClickHouse for the seconds before | `chart_1s` room seeds | 0.19 TB |
| RC24 | A 7-day "fast first paint" query runs in front of the lifetime query for tokens younger than 7 days | `top_traders` 7-day arm | 0.9 TB, 43 lost |
| RC25 | The per-trader rollup read is disabled by a hard-coded `false` (decimal provenance) | `top_traders` lifetime arm | 0.54 TB |
| RC26 | The canary asks for a 200-row page to check the last 30 s; the room tape is never seeded | `tape_page` canary arm | 0.31 TB |
| RC27 | Chart marks for the live tail are re-read from raw trades every 15 s with a new range | `terminal_marks` live tail | 0.44 TB |
| RC28 | Public indexer routes have no caller identity and no budget | `search_mint_in` sweep, `terminal_pools` sweeps | 0.5 TB |
| RC29 | The holder durable-trust lane is left in shadow mode | reconciler trust pass | 0.72 TB |
| RC30 | The indexer writes a "not complete" holder meta row just before asking for it (INFERRED) | holder hydration: 0 of 2.4 M | 0.37 TB, and ~515 k RPC walks a day |
| RC31 | A Migrated card with no provable graduation is re-checked every 30 minutes for 7 days | migration-anchor loop | 0.46 TB, 172 k calls |
| RC32 | The card merge stage reads the stored row on every batch | `token_card_lookup` | 0.18 TB, 146 k calls |
| RC33 | Permanently negative identity answers expire after 60 s | `api_identity_lookup` single-mint arm | 33 GB |
| RC34 | A wallet's funder cache warm-loads only the newest 50,000 of 3.76 M links | `insider_graph` guard, `trader_funders` | 0.25 TB |

Legitimate product queries, for contrast, are listed in §8.

Defects among these have **not** been filed in `architect/redesign/FINDINGS.md`. That ledger takes verified defects only and assigns IDs; filing is a separate action for Anand to approve.

---

## 6. Questions that need a human answer

Only what code and production evidence cannot settle. Answers are recorded with their rationale in `redesign/DECISIONS.md`; answered questions are marked here.

**Product**
1. **REQUIREMENT R1 (2026-10-05, `redesign/DECISIONS.md`; earlier implementation answers D1 to D1c superseded): the counter must be correct; the cost may not be removed by accepting errors, disabling, sampling or weakening; the implementation is determined by analysis.** Original question: **Counters:** is a 1 to 5 trade overcount (about 0.01 %) on roughly 250 cards a day acceptable in exchange for about 26 TB/day of reads? This decides between narrowing the verify (keeps the guarantee) and sampling or switching it off.
2. **REQUIREMENT R2 (2026-10-05, `redesign/DECISIONS.md`; earlier implementation answers D2 to D2f superseded): exact fee tracking from the point the new system becomes authoritative; no historical backfill in this redesign unless evidence shows the product needs it; a tracked value is never mistaken for lifetime; the implementation is determined by analysis.** Original question: **Global Fees Paid:** is "since 2026-09-16, or since first seen" acceptable as the permanent definition? If yes, history scans of older mints have no purpose.
3. **REQUIREMENT R3 (2026-10-05, `redesign/DECISIONS.md`): existing fee values are not trusted as authoritative; the new state must be correct, durable and correctable in either direction; the implementation is determined by analysis.** Original question: **Inflated fee cards:** 76,901 cards show more than the raw trades support (711 SOL in total), and an inflated card passes a bot's fee floor wrongly. Will these be repaired? If not, the bookkeeping for it serves no one.
4. **REQUIREMENT R4 (2026-10-05, `redesign/DECISIONS.md`): bots must receive a trustworthy fee value and never decide on a silently incorrect one; the behaviour for unknown, stale or reconciling state is determined by analysis.** Original question: **Bots with a fee floor (13 live):** how long may the fee total be understated (which blocks buys) after a card is re-adopted: minutes, or hours?
5. **SKIPPED by Anand 2026-10-06 (proposal on file in `redesign/DECISIONS.md` Decision 5, not in force).** **Quote-asset cards (mSOL, jupSOL, xStocks, about 460 mints):** do they need deep pool history, or is live-only acceptable? Today the read cost is paid and no history is delivered.
6. **"Preparing full history" badge:** should it be maintained for rooms nobody is viewing?

**Engineering decisions for Anand**
7. **`CH_ZERO_AUTHORITATIVE`:** turn it on in production? Its shadow shows 229 agree, 0 disagree in 7 days. It removes the 19 k refusals a day behind RC9.
8. **Ad-hoc analysis:** should it run on the production node at all, or on a copy? At minimum, limits and attribution at the ops MCP.
9. **Coverage re-verification:** is "re-probe everything after every deploy" intended, or an accident of where the settled map lives?
10. **Scoreboard:** redefine the rollup-refused metric to exclude the door that is closed by construction, so the acceptance criterion measures the gate.

### Added by the remaining families

**Product**
11. **SKIPPED by Anand 2026-10-06.** **Transfers backfill:** is the rest of the historical window worth finishing? Remaining cost is about 6 to 8 days and 9 to 11 M RPC credits; measured demand is about 150 window-era mints a day. And will the cohort re-settle that makes its result visible be run when it finishes?
12. **DECIDED 2026-10-06 (`redesign/DECISIONS.md` Decision 12, approved): keep; compute once per token and rule version and trust the stored row; recompute only on launch-window repair or rule change; durable "cannot be determined"; unknown never passes a bot cap.** **Launch cohorts for old tokens we did not see born:** worth reconstructing at all? Unknown already shows as 0 % on most screens, and 51 live bots gate on it.
13. **DECIDED 2026-10-06 (`redesign/DECISIONS.md` Decision 13, approved; one-time lifetime scan deferred as BACKLOG U3): window count kept as a labelled lower bound; creator identity fixed; per-creator state updated on create and graduation; lifetime chain fill off (0 fills in 7 days).** **Dev ratio:** is a window-only count (since 2026-06-12) acceptable? The "lifetime" scope delivers nothing today.
14. **PROPOSED 2026-10-06 (`redesign/DECISIONS.md` Decision 14, awaiting approval): ATH with coverage; one-time fold of 06-12..08-20 history; tokens before 06-12 stay "since 06-12"; (token, day) grain for correction; bot ATH gate waits on tracked or unknown.** **All-time high:** must it be the true lifetime high for tokens born before 2026-08-20? For those, the earlier peak is often 1.3× to 5× the tracked one, and bots gate on drawdown from it.
15. (An earlier partial answer, D1a, was superseded on 2026-10-05; the handling of unfinalized data is now determined by the R1 analysis. The chart part stays a product question.) Original question: **Phantom (never-finalized) trades:** should they stay on charts? Today they do, and candle repair does not remove them.
16. **Doubled volume on about 40 token-days a day** (real fork double-stores): worth a nightly repair, or acceptable until ingestion is gated on confirmed commitment?
17. **Hourly chart history beyond 28 days:** a requirement? The day-trust machinery exists only for it and extends 51 reads a day.
18. **Default chart resolution of 1 second:** intended? It drives the empty first loads and the per-second room seeding.
19. **Top traders:** is ~20 s freshness acceptable, and must the panel answer for the largest tokens? Today 19 % of responses are stale or empty.
20. **Pools route** and **KOL PnL leaderboard:** planned features? Neither has a displayed consumer today.
21. **Holder data in ClickHouse:** fix the stored holder book so it retires RPC walks (about 515,000 calls a day is the prize), or stop writing 54 M rows a day that nothing uses? And does anything need a last-known holder count for an adopted token before the first live measurement?
22. **Migrated column:** a card whose graduation cannot be proven is held out for up to 7 days. Intended?
23. **Portfolio names for non-launchpad tokens** (USDC, wrapped assets): should they have a name source at all?
24. **Wallet card:** name, image and supply for every token a wallet ever traded, or only for what is shown?

**Engineering decisions for Anand**
25. **Who ran the sweeps** of the token route (10-05 06:19 to 06:37 UTC) and the pools route (10-04 21:30 to 22:10 UTC)? If internal they need a budget; if external the routes need attribution.
26. **Canary subjects:** should the realtime canary watch quiet tokens? Its own doc says busy tokens are intended.
27. **Shadow lanes:** is anyone reading the holder durable-trust counters, the pro-trader comparison metric, or the counters bound-shadow? Each has an existing off switch or is dead code.
28. **Creator-less cards:** are the 81,542 cards with no provable creator accepted as permanent, so they stop being re-read on every boot?

---

## 7. Step 1 verdict

```text
Queries to KEEP  (~2.0 TB/day)
  mint_daily_counters: counters arm; coverage arm for adopted/restored mints
  coverage zero-confirm probe
  transfers_backfill trade filter and worklist (finite; ends ~11-13 Oct)
  consistency_jobs; persist_probe; burn ledger; scoreboard exporter; rollup CronJob
  cohort stored-cohort read-back; launch-window buys
  dev_tokens list
  chart_1s / chart_1m real windows and pages
  tape_page user arm; terminal_marks historic ranges
  cold token open and real text search; Holders-tab book read
  holder snapshot read, first ask per adopted mint
  api_identity_lookup multi-mint; identity on wt.token_identity; wt_token_identity
  AI chat tools (traders, pulse window, migrations)

Queries to PRECOMPUTE  (~3.4 TB/day)
  top_traders lifetime           per-trader running total per token
  dev_ratio fast lane and sweep  per-creator launched / graduated counts
  ath_seed raw scan              one-time fold of pre-08-20 peaks
  chart_1m history-floor probe   "where does this token's history start"
  dev_tokens count; ai_token_summary 30-day count

Queries to CACHE
  api_identity_lookup single mint (negative answers that are permanent)

Queries to MOVE TO MEMORY  (~2.7 TB/day)
  terminal_completeness; coverage prior/cohort arms; coverage arm for born-live mints
  chart_1s room seeds; quote_price_pool
  trader_funders; tape_page canary arm; terminal_marks live tail
  holder sticky-supply lookup; snapshot repeats
  token_card_lookup; dev_tokens mint -> creator

Queries to REMOVE  (~3.2 TB/day)
  top_traders 7-day arm
  holder durable-trust pass (shadow)
  chart_trades_exist
  counters_bound_shadow (with the bounded raw read)
  cohort transfers airdrop scan (until the table is complete)
  pro_trader profitable-wallet classify (shadow)
  api_kol_day_chunk; terminal_pools          (pending product answers)
  graduation-slot read of the transfers backfill (ends with the job)
  unlaned freshness loop; writes to pulse.exec_fee_inflated

Queries requiring UPSTREAM FIX  (~57 TB/day)
  counters_rebuild                 verify scope and marking            26.4 TB
  coverage pool probe              walk never starts; no backoff        8.1 TB
  exec_fee                         durable card total                   7.8 TB
  ops MCP ad-hoc reads             limits, attribution, or a copy       0.1-4.2 TB
  transfers_backfill landed check  use the writer's commit answer       2.8 TB
  cohort bundle scans              trust the stored cohort              1.7 TB
  cohort_birth raw probe           zero-authority flag                  1.45 TB
  coverage unfloored probe         zero-authority flag, anchoring       0.84 TB
  candle_repair                    queue only real double-stores        0.8 TB (+0.8 inserts)
  migration-anchor loop            stop re-asking; restore from card    0.46 TB
  search_mint_in sweep             caller identity and budget           0.44 TB
  holder hydration                 fix or switch off                    0.37 TB
  ath_candle_floor; ath_seed summary arm                               0.34 TB
  creator_repair boot walk         durable repair state                 0.13 TB (per boot)
  pro_trader 28-day re-read; candle_trust; insider guard;
  identity on pulse.creates; dev_ratio non-birth list                  0.26 TB

Queries requiring PRODUCT DECISION before the fix is chosen
  questions 4-6 and 11-24 in section 6 (1-3 are requirements R1, R2: redesign/DECISIONS.md)
```

---

## 8. What survives: the workload the redesign must serve

This is the input to Step 2 (query requirements and logical query review). It is the list of answers the product needs from ClickHouse once the work above is gone. Volumes are today's; several will change with the product answers in §6.

| Requirement (in product terms) | Today's family | Today's volume | Note for Step 2 |
|---|---|---|---|
| A token's lifetime counters (trades, buys, sells, volume, venue fees) for a card that missed trades | `mint_daily_counters` | ~47,000 reads/day | Served by the rollup today |
| Durable trade bounds for a token (earliest, latest, count) for adopted or restored tokens | `mint_daily_counters` coverage arm | ≤ ~24,000/day | |
| Top traders of a token, lifetime, top 100 | `top_traders` lifetime | 289 mints/day, re-asked every ~20-40 s while viewed | Returns every trader today; the screen shows 100. Largest tokens fail |
| Recent trades of a token (first page; wallet-filtered history) | `tape_page` user arm | ~100/day | Live tape is in memory |
| Chart candles: 1S to 1D, first load 1,500 buckets, scroll-back, ≤ 28 days | `chart_1s`, `chart_1m` real windows | ~42,000 requests/day | 22-36 % of reads return nothing |
| Chart marks for a panned-back range | `terminal_marks` historic | ~1,700/day | |
| A creator's newest tokens | `dev_tokens` list | ~450/day | Re-asked every 60 s |
| A token header for a token not in memory (cold open) | `search_mint_in` cold arm | ~375/day in steady state | Five statements per open |
| Token search by text | `search_mint_in` text | ~22/day | |
| A token's launch cohort (snipers, bundlers) for a token not seen at birth | cohort reconstruction, first time only | ~700 first-time scans/day | Depends on question 12 |
| Stored cohort for a returning token | `cohort_backfill` read-back | ~19,000/day | |
| A token's all-time high before tracking began | `ath_seed` raw (as a one-time fold) | finite | Depends on question 14 |
| Launch-era transfers of a token (airdrop cohort; holder flows) | readers of `pulse.transfers` | ~400 mints/day | Each reads ~8.3 M rows today whatever the token |
| Holder list of a token when the live book is incomplete; last-known holder numbers for an adopted token | `holder_book_read`, snapshot read | ~64 + ~16,000/day | Depends on question 21 |
| Names and identity for portfolio and wallet-tracker tokens | `api_identity_lookup` multi, `wt` identity | ~14,000/day | |
| AI chat tool answers about a token or the market | `ai_*` | ~1,000/day | |
| Operational checks: freshness canary, candle parity sample, duplicate and fork counts, workload rollups | `consistency_jobs`, rollup job, burn ledger | continuous | Real monitoring |
| Writer guards against duplicate rows | `persist_probe` | ~16,500/day | Exists because of T8 |

Everything not in this table is, by this map, work that should not reach ClickHouse.

---

## 9. Completion

| # | Criterion | State |
|---|---|---|
| 1 | Every in-scope family traced end to end | Done: 10 areas, 41 families, ~110 statements, 67.9 of 68.7 TB/day |
| 2 | Consumers known or proven unknown | Done; unknown callers are named as such (the route sweeps; per-person attribution of ops MCP bursts) |
| 3 | Triggers known | Done |
| 4 | Product requirements understood | Done, with 18 product questions open (§6); 2 answered in `redesign/DECISIONS.md` |
| 5 | Production costs quantified | Done, per statement; evidence in `evidence/2026-10-05-A1/` and `evidence/2026-10-05-step1b/` |
| 6 | Reason each query exists understood | Done |
| 7 | A verdict for each | Done (§3, §7) |
| 8 | Root-cause queries separated from product queries | Done (§5, §8) |
| 9 | Unnamed ops workload identified | Done |
| 10 | Only genuinely unresolved questions handed over | Done (§6) |
| 11 | No production data or schema changed | Confirmed: read-only |
| 12 | No schema redesign and no query tuning in this step | Confirmed |

### Notes on the measurement itself

- In the first round one agent ran a spot-check SELECT that read about 60 GiB on production. For the second round agents were capped at 2 GB per own read with `EXPLAIN ESTIMATE` first; the largest data-table read reported was a 40,000-row keyed check. Where a check would have cost more, the answer is recorded as UNKNOWN.
- The window ran the previous indexer image (`c26c8d42`). The image with Q-F1 (`af9b3b44b`) went live at 08:21 UTC on 10-05; where a family changed, the hourly rate after the deploy is given in its section. Daily figures for the new image need a full day.
- Several families are one-off or bursty and should not be read as steady state: the ops MCP sweep, the token-route sweep, the pools sweeps, the exec-fee tripped-bound episode, the emergency-eviction hour, and `creator_repair` (a per-boot cost).
- Frontend facts come from local checkouts read without a fetch (commits named in each evidence folder), not from what is deployed.
- Root causes have **not** been filed in `architect/redesign/FINDINGS.md`.

**Stopped here.** Step 2 (query requirements and logical query review) is not started.
