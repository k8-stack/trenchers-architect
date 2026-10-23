# Session Handoff — Realtime Redesign Program

**Written:** 2026-09-23
**Purpose:** hand a new session the full context so it can continue from exactly here.
**Read this first, then `00-plan.md` in the same folder.**

---

## 1. Where we are in one paragraph

We spent two days fixing WebSocket bugs in production. The fixes shipped and work. But
while fixing them we kept finding defects of the same kind — things that run fine and
return confidently wrong answers — and eventually about **24 of them**. We concluded the
realtime/feeding layer needs a **redesign, not more patches**. Before redesigning anything
we are going to **understand the entire user-facing data path from scratch**, chain to
rendered pixel, in nine phases. That plan is written in `00-plan.md`. **No research has
started. No code is to be written.**

---

## 2. How we got here (the arc)

1. Checked the realtime WS program after 33 hours of real users. Bandwidth down ~35%,
   events down ~40%, memory 67 → 52 MB, session ends down 36%. All good.
2. Found a **regression it had introduced**: ~22,000 false sequence gaps per day and 35×
   the tape refetches. Cause: room state frames were paced/conflated while sharing one
   sequence counter with the tape, so a dropped state frame looked like lost trades.
   Fixed, deployed, verified — gaps went to zero.
3. The canary then reported trades missing from the live tape. Investigating that produced
   the real insight: **every layer reported success while a user lost data.**
4. Wrote a full audit: `architect/websocket-reliability-audit-2026-09-21.md` (52 failure
   modes). Then executed remediation as 4 PRs across both repos, ~9,000 lines, ~70 tests,
   ~30 new metric families. All merged and deployed to production.
5. User then reported tokens showing stale prices. Investigating those found **indexer-side
   bugs unrelated to the WS work** (details in §5). That is what triggered the decision to
   stop patching and redesign.

---

## 3. Current state of the code and infrastructure

### Deployed and working

- **Production runs the full remediation.** Backend image `58625438f`, deployed
  2026-09-22 ~12:24 UTC. Frontend production `bc7ec114`. Verified by reading the live pods
  and confirming the new metrics emit.
- All four remediation branches merged to `dev` then `main`:
  `fix/room-lifecycle-observability`, `fix/ws-delivery-observability`,
  `fix/realtime-alerts-dashboards`, and FE `fix/ws-client-hardening`.

### CRITICAL: the PR records were destroyed

The GitHub account that authored every PR in this program, `anand91735`, **was deleted**.
GitHub removes all pull requests authored by a deleted account, merged ones included.
**PR numbers #2570, #2572, #2574, fe#6274, #2537, #2526, #2493 all return 404.** Do not
chase them. **Track this work by branch name, not PR number.** No code was lost — the
merges are commits and survived.

### Open items

| Item | State |
|---|---|
| `st#2622` — restores a doc section lost in a merge | open, 4/5 |
| `st#2629` — staging Redis cap 1536mb → 2048mb, limit 4Gi | merged, **needs manual `kubectl apply` + pod delete in a quiet window** |
| Grafana dashboards | **CI never applies dashboards** — need manual apply |
| Monitoring applies | Blocked: the prod deploy job fails at a **GlitchTip** step, which skips "Apply alert rules" and "Apply scrape targets" |

### Staging note

Staging Redis filled up, and a full Redis **refuses SUBSCRIBE**, so both ws pods showed
themselves subscribed while Redis reported zero subscribers and delivered nothing. Fixed
live by raising `maxmemory` to 2 GB and restarting the ws deployment. **The live change
reverts if Redis restarts until st#2629 is applied by hand.** Headroom is only ~310 MB; the
real fix is the registry cold-prune, since staging holds ~1.1M cards against prod's ~600k.

---

## 4. The 24 defects, by class

Only **two** were configuration. That is the central point.

| Class | Count | Meaning |
|---|---|---|
| Logic that was right once and drifted | ~8 | Runs fine, plausible answer, wrong answer |
| Guarantees that are fiction | ~5 | Code documents a promise nothing enforces |
| Observability that lies | ~6 | Absent signal reads as healthy |
| Coverage never built | ~3 | A venue or path nobody wired up |
| Genuine configuration | ~2 | Room cap, Redis memory |

