# Rev 5.1 — Final Report

2026-08-31. Everything done in the Rev 5.1 remediation cycle: what was broken, what was fixed, what
the staging benchmark measured before and after, what is still open, and what must happen before
Phase 5.

Companion documents (do not duplicate them, read them for depth):
- [realtime-ws-architecture.md](realtime-ws-architecture.md) — normative design (Rev 5 / 5.1)
- [rev5-architecture-review.md](rev5-architecture-review.md) — the independent adversarial review
- [rev5-1-architecture-decision.md](rev5-1-architecture-decision.md) — adjudication of that review + the R1–R12 plan
- [rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md) — the 2026-08-30 pre-fix evidence
- Raw data: `solana-terminal/bench/results/2026-08-31*/`

---

## 1. Executive summary

**The correctness defect is fixed and proven. Two of the three performance problems are fixed. One
turned out to be a CPU-sizing problem, not a code problem. One recommendation — my own — was wrong
and the measurement disproved it.**

| Goal | Result |
|---|---|
| Snapshot mismatch → 0 | ✅ **69 % → 0 %** |
| WS connection-burst ceiling | ✅ **500 clients OOMed → 1000 clients at 665 Mi** |
| Ring coverage | ✅ slow clients recover from the ring, never a snapshot |
| Publisher off the read plane | ✅ **but only with 3 cores** — it is a CPU trade, not free |
| Publisher fits a 100 ms window | ⚠️ **15 % still miss** (was 27.7 %) |
| Multi-pod validated | ❌ still unexercised |
| Browser T5→T9 measured | ❌ still blocked |

Nothing in the measured evidence requires an architecture change. Every defect fixed here lived
*inside* the Rev 5 contract.

---

## 2. What was wrong

| # | Problem | Class | Found by |
|---|---|---|---|
| 1 | **`null` in `cells` was overloaded** — the publisher emitted `Value::Null` both for "the value became null" and "the key was removed", while all three appliers **deleted** the key. Any `Option` field going `Some → None` broke `snapshot(N) == snapshot(N-1) + tick(N)` on exactly one card. | correctness (wire contract) | independent review |
| 2 | **The publisher ran on the indexer's only read worker.** `read = (cpus/4).clamp(1,…)` → 1 thread at both 2 and 7 cpus, shared with every `/pulse/*` HTTP read, while `compute_with_prev` blocked it ~80 ms per 100 ms window. | operational | independent review |
| 3 | **Publisher sampling was partly registry-coupled** — the About-to-Migrate accumulator built, gated and sorted a ~25 000-entry vector **twice per window** for a 60-card column. | performance | this cycle |
| 4 | **Two full copies of every ~360 kB snapshot** — one per session at `Message::Text(text.into())`, and a second on every ingest (`RelayFrame::new` did `Arc::from(&str)` on the Redis payload). | memory | review found one, this cycle found the second |
| 5 | **Ring coverage silently shrank.** `RING_MAX_LEN = 128` still carried a "4 ticks/s" comment; at the 10/s cadence it covered 12.8 s against measured client snapshot ages reaching 10.1 s. | resilience | this cycle |
| 6 | **The frontend was not a pure applier** — it discarded the server's authoritative `order` and re-sorted with its own comparator, plus its own age purge and row eviction. | ownership | independent review |
| 7 | **The publisher shadow never rebased**, so it measured *prevalence* (69 %) while the relay measured *incidence* (2.5 %) — the two could never agree, and the gap was misdiagnosed as an applier defect. | instrumentation | independent review |
| 8 | **The Rust and TypeScript appliers had no conformance test.** The `null` bug existed identically in both, and **both languages' test suites asserted the buggy behaviour** (`expect("phase" in a).toBe(false)`). | process | this cycle |

---

## 3. What was fixed

### P0 — `null` is a value, never a delete
Fixed **at the source, not in the wire format**: `project_card` is now **total** over
`BOARD_CARD_FIELDS` (a field the serializer omits materialises as `null`), so a card's key set can
never change between windows and "the key disappeared" is not a reachable state. `null` therefore
has exactly one meaning and all three appliers assign it. `diff_cells` documents this and
`debug_assert!`s on a non-total projection rather than silently encoding a removal. **No new wire
field, no new mechanism.**

