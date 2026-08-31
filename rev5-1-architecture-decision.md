# Rev 5.1 — Architecture Decision (response to the independent review)

2026-08-31. Author: the agent that designed and implemented Rev 5. This document adjudicates
[rev5-architecture-review.md](rev5-architecture-review.md) against the code, the invariants and the
benchmark, and decides what changes.

Not a new architecture. Normative design stays [realtime-ws-architecture.md](realtime-ws-architecture.md);
evidence stays [rev5-implementation-and-benchmark-evidence.md](rev5-implementation-and-benchmark-evidence.md).

---

## 1. Executive verdict

# **B — KEEP REV 5 + IMPROVEMENTS**
### Phase 5 legacy removal: **NO**, until §9 conditions.

The review is **substantially right, and better than my own evidence document on three points**. It
found the root cause of the defect I had been chasing for days, it identified a production risk I
never wrote down, and it correctly diagnosed a misdiagnosis of mine. I verified every load-bearing
claim in source; the important ones hold.

It is also **wrong or overstated in three places**, and I have measurements the review did not:

| | Review says | My verification |
|---|---|---|
| `null` sentinel (F1) | root cause of `card_cells` | **PROVEN CORRECT — I was wrong** |
| Shadow gap (F2) | repair policy, not an applier defect | **PROVEN CORRECT — my next-work #1 was a non-bug** |
| Publisher on 1 read thread (F4) | production risk | **PROVEN CORRECT — I never documented it** |
| 250 ms "halves bandwidth" (F3) | ~2× byte reduction | **INCORRECT — measured −16 % @200 ms, −27 % @300 ms** |
| 100 ms caused "half the memory ceiling" (F3) | tuning caused OOM | **INCORRECT — snapshot cadence is wall-clock; window length cannot change it** |
| Mismatch storm = the OOM incident (F6) | same incident | **NOT PROVEN — no fleet storm was ever observed; connect burst alone explains the OOM** |
| Delete the shadow (B9) | remove it | **REJECT — removes a diagnostic axis; make it rebase instead** |

**My score: 7 / 10 architecture, 6 / 10 implementation.** Half a point above the review's 6.5,
because two of its three deductions (repair amplification magnitude, memory ceiling) are unproven,
and one (F5, the frontend) is worse than it says — my own code comment documents the violation as
intentional.

---

## 2. Review findings I agree with

Each verified in source; file:line given where I confirmed it independently.

**F1 — the `null` sentinel is overloaded. PROVEN CORRECT.** This is the root cause of the
`card_cells` mismatch and I missed it.
`board_contract.rs:87-103` — `diff_cells` emits `Value::Null` both when a value *became* null and
when a key was *removed*. `board_contract.rs:365-372` and `pulse-board.ts:199` — both appliers
**delete** the key. I confirmed the trigger is real, not theoretical: `TokenState` carries exactly
**2** `skip_serializing_if` attributes in a 1 600-line struct, and I verified that `dex_paid`,
`price_usd`, `last_trade_at`, `image_url`, `twitter_followers`, `lp_burned`,
`creator_sol_balance_lamports`, `creator_stats` are all `Option<T>` **and** all in
`BOARD_CARD_FIELDS`. So every `Some → None` transition emits `{"field": null}`, the appliers drop
the key, the snapshot keeps it, and `classify_mismatch` reports `CardCells` on exactly one card.
It explains 100 % of the observed signature with no residue.

**My counter-evidence was statistically powerless.** "0 null cells in 29 596 values" came from a
23 s capture; at the observed ~1 mismatch / 400 s the expected count in that window is **0.06**.
Observing zero was consistent with the hypothesis being true. Worse, I treated the null cell and the
mismatch as independent observations when one is the cause of the other. That is a reasoning error,
not a measurement error, and it is the more embarrassing of the two.

**F2 — the shadow/relay rate gap is repair policy. PROVEN CORRECT.** `shadow_check`
(`board_publisher.rs:830`) compares and never rebases; `shadow_adopt` runs only when the shadow is
`None`. The relay *does* rebase (`pulse_relay.rs:918`, `replace_board`). Same applier, opposite
policy: the relay measures **fresh divergence per checkpoint** (2.5 %), the shadow measures
**prevalence of unhealed divergence** (26.5 %). They can never converge. My "the shadow applier is
not equivalent to the normative one" was wrong, and next-required-work item #1 in my evidence
document was chasing a bug that does not exist.

