# Fee state and the bot fee floor: from requirement to design

**Written:** 2026-10-05 · **Status:** ANALYSIS AND PROPOSAL. Read-only. Nothing built, applied or benchmarked.
**Answers:** requirements R3 and R4 in `DECISIONS.md` (with R2, C1 to C7). Builds on `R1-R2-counters-and-fees.md` §3, which proposed the durable fee state; this document covers the transition from today's values and the path to the bot's decision.
**Evidence:** `../evidence/2026-10-05-R3R4/` (bot path, signal frames, inflated-table profile), `../evidence/2026-10-05-R1R2/fees/`, `../evidence/2026-10-05-A1/exec-fee/`. Code at the deployed commit `af9b3b44b` for every service.

Labels: **MEASURED**, **INFERRED**, **PROPOSED**, **ESTIMATE**, **UNKNOWN**.

---

> **2026-10-06: superseded by `../solving/02-global-fees-paid.md` (Linear TRE-6078),** which corrects five points (zero-leg rows ~15,000/day; gate on a confirmed-only amount; "complete" wrong for tokens first seen at migration; maximum-merges in room and frontend; no hole-free start day).

## 0. The answer in one page

**The path, end to end:**

```text
trade ──► fee amount computed once at ingestion (integer lamports, stamped on the trade row)
      ──► durable sum per (token, day) in pulse.mint_daily        ← the source of truth
      ──► card value = durable sum + unconfirmed fills in memory  ← derived, never a second truth
      ──► signal frame: amount + coverage (complete / tracked since / unknown)
      ──► bot gate: pure over the frame, sub-millisecond, no ClickHouse
```

**What the evidence changed.**
- **The bot almost never sees today's wrong values.** A card reload does understate the fee (994 frames on 817 tokens on 10-04, about 2,100 SOL understated), but the same reload clears the flags a bot needs to enter. Bot-eligible frames carrying an understated value: 1 to 4 a day over six days, and 0 that would have flipped a floor of 1, 5 or 20 SOL. "Unknown" (0) on an entry frame: 0 trade frames a day and 2 to 4 migration announcements a day.
- **The real exposure is partial history, not reloads.** 12 % of live migration buys in the last 7 days (98 of 807) were on tokens whose launch the indexer never saw (median age 20 hours, oldest 412 days). Their fee value is a partial sum, compared against the floor as if it were the whole.
- **The bot path cannot touch ClickHouse today, and should stay that way.** Its dependency tree contains no ClickHouse client and no indexer HTTP client. The decision runs in 0.5 ms at p50.
- **Most "inflated" cards are a measurement artefact,** but September's cannot be cleared from the evidence. The design does not depend on which it is: no card value is used to build the new state.

**The design (PROPOSED).**
1. **Source of truth: the sum of counted fee amounts of stored canonical trades, kept per (token, day) in `pulse.mint_daily`.** Existing card values are discarded, not carried forward and not zeroed. Each token's starting value is recomputed once from the trade rows ClickHouse already holds.
2. **Correction in both directions comes from the state being derived.** A card is never a running total that has to be adjusted. It is recomputed from the durable sum plus the fills still in memory, so it can go up or down.
3. **The frame carries the amount with its coverage.** The coverage is one of "complete", "tracked since X" or "unknown". "Unknown" is the absence of an amount, not zero.
4. **The gate rule follows from the semantics.** A tracked amount is an exact lower bound on the token's lifetime fees. So "amount ≥ floor → pass" is always correct, and "amount < floor → do not buy yet" is the safe answer. "Unknown → do not buy on this frame." This is what the product copy already promises. With an exact amount, the gate cannot be misled in the dangerous direction.

**Expected effect (ESTIMATE):** `exec_fee` 7.8 TB/day → 0 (from `R1-R2-counters-and-fees.md`); bot-eligible frames with a wrong fee value 1 to 4 a day → 0; frames that look like "zero" while the value is really unknown → 0; ClickHouse reads on the bot path: 0 today, 0 after, now guarded by a build check.

**Genuine product decisions left:** one, about wording on screen (§6). The gate rule is not a product choice, because it follows from the definition.

