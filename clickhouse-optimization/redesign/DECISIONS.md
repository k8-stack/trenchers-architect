# Redesign decisions

Answers from Anand to the questions in `../workload-map.md` §6, with their rationale and what each one changes. This file is input to every later step of `../01-redesign-plan.md`. A decision here outranks a verdict or forecast written before it.

**Standing rule (Anand, 2026-10-05), applies to every decision below and to all later steps:**

> Do not trade away correctness merely to reduce ClickHouse reads. Preserve the product requirement → identify why the current implementation is expensive → redesign the computation and state → organize the data appropriately → write the query for that organization → benchmark it.

| # | Question | Status | Decision in one line |
|---|---|---|---|
| 1 | Counter accuracy | **DECIDED 2026-10-05** | Exact. No overcount is acceptable. Remove the cost by redesign, not by weakening the check |
| 2 | Global Fees Paid definition | **DECIDED 2026-10-05** | Complete historical total, no 16 September cutoff. One-time backfill, then an exact running total read as stored state |
| 3 to 28 | (see `../workload-map.md` §6) | open | |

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

**Open sub-questions this decision raises** (for Anand; not answered by code):
- **1a.** Exact against what? Proposed for Step 2: "the deduplicated set of the token's trades". This depends on question 15: do phantom (never-finalized) trades count toward a token's counters? Today they are stored and counted.
- **1b.** Exact how soon? A counter can be exact at all times, or exact after a short settle window once a heal has run. The two have different designs.

---

## D2 · Global Fees Paid: definition and computation (question 2)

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

**Open sub-questions this decision raises** (for Anand):
- **2a.** "Complete required lifetime": for every token ever seen (about 4.4 million creates), or for tokens that are active or shown? The backfill cost differs by orders of magnitude.
- **2b.** For tokens launched before we indexed anything, is "since the token's first trade on chain" required, or "since the token appears in our data"?
- **2c.** Until the backfill completes, what should a token with partial history show: the partial total, or unknown?