**F4 — the publisher runs on the indexer's only read worker. PROVEN CORRECT, and it is the most
important operational finding in the review.** (The *thread-placement* half is proven. The review's
accompanying cost claim — that `page_migrated_served` "scans the entire migrated index, unbounded,
10x per second" — turned out to be **INCORRECT** when implementing R4: the scan is a lazy iterator
chain ending in `.take(n)`, so it stops at the 60th survivor and measures **0.077 ms at 500 k
cards**. I repeated that claim in §3 and §7-R4 below without verifying the laziness, and it was
wrong. The genuine registry-coupled cost was the About-to-Migrate accumulator; see the addendum
at the end of this document.) `runtime.rs:147`:
`read = (cpus / 4).clamp(1, MAX_READ_THREADS)` → **1** read worker at both 2 cpus (staging) and
7 cpus (production). The publisher is spawned on `read_rt` (`bin/st-indexerd.rs:6609`) and
`compute_with_prev` is synchronous. At sample p50 79 ms / p95 209 ms per 100 ms window it occupies
~80 % to >100 % of the **entire read plane**, which also serves every `/pulse/*` HTTP hydrate.
Turning `ST_BOARD_PUBLISH=1` on in production is therefore not a neutral flag flip. **My evidence
document never mentions this.** It is now the single strongest argument against a production flip.

**F5 — the frontend is not a pure applier. PROVEN CORRECT, and worse than stated.**
`trenches-store.ts:455`: `[...c.rows.values()].sort(compare[col])`. The Worker delivers the server's
authoritative `order` and the store discards it. It is worse than the review says because my own
code comment (`trenches-store.ts:672-682`) documents the choice as deliberate: *"Sorting, the
display-name filter and the 30-row display are unchanged (`flushColumn`)"*. I shipped a second
ranking authority knowingly, in the system built to eliminate the second ranking authority. The
review's framing — P0-1 relocated one hop and made invisible again — is fair and I accept it.

**F6 mechanism — repair granularity is all-or-nothing. PROVEN (mechanism).** Verified the chain:
mismatch → `replace_board` (bumps generation, clears the ring) → `mark_all_behind()` iterates
**every** session (`pulse_relay.rs:1056-1060`) → each session's `catch_up` sees a generation change →
full snapshot. And `send_text` does `Message::Text(text.into())` (`pulse_route.rs:462`) — a
**per-session copy** of the ~360 kB string. The magnitude claim is separate; see §3.

**F7 — the OOM conclusion was too strong. LIKELY CORRECT; I concede.** I verified
`grep -c GLIBC_TUNABLES` = **0** on `st-ws-server` in *both* staging and production, while `st-api`
and `st-indexerd` both carry it — added precisely because this codebase has twice been bitten by
glibc arena retention. With a 256 Mi limit carrying a legacy-era `# real use ~8-19Mi` comment and
**no heap profile taken**, I was not entitled to write "first measured scalability ceiling". Correct
status: *an OOM at a limit that was never sized for Rev 5, cause not yet separated between live heap
and allocator retention.*

**F8 — no HTTP fallback in plane mode. PROVEN CORRECT** (`trenches-store.ts:677-678`, my own
comment: *"no grace-preserve, no gap detector, no `/pulse/*` reconcile poll"*). This is the strongest
structural argument against early Phase 5 and it belongs in the gate list.

**F9 — multi-pod never exercised. PROVEN CORRECT** (`st_indexer_board_subscribers = 1` in every
scenario; my own report says so).

**S1 — per-user bot channels reduce ingest, not the trust boundary. PROVEN CORRECT.**
`redis_bridge.rs:1238` pushes per-user frames into the **shared** `event_tx` broadcast. Isolation
still rests on the same per-session filter code as legacy. My evidence document listed
"user/session isolation" under *problems solved*; that overstates it. It is a **volume** win
(pod ingest ∝ connected users) with an unchanged trust boundary. Correction accepted.