---

## 1. Requirements as testable statements

- **R3.** After activation, every token's fee state equals the sum of counted fee amounts of its canonical trades from a recorded starting point, in integer lamports. No value from today's cards contributes to it. If the state is wrong, it is corrected by recomputation from durable data, upward or downward, without a lifetime scan.
- **R4.** Every frame a bot can act on carries a fee value that is exactly right for its stated coverage, together with that coverage. A bot never treats an unknown value as a number, and never passes the floor on a value that overstates the truth. The decision path performs no ClickHouse read and no synchronous network read for the fee.

---

## 2. Today, measured

### 2.1 The bot path (MEASURED in code; evidence `bots/01`, `bots/02`)

| Step | Where | What happens |
|---|---|---|
| Build | `registry/mod.rs:12048`, fee copied at `:12152` | The frame is built from the committed card after the trade is applied, so trade T's frame already includes T's fee |
| Emit | `registry/mod.rs:11834` (trade), `:11953` (create, watch-only), `:11994` (migration) | One frame per counted trade of every tracked token: 20.75 M a day |
| Transport | `fanout/redis_bridge.rs:1059-1180` | Redis pub/sub `signals:trades`, batched, leader-fenced: two pods cannot publish the same trade. At most once. A sequence number exists; the bot ignores it. 0 sequence gaps and 0 lag events in 7 days |
| Consume | `st-sniper/src/bot_engine.rs:6565-6640`, `:8908` | Non-pump.fun frames dropped (9.36 M a day); 11.4 M dispatched. The decision is a pure function of one frame. No per-token fee memory, no freshness check |
| Gate | `st-sniper/src/bot_decision.rs:1309-1352` | `min_global_fees_paid_sol`. 0, negative or non-finite → blocks as "unknown"; below floor → blocks; else passes. Launch and migration entries, paper and live. Not sells |
| Reads before the buy | evidence `bots/02` | All in memory up to the executor. ClickHouse unreachable: no crate, client or URL in the bot's dependency tree. p50 0.5 ms, p99 1.0 ms per signal |

**Wire type.** `SignalsStateCore.global_fees_paid_sol: f64`, `#[serde(default)]`. Unknown and "nothing paid yet" are both 0. The coverage label the indexer computes (`global_fees_since`) is not on the bot wire.

**Who uses the floor (MEASURED, platform DB).** 55 bots have a floor: 17 live (5 active, 12 archived) and 38 paper. The 4 active running live floor bots are all migration bots, with floors of 1.5 to 4 SOL. Live floor bots buy about 116 times a day.

### 2.2 When the bot sees a wrong or misleading value (MEASURED; `pulse.signals_frames`, 2026-09-30 to 10-05)

| Case | Frames per day | Bot-eligible frames per day | Gate decisions changed |
|---|---:|---:|---:|
| Value below the token's own earlier value (card reload) | ~1,000 drops; ~18,700 frames below the running maximum | **1 to 4** | **0** at floors 1, 5, 20 SOL |
| Value 0 on an entry trigger | 0 trade frames; 2 to 4 migration announcements | 2 to 4 (announcements) | blocked as "unknown" (correct) |
| Partial history: token launched before the indexer saw it | ~64 migration-eligible tokens | ~64 | compared as if lifetime: 98 live buys in 7 days |
| Reconcile raise not on the bot wire | ~900 raises | seen on the next trade frame | delay only |

Why reloads rarely reach a bot: a reload clears `seen_create` and `migration_witnessed` together with the fee (`persistence/snapshot.rs:5571-5576`, `:3036-3041`), and both entry kinds require one of them. 99.5 % of understated frames are on tokens no bot can enter.

**What is not recorded.** Gate failures are counted, but "unknown" and "below floor" are not distinguished anywhere: `bots.candidate_log` exists with no writer. INFERRED from the frame values: failures are almost all "below floor".

### 2.3 The "inflated" cards (MEASURED; evidence `01-inflated-table-profile.txt`)