**The single structural cause: where two things should agree, nothing checks that they do.**
Every bug lives in the gap between two components that are each individually correct.

---

## 5. The specific findings worth carrying forward

### Indexer / data correctness

- **`target_dex` is guessed, not parsed.** `st-indexerd.rs:~3461`:
  `match grad.version { "v1" => "raydium", _ => "pumpswap" }`. The destination is inferred
  from an instruction version. **Every one of the 49 tokens/day labelled `v1` → "raydium"
  actually landed on PumpSwap.** Verified against `pulse.pools`. The `v2` branch is also
  wrong for ~27/day (17 went to meteora_damm_v2, 10 to meteora_dlmm).
- **The correct answer was in the same event.** The next line parses
  `pool: grad.pool.map(...)` correctly, which is why `pulse.pools` is right while
  `pulse.graduations` is wrong. **Two fields from one event: one read, one guessed.**
- **Self-detectable without any external source.** Join `pulse.graduations` to
  `pulse.pools` on mint; if `target_dex != pools.venue`, the migration was mislabelled.
  Ship that as a metric.
- **stonkfun has zero graduation detection.** It is the 4th busiest venue (~10k trades/hour,
  500-750 mints/hour) and we record no graduations for it at all. Of 2,658 stonkfun mints in
  6 hours, only 13 ever appeared on another venue.
- **Tokens do go permanently stale.** Graduations where we ingest nothing afterwards. Measure
  with graduations joined to post-graduation trades, grouped by destination.
- **Decimals are often guessed**: `token_decimals_known = 0`, `token_decimals_source =
  "unknown"` is common.

### Room lifecycle

- Room cap is **2,000** (`DEFAULT_MAX_ROOMS` in `terminal/prewarm.rs`), pinned at 100% for
  over a week. **1,002 distinct tokens trade every 5 minutes.** ~113 evictions/hour.
- **The viewer refcount has no callers.** `RoomManager::subscribe`/`unsubscribe` are never
  called in production, so `plan_eviction`'s "never evict a room with viewers" is fiction.
- **A WS subscription never reaches the indexer.** Interest is marked only by HTTP handlers
  with a 600s TTL, so the indexer believed only **29 tokens** had viewers.
- Pre-warm is **inert at cap** — `plan_prewarm` returns empty once full, so we pay for 2,000
  warm rooms and get none of the intended benefit.

### Delivery and client

- **One token page is fed by three independent transports**: REST candle polling every 2s,
  the WS room lane, and the WS price lane. They fail independently. This explains
  "Price · stale" while the chart still moves.
- `rt_subscriber_connected` **reports the connection, not the subscription** — it read 1 on
  both pods while Redis reported 0 subscribers.
- Client room-stall telemetry reads **0 at 60s and 300s** over 6 hours while tokens were
  visibly stale. Not trustworthy for per-token staleness.
- 8 of 20 Redis channels carry zero traffic — worth confirming none are dead integrations.

---

## 6. Mistakes I made — do not repeat them

These are corrections made during the work. Each one cost time.

1. **"A critical alert watches a metric with zero call sites" — WRONG.** It has three.
   The audit read *"absent in Prometheus"* as *"no code path exists"*. That is backwards:
   `prometheus-rs` creates a series on **first increment**, so an absent **error** series
   usually means the error has never happened. **Four of seven "dead" alerts were fine.
   Zero alert rules ended up being removed.** Always grep for a call site before calling a
   metric dead.
2. **"92.5% of room frames reach no session" ranked HIGH — WRONG.** `room:events` is a
   fan-out channel; every ws pod receives every room frame. Most of that gap is structural.
   The genuine fault arm (`encode_skipped`) is zero in production.
3. **"Those are two different tokens" — WRONG.** Axiom addresses a token by its **pool
   address**, not its mint. It was the same token. Check `pulse.pools` before concluding.
