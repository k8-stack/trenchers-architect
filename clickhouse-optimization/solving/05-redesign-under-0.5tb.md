# Issue 5 redesign: launch cohort reads under 0.5 TB/day

Date 2026-10-25. Status: PROPOSAL, awaiting Anand's approval. Nothing built.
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

## 4. Redesign

### L1. Launch-window table (the big one: about 7.9 TiB/day to about 0)

- New table `pulse.launch_fills`:
  - ReplacingMergeTree keyed by (mint, slot, signature, event_index), ORDER BY (mint, slot);
  - monthly partitions, granularity 1024, ZSTD;
  - hot tier only (about 0.8 GB/day raw, about 100-200 MB compressed; history about 60-130 GB raw).
- It holds every fill, priced and unpriced (with its refused reason), from create_slot to create_slot+27000, plus the create row. These are exactly the fields the bundle and sniper scans read today.
- Written on the same writer path as pulse.trades / trades_unpriced:
  - the registry already knows each mint's create_slot in memory, so a fill inside the window is also written here;
  - it goes through the durable-write log (issue 10), so restarts and WAL replay keep it complete;
  - repairs and WAL replays that land in the window also write here, which is the same event that drops the proof today.
- Coverage marker per day, the issue-1 style: a daily reconcile compares launch_fills with trades plus trades_unpriced for the day's new mints, using one per-cell fingerprint pass for the whole day, not per token.
- History filled once by a day-by-day sweep with a cursor:
  - pulse.trades is read once (about 387 GiB total, one time);
  - unpriced fills exist only for the last 30 days; older ones stay "as is" (decision D4 of 10-10).
- Bundle and sniper scans switch to launch_fills. One call reads 1-3 granules (about 10-100 KB) instead of 59-93 MB.
  - **ESTIMATE:** even with today's 57k calls/day, that is about 3-6 GB/day.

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
- Keep a small coverage table (one row per 10k-slot bucket: complete yes/no), or extend the cached answer step by step: read only the slots since the last answer, never 45 days.
- Same shape as issue 4's coverage lookups.

### L5. One rule version per rule part (stops the next epoch bump from undoing everything)

- Separate stamps for the sniper rule, the bundler rule and the DBC rule; a change only invalidates rows it can affect.
  - Epoch 4: creator-in-window touches only rows whose creator bought.
  - Epoch 5: DBC rows only.
- **Needs Sahil's agreement**, because he owns the rule changes (TRE-8017).

### L6. Epoch-5 re-derivation from launch_fills

- One bulk run reads launch_fills, about 100 GB total, once. No per-token rescans, no 107M-row transfers-era read.
- This replaces the TRE-8017 rerun design.

### L7. DBC airdrop bundlers (open)

- These follow transfers with no time bound (about 0.34 TiB/day today).
- Plan: the transfers writer feeds the DBC airdrop state as transfers arrive (keep state), plus the issue-9 transfers rebuild (bloom on mint, month partitions).
- A lane tag on transfer repairs lets DBC rows be proven.
- Designed after L1-L4 land.

## 5. Expected result (ESTIMATE)

| Read | Today | After |
|---|---:|---:|
| Bundle + sniper scans | 7.9 TiB | 3-6 GB |
| Read-back | 1.03 TiB | 10-40 GB |
| Coverage guard | 1.02 TiB | under 1 GB |
| DBC variant | 0.34 TiB | under 50 GB after L7 |
| Daily reconcile (L1) | 0 | about 5-20 GB |
| **Total** | **9.9 TiB** | **about 0.03-0.12 TB/day** |

New write cost: about 11M extra rows/day into a small hot table.
One-time costs:
- history sweep: about 387 GiB read once;
- cohorts rebuild: about 9 GiB;
- epoch-5 rerun: about 100 GB.

## 6. Build order (each step its own PR, flag-gated, staging first)

1. L1 table + writer dual-write + daily reconcile.
2. L1 history sweep.
3. Switch scans to launch_fills.
4. L4 coverage state.
5. L3 cohorts rebuild (Anand runs the prod DDL).
6. L2 proof at window close + snapshot.
7. L5 per-part epochs (with Sahil).
8. L6 re-derivation.
9. L7 DBC.

After step 3 alone, the estimate is about 1.5-2 TiB/day. After step 4, about 1 TiB/day minus the read-back savings.

## 7. Open checks before building

- Confirm there is no era-close rewrite (count era_open rows among born tokens).
- Split the 87k read-backs by trigger (restart, eviction/adoption, sweep). There is no counter yet; add one in step 1.
- Confirm the write path can tag in-window fills without a ClickHouse read (create_slot comes from the registry; if a create is unknown at write time, the fill goes to an "unanchored" side list, which the reconcile fills).
- Prod disk headroom for the new tables (CH disk-full risk about 11-01, st#3872).