**S4 — facts durability has a silent hole. PROVEN CORRECT.** `order_executor.rs:157`: on insert
failure the event is published with `fact_id: None` and only a `warn!`. The client cannot detect the
gap through `since_id` because no row exists. This violates the P3 contract under DB failure.

**O1 — readiness probes unwired. PROVEN CORRECT.** `/pulse/ready` exists (`main.rs:311`); both
staging and production use `tcpSocket`. A COLD pod joins Service endpoints on TCP bind — which is
consistent with the 205 failed connects I measured in scenario G and reported without explaining.

**Ring-coverage risk — correct, and I can quantify it better than the review did.** See §4.

---

## 3. Review findings I disagree with

**F3 bandwidth: "halves per-session bandwidth". INCORRECT — measured.**
I coalesced the 143 real captured ticks into longer windows (last-writer-wins per cell, membership
ops in order) and measured the resulting bytes:

| window | ticks | mean tick | bytes/s | vs 100 ms |
|---|---|---|---|---|
| 100 ms (measured baseline) | 143 | 6.96 kB | 42.9 kB/s | — |
| 200 ms | 71 | 11.72 kB | 35.9 kB/s | **−16 %** |
| 300 ms | 47 | 15.44 kB | 31.3 kB/s | **−27 %** |
| 500 ms | 28 | 20.53 kB | 24.8 kB/s | −42 % |

Reverting 100 → 250 ms buys roughly **−20 to −25 %**, not −50 %. The reason is structural and worth
stating: **the tick cost is dominated by *breadth* (how many distinct mint×field cells change at
least once), not by frequency.** Coalescing only removes repeat writes of the same cell. In a
churning market most cells that move in 250 ms also moved in 100 ms. Neither cadence approaches the
architecture's §8.2 estimate of 5–10 kB/s — **that estimate is simply wrong for a 180-card board of
churning numerics and should be corrected in the design document rather than chased.**

**F3 memory: "the 100 ms window caused half the memory ceiling". INCORRECT.**
`DEFAULT_SNAPSHOT_EVERY = Duration::from_secs(10)` (`board_publisher.rs:174`) — the checkpoint
cadence is **wall-clock, not tick-derived**. Changing the window changes neither snapshot size nor
snapshot rate. The memory event is driven by ~360 kB snapshot copies during connect bursts;
tick frames are ~6.5 kB, ~55× smaller. The window cadence is causally irrelevant to the OOM.

**F3 framing.** The review calls 100 ms *a tuning error*. I disagree: the cadence **exposed** a
pre-existing structural cost — a registry-coupled sample — that 250 ms merely hides. If the sample
were board-coupled (§7 R4), 100 ms would cost ~nothing and the choice would be a free trade of
75 ms latency against ~20 % bytes. We agree on the action (revert now); we disagree on why, and the
difference matters because it determines whether the revert is an end state (review) or a stopgap
(my position).

**F6 magnitude: "one diverged card ⇒ 360 kB to every session", and "the mismatch bug and the memory
ceiling are the same incident". NOT PROVEN.**
The mechanism is real. The fleet-wide storm was **never observed**, and my instrumentation would
have shown it: `mark_behind()` (`pulse_relay.rs:360-364`) increments the counter **per session** on
the `false → true` edge. In F-300 — 300 sessions, 1 mismatch in-window — I measured
`marked_behind = 13` and `ws_pulse_sessions_behind` max = **2**. A 300-session storm would have
read ≈ 300. So the storm either fell outside the session window or did not occur.
And the 500-client OOM needs no mismatch to explain it: 25 connects/s × 360 kB of transient
per-session copies is sufficient on its own. Correct status: **a proven amplifier with an
unobserved magnitude**, whose worst case scales with sessions and therefore still warrants a fix —
but not the claim that it caused the observed OOM.

**B9: "delete the publisher shadow". REJECT.**
The shadow's only fault was that I misread its metric. Deleting it removes the sole
*publisher-side* detector, and with it the ability to say "both ends see it ⇒ emitted wrong" versus
"only the relay sees it ⇒ corrupted in transit or apply" — which is exactly the axis that localised
F1's blast radius. The cheaper fix preserves the mechanism and fixes the semantics: **make the
shadow rebase on mismatch, like the relay**, so both report fresh-divergence rate and are directly
comparable. One-line policy change, no new mechanism, diagnostic axis retained.

