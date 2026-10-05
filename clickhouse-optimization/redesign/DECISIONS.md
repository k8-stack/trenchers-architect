# Redesign decisions

Answers from Anand to the questions in `../workload-map.md` §6, with their rationale and what each one changes. This file is input to every later step of `../01-redesign-plan.md`. A decision here outranks a verdict or forecast written before it.

**Standing rule (Anand, 2026-10-05), applies to every decision below and to all later steps:**

> Do not trade away correctness merely to reduce ClickHouse reads. Preserve the product requirement → identify why the current implementation is expensive → redesign the computation and state → organize the data appropriately → write the query for that organization → benchmark it.

| # | Question | Status | Decision in one line |
|---|---|---|---|
| 1 | Counter accuracy | **DECIDED 2026-10-05** (D1) | Exact. No overcount is acceptable. Remove the cost by redesign, not by weakening the check |
| 1a | Exact against what | **DECIDED 2026-10-05** (D1a) | The canonical, de-duplicated set of valid, finalized trades. Phantom trades do not count; counting them today is a defect to fix upstream |
| 1b | Exact how soon | **DECIDED 2026-10-05** (D1b) | Continuously. No intentional long settle window; a short processing delay is acceptable; never hours of known-wrong state |
| 2 | Global Fees Paid definition | **DECIDED 2026-10-05** (D2, refined the same day by D2a to D2c) | An exact running total maintained per trade and read as stored state. No raw-history recompute |
| 2a | Which tokens get full fee history | **DECIDED 2026-10-05** (D2a) | None by default. No historical fee backfill. Accounting starts at an agreed activation point, for actively tracked tokens |
| 2b | Starting point for older tokens | **DECIDED 2026-10-05** (D2b) | When the token enters the new authoritative fee tracking. The value is a *tracked* total, never called lifetime |
| 2c | What to show before a baseline exists | **DECIDED 2026-10-05** (D2c) | Unknown / not available. Never a partial value presented as lifetime |
| 3 to 28 | (see `../workload-map.md` §6) | open (15 partly settled by D1a) | |

---

## D1 · Counter accuracy (question 1)

**Decision.** Accuracy is non-negotiable. A 1 to 5 trade overcount is not acceptable, even at about 0.01 %, where the counter is used as a correctness or verification signal. The current cost of about 26 TB/day is also not acceptable.

**Target.** Exact result + minimal ClickHouse work.

**What this rules out.**
- Switching the post-write verification off (`CH_SHADOW_VERIFY_POST_WRITE=0`).
- Sampling it.
- Any design in which a counter may silently differ from the true total.

These were option 3 in `workload-map.md` §3A. That option is withdrawn.

**What Anand asks the redesign to investigate** (his list, kept verbatim in meaning):
- Why does verification need to scan the historical data?
- What exactly must be verified?
- Can the verification operate only on the changed or new portion?
- Can an appropriate aggregate or state be maintained incrementally?
- Can the ClickHouse data organization be redesigned to make exact verification cheap?
- Can the query be redesigned specifically for that physical organization?
- Can an existing appropriate table or state be reused, rather than creating a new table unnecessarily?

**Rationale.** The saving must come from better computation, state management, data organization and query design, not from accepting incorrect counters.

**What it changes in the record.**
- `counters_rebuild` keeps the verdict FIX UPSTREAM, now constrained: the fix must preserve exactness. The forecast range for this family is the "scoped verify" end (about 0.3 TB/day, INFERRED), not "off".
- The forecast in `workload-map.md` §1 is unchanged in size, because it already assumed a scoped verify rather than no verify.