`pulse.exec_fee_inflated` keeps one observation per token, from the last time a sweep looked at it, and never refreshes it. 89 % of today's 77,995 "inflated" tokens were last observed before 4 October. For recent observations the gap is insert lag: 52 of 52 sampled cases were equal to or behind the raw rows. The September observations show a gap of 2.8 % of card value against 0.5 % now. That is either real inflation from defects fixed since, or a longer lag then, and it stays UNKNOWN. The design below does not need the answer.

---

## 3. R3: from today's values to a trustworthy state

### 3.1 Source of truth (PROPOSED)

The fee total of a token is the sum, over its canonical stored trades from a starting point S, of each trade's counted fee amount. Three properties make this the right source:
- **It is reproducible.** It is a sum over durable rows. Anyone can recompute it from ClickHouse alone, for one token-day at a time.
- **It is already maintained.** The per-trade legs are stamped on every live row, and the daily rollup sums inside the insert (R1-R2 §3.4 adds one summed column and stores the counted amount on the row).
- **It is independent of every in-memory accident.** Eviction, restart, cutover and raise-only rules cannot touch it.

The card, the Redis snapshot and the 0139 column on `pulse.token_card` are not sources. They are caches or are removed.

### 3.2 The transition (PROPOSED)

```text
1. Store the counted amount on new trade rows; add the summed fee column to pulse.mint_daily.
2. One-time fold: for days ≥ S, compute each stored row's counted amount from its stored legs
   and fold it into the rollup cells. A bounded pass over ~18 day partitions, run once.
3. Coverage per token, derived:
     complete       ⇔ the token's first trade is ≥ S and the indexer saw its creation
     tracked since  ⇔ otherwise, from max(S, the token's first row)
     unknown        ⇔ no durable answer has been read for this card yet
4. At deploy, every card takes the derived value (durable sum + fills in memory).
   Today's card values are not read, not carried forward and not zeroed.
5. Validate before switching consumers: for a sample of tokens, derived value vs today's card
   value; every difference is explained (insert lag, a known loss, or a real old overstatement).
```

**Choosing S.** The legs reached about 96 % of rows on 2026-09-17 and the router-leg clamp shipped on 09-18. S is the first day on which legs are complete and computed under the current rules. The candidate is 2026-09-18; benchmark B5 in `R1-R2-counters-and-fees.md` §6 measures it. If the stored legs cannot be shown to match today's rules for any earlier day, S is the deployment date. Either way no chain data is fetched (R2).

**Why this is not "setting to zero" or "carrying forward".** Each token gets the value its own stored trades support. For about 97 % of the tokens traded on a given day, the token is younger than S, so its value is complete, not partial (MEASURED: 2.6 % of trades on 10-04 were on tokens created before 09-16).

**The September question resolves itself.** Step 5 compares derived and card values for the same tokens. Where a September card was really above its rows, the derived value is lower and replaces it. That is the downward correction R3 asks for, and it needs no special repair.

### 3.3 Corrections after activation (PROPOSED)

| Event | What happens | Cost |
|---|---|---|
| New trade | The amount is added to the fills in memory; the frame for that trade includes it | none |
| Trade in a block that is abandoned before confirmation | Removed from memory, so the card goes down; never written to ClickHouse | none |
| Trade written later by a repair lane | The lane stamps the amount from the transaction it holds; the cell folds it; the written-cell check confirms it; the affected card re-reads its sum | one token-day check |
| A cell found wrong | The cell is rewritten from that token-day's rows | one token-day read |
| A rule change (counted accounts, router share) | A new version of the amount; the cells of the affected days are re-folded once and S is recorded per version | bounded, one-off |

The state can go down as well as up because the card is computed, not accumulated. No raise-only rule remains.

### 3.4 Restart and partial failure (PROPOSED)

- **Indexer restart or cutover.** A card that appears reads its durable sums once (one point read on the rollup, which also returns the counters). Until that read returns, the card's fee coverage is **unknown**, so no frame carries a small number that looks real. Fills that arrive meanwhile wait in memory and are added when the read lands.
- **ClickHouse unreachable.** Cards that already have their durable sum keep working from memory. New cards stay unknown until ClickHouse answers. No bot can buy on an unknown value, so a ClickHouse outage makes bots more cautious, never misled.
- **Writer behind or failing.** The durable frontier stops moving and the fills in memory grow. The card value stays correct, because it is the durable sum plus everything above the frontier.
- **Redis snapshot lost.** Nothing changes for correctness. Only the first frames of each card wait for one read.

