# LaserStream Region Failover — Design Proposal

**Date:** 2026-09-02
**Scope:** `st-indexerd` ingest path only (`crates/st-indexer/src/laser.rs`). No change to the tee, the WS planes, ClickHouse, or the trade path.
**Status:** **Proposal — nothing built.** Written against `main` @ `4a50521b`.
**Trigger:** the 2026-09-02 09:38 UTC Helius degradation (§1), which cost 28 minutes of dead feed and required two manual pod restarts to recover.
**Readable version:** https://claude.ai/code/artifact/92608e84-8ee3-44c4-b289-646cb65045f0

---

## 0. Summary

The ingest region is a static env var (`HELIUS_LASERSTREAM_REGION`) resolved once at
process boot. When the configured region degrades, recovery requires a human to
notice, patch a Kubernetes secret, and restart the pod — which is exactly what
happened on 2026-09-02.

The proposal is **not** a new failover subsystem. `supervise_laserstream()` is
already a supervisor loop built entirely around re-establishing a subscription;
the only value frozen across its iterations is the endpoint. This makes the
endpoint a per-attempt decision, exactly as the `SubscribeRequest` already is,
and adds the policy needed to choose safely.

Five phases, each independently shippable, starting with a shadow mode that
decides but does not act.

---

## 1. The incident this is designed against

2026-09-02, all times UTC. Timeline reconstructed from the ops alert store and
pod logs.

| Time | Event |
|---|---|
| 09:38:38 | `mainnet.helius-rpc.com` begins returning HTTP 500 + malformed bodies |
| 09:38:54 | `IndexerOracleStale` — SOL/USD oracle stale, **prod and staging** |
| 09:39:38 | `HeliusStreamSilent` (critical) — no data ingested >2m |
| 09:41:54 | `ClickHouseTableStaleTrades` — staging `pulse.trades` silent |
| 09:44:44 | `BotTradeFailureSpike` — bot trade failures rising |
| 09:45:44 | `BotLiveTradeFailureRatioHigh` — **100 % of live bot trades failing** |
| ~09:52 | Manual restart #1 (retry budget reset only) |
| ~10:02 | Manual secret patch `fra` → `pitt` + restart #2 |
| ~10:10 | Ingest resumes |

**Measured impact:**

| Metric | Value |
|---|---|
| Feed dead | ~28 min (`newest_new_age_s` peaked at 1662) |
| Live bot trades failing | 100 % |
| Worst single bot | 49 consecutive sell failures (`zamanibeta`) |
| Alerts firing at peak | 42 (12 critical) |
| Manual interventions | 2 pod restarts + 1 secret patch |

