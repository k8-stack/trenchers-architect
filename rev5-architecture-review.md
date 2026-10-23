# Rev 5 Realtime Architecture — Independent Adversarial Review

> Independent review of Rev 5 as **built**, not as designed. 2026-08-31.
> Normative design: [realtime-ws-architecture.md](realtime-ws-architecture.md) (rev 5 / 5.1).
> Evidence under review: [rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md)
> and `solana-terminal/bench/results/2026-08-30-REPORT.md`.
>
> **Method.** Read the evidence document first, then verified every load-bearing conclusion against
> source: `board_publisher.rs` (4 181 lines), `board_contract.rs`, `board_obs.rs`, `pulse_relay.rs`
> (2 314), `pulse_route.rs` (1 447), `redis_bridge.rs`, `registry/mod.rs` page functions,
> `runtime.rs`, `bin/st-indexerd.rs`, `trenchers_fe` `pulse-board.ts` / `pulse-plane-client.ts` /
> `pulse-worker.ts` / `trenches-store.ts`; the k8s manifests for `st-ws-server` / `st-indexerd` /
> `services.yaml`; the raw per-scenario `.prom` scrapes; and live `franktrench-production`
> Prometheus. No code was modified. Staging's API server was unreachable from this session, so
> every staging number below is the benchmark's own artifact, not a fresh query.
>
> **Evidence tags:** **PROVEN** (read in code, deterministic) · **MEASURED** (staging/prod number)
> · **LIKELY** (strong inference, not confirmed) · **UNPROVEN** (claimed, no evidence either way)
> · **RISK** (plausible failure, not yet observed) · **ARCHITECTURAL FLAW** (the design, not the build).

---

## 1. Executive Verdict

# **B — KEEP REV 5 + SPECIFIC ARCHITECTURAL CHANGES**
## **Phase 5 legacy removal: NO — only after the conditions in §20.**

The core model is right, and I would design it approximately this way from a clean sheet. Every
measured defect lives **inside** the contract, not in the contract itself. Throwing it away would
discard the only realtime design in this codebase that can *detect its own divergence*.

But this review does not validate the evidence document. **Three of its conclusions are wrong**, the
single most-cited defect had an undiagnosed root cause, and the highest-leverage fix is an
environment variable that reverses a "performance" PR.

| # | Finding | Class | Tag |
|---|---|---|---|
| **F1** | **`card_cells` root cause found.** `null` in `cells` is overloaded: the publisher means *"the value is now null"*, both appliers mean *"delete the key"*. | implementation bug (wire contract) | **PROVEN** |
| **F2** | **The 26.5 % vs 2.5 % shadow gap is not an applier defect** — it is repair policy. The relay rebases, the shadow never does. Next-work item #1 chases a non-bug. | misdiagnosis | **PROVEN** |
| **F3** | **The 100 ms window is a net loss.** It caused the publisher-target miss and half the memory ceiling, and buys latency that is invisible behind 300 ms of browser coalescing. | tuning error | **MEASURED** |
| **F4** | **The publisher runs ~80 ms of blocking CPU per 100 ms on the indexer's *single* read worker thread**, shared with all `/pulse/*` HTTP. | operational + scaling | **PROVEN + MEASURED** |
| **F5** | **The frontend is not a pure applier** — it discards the server order and re-sorts with its own comparator. P0-1 was relocated, not eliminated. | ARCHITECTURAL FLAW | **PROVEN** |
| **F6** | **One diverged card triggers a full 360 kB snapshot to *every* session.** Repair granularity is all-or-nothing; this is also the OOM mechanism. | ARCHITECTURAL FLAW | **PROVEN** |
| **F7** | **The 500-client OOM is probably allocator retention, not an architectural ceiling.** No `GLIBC_TUNABLES` on `st-ws-server`; limit sized for legacy; no heap profile. | benchmark over-claim | **LIKELY** |
| **F8** | **No HTTP fallback in plane mode**, on a brand-new second WebSocket whose Cloudflare behaviour is still `ASSUMPTION`. | RISK | **RISK** |
| **F9** | **Multi-pod was never exercised.** `st_indexer_board_subscribers = 1` in every scenario. | missing validation | **PROVEN (report §5)** |

**Overall architectural score: 6.5 / 10 — a sound architecture with incomplete engineering.**

---

## 2. What was verified, and what could not be

| Area | Verified how | Confidence |
|---|---|---|
| Publisher clock, fencing, diff/snapshot algebra | full read of `board_publisher.rs` + its 40 unit tests | high |
| Wire contract + normative applier | full read of `board_contract.rs`, both consumers | high |
| Relay state machine, ring, catch-up, fan-out | full read of `pulse_relay.rs` + tests | high |
| `/pulse` session lifecycle, auth, caps, writer loop | full read of `pulse_route.rs` | high |
| Browser worker → board model → store → React | full read of the four FE files | high |
| Publisher cost model | `registry/mod.rs` page functions + `runtime.rs` thread split + benchmark stage split | high |
| Memory model | code + manifests + benchmark scrapes; **no heap profile exists** | medium |
| Multi-pod / era takeover / churn replay / browser e2e | **not run by the benchmark, not testable here** | none |
| Live staging state | staging API server unreachable from this session | none |

---

## 3. Invariant Audit

For each invariant Rev 5 claims: is it true, is it enforced by code, is it tested, is it proven on staging, and can a realistic failure violate it?

| Invariant | True? | Enforced? | Tested? | Staging? | Violable? |
|---|---|---|---|---|---|
| `snapshot(N) == state(N)` | **Yes, by construction** — the checkpoint renders from `self.published`, never a fresh sample (`board_publisher.rs:1094`) | yes | yes | yes | no |
| `snapshot(N) == snapshot(N-1) + tick(N)` | **NO** — `diff` and `apply` are not inverses | no | test exists but **cannot fail** (asserts the emit side only) | **2.5 % failure** | §4 |
| Tick contiguity; no publisher-originated gap | Yes — the tick advances only after an acknowledged publish; an ambiguous publish burns the number and forces a checkpoint | yes | yes | 0 gaps / >700 k | no |
| Epoch fencing (Lua `GET lock == id` then `PUBLISH`) | Yes; wall-clock fallback terms never publish | yes | yes | **never exercised** | RISK |
| Era-takeover rule (lower epoch after 5 s silence) | Yes, normative + shared by all consumers | yes | yes | **never exercised (H not run)** | RISK |
| Snapshot adoption gates (`ready`, shrink guard, bounds) | Yes | yes | yes | partial | no |
| Exactly one recovery mechanism per failure | **Yes** — every path funnels through `catch_up()` inside one `select!` writer loop, so they cannot race | yes | yes | yes (E, G) | no |
| `(epoch, tick)` names a board state | **NO across pods** — self-healing relays hold different content at the same clock | no | no | untested (1 pod) | §12 |
| Authoritative board ownership | **Backend yes, browser no** | no | no | no | §13 |
| User / bot isolation | Delivery yes; **trust boundary unchanged** | filter code | probes | probes only | §14 |
| Facts are durable before push | **No** under DB failure (`fact_id: None` fallback) | partial | — | no samples | §14 |

