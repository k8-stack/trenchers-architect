# Issue 5 redesign: launch cohort reads under 0.5 TB/day

Date 2026-10-25, revised 2026-10-26 (no new table; see §4). Status: APPROVED by Anand 2026-10-26, building in order §6.
Evidence: `05-measure-2026-10-25.md` (prod query_log, parts, samples) and
`05-code-research-2026-10-25.md` (code paths, issue 1/2 pattern).

## 1. Today (MEASURED, last 24 h)

| Read | Calls | Read/day | Rows per call | What it needs |
|---|---:|---:|---:|---|
| Bundle scan | 56,857 | 4.81 TiB | 1.33M | ~215 rows (15 KB) |
| Sniper scan | 56,856 | 3.05 TiB | 1.10M | ~4 rows |
| pulse.cohorts read-back | 87,235 | 1.03 TiB | 23.6k | 1 row |
| Transfers coverage guard | 258 | 1.02 TiB | 273M | one yes/no per slot range |
| **Total** | | **9.9 TiB** | | |

The best day was 4.2 TiB. The rise since then is mostly epoch 4/5: about 30k rule_changed rescans a day.

## 2. Why it is so big (root causes, in size order)

1. **trades_unpriced granule floor, about 6.3 TiB/day (ESTIMATE).**
   - The table is ORDER BY (reason, mint, slot) with day partitions, and the query has no reason filter.
   - So every call opens all 31 partitions and reads at least one granule per reason per part.
   - That costs about 1.04M rows per call whatever the mint: the whole 37M-row table re-read about 3,200 times a day.
   - 81% of bundle rows and 99% of sniper rows come from it.
   - 35.7% of the mints scanned are past its 30-day TTL, so that half of the read returns nothing and still pays full cost.
2. **pulse.trades is ordered by slot, not by mint.**
   - The mint bloom index can only skip 4-granule groups, and an active mint touches almost every block in its 27,000-slot window.
   - About 0.9 TiB/day.
3. **The work is a crawl over old tokens, not live work.**
   - Only 6.5% of scanned mints were born in the last 24 h; 94-95% of bytes go to older mints.
   - Rescan triggers:
     - every restart (the proof is not in the Redis snapshot);
     - the proof is never stamped when the launch window closes (grep-based, to confirm);
     - one global rule epoch: epoch 4 changed only the creator-in-window rule, epoch 5 only DBC tokens, yet every row was invalidated;
     - rule_changed rows can never be re-proven by a rescan, so they rescan on every reload.
4. **pulse.cohorts read-back.**
   - It reads 8192-row granules with array columns (the bundlers array alone is 5.8 GiB), so one row costs 12.9 MB.
   - 15 of its 17 parts are tiny.
5. **The coverage guard** runs a 45-day DISTINCT over pulse.transfers (mostly cold blob storage) about every 5.6 min. Its answer only changes when the transfers writer has an outage.

## 3. Pattern that made issues 1 and 2 cheap (to reuse)

- Keep the answer as state, written once when its inputs are final.
- Compute on the ingest path.
- Check in bulk per day, never per token.
- Do history once, with a durable cursor.
- Store coverage and "unknown" explicitly.
- On restart, read the stored base plus changes.
- Notice changes at the writer instead of by re-reading.

Rule 11 (no birth-floor bounds) applies, so the "creation-day bound on trades_unpriced" interim step is REJECTED. The fix is layout plus state.

## 4. Redesign (revised 2026-10-26: NO new table)

The 10-25 draft proposed a new table `pulse.launch_fills`. Withdrawn on 10-26
after checking prod end to end: the data already exists in the right shape,
and requirement C4 (no new table unless justified) plus §6.7 of the main doc
say the same. What replaced it is measured below.

### 4.1 What prod already has (MEASURED 2026-10-26, read-only)

- `pulse.trades_marks` (migration 0176, TRE-7215/TRE-7225, live since 10-13):
  a slim mint-sorted copy of `pulse.trades`, ORDER BY
  (mint, block_time, slot, signature, event_index), daily partitions, TTL 30 d,
  filled by a materialized view on every trades insert; 264M rows, 20 GiB.
  Repairs mutate it last (ordering invariant in the repair binaries) and a
  schema-drift test guards its column list. `trades_marks_coverage` records
  backfilled days; readers fall back to `pulse.trades` outside it
  (`terminal/marks.rs` `slim_window_covered`).
