# Hand steps for Anand

Everything in the ClickHouse optimization program that an agent cannot or must not do itself (production `kubectl apply`, secrets, permission grants, merges, promotions). One line per step, newest unit at the bottom. When a step is done, tick it and write the date. The agent reminds you at the start of every next unit while anything here is open.

Context for all commands: `kubectl --context franktrench-production-admin`, namespace `trenchers`, run from a checkout of `main` at the deployed commit unless stated.

## Open

### Issue 10 · Durable ClickHouse write log (was numbered 9 here; file `solving/10-durable-writes.md`, TRE-7388)
- [x] (done 10-18) Review and merge st#3597 into `dev` (code-owner review; agent never merges). Staging turns the log ON at the next staging deploy (manifest `CH_DURABLE_LOG=1`, 16 Gi PVC).
- [x] (done 10-20, prod `ff3b8dc23`) Promote to `main` as usual: production gets the 64 Gi PVC `st-indexerd-chlog` (managed-csi-premium) mounted at `/var/lib/st-indexerd/chlog` with the flag OFF (nothing written).
- [x] (done 10-20 via st#3689; flag removed 10-23, log always on, prod `515ee6e1d`) Your go for production: manifest PR `CH_DURABLE_LOG: "1"` in `k8s/frankfurt/apps/st-indexerd.yaml`. Runbook and checks: `docs/architecture/st-chlog.md` "Production enable" (appended == acked, oldest unacked < 10 s, bytes flat, memory unchanged; next deploy shows the adoption line). Rollback: `CH_DURABLE_LOG=0`.
- [x] (2b + 3 merged to dev 10-21, live 10-23) Decide phase 3 (spool the writer channel to disk during long outages; ft-1 measured 25,034 rows in an 8-min outage at a 25% sample never reaching a sealed batch) and phase 2b (inserts outside the writer task).

- [ ] Review and merge close-out PR st#3859 (branches, worktrees, task-ci topics deleted; prod status in `docs/architecture/st-chlog.md`).
- [ ] Say go for S4, the staging outage test (blocked on a classifier). P06 7-day check is due 10-27 (agent runs it).

### Open across issues (2026-10-23; details in each issue file and `CONTEXT.md` §6)
- [ ] **Decision 14** (all-time high): approve or amend (`redesign/DECISIONS.md`); issue 7 phase 3 waits on it.
- [x] Issue 7: pruned-C rollback st#3865 merged 10-23.
- [x] Issue 7 (10-26): promotion st#3997 merged, st-indexerd deployed; step 2 live 10-27 06:01Z.
- [x] Issue 7: ft-1 rehearsal dropped (Anand 10-27); candles_1m switch live in prod 10-28 11:18Z (kubectl set env; manifest st#4084).
- [ ] Issue 7: merge st#4084 (records prod CH_CANDLES_1M_RELAYOUT=1).
- [ ] Issue 7: drop `pulse.mint_price_summary_prev_g8192` (212 MiB, nothing reads it; keep window ended 10-28 06:00Z; auto mode blocked the agent).
- [ ] Issue 7: from 2026-11-04, drop `pulse.candles_1m_prev_day8192` (old day-layout table, ~7.6 GiB).
- [ ] Issue 5: merge st#3840 (Part 2 stall fix) and st#3685 (venue trust); decide when the bot unknown-cohort block goes ON.
- [ ] Issue 4: step C via st#3686, then close TRE-6190.
- [ ] Issue 11: st#3800 step 2a (prod disk 56.6 GiB < 59 GiB needed first).
- [ ] Go for issues 8, 9 (phases 2+3 are two manifest flips), 12 (and who builds it), 14 (D1 wording only). (Issue 13 go given 10-28.)
- [ ] Prod env drift left by issues 1 and 3 (live env lines not in the manifest).

### P1 · Backups (blocks every unit that changes a table)
- [ ] Set the two sidecar secrets in SOPS (`scripts/sops/set-prod.sh CH_BACKUP_API_USER chbackup`, `scripts/sops/set-prod.sh CH_BACKUP_API_PASSWORD "$(openssl rand -base64 32)"`) and add the same values as Secret `ch-backup-api-auth` in `k8s/frankfurt/secrets/monitoring-secrets.enc.yaml`; merge to `dev`, promote to `main`. Details: `ops/P1-backups.md` §4b.1.
- [ ] Roll out the backup sidecar at a quiet hour (one 30-60 s ClickHouse blip):
  ```
  kubectl -n trenchers delete statefulset clickhouse --cascade=orphan
  kubectl apply -f k8s/frankfurt/data/clickhouse.yaml
  kubectl -n trenchers delete pod clickhouse-0
  kubectl -n trenchers get pod clickhouse-0 -w      # expect 2/2
  ```
- [ ] Tell the agent: it checks the first backup (`backup/` and `object_disks/` prefixes in `ch-backups`, metrics scraped).
- [ ] Restore drill into staging (runbook `docs/architecture/clickhouse-backup-restore.md` §7); the agent prepares and verifies.

### P2 / P4a · Scoreboard rollup job (after #3007 is merged AND promoted to `main` and deployed)
- [x] 2026-10-02 18:48 UTC · applied by the agent on Anand's go-ahead, from `origin/main` 200010ba4 (only the rollup ConfigMap + CronJob changed); manual run OK. `kubectl --context franktrench-production-admin apply -f k8s/frankfurt/data/clickhouse-workload-rollup.yaml`
      (carries P2's `shape` column and P4a's scoreboard tables; CI never applies `k8s/frankfurt/data/`). Check after ~1 h: `count by (__name__) ({__name__=~"clickhouse:scoreboard:.*"})` lists ~38 names; Grafana "ClickHouse scoreboard" shows lines.
- [ ] Optional: seed 7 days of history with the backfill Job in PR #3007 (`ROLLUP_WINDOW_HOURS=192`).

### Merges and promotion
- [x] 2026-10-02 13:22 UTC · Merged promotion PR #2995 (`dev` → `main`), deployed as 200010ba4 (#3025) so P2 (shape ids), P3 (alerts), P4b (app metrics) and P4a reach production.

### Q-F1 · Fix wasteful callers
- [x] 2026-10-05 09:39 UTC · PR #3134 merged into `dev`.
- [x] 2026-10-07 (checked) · #3134 is in `main`; prod st-indexerd runs `f123c8b45`.
- [ ] Agent: measure Q-F1 on prod after 24 h of the new image (from 2026-10-06 08:30 UTC) and fill the card's §5.

### Redesign Step 1 · Workload map (COMPLETE 2026-10-05)
- [ ] Approve or change the agent's recommendation for each of questions 5 to 28 in `workload-map.md` §6, one at a time (the agent investigates and recommends; `redesign/DECISIONS.md` "Decisions on questions 5 to 28"). Decision 5 and question 11 skipped 2026-10-06. Decision 12 approved 2026-10-06. Decision 13 approved 2026-10-06 (lifetime scan deferred as BACKLOG U3). Waiting now: **Decision 14** (all-time high).
- [ ] Later: say when to start U3 (one-time lifetime dev-ratio scan), `redesign/BACKLOG.md`.
- [x] 2026-10-05 · Sub-questions 1a, 1b, 2a, 2b, 2c answered (`redesign/DECISIONS.md` D1a, D1b, D2a to D2c).
- [x] 2026-10-05 · Sub-questions 1c, 2d, 2e, 2f answered (`redesign/DECISIONS.md` D1c, D2d to D2f); question 3 overtaken by D2e.
- [x] 2026-10-05 · Sub-question 2g and the earlier implementation answers (D1 to D1c, D2 to D2f) withdrawn by Anand; requirements R1, R2, C1 to C7 are in force (`redesign/DECISIONS.md`). No implementation question is pending with Anand for counters or fees; the agent determines it (`redesign/R1-R2-counters-and-fees.md`).
- [ ] Say whether the root causes in `workload-map.md` §5 should be filed as findings in `architect/redesign/FINDINGS.md` (not filed).
- [ ] Say go for Step 2 (query requirements and logical query review of the surviving workload, `workload-map.md` §8), and whether any upstream fix should start as its own unit in parallel.

### R1 / R2 · Counters and Global Fees Paid (analysis written 2026-10-05)
- [ ] Read `redesign/R1-R2-counters-and-fees.md` (§0 is the one-page version).
- [ ] One product decision (§7): P2 how lifetime counters of tokens not seen from birth are shown. (P1 answered by analysis; P3 decided: keep per-fill.)
- [ ] Say where the benchmark may run (§6): the staging lab ClickHouse, the ft-1 harness, or the P1 restore copy. It needs scratch tables and one bounded export of a few day partitions from prod.
- [ ] Optional: say whether the three no-schema upstream changes at the end of §8 should start as their own units.

### R3 / R4 · Existing fee values and the bot fee floor (analysis written 2026-10-05)
- [ ] Read `redesign/R3-R4-fee-state-and-bots.md` (§0 is the one-page version).
- [x] 2026-10-05 · Q-W deferred (not ClickHouse scope). P3: keep per-fill. U1 and U2 approved and deferred, recorded in `redesign/BACKLOG.md`.
- [ ] Say when to start U1 (gate outcome metric) and U2 (build check), `redesign/BACKLOG.md`.

### Issue 6 · Transfers backfill commit receipts (TRE-6770, 2026-10-16) · DONE 2026-10-19
- [ ] Pass the backfill handoff to shri-prakhar (`solving/06-transfers-backfill.md` §11, 2026-10-19): the job's Helius credits, its finish (~10-30), disarming the window at `done` with `scripts/transfers-backfill-arm.sh`, and the optional speed-up (`TRANSFERS_BACKFILL_MAX_TX_PER_MINT=10000`).
- [x] DONE 2026-10-18 14:23Z (in prod `97913ebbf` 10-19): merge **st#3590** (cleanup stage 1: flags removed, old read paths deleted) into `dev` on or after 2026-10-24 09:05Z (24 h checks PASSED 10-18; the 7-day no-rewalk check M04 must finish first), then promote. Needs a code-owner review.
- [x] Review and merge **st#3557** (`feat/transfers-backfill-receipts`) into `dev`. DONE 2026-10-16 18:02Z (merge `718b277e9`). Hosted Greptile 5/5, tests green; PR lint was red only from issue 1's `exact_counters.rs` fmt on dev, fixed by st#3558 (merged 17:21Z).
- [x] DONE: promoted and deployed, prod `f16360f82` 2026-10-17 09:02Z.
- [x] DONE 2026-10-16 19:16Z: merged **st#3565** (flags PR, prod + staging manifests) into `dev`, then promote with st#3557. It turns both flags on for prod st-indexerd in `k8s/frankfurt/apps/st-indexerd.yaml` (staging: inert): `TRANSFERS_BACKFILL_RECEIPTS=1`, `TRANSFERS_BACKFILL_CAPPED_IN_MEMORY=1`. Staging never runs this job. Rollback: remove either flag.
- [ ] Decide whether the writer defect in `06-transfers-backfill.md` §13 gets its own issue: `old_row_exists` matches transfers without the mint, so an ambiguous insert can be accepted on another mint's row.
- [ ] Optional: re-post the scope update on TRE-6770 (the Linear connector was down; the text is in the PR description).

### Optional
- [ ] Let the ops MCP read `wt`: `kubectl --context franktrench-production-admin -n trenchers exec clickhouse-0 -c clickhouse -- clickhouse-client -q "GRANT SHOW TABLES, SELECT ON wt.* TO ops_mcp_ro"` (the agent already reads `wt` through the admin context, so this is only for the MCP).

## Done
- [x] 2026-10-02 · Merge PR #2967 (P2 shape ids) into `dev`.
- [x] 2026-10-02 · Merge PR #2966 (P3 alerts) into `dev` (rules deploy with the normal monitoring job; no hand step).
- [x] 2026-10-02 · Merge PR #3003 (P4b app metrics) into `dev`.
- [x] 2026-10-02 · Merge PR #3007 (P4a live scoreboard) into `dev` (12:08 UTC).
- [x] 2026-10-05 · Merge PR #3014 (Q-F1) into `dev` (08:10 UTC), promoted and deployed as `af9b3b44b` (~08:21 UTC).

## Housekeeping (agent does these after merge; listed so nothing is forgotten)
- [x] 2026-10-02 · `task-ci.sh clean ch-app-metrics` (P4b) and `clean ch-live-scoreboard` (P4a): both CI branches deleted.
- After #3134 merges: `task-ci.sh clean ch-qf1`.
- [x] 2026-10-19 · TRE-6770: `task-ci.sh clean tre6770-receipts`, three merged branches and the clone deleted.

### Issue 13 · Per-token point lookups (TRE-7420, `solving/13-point-lookups.md`)
- [ ] Review and merge st#4093 (phase 1, creates + graduations map; flag `CH_POINT_LOOKUP_MAP` default OFF) into `dev`. Same `test-build` runner loss: rerun failed jobs on a healthy runner.
- [x] (10-29) `CH_POINT_LOOKUP_MAP: "1"` is in st#4093's prod manifest, so it goes on with the deploy. The agent then runs I13-M01/M02/M05.
- [ ] Review and merge st#4095 (phase 2, sticky merge reads `recent` first; flag `TOKEN_CARD_STICKY_RECENT_FIRST` default OFF) into `dev`. Its `test-build` is red from a CI runner dying at 15 min; rerun failed jobs once the runner pool is healthy.
- [x] (10-29) `TOKEN_CARD_STICKY_RECENT_FIRST: "1"` is in st#4095's prod manifest, so it goes on with the deploy. The agent then runs I13-M03/M04.
- [ ] Deploy st-indexerd from `main` after the promotion and `kubectl apply` the manifest (flags take effect on that rollout). Tell the agent the deploy time so the 24 h checks start.
- [ ] Promote to `main`; confirm the flag values in `k8s/frankfurt/apps/st-indexerd.yaml` at deploy.
- [ ] After merge: delete `~/TrenchersAI/st-wt-i13` and `~/TrenchersAI/st-wt-i13-p2` (agent does this once both PRs merge).