**Minor:** the review's "~300 k String allocations/second" for the final-stretch collect assumes the
final-stretch index is ~30 k entries. It is the ≥75 %-bonding band, far smaller; my own P1 profiling
put `about_to_migrate` at 15.7 ms and `migrated` at 0.087 ms on a 73 k registry. The *migrated*
scan is the one proven to be unbounded (`filter_scan_cap` returns `index_len` when
`require_anchored`, `registry/mod.rs:9472-9492`). Right conclusion, wrong arithmetic.

---

## 4. Important findings the review missed

**M1 — `RING_MAX_LEN` is now the binding constraint, and it is below the age cap. P1.**
`RING_MAX_AGE = 15 s` and `RING_MAX_LEN = 128` (`pulse_relay.rs:95-97`). For the age cap to be the
real bound you need `RING_MAX_LEN ≥ max_tick_rate × RING_MAX_AGE` = 10 × 15 = **150**. At 128 the
ring covers **12.8 s** at the 10/s ceiling — the LEN cap silently became binding when P1 moved the
cadence, cutting effective coverage from 15 s to 12.8 s.
Now the measured part the review could not have: **snapshot age at the client reached p95 7.9–10.1 s,
max 10.1 s** across scenarios. The relay must replay from the served checkpoint's tick to live, so
the margin between what the ring holds (12.8 s) and what a client can need (10.1 s observed) is
**≈1.27×**. One delayed checkpoint publish, or any tick-rate rise, and `servable()` goes false and
the relay stops serving *every* session. This is a measured near-miss, not a theoretical one.

**M2 — the normative applier has two implementations and no conformance test.**
`RefBoard` (Rust) and `pulse-board.ts` (TypeScript) are independent implementations of the same
contract. F1 was present *identically in both* — which is luck, not verification: had they differed,
the divergence would have been invisible to every test we own. The review's remedy
(`apply(diff(a,b)) ≡ b` property test) is Rust-only and would not have caught a TS-side deviation.
**Shared golden vectors executed by both languages** are the missing artifact, and this is the
process defect that produced F1.

**M3 — the benchmark's continuity evidence cannot validate the browser.**
Every "0 gaps / 0 duplicates across >700 k ticks" number comes from the Rust load generator, which
applies frames with **the same `RefBoard` code the relay uses**. It is a self-consistency check of
one implementation, not a contract test. Combined with M2 and the unmeasured T5→T9, the browser
applier currently has *no* live evidence at all. My evidence document presented those continuity
numbers as validating the pipeline; they validate the backend half of it.

**M4 — the content digest (review B7) is nearly free here, and covers M2/M3 at runtime.**
The review costs it as "computed on the publisher's hot path". It need not be: card projections are
already `Arc`-cached and reused via `Arc::ptr_eq` (`board_publisher.rs:218-226`), so a per-card hash
is computed **only for cards that actually changed**, and the board digest is a cheap ordered
combine over 180 cached hashes. That makes it the one mechanism that lets the *browser* detect that
its own applier diverged, without waiting for a 10 s checkpoint. On that basis I raise it from the
review's P2 to **P1**.

**M5 — a purely incremental board is not achievable, so the review's §17.1 needs refining.**
Membership predicates are **time-dependent**: `registry/mod.rs:9809-9810` gates on
`now_ts - last_trade_at <= live_window`, plus a 7-day age-off and a 24 h migrated window. A card
leaves the board **because the clock advanced, with no write event**. An event-driven top-N cannot
observe that, so a periodic sweep is required regardless. Worse, maintaining the *ranked board*
incrementally means a second implementation of the ranking policy that must agree with the page
functions — **re-creating P0-1 on the backend**, the exact defect Rev 5 exists to remove. The
achievable version is narrower and safer; see R4.

**M6 — my own reported per-session bandwidth is ~2 % high**: the ladder ran with `DIAG=1`, so the
52–66 kB/s includes ~160-byte diag frames. Immaterial, but the number should carry the caveat.

---

## 5. What should remain unchanged

Nothing in the measured evidence justifies touching any of these, and I would defend each on a
clean sheet:

- **Broadcast of bounded current state** — not a per-user event feed. Pod ingest O(1) in trade rate.
- **Net diff on a contiguous logical clock + periodic full checkpoint.** The convergence argument
  holds; the one failure in practice is a coding defect inside it (F1), not a hole in it.