- No projections exist on trades, trades_unpriced, trades_marks or cohorts
  (`system.tables`, prod). Migration 0036's (mint, slot) projection was never
  materialized.
- Target DDLs already written in `tables/`: `trades_unpriced.md` moves the key
  to (mint, slot, signature, event_index, reason) G 1024; `cohorts.md` G 256.

### 4.2 The launch-window read on each table (EXPLAIN ESTIMATE, prod, exact cohort predicate)

Typical pump.fun launch (J1gH…pump, 259 fills in create_slot..+27000):

| Table | Parts | Rows read | Granules |
|---|---:|---:|---:|
| trades_marks (mint-sorted) | 3 | 15,756 | 3 |
| trades (slot-sorted + mint bloom) | 1 | 80,314 | 11 |
| trades_unpriced (reason-sorted) | 106 | 857,988 | 174 |

Busiest mint of the week (CSoc…pump, 238,133 fills in window, worst case):

| Table | Parts | Rows read |
|---|---:|---:|
| trades_marks, mint + slot bound | 91 | 1,501,802 |
| trades_marks, mint + create block_time + slot | 4 | 405,578 |
| trades (slot-sorted) | 3 | 1,861,153 |
| trades_unpriced | 109 | 1,116,405 |

Reading of the numbers:
- The unpriced arm costs ~1M rows / ~106 parts for EVERY mint, whatever its
  size. That is the whole 6.3 TiB/day floor. Cause: reason-first key + daily
  parts + no date bound. Fix = the planned mint-first rebuild, not a new table.
- `trades_marks` is already 5x cheaper than `trades` on a normal token and
  within one granule of the true answer. For a busy mint, the create row's
  block_time as a lower bound (it IS the window, the scan already keys on
  create_slot; not a birth-floor guess) cuts the read 4x more.
- The remaining gap (15.7k rows read for 259 wanted) is G 8192. Rebuilding
  marks at G 1024 later closes it; not needed for the target.

### L1. Scans read trades_marks + rebuilt trades_unpriced (7.9 TiB/day to ~10-30 GB)

- Add `ix_name` and `venue` to `pulse.trades_marks` and its MV (same types as
  `pulse.trades`; the drift test enforces it). One additive ALTER, boot-applied.
- Bundle and sniper scans (`cohort_backfill.rs` ~1017-1026, `cohort_rederive.rs`
  ~510-564) read the priced arm from `trades_marks` when the window is inside
  `min(covered_from)` and the 30-day TTL, else fall back to `pulse.trades`
  (same rule as the marks reader). Bound by create block_time and slot.
- Unpriced arm: rebuild `pulse.trades_unpriced` to its target DDL (mint-first,
  G 1024, same 30-day TTL). One INSERT SELECT + swap, ~30 days of data.
  Until the swap lands, the unpriced arm keeps today's cost; nothing else in
  this plan waits for it.
- Flag `COHORT_SCAN_MARKS` (default off) selects the source; both arms keep
  the same SELECT list so results are identical. Proof: scan hash counter +
  bytes/call from query_log, before and after.

### L2. Write the proof at window close and keep it across restarts

- When a token passes create+27000 (or graduates), its row is rewritten once with complete_through_slot and the rule stamps.
- The proof also goes into the Redis registry snapshot, so a restart trusts it without a read-back.
- **ESTIMATE:** rescans fall to new or repaired tokens only (a few thousand a day). Read-backs fall to cold loads not in the snapshot.

### L3. pulse.cohorts layout

- Granularity 256 + ZSTD, with arrays stored after the key columns. The target DDL already exists in `tables/`.
- One rebuild (INSERT SELECT into the new table, then swap), about 9 GiB once.
- **ESTIMATE:** one row costs about 0.2-0.4 MB, so 1.03 TiB becomes about 20-40 GB/day at today's call count, and less after L2.

### L4. Coverage guard as state (1.02 TiB/day to about 0)

- The transfers writer already knows its own outages.
- Keep the answer in memory and extend it step by step: read only the slots since the last answer, never 45 days.
- Same shape as issue 4's coverage lookups.

### L5. One rule version per rule part (stops the next epoch bump from undoing everything)

- Separate stamps for the sniper rule, the bundler rule and the DBC rule; a change only invalidates rows it can affect.
  - Epoch 4: creator-in-window touches only rows whose creator bought.
  - Epoch 5: DBC rows only.