**Shared conformance vectors** — `board-conformance.json`, one artifact with byte-identical copies
in both repos and a cross-repo identity check on each side. 11 cases: add, remove, move, cells, null
handling, duplicate tick, old tick, gap, epoch change, snapshot replacement, keepalive.
**Mutation-checked in both languages**: restoring delete-on-null fails 1 case in Rust and 3 in
TypeScript. Plus projection-totality, `apply(diff(A,B),A) == B` per transition, and a 250-tick churn
property test that flips `Option` fields while membership churns.

### P0 — publisher off the read plane
Its own single-worker runtime, built **only when the publisher starts**.
`st_indexer_board_runtime_workers` is read from inside `run_loop` via `Handle::current()`, so the
metric cannot drift from the wiring. Fencing, epoch/tick, acknowledged/ambiguous publish and board
ownership untouched.

### P1 — sampling cost
Gates now run inline during collection; both accumulators are trimmed to the page's top `n`.
Exactness argued from stable-sort tie preservation plus "ranked ≥ n in a subset ⇒ ranked ≥ n in any
superset", and pinned by equivalence tests against the unbounded page at n ∈ {1, 7, 60, 180, 1 000,
5 000}. Isolated bench at 500 k cards: `about_to_migrate` 66.17 → 33.94 ms, sample p50 86.78 →
52.32 ms.

### P1 — WS burst memory
`RelayFrame.raw` is now `bytes::Bytes` (UTF-8 by construction). Ingest takes the decoded Redis
`String` **by value** (O(1) buffer reuse); every send is a refcount bump. Verified by **pointer
identity across 32 real `write_loop` sockets** on a 360 kB snapshot — not by proxy. Queues, the
one-slot mailbox and delivery semantics unchanged. `GLIBC_TUNABLES` added to `st-ws-server` (it was
the only one of the three services without it).

### P1 — ring invariant
`RING_MAX_LEN` is now derived: `ring_len_for(max_tick_rate, RING_MAX_AGE, snapshot_every, margin)`
= **226** (was 128), with the invariant documented where the constants live and a test that fails if
a future cadence change shrinks the recovery window. New `ws_pulse_not_ready_reason{reason}`
distinguishes a genuine `unservable` outage from ordinary rewarming.

### P1 — server-authoritative order (frontend, plane mode only)
`flushColumn` splits into `serverOrder` (plane) / `clientRanked` (legacy, byte-for-byte unchanged).
Removed in plane mode: the `compare[col]` sort, the age purge, the `MAX_ROWS` eviction, the BC%
re-rank. Kept: the display-name filter and `DISPLAY_ROWS` slice (viewport policy, never reorders).
A dev/diag-gated `checkOrderDivergence` counter surfaces on `__trench().boardOrder`, so the claim
stops being an assumption.