- **`(epoch, tick)` with a fenced epoch and the era-takeover rule.** Untested live (H), but sound.
- **One normative applier compiled into publisher, shadow and relay.** This is what made divergence
  *checkable*; it is why F1 was findable at all. Keep, and extend to TS via vectors (M2).
- **Relays apply, never derive.**
- **Cursor resume with snapshot fallback, funnelled through one `catch_up` in one `select!` loop.**
  Verified: recovery paths cannot race. This is the best-designed part of the system.
- **One-slot per-session mailboxes with `Arc`-shared frames.** 0.3 ms fan-out flat from 10 → 300
  sessions is the strongest single measurement in the benchmark.
- **Redis Pub/Sub, no event log.** 19 570 publishes, 0 failures. The durability the board needs is a
  checkpoint, not a log. Adding a log re-creates what rev 3/4 were rejected for.
- **Plane separation by loss contract**; facts durable in Postgres.
- **The observability contract.** It found its own bug.

---

## 6. What should change

Three things I got wrong that must change: the `null` sentinel (a contract defect I shipped), the
publisher's thread placement (an operational risk I never assessed), and the frontend's second
ranking authority (a violation I documented as intentional). Two things the review got wrong that
should *not* drive change: the bandwidth rationale for the window revert, and deleting the shadow.
Everything else is sizing, bounds and measurement.

---

## 7. Proposed Rev 5.1

### R1 — Never overload `null` · **P0**
**CURRENT** `diff_cells` emits `null` for both "value became null" and "key removed"; all three
appliers delete on `null`.
**PROBLEM** Breaks `snapshot(N) = snapshot(N-1) + tick(N)`, the system's central invariant.
**PROPOSED** Appliers **set** on `null`, never delete. The board projection has a fixed schema, so
key removal is not a real operation; if it ever becomes one, encode it explicitly (`__unset`). Add
`apply(diff(a,b)) ≡ b` as a randomized property test over cards containing nulls, **as a merge
gate**, plus shared golden vectors executed by the Rust *and* TypeScript appliers (M2).
**WHY BETTER** Restores the invariant; removes the mismatch class entirely; removes the repair
storms it triggers.
**TRADE-OFF** A future field removal needs explicit encoding. Trivial.
**SIMPLICITY** Removes a branch. Net −1 mechanism.

### R2 — Get the publisher off the read plane · **P0 before any production flip**
**CURRENT** Synchronous `compute_with_prev` on `read_rt`, which has 1 worker at 2 and 7 cpus.
**PROBLEM** ~80–100 % of the indexer's entire read plane, shared with all `/pulse/*` HTTP, on a pod
that restarts ~13×/week.
**PROPOSED** Dedicated single-thread runtime for the publisher (cheapest correct option) or
`spawn_blocking` the sample. Gate the production flip on `/pulse/*` HTTP p95 being unchanged with
`ST_BOARD_PUBLISH=1` vs off.
**TRADE-OFF** One thread.
**SIMPLICITY** Neutral; removes a hidden coupling.

### R3 — `ST_BOARD_WINDOW_MS = 250` as an explicit **stopgap** · **P0, zero code**
**CURRENT** 100 ms default.
**PROBLEM** 21–22 % of windows miss the target; the publisher cannot afford 10 samples/s at 536 k
cards.
**PROPOSED** Revert to 250 ms **and label it a stopgap for R4**, not the end state. Expected:
2.5× CPU relief (strong), **−20 to −25 % bytes** (measured, not −50 %), +75 ms mean board latency,
and — unremarked by the review — it restores the ring margin from 1.27× to ~3× (M1).
**TRADE-OFF** +75 ms, well inside the §F.5 criterion (publish→client p95 < 250 ms).
**SIMPLICITY** Env var.