4. **I overwrote a 5,741-line architecture doc** (`docs/architecture/st-common.md`) instead
   of appending, because I asked whether it existed and answered from assumption. The
   reviewer caught it, not me. **Read the target before writing.**
5. **I asserted a Raydium migration from our own mislabelled field** without cross-checking
   the pool. The user pushed back and was right.

**The meta-lesson: verify, never recall. Documentation has already lied to us, and so
have our own database fields.**

---

## 7. Environment facts a new session needs

- **GitHub CLI account is `k8-stack`** (permanent), with push + admin on both repos.
  Repo admin does **not** mean force-merge: never bypass branch protection or rulesets.
- **Repos**: `/home/anand/TrenchersAI/solana-terminal`, `/home/anand/TrenchersAI/trenchers_fe`.
  HTTPS remotes under `TrenchersAI`.
- **kubectl**: production is `--context franktrench-production-admin -n trenchers`;
  staging is the **same context**, `-n staging`. ft-1 is `--context trenchers-testing`.
- **Never run cargo locally.** Use the throwaway task CI: `scripts/ci/task-ci.sh push
  <topic> origin/dev --crates "..."`, then `status`, then `clean` on merge.
- **Frontend type-check is `pnpm build`**, not `tsc --noEmit` (which checks nothing there).
- **Push with `GREPTILE_SKIP=1`** (known pre-push hook parse bug) and say so in the PR.
- **Greptile must reach 5/5** before a PR is "done". Never self-resolve its threads.
- **`dev`'s Rust test suite is flaky** — tests asserting on process-global state after a
  wall-clock sleep. Proved by running the identical suite on an untouched `dev` tree and
  watching a *different* test fail. If a test fails in a file you did not touch, re-run
  before assuming it is yours.
- **Prometheus MCP gotcha**: `prom_discover` ignores its pattern argument. Enumerate with
  `count by (__name__) ({__name__=~"<regex>"})` instead.
- **`increase()` across a pod restart lies.** Confirm any suspicious counter with an instant
  query first.
- **`sum()` without a namespace filter includes staging.** It produced a confidently wrong
  reading during this work.

---

## 8. Reference documents

| File | What it is |
|---|---|
| `architect/redesign/00-plan.md` | **The plan. Read after this file.** Nine phases, the standard for "understood", ground rules, open decisions |
| `architect/websocket-reliability-audit-2026-09-21.md` | The full audit: 52 failure modes, root causes, the remediation ledger, and corrections made during the work |
| `architect/realtime-target-architecture-2026-09-18.md` | The earlier delivery redesign (Phases 0-3), which is what shipped and works |
| `docs/architecture/st-indexerd.md` | Indexer architecture, incl. the new "Room lifecycle and the ingest gate" section |
| `docs/architecture/st-common.md` | Shared contracts, the hop model, and the materialization contract |
| `docs/architecture/st-ws.md`, `st-ws-server.md` | Delivery layer |
| `k8s/frankfurt/docs/ALERTS.md` | Alert runbook, incl. the rule to grep for a call site before calling a metric dead |

---

## 9. Exactly where to pick up

1. Read `00-plan.md`.
2. **Four decisions are still open** and should be settled with the user before research
   starts: pace (sequential vs parallel), depth order (deep per phase vs a shallow pass over
   all nine first), who researches (sequential and followable vs parallel agents), and
   format (one growing doc vs one file per phase).
   The standing recommendation is: **shallow pass over all nine first, then deep per phase,
   sequentially, one file per phase.**
3. Then begin **Phase 1 (Source)**.

### Ground rules for every phase

1. **No code.** Phases 1-9 produce understanding, not changes.
2. **No fixes along the way.** New defects get recorded in the phase document and left
   alone. Fixing as we go is how the thread gets lost.
3. **Verify, never recall.** Code and live production are the only sources.
4. **Unknowns stay visible.** Mark them; never fill a gap with a plausible guess. A wrong
   claim is worse than a missing one, because the redesign will be built on it.
5. Every phase ends with **"WHAT THIS DESIGN ASSUMES"** — that section is what the redesign
   is actually built from.
