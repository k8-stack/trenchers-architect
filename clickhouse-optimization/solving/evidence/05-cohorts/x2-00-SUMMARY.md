# X2 · Bulk re-derivation dry run (issue 5, Part 2), 2026-10-10

Read-only on production. Labels: MEASURED (query and output in an x2 file, or code file:line@sha), INFERRED, ESTIMATE, UNKNOWN.
Scripts: `x2-mkq.py` (query generator), `x2-compare.py`, `x2-proxy.py`. Per-mint detail: `x2-05-per-mint-cur.json`, `x2-09-per-mint-old.json`.

## Answers

1. **Does a day-partition re-derivation reproduce the current rule exactly?** For non-DBC launches, yes, but only if the job reads the token's whole fed life instead of the 27,000-slot cap. For DBC launches it also needs the transfers arm. On the cap span alone it does not.
   - Snipers: 198 of 200 equal. The 2 that differ graduated in their create slot: the scan adds 12 PumpSwap buyers that the live path never classified (MEASURED, `x2-05`).
   - Bundlers on `[create, min(grad, create+27000)]`: stored ⊇ derived for 200 of 200, exactly equal for 191 of 200 (MEASURED, `x2-05`). The 473 stored-only members break down as:
     - 406 in 6 DBC mints: all appear in D's plain transfers (the airdrop arm, not reproduced here).
     - 61 in 2 mints: live tags after the cap on D.
     - 6 in 1 mint: buys that are missing from `pulse.trades`.
   - Span plus post-cap curve blocks over the whole of D: 183 of 184 non-DBC rows equal (MEASURED, `x2-05`, `x2-proxy.py`).
2. **How much it changes old-rule rows** (MEASURED, `x2-09`; 200 mints created 2026-09-12 12:00-13:00, stamps (2,0)=193 and (2,5)=7). Excluding the 5 pool-native rows, 93 of 195 mints change:
   - Snipers: 99 removed and 40 added, in 66 mints.
   - Bundlers: 417 removed and 1,129 added, in 60 mints (stored 950, derived 1,662). Of the 417 removed:
     - 329 are post-graduation PumpSwap buyers left by the pre-09-17 unbounded scan, in 3 mints. These are correct removals.
     - 88 are DBC airdrop members.
   - The 5 pool-native rows would gain 5,557 bundlers.
3. **U7** (MEASURED, `x2-06`): 11 of the 3,234 mints created 10-07 12:00-13:00 (0.34 %) have fed bundle blocks after create+27,000 on D: 113 blocks, 338 buyers.
   - One of them graduated after its cap (8AcEf…): 72 blocks and 201 buyers fall between the cap and graduation.
   - The stored rows hold 277 of the 338 buyers. The other 61 buyers, in 5 mints, were never tagged live.
   - In the 200-mint reference set: 0 strict cases and 2 mints with post-cap blocks.
4. **Cross-day** (MEASURED, `x2-07`, `x2-08`):
   - Reference set: 0 stored members need a later day.
   - 159 of 3,234 mints (4.9 %) trade on their curve on more than one UTC day.
   - Sampled D+1 reads found 1 mint (A42x…) where 6 of 249 stored members come only from D+1 blocks. The live path also missed 20 D+1 buyers of that mint.
   - So the job must accumulate per mint across days. This is rare (ESTIMATE 0.1-1 % of mints). The full count is UNKNOWN; the method is in `x2-07`.
5. **Phantom share** (MEASURED, `x2-10`): 0 reference blocks, buys or members fall in skipped slots, for both sets.
   - D 12:00-24:00 had 81 skipped slots (public `getBlocks`, finalized, 9 calls of up to 20k slots). 4 of them hold 461 trade rows of 138 other mints.
   - Those rows form 32 groups of 4+ transactions. 4 are on a bonding curve, 2 of them with buyers (7 phantom bundler candidates on other mints).
   - 09-12 span: 4 skipped slots, 0 rows.
6. **Cost** (ESTIMATE from MEASURED inputs, `x2-08`): about 0.37 TiB read once (1.96 B rows; 361 GiB of the needed trades columns plus 8 GiB from `trades_unpriced`).
   - 161 GiB of that is on the cold blob disk, whose read speed is UNKNOWN.
   - Hot data: about 6-8 minutes of query time at the measured 0.8-1.0 GB/s.
   - One day is about 4 GB of the needed columns, so it is not one read under a 2 GB cap.
7. **Defects found:** see below. Most important:
   - The rule changed on 10-10 without a stamp bump (X2-D1).
   - The quarantine arm cannot be applied to 3.0 M old rows, and the window is shrinking every day (X2-D4).

## Defects / findings (not filed; for Anand)