### R4 — Make the sample board-coupled, not registry-coupled · **P1 (the one structural change)**
**CURRENT** `page_migrated_served` scans the **entire** migrated index every window
(`filter_scan_cap → index_len`); cost grows with the 536 k registry.
**PROBLEM** Publisher cost is O(index) per window. This is why the cadence is unaffordable, and it
gets worse as the registry grows.
**PROPOSED** *Not* the review's "maintain the board incrementally" — that re-creates P0-1 and cannot
express clock-driven eviction (M5). Instead: maintain **filtered ordered indices** for the expensive
*static* predicates (e.g. an anchored-migrated index updated when `migration_anchored` flips), and
let each page walk that index with a **bounded early exit** once `n` survivors are found. Ranking
stays in exactly one place; the clock-dependent gates (liveness, age-off) stay in the bounded walk,
where they cost O(60 + rejects) instead of O(index).
**WHY BETTER** Decouples publisher cost from registry size — the difference between "scales with the
registry" and "doesn't" — without adding a second ranking authority.
**TRADE-OFF** Index maintenance on a single boolean transition; a pathological reject rate can still
shorten a column, which is already the documented behaviour.
**SIMPLICITY** Adds one index, removes an unbounded scan.

### R5 — Re-derive the ring bound · **P1**
`RING_MAX_LEN ≥ max_tick_rate × RING_MAX_AGE` (≥ 150 at a 100 ms floor); derive it from config
rather than a constant, fix the stale comment, and alert on `servable() == false`. Measured margin
today is 1.27× (M1).

### R6 — Server order is the order · **P1**
**CURRENT** `flushColumn` re-sorts with the client comparator, then applies its own age purge,
`MAX_ROWS` eviction and display-name filter.
**PROBLEM** A second ranking authority, asserted equal to the backend by a code comment, with no
test and no runtime check — P0-1 relocated.
**PROPOSED** Render `order` verbatim; move the display-name and age policies into the page functions
where the board is owned; resolve the §25 open question **toward the server** (`final_stretch` BC%
re-rank becomes a server `move` op). Interim, shippable this week: a dev-mode assertion plus a
counter for client-sort ≠ server-order, so the claim stops being an assumption.
**TRADE-OFF** Slightly larger ticks for BC% re-ranking.
**SIMPLICITY** Removes an entire client-side mechanism. Net −1.

### R7 — Content digest on every frame · **P1** (review had P2)
Cheap because per-card hashes ride the already-`Arc`-cached projections and are recomputed only for
changed cards (M4). Relay and browser verify on every frame. Turns divergence detection from ≤10 s
into ≤1 window, makes cross-pod cursor migration verifiable, and is the **only** runtime check that
covers the TypeScript applier (M2/M3).
**TRADE-OFF** A few bytes per frame. **SIMPLICITY** Adds a mechanism — justified: two applier
implementations now exist and one contract bug already shipped undetected.

### R8 — Repair proportionally; stop copying snapshots per session · **P1**
Two halves, the cheap one first. **(a)** `send_text` currently allocates a per-session copy of the
~360 kB snapshot (`pulse_route.rs:462`); share one encoded buffer. This alone addresses the connect
burst, which is the mechanism that actually OOMed. **(b)** On mismatch the relay holds both boards —
emit a **repair tick** to sessions at the pre-repair tick and reserve the snapshot for genuinely
unservable cursors. Must remain a coalescing repair, never an event log (§25 discipline).
**TRADE-OFF** More relay logic for (b); (a) is strictly a win.

### R9 — Sizing, caps and probes · **P1 operational**
Wire `readinessProbe` to `/pulse/ready` (staging **and** prod); add `GLIBC_TUNABLES` to
`st-ws-server`; derive `max_sessions` from the memory budget instead of `4096` (which at
0.45 MiB/session implies 1.8 GiB against a 1 GiB prod limit — the pod OOMs before it refuses);
implement the §18 per-IP and per-user caps; **take a jemalloc heap profile before any ceiling is
declared** (F7); alert on `ws_bot_user_hook_dropped`.

### R10 — One coalescer in the browser; post diffs · **P2, measure first**
Drop the Worker's 100 ms coalescer (the store's 200 ms plus the Worker boundary already achieve the
goal) and post `{added, removed, moved, changedCells, order}` instead of whole tables — today
`takeDirty()` returns the entire table and up to 180 mapped rows are structured-cloned ~10×/s,
discarding the diff at the last hop. **Gate this on the manual T5→T9 measurement**; it is the only
proposal here with no supporting measurement at all.

