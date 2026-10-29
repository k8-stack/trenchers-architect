# Issue 14 phase 1 · Anand's hand steps (TRE-7536)

PR: st#4097 (https://github.com/TrenchersAI/solana-terminal/pull/4097) (feat/i14-p1-final-links → dev). Built 2026-10-28. Nothing here has been merged, promoted or deployed by an agent.

## 1. Merge to dev
- Wait until the PR shows CI green on its exact merge state, Greptile 5/5 with no open thread, and code-owner review.
- Merge with a regular merge commit (not squash).

## 2. Promote to main
- In the next `dev -> main` promotion, add one table row for this PR (number, TRE-7536, "wallet_links final flag + lookup before walking", why: stop re-walking proven funders).

## 3. Prod deploy
- No env var or manifest flip. Phase 1 is on by default once the image is live. The new migration 0188 runs at boot (two metadata-only `ALTER ... ADD COLUMN IF NOT EXISTS`).
- The new migration changes `ST_CH_SCHEMA_SOURCE_HASH`, so this deploy takes the handover path (expect the ~4-5 min handover gap seen on 10-28 11:14-11:21Z; no SOL price / canary stale until the DDL pass ends). Pick a quiet time.
- Right after the pod is up (read-only checks):
  - `st_indexer_ch_schema_ok{migration="wallet_links_final"}` = 1.
  - `SELECT name, type FROM system.columns WHERE database='pulse' AND table='wallet_links'` ends with `walk_final UInt8`, `first_tx_at Nullable(DateTime('UTC'))`.
  - `st_indexer_insider_link_lookup_total{outcome="failed"|"no_columns"}` stays near 0.
- Rollback: redeploy the previous image. The two columns stay (harmless; the old writer does not name them, rows land `walk_final = 0`).

## 4. Post-deploy checks (also in `solving/solved-todo-later.md`, I14-M01..M05)
- **Credits by lane** (Prometheus, port-forward `svc/monitoring-kube-prometheus-prometheus` 19171, `pq.sh`):
  `sum(increase(helius_credits_estimated_total{namespace="trenchers",lane="insider_graph"}[1d]))`. Baseline 10-21..10-27: 199-311 K/day (311 K on 10-27). Pass: ≤ 170 K/day on the first full day after deploy, and ≤ 150 K by day 3 (legacy rows are walked once and then stop).
- **Repeat share in wallet_links** (ClickHouse readonly, `chq.sh`, same query as `05-u1-final-share.txt` third block, for the first full day D after deploy): rows for wallets already proven final before D (`known_and_already_final_proven`). Baseline 16,089 of 73,173 on 10-27. Pass: < 500.
- **Funder changes per day**: same query, `funder_changed`. Baseline 7,853 (10-20), 10,095 (10-27). Expected UNCHANGED order of magnitude until phase 2 (capped wallets are still re-walked after a restart and still drift). Not a failure.
- **Walk counters** (one full day): `sum by (role,outcome) (increase(st_indexer_insider_wallet_walks_total[1d]))` and `sum by (reason,born) (increase(st_indexer_insider_mint_walks_total[1d]))`. These answer U3 (write the numbers into the issue file §9.2).
- **ClickHouse cost of the new lookup** (query_log, `log_comment = 'shape=insider_graph lane=background'`, one day): baseline 10-27 23,245 queries / 8.67 GiB. The lookup adds at most one query per 30 s sweep (≤ 2,880/day). Pass: the shape stays under 50 GiB/day.
- **Nothing user-visible changed**: `st_indexer_insider_rule_wallets_total{rule}` and `st_indexer_terminal_funder_rows_total{outcome}` stay within the 10-21..10-27 range; `st_indexer_wallet_link_funding_guard_total{outcome="kept_final_link"}` small.

## 5. Cleanup after merge
- Delete the clone `~/TrenchersAI/st-wt-i14` only after the PR merges.
- The scratch CI branch `ci/i14-p1` was cleaned by the agent.

---

# Issue 14 phase 2 · Unproven funders show as unknown (TRE-7536)

PR: st#4100 (https://github.com/TrenchersAI/solana-terminal/pull/4100) (feat/i14-p2-unknown-funder → dev). Stacked on st#4097: merge #4097 FIRST, then this one. Built 2026-10-29. Decision D1 (Anand 2026-10-28): when the walk could not prove a wallet's first funder, Top Traders and creator intel show "unknown". Nothing here has been merged, promoted or deployed by an agent.

## 1. Merge to dev (after st#4097)
- After #4097 merges, the agent (or you) merges `origin/dev` into `feat/i14-p2-unknown-funder` (no rebase) so the PR shows only the phase-2 diff. Then: CI green on the exact merge state, Greptile 5/5 with no open thread, code-owner review. Regular merge commit.

