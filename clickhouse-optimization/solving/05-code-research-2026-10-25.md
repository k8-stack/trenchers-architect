# Issue 5 · Code research for "cohorts under 0.5 TB/day" (2026-10-25)

Read-only. Code: `~/TrenchersAI/st-wt-i5-botoff` @ **`f8244e391`** (branch `chore/issue5-final-cleanup`, near main; "docs(indexer): rollback of the removed cohort switches is a code revert"). Paths below are under `crates/st-indexer/src/` unless stated.
Live numbers: prod `system.query_log` last 24 h to 2026-10-25 ~10:50Z and Prometheus `st_indexer_cohort_trust_total` `increase[24h]` (both MEASURED this session, read-only).

Labels: MEASURED, INFERRED, ESTIMATE, PROPOSED.

---

## 0. The answer in short

| Family (24 h, MEASURED) | Calls | TB read | Rows/call | Source |
|---|---:|---:|---:|---|
| Bundle-block rescan (`GROUP BY slot HAVING uniqExact(signature) >= 4`), hash 267998656869026731 | 57,022 | **5.30** | 1.33 M | `cohort_backfill.rs:1751` `ch_bundle_blocks_sql` |
| Same, DBC venue-scoped variant, hash 2127353035291788836 | 4,510 | 0.34 | 1.20 M | same fn, `venue = ?` arm |
| Transfers coverage guard, hash 3168336454815457221 | 263 | **1.15** | **273 M** | `cohort_backfill.rs:1092` `ch_transfers_coverage_sql` |
| Stored cohort read-back, hash 16474876222149999325 | 87,477 | **1.13** | 20 k | `cohort_backfill.rs:3362` `persisted_cohort_sql_projecting` |
| DBC airdrop transfer follower | 4,510 | 0.07 | 0.29 M | `cohort_backfill.rs:1979` `ch_transfers_sql` |
| Blank guard (`SELECT insiders ...`) | 5,088 | 0.015 | 20 k | `cohort_backfill.rs` `answer_blank_guard` |
| **Total** | ~159 k | **~8.0** | | |

(The `holder_flows.rs` transfer queries, ~0.9 TB, also hit `pulse.transfers` but are not cohort work.)

Why it is still expensive after Parts 1 and 2:
1. **A rescan can never prove an old-rule row, so those rows are rescanned on every reload for ever.** A rescan only unions bundlers, so it cannot remove old-rule members. A proof is granted only when the restored row was already under the running rule (`restored_current`, `cohort_backfill.rs` ~6700: `anchored == 2 && venue matches && sniper_window == running && epoch_of(rule_epoch) == COHORT_RULE_EPOCH`). Only the bulk job (`cohort_rederive.rs`, `REDERIVED_BIT`) can re-prove such a row, and it is **off** (`k8s/frankfurt/apps/st-indexerd.yaml:716` `COHORT_REDERIVE=off`). The rescan memo (`cohort_trust::rescan_memo_covers`, `cohort_trust.rs:716`) is per process, so each restart starts the cycle again.
2. **Epochs 4 and 5 (10-21) made every epoch-3 proof stale** (`decide` -> `RuleChanged`, `cohort_trust.rs:296`). The epoch-3 bulk job's output was thrown away (memory: rerun stopped on a transfers-era 60 s timeout).
3. **Born tokens often never get a usable proof.** The proof is `head - 300` at the moment the row is written (`cohort_trust.rs:183` `complete_through_slot`). A row is written only when membership grows (dirty). Trust needs `complete_through_slot >= create_slot + 27,000` (`cohort_trust.rs:299`). I found no forced re-publish once the era closes (grep for `era_complete`/`EraOpen` writers; INFERRED). So a token whose cohort stopped growing in its first minutes keeps an `era_open` proof.
4. **DBC-family rows are never trusted** (`cohort_backfill.rs` ~6650: `is_dbc_family() -> 0` proof; ~6730: no memo for DBC). Every DBC reload rescans and runs the transfer arms.
5. **The coverage guard re-reads 45 days of `pulse.transfers` every 60 s while there are candidates** (TTL `cohort_backfill.rs:1162`, lookback `:1060`). Its answer only changes when the transfers writer has an outage.
6. **The read-back reads whole 8,192-row granules of `Array(String)` columns.** `pulse.cohorts` still has `index_granularity = 8192` (no migration changed it; target DDL in `tables/cohorts.md` §3 is G 256). It runs on every restore, including every restart snapshot restore, because the Redis snapshot does not carry the proof (§14.1b "the Redis snapshot format is NOT changed").