### 3.5 Tables (PROPOSED)

| Structure | Change |
|---|---|
| `pulse.trades` | Counted fee amount stored per row (same column as R1-R2) |
| `pulse.mint_daily` | One summed fee column (same as R1-R2) |
| `pulse.token_card.global_fees_paid_lamports` (0139, live since 10-05 08:24) | Removed after the transition: a maximum-merged copy of memory cannot represent a sum that may go down |
| `pulse.exec_fee_inflated` | Removed. Step 5 replaces it |
| `pulse.signals_frames` (lab copy of frames) | Gains the coverage fields, so tuning and replay see what the bot saw |
| New tables | None |

---

## 4. R4: what the bot consumes and how it decides

### 4.1 What the bot consumes (PROPOSED)

The bot keeps consuming the frame it already receives. The frame changes in one place: the fee becomes three fields.

```text
fees_paid_lamports     Option<u64>   absent = unknown
fees_coverage          complete | tracked
fees_tracked_from      slot / timestamp   (present when tracked)
```

Why the frame and not another store:
- The frame for trade T is built after T is applied, so it is as fresh as the decision can be.
- Any extra read on the decision path (Redis key, indexer HTTP, ClickHouse) adds latency to a 0.5 ms decision and adds a failure mode, for no gain in correctness.
- The value in the frame is the card value, which is now correct by construction (§3.4).

### 4.2 The gate rule (PROPOSED, and why it is not a product choice)

A tracked amount covers every canonical trade since its starting point exactly. Fees paid before that point can only add to it. So a tracked amount is an exact **lower bound** of the token's lifetime fees.

| Frame says | Rule | Why it is safe |
|---|---|---|
| complete, amount ≥ floor | pass | exact |
| complete, amount < floor | do not buy on this frame | exact |
| tracked, amount ≥ floor | pass | the lifetime total is at least the amount, so at least the floor |
| tracked, amount < floor | do not buy on this frame | the lifetime total is unknown relative to the floor; passing could be wrong, waiting cannot mislead |
| unknown (no amount) | do not buy on this frame | there is no value to compare |

"Do not buy on this frame" is not a permanent block. The bot evaluates every frame, so the next frame with enough fees passes. This is exactly what the product copy already promises: "blocks the buy when the fee total is unknown or zero" and "tokens that were already trading when fee tracking started count up from zero" (`trenchers_fe@549af3a4`; AI tool text in `st-ai/.../read.py:425-440`).

The difference from today is not the comparison but the input. Today the input can be lower than the truth after a reload, which makes it neither exact nor a known lower bound for its stated coverage. And the input can never be told apart from unknown. After the change it is exact, so the only direction in which the gate can err is "waited when it could have bought", and only for tracked tokens whose earlier fees are not stored.

### 4.3 Optimistic amounts and abandoned blocks

The amount in a frame includes fills that are not yet confirmed (R1-R2 §2.5). If a block is abandoned, its fills leave the amount, so a bot could pass on a value that later goes down. This is bounded and small:
- A confirmed block being abandoned has not occurred; the window is the processed-to-confirmed delay, well under a second.
- Rows from blocks that never finalized are about 750 a day out of 20 million (0.004 %).
- The gate compares a total against a floor. One abandoned fill moves the total by that fill's fee, a few thousandths of a SOL.

The frame could also carry the confirmed-only amount at no cost, if a floor is ever set where this matters. Not proposed now; the numbers do not justify it.

### 4.4 Guarantees on the decision path (PROPOSED)