## 2. Promote to main
- One promotion-table row: PR number, TRE-7536, "unproven funders show as unknown; creator walks 5 pages; capped walks never rewrite a stored link", why: C1 (a capped walk's fee payer was shown as the funder).
- Phase 1 (#4097) and phase 2 may ride the same promotion; phase 2 needs 0188 (phase 1) to prove more than pair rows.

## 3. Frontend follow-up (trenchers_fe, separate repo; NOT in this PR)
**BUILT 2026-10-29: trenchers_fe PR #10472 (https://github.com/TrenchersAI/trenchers_fe/pull/10472), branch `feat/i14-unknown-funder` to `dev`.** Covers all three bullets below (Top Traders REST + window rows, the terminal DA funding chip and the Trenches dev hover card; fixture blob `52397404` = backend's). Merge order: the FE PR is SAFE TO MERGE FIRST (absent fields = today's UI), so any order works; "unknown" appears only once st#4097 -> st#4100 are merged, promoted and deployed. Steps (Anand): merge #10472 into `dev` (regular merge) once CI + Greptile 5/5 -> `dev -> main` promotion PR -> Vercel deploys -> post-deploy check I14-M11 (`solving/solved-todo-later.md`).
Without it the wire is correct (no unproven funder is ever sent) but an unknown cell renders blank, not the word "unknown".
- **Top Traders Funding cell**: when the row's `funder_status === "unknown"`, render "unknown" (funder/amount/time are `null`). `null` status = no link (blank, as today). REST `/terminal/{mint}/top-traders` rows and the `traders_window` rows both carry it.
- **Dev wallet card funder pill** (`terminal-token-address-cards.tsx` `dev_wallet_funded_by`, `terminal-token.ts`, `pulse.ts`, `token-cohort-ui.tsx` / `token-list-row.tsx` `creatorFundedBy`): when the card's `creator_funder_status === "unknown"`, show "funded by: unknown". `"not_found"` = the creator paid its own first transaction (today's blank is fine). Add `creator_funder_status?: "proven" | "unknown" | "not_found" | null` to the card types (`api.ts`).
- **Golden vectors**: copy `solana-terminal/crates/st-common/tests/fixtures/table-window.json` byte for byte to `trenchers_fe/src/lib/__fixtures__/table-window.json` (the traders rows gained `funder_status`). The window checksum does not cover the funder, so an old FE keeps working.

## 4. Prod deploy
- No env var or manifest flip; on by default. Optional knob: `INSIDER_CREATOR_SIG_PAGES` (default 5, clamp 1..5; set `2` to undo the deeper creator walk without a redeploy of code).
- No migration (uses 0188 from phase 1). If phase 1 is not live yet, the funder read falls back to "proven = has a funding pair".
- **Expected at deploy (user-visible, by design):** ~58 % of the Top Traders filled Funding cells turn "unknown" (10-28 measure, upper bound), and every creator card restored from the Redis snapshot drops its funder until one walk (visible cards within minutes; others when they become visible). This is the C1 fix, not a regression.
- Rollback: redeploy the previous image. Rows written meanwhile are ordinary rows; the old image ignores `creator_funder_status` in the snapshot.

## 5. Post-deploy checks (also in `solving/solved-todo-later.md`, I14-M06..M10)
- **I14-M06 Funder changes/day for final wallets ≈ 0** (ClickHouse readonly, `chq.sh`, the `05-u1-final-share.txt` third query for day D, split by whether the wallet was proven before D: `walk_final = 1 OR funded_lamports IS NOT NULL` on any earlier row). Pass: `funder_changed` among wallets proven before D < 50/day. Also record `funder_changed` overall (10-27: 10,095): expected a few hundred to low thousands, all unproven → proven upgrades (never proven → anything).
- **I14-M07 Share of unknown funder cells**: Prometheus `sum by (outcome)(increase(st_indexer_terminal_funder_rows_total{namespace="trenchers"}[1d]))`; unknown / (filled + unknown). Baseline estimate ≤ 58.2 % (10-28); record day 1 and day 7 (expected to fall as phase 1 re-walks prove wallets). Not a pass/fail on the number; FAIL only if `filled` stays > 0 for a wallet whose stored rows have no proof (spot-check 20 `filled` wallets with `chq.sh`).
- **I14-M08 Creator credits delta**: `sum by (method)(increase(helius_rpc_calls_total{namespace="trenchers",lane="insider_graph"}[1d]))` and `sum by (outcome)(increase(st_indexer_insider_wallet_walks_total{role="creator"}[1d]))`. ESTIMATE +2-28 K/day (central ~7 K) over the phase-1 level. Pass: lane total within +30 K/day of the phase-1 day-3 level (I14-M01).
- **I14-M09 Published insider set unchanged**: `sum by (rule)(increase(st_indexer_insider_rule_wallets_total[1d]))` within the 10-21..10-28 range (shape_only 445-619 K, both 17-19 K, legacy_only ~9 K); `st_indexer_insider_shape_total` unchanged. Born books cannot change (the walk's set is not published for them); unborn books can change only for 2,001-5,000-signature creators (PR body).
- **I14-M10 Write-side guard**: `sum by (outcome)(increase(st_indexer_wallet_link_funding_guard_total[1d]))`: `kept_stored_link` present (expected thousands/day, roughly the old `funder changed` + identical capped rewrites); `check_failed` ~0.

## 6. Cleanup after merge
- Delete the clone `~/TrenchersAI/st-wt-i14-p2` only after the PR merges. Scratch CI topic `ci/i14-p2` was cleaned by the agent.