### P2 — shadow rebases
Kept (review's "delete it" rejected — it is the only publisher-side detector). It now adopts the
checkpoint after recording a mismatch, exactly like the relay, so its rate is comparable instead of
measuring unrepaired prevalence forever.

---

## 4. Measured before → after

Staging, registry **572 945 → 583 295 cards** across the cycle (it grew ~2 % during the work, which
matters: the pre-fix regression was partly registry growth, not code).

### 4.1 Correctness — the headline

| | Pre-fix (24 h) | Rev 5.1 |
|---|---|---|
| Shadow checks | 8 461 | 441 + 116 + 62 across three builds/windows |
| **Mismatches** | **5 801 (69 %)** | **0 (0 %)** |
| Reason breakdown | 100 % `card_cells` | — |
| Relay `snapshot_mismatch` | present | **0** |
| Tick gaps / duplicates | — | **0 across 3.15 M applied ticks** |

### 4.2 Publisher

| | Pre-fix, 2 cores | Rev 5.1, 2 cores | **Rev 5.1, 3 cores** | Rev 5.1, 3 cores @ 250 ms |
|---|---|---|---|---|
| Window p50 | 83 ms | 92 ms | **79 ms** | 81 ms |
| Window p95 | 269 ms | 250 ms | **207 ms** | 218 ms |
| Window p99 | 477 ms | 468 ms | **250 ms** | 248 ms |
| **Windows > 100 ms** | 27.7 % | 40.5 % | **15.0 %** | 20.9 % |
| Sample mean | 79.9 ms | 93.9 ms | **75.4 ms** | 75.2 ms |
| Publish stage mean | 17.9 ms | 17.2 ms | **4.2 ms** | 3.6 ms |
| Read plane `candle_read` p95 | 217 ms | 1000 ms (saturated) | 383 ms | **111 ms** |
| Tick bytes mean | 5.7 kB | 6.1 kB | 7.2 kB | 12.5 kB |

### 4.3 Client ladder (in-cluster, no tunnel)

| clients | applied ticks | gaps | dups | p50 / p95 | st-ws peak | before |
|---|---|---|---|---|---|---|
| 100 | 161 235 | 0 | 0 | 11 / 32 ms | 294 Mi | ok |
| **500** | 786 638 | 0 | 0 | 37 / 146 ms | 547 Mi | **OOMKilled ×2** |
| **1000** | 2 165 348 | 0 | 0 | 185 / 889 ms | **665 Mi of 1 Gi** | never reached |
| 2000 | — | — | — | — | — | load generator OOMed (not st-ws) |

**1 620 / 1 620 connections successful, 0 reconnects, 0 foreign-epoch.**

### 4.4 Slow client and recovery

| | 2026-08-30 | Rev 5.1 |
|---|---|---|
| Stalls / recovered | 9 / 9 | **15 / 12 measured, 0 unrecovered** |
| Recovery path | 6 ticks, 3 snapshot | **12 ticks, 0 snapshot** |
| Recovery p50 / p95 | 63 / 586 ms | **45.7 / 143.7 ms** |

The ring fix is what moved recovery off the snapshot path entirely.

### 4.5 Per-hop latency (300–1000 clients)

Redis hop p50 2.3 ms / p95 24–45 ms · relay apply p50 1.0–2.1 ms · relay→send p50 0.9–2.3 ms ·
ws→client p50 0.9–12.9 ms. Fan-out stayed **0.3 ms flat from 10 to 300 sessions**.

---

## 5. Two recommendations the measurement disproved

**R3 — "revert the window to 250 ms" (mine) was wrong.** The review called 100 ms a tuning error;
I agreed and made it a P0 stopgap. Measured side by side on equal hardware, 250 ms is **worse** on
the stated target (20.9 % vs 15.0 % of windows over 100 ms) because the cost is the *sample*
(~75 ms either way), not the frequency — fewer, fatter windows each take longer. It buys a calmer
read plane (383 → 111 ms p95) and costs 74 % bigger ticks and ~75 ms more board latency.
**Keep 100 ms.** The lever that actually mattered was CPU: 2 → 3 cores took 40.5 % → 15.0 %.

**The review's "migrated column scans the whole index" was wrong.** `page_migrated_served` receives
`cap = index_len`, but the scan is a **lazy** chain ending in `.take(n)`: it stops at the 60th
survivor and costs **0.077 ms at 500 k cards**. I repeated the claim without following the iterator.
No anchored-migrated index was built — it would have been an index maintained across ten write sites
to speed up a 77 µs read. *A cap is not a cost.*

---

## 6. What is still open

| # | Item | Why it matters | Blocked on |
|---|---|---|---|
| 1 | **15 % of windows still exceed 100 ms** | the stated target is unmet; sample is ~75 ms of a 100 ms budget | a cheaper sample (a bounded early exit needs the index key trusted as rank — see §7 of the decision doc) |
| 2 | **Multi-pod never exercised** | cross-pod cursor semantics and client migration are entirely unproven | `sessionAffinity: ClientIP` + a single generator pod pinned all 1000 clients to one relay; needs multiple generator pods |
| 3 | **Browser T5→T9 unmeasured** | the only place Rev 5 could be worse than legacy and nobody would know | a staging test account (Privy login wall blocks headless) |
| 4 | **Latency degrades under load** | p95 32 → 146 → 889 ms at 100 / 500 / 1000 clients | not diagnosed; likely fan-out serialisation, needs profiling |
| 5 | **Indexer restart / era takeover (H)** | most intricate logic in the system, zero live evidence | approval + a scheduled window |
| 6 | **Churn replay (B/C)** | the diff/apply round trip is only stressed by board churn | approval (takes over the staging board) |
| 7 | **Facts path** | `st_api_order_fact_*` has no live samples | one real staging order |
| 8 | **jemalloc heap profile** | live heap vs allocator retention still not separated | a one-off `--features jemalloc` image |
| 9 | **`registry:snapshot` will refill Redis** | 744 MB, no TTL, grows with the registry; it silently killed the board plane once | needs a TTL/trim or to move out of Redis |
| 10 | **Relay never retries a rejected SUBSCRIBE** | it logged "connected" and sat dead for hours | own ticket; `ws_pulse_not_ready_reason{no_board}` now makes it alertable |
| 11 | **`prometheusSpec.metricRelabelings` is not a valid chart key** | an intended drop never took effect — 2 920 stale series | own ticket |

---

## 7. Errors made in this cycle

Recorded because they cost real time and would repeat.

1. **Reported results from the wrong build.** A `dev` deploy overwrote my branch build 14 minutes
   after I deployed it; I verified the image immediately after deploying but not again before
   reading metrics. Two claims ("mismatch 0 %", "read plane 4× better") were withdrawn and
   re-measured.
2. **Nearly misattributed a pre-existing outage to my own change.** The relay went silent right
   after my deploy — it was staging Redis at `maxmemory` with `noeviction`, rejecting `SUBSCRIBE`.
   The pre-fix build had zero `ws_pulse_frames_total` series too, which is what settled it.
3. **`kubectl apply` of whole manifests reset the deployed image** from a pinned SHA to the floating
   `:staging` tag. Caught via the `runtime_workers` marker; fixed with `kubectl set image`. Resource
   changes should use `patch`/`set resources`.
4. **Ran a "multi-pod" test that was not multi-pod.** One generator pod + `ClientIP` affinity =
   every client on one relay. The memory trace (665 Mi vs 27 Mi) is what exposed it.
5. **Changed two variables at once** (shared buffers *and* `GLIBC_TUNABLES`) in the memory fix, so
   the first ambiguous result could not be attributed.
6. **Statistically powerless counter-evidence.** "0 null cells in 29 596 values" came from a 23 s
   window where the expected count was 0.06 — used to argue against the very hypothesis that turned
   out correct.

---

## 8. Deliverables

| PR / branch | Repo | State |
|---|---|---|
| **#1744** `anand/rev5-1-integration` | solana-terminal | open — the Rev 5.1 backend fixes |
| **#2911** `feat/rev5-1-p0-correctness` | trenchers_fe | **merged** |
| **#1755** `anand/staging-redis-headroom` | solana-terminal | open — Redis 1536mb/3Gi |
| `anand/staging-rev51-capacity` | solana-terminal | pushed, **applied to staging**, no PR yet |
| `anand/staging-prometheus` | solana-terminal | pushed; ServiceMonitors **applied**, helm upgrade **not** run |

**Staging is currently running:** Rev 5.1 (`2286bc82`), st-indexerd 3 cores, st-ws-server 2 × 1 Gi,
Redis 1.5 G maxmemory, Prometheus scraping both relay pods.
**`ST_BOARD_WINDOW_MS=250` is still set from the R3 experiment and should be reverted to 100 ms** —
the data says 100 ms is the better default.

**Production is untouched**: it carries the Rev 5 code with every flag OFF, and it still has the
buggy applier (`895fcd88`). **Production must not enable `WS_PULSE_PLANE` / `ST_BOARD_PUBLISH`
until #1744 lands**, or it would immediately reproduce the divergence fixed here.

---

## 9. Phase 5 gate

**Not yet.** Conditions, in order:

1. #1744 reviewed (Greptile 5/5) and merged.
2. **Mismatch = 0 across a full staging day**, now genuinely evaluable since Prometheus retains
   staging. Write the gate as `sum(increase(...[24h])) or vector(0)` and separately assert
   `snapshot_verified > 0` — a bare `== 0` returns *no data*, not pass.
3. **Multi-pod exercised**, including a client migrating between relays.
4. **Scenario H** (indexer restart / era takeover) run and passed.
5. **Browser T5→T9 measured** — no continuity claim currently covers the TypeScript applier.
6. One staging order to exercise the facts path.
7. A production canary for a full peak day with structural drops = 0.

The decisive argument remains: in plane mode the frontend has **no HTTP reconcile path**. Legacy is
the only safety net for the product's primary screen, and items 3–5 are still unproven.

---

---

## 11. Addendum — post-merge verification (2026-09-01)

**Everything merged.** `dev` head `cb0e7523`; every fix commit verified present:
null sentinel, WS `Bytes`+ring, publisher runtime + R4 sampling, H1 sampling, the WS O(N²) fix,
replay instrumentation, and the `st-bench` test fix. Staging runs the merged build with the capacity
that #1770 made permanent (indexer 3 cores, st-ws 1 Gi x 2 replicas) and all fixes confirmed live
(`board_runtime_workers=1`, ring 116 entries, relay `ready`, **shadow mismatch 0**).

### Sampling speedup — verified, not taken on trust
The hardening numbers were first measured on a box under load 35-45, and an independent run of mine
**contradicted** them. Re-measured with interleaved before/after rounds on a quiet machine (load 5.3):

| round | `about_to_migrate` | whole-sample p50 |
|---|---|---|
| 1 | 58.9 -> 31.7 ms | 65.6 -> 50.7 ms |
| 2 | 50.6 -> 25.2 ms | 61.8 -> 42.1 ms |
| 3 | 40.0 -> 27.3 ms | 56.8 -> 44.3 ms |
| **mean** | **49.9 -> 28.1 ms (-44 %)** | **61.4 -> 45.7 ms (-26 %)** |

The AFTER arm won every round; the claimed -38 % holds and was conservative. My contradicting figure
was load I was generating myself (leaked `scrape-staging.sh` loops shelling out to `kubectl` every
cycle) - a reminder that a benchmark on a shared box is a measurement of the box.

### The second measurement lesson of this cycle
The first was §5 (250 ms measured worse than 100 ms, disproving my own recommendation). The second is
sharper: **`delivery` and `send_queue_wait` are survivorship-biased** - recorded only on the live
path, so a session that falls behind is counted in neither. I read those histograms as "the relay is
innocent" while an O(N**2) `sessions_behind` scan was actively degrading it. A metric that excludes
the failing population cannot exonerate the system.

### Two PRs merged below the bar
**#1744 and #1769 merged at Greptile 4/5 with one unresolved P2 each** - the same finding, and a
correct one: shared `st-common` wire semantics changed without updating
`docs/architecture/st-common.md`. Per CLAUDE.md that requires a follow-up, opened as **#1772**
(docs-only): the cells `null` contract, why the overloading broke the central invariant, how
`project_card` totality removes the ambiguity at the source, and the replay-vs-live rule.

### Still open after the merge
Unchanged from §6: the 100 ms target is **not met** (15 % -> ~10-13 % projected); staging's p50
growth at 500-1000 clients is unexplained and does not reproduce in-process; multi-pod is still
unexercised (`sessionAffinity: ClientIP` pins a single-pod load generator to one relay); browser
T5->T9 needs a test account; H / B / C / facts / jemalloc need approval; `registry:snapshot` will
refill Redis again. **Phase 5 remains gated.**

---

## Source of Truth

- **Architecture:** `architect/realtime-ws-architecture.md`
- **Decision + plan:** `architect/rev5-1-architecture-decision.md`
- **Raw benchmark data:** `solana-terminal/bench/results/2026-08-31*/`
