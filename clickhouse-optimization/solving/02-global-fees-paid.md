# Issue 2 · Global Fees Paid: exact, durable, correctable, safe for bots

> **STATUS 2026-10-18: CLOSED.** All of issue 2 is live and verified in prod (prod f16360f82 and later); TRE-6078 Done. Post-ship check I2-T05 and the moved-out items (TRE-7167 text check; issue 5: cohort OOM / TRE-7075, restart checkpoint TRE-7119) are tracked in `solved-todo-later.md`. Claude Code session: `b8b2e5c2-43d1-4d74-9326-545f8918551e` (`claude --resume b8b2e5c2-43d1-4d74-9326-545f8918551e`).


**Status:** **CLOSED 2026-10-18.** All of issue 2 is live and verified in prod (`f16360f82` and later); TRE-6078 Done; `exec_fee` reads gone. Post-ship check I2-T05 and moved-out items are in `solved-todo-later.md` (see the STATUS block above). The line below is the original 10-07 status, kept for history.
**Status (2026-10-07):** BUILDING (Anand: "complete this issue 2" end to end on top of issue 1). See §11.
**Opened:** 2026-10-06 · **Owner:** Anand · **Linear:** [TRE-6078](https://linear.app/trenchersai/issue/TRE-6078/clickhouse-redesign-issue-2-global-fees-paid-exact-durable-correctable) (blocked in part by TRE-6074, issue 1)
**This file is self-contained.** A new session needs only this file and `evidence/02-global-fees/` (start at `00-INDEX.md`: every query, code line and source). The rules for working on it are in §10. It depends on issue 1 (`01-counters-exact-and-cheap.md`) only where §7 says so.

Labels: **MEASURED** (production number with its query, or code at commit `af9b3b44b` with file:line), **INFERRED**, **ESTIMATE**, **PROPOSED**, **UNKNOWN**.

---

## 1. The problem in plain words

"Global Fees Paid" is what traders spent to get executed on a token. It is the network fee, plus counted tips and terminal fees, plus a share of the Axiom router fee, summed over every fill. Users see it on the token header, the trenches "F" pill and a filter. **Bots gate buys on it** through the `min_global_fees_paid_sol` floor.

Today the total lives only on the in-memory token card, as a floating-point SOL value that can only go up. When a card is lost (eviction, restart, deploy cutover), the total is lost too. A job (`exec_fee`) then re-reads the token's whole trade history from `pulse.trades` to rebuild it:

| Last 24 h (2026-10-06) | Value |
|---|---|
| `exec_fee` reads | **7.75 TB**, 35,825 calls (10.7 % of all ClickHouse reads) |
| Killed for running too long | **152** calls, which alone read 1.96 TB |
| Calls that raise nothing | **98.4 %** (unchanged 26,870 · refused-lower 8,036 · raised 579 · failed 155) |
| Totals lost and restored | 579 raises, 2,148 SOL; 210 cards dropped to ~0 and came back, 1,191 SOL |

### Requirements (in force, `../redesign/DECISIONS.md`)

- **R2.** Exact fee tracking from the point the new system becomes authoritative. No historical chain backfill unless evidence shows the product needs it. Existing tokens get a meaningful tracked state. Nobody may mistake a tracked value for a lifetime value. No new table by default.
- **R3.** Existing card values are not trusted. The new state must be correct, durable, and correctable in both directions.
- **R4.** Bots get a trustworthy value and never decide on a silently wrong one. Unknown, stale or reconciling state is handled explicitly. No ClickHouse read on the bot decision path.
- **C1 to C7.** Correctness is non-negotiable; optimize the work, not the SQL; schema and queries together; no unnecessary tables; corrections and failures handled without full rebuilds; metrics as proof; product semantics preserved.
- **Decided by Anand:** the fee stays counted **per fill**, the current definition (P3). The on-screen wording for a tracked total is **deferred**, as not ClickHouse scope (Q-W).

---

## 2. Live metrics (MEASURED, `evidence/02-global-fees/01-live-metrics.txt`)

### 2.1 `exec_fee` by day

| Day | Calls | TB | Killed |
|---|---:|---:|---:|
| 09-30 | 26.3 k | 3.5 | 82 |
| 10-01 | 33.1 k | 5.5 | 114 |
| 10-02 | 35.9 k | 22.4 | 85 |
| 10-03 | 29.1 k | 16.6 | 73 |
| 10-04 | 36.0 k | 16.9 | 122 |
| 10-05 | 36.2 k | 8.6 | 162 |
| 10-06 (to 09:00) | 12.1 k | 2.8 | 58 |

Rows per call: p50 21,620, p99 69.4 M. The 769 calls over 20 M rows carry 88 % of the bytes: old tokens, because the scan covers the token's whole life on a slot-ordered table. 10-02 to 10-04 include a 16-hour episode in which a safety bound switched itself off.

### 2.2 Durable copies today

| Copy | State |
|---|---|
| In-memory card | `f64` SOL, raise-only, lost on eviction |
| Redis snapshot | the card's value, written every second, deleted on eviction |
| `pulse.token_card.global_fees_paid_lamports` (migration 0139, live since 10-05 08:24 UTC) | 181,815 tokens with a value (114,882 SOL). Written only when a card image is written for another reason, never when the fee changes; merged by maximum. Of the 210 lost-total cases in 24 h, 190 still hold ~0 there after the raise. In one case the row held 0.94 SOL and the card still dropped to 0.0007 |
| `pulse.trades` legs (`network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports`) | the per-fill raw legs; the only re-derivable copy |
| `pulse.exec_fee_inflated` | 30,000 to 35,000 rows and ~4,400 new parts a day; no code reader |
| `pulse.mint_daily.fees_lamports` | venue fees only, not this quantity |

### 2.3 Gaps in the stored legs (MEASURED, `11-…`, `12-…`)

Rows stored with all legs zero, as a share of each day:

| 09-17 | 09-18 | 09-20 | 09-22 | 09-24 | 09-26 | 09-28 | 09-30 | 10-01 | 10-02 | 10-03 | 10-04 | 10-05 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4.34 % | 3.35 | 2.73 | 0.65 | 3.07 | 0.21 | 0.41 | 0.010 | 0.005 | 0.031 | 0.146 | 0.072 | 0.069 |

That is about 15,000 rows a day now and 3.17 M since 09-18. These rows are written by repair lanes (heal, catch-up, walks), which do not compute legs. **They are the only stored copy of those trades.** The 10-05 deploy gap alone left 14,609 zero-leg rows on 343 tokens. Every deploy or outage makes new holes.

### 2.4 Consumers (MEASURED, `../evidence/2026-10-05-R1R2/fees/20-consumers-code-trace.txt`, `../evidence/2026-10-05-R3R4/bots/`)

| Consumer | What it does with the value |
|---|---|
| Indexer HTTP card, board frame | plain number; 0 when unknown |
| Room `Stats` frame (terminal header) | **merged by maximum** (`terminal/rooms.rs:2339`), so it cannot go down |
| Frontend | resolver falls back to venue fees on null (`global-fees.ts:45`); patches **merged by maximum** (`token-view-patch.ts:151, 238`) |
| Bot gate (`st-sniper/src/bot_decision.rs:1309-1352`) | reads one `f64` on the signal frame; 0 / negative / non-finite = unknown = block; below floor = block; else pass. Launch and migration entries, paper and live. Pure, 0.5 ms p50, **no ClickHouse on the path** (no client in the bot's dependency tree) |
| Bots with a floor | 55 (17 live, 38 paper); 4 active live, all migration bots, floors 1.5 to 4 SOL |

What bots see today (MEASURED, `../evidence/2026-10-05-R3R4/bots/22-24`): card reloads understate the value (~1,000 drops a day), but the same reload clears the flags a bot needs to enter. Bot-eligible frames with an understated value: 1 to 4 a day; gate decisions changed: 0. The real exposure is partial history: 98 of 807 live migration buys in 7 days were on tokens whose launch the indexer never saw, compared as if lifetime.

---

## 3. How it works today

```text
fill arrives (Processed commitment)
  → legs computed from the transaction meta (axiom_fees.rs:848-942), stamped on the row (bin/st-indexerd.rs:234-270)
  → card += counted amount as f64 SOL                    registry/mod.rs:35078 (curve), :22101 (PumpSwap)
  → signal frame for that fill carries the new card value → bot gate
card evicted / restarted / re-adopted → value ~0
  → coverage sweep settles the token → exec_fee: SUM(legs) over the token's whole life in pulse.trades
  → raise-only write to the card (a lower value is refused and only counted)
```

Why it costs so much and still is not exact:
- **The sum is not durable,** so it is re-derived from raw history. The table is sorted by slot, so an old token reads every day partition since its birth.
- **Raise-only everywhere:** card, room frame, frontend. A wrong high value can never come down.
- **Repair lanes store fills with zero legs,** so even the re-derivation undercounts by the holes.
- **The "since" label is wrong for tokens first seen at migration.** `derive_global_fees_since` (`registry/mod.rs:4965-4987`) measures against the main pool's birth, so their curve-phase fees are missing while the label says "whole life".
- **"Unknown" is not representable.** It is 0 on the wire, and consumers disagree about what 0 means.
- **The "76,901 inflated cards"** are mostly an insert-lag artefact: the check read ClickHouse seconds behind the card. September is unproven either way. The design below does not depend on the answer.

---

## 4. What must stay exact

1. Each stored canonical fill's counted amount is added exactly once, in integer lamports.
2. The amount added is the one computed from that fill's transaction under the rules in force, and rule changes are versioned.
3. Every reader can tell **unknown**, **tracked since X**, **tracked with gaps** and **complete** apart. Unknown is never 0.
4. A wrong value can be corrected **down** as well as up, all the way to the user's screen and the bot.

---

## 5. Research findings (MEASURED unless marked)

- **The stored legs reproduce the live value.** Today's formula over stored legs matches the live card increment exactly for 36,074 of 36,085 (token, signature) pairs, measured from consecutive lab signal frames on 09-30, 10-01 and 10-05. 11 pairs differ, by 0.008 SOL in total. This covers pump.fun-source tokens only (`13-…`).
- **Store the counted amount on the row, not only the legs.** The router leg is stored gross on purpose, so the ratio can be re-cut (`axiom_fees.rs:538-543`). Computing the amount in the materialized view would put the formula in two places, with the router ratio as a SQL literal. And two Rust-only rules (PumpSwap wash-matched legs add nothing, `registry/mod.rs:22060-22101`; the PumpSwap clamp uses the counted leg) could silently diverge. A stored integer also makes "old row not yet counted" a row-local test (`counted = 0 AND network_fee > 0`). Cost: about 55 MB a day.
- **The rollup can take the fee as one more summed column, and be backfilled by inserting fee-only rows** (other sums 0). This is exact for AggregatingMergeTree with SimpleAggregateFunction(sum) (ClickHouse docs, URLs in `00-INDEX.md`). **Trap:** a fee-only row must carry the cell's real `min_slot` / `max_slot` (or UInt64 max for min), or the default 0 drags `min()` to 0 and breaks the coverage reads (`20-…`). The daily checks compare `sum(trades)` and are not disturbed.
- **Backfill cost (ESTIMATE, not run):** days ≥ 09-18 are about 350 M rows; the needed columns are ~6.1 GiB compressed. That is one-off, about 0.08 % of one day of `exec_fee`.
- **No start day avoids holes.** The leg rules have not changed since 2026-09-18 (git history of `axiom_fees.rs`, `platform_wallets.rs`). The match with live values is proven only from 09-29, the lab's earliest data.
- **The heal replay lane can stamp legs cheaply.** It holds the gRPC transaction info (`gap_heal.rs:4623, 5101`). Block walk and catch-up read RPC JSON and need a JSON version of the leg extractor (INFERRED: the data is present).
- **The bot rule needs one adjustment.** "A tracked amount is an exact lower bound" fails slightly while the card includes unconfirmed fills. ESTIMATE: 0.01 to 0.05 wrong passes a day across all floors, each overstated by at most ~0.02 SOL. The fix is free: the card already knows which fills are durable, so the frame can carry a **confirmed-only** amount and the gate uses that. Cost: one `u64` field and at most one confirmation delay (0.4 to 1 s).
- **Waiting is never unsafe:** no sell path uses the gate.
- **X8 (done 2026-10-06): a merge does not replace a stamped copy; the legs are lost differently** (`41-…`). Every writer door keeps the FIRST copy of a key and never compares fee legs (`persistence/clickhouse.rs:16797-16900`, `:2087-2122`). Same-slot duplicate keys, the case a merge would collapse: **0** in 52 M rows over 10-04..10-06, unmerged parts included; dedup probe failures 0 in 7 days (MEASURED). Two real loss mechanisms instead:
  - **A. The live row never reaches ClickHouse, a repair lane fills the hole with zero legs.** Zero-leg sole copies whose fill produced a live frame where the card's fee rose: **7,477 rows / 49 tokens / 1.75 SOL on 10-04, 6,938 / 34 / 1.41 SOL on 10-05**, written ~15 to 22 h after the block, in 30 to 45 minute windows (10-04 15:00-15:46; 10-05 mostly the 08:00 deploy hour). In all 83 cells the rollup's trade count equals raw distinct keys, so the stamped copy was never inserted. The writer recorded 0 drops and no restart in the 10-04 hour, so the rows never reached it (INFERRED). Why: UNKNOWN, X9. Lab frames cover pump.fun-source tokens only, so these are lower bounds.
  - **B. Fork twins (issue 3).** 454 keys stored at two slots, every one mixed: the stamped copy is the live, lower-slot one (the phantom in issue 3's terms), the zero copy is the healer's canonical one ~17 min later. Same transaction, same fee.
- **Three paths use three different rules for which duplicate copy counts** (MEASURED, `40-…` §2). `exec_fee` keeps the copy with the largest legs (`trade_backfill.rs:4118-4126`). The cell rewrite (`rollup_repair.rs:394-395`) and issue 1's reconciliation (`counters_reconcile.rs:744-775` on its branch) keep the lowest-slot copy, with no rule on legs between copies at the same slot. The rollup's view sums every copy until a rewrite. Once the fee sum lives in the rollup, all of these must use one rule that never prefers a zero-leg copy.
- **The cell rewrite resets every column it does not list** (MEASURED, `40-…` §3). It deletes the whole cell, then re-inserts an explicit column list (`rollup_repair.rs:337-342, 371-377`). A new fee column left off that list returns as 0 after each repair: the durable fee would silently drop. Issue 1's part B feeds mismatching cells into this same rewrite and is changing it now, together with migration 0141 on `mint_daily` and the view (branch `feat/counters-exact-reconcile`, `de8528a9c`, not on prod).

---

## 6. Design (PROPOSED, ranked first; not proven)

### 6.1 State

| Element | Where | Notes |
|---|---|---|
| Counted fee per fill | new integer column on `pulse.trades` (`fee_counted_lamports`); raw legs kept | computed once in Rust at ingestion; versioned |
| Durable sum per (token, day) | new summed column `fee_counted_lamports` in `pulse.mint_daily`, filled by the existing view in the same insert | no new table |
| Holes per (token, day) | new summed column `fee_unstamped_rows` (fills stored without legs) | makes gaps visible instead of hiding them |
| Start point S | one recorded value: **2026-09-18 00:00 UTC** (rules stable from then) plus the rule version | 09-30 if a nearly hole-free start is preferred |
| Card value | durable sum + acked deltas + overlay of not-yet-durable fills (issue 1 §5.3c) | integer lamports; can go down |
| Confirmed amount | durable sum + acked deltas only | what the bot gate reads |

### 6.2 Coverage, computed from durable data so it survives restarts

- **unknown:** the card has not yet read its durable sum.
- **complete:** all of the following hold. Creation proven (`token_card.creation_anchored`, `create_slot`); `create_slot` ≥ S; the rollup's first trade within 60 s of creation; Σ `fee_unstamped_rows` = 0.
- **tracked since X:** anything else, with X = max(S, the token's first rollup day). If Σ `fee_unstamped_rows` > 0, also flagged **with gaps**.

The live `history_complete` and `seen_create` flags are process-local and are not fee-coverage signals.

### 6.2a Two invariants the rollup columns need (from the last three findings in §5)

- **One copy rule.** Every path that sums the fee (view, reconciliation, cell rewrite, backfill) takes, per `(signature, event_index)`, the **largest counted amount over its stored copies** (today's `exec_fee` rule, `trade_backfill.rs:4118-4126`). Exact because every copy of one fill is one transaction with one fee (mechanism B), and it never prefers a zero-leg copy. X8 showed no merge replacement, so no writer guarantee is needed for that; the rule is required for the fork twins until the confirmation gate stops them.
- **Column-complete rewrite.** The cell rewrite, the reconciliation's sums and the backfill view list the two fee columns, in the same change that adds them.

### 6.3 Transition (R3)

1. Ship the row column, the two rollup columns, and leg stamping in the heal replay lane.
2. One-time fee-only backfill of the rollup for days ≥ S from the stored legs, through issue 1's daily reconciliation pass so it verifies itself. Today's card values are not read, not carried forward, not zeroed.
3. Cards take the derived value. A token whose stored history is complete shows "complete"; others show "tracked since X" (and "with gaps" where holes exist).

### 6.4 Wire (backward compatible)

- Keep `global_fees_paid_sol` as a number, **0 for unknown**. Old bots stay fail-closed. Old frontends do not fall back to venue fees, which they would on null.
- Add optional fields to the HTTP card, board, room `Stats` and `SignalsStateCore`: `global_fees_paid_lamports`, `global_fees_confirmed_lamports`, `global_fees_coverage`, and the existing `global_fees_since`.
- Add `global_fees_coverage` to the lab's `signals_frames`.
- Remove the maximum-merges in the room actor (`rooms.rs:2339`) and the frontend (`token-view-patch.ts:151, 238`), or downward corrections never reach users.

### 6.5 Bot gate (R4)

Gate on the **confirmed** amount: pass iff ≥ floor, otherwise wait; unknown → wait. The decision stays pure, sub-millisecond, with no new reads. Old bots already behave this way once the producer sends an exact lower bound, so no bot change is needed for safety. Optional and recommended: a build check keeping ClickHouse off the bot's dependency tree, and a gate-outcome metric (backlog U1, U2 in `../redesign/BACKLOG.md`).

### 6.6 Ranked alternatives (from the research)

| # | Design | Exact? | Reads/day | Risk |
|---|---|---|---|---|
| **1** | §6.1 to §6.5 | yes for stored confirmed fills; holes visible | ~0.1 to 0.4 TB now, ~0 after the rollup re-layout, + 6 GiB once | low |
| 2 | Compute the amount in the view from legs, no row column | same, but the formula lives in two places; backfill needs a time cutover | same | medium |
| 3 | Interim only: point read of the rollup sum instead of the lifetime scan, still raise-only | lower bound, today's semantics | ~0.1 to 0.4 TB | low |
| 4 | Keep the 0139 card column; write an image on every fee change; new merge rule | no: whole-row replace, maximum-merge loses increments, cannot go down | small, ~20 M images/day | high |
| 5 | Redis or memory only | no: not durable; snapshot deleted on eviction | 0 | high |

---

## 7. Order of work, and the dependency on issue 1

Revised 2026-10-06 (later) after the findings at the end of §5. Steps 1 and 2 were "no dependency"; the rollup half of them edits the same code issue 1 part B is changing now.

| Step | Needs issue 1? |
|---|---|
| 1a. Row column `fee_counted_lamports` on `pulse.trades`, computed at the stamping choke point; heal replay lane stamps legs | No |
| 1b. Two rollup columns (`fee_counted_lamports`, `fee_unstamped_rows`), with the invariants of §6.2a | **Same change set as part B** (same migration path, view body, cell rewrite and reconciliation sums). Not blocked; must be built with it |
| 2. Fee-only backfill for days ≥ S, verified by the reconciliation | **Yes**, part B running (it is the verification) |
| 3. **Interim:** replace the `exec_fee` lifetime scan with a point read of the rollup sum (still raise-only): 7.75 TB/day → ~0.1 to 0.4 TB/day (ESTIMATE) | after 1b and 2 |
| 4. Coverage fields on the wire | No |
| 5. Card = durable + deltas + overlay; lowerable; remove maximum-merges in room and frontend | **Yes** (part C: consistent read cut) |
| 6. Gate on the confirmed amount | **Yes** (part A: confirmation gate) |
| 7. Remove `exec_fee`, writes to `pulse.exec_fee_inflated`, and the 0139 column | after 5 |

Issue 1 state (MEASURED, git, 2026-10-06): part A merged on `feat/counters-exact` (`837d0822e`); part B on `feat/counters-exact-reconcile` (`de8528a9c`, migration 0141); part C building. None on prod.

Until issue 1's confirmation gate ships, rows from abandoned blocks stay counted: **~4 SOL of fees a day** across all tokens (MEASURED in issue 3, `03-phantom-forked-trades.md`; the earlier ~0.9 SOL estimate was ~4× low).

The rollup's layout (month partitions, large granules) makes the card's point read cost ~180,000 rows. Fixing it is backlog item T1, for the schema step.

---

## 8. Open unknowns and experiments

| # | Settles | Where / cost |
|---|---|---|
| X1 | Divergence between stored legs and the live value on wash-heavy PumpSwap tokens | lab frames + prod keyed join (method of `13-…`); ~10 min, < 100 MB |
| X2 | The match for non-pump.fun venues (DBC, DAMM, …) | needs frames or a measurement-only per-trade log for those sources (code change) |
| X3 | Which lane writes the zero-leg rows, and how many per lane | measurement-only counter per write lane, or Loki (code change) |
| X4 | Backfill exactness and cost | copy two day partitions to the lab; run the fee-only insert; compare per cell with the legs SQL; minutes |
| X5 | Holes before 09-29 are sole copies on every day | one hour per day on prod, ~0.7 M rows each, ~20 queries |
| X6 | Interim read cost | replay 1,000 card appearances against `mint_daily` with the two extra columns; lab |
| X7 | Decision delay of gating on the confirmed amount | paper replay of one hour of frames; needs issue 1's experiment E1 (slot-status stream) |
| X8 | ~~Whether a zero-leg copy replaces a stamped one~~ **DONE 2026-10-06:** no (0 same-slot duplicates); real losses are mechanisms A and B in §5 | `41-…` |
| X9 | Why live fills the card counted never reached `pulse.trades` (10-04 15:00-15:46, 10-05 08:00-14:47), and which lane wrote the zero copies (overlaps X3) | Loki for the two windows (writer, gap heal, catch-up, walk lines for the 84 mints in `41-…`); writer and heal Prometheus series by lane for the same hours; read-only |

---

## 9. Expected effect (ESTIMATE)

| | Today | After |
|---|---:|---:|
| `exec_fee` reads | 7.75 TB/day, 152 killed | 0 (step 3 gives ~0.1 to 0.4 TB/day interim) |
| `exec_fee_inflated` writes | ~33,000 rows, ~4,400 parts/day | 0 |
| Totals lost on eviction or deploy | ~1,191 SOL/day restored, some never | cannot be lost |
| Downward corrections reaching users | impossible (maximum-merges) | possible |
| Unknown shown as 0 to consumers | yes | explicit coverage field; 0 kept only for old clients |
| Wrong bot passes from overstated values | ~0 measured | 0 (gate on confirmed amount) |

---

## 10. Rules for working on this issue

- Correctness is non-negotiable. Never propose accepting errors, or narrowing the definition, to save reads.
- Do not ask Anand to choose an implementation that code, schema, workload or metrics can answer. Only genuine product decisions go to him. Q-W (wording) is deferred; P3 (per fill) is decided.
- Production is read-only. ClickHouse via `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client --readonly 1 -q "<SELECT>"`. No data-table read unless bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. **Check bytes, not only rows:** with `signature` selected a row costs ~200 B, so ~10 M rows is already 2 GB; split a day into quarters. A `mint IN (...)` list does not bound a day-partition read (X8 broke both limits this way, `41-…` end). In `ops.ch_query_shapes_hourly` do not alias a column with its own name (`calls`), or the query fails.
- Code: read only, at the deployed commit, via `git -C /home/anand/TrenchersAI/solana-terminal show/grep <sha>`. Never checkout, pull or modify that repo. Never run cargo locally.
- Discussion mode: no code, PRs or infrastructure changes unless Anand says so for that step.
- Keep this file and `evidence/02-global-fees/` current in the same turn as any finding. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

## 11. Implementation (started 2026-10-07)

Anand, 2026-10-07: "lets complete everything end to end ... trade will only store after confirming [issue 1] so lets do this complete this issue 2".

**Branch (revised 2026-10-07, Anand: keep it separate, do not stack on #3216):** `feat/gfee-exact` off `origin/dev` (`03658a51f`), its own PR. Orchestrator clone `~/TrenchersAI/st-wt-global-fees`. The first branch `feat/global-fees-exact` (pointing at #3216's head, no issue 2 commits) is unused; deleting it is left to Anand (a force-push to reuse it was refused). Migration 0142 is independent of 0141: the fee sums come from a separate view `pulse.mint_daily_gfee_mv` writing fee-only rows into `pulse.mint_daily`, so neither migration rewrites the other's view body. The card part (G2) needs issue 1 part C, which exists only in #3216: it stays on its own branch `feat/global-fees-card` and becomes a separate PR after #3216 is in `dev`; its parts that do not need part C (bot gate, wire fields, room merge) are cherry-picked onto `feat/gfee-exact`. Agent brief: session scratchpad `fees-brief/COMMON.md`. All flags default OFF.

| Part | Scope | Flag(s) | Sub-branch | Status |
|---|---|---|---|---|
| G1 data path (base `dev`) | migration 0142 (`pulse.trades.fee_counted_lamports`, `fee_rule_version`; `mint_daily.gfee_lamports`, `gfee_unstamped_rows`; separate view `mint_daily_gfee_mv`); Rust stamps the counted fee on every lane that can compute it (live, gap-heal gRPC, RPC JSON lanes); column-complete rewrite with the max-over-copies fee rule (part B reconcile comparison: follow-up after #3216); one-time fee fold of sealed days from 2026-09-18 | `GLOBAL_FEES_ROW_STAMP`, `GLOBAL_FEES_FOLD`, `GLOBAL_FEES_START_DAY` | `feat/global-fees-data` | building |
| G2 card, wire, bots (base `feat/counters-exact`, separate PR after #3216) | fee as a sixth quantity in part C's card (base + committed + overlay, can go down); confirmed amount; coverage (unknown / complete / tracked_since / tracked_with_gaps); wire fields; room max-merge off when lamports present; exec_fee and exec_fee_inflated off; bot gate on confirmed + coverage | `GLOBAL_FEES_EXACT` | `feat/global-fees-card` | building |
| G3 frontend | trenchers_fe: no max-merge when lamports present; no venue-fee fallback and no 0 for unknown; types; filters | presence-driven | trenchers_fe `feat/global-fees-exact` | building |

**Status 2026-10-07 (MEASURED from the agents' task-CI runs):**
- G1 data path DONE: `feat/global-fees-data` @ `7376815c9` (CI 37597553782 green), merged into `feat/gfee-exact` @ `a9e3084d6` together with G2's part-C-free commits (signals, bot gate, rooms, `global_fees_rev`). Combined task CI 37599823777 green (fmt, clippy, tests).
- G2 card DONE: `feat/global-fees-card` @ `1f9302990` (CI 37600545356 green). Fixed on review: fee never shown below durable truth (every commit path without a delta makes the fee unknown at once); `global_fees_rev` (max(prev+1, unix ms)) on every surface; no double count of an overlay fill after a read (`bad548629`, part C only, to cherry-pick into #3216 for issue 1).
- G3 frontend DONE: trenchers_fe `feat/global-fees-exact` @ `0948772ed` (pnpm build + tests green); orders competing sources by `global_fees_rev`; unknown shows "n/a".
- Fixed on review in G1: copy rule in quote-scale repair; rule version 1 = 5,000 bps only (mismatch -> legacy + gauge).
- **Production precondition:** `GLOBAL_FEES_ROW_STAMP` only together with issue 1's `CH_CONFIRMED_GATE` and `CH_COUNTERS_RECONCILE` (stamping repair lanes gives both copies of a fork twin a fee until the gate removes twins).
- Known limits: offline `unpriced_reprice` inserts reach cards only at the next read (follow-up: the tool publishes its mints); issue 1 counters: an errored ambiguous insert can double count the shown counters briefly (fee is unknown then).
- Staging (Anand 2026-10-07): a STAGING-ONLY combined branch `staging/issues-1-2` = issue 1 + issue 2 (never a PR), so issue 1's staging test keeps running and the card is tested whole. Being built.

**PRs (2026-10-07):** backend TrenchersAI/solana-terminal#3227 (`feat/gfee-exact` → `dev`, head `1d78a6420`); frontend TrenchersAI/trenchers_fe#7872 (`feat/global-fees-exact` → `dev`). Card PR follows the combined issue 1+3 PR (`feat/issue1-3-combined`, which supersedes #3216). Anand: issue 1 merges first. Post-ship checks and deferred work: `solved-todo-later.md` § Issue 2 (I2-M01..M27, I2-T01..T12, I2-T-CLEAN). **Flags on (Anand 2026-10-07):** production manifest `GLOBAL_FEES_ROW_STAMP=1`, `GLOBAL_FEES_FOLD=1`, `GLOBAL_FEES_START_DAY=2026-09-18` (in #3227); staging on. Guard in code: repair lanes stamp only with `CH_CONFIRMED_GATE` on (`held_no_gate` otherwise), so a gate rollback cannot double count fork twins. `GLOBAL_FEES_EXACT` comes with the card PR.

Plan after the agents: merge G1 and the part-C-free G2 commits into `feat/gfee-exact`, full task CI, staging deploy (no Helius on staging, so the gate stays off there; fees do not depend on it), validation on staging (X4 fold exactness, card vs fold, coverage counts, exec_fee calls to 0), then PR into `dev` (independent of #3216); the card PR follows #3216. Production flags and the merge to `dev`/`main` are Anand's steps.

Validation still owed before production trust: X1 (PumpSwap wash-heavy tokens), X2 (other venues), X4 (fold exact per cell), X9 (why live rows go missing; stamping every repair lane makes the holes carry fees whatever the cause).

## 12. History

- 2026-10-01 to 10-05: `exec_fee` mapped in Step 1 (7.8 TB/day); proposals in `../redesign/R1-R2-counters-and-fees.md` §3 and `../redesign/R3-R4-fee-state-and-bots.md`.
- 2026-10-06: live metrics refreshed. Research corrected five points of the proposal: zero-leg rows are ~15,000/day, not ~400; the lower-bound claim needs a confirmed-only amount; "complete" is wrong for tokens first seen at migration; maximum-merges in the room and frontend block downward corrections; no start day avoids holes, so holes are counted per cell.
- 2026-10-06 (later): session re-read. Three new findings (`evidence/02-global-fees/40-…`): `pulse.trades` dedups by `block_time`, so a merge can erase legs; three paths use three different duplicate rules; the cell rewrite resets unlisted columns. Added §6.2a and X8; §7 now ties the rollup columns to issue 1 part B, which is being built.
- 2026-10-07: build started (§11): three agents, branch `feat/global-fees-exact` on issue 1.
- 2026-10-06 (X8 run, Anand: "go for X8"): no merge replacement. Found loss mechanism A (live rows never stored, filled later with zero legs: ~7,000 rows/day on 10-04 and 10-05 among lab-covered tokens) and the fee side of issue 3's fork twins. §6.2a copy rule set to the per-fill maximum; X9 added. Read budget broken on 7 of 17 queries (34.7 GiB total); rule sharpened in §10.