1. **No ClickHouse, by construction.** A build check fails if the bot's dependency tree gains a ClickHouse client or an indexer HTTP client. Today it holds by accident.
2. **No synchronous read for the fee.** The fee arrives in the frame.
3. **Sequence gaps noticed.** The bot already receives a sequence number; counting gaps as a metric makes a lost frame visible (0 measured in 7 days).
4. **Outcomes recorded.** The gate counts unknown, below floor and pass separately (a metric, or the existing `bots.candidate_log` table, which has no writer). Today nothing can show whether "unknown" ever blocks a real entry.
5. **Raises and corrections reach bots.** They become ordinary frames, because the card value changes and a frame follows. The separate reconcile path that publishes only to the frontend goes away with the reconcile itself.

### 4.5 Expected effect (ESTIMATE)

| | Today | After |
|---|---:|---:|
| Bot-eligible frames with an understated fee | 1 to 4 a day | 0 |
| Entry frames where unknown looks like 0 | 2 to 4 a day | 0 (unknown is explicit) |
| Live migration buys compared on a partial sum as if lifetime | ~14 a day (98 in 7 days) | 0 compared as lifetime; partial sums are treated as lower bounds |
| ClickHouse reads on the bot path | 0 (unguarded) | 0 (guarded by a build check) |
| Decision latency | 0.5 ms p50 | unchanged (three fields on the frame) |
| `exec_fee` reads | 7.8 TB/day | 0 |

One effect to watch: some tracked tokens with a partial sum below the floor were bought today and would wait under the new rule. How many is UNKNOWN, because today's partial and lifetime values cannot be told apart in the logs. It is bounded by the 98 such live buys in 7 days. The outcome metric in §4.4 measures it from the first day.

---

## 5. How this meets the common requirements

| | Requirement | How |
|---|---|---|
| C1 | Correctness | Exact integer source; derived card; the gate can only err towards waiting |
| C2 | Work, not SQL | 7.8 TB/day of re-derivation removed by keeping the sum durable; the bot path unchanged at 0.5 ms |
| C3 | Schema and queries together | One rollup column, one point read when a card appears; nothing on the bot path |
| C4 | No unnecessary tables | None added; two removed (`exec_fee_inflated`, the 0139 column) |
| C5 | Corrections and failures | Derived state goes up or down; restart and outage produce "unknown", never a small real-looking number |
| C6 | Metrics | Every "today" figure measured; the outcome metric added so the change can be measured |
| C7 | Semantics | Coverage on the wire; unknown is not zero; tracked is never compared as lifetime |

---

## 6. Product decision

**Q-W. DEFERRED by Anand 2026-10-05 (not ClickHouse scope).** Wording on screen when the total is tracked, not lifetime. The interface shows "Global Fees Paid" and the bot form "Min fees paid". R2 requires that a tracked value is never mistaken for a lifetime one. The data for it will be on every card (coverage and starting point). How to present it is a product choice: a different label for tracked values, a marker with the starting date in a tooltip, or both. It affects the token header, the trenches "F" pill, the filter and the bot form hint. It does not affect the gate rule (§4.2).

Two decisions from `R1-R2-counters-and-fees.md` §7 still apply here:
- **P3** (fee per fill or per transaction) must be settled before the amount becomes authoritative.
- **P1** there is now answered by §4.2 for the gate rule; only its wording part remains, and that is Q-W.

---

## 7. Validation before switching (added to the R1-R2 benchmark)

| # | Test | Pass |
|---|---|---|
| B7 | Derived fee value against today's card for a stratified sample of tokens (young, old, re-adopted, September "inflated") at a common slot | Every difference explained: insert lag, a known loss, or a real old overstatement (which answers the September question) |
| B8 | Replay one hour of frames with the new fields through the gate (paper mode) | Decisions identical to today except where today's input was understated, unknown, or partial below the floor; each difference listed |
| B9 | Indexer restart on a test instance during the replay | No frame carries a small known value for a card whose durable read has not landed; frames show unknown until it does |

---

## 8. What happens next

1. Anand: Q-W, and P3 from the R1-R2 analysis.
2. The benchmark environment from `R1-R2-counters-and-fees.md` §6, with B7 to B9 added.
3. Two changes are independent of the schema and remove risk rather than tune queries: the gate outcome metric (§4.4 item 4) and the build check that keeps ClickHouse off the bot path (item 1). They can be proposed as their own units before anything else.
