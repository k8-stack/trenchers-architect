# Chart and bubble reliability initiative (2026-10-31)

Status: **WAVE 1 IN PRODUCTION** (10-31: backend a3cba299be on all pods since 12:12Z; FE main 2a2861b45 deployed by vercel-deploy 12:39Z after fe#10726 raised the chart chunk ceiling; prod bundle index-BpDCCvpP.js). Next: production verification per 07 §Verification (Anand's tab hooks + BASELINE re-read after 24 h), then Wave 2. (2026-10-31 11:41Z: fe#10711, #10712, #10713 and st#4150 merged by Anand; FE dev is 20 commits ahead of main, BE dev 3 ahead; NOT yet promoted to main / prod). Next: verify on dev with the gates in 07 §Verification, then promote.
Read `03-findings-and-root-causes.md` §E for the root-cause model and
`07-remediation-plan.md` for what each PR must satisfy.
Owner: Anand. Written so a new session can resume without the chat history.

Mission (Anand's brief, 2026-10-31): make the whole candle + bubble pipeline,
indexer to browser, correct, stable, observable, recoverable and efficient.
The known symptom (1s chart `resetData` every 8-30 s, bubbles wiped and
refetched) is the entry point, not the scope.

## Rules in force (inherited from `architect/candles/HANDOVER.md`)

- A shown bucket is the stored bucket. USD is the trade-time USD price, never
  SOL x the current rate. Any cached bucket is invalidated when its stored
  version changes.
- Production is read-only. No prod writes, flags, deploys or merges without
  Anand's go. Merges and promotions are Anand's.
- Own worktrees only: FE `/home/anand/TrenchersAI/fe-wt-chart-lag`
  (branch `anand/chart-reliability`, from `origin/dev` = `origin/main` =
  55c958880 on 10-31), backend `/home/anand/TrenchersAI/st-wt-chart-reliability`
  (detached at `origin/main` 25a5fc2605). Never touch the main checkouts.
- No local cargo. FE type-check = the PR's CI (`pnpm build`), not the laptop.
- dev FIRST, then main. No Co-Authored-By trailer. PR bodies end with the
  "Generated with Claude Code" line. Agents never resolve Greptile threads.
- Labels on every claim: MEASURED / CODE / INFERRED / ESTIMATE / UNKNOWN.

## Evidence so far (2026-10-31)

MEASURED, st-indexerd logs, Anand's session on Mika `7kW4...YkCY`
08:00:20-08:03:55Z, prod FE 55c958880:

- 14 full-series rebuild cycles in 3.5 min on two interleaved ~30 s clocks.
  Each cycle = 1S read of the last ~100 s, then the history-floor re-walk
  (1S 1 d, 1S 6 d, page limit 301, res=60 from=0 32 d, all empty), then a
  1-row settle read. Reads stop when the tab closes.
- Browser (Anand, same tab, 08:50Z): `window.__chartServerBars()` =
  `resets {older_bucket: 45, reconnect: 1, seq_gap: 1}`. The reload asks are
  `older_bucket`: a room `live_bars` bar for an already-closed 1 s bucket
  judged different from the drawn bar (`trenchers-datafeed.ts:9684`
  `onOlderRoomBar`).
- Trades tab frozen on the same five rows (with duplicates) from 08:02Z to
  08:50Z while header stats kept moving.
- Steady polling per viewer: `/marks` + `/marks/wallets` every 5-15 s,
  top-traders every 5 s, pulse token card every 5 s, snapshot + quality
  every 15 s, holders every 20 s.

Outstanding evidence Anand was asked for: the `swaps` / `visibleReloads`
counters after 2 min, `window.__chartFirstPaint()` (`replaced` vs
`confirmed` older buckets), and the same counters in SOL/Price mode.

## Wave 1 PRs

| PR | Branch | Status |
| --- | --- | --- |
| PR-A reset proof: fe#10713 | `anand/chart-reliability` | MERGED to dev 11:41Z (e793494dd); tradingview suite 2459 green locally; 15 s chase deadline then proven swap; older-bucket finals batched unless > 1 tick visible and not newest two; floor memo `noneBelow` survives swaps |
| PR-C tape liveness: fe#10711 | `anand/chart-tape` | MERGED to dev 11:40Z (830b32691); one P2 Greptile thread (bus docs) answered by a docs-only follow-up PR; freeze root cause still unproven |
| PR-B bubbles keep: fe#10712 | `anand/chart-bubbles` | MERGED to dev 11:40Z (fedd5d4ac); tradingview suite 2462 tests green locally; CR-33 Hide All confirmed real and fixed; follow-up: swap on tab return |
| PR-D backend finals: st#4150 | `fix/room-finals-usd-leg` | MERGED to dev 11:41Z (44134a349); ci/room-finals-usd-leg deleted; reload-built finals carry the stored USD leg; `st_indexer_room_bar_final_changed_total{lane,reason}` (Path A vs B discriminator); `..._reload_usd_total`; contract docs fixed; fmt/clippy/default tests green on task-CI, ignored tests + doctests pending |
| CR-40 platform bubbles: fe#10731 | `anand/platform-bubbles-cost` | OPEN to dev (10-31 ~13:40Z); SVG logos re-rasterised per drawImage (trojan.svg 426-523 ms/frame at 1,200 marks, PNG 5-7 ms) -> 96 px PNG bubble logos + image cache; viewport moves deliver only new/changed marks + tombstones; CI green; gate stuck on 'GitHub GraphQL returned errors' (CodeRabbit was last body editor) -> empty commit a95ba6e86 pushed 15:35Z to re-trigger |
| CR-42 old-history bubbles: fe#10733 | `anand/bubbles-zoom-history` | OPEN to dev (10-31 ~13:50Z); root cause pre-existing: /marks clamps every window to 2,000 buckets (33 min at 1S), nothing asked for the cut-off part -> wide asks split on an epoch grid, newest first, merged, honest coverage; CR-41 zoom blink: no code cause found, guard test added, candidate = owed-correction `on_screen` rebuild on view move (needs tab probe) |
| CR-42 backend ceiling: st#4153 | `fix/marks-window-time-ceiling` | OPEN to dev, ALL CI GREEN + Greptile 5/5 + threads resolved (15:30Z); marks window ceiling 2,000 buckets -> 672 h wall time (scan is a mint+time primary-key range, bucket width never bounded it); 10 s `to` snap for windows > 1 h; result cap 100k rows (judgement); metric `st_indexer_marks_window_class_total`; FE follow-up: raise MARKS_SERVER_MAX_BUCKETS after deploy + retry narrower on a degraded empty answer |

## Documents

| Doc | Content | Status |
| --- | --- | --- |
| `01a-backend-candles-and-rooms.md` | indexer candles, revisions, rooms, live_bars, refresh frames | done |
| `01b-transport-redis-ws.md` | Redis bridge, ws-server fan-out, client transport | done |
| `04-chart-lifecycle-and-reset-audit.md` | every reset path, trigger, justification | done |
| `05-bubble-rendering-audit.md` | mark identity, selection, cache, painting | done |
| `06-frontend-performance.md` | React, trades tab, persistence, main thread | done |
| `03-findings-and-root-causes.md` | consolidated findings ledger (CR-ids) | done v1 |
| `BASELINE.md` | prod metrics 24 h + per-tab costs, re-read after each deploy | done |
| `07-remediation-plan.md` | prioritised fixes, invariants per PR, verification gates | done v1 |
| `08-test-and-validation-results.md` | tests, baselines, before/after | with fixes |
| `10-decisions-and-open-questions.md` | decisions, blockers, open hypotheses | running |

Prior art this package builds on: `architect/candles/` (candle correctness
program, 10-21), `architect/ws/live-terminal-reliability-plan.md` (10-02),
`architect/redesign/FINDINGS.md`, FE `docs/terminal-chart.md` (9k lines),
Linear TRE-7975 / TRE-7978 / TRE-7523 / TRE-7869.