**Facts from Step 1 that the later steps must carry with this decision** (MEASURED unless marked; evidence `evidence/2026-10-05-A1/counters/`):
1. Today's check is itself not exact. In three of four large disagreements examined, the rollup matched the unbounded deduplicated raw count and the *bounded* raw read was the wrong side, because the mint's lifecycle floor cut real history. So "exact" needs a defined reference; the present referee cannot be it.
2. The reason a check exists at all: a heal or backfill writer can re-deliver a row, and the rollup then folds it twice (cause T8 and RC4). About 15,300 such rows a day drive about 20,000 lifetime scans. Exactness is cheapest to guarantee where the duplicate is created, not after the fact.
3. Nothing repairs a detected disagreement today (`rollup_repair` shows no activity), so the same mints disagree repeatedly. Detection without correction does not deliver exactness.
4. A per-(mint, day) verify already exists for walk-written days. A check scoped to what was written is an existing pattern in the code, not a new idea.
5. Mints are marked for verification before the dedup filter decides whether any row is new, and re-marked on requeue; 583 mints never finish (14.5 TB/day).

**Where each of Anand's questions is answered in the plan.**

| Question | Step |
|---|---|
| What exactly must be verified; what "exact" means; which reference | Step 2 (requirement card for counters: correctness rules) |
| Can it operate on the changed portion only; can state be maintained incrementally | Step 2 (minimal data), then step 5 (where the state lives) |
| Can the data organization make exact verification cheap; reuse an existing table | Steps 4 and 5 |
| The query for that organization | Step 6 |
| Proof that the result is exact and cheap | Step 7 |

**Sub-questions 1a and 1b were answered the same day: see D1a and D1b below.**

### D1a · Exact against what (sub-question 1a)

**Decision.** Counters must be exact against the **canonical, de-duplicated set of valid, finalized token trades**. Phantom trades, from blocks that never finalize, must not contribute to the authoritative counter. The current behaviour of counting phantom or unfinalized trades is incorrect and is to be fixed upstream. Verification compares against a clearly defined canonical trade set, not against whatever rows currently exist in ClickHouse.

**What this rules out.** Using the stored rows of `pulse.trades` as they stand as the reference. Today that table contains phantom rows by design (candle repair rebuilds "as they stand"; nothing deletes a phantom).

**What it changes in the record.**
- The reference for every correctness rule in Step 2 (counters, volumes, candles that count trades, rollups) is the canonical set. "Canonical" has two parts, both now requirements: de-duplicated (one row per real trade) and finalized (the block was not abandoned).
- Cause T8 in `workload-map.md` §5.1 (ingestion at Processed commitment creates fork twins and phantoms) moves from "a cause of repair reads" to "a correctness defect with a decided direction".
- Question 15 (should phantom trades stay on charts) is settled for counters and strongly implied for charts; charts are confirmed with Anand before Step 2 writes the chart requirement.

**Facts from Step 1 to carry** (MEASURED): the scoreboard counts 199 forked rows a day over 99 signatures; the phantom audit found 563 rows stored at slots the chain skipped in one day; about 290 phantom slots a day are ledgered, from a job that replays one random hour per day (so roughly 1/24 of the real number); 141,760 `slot_missing_rows` and 4,917 `phantom_finalized` breaks are open in `pulse.ingest_breaks`. The size of the problem is small in rows and not yet fully measured.

### D1b · Exact how soon (sub-question 1b)

**Decision.** Exactness is maintained continuously. There is no intentional long settle window. A short internal processing or reconciliation delay is acceptable if technically necessary, but the system must converge quickly after ingestion or repair.

**Target.**

> New valid trade → counter updated → exact state available immediately after the normal ingestion path completes.

**What this rules out.** Designs that tolerate hours of known-incorrect state, and consistency "solved" by a nightly or next-day repair.

**What it changes in the record.**
- A next-day repair (how candle repair works today: closed days, two hours after day end) does not meet this for anything a counter depends on.
- The requirement card for counters (Step 2) states a convergence bound in seconds to minutes, to be fixed with a number in Step 2.

**One consequence of D1a and D1b together that needs an answer** (new sub-question 1c, below): trades arrive at Processed commitment within about a second, and finality comes later. "Only finalized trades count" and "updated immediately" pull in different directions for the seconds in between.

**Open sub-question**
- **1c.** For the seconds before a trade's block is final: should the counter (a) include the trade at once and be corrected if the block is abandoned, so it ticks at live speed and is exact once finality is known, or (b) include the trade only once it is confirmed or final, so it is never wrong but lags by the confirmation time? Either satisfies "exact against the canonical set"; they differ in what a user sees for a few seconds and in what the state must support (a correction downward in (a); today's card counters are raise-only).