- **Needs Sahil's agreement**, because he owns the rule changes (TRE-8017).

### L6. Epoch-5 re-derivation from trades_marks (was: from launch_fills)

- One bulk run over the last 30 days of `trades_marks` (mint-sorted, ~20 GiB
  total); older tokens keep their row (decision D4 of 10-10, unpriced fills
  older than 30 days are gone anyway). No per-token rescans, no 107M-row
  transfers-era read. Replaces the TRE-8017 rerun design.

### L7. DBC airdrop bundlers (open)

- These follow transfers with no time bound (about 0.34 TiB/day today).
- Plan: the transfers writer feeds the DBC airdrop state as transfers arrive (keep state), plus the issue-9 transfers rebuild (bloom on mint, month partitions).
- A lane tag on transfer repairs lets DBC rows be proven.
- Designed after L1-L4 land.

## 5. Expected result (ESTIMATE)

| Read | Today | After |
|---|---:|---:|
| Bundle + sniper scans, priced arm | ~0.9 TiB | ~10-20 GB (G 8192), less at G 1024 |
| Bundle + sniper scans, unpriced arm | ~6.3 TiB | ~5-10 GB after the trades_unpriced swap |
| Read-back | 1.03 TiB | 10-40 GB |
| Coverage guard | 1.02 TiB | under 1 GB |
| DBC variant | 0.34 TiB | under 50 GB after L7 |
| **Total** | **9.9 TiB** | **about 0.03-0.12 TB/day** |

