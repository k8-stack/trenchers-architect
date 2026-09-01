# Rev 5 — production cutover runbook and environment reference

**Last updated:** 2026-09-01
**Status:** all code merged to `dev` and running in the `staging` namespace.
Production cutover NOT yet done — one PR open, then a three-step rollout.

> Companion documents: `realtime-ws-architecture.md` (the design),
> `rev5-1-performance-optimization.md` (what was measured and fixed),
> `rev5-1-architecture-decision.md` (the Rev 5.1 decisions).

---

## 1. Where we are

### Shipped and merged (11 PRs)

| PR | What | State |
|---|---|---|
| fe#2992 | Coalesce by rate ceiling, not fixed delay; stop `age_secs` churning row identity | MERGED |
| st#1775 / fe#3032 | Long-task attribution (LoAF, closed bucket set) | MERGED |
| st#1776 | Running top-N floor for the About-to-Migrate page scan | MERGED |
| st#1779 | Drop `sessionAffinity: ClientIP` from the st-ws-server Service | MERGED |
| st#1781 | Cut per-session board egress 4.81x | MERGED |
| st#1807 | ws node spread, process metrics, dead `ack` stage, session cap | MERGED |
| st#1808 / fe#3158 | Split the `app` long-task bucket; two render fixes | MERGED |
| fe#3154 | `?enc=deflate` opt-in | MERGED |
| fe#3156 | Un-swallow the `terminal-chart` chunk, gate the chart preboot | MERGED |
| **st#1812** | **Enable `ST_BOARD_PUBLISH` + `WS_PULSE_PLANE` in the Frankfurt secret** | **OPEN** |

### Deployed where

| Environment | Backend | Frontend | Rev 5 board plane |
|---|---|---|---|
| **staging** (`staging` ns, `dev` branch) | all merged code | `dev` on Vercel | **ON** — has run for weeks |
| **production** (`trenchers` ns, `main` branch) | behind `dev` | `beta.trenchers.ai` | **OFF — dark** |

Production has **none** of the Rev 5 flags set. `st_indexer_board_windows_total`
rate in the `trenchers` namespace is **0**, and there are no `ws_pulse_*` series
at all. Every browser-side change already merged runs in LEGACY mode there.

### Two infra fixes are correct in the repo but NOT applied to the cluster