The two bold rows are the substance of this review. Everything else holds.

---

## 4. The P1 `card_cells` Mismatch — Root Cause

> **Verdict: (A) a simple implementation bug, with a specification component.**
> It is **not** an architectural race and **not** a flaw in the snapshot/tick model.

### 4.1 Where it cannot come from

The evidence document asks whether the publisher samples atomically, whether board state can change
between reads, whether page ordering can shift during sampling. **These are the wrong questions.**

`run_window` samples the board **once** (`compute_with_prev`), publishes `diff(published, current)`,
then sets `published = current`, and renders the checkpoint **from `published`**
(`board_publisher.rs:1094`, and the module doc at line 21: *"rendered from the published state, never
from a fresh sample"*). The snapshot and the tick sequence therefore describe the **same object** by
construction. There is no read-tearing window, no page-order race, no sampling atomicity gap.

So the invariant that actually fails is the algebraic one:

```
snapshot(N-1) + tick(N)  ==  snapshot(N)      ⟺      apply(diff(a, b)) applied to a  ==  b
```

`diff` and `apply` must be inverses. **They are not.**

### 4.2 The bug — PROVEN

**Publisher side** — `st-common/src/board_contract.rs:87-103`:

```rust
pub fn diff_cells(prev: &Value, next: &Value) -> Option<Map<String, Value>> {
    ...
    for (k, v) in n {
        if p.get(k) != Some(v) {
            out.insert(k.clone(), v.clone());     // ← emits Value::Null when the value BECAME null
        }
    }
    for k in p.keys() {
        if !n.contains_key(k) {
            out.insert(k.clone(), Value::Null);   // ← ALSO emits null to mean "key removed"
        }
    }
    ...
}
```

**Consumer side** — `st-common/src/board_contract.rs:365-372` (the normative applier, compiled into
the relay *and* the publisher shadow):

```rust
for (k, v) in cells {
    if v.is_null() {
        obj.remove(k);                            // ← null means DELETE
    } else {
        obj.insert(k.clone(), v.clone());
    }
}
```

**Browser side** — `trenchers_fe/src/lib/pulse-board.ts:199` — identical:

```ts
if (v === null) delete merged[k];
```

### 4.3 Why this fires constantly on real cards

`TokenState` (`registry/mod.rs:1274-2875`) contains **exactly one** `skip_serializing_if` in the
whole 1 600-line struct — `also_on`, and `also_on` is **not** in `BOARD_CARD_FIELDS`.

Every other `Option<T>` serialises as an **explicit JSON `null`** when `None`. The board projection
allow-list is full of them:

`dex_paid` · `price_usd` · `last_trade_at` · `image_url` · `description` · `twitter` · `website` ·
`telegram` · `twitter_followers` · `twitter_following` · `lp_burned` · `creator_funded_by` ·
`creator_wallet_age_secs` · `creator_first_funded_at` · `creator_sol_balance_lamports` ·
`creator_stats` … and the code comments that **NaN floats also become `null`**.

Therefore:

1. A projected card's **key set is constant**. The "removed field" branch is unreachable in practice.
2. Every `null` in `cells` means *"this field's value is now null"* — never *"this key is gone"*.
3. The appliers **delete** the key.
4. The snapshot still carries `"field": null`.
5. `classify_mismatch` compares `serde_json::Value`s: `{"dex_paid": null}` ≠ `{}` →
   **`CardCells`, exactly one card.**

### 4.4 It reproduces every observed symptom, with no residue

| Observed | Explained by |
|---|---|
| 100 % `card_cells`, 0 missing/unexpected/ordering | only cell bodies diverge; membership and order are untouched |
| exactly **one** card per mismatch (`cells=1`) | one `Some → None` transition per event |
| membership 60/60 and order identical | the diff's add/remove/move path is correct |
| **both** ends see it (relay and shadow) | it is emitted by the publisher, applied identically everywhere |
| the same mints recur (`DeZvifvF…` ×11 over 3 h) | `dex_paid` is documented to go `Some(true) → None` when a proof *"ages out"*; `twitter_followers` resets across X-stats worker sweeps |
| in `new` or `migrated`, never `final_stretch` | those columns carry the enrichment fields that flip |
| the divergence persists until a snapshot rebase | nothing else repairs a deleted key |

### 4.5 The document's counter-evidence is not counter-evidence

> *"0 null cells in 29 596 sampled cell values"*

This is an **over-strong conclusion**. The mismatch rate is ~1 event per 400 s; over the same window
there are millions of cell values. A 29 596-value sample is roughly four orders of magnitude too
small. Critically, **a null cell is the *cause* of the mismatch**, and the two were treated as
independent observations.

### 4.6 The shadow is not broken — F2

`shadow_check` (`board_publisher.rs:830`) **compares and never rebases**; `shadow_adopt` runs only
when the shadow is `None`. The relay's `on_snapshot` **does** rebase (`replace_board`,
`pulse_relay.rs:839`). Same applier, opposite repair policy:

- **Relay rate = fresh divergence events** (it heals every checkpoint) → 2.5 %
- **Shadow rate = cumulative persistence** (it never heals) → 26.5 %

They can never be equal by construction. **Next-required-work item #1 in the evidence document is
chasing a non-bug**, and item #2's premise (*"root cause not yet identified"*) is now resolved.

### 4.7 The fix

1. Appliers **never delete on `null`** — just set it. The projection has a fixed schema, so key
   removal is not a real operation.
2. If removal is ever needed for schema evolution, encode it explicitly (`{"__unset": ["k"]}`).
3. **Add the missing test**: a property test `apply_tick(diff(a,b)) on a == b` over generated cards
   containing nulls, wired as a merge gate. The existing test
   (`diff_cells_reports_changed_and_removed_fields_only`) only asserts what `diff_cells` *emits* and
   **cannot fail on this bug**. That gap is the real process defect.

---

## 5. The 100 ms Publisher Window — a Net Loss