**What worked correctly and must not be broken:** the sell path failed *closed*.
`get_token_accounts` refused to return a partial inventory ("a partial inventory
is unsafe: it would mis-report a held token as 0 and trap the sell"), and
`released sell-intent claim after a not-landed swap` re-queued every position.
No corrupt state, no phantom zero balances. Any failover design must preserve
this: **a region change must never present partial data as complete.**

---

## 2. The failure was regional, not global

Measured 2026-09-02 during the incident, five trials per endpoint, plain HTTPS
HTTP/2 handshake against `https://laserstream-mainnet-<region>.helius-rpc.com`.

| Region | Location | Reachable | State |
|---|---|---|---|
| `ewr` | Newark, US-East | 2 / 5 | **Flapping** |
| `slc` | Salt Lake City, US-West | 3 / 5 | **Flapping** |
| `pitt` | Pittsburgh, US-East | 5 / 5 | Stable |
| `lax` | Los Angeles, US-West | 5 / 5 | Stable |
| `ams` | Amsterdam, EU-West | 5 / 5 | Stable |
| `fra` | Frankfurt, EU-Central | 5 / 5 | Stable |
| `lon` | London, EU-West | 5 / 5 | Stable |
| `tyo` | Tokyo | 5 / 5 | Stable |
| `sgp` | Singapore | 5 / 5 | Stable |
| `sg` | — | **DNS NXDOMAIN** | Does not exist (§6.2) |

Failures were TLS handshake aborts (`SSL_ERROR_SYSCALL`), not connection
refusals — consistent with servers being cycled behind the load balancer.

> **Measurement caveat, stated because it matters for §8.** These trials ran from
> a laptop in India, not from the GWC cluster. The stable/flapping split is
> server-side (a bad local path would degrade all endpoints equally), but the
> *ordering* by latency is not transferable. The candidate preference list must
> be built from probes taken **inside the pod**.

Six of nine regions were healthy throughout. Every minute of the outage was
avoidable.

---

## 3. The core insight: the engine already exists

`supervise_laserstream()` (`laser.rs:1382`) is already a supervisor loop. Its
existing properties, all of which failover needs and none of which need building:

- **It rebuilds on death.** `LaserstreamError::MaxReconnectAttempts` is caught and
  resubscribed in-process. It exists precisely because a provider restart used to
  kill the process (observed 4× in 7 days) and cost a full cold boot.
- **It calls `build_request()` every iteration, not once** — deliberately, so a
  reconnect never carries a stale filter set. The doc comment is explicit that a
  boot-time request would persist incorrectly.
- **Worker lanes survive resubscribes.** `spawn_ingest_lanes` is called once,
  outside the loop; queues persist, so a reconnect loses and re-orders nothing.
- **Backoff already exists**, with a healthy-run reset:
  `RESUBSCRIBE_BACKOFF_BASE` 1 s → `RESUBSCRIBE_BACKOFF_MAX` 30 s, reset when a
  run lasts ≥ `RESUBSCRIBE_HEALTHY_RUN` (120 s).
- **Gap recovery is already periodic, not boot-only.** `gap_heal` re-derives
  `chain tip − last_slot` from the durable watermark every 30 s; `chain_catchup`
  repairs in-RAM cards on the same cadence. The comment states the recovery path
  is identical to a restart, minus the cold boot.

**The one value frozen across iterations is the endpoint.** `HeliusConfig::from_env()`
resolves `HELIUS_LASERSTREAM_REGION` once; `laserstream_endpoint()` formats the
same host forever. A loop designed around change redials a dead host indefinitely.

**The change:** make the region a per-attempt input, symmetric with
`build_request`. `supervise_laserstream` takes `config: &HeliusConfig` today;
it should take something that can yield a *current* endpoint per iteration.

This is why the work is small. Everything after this is policy.

---

## 4. Inputs: three failure classes, not one

"Is the region up" only catches the loudest third of the problem.

| Class | What it looks like | Visible today? | Proposed trigger |
|---|---|---|---|
| **Hard** | dial fails, terminal error, TLS abort | **Yes** — reaches the loop | 2 consecutive failed dials |
| **Silent** | socket healthy, zero events arriving | **No** — no error is ever raised | `events_5s == 0` for 90 s |
| **Degraded** | events flow, lag climbing | **No** | `ingest_lag_ema_ms > 5000` for 5 m |
| **Flapping** | connects, dies inside the healthy-run window | Measured, then discarded | 3 sessions < 120 s in 10 m |

The **silent** class is the dangerous one: the supervisor waits forever because
nothing errors. Today's incident was a hard failure, which is the *easy* case.

**Every one of these signals already exists.** `events_5s`, `newest_new_age_s`,
`ingest_lag_ms` and `ingest_lag_ema_ms` are computed every 5 s for the
`ingest health` log line. Session duration is already measured as `lasted` and
passed to `next_backoff(current, run_lasted)`. Nothing new needs instrumenting —
**the signals need wiring to a decision instead of to a log line.**

---

## 5. Decision policy

```
                    failure signal            confirmed
   LIVE on R  ───────────────────────▶ SUSPECT ─────────▶ QUARANTINE R
                                          │
                                          │ signal clears
                                          ▼
                                      LIVE on R

                  pick next candidate         probe passes
   QUARANTINE R ─────────────────────▶ PREFLIGHT ────────────▶ LIVE on R'
                                          │
                                          │ probe fails
                                          ▼
                                    QUARANTINE R'
                                          │
                                          │ full pass over candidate list fails
                                          ▼
                                    GLOBAL OUTAGE
                                (stop rotating, slow backoff on home)
```

`SUSPECT` exists so a single blip does not cost a region change. `PREFLIGHT`
exists so a candidate is proven reachable before production traffic moves to it.
`GLOBAL OUTAGE` exists because 2026-09-02 began as a provider-wide failure —
rotating through nine regions during one burns credits and time for nothing.

### 5.1 Anti-flap rules (non-negotiable)

This is where naive failover makes an incident worse.

1. **Quarantine decays exponentially.** 60 s → 2 m → 5 m → 15 m ceiling. A region
   that fails on retry must not be reconsidered on the next tick.
2. **Stickiness beats homing.** Once healthy on a fallback, do **not** return home
   merely because home recovered. Require an independent probe to pass
   continuously for 10 minutes. An oscillating stream is worse than a
   suboptimal one.
3. **Rate-limit the mechanism itself.** Cap at 4 region changes/hour. On hitting
   the cap: stop, hold the current region, alert. A runaway failover loop is a
   bug, and the cap is what stops it becoming a bill (§6.1).
4. **Preflight before commit.** Cheap probe — DNS + TLS + gRPC handshake, or a
   minimal-filter subscription held briefly. Never a full venue-filter
   subscription.

---

## 6. Constraints that will bite

### 6.1 Failover must not replay

LaserStream is billed on **data transfer** and is already the largest line on the
Helius bill. Current cycle (2026-08-15 → 09-14), measured via the ops
`helius_usage` tool on 2026-09-02:

| Product | Credits | Share |
|---|---|---|
| **laserstreamGrpc** | **68,275,932** | **61 %** |
| rpc | 31,089,359 | 28 % |
| das | 11,070,710 | 10 % |
| enhancedApi + walletApi | 827,100 | <1 % |
| **Total used** | 111,263,101 / 200,000,000 | 55.6 % |

LaserStream data transfer this cycle: **9.12 TB**.

`build_replay_request(commitment, from_slot)` exists (`laser.rs:529`) and is
tempting for a clean handover. **Do not use it as the default failover path** —
replaying re-streams, and re-pays for, data already ingested.

**Instead:** start a live tail on the new region and let `gap_heal` close the hole
on its next 30 s sweep. That path is already proven — it is exactly what runs
after every pod restart today.

### 6.2 A dead region code is already in the rotation list

`laserstream-mainnet-sg.helius-rpc.com` **does not resolve** (NXDOMAIN, verified
2026-09-02). The working Singapore code is `sgp`.

But in `laser.rs`:

```rust
"sg" | "sgp" | "singapore" => "sg",              // normalize_region() → dead code
KNOWN_LASERSTREAM_REGIONS = [..., "sg"];         // region_is_known("sg") == true
```

So the normalizer maps the *working* input onto the *dead* code, and because
`sg` is in the known list, `region_is_known()` returns `true` and the
"unrecognized region" warning at `st-indexerd.rs:5960` never fires. Setting
Singapore today produces a silently dead stream with no warning.

**Latent today** (nobody has selected Singapore). **A guaranteed dead hop** the
moment rotation is automatic. Fix before anything else ships (Phase 1).

### 6.3 Correlated failure is not regional failure

When the provider itself is degraded — RPC 500s alongside stream errors, as on
2026-09-02 — every region fails and rotation accomplishes nothing except burning
the rate limit from §5.1.3. Detector: if a full pass over the candidate list
fails inside one cycle, declare `GLOBAL OUTAGE`, stop rotating, settle into slow
backoff on home. `HeliusStreamSilent` remains the backstop that pages a human;
it fired correctly on 2026-09-02 at 09:39:38, 60 s after ingest stopped.

---

## 7. Delivery: five phases

Each phase is independently shippable and independently revertible. Staging soak
before prod on every one, per the existing gate.

### Phase 1 — Correctness and preflight *(no behaviour change)*
- Fix `sg` → `sgp` in `normalize_region()` and `KNOWN_LASERSTREAM_REGIONS`.
- Replace the boot-time list-membership check with a real DNS + TLS probe of the
  resolved endpoint; fail loudly on a dead host instead of warning.
- Add `probe_region()` — the cheap reachability helper every later phase needs.

### Phase 2 — Shadow mode *(decides, does not act)*
- Build the health model (§4) and the region picker (§5) in full.
- Run on live signals; emit the decision as a metric and a log line. **Change nothing.**
- **Acceptance:** replay the 2026-09-02 incident against it and confirm it would
  have moved `fra` → `pitt` within 90 s.
- This phase is what earns the right to enable Phase 3.

### Phase 3 — Hard-failure failover *(first live automation)*
- Thread the region into `supervise_laserstream` as a per-attempt input (§3).
- Act on the unambiguous case only: dial failed → quarantine → preflight next
  candidate → move.
- Ships behind a `runtime_config` flag, **default off**.

### Phase 4 — Silent-stall watchdog *(catches the invisible case)*
- Wire `events_5s` to a data-plane watchdog that forces a resubscribe when a
  nominally healthy stream goes quiet.
- Add flap detection from the `lasted` value the loop already computes.
- Calibrate the 90 s threshold against a week of real `events_5s` history first (§10.2).

### Phase 5 — Lag migration + make-before-break *(optimisation)*
- Migrate on sustained `ingest_lag_ema_ms`, not only on failure.
- Then remove the gap entirely: open the new region, wait for its first event,
  **then** drop the old one. Costs seconds of double-stream; eliminates the
  outage window.

---

## 8. Control plane and observability

**Precedent to follow:** staging's `ST_INGEST_SOURCE=dynamic` already reads its
value from the `runtime_config` table via `st_db::repo_runtime_config::PgRuntimeConfigRepo`
(`st-indexerd.rs:1022–1040`). Region policy should use the same mechanism —
candidate list, thresholds and the enable flag all changeable without a deploy.

- **Break-glass stays.** `HELIUS_LASERSTREAM_ENDPOINT` already wins over the
  region in `laserstream_endpoint()` and must continue to. A human pinning a
  region by hand beats the automation, every time.
- **Order candidates by measurement, not guess.** Probe latency from inside the
  pod and rank empirically (see the §2 caveat).

**New metrics:**

| Metric | Type | Purpose |
|---|---|---|
| `indexer_laserstream_region` | gauge (labelled) | which region is live now |
| `indexer_region_failovers_total` | counter `(from, to, reason)` | rate + cause |
| `indexer_region_time_to_first_event_seconds` | histogram (by region) | preflight + handover quality |
| `indexer_region_quarantined` | gauge (by region) | current policy state |

**New alerts:**
- Off home region > 30 min — so a silent permanent failover cannot hide.
- Failover rate at the §5.1.3 cap — the runaway detector.
- `HeliusStreamSilent` unchanged. It works.

---

## 9. What this does not do

- Does not touch the tee, the WS planes, ClickHouse, or the trade path.
- Does not change RPC. `RPC_URL`, `HELIUS_RPC_URL` and `HELIUS_SENDER_URL` all
  still resolve to Helius with no fallback — that is a **separate** single point
  of failure, and on 2026-09-02 it is what broke bot sells. This document does
  not address it. It should be addressed.
- Does not add multi-region redundancy (§10.4), only failover.

---

## 10. Open decisions

### 10.1 Which region is home?
`fra` is co-located with the GWC cluster and is the natural default. **Production
is currently pinned to `pitt`** from the 2026-09-02 manual fix, while
`k8s/frankfurt/secrets/secrets.enc.yaml:63` still encrypts `fra` — so the next
`deploy-frankfurt.yml` run silently reverts it. **This drift needs resolving
regardless of this proposal**, and violates the repo convention that every
imperative change is mirrored into the manifests.

### 10.2 How aggressive should the silent-stall trigger be?
90 s of zero events is the proposal. Too tight and a quiet market reads as an
outage; too loose and it eats most of the window this work exists to remove.
Calibrate against real `events_5s` history before Phase 4.

### 10.3 Does the tee follow the region?
Staging consumes production's tee rather than its own subscription, so a prod
region change is invisible to it. That is probably correct, but should be a
deliberate answer rather than an accident.

### 10.4 Is failover the right layer at all?
The honest alternative: keep the region static and remove the coupling by running
**two permanent subscriptions** on different regions and deduplicating. Strictly
more robust, and roughly double a 68.3M-credit line item (§6.1) — not a rounding
error. Recommendation is to start with failover, but this should be rejected on
purpose rather than by omission.

---

## 11. Code reference index

| Symbol | Location | Role |
|---|---|---|
| `supervise_laserstream()` | `laser.rs:1382` | the supervisor loop — where failover lands |
| `run_stream_once()` | `laser.rs:1240` | single subscription attempt |
| `HeliusConfig` | `laser.rs:84` | holds api key + region; resolved once at boot |
| `HeliusConfig::laserstream_endpoint()` | `laser.rs:145` | formats the region into the host |
| `HeliusConfig::from_env()` | `laser.rs:111` | reads `HELIUS_LASERSTREAM_REGION` |
| `normalize_region()` | `laser.rs:52` | alias mapping — **contains the `sg` bug** |
| `KNOWN_LASERSTREAM_REGIONS` | `laser.rs:42` | typo-warning list — **contains `sg`** |
| `region_is_known()` | `laser.rs:75` | advisory check, never fatal |
| `build_replay_request()` | `laser.rs:529` | slot replay — **do not use as default (§6.1)** |
| `next_backoff()` | `laser.rs:1351` | already measures session health |
| `RESUBSCRIBE_BACKOFF_BASE/MAX/HEALTHY_RUN` | `laser.rs:1330–1336` | 1 s / 30 s / 120 s |
| `DEFAULT_LASERSTREAM_REGION` | `laser.rs:30` | `"ewr"` — note: measured 2/5 on 2026-09-02 |
| `PgRuntimeConfigRepo` | `st-indexerd.rs:1040` | dynamic-config precedent to follow |
| gap recovery | `gap_heal.rs`, `chain_catchup` | 30 s sweeps that make a live-tail handover safe |

> Note on `DEFAULT_LASERSTREAM_REGION`: the compiled-in default is `ewr`, which
> was one of the two degraded regions on 2026-09-02. A pod booting with the env
> var unset would have selected a flapping region. Worth revisiting in Phase 1.
