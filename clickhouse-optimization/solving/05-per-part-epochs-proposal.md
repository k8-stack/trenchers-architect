# Issue 5, L5: one epoch per cohort rule part (proposal for Sahil)

Owner of the rules: Sahil (TRE-8017). Build: TRE-8136 step 7. Status: PROPOSAL, nothing built. No new table.
Code read (read-only): `crates/st-indexer/src/cohort_trust.rs` on the st-wt-i5-proof-close worktree (st#4015 base).

## 0. Problem in four lines
- One constant, `COHORT_RULE_EPOCH = 5` (`cohort_trust.rs:136`), is stamped in `pulse.cohorts.rule_epoch` (UInt16, migration 0171). `decide` (`:278`) returns `RuleChanged` when the row's epoch differs.
- Epoch 4 (2026-10-21) changed only the creator-in-window sniper rule. Epoch 5 (2026-10-23) changed only DBC create-block buyers. Each bump still invalidated every stored row (5.19M tokens, MEASURED).
- A rule_changed row is rescanned on every card reload and the rescan cannot re-prove it. About 30k such rescans a day, about 3 TiB/day (MEASURED, `05-redesign-under-0.5tb.md` §2).
- Today's tripwire test `should_pin_the_cohort_rule_source_to_its_epoch` (`:1801`) hashes all rule code as one block, so it cannot say which part changed.

## 1. The parts and where the stamp lives
No ALTER. `rule_epoch` is UInt16; bit 15 is `REDERIVED_BIT` already. Pack the rest:

| Bits | Part | Covers |
|---|---|---|
| 0-3 | S, sniper | window, creator-in-window (epoch 4), pumpswap fill exclusion for the sniper reads |
| 4-7 | B, bundler | 4-tx block rule, dust fills, pumpswap exclusion for bundle reads |
| 8-11 | D, DBC | create-block buyer counts only after a transfer (epoch 5), transfers airdrop arm |
| 14 | layout flag | 1 = per-part layout, 0 = legacy single epoch |
| 15 | REDERIVED | unchanged |

Each part holds 0 to 15 (enough for years at today's pace). The trust decision (`decide`) gets the three part values instead of one. The snapshot proof `{through, epoch, venue}` keeps the same field, now the packed u16.
Out of scope: insiders (own column `insiders_checked`), sniper window (own column `sniper_window`, already `OldWindow`), card venue binding (a proof property, not a rule).

## 2. What a bump invalidates
`decide` returns `RuleChanged` only if a stale part applies to the row:

| Part bumped | Rows invalidated | Predicate |
|---|---|---|
| D | DBC family only | row `venue` in DBC family (the row already has `venue`; `proof_venue = DBC` in memory). DBC rows are never trusted today (ctp read as 0, `cohort_backfill.rs:6625`), so D costs almost nothing in trust terms |
| S, creator-in-window type | rows whose creator bought in the window | one bulk query on `trades_marks` (mint-sorted, the step 8 source) lists mints where creator has a buy in the first W slots. Those rows are re-derived. All other rows get the new S value written in place (stamp promotion, no rescan) |
| S, window length change | all rows | already handled by `sniper_window` (`OldWindow`); no change |
| B, block rule change | all rows | cannot be narrowed: any row may hold a block the new rule counts differently. Same cost as today. Say so honestly |

Stamp promotion is a bulk job, not a per-card rescan. It is the same one-pass job shape as `cohort_rederive`, reading `trades_marks`.

## 3. How a rule change is declared in code
- Three constants: `SNIPER_RULE_EPOCH`, `BUNDLER_RULE_EPOCH`, `DBC_RULE_EPOCH`. `COHORT_RULE_EPOCH` becomes a function that packs them (kept so old call sites compile).
- Split the tripwire's `parts` list into three groups, one pinned hash each. Shared functions (for example `ch_buys_sql`) sit in every group they feed, so a change there bumps both: conservative, never missed.
- The test failure message names the constant to bump. A comment-only edit re-records the hash, no bump (same rule as today).
- Feasible: the test already exists and already slices functions by name. Work is regrouping and adding two more expected hashes.
- Each bump carries a one-line "affects:" note in the constant's doc, and the PR states the predicate from §2. Sahil reads that line.

## 4. Migration of today's epoch
- Legacy rows (flag bit clear, low bits = e): read as S = B = D = e. Nothing is rewritten.
- Deploy sets all three parts to 5. A legacy epoch-5 row is therefore current for all parts with no invalidation (the same trust as today).
- Rows older than 5 stay `RuleChanged` as today until step 8 or a reload stamps them in the per-part layout.
- New writes always use the flag bit. REDERIVED rows keep bit 15.
- Rollout caveat: an old pod reads a flagged value (>= 0x4000) as epoch not equal to 5, so it returns `RuleChanged` and rescans. Fails closed, costs reads only during the mixed-version window. Deploy all indexer pods together.

## 5. Interaction with st#4015 and step 8
- st#4015 (`COHORT_PROOF_CLOSE`): `snapshot_trusts` wraps `decide`, so it gets per-part behaviour for free. `SnapshotProof.epoch` stays u16, no snapshot format change. A snapshot written with a legacy value maps to all parts as in §4. Land 4015 first; step 7 touches `decide` and its call sites only.
- Step 8 (epoch-5 rerun from `trades_marks`): do step 7 first, then the rerun stamps rows in the per-part layout (all parts = current, REDERIVED bit set). The rerun and the S-type promotion job are the same job with a different predicate, so build once.
- Step 7 does NOT fix today's 3 TiB/day. That is rows already at epoch 4 or older, fixed by step 8. Step 7 only stops the next bump from repeating it.

## 6. Estimate of reads saved at the next bump
Assume today's rate repeats after a bump: 30k rescans/day (MEASURED) at about 100 MB each (3 TiB / 30k, ESTIMATE derived).
- D-only bump (another DBC fix): DBC family is an ESTIMATE of 5 to 10% of rows (share not yet measured; measure `venue` counts first). Rescans drop to that share: about 2.7 to 2.85 TiB/day saved (ESTIMATE).
- S creator-in-window type bump: affected share unknown (creator bought in 2 slots; ESTIMATE 20 to 60%, measure with the trades_marks query). Saved ESTIMATE 1.2 to 2.4 TiB/day, minus a one-time promotion read of about 20 GiB (ESTIMATE, same size as the step 8 rerun).
- B bump: 0 saved (all rows).
- Cost of the feature itself: no new reads in steady state; one 4-bit compare in `decide` (ESTIMATE negligible).

## 7. What Sahil must decide
1. Part boundaries: are S, B, D the right three? Is the pumpswap-fill exclusion owned by S and B (as in §1) or a fourth part? Do insiders need a stamp later?
2. Who bumps what: proposal is the author of a rule PR bumps the part constant, and Sahil approves the "affects:" line and the §2 predicate in review. Is the S-type promotion (bulk query, not rescan) acceptable as the way a creator-style change is declared safe, or must every S bump rescan all rows?
3. Is "B bump = full invalidation" acceptable, given it cannot be narrowed?

## 8. Not in this proposal
Code, a new table, any change to insider rules, any change to the sniper window, rewriting stored sets.