---

## D2 · Global Fees Paid: definition and computation (question 2)

> **Refined the same day by D2a, D2b and D2c below.** The architecture in this section stands (compute once per trade, exact running total, read as stored state, reuse an existing token-state table). What changed: there is **no historical backfill by default**, the value is a **tracked** total from an activation point, and it must never be presented as a lifetime total. Where this section says "complete historical total" or "one-time complete backfill", read it with that refinement: the backfill is a possible later project, not part of this redesign.

**Decision.** Global Fees Paid must represent the complete required historical fee total. 16 September 2026 is not a permanent cutoff. The complete history will be backfilled so the initial value is correct for the required lifetime definition. After that baseline exists, the total is never again recomputed by scanning raw trade history.

**Target architecture (Anand's):**

```text
Historical trades
      ↓
One-time complete backfill
      ↓
Initial exact fee total per token
      ↓
New trade arrives
      ↓
Calculate that trade's fee once
      ↓
Increment the token's existing fee state
      ↓
Future query reads the current total directly
```

A request for Global Fees Paid reads the stored value (for example `TRUMP: fees_paid = 123.45 SOL`). It does not run `SUM(all historical trade fees)` over raw trades.

**Physical organization requirement.**
- Do not automatically create a new table for fees.
- First inspect the existing token, state and card tables and determine whether the fee total can be stored efficiently alongside the appropriate existing token-level state (for example next to `trade_count`).
- If the existing table is not suitable, redesign the relevant state or table as part of the overall redesign.
- Introduce a separate table only if the workload analysis proves it is the better physical design.

**Principle.** Compute the fee once when the underlying trade arrives, maintain an exact running state, and make future reads a small state lookup.

**What it changes in the record.**
- `exec_fee` keeps the verdict FIX UPSTREAM, and its direction is now fixed: a durable, exact running total. The recurring raw scan goes.
- `workload-map.md` question 2's alternative ("since 16 September, or since first seen") is rejected.
- A new piece of work exists that Step 1 did not count: the one-time historical fee backfill.

**Facts from Step 1 that the later steps must carry with this decision** (MEASURED unless marked; evidence `evidence/2026-10-05-A1/exec-fee/`):
1. **The fee legs do not exist in ClickHouse before 16 September.** The three fee columns are populated on 0 % of `pulse.trades` rows on 09-14 and 09-15, 19.8 % on 09-16 and 95.7 % on 09-17. Rows written by heal and replay carry zero legs too. So no ClickHouse query can produce the earlier history: the complete backfill has to re-derive fees from the source transactions (chain data), not from stored trades. Its size and cost are UNKNOWN and need their own estimate.
2. The fee is already computed per trade at ingestion and added to the in-memory card. What is missing is durability: the card loses the total on eviction, re-adoption and restart, and in the one mint checked a restored value did not reach the card's durable row.
3. Candidates that already exist for holding the state, to be judged in steps 4 and 5, not chosen here: `pulse.token_card.global_fees_paid_lamports` (added by migration 0139 on 10-03; max-merged on re-adoption and boot), the daily rollup `pulse.mint_daily` (carries venue fees only, not these legs), and the card snapshot in Redis.
4. The current write is raise-only: a lower derived value is refused and only counted (6,832 times a day). An exact running total must be correctable downward, or the 76,901 cards currently above what raw trades support (711 SOL) stay wrong. This is question 3, still open.
5. 13 live bots gate buys on this value; an unknown or zero value blocks a buy. Question 4 (how long it may be understated after a card returns) is still open and sets the durability requirement.

**Where it goes in the plan.**

| Part | Step |
|---|---|
| Requirement: exact lifetime total per token, live per trade; correction rules | Step 2 |
| Access pattern: one small state read per token | Step 3 |
| Why today's state does not hold (which table, why it does not track the card) | Step 4 |
| Where the running total lives; reuse of an existing token-state table | Step 5 |
| The read | Step 6 |
| One-time historical backfill: source, scope, cost, validation | Step 8 (as its own phase), sized earlier if Anand wants the estimate first |

**Sub-questions 2a, 2b and 2c were answered the same day: see D2a to D2c below.**

### D2a · Which tokens get the full fee history (sub-question 2a)

**Decision.** No historical fee backfill by default. Fees are not reconstructed for the roughly 4.4 million historical tokens unless the product explicitly requires lifetime historical fees. The new authoritative fee accounting starts from the agreed deployment or activation point and applies to tokens actively tracked by the system. If lifetime fees later become a hard product requirement, the historical reconstruction is a separate project with explicit scope and cost analysis.

**Rationale.** Do not spend significant infrastructure resources reconstructing historical data that has no product consumer.

**What it changes in the record.** The "new piece of work" noted under D2 (a one-time historical fee backfill from chain transactions) is removed from this redesign. The fact that fee legs are absent from stored trades before 2026-09-16 no longer blocks anything; it becomes a note for that possible later project.

### D2b · Starting point for older tokens (sub-question 2b)

**Decision.** There is no requirement to reconstruct the period before the new authoritative accounting starts. The accounting start point is when the token enters the new authoritative fee-tracking system. The value must not be claimed as a lifetime total while historical data has not been reconstructed. Product and schema must clearly distinguish

```text
tracked_fee_total
```

from a claimed

```text
lifetime_fee_total
```

until lifetime history actually exists.

**What it changes in the record.** The state carries, per token, the total *and* the point from which it is tracked (so a reader can tell tracked from lifetime). For a token born after activation and seen from its first trade, tracked and lifetime are the same value, and the state can say so.

### D2c · What to show before a baseline exists (sub-question 2c)

**Decision.** Not a normal partial value. For a token whose historical baseline is unknown, the value is exposed as **Unknown / not available** until the new authoritative accounting has established its baseline. Once tracking begins, the value is shown normally and maintained incrementally. **Never present a partial historical value as a complete lifetime fee total.**

**What it changes in the record.** Three states must be representable and distinguishable by every consumer: unknown, tracked since a known point, and (only if ever reconstructed) lifetime.

**Consequences the later steps must handle** (facts from Step 1; none of these reopens the decisions):
1. **Bots.** 13 live bots gate buys on this value, and an unknown or zero value blocks the buy. With "tracked since activation", an older token's total is lower than its true lifetime figure, so a fee floor passes later than it would on a lifetime number; with "unknown", it blocks. Question 4 (how long an understated or unknown value is tolerable) is still open and now matters more.
2. **The name on screen.** The frontend shows this as "Global Fees Paid" (an Axiom-parity field). D2b says a tracked total must not be presented as lifetime, so the label or an accompanying marker is a product item.
3. **Existing values at activation.** Cards today hold totals accumulated since 2026-09-16 or since first seen, some lost and restored, and 76,901 above what raw trades support (question 3, open). Activation needs a rule for them: carry over as "tracked since", or reset to unknown.
4. **Durability is the whole requirement.** A tracked total is only exact if it survives eviction, re-adoption and restart. Losing it cannot be repaired by a raw scan any more (that scan is what this decision removes), so the state must never be the in-memory card alone.

**Open sub-questions**
- **2d.** What is the activation point: the deploy of the new accounting, or a chosen date?
- **2e.** At activation, do existing card totals carry over as "tracked since 2026-09-16 / first seen", or does every token start from unknown or zero?
- **2f.** Does the on-screen name change (for example "Fees paid (tracked)") or carry a marker when the total is not lifetime?

---

## Overall principle (Anand, 2026-10-05)

> For both counters and fees: do not sacrifice correctness to reduce ClickHouse reads. Instead, define the authoritative source of truth clearly and maintain the required state incrementally so that correctness is cheap.

Two things follow for every later requirement card (Step 2):
- Each answer names its **authoritative source of truth** before any storage or query is discussed.
- Where an answer is a running quantity (a count, a sum, a maximum), the default design question is "what state is maintained incrementally, and where is it durable", not "what do we scan".
