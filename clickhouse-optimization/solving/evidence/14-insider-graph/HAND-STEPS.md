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