| # | Finding | Evidence |
|---|---|---|
| X2-D1 | **The deployed image moved to `34c733a7b` (10-10 04:11Z), and the cohort rule changed with no stamp change.**<br>• Snipers now include dust and exotic_quote buys from `trades_unpriced`; the sniper read is venue-scoped on DBC.<br>• Every `pulse.trades` arm adds `ohlc_side_pool = 0`.<br>• Stream-T transfers now feed the live bundler set.<br>• `rule_v2()` is still `anchored >= 2` and `sniper_window` is still 2, so a (2,2) row may be under either sniper rule.<br>• Impact measured: 4 extra snipers in 3 of 200 (10-07 set); 51 in 44 of 200 (09-12 set).<br>• Part 1's trust check and Part 2's target both rely on that stamp. | `x2-01` §0, §4; `cohort_backfill.rs:911,1054@34c733a7b`; `holder_ledger.rs:567,2153,4179@34c733a7b` |
| X2-D2 | **The scan's sniper read (`ch_buys_sql`) has no PumpSwap filter.**<br>• For tokens that migrate within W slots of the create, the scan makes PumpSwap buyers snipers; the live path never sees them (2 of 200 mints, 12 members).<br>• `pulse.trades` stores PumpSwap fills of pump.fun mints with `venue='pump.fun'`; only `ix_name` (`pumpswap_*`) tells them apart.<br>• Still present at `34c733a7b`. | `x2-05` notes; `cohort_backfill.rs:894-901@d40111e62` |
| X2-D3 | **The live rule tags only while the book is loaded.** So a current-rule row is neither the cap scan nor the full-life rule.<br>• Missing buyers: 61 post-cap buyers in 5 mints on D, and 20 D+1 buyers of A42x… (eviction storm and restarts, INFERRED).<br>• A full-life re-derivation will add members to (2,2) rows too. "Stored ⊇ derived" holds only on the cap span. | `x2-06`, `x2-07` |
| X2-D4 | **`pulse.trades_unpriced` keeps 30 days (first partition 20260910).** Effect by creation era:<br>• 06-12..09-09 (3,011,399 rows, 2,989,042 of them old-rule): the dust/exotic arm cannot be applied.<br>• 09-10..09-22 (567,916 rows): one partition expires per day starting now.<br>• Measured effect on 10-07 launches: 52 of 2,035 span bundlers (2.6 %) in 7 of 194 mints.<br>• Before 06-12 (192,676 rows): no trades at all. | `x2-02`, `x2-08` (era query), `x2-05` no-quarantine variant |
| X2-D5 | **Pool-native "creates" (`meteora_damm_v2_native`, `raydium_cpmm_native`) carry launch cohorts with thousands of bundlers.**<br>• 10-07 set: 6 rows with 3,629 stored bundlers.<br>• 09-12 set: re-derivation would add 5,557 to 5 rows.<br>• INFERRED: the job should skip them, in line with `a57be969a` ("a pool init never anchors a card's birth", in `34c733a7b`). | `x2-05`, `x2-09` summaries |
| X2-D6 | **6 stored members of DEQKHY… have only sell rows in `pulse.trades`; their buys are absent.** A pure replace would drop members the live path observed. Cause UNKNOWN. | `x2-05` |

## Implications for §14.2 design points (INFERRED from the above)
1. **Span and cross-day.** Derive over the fed curve life, not the 27,000 cap:
   - Count transactions only where `ix_name NOT LIKE 'pumpswap%'`; the venue label is not enough. On DBC, scope to the card venue.
   - Keep per-mint state across day partitions until graduation or the end of curve trading. It is needed for about 5 % of mints and changes a row rarely.
   - Add the DBC transfers arm, or keep the stored airdrop members.
2. **Concurrent live writes.** Since live tags are a subset of the full-life rule except where trade rows are missing (X2-D6) or come from the airdrop arm, a safe write is `derived_full_life ∪ (stored ∩ members the job cannot evaluate)`. Members the job can evaluate and rejects are removed: post-graduation PumpSwap buyers, old-window snipers and legacy members.
3. **Phantoms.** Filtering skipped slots costs about 9 public RPC calls (20k slots each) per 12 h of slots; the measured skip rate was about 0.05 %. It changed nothing in either reference set, but phantom curve blocks with buyers do exist on D.
4. **Prerequisites.**
   - Settle the stamp first (X2-D1).
   - Decide whether to extend `trades_unpriced` retention before 09-10..09-22 expires (X2-D4). That is DDL, a hand step.
   - Era (b) rows can only be re-derived with the priced arm, which C7 says must be labelled as such.

## Method and scope
- **D = 2026-10-07.** A whole day is 21.8 M rows and about 3.9 GB of the needed columns, which exceeds the limit. So I used:
  - the creation hour 12:00-13:00 (3,234 creates, all stored (2,2): 3,219 written before 10-08 and 1 after 34c733a7b);
  - their scan span (4.46 M rows, 750 MB);
  - the rest of D in two reads (5.8 M / 6.2 M rows).
- **Reference sets** (`x2-03`): 200 current-rule mints by md5 order. The second set of 200 old-rule mints comes from 2026-09-12 12:00-13:00, because D had no old-rule rows.
- **Rule** written from code at `d40111e62`, unchanged from f123c8b45 (10-06 18:32Z) through 91d12cb8b, so it covers every stored row compared (`x2-01`).
- **Query cost** (`x2-11`): 67 queries, 11.4 GiB and 212 M rows in total; largest read 977 MB.
  - **Rule breach:** the two skipped-slot count queries (`x2-10-cur`, `x2-10-old`) read 42 M rows each (324 MB). Their `trades_unpriced` arm was not estimated or partition-bounded. Disclosed in `x2-11`.
- No file outside `x2-*` was edited; nothing was committed.
