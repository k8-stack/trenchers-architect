# BNB Chain schema engineering: master tracker
- Purpose: Single sequential record of the BNB program
- Summary: Phase 0 and 1 started 2026-11-25
- Status: IN PROGRESS
- Owner session: main (2026-11-25)
- Last updated: 2026-11-25
- Sources: PROMPT.md
- Open questions: none yet
- Next actions: Finish phase 0 infra audit and phase 1 code audit

## Goal
Give BNB (chain 56) the Robinhood v3 treatment: workload-driven schema, correct indexer, full raw archive, measured backfill, live push. Measure BNB, do not copy Robinhood numbers.

## Integration
- GREEN at be2a219b76 (run 45892027530), 2026-11-27 02:28: covers B28 + FIX10; INT-04 closed
- RED at 5010e2153e (run 45883213841), 2026-11-27 01:11: B28 broke 4 Robinhood fold unit tests -> FIX10 (INT-04)
- GREEN at 9bd8a9b41e (run 45880253470), 2026-11-27 00:51: covers B27
- GREEN at c8c8e00022 (run 45877384870), 2026-11-27 00:28: covers B25, B26 (the image now on ft-1)
- GREEN at 806e436f12 (run 45873363534), 2026-11-27 00:06: covers B26
- GREEN at e0cf8f2495 (run 45870247708), 2026-11-26 23:32: covers B23, B24 (the image deployed on ft-1)
- GREEN at 3722ed2bf1 (run 45866716644), 2026-11-26 23:13: covers B22, RV2A-D, FIX9
- GREEN at 4bab8833e1 (run 45813744490), 2026-11-26 17:45: covers RV2B (#5147)
- GREEN at 120202a2a8 (run 45783496601), 2026-11-26 14:20: covers B21 (#5130) and FIX8 (#5135)
- GREEN at 21525a0e7a (run 45771052696), 2026-11-26 12:57: covers G1-G11, B18, B19, B20, FIX7 (INT-03 fixed)
- GREEN at bb00d92b67 (run 45702367901), 2026-11-26 03:06: task CI + full workspace + bnb-fold-clickhouse; covers B12-B17, RV1A-E, FIX3, FIX5, B13N, B14
- GREEN at b04e45736e (run 45657664331), 22:43 (adds B04B, B04C, D01, B11P, #5055)
- GREEN at 35ca91b523 (run 45653610582), 22:15 (after B03, B03X, B04, B05B, FIX1, FIX2)
- earlier GREEN at 715e5f4d0c (run 45634872424), 20:24

## Live block (auto)
<!-- progress.py writes here -->

## Stages
- [x] Phase 0 Discovery and protection: `audits/INFRASTRUCTURE_AUDIT.md` (INF-01..10)
- [x] Phase 1 Audit: 7 of 7 audits (85 defects + REF-01..08 in OPEN_ITEMS)
- [x] Step zero: Robinhood references (`references/`, REF-01..08)
- [x] Phase 2 Workload: benchmarks/CHAIN_CENSUS.md (0.45 s blocks, ~5.6M swaps/day ESTIMATE, CEN-01..13)
- [x] Phase 3 Requirements and decisions: design/REQUIREMENTS.md, D6
- [x] Phase 4 Schema design: design/ (D-S1..39), B04, B04B, B04C merged
- [x] Phase 5 Indexer: all tasks merged (B01-B05B, B12-B15, B21, B22, B28); CI gates green
- [~] Phase 6 Archive and replay: bnb_raw LOADED 2026-11-27 (D14, exact; logs 2,566,718,542 / tx 700,380,150 / blocks 91,680,468); clickhouse-bnb right-sized (D15). History decode: B29 (port Base R12/R14/R15 + parallel backfill from bnb_raw) running. Was PARKED (D4). Another engineer is backfilling all BNB data; no download by us. Resume when Anand says it is complete: inventory it, then load into bnb_raw and replay
- [x] Phase 7 API and trading: B06, B10, B16-B18, B20, B23, B26, B27 merged; API verified on ft-1
- [x] Phase 8 Live push: p50 0.32 s, p90 0.63 s, p99 1.23 s, 0.75% late, 0 duplicates (image c8c8e00022, tests/FIRST_RUN_FT1.md)
- [x] Phase 9 Integration and review: REVIEW-1 and REVIEW-2 closed; integration green
- [~] Phase 10 Clean rebuild: next after B29: trial range, then full parallel decode into bnb, data checks, hand-over to live
- [x] Phase 11 Load and failure: kill, RPC outage, Redis loss, ClickHouse refused all PASS on ft-1 (tests/FIRST_RUN_FT1.md)
- [~] Phase 12 Rollout readiness: docs and runbooks done (D01); FINAL_REPORT.md complete; production rollout waits for Anand

## Decisions
See DECISIONS.md. D0: full autonomy, no questions to Anand (2026-11-25).

## Parked
- Raw download / archive pass 2 (D4, 2026-11-25): waiting for the other engineer's full BNB backfill. Anand will say when done.

## Known and accepted
none

## Rules
PROMPT.md section 2.

## HANDOVER 2026-11-26 03:30 IST (paused by Anand; resume tomorrow)
- orchestration/HOLD is set: run.py starts NO new task. The master loop keeps running only to merge G1, G5, G10 if they finish. To resume: `rm orchestration/HOLD`.
- Queued, not started: G6, G3, G11, B19 (live push 2-7 s delay, LIVE-01/02: top priority tomorrow).
- ft-1 (testing only): bnb-fold, bnb-api, bnb-enrich running on image b702b0d429; live push ON to bnbv3:pulse:events. Not applied yet: migration 0006 (G4 quote seed), image with B18/G2/G4/G8/G9, and the shared ws-server WS_CHAINS change (G8-01, needs a quiet window).
- Integration: last GREEN bb00d92b67; a build at 145f616513 was running (check `tail orchestration/logs/master.log`).
- Open checks: enrich backlog (714 traded tokens without metadata at 03:21; re-measure), BTCB ATH 63,572 (RUN-08/09, G5), quote-quote share of non-trade swaps (RUN-10), 24 h swap count vs census.
- Evidence: tests/FIRST_RUN_FT1.md; triage: open-items/TRIAGE-2026-11-26.md.
- Memory on the laptop is tight (~2 GB free): run at most 3 task sessions; close unrelated tmux sessions first.

## RESUMED 2026-11-26 11:15 IST
- Overnight (HOLD did not stop starts while tasks ran): merged G1 #5113, G3 #5115, G11 #5116, B19 #5117 (live push from socket + header ms), G10 fe#13661. G6 needed review (conflict, CH red) -> retried. FIX6 lost in a laptop reboot -> closed; integration rebuilds at tip 21356ce98a (bnb-fold-clickhouse already green there).
- ft-1 soak 8.8 h: 70,290 blocks contiguous, 1,214,405 trades, enrich backlog drained (RUN-12 closed).
- Runner restarted (tmux bnb-master), HOLD removed, max 3 sessions. Image building at 21356ce98a for redeploy + migration 0006 + live latency re-measure.
- Known runner gap: HOLD only blocks starts when nothing is running; do not rely on it to pause.