### R11 — Close the facts hole · **P2**
`fact_id: None` on insert failure is silent. Either fail the publish closed, or emit an explicit
gap marker the client can act on, so `since_id` recovery remains sound under DB failure.

### R12 — Shadow: rebase, don't delete · **P2** (rejects review B9)
Make `shadow_check` rebase on mismatch so its rate is comparable to the relay's, and keep the
publisher-side detector.

---

## 8. Priorities

| P0 — before any production flip | P1 — before Phase 5 | P2 |
|---|---|---|
| R1 null sentinel + round-trip gate + TS vectors | R4 board-coupled sample | R10 browser coalescer/diffs (measure first) |
| R2 publisher off the read plane | R5 ring bound | R11 facts hole |
| R3 window 250 ms (stopgap) | R6 server order is the order | R12 shadow rebases |
| | R7 content digest | |
| | R8 shared snapshot buffer, then proportional repair | |
| | R9 probes, caps, tunables, heap profile | |

**Simplicity ledger:** removes 3 mechanisms (delete-on-null branch, client comparator, worker
coalescer), adds 2 (digest, filtered index), rejects 1 deletion that would have cost a diagnostic
axis. Net simpler, and every addition is tied to a measurement or a proven defect.

---

## 9. Production readiness and Phase 5

**Production flag flip:** blocked on R1, R2, R3, and R9's probe/tunables/heap items. R2 is the item
that changes my answer from the evidence document: I previously listed only correctness and window
compliance; I now would not flip production without knowing what the publisher does to `/pulse/*`
HTTP on a single read worker.

**Phase 5 legacy removal: NO.** I accept the review's twelve conditions and add three:

13. **Cross-language conformance vectors** for the applier, green in both CI suites (M2).
14. **`RING_MAX_LEN` re-derived** and `servable()==false` alerting live (M1).
15. **The browser measured at all** — with M3 in mind, no continuity claim currently covers the
    TypeScript applier.

The decisive argument is F8, and it is mine, not the review's: in plane mode the frontend has **no
HTTP reconcile path**. Legacy is the only remaining safety net for the product's primary screen, and
we have zero multi-pod, zero browser and zero era-takeover evidence.

---

## 10. Answers to the eighteen questions

1. **Central model still correct?** Yes.
2. **Broadcast current-state + tick + checkpoint still the right abstraction?** Yes — and the
   checkpoint is what made the bug findable.
3. **Redis Pub/Sub still right?** Yes. 0 failures in 19 570 publishes; a log would re-create rev 3/4.
4. **Relay architecture correct?** Yes; recovery is the best-designed part. Repair *granularity* is
   the flaw (R8), not the relay.
5. **Publisher sampling fundamentally wrong, or inefficient?** **Inefficient, and structurally
   coupled to the wrong thing** — the registry rather than the board. Not wrong in principle.
6. **Incremental board?** **No, not as posed** (M5). Filtered indices + bounded walk instead (R4).
7. **Separate ranking and publication cadence?** Yes, that is what R4 achieves in effect.
8. **Is 100 ms useful, or back to 250 ms?** 250 ms now, as a **stopgap**. After R4, 100 ms costs
   little and becomes a free choice: +75 ms latency vs ~20 % bytes (measured).
9. **Is full-snapshot repair too expensive?** Yes in the worst case, though the storm was never
   observed. The per-session *copy* is the proven cost; fix that first (R8a).
10. **Incremental repair in the protocol?** No new frame type needed — a repair tick is an ordinary
    tick. That is why R8b is cheap.
11. **Should `(epoch,tick)` carry a digest?** **Yes** — P1, and cheaper than the review assumes (M4).
12. **Should the FE trust server ordering completely?** **Yes** (R6). It currently does not.
13. **Is Worker batching useful?** The Worker boundary yes; its 100 ms coalescer in front of a
    200 ms coalescer, probably not — but **unmeasured**, so R10 is gated on measurement.
14. **Is the browser doing unnecessary work?** Almost certainly: full-table `postMessage` and a
    redundant re-sort. Unmeasured.
15. **Hidden multi-pod consistency problem?** Yes: self-healing relays can hold different content at
    the same `(epoch, tick)`; a migrating client inherits the difference silently. Latent, addressed
    by R7. Zero multi-pod evidence exists.