`sessionAffinity: None` (st#1779) and the pod `topologySpreadConstraints`
(st#1807) change manifests that have not been applied. This is what the red
`kubectl diff --server-side` check on `dev` is reporting, and it is expected.
**They take effect when `deploy-frankfurt` runs on the `dev -> main` promotion.**

---

## 2. Complete environment reference

### 2.1 Backend — every Rev 5 flag, by phase

Enumerated from `env::var()` calls in `crates/st-ws-server` and `crates/st-ws`;
this is the complete list, not a selection.

| Phase | Var | Service | Value | Prod today |
|---|---|---|---|---|
| **P1 board plane** | `ST_BOARD_PUBLISH` | st-indexerd | `1` | ❌ (st#1812) |
| **P1 board plane** | `WS_PULSE_PLANE` | st-ws-server | `1` | ❌ (st#1812) |
| P2 rooms | *(none)* | — | — | **no backend flag exists** |
| P3 durable facts | `WS_USER_RESYNC` | st-ws-server | `1` | ❌ |
| P4 per-user bots | `WS_BOT_PER_USER` | st-ws-server | `1` | ❌ |
| P4 per-user bots | `BOTS_PER_USER_CHANNELS` | **st-botd AND st-api** | `1` | ❌ |
| Firehose ph.1 | `WS_ENFORCE_VIEWPORT_DEFAULT` | st-ws-server | `true` | ❌ |
| Firehose ph.2 | `WS_LIFECYCLE_REPLAY` | st-ws-server | `true` | ❌ |

**Rooms (P2) has no backend flag** — the server always serves rooms; only the
frontend decides whether to consume them.

Flags live in the SOPS-encrypted secret, **not** the deployment manifests:
`k8s/frankfurt/secrets/secrets.enc.yaml` (prod),
`k8s/staging/secrets/secrets.enc.yaml` (staging). Edit with
`./scripts/sops/edit-prod.sh`, or non-interactively:

```bash
sops --set '["stringData"]["ST_BOARD_PUBLISH"] "1"' k8s/frankfurt/secrets/secrets.enc.yaml
```

### 2.2 Backend tunables — all have correct defaults, leave unset

| Var | Default | Note |
|---|---|---|
| `ST_BOARD_WINDOW_MS` | 100 | **Do not change.** The FE store's flush ceiling is tuned to equal it, so one render per server update |
| `ST_BOARD_SNAPSHOT_MS` | 10000 | Raising it grows the relay ring 226 -> 451 entries (~0.48 -> ~1.85 MB/pod) against memory being the binding constraint |
| `ST_BOARD_KEEPALIVE_MS` | — | Idle keepalive tick |
| `ST_BOARD_PUBLISH_TIMEOUT_MS` | — | Redis PUBLISH timeout |
| `ST_BOARD_PAGES`, `ST_BOARD_SHAPE_*` | — | Board composition |
| `WS_PULSE_MAX_SESSIONS` | 4096 | Added by st#1807. **Both measured ceilings are LOWER** — ~2,040 (memory @1Gi) and ~3,460 (CPU @500m) — so a pod OOMKills at half the cap |
| `WS_PULSE_DIAG_MAX_SESSIONS` | — | Caps `?diag=1` sessions |
| `WS_LIFECYCLE_RING_CAP` | 16384 | |
| `WS_GUEST_SCOPE` | `full` | Anonymous session scope |
| `WS_SCOPE_TERMINAL_TRADE` | **on** | Opt-OUT only (`=0`), not opt-in |
| `ST_CLIENT_TELEMETRY` | off | **Staging-only by design** — the staging manifest says "production stays OFF" |

### 2.3 Frontend — Vercel, project `trenchers-fe`, environment Production

| Phase | Var | Value | Prod today |
|---|---|---|---|
| **P1** | `VITE_PULSE_PLANE` | `1` | ❌ **the cutover** |
| P1 (Rev 5.2) | `VITE_PULSE_ENC_DEFLATE` | `1` | ❌ 3.38x egress |
| P1 prerequisite | `VITE_USE_PULSE_EVENTS` | `"true"` | ✅ **already set** |
| P1 prerequisite | `VITE_WS_URL` | set | ✅ `/pulse` derives from it |
| P2 | `VITE_ROOM_TAPE` | `1` | ❌ |
| P2 | `VITE_TERMINAL_ROOMS` | `true` | ✅ default-on |
| P3 | `VITE_USER_FACTS` | `1` | ❌ |
| viewport | `VITE_WS_PULSE_VIEWPORT` | `1` | ✅ set |
| resync | `VITE_WS_TRUST_RESYNC` | `1` | ✅ default-on |
| diag | `VITE_PULSE_TELEMETRY` | `1` | ❌ needs `ST_CLIENT_TELEMETRY` server-side |

**Plane mode is gated on BOTH flags**: `PLANE_BOARD = USE_PULSE_EVENTS &&
PULSE_PLANE` (`trenches-store.ts`). `VITE_USE_PULSE_EVENTS` is already `"true"`
in production, so `VITE_PULSE_PLANE=1` is genuinely the only addition needed.

**`VITE_PULSE_WS_URL` is NOT needed.** When unset, `pulseWsUrlFrom` derives the
endpoint from `VITE_WS_URL` by swapping a trailing `/ws` for `/pulse` — same
pod, same host.

**Routing verified:** production exposes `st-ws-server` as a `LoadBalancer` on
`80 -> 8081` with **no path-based ingress rules**, identical to staging. `/pulse`
is served by the same axum app, so there is no ingress change to make. (Worth
checking, because a path-routed ingress serving only `/ws` would have 404'd
`/pulse` at the edge regardless of the flags.)

**`VITE_*` values are baked at BUILD time.** Setting the variable does nothing
until production is redeployed.

---

## 3. Pairings that must move together

| Phase | Rule | Failure if reversed |
|---|---|---|
| **P1** | Backend first, then frontend | FE on + BE off ⇒ every browser dials `/pulse`, gets **404**, never hydrates the store, falls back to the cold-start poll |
| **P3** | Frontend first, then backend | `WS_USER_RESYNC` on + `VITE_USER_FACTS` off ⇒ the server sends a `user_resync` frame the client ignores, and it sits stale instead of rehydrating |
| **P4** | **Producers first, then consumer** | `WS_BOT_PER_USER` on before `BOTS_PER_USER_CHANNELS` on st-botd/st-api ⇒ the pod subscribes to channels nobody publishes to and **every bot event silently disappears** (fills, exits, notifications — money-adjacent). The code refuses and raises `ws_bot_per_user_refused` when both flags are on the SAME pod, but it cannot see st-botd, so this ordering is on the operator |
| P2 | Frontend only | — |

---

## 4. The P1 production cutover — step by step

### Step 1 — merge st#1812 to `dev`
Adds `ST_BOARD_PUBLISH="1"` and `WS_PULSE_PLANE="1"` to the Frankfurt secret.
Verified before commit by decrypting both sides: **71 -> 73 keys, exactly those
two added, none removed, no existing value's hash changed**, alertmanager
document untouched.

### Step 2 — promote `dev` -> `main`, run `deploy-frankfurt`
`deploy-frankfurt` is `workflow_dispatch`-only. This also applies the pod
topology spread and `sessionAffinity: None`.

### Step 3 — VERIFY THE FLAGS ARE INERT (do not skip)

```promql
# board publishing, prod
sum(rate(st_indexer_board_windows_total{namespace="trenchers"}[5m]))     # expect ~10/s
sum(increase(st_indexer_board_shadow_mismatch_total{namespace="trenchers"}[10m]))  # expect 0
ws_pulse_state{namespace="trenchers"}                                    # expect ready=1
sum(ws_pulse_sessions{namespace="trenchers"})                            # expect 0  <-- the proof
```

**Zero `/pulse` sessions is the point**: it proves the backend is live and no
user is affected yet.

### Step 4 — the cutover

```bash
vercel env add VITE_PULSE_PLANE production   # value: 1
vercel --prod                                 # REQUIRED: VITE_* bakes at build time
```

### Step 5 — verify live
`ws_pulse_sessions` climbs, `ws_pulse_state{ready}=1`, `sessions_behind` 0,
`slot_full` ~0, and the browser stages (`client_pulse_stage_seconds`) if
telemetry is enabled.

### Step 6 — egress
```bash
vercel env add VITE_PULSE_ENC_DEFLATE production   # value: 1
vercel --prod
```
Separate step on purpose, so a problem is attributable to one change.

### Rollback
Frontend-first, and fast:
1. **Instant:** Vercel -> promote the previous production deployment (no rebuild)
2. **Clean:** remove the env var, redeploy
3. Only then, if needed, unset the backend flags

The frontend flag is the only part with a sub-minute rollback, which is why it
goes last and comes off first.

---

## 5. Capacity — production sizing is a non-issue

Measured on staging (see `rev5-1-performance-optimization.md` §9a, verified to
10,008 concurrent clients):

```
memory = 25 MiB + 0.49 MiB x sessions
CPU    ≈ 50 m  + 0.10 m  x sessions
egress ≈ 36 KB/s per session (post payload work; ~11 KB/s with deflate)
```

**Production peaks at ~30 concurrent WS sessions.** That is ~40 MiB and ~53 m —
far inside the current 500m / 1Gi limits, and ~1.1 MB/s of egress. The scaling
work matters for the future, not for this cutover.

First bottleneck as it grows: memory at ~2,040 sessions/pod, then CPU at
~3,460/pod, then the `WS_PULSE_MAX_SESSIONS` cap (4096, now configurable).

---

## 6. What staging is doing

Staging (`staging` namespace, `dev` branch, manual `deploy-staging`) runs the
**full P1 board plane plus P3, P4 and the firehose work** — 7 backend flags.
Production is getting **only the 2 board-plane flags**.

That gap is deliberate. The other five are not frontend-gated, so each changes
live delivery the moment pods restart:

* `WS_ENFORCE_VIEWPORT_DEFAULT` — "an undeclared session defaults to a filtered
  viewport instead of the full firehose", i.e. it changes what every existing
  client receives
* `WS_LIFECYCLE_REPLAY` — changes structural-frame delivery
* `WS_USER_RESYNC` — sends `user_resync` instead of the 4008 kick
* `WS_BOT_PER_USER` + `BOTS_PER_USER_CHANNELS` — changes bot event delivery

Bundling all seven would mean that if production misbehaved, we could not tell
which flag did it.

**Also staging-only:** `ST_CLIENT_TELEMETRY` (documented "production stays
OFF"), plus unrelated staging vars — `BIRDEYE_*`, `GRPC_*`, `BACKFILL_7D*`,
`LOGIN_WHITELIST_BYPASS_TOKEN`.

### Measurement caveat, stated plainly

Everything measured in this programme — 375 -> 35 ms browser path, `sample`
-48%, the egress work, the 10k scale ladder — was **P1 only**. P2, P3 and P4
have a staging soak but **no measurement**. Claims about them rest on the
architecture doc and the code, not on numbers.

---

## 7. Where we left off

### Done
* All 10 optimization/instrumentation PRs merged to `dev` and deployed to the
  staging namespace on image `01b962ec`; `gate-check` green.
* Board `sample` optimization **verified in production conditions**: p50
  38.2 -> 19.8 ms (-48%), windows over the 100 ms budget 0.86% -> 0.27%,
  0 shadow mismatches, registry 1.6% LARGER at measurement time so the
  comparison is conservative.
* Per-session egress **verified on the deployed build**: mean tick
  6,406 -> 4,744 B (-25.9%). Note this is **less than the -36.9% the PR
  projected** from replayed ticks — the replay-based projection was optimistic
  against live conditions.
* Browser pipeline **verified**: `batch_delay` 168.1 -> 0.30 ms,
  `store_flush_delay` 175.1 -> 29.1 ms, `paint` 2.9 -> 0.66 ms; browser total
  352.1 -> 35.7 ms.
* Prod secret edited and verified; **st#1812 open**.

### Open / next
1. **Merge st#1812**, promote `dev -> main`, run `deploy-frankfurt`.
2. Verify inert (§4 step 3), then set `VITE_PULSE_PLANE=1` and redeploy.
3. Then `VITE_PULSE_ENC_DEFLATE=1`.
4. Later, separately: P2 (frontend only), then P4 (biggest efficiency win —
   88% of pod ingest is currently deserialised and discarded — but money-path
   and needs the two-stage producer/consumer deploy), then P3.

### Known-open, not blocking
* **T0->T9 end-to-end is still not cleanly measured.** The browser half is
  verified (352 -> 35.7 ms). The full e2e number is contaminated by a ~140 ms
  difference in network transit between the baseline and after sessions, so it
  is not comparable across them. Server-side is unchanged (`redis_hop` 18.4 ms,
  `delivery` 2.9 ms).
* Long-task attribution after the fixes is **directional only** — 76 tasks over
  7 minutes vs 2,002 before. Early signal: `render` p95 5,000 -> 205 ms, worst
  bucket now `app:event` at 650 ms (was 1,562), and `terminal-chart` is **zero**,
  confirming the chunk split removed a misattribution.
* A dead widget can still `markReady()` the chart singleton (pre-existing,
  found during the LoAF work, deliberately not folded into an observability PR).
* PostHog session replay is now measurable (`vendor-posthog-*` chunk name) but
  **has not been measured**. A zero on the `analytics` bucket previously meant
  "not measurable", not "innocent".

---

## 8. Corrections made during this programme

Recorded because each was believed and acted on before being checked:

1. **"`age_secs` causes a 100% row-identity miss"** — false. It is the sole
   cause of **6.3%** of unequal comparisons. The real dominant cause was
   `creator_stats`, a rebuilt object literal, at **75.5%**. Taking the original
   claim on trust would have shipped a fix ~8x smaller than the real one.
2. **"Staging Redis `maxmemory` has drifted — a loaded gun"** — false.
   `origin/dev` already carried `1536mb` / `3Gi`. The reading came from a stale
   branch checkout. No change was needed or made.
3. **"long-task p99 = 2005 ms"** — true as a number, misleading as a statistic.
   With n=33 and nearest-rank percentiles, p99 **is** the maximum: one task.
4. **"All 3 prod ws pods are on ONE node"** — wrong. Measured **2 + 1** across
   two nodes. The claim came from a staging report over-generalised to prod
   without checking.
5. **"`terminal-chart`: 261 tasks @ p95 3,750 ms"** — was **misattribution**.
   The LoAF bucket folds on chunk NAME, and the data layer had been swallowed
   into that chunk, so store/api/render work was billed to the chart. The only
   clean chart signal was `charting-library` (35 tasks, 1.7%).
6. **The `terminal-chart` CI guard was vacuous** — it asserted a
   `tradingview-chart-*.js` file was absent from `index.html`, but the
   regression it guards *folds that file into* `terminal-chart-*.js`, so it
   inspected zero files and passed. Rewritten to assert positively on a content
   marker.
