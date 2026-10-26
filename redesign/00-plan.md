# Realtime Redesign — Phase Plan

**Created:** 2026-09-23
**Status:** RESEARCH IN PROGRESS. Phases 1-3 done; measurement-only code allowed (rule 1, amended 2026-09-24) and the fix-01 track is open (rule 2). Findings F-001..F-112 in `FINDINGS.md`, metrics T1..T48 in `TELEMETRY.md`.
**Progress (2026-10-26):** durable holder trust: ClickHouse issue 9 phase 2 (st#3950) turns the shadow trust pass off (~0.99 TB/day of reads, nothing served). Serving dev% from the durable book is follow-up TRE-8130, blocked by F-211 / TRE-5799; F-123 loses its divergence signal while off (TELEMETRY 2026-10-26 row, 03-state U-20). **Later 10-26 (TRE-8130 research):** F-211 re-checked (14/200 over supply, 136/200 owner counts off); F-231 filed: the book's writer spends ~491 K Helius credits/day while the dev% lane it was to retire is 167 calls/day. Recommendation: no dev% serving path; re-scope TRE-8130 to criterion 5 (`solving/tre-8130-durable-trust.md`).

**Progress (2026-09-25):** Phase 1 sub-topics 4.1–4.6 studied (findings F-001..F-078; 4.5 fixes under
`fix-01-restart-and-heal.md`). **4.7 (other sources) IN PROGRESS** in `01-source-4.7-other-sources.md`: inventory done,
per-source study under way (F-082 so far, was F-079; NOTE 2026-09-25: `01-source-4.7-other-sources.md` and its brief were moved to the desktop Trash, status of 4.7 to be confirmed with Anand). 4.8 not started.
**Phase 2 (decode) IN PROGRESS** in `02-decode.md`: venue map done (F-083 [was F-080], F-081; F-018 updated, DLMM/PumpSwap delivered-vs-stored proven by design against the chain, R-003); every finding mapped to a measurement in TELEMETRY.md; telemetry built and MERGED to dev 2026-09-26: T25 decode funnel st#2753, T26-T35 st#2756 (+ dev-clippy fix st#2766 open); prod after the dev→main promotion. Fix opened by Anand 2026-09-26: F-083 (undecodable quarantine force flush) st#2768. **Prod promotion 2026-09-26 10:27Z (#2778, `d7ed6bd4b`, indexer up 10:37:52Z): all Phase 1/2 telemetry and the F-083 fix are IN PROD** (F-083 rows landing again; F-086 auditability fixed by the same promotion). Decimals (F-085) and price / market cap (F-086 LaunchLab derived quotes, F-087 Mayhem 2B supply → MC 2x low) done 2026-09-26. Graduation (4.5) done 2026-09-26: F-096 (LaunchLab/stonkfun graduates go dark on CPMM, S2), F-091 (v1 target_dex 100% wrong, brand lost), R-005 (stonkfun detection works). 2026-09-28: dev already carries fixes for F-087 (#2830) and F-096/F-091-brand (#2831), not ours; **telemetry batch 4 T40-T44 IN PR st#2845** (graduation dark share, target verdicts, MC denominator source, decimals source per lane, upgrade-watch coverage). Failure modes (4.6) done 2026-09-28: F-029 fixed in prod by #2804 (837k old rows remain), F-099 log truncation (new), F-022 measured (96.7% empty parser calls), v1 transactions handled. Trace (4.7) and field table (4.2) done 2026-09-28: one random pump.fun buy (`2NjW4VXK…`) matches the chain in every stored value, 3.36 s block→row; `ix_name` is a side label, `buyback_fee` sits inside `fee`. 2026-09-30: batch 4 (T40-T44) and T46 LIVE IN PROD since 2026-09-29 17:58Z; first reads: F-099 ~70k trades/day lost (S2), F-096 and F-087 fixes verified, F-085 unknown decimals <0.01%. Left: config table, open unknowns, WHAT THIS DESIGN ASSUMES.
**Phase 3 (state) DONE** in `03-state.md` (brief `03-state-BRIEF.md`), prod code `ce0df48df`, started 2026-09-28: 4.1 state map done (F-100, corrected 2026-09-29: memory plateaued at ~0.905 of the 20 GiB limit with cards flat at the 600k cap, held by emergency eviction; the 09-28 "~23h to the limit" did not hold; T47 being built by an agent). 4.2 token card field table DONE 2026-09-29 (commit-door merge rules; F-122 re-adopted cards keep zero history, F-123 holder count vs durable book 39% diverged; T49, T50 PROPOSED). 4.1 back-fill 2026-09-29: F-124 (six never-evicted maps), F-125 (in-RAM state unsized); §11 assumptions list opened (A-1 paged set vs 600k cap: 381k → 397k in 26h). 4.2 back-fill: F-126 (multi-writer card fields, last commit wins, no check), F-127 (card counters/ATH never compared with ClickHouse). 2026-09-29 sweep recorded F-128..F-138 as findings; 2026-09-30 all but F-132 removed as unverified (R-006, rule 5 rewritten: only true findings; observations → 03-state §10 Open unknowns). T47 IN PR st#2903 (task CI green, Greptile not yet 5/5). Rules 5-8 added to §6 and `CLAUDE.md` created in this folder. 4.3 token phases DONE 2026-09-29 on new prod `0bd5c35d0` (deployed 17:58Z): F-139 (half of DBC graduates trade on PumpSwap, graduation row says DAMM v2) (F-140..F-144 removed 2026-09-30, R-006); F-124 now 7 maps; T40-T42 first prod readings (stonkfun 10/10 traded, Mayhem constant 0). 4.4 column indexes DONE 2026-09-29: F-145 (Final Stretch index 31,025 entries vs 126 real cards at the deploy; stale keys, no reverse map, no check), T51 PROPOSED; U-1 and U-5 answered. 4.5 caps/TTL/eviction DONE 2026-09-29: config table in 03-state §5 (every registry knob at its default in prod, from the boot banners); F-147 (counter rebuild gives up on some mints, counters stay stale). 4.6 snapshot/recovery IN PROGRESS 2026-09-29 (prod now `955303912`, deployed 20:42Z, includes T47 #2903, F-146 fix #2911, cutover enable #2895): **F-148 prod Redis 97.7% full → Anand opened `fix-02-redis-registry-mirror.md`; step 1 LIVE 2026-09-29 (limit 5Gi in place, maxmemory 2600mb → 74.7%), persist PR st#2916**; F-149 Redis has no password; F-150 Redis OOM-killed 09-27. T47 first prod reading recorded; T49-T51 IN PR st#2915. 4.6 DONE 2026-09-29: 20:42Z deploy traced (handover gap 0, freeze 3.6 s, pre-boot 73 s); **F-151 restart replay skips every non-pump.fun-curve trade (empty `creator`)**. 4.7 DONE 2026-09-30 (prod `0450a8009`): **F-153 shared event_index bands drop real trades (~37/h, fix waits on cutover slot 452,000,000; R-001 overturned)**, F-154 T9 mislabels collisions as double-applies (F-039 still unmeasured); F-020 measured (T3: ~9 out-of-order fills/h, 95% router). 4.8 DONE 2026-09-30: token `FWgY…pump` traced RAM ↔ Redis ↔ ClickHouse; counters, anchor, identity agree; F-155 rolling windows 7 trades / 1.86 SOL short while lifetime counters exact. §9 failure modes (15), §10 open unknowns (U-2..U-14), §11 WHAT THIS DESIGN ASSUMES (A-1..A-18) written 2026-09-30. **PHASE 3 DONE 2026-09-30** (`03-state.md`). **Phase 4 (storage) STARTED 2026-09-30** in `04-storage.md` (brief `04-storage-BRIEF.md`), prod `0450a8009`: 5.1 storage map written (66 objects: 58 tables, 7 MVs, 1 view; MVs fold at insert time so only pre-insert dedup protects derived tables; `pulse.trades` read 70.86 TiB/24h, 99.6% by st-indexerd itself; memory corrections: `trades_v2` gone, `candles_1m` backfill alive). Anand: go table by table, end to end. **A1 `pulse.trades` DONE** (§2.1): one writer, 4-guard chain, T13 0 unjudged (F-041 held on this pod), 0 unmerged dupes, F-067 fix live (9,135 misdated rows left, not doubled), F-153 cutover ~12h away; **F-156** (create/graduation/7-day-backfill rows dropped silently on a full writer channel, 28 sites); T52 PROPOSED. **Phase 4 re-check 2026-10-03 on prod `9708c2e71`:** writer healthy, F-041 filters hold, F-153 fixed from the cutover (0 LaunchLab band-0 rows since 10-01), F-156 PARTIAL (backfill part fixed by #3030, live sites remain), T52 still not built. **2026-10-03 sweep (Anand: find more issues, live data only):** F-176 filed (non-PumpSwap trades stamped with the previous slot's block time → 1 s candles one second early vs chain/Axiom; TRE-5771, assigned Anand); six investigation lanes (candles/prices, trades integrity, token cards, platform Postgres, user-facing errors/API, infra/CH/Redis) running against prod, results to be adjudicated into FINDINGS.md / TELEMETRY.md the same day. Lane F and Lane E adjudicated 2026-10-03 ~08:45Z: **F-177..F-195 filed** (S1: F-192 Privy mapping misses block manual swaps; S2: F-177 Redis restarts into a 2000mb cap below its 2.29 GB dataset, F-178 Helius credits 130% of plan, F-179 counter-rebuild timeouts 1-2.4k/day = F-147's mechanism, F-189 botd lag → user_resync storm → 1.1 M holdings calls/day, F-190/F-191 bots failing every trade for days, F-193 auto-tune not running, F-194 AI market tool withheld; S3/S4: F-180..F-188, F-195); T53-T61 PROPOSED; OQ-S1..S8 opened in FINDINGS Open questions. Lanes A, C, D adjudicated ~09:00Z: **F-196..F-215 filed** (S1: F-196 PumpSwap pool-sized fills priced without V → false crash wicks, F-210 served holder top10% days stale and wrong on chain; S2: F-197 ATH summary vs candles 785 mints, F-198 one SOL/USD rate for the whole USD chart, F-202 bot hard-delete cascades trades + fee ledger, F-208 re-adoption rewrites card identity, F-209 2,384 wrong creators, F-211 holder book sums > supply on 38% of complete books, F-213 1,098 traded mints without a card; S3/S4: F-199..F-201, F-203..F-207, F-212, F-214, F-215); F-028/F-122/F-123/F-132/F-147/F-190 annotated; T62-T69 PROPOSED; OQ-S9..S16 opened. Lane B (trades integrity) still running; round 2 launched on the cheap chain checks. Lane B adjudicated ~09:20Z: **F-216 PumpSwap bundles lose every fill after the second (max event_index 2 over 1 M sigs), F-217 known-pool non-dust PumpSwap fills vanish from trades AND trades_unpriced (~3%), F-218 deferred-fill replay dead (7 of 1.09 M)**; F-153 cutover verified working (~12.4k legs/day recovered), F-001 0 phantoms in 100 slots, F-045/F-085 re-observed; T70-T71 PROPOSED; OQ-S17..S20. Round 2 adjudicated ~09:30Z: OQ-S9 REFUTED (V-less pools are correct; F-196 narrowed to band failures on V > 0 pools), OQ-S10 confirmed (card shares the vet), F-203 cause = `.abs()` sign loss (T63 retired), F-206 cause = `bot_id_of` nil fallback, OQ-S2 = ack gate not a bug, F-210 mechanism corrected (right at write, never refreshed after a bundler dump), OQ-S3 benign → F-219 (S4). Lane H adjudicated ~09:50Z: **F-220 stuck pending rakeback claim blocks a user forever, F-221 payout float ran dry 09-28 (45 failed claims / 11 users) + no rent guard (38 more), F-222 deposit ledger ignores fees/refunds, F-223 external-inflow sells realise $0, F-224 WSOL as a token position, F-225 realized USD re-priced daily**; F-202 money measured (~6.14 SOL of fees orphaned by deleted bots), F-028 extends to `fee_ledger`; T72-T73; OQ-S21..S24. Rakeback/fee/points arithmetic otherwise verified exact. Lane G adjudicated ~10:05Z: **F-226 (S1) idle cards serve frozen 5m windows for minutes (decay sweep starvation; F-155 over direction), F-227 PumpSwap windows record only the netted leg (F-155 short direction), F-228 displayed lifetime counters lose increments**; T75-T76; OQ-S25..S28. **Sweep closed 2026-10-03: F-176..F-228 (53 findings), T53-T76, OQ-S1..S28; 8 lanes + round 2.** **2026-10-23 fixing-linear-50 batch 04 (session 39c472f5):** F-048 verified FIXED in prod (`1fbc17121`; TRE-5321 handed to Anand). F-041 DONE (TRE-5314: closed by R12 band + TRE-4220 probe + issue 10 write log + issue 1 reconcile; 5 boots, 0 non-live unjudged; residual OQ-S32). F-032 DONE (TRE-5305: fixed by st#3429 sampling; channel_full 0 for 11 d; sink series blind under sampling, OQ-S31). F-005 DONE as designed for frame-driven legs (TRE-5278: signal buys 588/588, all frame-path sells stamped; remaining NULLs are manual/write-off/timer/heartbeat paths; chain join 0 skipped of 1,197 slots; heartbeat-exit stamping = product decision OQ-S34). All three handed to Anand, no build. F-063 (TRE-5336): fix in PR st#3876 → dev (new rule HeliusStreamABlockMetaOnly = T78, promtool tests, Greptile check passed, lint red on dev-wide fmt drift; merged to dev 2026-10-24 13:08:50Z, applied to prod ~13:20Z, rule live health ok 13:25Z, 0 fires; F-063 FIXED). Batch 04 complete: 4 already solved/handed, 1 PR open. **fixing-linear-50 batch 02 (session 46c1c024, 2026-10-23, prod `1fbc17121`):** F-082 routing already solved by st#3257 (402 = Anand's billing decision), F-045 ALREADY SOLVED (J7 0 missing rows in 2/2 hours; st#3214 + st#3401), F-016 NOT_DONE and worse (a 1,067 writes/h, saturated quote set; design A/B/C to Anand), F-039 latent (T9 live>live 0; slot-aware dedup design B/C to Anand); U-16..U-19 opened in 03-state §10; F-188 cause found (Loki 400 on >256KB staging lines drops whole promtail batches; 0 drops/24h today), fix st#3871 open → dev, helm apply = Anand.
**Canary re-read 2026-09-28 19:45Z** (prod rt-canary, 27 h pod): transport steady state is clean - 61,739 complete tape checks, 0 errors, seq_gap 8 total (vs ~22,267/day before the 09-22 fix), p99 hop latency 10 ms redis / 16 ms ws. But **F-112 (new, S2)**: all 2,278 lost tape rows (0.179% of 1.27M) fall in the first ~15-45 s after a subscribe, never in steady state. **T48 MERGED 09-29 and LIVE IN PROD** (st#2876): `ws_subscribe_to_first_frame_seconds` / `ws_subscribe_outcome_total` / `ws_subscribe_room_activity_total`, both families split by room activity so `ended_silent` + `producing` isolates a real delivery fault; it decides between F-112's two causes (room not live at subscribe vs live room withholding its backlog) on REAL user traffic. **ANSWERED 2026-10-02: cause 1. First `room_bar` p50 0.22 s on a live room vs 22.5 s (p99 44.7 s) when the room is `quiet` at subscribe, and `{producing,ended_silent}` = 0 of 371 — so nothing is withholding; the room simply is not up when the user opens the page. Next: why a subscribe does not create the room (interest is HTTP-only, 600 s TTL, and the viewer refcount has no callers).**
**Reliability track (2026-10-02):** `architect/ws/live-terminal-reliability-plan.md` (WS program, own folder since 2026-10-02) — the plan to make an open terminal never silently stop, built on F-112/T48/the WS audit, re-verified against dev + prod the same day. Verdict: targeted structural fix on room lifecycle (W1: a subscribe creates and protects the room), not a delivery rewrite (G2 = 0 of 813). Awaiting Anand's go per workstream.
**Prod re-verification (2026-10-03):** every finding re-verified against prod `200010ba4` (FINDINGS.md "Prod re-verification 2026-10-03"); 39 Linear issues closed as Done with evidence; new F-229 (backfill-healed holes missing ~90-95% of PumpSwap fills), F-230 (window-tracker capacity never shrunk); OQ-S29 (cutover card divergence) and OQ-S30 (crash resume on before its Step 5 checks) added as open questions; TELEMETRY.md "Results 2026-10-03 prod re-verification sweep"; `03-state.md` U-2/U-3/U-4/U-7 answered, U-15 added.
**Scope:** the whole user-facing data path, chain to rendered pixel.

This folder holds the redesign program. This file is the plan; each phase gets its
own file as it is completed.

---

## 0. Why we are doing this

Over two days of investigating live user complaints we found roughly **24 distinct
defects** in the path that carries data to a user. They sort like this:

| Class | Count | What it means |
|---|---|---|
| Logic that was right once and drifted | ~8 | Runs fine, returns a plausible answer, answer is wrong |
| Guarantees that are fiction | ~5 | Code documents a promise nothing enforces |
| Observability that lies | ~6 | Reports healthy because an absent signal reads as zero |
| Coverage never built | ~3 | A venue or path nobody wired up |
| Genuine configuration | ~2 | Room cap, Redis memory |

**Only two were configuration.** The dominant failure is not "broken" — it is
**confidently wrong**. A hardcoded destination string looks exactly like parsed
data. A counter that never fired has no series, so a dashboard reads "No data"
and nobody treats that as an alarm. A room with no subscribers looks identical to
a token nobody is trading.

Nothing crashed. That is precisely why none of it was known. Systems that fail
loudly get fixed in a week; politely-wrong survives for months.

### The one structural cause

**Where two things should agree, nothing checks that they do.**

- We parse a migration's pool address correctly and *guess* its destination
  separately, from the same event, and never compare the two. They disagreed for
  119 tokens in one day.
- The indexer knows what it ingested; the ws-server knows what it delivered.
  Nothing subtracts one from the other.
- Rooms have a capacity and viewers have a count. Nothing verifies the count is real
  — it has no callers at all, so the "never evict a watched room" guarantee is fiction.

Every one of these bugs lives in the **gap between two components that are each
individually correct**. That is an architectural property, not a collection of bugs,
and it is what the redesign has to remove.

### What actually works, so we spend effort in the right place

Worth stating plainly, because it bounds the redesign:

- The transport (Redis → ws-server → browser) is genuinely lossless. Verified, not assumed.
- Per-user fact sequencing ran 612,000 events with zero anomalies.
- The decoders parse trades correctly across every live venue — including the pool
  address in the very event whose destination we then guessed wrong.
- The raw data in ClickHouse has been correct every time it was checked against a
  user complaint.

**The data is good. The layer that decides who gets it live, and whether anyone
noticed it stopped, is what needs rebuilding.**

---

## 1. The rule

> **Understand everything first. Redesign second. Build third.**

We have just proved the mental model was wrong in several places. Redesigning now
would mean designing against assumptions we have not checked, which is the exact
mistake that produced the current state.

**Phase 10 (redesign) does not begin until Phases 1 through 9 are complete.**

---

## 2. What "deeply understood" has to mean

Without a definition we will declare a phase done and be wrong again. A phase is
understood when, for that segment, we can:

1. **Trace one real record through it**, with actual production values at each step.
   Not a diagram — a specific trade, with its signature and timestamps.
2. **Name every buffer, cap, TTL and interval**, with its default *and* its live
   production value. The two differ more often than anyone expects.
3. **State what it assumes.** The invariants the code relies on, especially ones that
   could silently stop being true: a program upgrade, a new venue, volume growth.
   **This is the most important output of every phase** — every bug we found was a
   broken assumption, not bad code.
4. **Describe how it fails**, and what that failure looks like *from outside*.
   If the answer is "it looks fine", that is the finding.

Every phase document ends with a **"WHAT THIS DESIGN ASSUMES"** section. The
redesign then falls out of those sections instead of being invented on top.

### Evidence standard

- Every claim about code cites `file:line`.
- Every claim about production carries the query and its result.
- Findings are labelled **CONFIRMED** (verified), **INFERRED** (read but not observed),
  or **UNKNOWN**.
- **An explicit "I could not determine X" is more valuable than a confident guess.**
  A wrong claim in this document is worse than a missing one, because the redesign
  will be built on it.

---

## 3. The phases

Each boundary is where ownership or technology genuinely changes, not an arbitrary split.

### Phase 1 — Source

How chain data reaches us at all.

- Helius LaserStream: which streams and subscriptions, how many connections
- What a raw message contains
- Slot ordering, duplicates, and what guarantees we actually get
- Resume and reconnect behaviour (`ST_RESUME_FROM_SLOT` and friends)
- Gap detection and healing: `pulse.ingest_breaks`, `slot_expected`, the watermark
- Any other source: RPC, the tee, direct paths
- What is configured in production *right now*, read from the live deployment

### Phase 2 — Decode

Raw bytes to a typed trade.

- Every live venue: program id → decoder function → file:line → instruction shape
- What a decoded trade contains, field by field
- **Which fields are parsed, which are derived, and which are guessed** — we already
  know `target_dex` is guessed from an instruction version; find every other instance
  of that pattern
- Decimals: how resolved, the fallbacks, what `token_decimals_known = 0` means downstream
- Price and market-cap computation
- Graduation and migration detection per launchpad, and which launchpads have none

### Phase 3 — State

The in-RAM truth.

- The token card: every persisted field
- Token phases and what moves a token between them
- The column indexes and their sort keys
- Every cap, TTL and eviction path, with constants and env overrides
- Snapshot and crash recovery: what `registry:snapshot` holds, write cadence,
  the write fence, the boot hydrate and its age gate

### Phase 4 — Storage

What survives a restart and what serves history.

- Every table in `pulse` that the user path depends on, with its schema and engine
- The write path from indexer to ClickHouse: batching, backpressure, failure handling
- Materialized views and candles: what is raw versus derived
- The trade-off surface: retention, tiering, partitioning
- Where the API reads from, and when it prefers RAM over ClickHouse

### Phase 5 — Realtime production

State becomes live frames.

- Room lifecycle: creation, interest, pre-warm, eviction, the cap
- How the system decides a token deserves to be live
- The room actor: coalescing, the shared sequence, the five frame kinds
- The ledger snapshots and who reads them
- What the ingest gate does and why it sits where it does

### Phase 6 — Transport

Process to process.

- All 20 Redis channels: who publishes, who subscribes, what traffic each carries
- Envelope formats per channel
- Leader election and the write fence
- Pub/sub semantics: delivery guarantees, what happens with no subscribers
- Backpressure and the failure modes of a full Redis

### Phase 7 — Delivery

Server to socket.

- Connection, auth, and session establishment
- Subscription model: what a client can ask for, and how the server tracks it
- The three lanes (control, reliable, paced) and what rides each
- Conflation, backlogs, and every drop decision
- Slow clients, kicks, and close codes

### Phase 8 — Client and render

Socket to pixel.

- The browser client: connection, subscriptions, capability negotiation
- Sequence tracking, staleness detection, repair and rehydrate
- Stores and hooks: how a frame becomes a candle and a tape row
- **The other two transports**: REST candle polling and the price lane, and why they
  fail independently of the WebSocket

### Phase 9 — Recovery and observability

Cross-cutting, and last on purpose.

- Every recovery path end to end: reconnect, resubscribe, resync, fact replay, refresh
- For each: detect → recover → verify, and whether the user's state actually becomes correct
- What is measured at every hop
- **The blind spots between hops** — which is where every bug this week lived

### Phase 10 — Redesign

**Gated on 1 through 9.** Produces the target architecture, the ownership model,
the contracts between components, and a migration order that does not stop the
platform while it happens.

---

## 4. Order and why

Phases 1 to 8 run in data order. Each phase's output is the next phase's input, and
you cannot understand a consumer before its producer.

Phase 9 is deliberately last. The blind spots only become visible once every hop is
known, and the gaps between components are exactly where this week's defects lived.

---

## 5. Open decisions

Recorded here so we can revisit why we chose what we chose.

| Decision | Options | Status |
|---|---|---|
| **Pace** | One phase at a time with review between, versus several in parallel | open |
| **Depth order** | Full depth phase by phase, versus a shallow pass over all nine first to find where the surprises hide | open |
| **Who researches** | Sequential, followable step by step, versus parallel agents: faster but visible only as finished reports | open |
| **Format** | One growing document, versus one file per phase | leaning one file per phase, numbered |

Recommendation on the table: a shallow pass over all nine first, then deep per phase,
sequentially, one file per phase.

---

## 6. Ground rules

1. **No code, except measurement.** Not in any phase from 1 to 9. The output is understanding.
   **Amended 2026-09-24 by Anand:** measurement-only code IS allowed, because several findings
   cannot be settled from code and existing data ("we can not just guess things, instead we can
   add things so that we can get solid proof"). Measurement code must not change behaviour: counters,
   histograms and rate-limited logs only, atomics on the hot path, every series present at zero from
   boot. Every metric added is recorded with its reason in `TELEMETRY.md`, and keeps being added
   wherever a phase suspects a bug. Fixes remain forbidden (rule 2).
2. **No fixes along the way, except fix plans Anand opens** (open: `fix-01-restart-and-heal.md`, `fix-02-redis-registry-mirror.md`). **Amended 2026-09-24 by Anand:** the plan-item-4.5
   problems (deploy/restart data loss, frozen watermark, healing) are fixed now, zero-downtime deploy first, under
   `fix-01-restart-and-heal.md`. Every other new defect is still only recorded. New defects found during research are recorded in the
   phase document and left alone. Fixing as we go is how we lose the thread.
3. **Verify, never recall.** Documentation drifts and has already lied to us. Code and
   live production are the only sources.
4. **Unknowns stay visible.** Mark them; never fill a gap with a plausible guess.
5. **Only TRUE findings go into `FINDINGS.md`, and every true one goes in the moment it is shown** (Anand, 2026-09-29 and
   2026-09-30). A finding is a defect whose claim has been verified: CONFIRMED (seen in code AND production/chain), or INFERRED
   only when the code itself plainly shows the defect (e.g. a missing check). A defect is never skipped because it looks
   "by design", "probably rare" or "later" (a missing agreement check between two things that should agree IS a finding).
   But an observation not yet shown to be wrong (an uninvestigated counter, a number that moved, a guess at a cause, intended
   design, comment wording) is NOT a finding: it goes in the phase document's "Open unknowns" list with what will settle it,
   and becomes a finding only once verified. On 2026-09-29 fifteen such items were written as findings and removed (R-006).
6. **Every metric goes into `TELEMETRY.md` in the same turn** it is proposed, built, changed, merged, deployed or read:
   catalogue row (exact names and labels, reason, finding it serves, status, PR), and prod numbers into "Results". A
   label set in the ledger must match what prod emits (F-135).
7. **All ledgers move together, in the same turn, before reporting done:** `FINDINGS.md`, `TELEMETRY.md`, the phase
   document (`0N-*.md`), and this file's Progress line. Say in the reply which files were updated.
8. **Every phase brief and every agent brief must restate rules 5-7** (copy them in; do not only link). An agent that
   cannot write to `architect/redesign/` (worktree isolation) must return the exact ledger edits in its report, and the
   session that launched it applies them in the same turn it receives the report.
