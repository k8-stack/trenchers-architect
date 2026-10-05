Decision for workload-map §6 question 12 (Anand's list: Q7): launch cohorts for old tokens not seen born.
Run 2026-10-06 (UTC), read-only. Prod image af9b3b44b. Earlier Step 1 evidence: ../../2026-10-05-step1b/cohorts/.

1. Bot gate on cohorts (code, crates/st-sniper/src/bot_decision.rs:1067 push_cohort_cap_gates, skip at :1090):
   sniper_held / bundle_supply / insider_held caps; Some(bp) -> compare; None -> push_skip("not reconciled yet"),
   i.e. an UNKNOWN cohort SKIPS the gate and the buy can proceed. Shared by launch and migration bodies.
   Bots with any cohort gate (platform DB, 2026-10-05, ../../2026-10-05-step1b/cohorts/consumers-07): live running 51 of 505,
   live dormant 14 of 72, paper running 159 of 1,434.

2. Lab pulse.signals_frames (lab_ro), observed migration frames with migration_witnessed=1, 2026-09-29..10-05:
   per day seen_create=0: 61-489 frames (median ~76), cohort all-unknown 1-11/day; seen_create=1: 820-1,225 frames, all-unknown 0/day, sniper unknown 0-4/day.
   Totals: seen_create=0 936 frames: sniper 0 % 647, >0 258, avg 2.98 %; bundler 0 % 318, >0 587, avg 8.32 %; insider 0 % 664; bundler_count null 31; age p50 47 h, p90 159 h.
           seen_create=1 7,508 frames: sniper 0 % 1,254, >0 6,238, avg 42.92 %; bundler avg 22.76 %; age p50 0 h.

3. Stored cohorts for those mints (prod pulse.cohorts, latest row per mint; EXPLAIN ESTIMATE 4.48 M rows, 646 granules):
   seen_create=0 sample (936 mints): row present 931; anchored=2 (block-count rule) 931; empty snipers 391, empty bundlers 70, empty insiders 93, all empty 12; avg snipers 2.1, bundlers 38.9.
   seen_create=1 sample (1,000):     row present 1,000; anchored=2 1,000; empty snipers 425, empty bundlers 390, empty insiders 133, all empty 99; avg snipers 4.3, bundlers 69.
   => "seen_create=0 at migration" is mostly a card that lost the flag on reload (seen_create is process-local and always wiped on snapshot restore: persistence/snapshot.rs ~:5571), not a token we never saw: its cohort is already stored.
   pulse.cohorts 4,563,958 rows (2.76 GiB) vs pulse.creates 4,406,048: a stored cohort exists for about every create.

4. Step 1 cost split (2026-10-04 08:00 -> 10-05 08:00; ../../2026-10-05-step1b/cohorts/13, 17, 19, 06):
   A stored cohort re-restored (hit>=2)  1,081 mints  355 GB bundle scans
   B stored cohort restored once         8,540 mints  953 GB
   C first-time miss                     2,038 mints   42 GB bundle + 1,448 raw birth probes (cohort_birth, 92.8 % find nothing)
   D never settles (no create row)       1,197 mints  342 GB, rescanned every 10 min
   E settled during the day                 52 mints   19 GB
   Repeat scans give the same block count: 8,174/8,185 same day, 1,211/1,214 next day. 95 % of scans are for mints > 7 d old.

5. Stored set vs rescan (Loki sample, ../../2026-10-05-step1b/cohorts/22): of 97 restores with a later settle line,
   scan bundler count == stored 44, > stored 8, < stored 45 (e.g. stored 2,294 vs scan 10). The system keeps the union ("floor kept"),
   and pulse.cohorts carries sniper_window (5 before 2026-10-03, 2 after). Membership found under any earlier rule therefore stays.
   Which set is right is UNKNOWN from this sample.

6. Module doc crates/st-indexer/src/cohort_backfill.rs:1-40: membership is immutable once found; held % is computed live from the
   in-memory ledger balances; an anchored reconstruction is meant to be SETTLED "never re-walked, even across restarts".
   Same skip-on-unknown pattern: top10_pct (:1020), dev_holdings (:1687).