Trust decisions, 24 h (MEASURED, Prometheus; rows are reasons, columns outcomes of the rescan):

| reason | same | snipers_changed | bundlers_added | both | no_answer | skipped (trusted) |
|---|---:|---:|---:|---:|---:|---:|
| proven | 32 | 0 | 0 | 0 | 0 | **9,210** |
| rule_changed (epoch < 5) | 7,527 | **22,529** | 8 | 37 | 415 | |
| unproven (`complete_through_slot=0`) | 16,521 | 5,097 | 37 | 22 | 1,759 | |
| era_open | 6,162 | 1 | 13 | 1 | 26 | |
| old_window | 588 | 21 | 4 | 95 | 1,803 | |
| old_rule | 3 | 6 | 0 | 19 | 220 | |

About 9.2 k restores were skipped and about 62 k were rescanned. `rule_changed` + `snipers_changed` (22.5 k) is epoch 4 (the creator now joins the sniper set only when it bought in the window), done one token at a time at ~93 MB each. Bundlers were added in only ~140 of ~62 k rescans.

---

## 1. Issues 1 and 2: what made them cheap, and the reusable pattern

### Issue 1 (counters, 25.4 -> ~0.8 TB/day; `01-counters-exact-and-cheap.md`)
- **State in a rollup that ClickHouse keeps itself:** `pulse.mint_daily`, one cell per (token, day). It is filled by the MV `mint_daily_mv` inside every `pulse.trades` insert, as summed columns (§3.2). A lifetime answer is `sum(...) WHERE mint = X`. No raw history is ever re-read.
- **Correctness at write time, not by re-checking afterwards:** a confirmation gate (`ST_SLOT_STATUS`, `CH_CONFIRMED_GATE`) commits only rows of CONFIRMED slots, so phantoms and wrong fork copies never land (§5.3a, §11 part A).
- **Exactness proven by one daily pass per day partition, not per token:** `counters_reconcile` runs `GROUP BY mint` over one day with the canonical rule `LIMIT 1 BY mint, signature, event_index`, in 20,000-slot chunks. It compares every cell with the rollup, including a fingerprint column `fp = sum(cityHash64(signature, event_index))` (migration 0141). A mismatching cell is rewritten from the same pass (§5.3b, §11 part B). Cost ~4 GB/day against 22.8 TB.
- **Positive control:** a planted wrong cell was found and repaired (B3, §11). That proves the check can see an error.
- **History once, with a persisted cursor:** `CH_COUNTERS_RECONCILE_SWEEP_FROM` visits every old day once, oldest first, paced, with state persisted (st#3319). State `done` on 10-16.
- **Restarts:** the card is the durable base plus committed deltas plus an in-memory overlay keyed `(signature, event_index)`. Insert sequence numbers form a consistent cut (part C). There is one bulk base read at boot (16 buckets) and one point read per new card appearance. The MV coverage start is persisted and seeded (st#3245).
- **Lessons from defects:** budget the repair before verifying it; use a per-cell fence, not the global insert fence (st#3287); add day-batched repair; and remove the old check only after the new one ran clean (`CH_SHADOW_VERIFY_POST_WRITE=0` last).
- **Cadence:** daily per partition, plus re-reconcile of late-touched days after a 2 h seal.

### Issue 2 (global fees; `02-global-fees-paid.md`)
- **Compute once at ingestion, store the derived integer on the row:** `pulse.trades.fee_counted_lamports` plus `fee_rule_version` (migration 0142). The formula stays in Rust, not in SQL (§5, §6.1).
- **Sum it in the same rollup with a separate MV** (`mint_daily_gfee_mv`, fee-only rows into `mint_daily`). Trap avoided: a fee-only row must carry the real `min_slot`/`max_slot`.
- **Gaps are counted, not hidden:** `gfee_unstamped_rows` per cell. Coverage (`unknown / complete / tracked_since / with_gaps`) is computed from durable data, so it survives restarts (§6.2).
- **One copy rule everywhere** (max over copies of a key), and a rewrite that lists every column (§6.2a).
- **Backfill once** for the sealed days from S (2026-09-18), as fee-only inserts verified by issue 1's daily pass.
- **The card can go down;** the bot reads a confirmed-only amount; unknown is never 0 on the wire.

### Reusable pattern (P1-P8)
- **P1** Make the answer **state that is written once when its inputs are final**, then point-read it. Never re-derive from raw on a read path.
- **P2** Derive on the ingest path (Rust, versioned rule), store the derived value beside its inputs, and keep the rule version on the row.
- **P3** Verify **in bulk per day partition**, comparing a cheap fingerprint, never per token. Repair from the same pass.
- **P4** **Process history once**, with a durable cursor or marker, paced, before switching the old path off.
- **P5** **Coverage and "unknown" are durable data** (counted holes, a recorded start point), never process-local flags.
- **P6** **Restarts use the durable base plus deltas.** No restore may re-verify.
- **P7** **Notice changes where rows are written** (writer commit hooks), never by re-reading.
- **P8** **Positive control and shadow before turning a path off.** Budget every repair loop.

---

## 2. What each cohort is today (code at `f8244e391`)

| Set | Definition | Inputs | Fixed when |
|---|---|---|---|
| **Snipers** | every wallet that bought in `[create, create + W]`, W = `COHORT_SNIPER_SLOTS`, default 2 (`holder_ledger.rs:319`). The creator counts only if it bought in the window (epoch 4, `holder_ledger.rs:2443-2470` `note_launch_window`). Refused dust/exotic-quote buys count (`COHORT_SNIPER_COUNT_QUARANTINED`, scan arm on `pulse.trades_unpriced`, 30-day retention) | trades in `[create, create+2]`, create anchor | **fixed at create + 2 slots** (unless rows are repaired into it, or the rule changes) |
| **Bundlers, block rule** | every buyer of a block holding at least 4 counted transactions of the token (buys and sells, refused fills of fed venues included), `note_counted_tx` (`holder_ledger.rs:2558`). `ohlc_side_pool = 0`, never `pumpswap_*` (epoch 2). The live rule has **no end slot**: it runs while the book is loaded. The scan caps it at `[create, min(graduation, create + 27,000)]` (`BUNDLE_SCAN_MAX_SPAN_SLOTS`, `cohort_backfill.rs:172`) | every counted block of the token's fed curve life | DBC: at migration. pump.fun: at curve end in practice (PumpSwap excluded). 0.34 % of mints have blocks after the 27,000 cap (X2 U7) |
| **Bundlers, DBC airdrop follower** | plain SPL transfers up to 3 hops (`AIRDROP_MAX_HOPS`, `holder_ledger.rs:770`) from seeds (bundlers, the creator, early buyers within 2 slots that fan out to at least 3 wallets, `:775-776`). Create-block buyers are distributors at fan-out 1. Epoch 5: a create-block buyer is a bundler only once it transfers (`cohort_backfill.rs:871-897`) | `pulse.transfers` of the mint, **unbounded in time** | **never fixed** (a transfer at any time can add a member). Epoch 5 refutation also needs "ever transferred" with no upper bound (`ch_ever_transferred_sql`, `cohort_backfill.rs:938`) plus the coverage guard |
| **Insiders** | funding graph: rule A funded by (or sharing a funder with) the creator, rule B a non-CEX, low-degree funder fanning out to at least 2 early buyers (`insider_graph.rs` module doc). Anchored on creator + snipers. Add-only | sniper set plus Alchemy/Helius funder walks (not ClickHouse) | grows as walks complete; out of scope (issue 14) |
| **Held %** (sniper / bundler / insider held) | share of supply members hold now, from in-memory balances | live balances | **always changing**, but RAM only, no ClickHouse |
| **Dev ratio** | launched / migrated per birth creator (`dev_ratio_state.rs` doc). Seeded once per boot from `pulse.creates`, then moved only by committed creates and graduations (`CommitTap`), idempotent per mint. Always on (manifest comment `st-indexerd.yaml:684-687`) | `pulse.creates`, graduations | moves only on commits; already state (P1 done) |

`pulse.cohorts` = `ReplacingMergeTree(updated_at) ORDER BY mint`, G 8192, plus `complete_through_slot`, `rule_epoch` (0171) and `insiders_checked` (0182).

---

## 3. Triggers and the trust decision

**Entry gate:** `needs_cohort_load = !born && (!cohorts_settled || bundles_stale)` (`holder_ledger.rs:6384-6389`). A born book never loads.

**What sets `bundles_stale` (the rescan debt):**
- **Snapshot restore at boot:** every restored non-born book (`holder_ledger.rs:7661`, `restore_book` `:7565`). Restored books never become `born` (`:7570`; `born = true` only at a live create, `:4647`).
- **Repair into the era:** `note_era_touched` (`holder_ledger.rs:7103-7131`), fed by `cohort_trust::note_repair_commits` from the writer's old-partition commit arm (`persistence/clickhouse.rs:5275`) and from WAL replay at boot (`ch_wal.rs:2704`, lane `GapHeal`).
- **Lost live slots:** a slot pruned from `open_slots` or refused (`drop_era_proof`, `holder_ledger.rs:2631-2650`).
- **A stale armed scan answer** (`:5403`) and a trust grant raced by a membership change (`note_restored_trusted`, `:7024`).

**Who calls the reconstruction (`reconstruct_cohort_visit`, `cohort_backfill.rs:6504`):**
- **Adoption worker pool**, on a token's first trade when no card or book is in memory: new-to-process tokens, evictions, restarts (`:7564`).
- **30 s sweep** over boards and open pages, 600 s recheck (`RECHECK`, `:142`; `:7922`).
- **Book reload retry**, a book with no answer offered again at 5 min, doubling up to 1 h (TRE-7505/7670, `holder_ledger.rs` ~6390-6420).
- **Forced resettle** (`COHORT_RESETTLE=1` tickets, `:5650`).
- **Bulk job** `cohort_rederive` (off).

**Per visit:**
1. Read back the row (`persisted_cohort_outcome`): **always**, unless a resettle is forced. This is the 87 k calls.
2. `cohort_trust::decide` (`cohort_trust.rs:278-307`) trusts a row only if all hold: `anchored = 2`; `sniper_window = running`; `complete_through_slot != 0`; `epoch_of(rule_epoch) == 5` and the rule knobs are at default; `complete_through_slot >= create_slot + 27,000`; not touched in this process. DBC rows and rows made under another card venue are forced to "unproven" (`cohort_backfill.rs` ~6650).
3. Not trusted: the rescan memo may skip the scan (non-DBC only, this process only, no proof granted).
4. Otherwise `cohort_from_ch_with` (`:3209-3260`) runs: create anchor, launch buys, graduation, bundle-block scan. For DBC it also runs the era trade-days read, the transfer follower, then `ch_confirm_refuted` (coverage guard, ever-transferred read, traded-after read).

**Why a proven row still costs a read-back (1.13 TB/day):**
- The proof lives only in the stored row. Every reload must read the row to learn it, even when the Redis snapshot already restored the same sets.
- The read is `WHERE mint = ? ORDER BY updated_at DESC LIMIT 1` over a G-8192 table with three `Array(String)` columns. It reads about 20 k rows (one granule in each active part), about 13 MB each.

**Why the coverage guard reads 273 M rows:**
- It scans `slot, source, block_time` for **45 days** of `pulse.transfers` (`TRANSFERS_COVERAGE_LOOKBACK_DAYS`, `:1060`). At 4.7-6.6 M rows a day that is about 270 M rows.
- It does `DISTINCT intDiv(slot, 25)` and `lagInFrame` to list holes, plus a 1-day max for freshness (`:1092-1110`).
- The cache is global with a 60 s TTL (`:1162-1185`). It is read when a DBC token has refutation candidates, so about 263 times a day, about 4.4 GB each.

---

## 4. Does the stream already see every launch trade?

**Yes, for tokens born while the process runs.**
- A live create sets `born` and `cohorts_settled`: "Live-from-birth membership is exact — no reconstruction ever needed" (`holder_ledger.rs:4647-4650`).
- From then on, snipers, the block-count rule and the airdrop follower all run in RAM with **zero ClickHouse reads**.
- The row is written by the drain when membership grows (`drain_cohort_writes`) and by the eviction rescue (`rescue_dropped_book`, `:9151`), with a proof only if `era_complete && !bundles_stale && !touched`.

**What breaks it today:**

| Break | Code | Effect |
|---|---|---|
| Proof stamped only when the row is written, as `head - 300`; no write when the era closes (INFERRED from grep) | `cohort_trust.rs:183`, `:299` | a born token whose cohort stopped growing early keeps `era_open` for ever: 6.2 k rescans/day, 6,162 of them `same` |
| Restart: the snapshot restore is not `born`, owes a scan, has no proof | `holder_ledger.rs:7570`, `:7661` | every restored book reads back, and rescans unless proven |
| Restart inside the window: the stream missed slots while down | WAL replay -> `note_repair_commits` (`ch_wal.rs:2704`) | era touched, proof dropped, rescan |
| Eviction of the book: reload is not born | `needs_cohort_load` | read-back, then trust or rescan |
| Repair lanes (gap heal, catch-up, walks, boot band, replay) commit rows into the era | `persistence/clickhouse.rs:5275` | touched -> stale + durable rewrite to proof 0; correct, needed |
| `open_slots` pruned or refused, buys before the create (`pre_anchor_txs`) | `holder_ledger.rs:2631`, §14.4 H | no proof for that token |
| DBC: transfer repairs carry no lane tag, so a transfer hole cannot be noticed | §14.4 I; `cohort_backfill.rs` ~6650 | DBC rows are never proven: 4,510 rescans/day + transfer arms + coverage guard |
| Rule change (epoch bump, rule knobs not default) | `cohort_trust.rs:296`, `:200-215` | every proof is invalid at once; only the bulk job can re-prove |
| Pool-native "creates", unanchored tokens | `cohort_unanchored.rs` | held verdict; no scan (phase 3 works) |

So the cheap path (computed at launch, persisted once) exists. It is undone by **(a)** proofs that are never finalised, **(b)** proofs that do not survive the snapshot, **(c)** DBC exclusion and **(d)** rule epochs that throw every proof away.

---

## 5. Rule epochs and what a re-derivation needs

**History** (`cohort_trust.rs:91-136`):
- epoch 2: PumpSwap never counted (X2-D2)
- epoch 3: proof bound to the card venue
- **epoch 4** (10-21): the creator is a sniper only if it bought in the window
- **epoch 5** (10-21, local-mt-15b): a DBC create-block buyer is a bundler only once it transfers; the fix is subtraction

A tripwire test hashes the rule source (`cohort_trust.rs:1790`), so any rule edit forces an epoch decision.

**How a bump forces re-derivation:**
- `decide` returns `RuleChanged` for every row with an older epoch.
- A rescan cannot grant a new proof to an older-epoch row (`restored_current` requires the running epoch), so the row is rescanned on every load in every process.
- Only `cohort_rederive` (marker `REDERIVED_BIT = 0x8000`, `cohort_trust.rs:141`) re-proves rows. It reads each creation day's slot range once for every token born that day, plus D + 1 (`cohort_rederive.rs` module doc). ESTIMATE ~0.4-0.7 TiB once. It is off.

**What a full re-derivation needs** (`cohort_rederive.rs` doc):
- `pulse.creates` (anchor, creator, venue) and the graduation slot.
- `pulse.trades` over the fed curve life: buys in `[create, create+W]` for snipers; `GROUP BY slot` of counted txs for bundlers; `ohlc_side_pool = 0`; no `pumpswap_*`.
- `pulse.trades_unpriced` dust/exotic rows (30-day retention; older tokens go without them, Anand 10-10).
- For DBC: `pulse.transfers` over the span, plus the epoch-5 refutation reads.
- Finalized `getBlocks` per day to drop skipped slots.
- Insiders, creator and venue are kept from the stored row.

**What epochs 4 and 5 actually needed (INFERRED from the rule text):**
- **Epoch 4** changes only the sniper set, and only by one wallet: did the creator buy in `[create, create+2]`? One batched read per creation day of creator buys in the window (or the window buys the row already implies) answers it for every token. The bundler set is unaffected.
- **Epoch 5** affects **only DBC-family rows** and only removes create-block buyers that never transferred.

The single global epoch invalidated about 30 k proofs a day for all venues and all sets, for changes that were one-wallet or DBC-only.

---

## 6. Path to under 0.5 TB/day (PROPOSED, built from P1-P8)

| # | Change | Pattern | Cuts (ESTIMATE from the 24 h table) |
|---|---|---|---|
| A | **Finalise the proof when the era closes.** For a born, untouched, non-stale book, write the row once when `head >= create + 27,300` (`era_closed_at`, `cohort_trust.rs:597`). That is one insert per token (~55-60 k/day) | P1, P7 | `era_open` rescans ~6.2 k/day |
| B | **Split the epoch per rule part** (sniper / bundler block rule / DBC follower), and trust each set under its own epoch. A future rule change then invalidates only the sets it touches | P2 | stops the next global invalidation |
| C | **One batched migration per epoch, not per-token rescans.** Run `cohort_rederive` (or a narrow delta job: epoch 4 = creator-in-window per creation day; epoch 5 = DBC subtraction) once, day by day, with the marker on the rows; fix the transfers-era timeout (TRE-8017). Until every row is proven, the rescan of an unprovable row is pure cost (bundlers added in ~0.2 %) | P4 | `rule_changed` + `unproven` + `old_*` ≈ 52 k rescans/day ≈ 4.8 TB/day, for ~0.4-0.7 TiB once |
| D | **Carry the proof in the Redis snapshot** (and in the book), so a restart restore needs no read-back; read back only on a real cold load | P6 | a large share of 87 k read-backs (the restart and reload share is not measured) |
| E | **Make `pulse.cohorts` G 256 + ZSTD** (target DDL already in `tables/cohorts.md` §3; about 15 parts × 256 = 3.8 k rows vs 20 k+). Optionally read the stamps first and the arrays only when needed | layout (rule 11) | read-back 1.13 -> ~0.15-0.2 TB |
| F | **Coverage as state:** keep `(from_slot, holes)` in RAM (and persisted), extend it each refresh by scanning only the buckets since the last checked slot, or take holes from the writer's own outage record. Full 45-day read only at boot | P5, P7 | 1.15 TB -> ~0 |
| G | **DBC proof:** tag transfer repair commits with a lane and route them into `note_repair_commits`, so DBC rows can carry a proof like the rest | P7 | 4,510 DBC scans (0.34 TB) + transfer arms |

Order: F and E first (independent, no rule risk). Then A, D, then C for epoch 5, then B and G.

After A-G (ESTIMATE): bundle scans fall to cold first loads of unproven tokens plus real repairs (hundreds to low thousands a day, ≤0.2 TB); read-back ≤0.2 TB; coverage ~0. **Total ≈ 0.3-0.45 TB/day.**

**Check before trusting the estimate:**
- Measure what triggers the read-backs: snapshot restore vs adoption/eviction vs sweep. No counter splits this today; `cohort_obs::note_settle_readback` counts outcomes, not triggers.
- After A, count proofs written at era close against `era_open` decisions.

**Coordination lesson (memory 10-25):** an epoch bump during a bulk backfill throws the backfill away. Rule owners (Sahil) must agree before the next epoch move.