New write cost: two more columns on the marks MV (ix_name ~short enum string,
venue ~short string; ESTIMATE under 5% of the copy's 2.2 GiB/day).
One-time costs: trades_unpriced rebuild ~30 days of data; cohorts rebuild
~9 GiB; epoch-5 rerun ~20 GiB read. No new table, no history sweep.

## 6. Build order and ledger (Linear TRE-8136; each step its own PR)

Rule from Anand 2026-10-26: every behaviour change is flag-gated, the code
default is off, and the flag is set `on` in BOTH the staging and the prod
manifest inside the PR itself (rollback = one manifest line). Step 1 is an
additive migration and carries no flag.

| Step | PR | Flag (on in manifests) | Head | State 2026-10-27 |
|---|---|---|---|---|
| 1. Marks columns: migration 0187 adds ix_name, venue + MV `MODIFY QUERY` + drift test | st#3999 MERGED to dev 2026-10-26 14:39Z (d2da7fdeb) | none | 6b038387b (rebased on dev f017403a3; fmt commit dropped, inherited clippy fix in usd_ring test) | CI queued; Greptile 5/5 on first head; fmt fix for two files inherited from dev |
| 2. Scans read trades_marks (both block_time bounds + slot), fallback to trades on error/outside coverage; read-back trigger counter | st#4003 (dev) | `COHORT_SCAN_MARKS` | f79503975 (dev 7aae5ea5a merged; r2: marks test 18 = Scan x Reason, side_pool ALLOWLIST source_where, hash 0x69f7e7c13b34ca9f; r3: doc + PR body cover the token_card anchored read) | Greptile 5/5 exact-head; 2 threads fixed+replied, Anand resolves; CI running; code-owner approval pending; MERGE FIRST |
| 3. L4 coverage guard as incremental state | st#4009 (dev) | `COHORT_COVERAGE_STATE` | b2024d2d5 (dev merged; holes_of_buckets cfg(test)) | scratch CI 40457091153 queued; 4 open Greptile threads to triage; approval pending |
| 4. trades_unpriced mint-first relayout (target DDL + `virtual_quote_reserve_signed_raw` from 0162; 27 columns) | st#4012 (dev) | `CH_TRADES_UNPRICED_RELAYOUT` | 69747bad0 (dev merged; manifests keep dev relayout flags) | CI green; scratch 40457315805; 1 open thread; Greptile gate red; approval pending; prod deploy SEPARATE from #4014 |
| 4b. Q-B1: launch-window block_time bound on the unpriced arm of both scans (DBC shares the builders) | st#4013 (stacked on #4003) | under `COHORT_SCAN_MARKS` | 93ce36951 (merged #4003 a0f6a7606; from_where gone; hash 0x401fbd9595a99999, 51 regions) | scratch CI 40457442716 queued; 1 open thread; retarget to dev after #4003 merges |
| 5. L3 cohorts G 256 relayout | st#4014 (dev) | `CH_COHORTS_RELAYOUT` | 8d2adc710 (dev merged; manifests keep dev relayout flags) | scratch CI 40457333180 queued; 4 open threads; Greptile gate red; approval pending; prod deploy SEPARATE from #4012 |
| 6. L2 proof at window close + registry snapshot (close = head-300 >= create+27000, non-DBC, live proof; snapshot carries {through, epoch, venue}; restore runs `cohort_trust::decide`, hit skips the read-back) | st#4015 (dev) | `COHORT_PROOF_CLOSE` | 3d6c6fd78 (dev merged; trusted proof keeps its stamp) |  CI green; scratch 40457205697 queued; 4 open threads; Greptile gate red; approval pending. Repair-after-snapshot closed: the proof carries the newest `updated_at` the exporter issued; each drain sweep verifies restored proofs against `max(updated_at)` per mint (2 columns, 2,000 mints per query); a newer or missing row = `snapshot_miss{reason=repair_after_snapshot}` and today's read-back. Residual: a crash before the repair's rewrite lands loses the signal (same as the off path) |
| 7. L5 per-part epochs | proposal `05-per-part-epochs-proposal.md` (S sniper / B bundler / D DBC packed 4 bits each into the existing `rule_epoch` UInt16, no ALTER) | | | WAITING on Sahil: part boundaries + who bumps; bulk stamp promotion from trades_marks for an S bump |
| 8. L6 epoch-5 re-derivation from trades_marks | not started | | | after 7 |
| 9. L7 DBC airdrop bundlers | not started | | | designed after 1-6 land |

Nothing above has compiled yet (GitHub queue; the laptop cannot build the
workspace). Each PR needs green CI on its final head, Greptile 5/5, a
code-owner approval, then staging with the flag on and the proof below.

Decisions made while building (helpers' choices, accepted):
- Step 2: the copy is usable only from the `trades_marks_mv` modification
  time in `system.tables` (cached 60 s); one extra `pulse.creates` read per
  scan for the create block_time. Measured prod: 73,310 rows with both
  bounds vs 577,208 lower-only vs 1,216,771 on trades.
- Step 3: no persistence (issue 4 kept its coverage in RAM too). One full
  45-day read per process start plus one per day for the sliding window;
  every other 60 s refresh reads the newest-row time minus 600 s. Late rows
  below the window are seen only by the daily full read (refutes less,
  never more). `fresh` is folded into the incremental read.
- Steps 4 and 5 reuse the boot-time relayout protocol
  (`mint_price_summary_relayout.rs`): wait for no writers/mutations, build
  beside, copy per partition, prove counts + checksum, EXCHANGE, then a
  once-only late-parts copy by block number (not ingest_time). Old tables
  kept as `pulse.trades_unpriced_prev_reason_g8192` / the cohorts `_prev`;
  drop by hand after 7 days; a new switch is refused while they exist.
  **One first switch per boot: steps 4 and 5 must reach prod in separate
  deploys.** Time caps 420 s per boot pass.
- Step 4b: when the marks read fails and the scan falls back to
  `pulse.trades`, the unpriced arm is unbounded again (same as flag off).

Proof per step (staging, then prod): query_log bytes/call of hashes
267998656869026731, 9751746825117046976 (scans), 16474876222149999325
(read-back), 3168336454815457221 (coverage) before/after; counters
`st_indexer_cohort_scan_source_total`, `st_indexer_cohort_readback_total`,
`st_indexer_cohort_coverage_read_total`, the relayout result metrics.
`tables/trades_unpriced.md` and `tables/cohorts.md` §4-§7 get the
measured-after numbers once the switches run on prod.

After step 2 alone, ESTIMATE ~7 TiB/day (unpriced floor remains). After step 4,
under 2.5 TiB/day. After step 6, the rest.

## 7. Open checks before building

- Confirm there is no era-close rewrite (count era_open rows among born tokens).
- Split the 87k read-backs by trigger (restart, eviction/adoption, sweep). No counter yet; step 2 adds one.
- Prod disk headroom for the trades_unpriced and cohorts rebuilds (CH disk-full risk about 11-01, st#3872).
- Done 10-26: projections absent on prod (system.tables); trades_marks TTL 30 d,
  no ix_name/venue; EXPLAIN tables above.