16. **Can the session/memory model scale?** Yes — 0.45 MiB/session steady with flat fan-out is fine;
    the burst path and `max_sessions = 4096` against a 1 GiB limit are sizing defects (R8a, R9).
17. **Fundamental problems the review missed?** M1–M5, chiefly the ring margin and the untested
    second applier implementation.
18. **Harmful recommendations in the review?** Two. **B9 (delete the shadow)** removes a diagnostic
    axis to fix a metric-semantics problem. **"Maintain the board incrementally"** as stated would
    re-create P0-1 on the backend and cannot express clock-driven eviction.

**Clean-sheet test:** yes, I would independently arrive at approximately Rev 5 — bounded
current-state broadcast, net diffs on a contiguous clock, periodic checkpoints, relays that apply,
cursor resume, no event log, Redis Pub/Sub, planes split by loss contract. What I would do
differently from day one: never overload `null`; a round-trip property test as a merge gate from the
first commit; server order rendered verbatim; a content digest from the start; the board sampled
from filtered indices rather than the raw registry; and the publisher never on a shared read plane.

---

## Source of Truth

- **Architecture (normative):** `architect/realtime-ws-architecture.md`
- **Independent review:** `architect/rev5-architecture-review.md`
- **Evidence / handoff:** `architect/rev5-implementation-and-benchmark-evidence.md`
- **Raw benchmark:** `solana-terminal/bench/results/2026-08-30-REPORT.md`


---

## 11. Addendum — corrections from implementing Rev 5.1 (2026-08-31)

Implementation is the last reviewer. Three things changed once the fixes were built and measured.

**C1 — the migrated-column scan was never the problem. (Correction to the review's §6.1, and to my
own §3/§7-R4 which repeated it.)** `page_migrated_served` does receive `cap = index_len`, but the
scan is a **lazy** chain terminated by `.take(n)`: it stops at the 60th survivor and costs
**0.077 ms at 500 k cards**, and does not grow with the registry. No anchored-migrated index was
built — it would have been an index maintained across ten write sites to speed up a 77 µs read.
Both the review and this document asserted an unbounded scan from the `cap` value without following
the iterator. The lesson is narrow and worth keeping: *a cap is not a cost*.

**C2 — the real registry-coupled term was the About-to-Migrate accumulator**, which built a
~25 000-entry vector of candidates, applied the gates across all of them, sorted the survivors, and
sorted again after the OnCurve merge — twice per 100 ms window, for a 60-card column. Fixed by
running the gates inline during collection and trimming both accumulators to the page's top `n`
(exactness argued from stable-sort tie preservation and from "ranked ≥ n in a subset ⇒ ranked ≥ n in
any superset", and pinned by equivalence tests against the unbounded page at
n ∈ {1, 7, 60, 180, 1 000, 5 000}).

**C3 — the coupling is reduced, not removed.** Sample p50 at 500 k cards: **86.78 → 52.32 ms
(−40 %)**; 73 k → 500 k growth falls from 2.53× to 1.91×. A bounded early exit on the FinalStretch
walk would make it O(60 + rejects), but only if the index *key* may be trusted as the rank — and the
page deliberately re-ranks on the card's live `bonding_curve_pct` because the key is a copy written
by another path and can be stale. Trusting it would make the index a second ranking authority, which
is the defect Rev 5 exists to remove. **So R4 is partially complete by design**, and the residual
~52 ms at 500 k is the honest reason the 100 ms cadence stays a stopgap question rather than a
settled one (R3).

**C4 — the frontend tests asserted the bug.** `pulse-board.test.ts` contained
`expect("phase" in a).toBe(false)` — the delete-on-null behaviour was not merely untested, it was
**pinned by a passing test in both languages**. That is a stronger statement of the process defect
(§4 M2) than "no conformance vectors existed", and it is why the vectors are mutation-checked in
both repos rather than merely added.

**C5 — a second 360 kB copy existed that no review found.** Beyond the per-session
`Message::Text(text.into())`, `RelayFrame::new` also did `Arc::from(raw: &str)` on the Redis payload,
copying the whole snapshot once per ingested frame and discarding it immediately. Both are gone;
frames are now `bytes::Bytes` shared by refcount, verified by pointer identity across 32 real
sockets.
