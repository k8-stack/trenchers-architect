# Counters and Global Fees Paid: from requirement to design

**Written:** 2026-10-05 · **Status:** ANALYSIS AND PROPOSAL. Read-only. Nothing here is built, applied or benchmarked yet.
**Answers:** requirements R1, R2 and C1 to C7 in `DECISIONS.md`.
**Place in the plan:** a vertical slice through steps 2 to 7 of `../01-redesign-plan.md` for two problems, done first at Anand's request. Its conclusions about shared tables (`pulse.trades`, `pulse.mint_daily`) are inputs to steps 4 and 5 for the whole workload, where they are weighed against the other surviving reads (`../workload-map.md` §8).
**Evidence:** `../evidence/2026-10-05-R1R2/{counters,fees}/` (new), `../evidence/2026-10-05-A1/{counters,exec-fee}/` (Step 1). Code at the deployed commit `af9b3b44b`.

Labels: **MEASURED** (production number or code read at the deployed commit), **INFERRED**, **PROPOSED** (this document's design), **ESTIMATE** (a forecast the benchmark must confirm), **UNKNOWN**.

---

> **2026-10-06: the counters part (§2) is superseded by `../solving/01-counters-exact-and-cheap.md` (Linear TRE-6074).** Research found the V1 written-cell check unaffordable on today's layout (~1 GB per cell, not 58 MB) and V2 day identity incomplete; the confirmation gate is feasible. The fee part (§3) still stands.

## 0. The answer in one page

**Both problems are the same problem.** A lifetime counter and a fee total are each a sum of per-trade amounts. Today that sum is kept in four places that disagree, three of which can only go up, and the system spends 34 TB a day re-reading raw trades to argue about which is right.

| Copy | What it is | Exact? | Can be corrected? |
|---|---|---|---|
| In-memory card | what users and bots see | No: applied 540 trades twice in one day; restarts at zero after eviction | No: raise-only |
| Redis snapshot | a copy of the card | Copies the card's errors | Follows the card; deleted at eviction |
| `pulse.mint_daily` | sums every row inserted into `pulse.trades`, per (token, day) | **Yes against stored rows: 10 of 10 closed days match exactly** | Only by rewriting a cell |
| `pulse.trades` | every stored trade | Contains ~750 phantom rows and fork twins a day that nothing removes | No delete path |

**The design (PROPOSED), in four sentences.**
1. **One durable sum per token, in the table that already holds it.** `pulse.mint_daily` stays the authoritative aggregate for counters, and gains the fee amount as one more summed column. No new table.
2. **The card stops being a second truth.** A card's value is "the durable sum, plus the trades still in memory that the durable store has not folded yet". It is rebuilt from one small keyed read whenever a card appears, so eviction, restart and cutover can no longer lose or inflate anything.
3. **Only real trades reach the durable store.** Trades are shown live as they arrive, but written to ClickHouse only once their block is confirmed. Abandoned-block trades are dropped from memory and never stored, so ClickHouse needs no retraction machinery.
4. **Verification stays exact and complete, and stops scanning lifetimes.** It becomes two exact checks: every (token, day) cell a repair writer actually wrote, and a whole-day identity that detects any double count. Neither is sampled.

**Expected effect (ESTIMATE from measured rates; to be confirmed by the benchmark in §6):**

| | Today | After |
|---|---:|---:|
| Counter verification scans (`counters_rebuild` + shadow) | 26.7 TB/day, 2,875 killed | 0 lifetime scans; under 0.1 TB/day of scoped exact checks |
| Fee re-derivation (`exec_fee`) | 7.8 TB/day, 147 killed | 0 |
| Rollup reads (`mint_daily_counters`) | 1.45 TB/day | about 0.03 TB/day |
| **Total for the two problems** | **~36 TB/day, ~3,035 killed** | **~0.1 to 0.2 TB/day, 0 expected** |
| Trades double-applied on cards | 540/day, never corrected | 0 by construction |
| Phantom and fork rows stored | ~750 + twins per day | 0 |
| Fee total lost at eviction, restart, cutover | yes (816 restores/day) | cannot be lost |

**What needs Anand:** three product decisions (§7) and a place to run the benchmark (§6). No implementation choice is being handed back.

---

## 1. The two requirements, restated as testable statements

**Counters (R1).** For every token, the lifetime trade count, buy count, sell count, SOL volume and venue-fee total equal the same quantities computed over the token's **canonical trades**. The verification that proves this is never disabled, sampled or weakened, and it does not scan a token's lifetime.

**Global Fees Paid (R2).** For every token, the fee total equals the sum of the per-trade fee amounts of its canonical trades from a recorded starting point. Every consumer can tell "tracked since X" from "complete lifetime" and from "unknown". No historical chain backfill.

**Canonical trade (PROPOSED definition, used by both).** One fill, identified by `(signature, event_index)`, in a block that the cluster confirmed. A transaction that appears at two slots is one trade. A fill in a block that was abandoned is not a trade.

This definition is a technical determination, not a product choice, for three reasons that are all measured:
- The mismatches the current check reports are mostly the two sides using different identities: the raw side counts one per `(signature, event_index)`, the rollup counts stored rows, and a signature stored at two slots makes them differ by one for ever.
- A row from an abandoned block describes a trade that did not happen. Counting it is the "1 to 5 trade overcount" R1 refuses.
- `(signature, event_index)` is the key every guard in the writer already uses.

---

## 2. Counters

### 2.1 Current architecture (MEASURED)

```text
Processed-commitment stream
        │  every fill, about 1 s before confirmation
        ├──────────────► in-memory card: tx_count += 1 …        (no dedup; raise-only)
        │                      │ every 1 s
        │                      └──► Redis snapshot             (deleted when the card is evicted)
        └──► writer (≤ 5 s batches) ──► pulse.trades ──MV──► pulse.mint_daily (sum per token, day)

Repair writers (gap heal, catch-up, walks) ──► pulse.trades only. The card is NOT told.
        └──► "rebuild counters" for the mint:
               1. read the mint's lifetime sum from mint_daily
               2. if the mint was "recently written": re-derive the WHOLE LIFETIME from pulse.trades
                  and compare                                   ← 26.4 TB/day
               3. apply the result only if it raises tx_count
```

Counters on the card: `tx_count`, `buy_count`, `sell_count`, `total_volume_sol`, `total_fees_sol` (venue fees), all additive. `total_volume_usd` is not additive (lifetime SOL volume times the current SOL price) and is outside this analysis. Consumers are the interface and its filters; no bot gate reads a lifetime counter.

### 2.2 Why it is expensive, and what is unnecessary

| Work | Cost/day | Why it happens | Necessary? |
|---|---:|---|---|
| Lifetime raw re-derivation after a repair writer touched a mint | 26.4 TB, 2,875 killed | The check has no notion of *what was written*, so it re-reads everything. Mints are marked before the dedup filter and re-marked on every requeue (22,714 requeues) | No. Rows written by repair writers: about 15,000 to 26,000 a day |
| Same, for mints whose scan can never finish | 14.5 TB of the above | 583 mints time out and are retried all day | No |
| Rollup read at 171,000 rows per call | 1.45 TB, 148,521 calls | 48 parts across 20 month partitions; a lifetime read opens ~43 parts and one 8,192-row granule in each | The read is needed; the cost is layout |
| Rollup read repeated on every sweep | most of the 148,521 calls | The card cannot be trusted to hold what it was given, so every sweep asks again | No |
| Bound shadow | 0.26 TB | Checks the floor used by the raw read | No, once the raw read is gone |

**What the check actually finds (MEASURED).** 16,345 agree, 488 disagree. The disagreements are not double counts:
- Rollup above raw by 1 to 5: a signature stored at two slots. Rollup counts rows, raw counts signatures.
- Large gaps: the raw read's lifecycle floor cut real history. The rollup was right in three of four checked.
- Nothing repairs a disagreement, so the same ~250 mints disagree every day.

**What the check cannot find (MEASURED).** The card's own errors: 540 trades applied twice in the window, and every card that returns after eviction starting from zero (4,130 of 5,390 re-adoptions judged never asked for a rebuild; an hour later 2,943 were still thin). The 26 TB/day guards the copy that is already exact and does nothing for the copy users see.

### 2.3 What must remain exact

1. Each canonical trade is counted exactly once in the durable aggregate.
2. No non-canonical trade is counted.
3. What a consumer reads converges to the durable aggregate plus the trades not yet folded, and is never permanently above or below it.
4. A violation of 1 or 2 is detected by a check that is complete (it cannot miss one) and exact (integer equality).

### 2.4 Data model (PROPOSED)

**State that needs to exist: one additive aggregate per (token, day), and nothing else durable.**

- **Authoritative aggregate: `pulse.mint_daily`, reused.** It is already additive, already fed inside the trade insert, already keyed `(mint, day)`, and already exact against stored rows. A lifetime value is the sum of a token's day cells (most tokens live one or two days: 108,000 new cells a day against 57,000 creates).
- **The card becomes a cache with a defined formula:**

  ```text
  card value  =  durable sum for the token (all cells)
               + fills in memory whose slot is above the durable frontier
  ```

  The **durable frontier** is the highest slot whose rows are fully committed. It requires the writer to commit whole slots (a slot's rows never split across batches), which makes "everything at or below slot F is in ClickHouse, nothing above F is" true at every instant.
- **In-memory pending set, keyed by `(signature, event_index)`.** A fill enters it when the stream delivers it and leaves when its slot is committed (it is then in the durable sum) or abandoned (it is dropped). Applying the same fill twice is a no-op, because it is a set. This removes the double-applies and gives the card a way to go down.
- **Redis snapshot:** stays, as a restart accelerator only. It is never the source of a counter.
- **`pulse.token_card`:** carries no counters. It stays the identity row.

**Why not keep a running total in the card row (`pulse.token_card`) instead?** It was considered because the row exists and is read at re-adoption. Rejected on measured grounds: it is a copy of memory (so it preserves memory's errors), it is written on 11 card-image triggers and none per trade (so it is stale by an unbounded time), and its merge keeps the latest version or the maximum, neither of which is a sum. An additive quantity belongs in an additive structure.

### 2.5 Live and unconfirmed data, corrections, durability (PROPOSED)

**Two lanes from one stream.**

```text
stream (Processed) ──► live lane:    pending set → card display, WebSocket frames   (immediate)
                  └──► durable lane: hold each slot's fills until the slot is CONFIRMED,
                                     then commit the whole slot to pulse.trades
                                     (abandoned slot: discard, and remove its fills from pending)
```

- The product still updates at live speed. The durable store trails by the confirmation time, well under a second in normal conditions, against an insert lag that is already 3.4 s at the median and 6.3 s at p99.
- **Confirmed, not finalized**, is the proposed gate: finalization adds about 13 s, and a confirmed block being abandoned has not occurred on the network. The existing hourly phantom audit stays as the monitor that proves the store holds zero rows in skipped slots.
- **Retraction is then an in-memory event only.** The fills of an abandoned slot are removed from the pending set; the card goes down by exactly those fills. ClickHouse never stores them, so it needs no tombstones, no signed sums and no rebuild. This is why the gate is preferred to "store everything and retract later": the retract-later route needs negative folds in every additive rollup (daily rollup, candles, trader PnL, 5-minute rollup) and is what the current repair lanes are a symptom of.
- **Repair writers** (gap heal, catch-up, walks) keep writing to `pulse.trades`; the view folds their rows; the writer reports back which (token, day) cells it actually inserted into (it already knows, per row, what each dedup door dropped); the affected cards re-read their sum. No lifetime rebuild.
- **Restart, eviction, cutover:** a card that appears is built from the formula in §2.4. Nothing durable is lost because nothing durable lived in the card.

**What has to be verified before this is committed to (UNKNOWN today):** that the stream can deliver slot-status updates (confirmed, dead) on the current provider plan. Nothing in the indexer consumes them today. If it cannot, the durable lane is a second subscription at Confirmed commitment; the design is unchanged and the cost is stream volume. A hold-until-block-metadata mechanism is already being added to the indexer (PR #3037), so a per-slot hold is not a new shape of code.

### 2.6 Verification: exact, complete, and scoped (PROPOSED)

Verification is kept in full. What changes is that it checks the things that can break, where they can break.

| Check | What it proves | How | Cost |
|---|---|---|---|
| **V1. Written-cell check** | A repair writer's rows were folded exactly once | For each (token, day) cell the writer reports as inserted: the cell's sums equal the sums over that token's canonical rows on that day. Mismatch → the cell is rewritten (the existing `rollup_repair` path) and the event is alerted | One token-day read per written cell. ≤ 26,000 rows/day are written by repair writers, so at most that many cells, usually far fewer (ESTIMATE) |
| **V2. Day identity** | No row anywhere was folded twice, for any token | Per day: the sum of all cells' trade counts equals the number of distinct trade identities stored for that day. The view folds inside the insert, so a row cannot be folded zero times; any double fold makes the left side larger. This is a complete detector | One aggregate over the rollup's cells for the day plus one distinct count of the day. It runs today as `fold_confirm`: 25 GB/day |
| **V3. Canonical store** | No abandoned-block row is stored | The existing hourly skipped-slot audit, expected to read zero after the gate | negligible |
| **V4. Card equals formula** | A card's displayed value equals durable sum + pending | Compared whenever a card re-reads its sum; a difference is a bug in the pending set, counted and alerted | no extra read |

V1 and V2 together are stronger than today's check: V2 covers every token every day (today 63 % of rebuilds are not verified at all), and V1 covers every repair write at the grain it was written. Neither reads a lifetime. When V2 fails for a day, the offending tokens are found by one grouped read of that day, and their cells go to V1's repair.

The existing per-(token, day) verify (`rollup_repair::note_post_write`) is the right shape and is reused. MEASURED: it has not run once in 7 days, because only the walk lane feeds it and the gap healer does not. Its hourly budget of 60 and its "drop after 6 inconclusive tries" rule are incompatible with R1 and must go: a cell that cannot be verified must stay pending and alert, never be dropped.

### 2.7 Physical organization and query pattern (PROPOSED; ESTIMATE until benchmarked)

**Access patterns that remain for counters.**

| Pattern | Frequency (ESTIMATE from measured rates) | Shape |
|---|---|---|
| A. Lifetime sums for one token (card appears) | ~5,000 to 10,000/day (re-adoptions and adoptions), plus touched tokens after repairs | point by token, all days |
| B. Lifetime sums for all live cards (process start) | once per boot | one ordered pass |
| C. One (token, day) cell and its canonical rows (V1) | ≤ 26,000/day | point by token and day, on both tables |
| D. Day totals (V2) | 1 per closed day, plus a rolling check of the open day | aggregate over one day |

**`pulse.mint_daily` (reused, reorganized).**
- **Sort key stays `(mint, day)`.** Patterns A and C are prefix lookups on it. Pattern B is its natural order.
- **Partitioning: none**, instead of by month. A lifetime read today opens parts in up to 20 month partitions (17.1 on average); the table is 1.81 GiB and gains ~108,000 cells a day, so one partition lets merges keep it in a handful of parts. Pattern D reads by `day`, which a small skip index or a 7 M-row scan serves (the whole table is under 2 GiB).
- **Small granules.** A point read fetches one granule per part. At 8,192 rows that is 171,000 rows per call across ~43 parts; at 256 to 1,024 rows over ~5 to 8 parts it is about 2,000 to 8,000 (ESTIMATE: 20× to 85× fewer rows).
- **Move the signature states out of the hot row.** `first_sig` and `last_sig` are 73 % of the table's bytes and no counter read uses them. Whether they are needed at all is decided with the coverage reads in steps 2 and 4.
- **New summed column for the fee amount** (§3). Same cell, same read.

**`pulse.trades`, as far as these two problems are concerned.** The only raw-trade read left is pattern C: "this token's rows on this day". On today's slot-ordered table that costs about 58 MB per call even for a one-day window, because the token's rows are scattered through the day. Clustered by token inside a time partition it is the token's rows for that day (190 on average: 20.8 M trades over 108,000 token-days). So pattern C asks for trades to be ordered by token within a time partition. That agrees with the other surviving raw-trade reads in `workload-map.md` §8 (top traders, tape first page, cold open, first-time cohort scans), all keyed by token with a time range. The trades layout is decided in step 5 across all of them; this analysis contributes pattern C and its weight.

**The queries.**

```sql
-- A. A card appears: one read gives counters, fee total and coverage.
SELECT sum(trades), sum(buys), sum(sells), sum(vol_lamports), sum(fees_lamports),
       sum(exec_fee_lamports),            -- §3
       min(min_slot), max(max_slot)
FROM pulse.mint_daily
WHERE mint = {mint};

-- B. Process start: the same, grouped, for every token in the snapshot (or the whole table: < 2 GiB).
SELECT mint, sum(trades), … FROM pulse.mint_daily GROUP BY mint;

-- C. V1 for one written cell: both sides keyed by (mint, day), integer equality on every sum.
SELECT sum(trades), … FROM pulse.mint_daily WHERE mint = {mint} AND day = {day};
SELECT count(), countIf(side = 'buy'), … FROM pulse.trades
WHERE mint = {mint} AND block_time >= {day} AND block_time < {day} + 1;   -- canonical rows only, by construction

-- D. V2 for a day.
SELECT sum(trades) FROM pulse.mint_daily WHERE day = {day};
SELECT count() FROM pulse.trades WHERE <day partition>;                    -- distinct identities; equal to stored rows once the store is canonical
```

The exact SQL is fixed in step 6 against the final layout. What is settled here is the pattern: point reads by token on the rollup, a token-day read on trades, and day aggregates. No statement reads a token's lifetime from raw trades.

### 2.8 Expected improvement for counters (ESTIMATE)

| Family | Today | After | Basis |
|---|---:|---:|---|
| `counters_rebuild` | 26.44 TB, 20,026 calls, 2,875 killed | 0 | Replaced by V1 |
| V1 written-cell checks | (not running) | ≤ 26,000 token-day reads/day; under 0.05 TB on a token-clustered layout | 190 rows per token-day on average. On today's layout the same checks would cost up to ~1.5 TB (26,000 × 58 MB), which is the upper bound if only the scope changed |
| V2 day identity | 0.025 TB | 0.025 TB or less | Already running |
| `counters_bound_shadow` | 0.26 TB | 0 | No bounded raw read left |
| `mint_daily_counters` | 1.45 TB, 148,521 calls | ~0.03 TB | Fewer calls (cards hold what they are given) × 20 to 85× fewer rows per call |
| **Total** | **28.2 TB, 2,888 killed** | **~0.1 TB, 0 expected** | |

Side effects outside this family, because they share the cause (abandoned-block rows and re-derivation): candle repair's fork and phantom rebuilds (0.8 TB of SELECTs plus 0.8 TB of INSERT…SELECT), the ATH summary re-read after every counter rebuild (0.12 TB), and the exec-fee scan (§3).

---

## 3. Global Fees Paid

### 3.1 Current architecture (MEASURED)

- **Definition.** Per trade event: network fee + transfers to counted tip accounts and terminal fee wallets + a share of the Axiom router fee (default 50 %), with a clamp on the router leg. Failed transactions contribute nothing.
- **Computed once already.** At ingestion the three raw legs are stamped on the trade row (`network_fee_lamports`, `counted_tip_lamports`, `router_fee_gross_lamports`; on 99.9 % of rows since 2026-09-17) and the derived amount is added to the card.
- **The card total** is a floating-point SOL value, raise-only, lost when the card is evicted (about 75,000 evictions on a normal day, 243,000 in the Step 1 window), and lost for changes made by the outgoing pod during a deploy cutover (3 of 3 cases checked).
- **The recovery** is `exec_fee`: re-sum the legs over the token's whole life in `pulse.trades`. 34,840 calls, 7.8 TB/day; 97 % change nothing.
- **A durable column appeared four hours before this analysis** (`pulse.token_card.global_fees_paid_lamports`, migration 0139, live 2026-10-05 08:24 UTC). It is written only when a card image is written for another reason, never when the fee changes; it merges by maximum; and only one re-adoption lane writes an image at once.

### 3.2 Why it is expensive, and what is unnecessary

| Work | Cost/day | Necessary? |
|---|---:|---|
| Lifetime re-sum when a token settles | 7.8 TB, 147 killed | No. The amount was computed at ingestion and the legs are on the rows; the scan exists because the only place the *sum* lives is volatile |
| Re-sum that changes nothing | 97 % of calls | No |
| Writes to `pulse.exec_fee_inflated` | 34,700 rows, ~4,300 parts | No. No code reads it |

Two beliefs from Step 1 are corrected by the new evidence:
- **"A restored value did not reach the durable row" was not a defect.** The column did not exist yet during that window.
- **"76,901 cards are inflated" is a measurement artefact.** In 52 of 52 sampled recent cases the card was equal to or behind the raw rows by block time. The check read ClickHouse 3 to 6 seconds behind the card and recorded the difference as inflation. The table is a pile of stale one-time observations. (Whether September's observations contain real inflation from defects fixed since is UNKNOWN; it does not affect the design, which does not trust card values as a baseline.)

### 3.3 What must remain exact

1. Each canonical trade's fee amount is added exactly once.
2. The amount added for a trade is the amount computed when that trade was ingested, in integer lamports.
3. The total has a recorded starting point, and whether it covers the token's whole life is known.
4. Unknown, zero, tracked and lifetime are four distinguishable states at every consumer.

### 3.4 Data model (PROPOSED)

**The fee total is one more additive quantity of a trade. It goes where the other additive quantities already are.**

- **Per trade: one integer column on the trade row holding the counted amount**, the same number the card adds, computed once at ingestion. Today the row stores the raw legs and the share and clamp are re-applied in SQL whenever someone sums them; that re-derivation is what makes "the sum" depend on which binary and settings read it. Storing the counted amount makes the fee an ordinary summable fact. The raw legs can stay for audit.
- **Per (token, day): one summed column in `pulse.mint_daily`**, filled by the same view in the same insert. Durable, integer, additive, covered by V1 and V2 without a new check. **No new table.**
- **The card's fee total uses the formula of §2.4**: durable sum plus pending fills. One read returns counters and fee together.
- **Coverage is derived, not stored separately.**
  - `tracked_from` for a token = the later of the accounting's activation point and the token's first row in the rollup.
  - `complete` (the value is a true lifetime total) = the token's first trade is at or after the activation point and the token was seen from its creation.
  - A token with no rows since activation has state **unknown**, not zero.
- **Activation point: one recorded value** (a slot and a version), written when the new accounting goes live.

**Why not the card row (`pulse.token_card`, the 0139 column)?** It was inspected first, as R2 asks. It is the wrong shape for a sum: it is written on card-image triggers and not on fee changes, it merges by maximum so two writers from the same base lose an increment, it cannot be lowered, and it replaces whole rows so fee exactness would depend on identity writes. Once the rollup carries the fee, that column is redundant and should be removed rather than kept as a second copy.

**Why not a new fee table?** Nothing in the workload asks for fees at a grain or key different from the counters. Every read that wants the fee total also wants, or can take, the counters.

### 3.5 Establishing the state for existing tokens (PROPOSED)

R2 asks that existing tokens have a meaningful tracked state without a historical backfill.

- **Default: activation at deployment.** From the activation slot every stored trade carries its counted amount and folds into its cell. A token that already existed shows "tracked since activation", starting from that point. No chain data is fetched.
- **Optional extension, inside ClickHouse only, if it validates.** The raw legs are already stored on rows since mid-September. A one-time fold of those stored legs into the new column would move `tracked_from` back to the first day whose legs are complete and computed under the current rules (candidate: 2026-09-18, the first full day after the legs reached ~96 % of rows and the clamp shipped). This is not a chain backfill: it reads about 18 day partitions once. It is proposed only if the benchmark's validation passes (§6); otherwise activation stays at deployment. The value of doing it is continuity: without it every existing token's displayed total restarts at activation.
- **Existing card totals are not used as a baseline.** They are floating-point, were lost and restored an unknown number of times, and cannot be shown to be exact.
- **Repair lanes must stamp the amount too.** Today a trade written by a heal or replay lane carries zero legs (about 400 rows a day, 0.002 %). For the total to be exact, whichever lane first writes a trade computes its amount; those lanes already hold the transaction.

### 3.6 Consumers and product semantics (MEASURED today; change PROPOSED)

Today "unknown" cannot be represented anywhere: the value is a plain number, and consumers disagree about zero (the bot gate blocks on it, displays print "0", a maximum-only filter passes it). A coverage label (`global_fees_since`) is already served by the indexer and read by no consumer.

PROPOSED: the value travels with its coverage everywhere it travels (HTTP card, board frame, room frame, the bot signal, the lab frames): amount, `tracked_from`, and `complete`. Unknown is the absence of an amount, not zero. How each consumer *presents or acts on* a tracked-but-not-lifetime value is a product matter (§7); that it must be able to tell is not.

### 3.7 Expected improvement for fees (ESTIMATE)

| | Today | After |
|---|---:|---:|
| `exec_fee` | 7.83 TB/day, 34,840 calls, 147 killed | 0: the fee arrives in the same read as the counters |
| Writes to `pulse.exec_fee_inflated` | ~4,300 parts/day | 0 |
| Extra writes for the durable fee | (0139: rides card images) | 0: the fold happens inside the existing trade insert |
| Totals lost at eviction, restart, cutover | 816 restores/day, plus cutover losses | cannot occur |
| Precision | floating-point SOL on the card | integer lamports end to end |

One fact to settle in step 2, because it is part of "exact": the amount is added **per trade event, not per transaction**, so a transaction with 12 fills adds its network fee 12 times (MEASURED in code). Whether that is the intended definition is question P3 in §7.

---

## 4. What changes, and what does not

**Reused as they are:** the per-trade fee computation at ingestion; the materialized view feeding the daily rollup inside the insert; the writer's dedup doors and pre-existence probes; the per-(token, day) verify and cell-rewrite code; the day-identity check; the skipped-slot audit; the Redis snapshot.

**Changed (PROPOSED):**

| Area | Change | Kind |
|---|---|---|
| Ingestion | Durable writes gated on confirmation; whole-slot commits; a durable frontier | indexer |
| Card | Value = durable sum + pending set keyed by trade identity; no raise-only rule | indexer |
| Repair writers | Report inserted cells; stamp the fee amount | indexer |
| Verification | V1 on written cells with no budget cap and no drop rule; V2 kept; lifetime verify and bound shadow removed | indexer |
| `pulse.trades` | One integer column for the counted fee amount; layout clustered by token within a time partition (decided in step 5 with the whole workload) | schema |
| `pulse.mint_daily` | One summed fee column; one partition; small granules; signature states moved out of the hot row | schema |
| `pulse.token_card` | The 0139 fee column removed once the rollup carries the fee | schema |
| `pulse.exec_fee_inflated` | Removed | schema |
| Wire formats | Fee amount carries `tracked_from` and `complete`; unknown is not zero | API, bots, frontend |

**New tables: none.**

**One-time cleanups** (bounded, driven by ledgers that already name the rows): the fork twins and phantom rows already stored, so that history also satisfies the canonical definition; and the stale `exec_fee_inflated` rows.

---

## 5. How this meets the common requirements

| | Requirement | How |
|---|---|---|
| C1 | Correctness is non-negotiable | Verification is kept, made complete (every token, every day) and exact (integer equality). The copy users see becomes derived from the exact one |
| C2 | Optimize the work, not the SQL | 34 TB of re-derivation is removed by keeping the sum durable, not by making the scan faster |
| C3 | Schema and queries together | The read patterns that remain (§2.7) are stated first; the rollup's partitioning and granules and the trades clustering follow from them |
| C4 | No unnecessary tables | None added; one made redundant (`exec_fee_inflated`), one column made redundant (0139) |
| C5 | Corrections and failures without full rebuilds | Abandoned blocks never reach the store; duplicates are caught at the cell (V1) and the day (V2); eviction, restart and cutover rebuild a card from one keyed read |
| C6 | Metrics as proof | Every "today" number is measured; every "after" number is an estimate tied to a measured rate and named for the benchmark |
| C7 | Product semantics | Tracked, lifetime, zero and unknown are distinct end to end; the same rule is applied to lifetime counters of tokens not seen from birth (§7, P2) |

---

## 6. Benchmark and validation plan (not yet run)

Production is read-only for this work and there is no ClickHouse on the analysis machine, so the benchmark needs a non-production instance. Candidates: the staging lab instance, the ft-1 harness, or the copy the P1 restore drill produces.

| # | Test | Data | Compare | Pass |
|---|---|---|---|---|
| B1 | Rollup point read | A full copy of `pulse.mint_daily` (1.8 GiB) in the current and the proposed layouts | 1,000 literal mints drawn from the production query log across the size distribution: rows, bytes, parts, partitions, p50/p95/p99 | Results identical; rows per call down by at least 20× |
| B2 | Token-day read on trades (V1) | Two day partitions of `pulse.trades` (about 42 M rows) in the current and a token-clustered layout | The token-day reads for that day's repair-written cells | Results identical; bytes per check down by two orders of magnitude |
| B3 | Day identity (V2) | Same two days | Sum of cells against distinct identities | Equal, and a deliberately double-inserted batch is detected |
| B4 | Fee fold | Same two days, with the counted amount computed from the stored legs | Cell fee sums against the sum over rows; a sample against today's `exec_fee` result for the same mints at a common slot bound | Integer-equal |
| B5 | Fee baseline validation (for the optional extension in §3.5) | The partitions from 2026-09-16 on, one aggregate per day | Share of rows with legs; counted amount under today's rules against the legs as stored | Decides the earliest valid `tracked_from`, or that it stays at deployment |
| B6 | Card formula | A replay of one hour of the stream on a test indexer, with injected duplicate deliveries and an injected abandoned slot | Card value against durable sum + pending at every step | Never differs; duplicates are no-ops; the abandoned slot is retracted |

The one production read this needs is the export for B2 to B5: bounded day partitions, read once, off-peak, with a byte limit set on the session.

Two technical checks precede the build, not the benchmark: slot-status availability on the stream (§2.5), and the measured confirmation delay on our stream, to state the durable store's lag as a number.

---

## 7. Decisions that are genuinely product decisions

Only these three. Everything else above is determined by the evidence.

- **P1. ANSWERED BY ANALYSIS 2026-10-05 (`R3-R4-fee-state-and-bots.md` §4.2): a tracked amount is an exact lower bound, so "pass if amount ≥ floor, otherwise wait; unknown → wait" is the safe rule and matches the existing product copy. Only the on-screen wording remains, as Q-W there.** Original text: What a bot's fee floor does with a value that is tracked but not lifetime. Today the gate compares whatever number it has; 48 bots have a floor and 13 run live. With coverage on the wire the gate can (a) compare the tracked amount as it is, (b) apply the floor only to tokens whose total is complete, or (c) treat not-complete as unknown and block. Bots enter at launch or migration, where the total is complete for any token born after activation, so the choice matters for older tokens. And the wording on screen when the total is tracked rather than lifetime.
- **P2. Lifetime counters of tokens not seen from birth.** The same semantics rule applies to trades, buys, sells and volume: for a token adopted mid-life the durable sum covers only what we hold. A coverage flag already exists on the card (`history_complete`) and no screen reads it. Show a marker, show nothing different, or hide the counter until history is complete?
- **P3. DECIDED 2026-10-05: keep the current per-fill (per trade event) definition.** Per-event or per-transaction fee. A transaction with several fills currently adds its network fee and tips once per fill. Is "fees paid" meant per fill (which is what is built, described as Axiom parity) or once per transaction? It changes the amount, so it has to be settled before the amount is made authoritative.

---

## 8. What happens next

1. Anand: P1 to P3, and where the benchmark may run (§6).
2. The two technical checks in §6.
3. Benchmark B1 to B6; replace every ESTIMATE in this document with a measured number.
4. Feed patterns A to D and the proposed organization of `pulse.mint_daily` and `pulse.trades` into steps 4 and 5 for the whole workload; the trades layout is decided there.
5. Migration plan for these two problems as phases of step 8, each with validation and rollback.

**Independent of the schema**, and consistent with the rule against tuning current queries: three of the changes above remove work rather than tune it, keep or strengthen exactness, and could be proposed as their own units before any table changes. They are (i) mark a mint for verification only when rows were really inserted and clear the mark when it verifies; (ii) verify the written (token, day) cells instead of the lifetime, through the existing cell-verify path; (iii) make both sides of the comparison count the same identity. On today's layout that takes the counter verification from 26.4 TB/day to at most about 1.5 TB/day (ESTIMATE), with the remaining cost removed by the layout. This is offered as an option; nothing is started.