> **The target is wrong, and P1 (st#1698) made the system worse on three axes to chase it.**

| | 250 ms (arch §8.2 as designed) | 100 ms (P1 default, shipped) |
|---|---|---|
| Publisher CPU | ~0.35 core | **~0.85 core, ~80 % of the sole read thread** |
| Per-session bytes | ~25–35 kB/s (projected from measured tick size) | **52–66 kB/s** (MEASURED) |
| Design's own target (§8.2) | *"typical 5–10 kB/s, worst ~30 kB/s"* | **6–10× over target** |
| Windows > target | — | **21.3 % (A), 22.2 % cumulative**, p95 224.7 ms |
| Added board latency | +150 ms vs 100 ms | — |

**The latency it buys is invisible.** The browser adds a 100 ms worker coalescer
(`pulse-plane-client.ts:111 DEFAULT_FLUSH_MS = 100`) *plus* a 200 ms store coalescer
(`trenches-store.ts:146 TRENCHES_FLUSH_MS = 200`, `:434`), and the store flush can additionally be
**held** by `runWhenRouteSettled` during navigation. Mean added client-side delay ≈ 150 ms, worst
case ≥ 300 ms. Shaving 75 ms of *mean* server latency behind that is not perceivable.

**Reverting `ST_BOARD_WINDOW_MS` to 250 ms requires zero code** and simultaneously:
fixes the window-compliance miss, halves per-session bandwidth, and frees ~0.5 core of the indexer's
read plane. It should happen **before** any optimisation work on the page functions.

---

## 6. Publisher Cost — an O(index) Sample on a Single Thread

### 6.1 Why `sample` is 79 ms — PROVEN

- `page_migrated_served` → `migrated_scan_cap(len, filtered=false, require_anchored=true)` →
  `filter_scan_cap(len, true)` → **`index_len`** (`registry/mod.rs:9472-9492`).
  **The migrated column scans the entire migrated index, unbounded, 10× per second.**
- `page_about_to_migrate_in_sources` **eagerly `collect()`s** up to `FILTER_SCAN_CAP = 30_000`
  cloned mint `String`s *before* any filtering (`registry/mod.rs:9766-9771`) — ~300 k String
  allocations/second at 10 Hz.

So the sample is **O(index) per window**, and the index grows with the registry (535 988 cards at
test time). This is a genuine scaling property, not a profiling gap: it will not be fixed by
tightening loops.

### 6.2 The finding the evidence document misses — F4

The publisher is spawned on `read_rt` (`bin/st-indexerd.rs:6609`), and
`split_worker_threads` (`runtime.rs:147`) gives:

```
read = (cpus / 4).clamp(1, MAX_READ_THREADS)
```

- staging: 2 cpus → **1 read worker**
- production: 7 cpus → **1 read worker**

`compute_with_prev` is **synchronous**, not `spawn_blocking`. So the board publisher occupies
~80 % (p50 79 ms) to >100 % (p95 209 ms) of the indexer's **entire read plane**, which also serves
every `/pulse/*` HTTP hydrate and terminal read.

Production headroom is real but in the wrong place: `st-indexerd` measured **3.57 of 7 cores** on
2026-08-31 — that headroom is on the *ingest* runtime, not where the publisher runs.

> **RISK.** Turning `ST_BOARD_PUBLISH=1` in production consumes most of the indexer's only read
> worker thread, on a pod that already restarts ~13×/week. This is not stated anywhere in the
> evidence document.

---

## 7. Payload and Snapshot Amplification

Measured **52–66 kB/s** per session vs legacy **107 kB/s** is a real ~2× win. Against the
architecture's own §8.2 estimate of 5–10 kB/s it is a **6–10× miss**, which the evidence document
does not acknowledge.

The tick *representation* is sound — a net diff of a bounded 180-card board is the right unit. The
bytes come from **breadth**, not encoding: 180 cards × ~60 fields, and the churn-heavy numerics
(price, volume, tx counts) change on most cards in most windows.

### 7.1 Snapshot-per-reconnect is fine. Snapshot-per-*mismatch* is not — F6

`pulse_relay.rs:900-922`: on a snapshot mismatch, `replace_board` bumps `generation`, clears the
ring, and `mark_all_behind()` marks **every** session. Each session's next `catch_up` sees
`served != gen` and falls through to `CatchUp::Snapshot`.

**One diverged card ⇒ a 360 kB full-state push to every connected session.** At the observed 2.5 %
checkpoint rate that is a fleet-wide snapshot storm roughly every 400 s:

| sessions | bytes per storm | amortised |
|---|---|---|
| 300 | 108 MB | ~270 kB/s |
| 1 000 | 360 MB | ~0.9 MB/s |
| 10 000 | **3.6 GB** | ~9 MB/s **plus the burst** |

And `send_text` does `Message::Text(text.into())` — a **per-session copy** of the 360 kB string
(`pulse_route.rs:460-463`), so the storm is also the memory event.

> **The P1 mismatch bug and the P1 memory ceiling are the same incident.**

This remains an **ARCHITECTURAL FLAW** independent of F1: repair granularity is all-or-nothing.
Even with the null bug fixed, any future divergence — or any Redis blip that gaps the relay — costs
a full-fleet retransmission.

---

## 8. WS Memory and Scaling

### 8.1 The OOM conclusion is too strong — F7 (**LIKELY**, not proven)

1. Staging `st-ws-server` is `requests: 64Mi / limits: 256Mi`, with the comment
   **`# real use ~8-19Mi`** (`k8s/staging/apps/st-ws-server.yaml:54`) — sized for the legacy service
   and never revisited for Rev 5.
2. `st-ws-server` has **no `GLIBC_TUNABLES`**, while `st-api` and `st-indexerd` both do — added
   specifically because this codebase has already been bitten twice by the glibc arena retention
   ratchet (RSS pinned ~1 GiB against ~100 MiB live). A connect burst allocating 25 × 360 kB/s of
   short-lived strings across many arenas is the textbook trigger.
3. **No jemalloc profile was taken** (the document admits this), so live heap was never separated
   from allocator retention.

### 8.2 What the measurements actually support

- **0.45 MiB/session steady is entirely reasonable**: one cursor, one flag, one 1-slot channel,
  `Arc`-shared frames.
- **`Arc<RelayFrame>` fan-out genuinely is sufficient** — 0.3 ms flat from 10 to 300 sessions is the
  strongest single result in the whole benchmark.
- The multiplication is **transient**, in the per-session `Message::Text` copies plus tungstenite
  write buffers, and is bounded by **concurrent connects**, not session count.
- Projection: prod's 1 GiB limit supports ~2 000 steady sessions/pod before burst headroom. 10 k
  across 3–5 pods needs 2–4 GiB/pod. **That is a sizing answer, not a redesign answer.**

### 8.3 A real defect: admission control does not protect memory

`DEFAULT_MAX_SESSIONS = 4096` (`pulse_relay.rs:101`). At 0.45 MiB that is **1.8 GiB — above the
prod 1 GiB limit**. The pod OOMs before it refuses a session. And architecture §18 required per-IP
and per-user connection caps: **not implemented**. A single client can open 4 096 pulse sockets.

> **Perspective.** Production peak concurrency today is **15 connections** (measured,
> `sum(ws_active_connections)`, 2026-08-31). Session scaling is not the near-term binding
> constraint; indexer read-thread contention and correctness are.

---

## 9. Redis

> **Pub/Sub is the right transport. There is no evidence for changing it, and I am not recommending
> Kafka, NATS or Streams.**

| Property | Assessment |
|---|---|
| Delivery semantics | at-most-once, per-connection ordered. The design never assumes otherwise; every loss mode is detected by tick contiguity and repaired by a checkpoint. |
| Measured reliability | 19 570 publishes, **0** timeout / io / fenced / ambiguous |
| Latency | publish stage p95 19.8 ms, p99 95.6 ms — worth watching, not structural |
| Multi-pod fanout | `PUBLISH` is O(subscribers) inside Redis; at 8.5 msg/s × 6.5 kB this is negligible to ~50 pods. The 360 kB/10 s snapshot × N pods is the larger term and still small. |
| Failure recovery | The strongest part of the design. **No durable log is needed precisely because the board is current state with a checkpoint.** |
| Operational complexity | Lowest of any option. One channel, one publisher, one fence. |

Adding an event log would reintroduce exactly what rev 3/rev 4 were rejected for. The architecture's
discipline note in §25 — *"if the ring ever becomes an event log, this is the design rev 4
rejected"* — is correct and should be treated as a standing constraint.

**One caveat:** the era-takeover rule depends on the `INCR` counter living in Redis RAM with AOF
off. The rule is sound and correctly implemented, but it has **never been exercised on staging**
(scenario H not run). It is the most intricate logic in the system and is validated only by unit
tests.

---

## 10. Browser Architecture

> The weakest-evidenced and second-weakest-designed part of Rev 5.

### 10.1 Latency added, from code

| Stage | Code | Added |
|---|---|---|
| Worker coalescer | `DEFAULT_FLUSH_MS = 100`, leading-edge scheduled | 0–100 ms (mean 50) |
| Store coalescer | `TRENCHES_FLUSH_MS = 200`, trailing `setTimeout` | 200 ms |
| Route gate | `runWhenRouteSettled` **holds** the flush during navigation, deadline-bounded | unbounded in the common case |
| **Total** | | **mean ≈ 150 ms, worst ≥ 300 ms** |

That is **larger than the entire server-side pipeline** (publish→client p95 56–82 ms).

**Are both stages useful?** The store's 200 ms is justified by a documented React
transition-starvation incident and should stay. The Worker's 100 ms is **redundant** — its only job
is to keep the socket draining while the main thread renders, which the Worker boundary already
achieves. Coalescing again *before* a 200 ms coalescer buys nothing but latency.

### 10.2 The unmeasured cost that matters more

`takeDirty()` (`pulse-board.ts:214-216`) returns the **entire table** for any dirty table, and
`flush()` maps and posts all 60 rows. Every ~100 ms the Worker structured-clones up to **180 fully
mapped row objects** across the thread boundary — order 1–3 MB/s of clone traffic landing on the
main thread.

> The design carefully built a diff protocol over the network and then **discards the diff at the
> last hop**. `changed` mints are already tracked and posted; the tables should be posted as diffs
> too.

### 10.3 The evidence gap is real

T5→T9 is **the only place where Rev 5 could be worse than legacy and nobody would know.** The Privy
login wall is not an acceptable reason to skip a five-minute manual run.

---

## 11. Recovery Model

> The strongest part of the system. Genuinely well designed.

| Question | Answer |
|---|---|
| Exactly one mechanism per failure? | **Yes.** Tick gap, slow client, reconnect, resume, pod restart and epoch change all converge on `catch_up()`. |
| Can two recovery mechanisms race? | **No.** All entry points (`on_live` non-contiguous, `take_behind → recover`, `Ctrl::Resume`) execute in a single `select!` loop per session. Serialised by construction. |
| Can recovery produce stale state? | **No.** `catch_up`'s `trusted` check refuses a cursor at or before `rebased_at` when provenance is unknown, and refuses an *ahead* cursor (the era-reset case). Subtle and right. |
| Can a client become permanently stuck? | Only if the relay is permanently unservable — in which case it receives `status{ready:false}` and the UI shows it. Bounded and visible. |
| Can a relay serve an old epoch indefinitely? | **No.** `stale_after` (5 keepalives) → `RelayState::Stale`; the shrink guard keeps last-good *flagged*. |
| Can a missed snapshot be unrecoverable? | **No.** The next periodic checkpoint (≤ 10 s) repairs. |

### 11.1 Two gaps

**A config-coupled cliff.** `RING_MAX_LEN = 128` carries the comment
*"4 ticks/s × 15 s = 60 in steady state"* — **stale since P1 moved the cadence to 100 ms** and
measured 8.0–8.7 ticks/s. At the 10/s ceiling the ring holds 12.8 s, leaving only ~2.8 s of margin
over the 10 s checkpoint interval. If a checkpoint publish fails and retries, or the tick rate
rises, the ring stops covering the checkpoint, `servable()` goes false, and the relay **stops
serving all sessions**. `RISK`. The bound must be re-derived from `snapshot_every × max_tick_rate`.

**`(epoch, tick)` does not name content across pods.** Because relays self-heal independently, pod A
(rebased at tick `T-5`) and pod B (not rebased) can hold different boards at the same `(epoch, T)`.
A client migrating A→B presents a cursor B considers trusted and silently inherits B's divergence.
Harmless once F1 is fixed, but **there is no defence in depth**: the model cannot detect that its own
repair mechanism produced divergent replicas. `ARCHITECTURAL FLAW` (latent).

---

## 12. State Ownership

### 12.1 The backend genuinely improved

The three-way derivation is gone from indexer→relay, and — decisively — the invariant is
**checkable at every checkpoint**. That is exactly why the bug in §4 was localisable in an afternoon
rather than never. This is real architectural progress and the single best argument for keeping
Rev 5.

Placement is clean and bounded: relay holds only what §20 permits (board, ring, snapshot, per-session
cursor + flag — measured 1.7–2.1 MB); indexer Rev 5 state ~1.1 MB; no backend state is reconstructed
twice.

### 12.2 The browser still owns ranking — F5

`trenches-store.ts:490`, inside `flushColumn`:

```ts
const sorted = [...c.rows.values()].sort(compare[col]);
```

The Worker delivers rows in the server's authoritative `order` (`pulse-board.ts:113-123` walks
`t.order`), `applyBoardColumn` drops them into a `Map`, and `flushColumn` **re-sorts with the
frontend's own comparator**, then applies:

- its own age-out purge (`TRENCH_MAX_AGE_SEC` zombie eviction),
- its own `MAX_ROWS` eviction,
- its own `hasDisplayName` display filter,
- and a `REORDER_MS = 200` live BC% re-rank path.

The comparator's own comment says *"identical to the backend's sorted-index order"* — an invariant
**asserted by duplication**, with no test and no runtime check.

> This is precisely the **P0-1** defect Rev 5 was built to eliminate, relocated one hop later and
> made invisible again. The architecture even lists it as **Open** in §25 (*"client sort or a server
> `move` op"*) — it is still open, and the shipped answer is the wrong one.

---

## 13. Security

**No cross-user or cross-session leakage was found in the Pulse plane** — correct by construction,
since the board is public and guest-accessible and contains no session-specific bytes.
`/pulse` auth downgrades a bad token to guest and counts it (`pulse_route.rs:253-266`), matching
`/ws`. Inbound is capped (`MAX_INBOUND_BYTES`), `resume` is rate-limited (1/s, burst 3), the control
channel is bounded (4).

### Weaknesses

| # | Issue | Tag |
|---|---|---|
| S1 | **Per-user bot channels reduce ingest, not the trust boundary.** `redis_bridge.rs:1240` pushes frames from `bots:events:{user}` into the **shared `event_tx` broadcast** — the code says *"routing/lanes unchanged"*. Every connected user's events still reach every session's routing code on that pod. This is an 88 %→small **volume** win; isolation still rests entirely on filter code. | **PROVEN — unchanged from legacy** |
| S2 | **§18 caps unimplemented.** No per-IP cap, no per-user cap. `max_sessions = 4096` exceeds the memory budget (§8.3). Axum's 64 MiB default message cap buffers before `MAX_INBOUND_BYTES` is checked. | **PROVEN** |
| S3 | **Subscription lifetime drops.** `HOOK_QUEUE` (8192) overflow: a lost `Offline` leaves the pod subscribed to a departed user (ingest leak); a lost `Online` starves that user of bot events until reconnect. Both counted; **neither alerted**. | **RISK** |
| S4 | **Facts durability has a silent hole.** `order_executor.rs:157` — on a `bot_notifications` insert failure the event is published with `fact_id: None`. The client cannot detect the gap via `since_id` because no row exists. The P3 contract (*"every fact delivered or the client is told to rehydrate"*) is violated under DB failure, silently. | **PROVEN** |
| S5 | Staging probes are not proof. Isolation was verified with two users + a guest on the happy path — not under subscription churn or reconnect storms. | **UNPROVEN** |

---

## 14. Operability

**"If this breaks at 3 AM, can an engineer find where within minutes?"** — For the board plane,
**yes**, and this is the standout achievement of the work.

The stage-timing contract (`publisher window → redis_hop → relay apply → delivery → mailbox wait`),
the window classes, the bounded-reason mismatch classifier, the `diag` frame carrying
`pub_ms / relay_rx_ms / relay_applied_ms / ws_send_ms`, and the 5-state readiness with 8 explicit
`not_ready_reason`s make the pipeline genuinely legible. **The classifier localised a three-hour-old
one-card divergence in one afternoon.** That is the property legacy fundamentally lacked and it is
the strongest single reason to keep this design.

### Gaps

| # | Gap | Tag |
|---|---|---|
| O1 | **k8s probes are still `tcpSocket` on staging *and* prod.** `/pulse/ready` exists (`main.rs:311`) and is **not wired**. Architecture §17 and §24-step-2 both require *"readiness probe = the relay's readiness"*. A COLD pod enters Service endpoints on TCP bind — exactly the 13 s / 205 failed connects in scenario G. | **PROVEN** |
| O2 | **Staging has no Prometheus retention** (dropped from observability 2026-07-29). The Phase 5 gate *"watch mismatch go to 0 for 24 h"* **cannot be executed** with current tooling except by repeated manual `/metrics` scrapes — which is precisely how a rare event gets missed. | **PROVEN** |
| O3 | Grafana dashboard ConfigMap (st#1699) still applied by hand. | known |
| O4 | Two sockets, ~13 new concepts, a Worker with an inline fallback = more failure modes at 3 AM. Mitigated by the health object exposing `mode` / `fallbackReason`. | accepted |
| O5 | `st-api` still mounts `/ws` (`st-api/src/router.rs:970`); §17 wanted it verified and removed. Prod `ws_active_connections` shows only `st-ws-server` pods, so it is very likely dead. | minor |

---

## 15. Benchmark Quality

The report itself is **honest and well-scoped** — it labels what was not run. The criticism is of the
conclusions drawn from it.

### 15.1 Conclusions that are too strong for the evidence

| Claim | Problem |
|---|---|
| *"First measured scalability ceiling"* (500-client OOM) | 256 Mi limit sized for legacy, no `GLIBC_TUNABLES`, no heap profile. **Allocator retention not excluded.** |
| *"0 null cells in 29 596 cell values"* | ~4 orders of magnitude too small a sample for a ~1/400 s event — **and that event is the cause of the mismatch under investigation.** |
| *"The shadow applier is not equivalent to the normative one"* | It **is** the same applier; the difference is repair policy (§4.6). |
| *"0 gaps across >700 k ticks"* proves continuity | One publisher, **one relay pod**, healthy Redis, no induced faults. This is the *expected* result, not a strong test. |
| *"Architecturally sound… each measured flaw is an implementation issue inside the contract"* | True for the mismatch. **Not** true for the repair amplification (F6), the O(index) sample (F4), or the FE re-sort (F5). |

### 15.2 What was never measured at all

- **Multi-pod.** `st_indexer_board_subscribers = 1` in every scenario. The pod-independence claim
  in §17, cross-pod cursor semantics, and the whole "clients move between pods" model are
  **entirely unexercised.**
- **Browser T5→T9** — the only place Rev 5 could be worse than legacy.
- **Indexer restart / era takeover (H)** — the most intricate logic in the system.
- **Churn / hot replay (B/C)** — and these are **necessary, not optional**: the diff/apply round
  trip is only stressed by board churn, and F1 is exactly a churn-triggered defect that a quiet
  10-minute window under-samples.
- Quiet market (D), bot burst (I), live order facts (J).
- Cloudflare behaviour on the second WebSocket — still `ASSUMPTION` in §25.
- Reconnect / connection storms beyond the 25/s ramp.

---

## 16. Hidden Bottlenecks — Complexity Analysis

| Path | Complexity | Assessment |
|---|---|---|
| Relay fan-out per tick | **O(sessions)**, 0.3 ms flat 10→300 | **Excellent.** The core win. |
| Relay apply | **O(changed_cards)** | Correct. |
| Pod ingest (board) | **O(1)** in trade rate | Correct — the headline improvement. |
| **Publisher sample** | **O(index) per window × 10/s** | **Scales poorly.** Grows with the 536 k registry, on a single read thread. |
| **Mismatch / gap repair** | **O(sessions × 360 kB)** | **Scales terribly.** 3.6 GB at 10 k sessions. |
| Connect burst | O(connects/s × 360 kB) | Bounded by connect rate; the memory event. |
| **Worker → main postMessage** | **O(cards) per 100 ms**, not O(changed) | **Undoes the diff win at the last hop.** Unmeasured. |
| FE `flushColumn` | O(rows log rows) per column per 200 ms | Small, but it is a second ranking authority. |
| Per-user bot channels | O(connected users) subscriptions | Correct; Redis handles thousands of channels. |
| Redis `PUBLISH` | O(pods) per frame | Fine to ~50 pods. |

At 10 k sessions across ~5 pods: fan-out fine, ingest fine, Redis fine. **Repair amplification and
publisher CPU are the two that break.** Connection storms and simultaneous reconnects hit the same
snapshot-amplification path.

---

## 17. Clean-Sheet Comparison

Given a 536 k-card registry, a ≤ 180-card current-state board, high event volume, many WebSocket
users, a browser frontend, Redis, multi-pod, Cloudflare, and deterministic recovery —
**yes, I would independently arrive at approximately Rev 5.** Specifically:

- a single authoritative owner publishing the bounded board as a **broadcast**, not a per-user event feed;
- **net diffs on a contiguous logical clock** with periodic full checkpoints;
- **relays that apply rather than derive**, with shared encoded frames and a one-slot per-session mailbox;
- **cursor resume with snapshot fallback**; no event log, no per-session queues;
- **planes separated by loss contract**, with facts made durable in Postgres;
- **Redis Pub/Sub**, because the durability the board needs is a checkpoint, not a log.

That list is Rev 5. The reasoning in §6 (four planes, four loss contracts) and §14 (the convergence
proof) is of unusually high quality, and compiling **one normative applier** into all three consumers
is better than most production systems manage.

### What I would design differently from the start

1. **Maintain the board incrementally.** The registry already has ordered indices; keeping a bounded
   top-60 per table updated on write turns the publisher from O(index)×10/s into O(changed). This is
   the one *structural* difference, and it is the difference between "scales with registry" and
   "doesn't".
2. **Decouple ranking cadence from publication cadence.** Re-rank on change; publish on a timer.
3. **Never overload `null`.** Fixed schema with no removals, or an explicit `unset` list — plus an
   `apply(diff(a,b)) ≡ b` property test as a merge gate.
4. **Carry a content digest on every tick and snapshot**, so `(epoch, tick)` names a *state*, not
   just a position.
5. **Repair with a diff, not a full snapshot**, when the relay knows the delta.
6. **Server order is the order.** No client comparator.
7. **One coalescer in the browser**, not two.

---

## 18. Architectural Score

| Dimension | Score | Why |
|---|---|---|
| **Correctness** | **6** | Model provably sound; one proven contract bug breaking the central invariant; FE is not an applier |
| **Consistency** | **6** | Checkable at every checkpoint (excellent) but currently failing 2.5 %, and `(epoch,tick)` doesn't name content across pods |
| **Latency** | **7** | In-cluster p50 5–21 ms is very good; publisher p95 225 ms + ~300 ms browser coalescing eat most of it |
| **Throughput** | **8** | Flat fan-out, flat relay CPU, 0 gaps under load |
| **Scalability** | **6** | Fan-out O(sessions) at 0.3 ms is excellent; publisher O(index) and repair O(sessions × 360 kB) are not |
| **Network efficiency** | **5** | 2× better than legacy, 6–10× worse than its own target; snapshot amplification unbounded |
| **Browser performance** | **4** | Unmeasured, full-table `postMessage`, double coalescing, redundant client sort |
| **Failure recovery** | **8** | Best-designed part; one mechanism per failure, serialised, proven through a real pod restart |
| **Security** | **6** | No leaks found; §18 caps unimplemented; trust boundary unchanged; facts durability has a silent hole |
| **Observability** | **9** | Outstanding. **It found its own bug.** |
| **Operational simplicity** | **5** | Two sockets, ~13 new concepts, probes not wired, staging has no metrics retention |
| **Maintainability** | **7** | Shared normative contract is a real asset; a 4 181-line publisher and a duplicated FE comparator are not |

### **Overall: 6.5 / 10 — a sound architecture with incomplete engineering.**

Not higher, because the shipped system does not satisfy its own central invariant, the frontend
contradicts the architecture's ownership claim, and the most-cited defect went undiagnosed for days.
Not lower, because every one of those is a bounded, localised fix **inside** a contract that is
demonstrably correct, and because the observability layer is good enough that the system tells you
when it is wrong.

---

## 19. Required Changes

> Decision: **B — KEEP REV 5 + SPECIFIC IMPROVEMENTS.**
>
> **Not C or D:** no measured defect requires changing the delivery model, the clock, the recovery
> model, the transport, or the plane separation. The two findings that touch design (F5, F6) are
> localised changes, not redesigns.
> **Not A:** three of the required changes are architectural, not cleanup.

### B1 — Fix the `null` sentinel · **P0, blocking**

| | |
|---|---|
| **Current** | `null` in `cells` means both "field removed" and "field is null"; both appliers delete the key. |
| **Problem** | Breaks `snapshot(N) = snapshot(N-1) + tick(N)` — the system's central invariant. |
| **Evidence** | `board_contract.rs:87-103` / `:365-372`; `pulse-board.ts:199`; `TokenState` has exactly one `skip_serializing_if` and it is not board-projected. Reproduces 100 % of observed symptoms (§4.4). |
| **Proposed** | Appliers never delete on `null` — just set it. If removal is ever needed, encode it explicitly (`__unset`). Add a property test `apply_tick(diff(a,b)) on a == b` over generated cards containing nulls, wired as a merge gate. |
| **Why better** | Restores the invariant; removes the fleet-wide snapshot storms; removes the OOM trigger. |
| **Trade-offs** | A future schema change that removes a field needs the explicit encoding. Trivial. |
| **Migration** | Backward-compatible. Ship relay + FE together, or accept one snapshot cycle of skew. |

### B2 — Revert `ST_BOARD_WINDOW_MS` to 250 ms · **P0, zero code**

| | |
|---|---|
| **Current** | 100 ms default (P1 st#1698). |
| **Problem** | 2.5× publisher CPU, ~2× per-session bytes, for latency invisible behind 300 ms of browser coalescing. |
| **Evidence** | Window p50 80.9 / p95 224.7 ms with **100 %** of cost in `sample`; 52–66 kB/s vs the design's 5–10 kB/s; FE `DEFAULT_FLUSH_MS=100` + `TRENCHES_FLUSH_MS=200`. |
| **Proposed** | 250 ms, as the architecture originally specified. Re-measure everything. |
| **Why better** | Likely brings window p95 under target **immediately with no code**, halves bandwidth, frees ~0.5 core of the indexer's read plane. |
| **Trade-offs** | +150 ms board latency — well inside the §5 success criterion (publish→client p95 < 250 ms). |
| **Migration** | Environment variable. |

### B3 — Get the publisher off the single read worker thread · **P0 before prod**

| | |
|---|---|
| **Current** | Synchronous `compute_with_prev` on `read_rt`, which has **1** worker at both 2 and 7 cpus. |
| **Problem** | The publisher occupies ~80 % of the indexer's entire read plane, competing with all `/pulse/*` HTTP, on a pod that restarts ~13×/week. |
| **Evidence** | `bin/st-indexerd.rs:6609`; `runtime.rs:147`; sample p50 79 ms / p95 209 ms per 100 ms window; prod indexer 3.57/7 cores. |
| **Proposed** | A dedicated single-thread runtime for the publisher (cheapest correct option), or `spawn_blocking` for the sample, or raise `MAX_READ_THREADS`. |
| **Why better** | Removes the only production risk that is created purely by flipping the flag. |
| **Trade-offs** | One more thread. |
| **Migration** | Internal; no wire change. |

### B4 — Repair with a diff, not a snapshot · **P1, architectural**

| | |
|---|---|
| **Current** | Any non-contiguous transition → `replace_board` → new generation → 360 kB to **every** session. |
| **Problem** | O(sessions × 360 kB) per divergence event; 3.6 GB at 10 k sessions; this is the OOM mechanism. |
| **Evidence** | `pulse_relay.rs:839-861`, `:900-922`; `catch_up` generation check; `send_text` per-session copy at `pulse_route.rs:460`. |
| **Proposed** | On a mismatch the relay already holds both boards — compute a **repair tick** and fan it out to sessions at the pre-repair tick, reserving the snapshot for cursors that are genuinely unservable. Additionally cache one shared encoded snapshot buffer instead of copying per session. |
| **Why better** | Worst-case repair drops from O(sessions × 360 kB) to O(sessions × changed cells). |
| **Trade-offs** | More relay logic. **Must remain a coalescing repair, never an event log** (arch §25 discipline). |
| **Migration** | Relay-only; clients already handle both frame types. |

### B5 — Adopt the server order in the frontend · **P1, architectural**

| | |
|---|---|
| **Current** | `flushColumn` re-sorts with `compare[col]`, purges by age, filters by display name. |
| **Problem** | Re-creates the P0-1 defect Rev 5 exists to eliminate, one hop later, unchecked and undetectable. |
| **Evidence** | `trenches-store.ts:490`; `applyBoardColumn`; comparator comment asserting equality with the backend, with no test. |
| **Proposed** | Render the board's `order` verbatim. Move the display-name and age policies into the indexer's page functions, where the board is owned. Resolve the §25 open question **toward the server** (`final_stretch` BC% becomes a server `move` op). Interim: a dev-mode assertion + counter for client-sort ≠ server-order. |
| **Why better** | Closes the last uncontrolled derivation and makes the ownership claim true. |
| **Trade-offs** | Server must emit `move` ops for BC% re-ranking (slightly larger ticks). |
| **Migration** | Behind `VITE_PULSE_PLANE`; legacy comparator retained for legacy mode. |

### B6 — Post diffs, not tables, across the Worker boundary · **P1**

| | |
|---|---|
| **Current** | `takeDirty()` returns the whole table; up to 180 mapped rows structured-cloned ~10×/s. |
| **Problem** | Discards the diff at the last hop; plausibly the largest main-thread cost in the pipeline; entirely unmeasured. |
| **Evidence** | `pulse-board.ts:214-216`; `pulse-plane-client.ts:427-447`. |
| **Proposed** | Post `{added, removed, moved, changedCells, order}`. Drop the Worker's 100 ms coalescer — the store's 200 ms is sufficient. |
| **Why better** | Removes the last O(cards) hop and ~50 ms of mean latency. |
| **Trade-offs** | The main-thread applier becomes stateful. **Measure first (B8/§20 item 8).** |
| **Migration** | FE-only. |

### B7 — Carry a content digest on every frame · **P2, defence in depth**

| | |
|---|---|
| **Current** | `(epoch, tick)` is assumed to name a state; self-healing relays break that across pods. |
| **Problem** | No way to detect that the repair mechanism itself produced divergent replicas; divergence is only visible at 10 s checkpoints. |
| **Evidence** | §11.1; `replace_board` + `catch_up` trust rules. |
| **Proposed** | A cheap rolling digest of the board on every tick and snapshot; relay and client compare on every frame. |
| **Why better** | Divergence detectable in ≤ 100 ms instead of ≤ 10 s; cross-pod cursor migration becomes verifiable; makes the entire F1 bug class impossible to ship again. |
| **Trade-offs** | A few bytes per frame; digest must be computed on the publisher's hot path (cheap over 180 cards). |
| **Migration** | Additive field; consumers ignore it until they don't. |

### B8 — Fix the caps and the probes · **P1, operational**

- Derive `max_sessions` from the memory budget, not `4096`.
- Add per-IP and per-user connection caps (arch §18, **unimplemented**).
- Wire `readinessProbe` to `/pulse/ready` on staging **and** prod (arch §17, **unimplemented**).
- Add `GLIBC_TUNABLES` to `st-ws-server` and raise the staging limit to something Rev 5-shaped.
- Re-derive `RING_MAX_LEN` from `snapshot_every × max_tick_rate`; fix its stale comment.
- Alert on `ws_bot_user_hook_dropped` (S3).

### B9 — Delete the publisher shadow · **P2**

It duplicates a check the relay already performs, cannot self-heal, and produced a misleading metric
that sent the investigation down the wrong path for days. `ws_pulse_snapshot_mismatch_total` at the
relay is the honest signal.

---

## 20. Phase 5 Decision

# **NO — ONLY AFTER CONDITIONS.**

The evidence document's own gate list is **necessary but not sufficient**: it omits multi-pod, the
indexer read-thread contention, the browser measurement, and Cloudflare. Full conditions:

### Correctness
1. **B1 shipped**; `ws_pulse_snapshot_mismatch_total` = 0 across a full staging day **including a
   B/C churn replay window**. A quiet 10-minute window does not exercise the diff/apply round trip.
2. The `apply(diff(a,b)) ≡ b` property test in CI **as a merge gate**.
3. **Scenario H** (indexer restart / era takeover) run and passed. This is the most intricate logic
   in the system and has **zero** live evidence.

### Ownership
4. **B5 shipped**, or a live counter proving the client sort never disagrees with the server order
   over a full day.

### Performance
5. **B2 + B3 shipped**; publisher window p95 < window target at ≥ 500 k cards, **and** the indexer's
   read plane demonstrably not starved (`/pulse/*` HTTP p95 unchanged with `ST_BOARD_PUBLISH=1`
   vs off).

### Scale
6. **B4 + B8 shipped**; a clean ladder to ≥ 1 000 sessions with a Rev 5-shaped memory limit,
   **and a jemalloc heap profile separating live heap from allocator retention** before any
   "ceiling" is declared.
7. **At least one scenario with ≥ 2 relay pods**, including a client migrating between them
   mid-session. Currently **zero** multi-pod evidence exists.

### Browser
8. The manual logged-in **T5→T9** run completed, with a decision on the stacked coalescers and on
   B6 backed by data.

### Operational
9. Facts path exercised end-to-end at least once (one staging order).
10. `/pulse` verified through **Cloudflare** on a real client for ≥ 1 h including an idle period —
    currently `ASSUMPTION`.
11. **Prometheus retention available for staging**, or an explicit documented substitute. The 24 h
    gates cannot be honestly evaluated by ad-hoc scrapes.
12. A **production canary** running the Pulse plane for a full peak day with structural drops = 0
    and no regression in board freshness.

> **Why the bar is this high.** Legacy is the fallback for exactly the risks that remain
> unmeasured — and in plane mode the frontend has **no HTTP reconcile path at all**
> (`trenches-store.ts:677-678`: *"no grace-preserve, no gap detector, no `/pulse/*` reconcile poll"*).
> Removing legacy removes the last safety net for the product's primary screen.

---

## 21. Executive Verdict — Ten Questions

**1. Is Rev 5 genuinely production-grade?**
Not yet. The *design* is; the *build* is ~80 % of the way there. Four blocking items (B1, B2, B3, B8)
stand between it and production-grade, and none requires rethinking anything.

**2. Is the architecture fundamentally sound?**
**Yes.** Broadcast-of-current-state, contiguous clock, periodic checkpoint, cursor recovery,
relay-not-deriver, per-plane loss contracts. The convergence argument in §14 is correct, and the one
place it fails in practice is a coding defect, not a hole in the argument.

**3. Three biggest weaknesses**
1. **Repair is all-or-nothing** — one diverged card costs a 360 kB broadcast to the entire fleet;
   the same mechanism that OOMed the pod.
2. **The frontend still owns ranking**, silently re-creating the exact defect Rev 5 was built to
   eliminate.
3. **The publisher is O(registry) per window on the indexer's single read worker thread**, and will
   contend with the HTTP read plane in production.

**4. Three biggest strengths**
1. **The observability contract.** It localised a three-hour-old one-card divergence in an
   afternoon. This is the property legacy never had and the strongest reason to keep the design.
2. **Recovery.** One mechanism per failure, serialised per session, proven through a real pod
   deletion under 100 clients with zero gaps and zero duplicates.
3. **One normative applier compiled into publisher, shadow and relay.** This is what makes
   divergence *checkable* rather than a matter of opinion.

**5. Biggest hidden risk**
Not the mismatch and not the OOM. It is that **`ST_BOARD_PUBLISH=1` in production puts ~80 % of a
blocking 80–209 ms workload onto the indexer's only read worker thread**, which also serves every
`/pulse/*` HTTP hydrate — on a pod that already restarts ~13×/week.
*Runner-up:* `/pulse` is a new WebSocket route through Cloudflare with **no HTTP fallback**, and its
Cloudflare behaviour is still an `ASSUMPTION`.

**6. Fix immediately**
**B1** (null sentinel — a two-line fix plus the missing property test), **B2** (revert the window to
250 ms — an env var that fixes the publisher target, halves bandwidth and frees half a core),
**B3** (publisher off the read thread), **B8** (probes, caps, `GLIBC_TUNABLES`, ring bound).

**7. Do NOT waste time on**
Replacing Redis Pub/Sub. Rewriting the delivery model, the clock, or the recovery model.
"Fixing" the publisher shadow so its rate matches the relay's — **it never will**, and the shadow
should be deleted. Micro-optimising the page functions **before** B2 is measured; the window revert
may make the optimisation unnecessary. Chasing the 500-client OOM as an architectural ceiling before
taking a heap profile.

**8. Continue Rev 5 or redesign?**
**Continue.** Every measured defect lives inside the contract, and the contract is right. A redesign
would surrender the one property this system has that its predecessor did not: **it can tell you
when it is wrong.**

**9. Should Phase 5 proceed?**
**No — after the twelve conditions in §20.**

**10. If I owned this production system, would I approve Rev 5?**
**I would approve the architecture today, and the implementation after B1, B2, B3 and B8, with a
production canary before any legacy removal.** I would **not** approve the current build for a
production flag flip — not because of the 2.5 % mismatch, which is bounded and self-healing, but
because turning the publisher on in production consumes most of the indexer's read plane and nobody
has measured what that does to `/pulse/*`.

---

## Appendix A — Code Citation Index

Everything asserted as **PROVEN** above, with its location.

| Claim | File : line |
|---|---|
| `diff_cells` emits `null` for both "changed to null" and "key removed" | `st-common/src/board_contract.rs:87-103` |
| Normative applier deletes on `null` | `st-common/src/board_contract.rs:365-372` |
| Browser applier deletes on `null` | `trenchers_fe/src/lib/pulse-board.ts:199` |
| `TokenState` has one `skip_serializing_if` (`also_on`, not board-projected) | `st-indexer/src/registry/mod.rs:1309` (struct spans `:1274-2875`) |
| Board card allow-list (contains every nullable Option) | `st-indexer/src/board_publisher.rs:60-160` |
| Snapshot rendered from `published`, never re-sampled | `st-indexer/src/board_publisher.rs:1094` + module doc `:21` |
| Card projection reuse by `Arc::ptr_eq` | `st-indexer/src/board_publisher.rs:218-226`, `:295`, `:476` |
| Shadow compares but never rebases | `st-indexer/src/board_publisher.rs:830-838` |
| Relay rebases on mismatch (self-healing floor) | `st-ws/src/pulse_relay.rs:900-922` |
| `replace_board` bumps generation, clears ring | `st-ws/src/pulse_relay.rs:839-861` |
| `catch_up` falls to full snapshot on generation change | `st-ws/src/pulse_relay.rs:666-712` |
| Per-session 360 kB copy on write | `st-ws-server/src/pulse_route.rs:460-463` |
| `DEFAULT_MAX_SESSIONS = 4096`; `RING_MAX_LEN = 128` with stale comment | `st-ws/src/pulse_relay.rs:95-101` |
| Recovery serialised in one `select!` writer loop | `st-ws-server/src/pulse_route.rs:637-735` |
| `/pulse/ready` exists but probes are `tcpSocket` | `st-ws-server/src/main.rs:311`; `k8s/{staging,frankfurt}/apps/st-ws-server.yaml` |
| Publisher spawned on `read_rt` | `st-indexer/src/bin/st-indexerd.rs:6609` |
| `read = (cpus/4).clamp(1,2)` → 1 worker at 2 and 7 cpus | `st-indexer/src/runtime.rs:147` |
| Migrated column scans the whole index every window | `st-indexer/src/registry/mod.rs:9472-9492`, `:9908-9915` |
| Final-stretch eagerly collects up to 30 000 String clones | `st-indexer/src/registry/mod.rs:9766-9771` |
| FE re-sorts with its own comparator | `trenchers_fe/src/store/trenches-store.ts:490` |
| FE store coalesces at 200 ms + route gate | `trenchers_fe/src/store/trenches-store.ts:146`, `:434` |
| Worker coalesces at 100 ms | `trenchers_fe/src/lib/pulse-plane-client.ts:111`, `:417-422` |
| Worker posts whole tables, not diffs | `trenchers_fe/src/lib/pulse-board.ts:214-216` |
| No HTTP reconcile in plane mode | `trenchers_fe/src/store/trenches-store.ts:677-678` |
| Per-user bot frames enter the shared broadcast | `st-ws-server/src/redis_bridge.rs:1240` |
| Facts published without `fact_id` on insert failure | `st-api/src/order_executor.rs:157` |
| `st-api` still mounts `/ws` | `st-api/src/router.rs:970` |
| Staging `st-ws-server` 256Mi limit, "real use ~8-19Mi", no `GLIBC_TUNABLES` | `k8s/staging/apps/st-ws-server.yaml:54` |
| Prod `st-ws-server` 1Gi limit, `sessionAffinity: ClientIP` behind Cloudflare | `k8s/frankfurt/apps/st-ws-server.yaml:78`; `apps/services.yaml:56-104` |

## Appendix B — Live Production Numbers Used

Queried against `franktrench-production`, 2026-08-31.

| Metric | Value |
|---|---|
| `sum(ws_active_connections)` | **15** |
| `st-indexerd` CPU (10 m rate) | **3.57 cores** of a 7 000 m limit |
| `st-ws-server` pods | 3 (HPA min 1 / max 3), 512Mi request / 1Gi limit |
| Rev 5 prod flags | **all OFF** |

---

## Source of Truth

- **Architecture (normative):** [realtime-ws-architecture.md](realtime-ws-architecture.md)
- **Evidence / handoff:** [rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md)
- **Metric & trace contract:** [rev5-observability.md](rev5-observability.md)
- **Prior review (rev 3):** [realtime-ws-architecture-review.md](realtime-ws-architecture-review.md)
- **Raw benchmark:** `solana-terminal/bench/results/2026-08-30-REPORT.md`
