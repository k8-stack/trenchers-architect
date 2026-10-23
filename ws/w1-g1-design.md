# G1 — "the chart is empty when I open a token": mechanism, the 2,000 cap, and the plan

**Written:** 2026-10-02 (W1.0 of `live-terminal-reliability-plan.md`) · **Status:** design, nothing built.
Every claim below was read from `origin/dev` or measured in prod today; `file:line` and the query are given.

---

## 1. Why there is a 2,000-room cap, in plain terms

A **room** is the live engine for ONE mint: a tokio actor with a 1,024-slot mailbox, 250 ms
coalesce buffers, a broadcast channel, and two ledger snapshots (traders, tape) in Redis.
It is what turns raw trades into the bar / tape / stats / cohorts frames a terminal renders.

Rooms live in the indexer's RAM — the same process that is already at ~17 GB of a 20 GiB
limit (F-100). So rooms must be bounded, and the bound is `DEFAULT_MAX_ROOMS = 2000`
(`prewarm.rs:25`, env `TERMINAL_MAX_ROOMS`, no override in prod — `rt_rooms_cap` = 2000).

How 2,000 was sized (`prewarm.rs:28-35`): keep the top **120 rows of each of 5 Discover
boards** warm so a click from any board lands on a running room — 600 worst case, boards
overlap — plus room for everything users open. Viewers get **256 extra above the cap**
(`INTEREST_ROOM_HEADROOM`, `rooms.rs:1125`) and are **never refused for capacity**; the only
refusal is an unknown mint (`viewer_room_allowed`, `rooms.rs:1180`).

What the cap is doing today (prod, 24 h): 100 % full; rooms created **9,169 by pre-warm,
2,865 by first-trade (`route_activate`), 43 by a viewer**; **3,897 LRU evictions**; **~10 rooms
have a live subscriber** fleet-wide. The budget is spent on speculative warmth, not on
viewers — and because of the headroom, **the cap does not delay a viewer. Raising it would
change nothing for G1.** (The audit's warning stands: do not raise it first.)

Why not room every trading mint? ~1,000 distinct mints trade every 5 minutes. The ingest gate
(`st-indexerd.rs` ~5880 / ~1012) drops every trade for an un-roomed, un-viewed mint before it
costs anything: **12,789,627 trades / 24 h** as `rt_events_dropped_total{hop="ingest",
reason="not_viewed"}`. That gate plus the cap IS the memory bound. The price is the subject of
this document: **a room created for a viewer starts empty.**

## 2. What actually happens when you open a token (verified path)

1. FE first paint: `GET /terminal/{mint}/open` (`terminal-open-prefetch.ts:37`,
   route `http_server.rs:7485`) → `open_viewed_room` (`:4457`) → `interest::mark` → 
   `rooms.activate_for_viewer(mint)` (`rooms.rs:2632`). For a mint the registry knows, the
   room exists **immediately**, at or above the cap (evicting an unviewed room if needed).
2. FE mounts the terminal room hook → `wsClient.subscribeRoom(mint)`
   (`use-terminal-room.ts:99`) → ws-server records it in `subscribed_rooms`
   (`manager.rs` SubscribeRoom) and **tells nobody** (F1b — still true).
3. The new room has no history: its mint's trades were dropped at the gate until step 1. It
   publishes its first frame on its **next coalesce tick with input** — i.e. on the next trade.
4. Chart history comes from the `/open` snapshot + the candles lane (ClickHouse), so the
   chart is not empty — the **live** lanes (tape, bar updates, stats) are, until step 3.

So the cold-open wait is **"time to the next trade after the room exists"**, and it is the
room-creation path (step 1) that already works for known mints. This corrects
`live-terminal-reliability-plan.md` §2, which named F1b as *the* cause: F1b is real, but for
a normal open the HTTP path covers it. F1b bites only when `/open` is skipped or fails.

## 3. The numbers behind G1, and what they are made of

`ws_subscribe_to_first_frame_seconds{event_type="room_bar"}` (T48, prod):

| at subscribe | p50 | shape |
|---|---|---|
| room was publishing (`producing`) | **0.37 s** (7 d) | 96 % ≤ 10 s; 2.5 % 15-120 s; 6 of 1,903 > 120 s |
| room silent ≥ 30 s (`quiet`) | **30.4 s** (7 d) · 9.4 s (24 h) | bimodal: half < 10 s, half 30-45 s; bar, stats and trades land **together** |

"Together" is the tell: nothing is slow inside the room; the room has nothing to say until a
trade arrives. `quiet` therefore mixes populations that need different answers:

| population | what it is | signal today | verdict |
|---|---|---|---|
| **idle token** | room live, token not trading for ≥ 30 s; first frame = next trade | none — indistinguishable | **benign**; a UI problem (show "live · last trade 42 s ago"), not a delivery one |
| **room created at open** | known mint, no room before `/open`; empty until next trade | `rt_rooms_created_total{trigger="interest"}` = 43 / 24 h | fast for hot mints, = idle-token wait for slow ones |
| **open without `/open`** | deep link / prefetch-only / `/open` failed → no room until pre-warm or first trade *with* interest | none | **F1b territory** — the control channel fixes this |
| **unknown mint** | `/open` refuses; room on first trade | `rt_events_dropped_total{reason="unknown_mint"}` = 0 / 24 h | not happening today |
| **ended with nothing** | `{ended_silent,quiet}` | **26 / 24 h** | unknown mix of the above |

**The split is unmeasured. Measuring it is step 0, because the fix differs per row.**

### 3.1 The canary's misses are a different thing

The rt-canary (top-20 busiest mints, rooms warm) still loses **every row for ~15-45 s after
each rotation** (`checked:22 missing:22`, then `93/91`, then clean — F-112 evidence). Today's
checks rule out the easy explanations: subscribe **not rejected** (`rt_canary_subscribe_total
{rejected}` = 0 / 7 d; it unsubscribes before subscribing, `main.rs:382-387`); a 10 s grace
window is already skipped (`TAPE_SUBSCRIBE_GRACE_SECS`, `main.rs:72`); room-frame conflation
on the ws-server is **7 frames / 24 h** (`ws_frames_conflated_total{path="room"}`); the
room's burst ceiling dropped **28 rows / 7 d** (`rt_canary_anomalies_total{dropped_n}`),
which cannot make 100 % of a window.

Leading hypothesis, **UNVERIFIED**: the first frames a fresh subscriber receives carry tape
rows **without signatures** (F18 documents that room tape rows can have an empty signature),
so the canary's `seen` set never matches the ClickHouse rows until live frames take over.
This is a separate forensics unit (§5, U-C). It must be settled before G4 is read as "loss".

## 4. The plan for G1

Order: measure the split → fix what the split says → make the subscribe robust → prove it.

**G1.0 — Measure the split (measurement only, this week).**
- ws-server: a third activity value **`never`** on T48 — this pod has *never* seen a frame for
  the mint since boot (the `room_last_frame_ms` map already knows). `never` ≈ "no room existed";
  `quiet` ≈ "room existed, token idle". One label value, no new map.
- indexer: `rt_viewer_open_total{room="existing"|"created"|"refused"}` at `open_viewed_room`,
  and `rt_viewer_room_first_publish_seconds` (room created for a viewer → its first published
  frame). This times the empty-room wait directly, per open, independent of the browser.
- Read after 48 h: G1 p50 per `never` / `quiet` / `producing`; `created` share of opens.

**G1.1 — Idle tokens: tell the user, do not pretend.** Per-mint staleness exists (F13 fixed,
`getMintLastUpdateAt(mint, feed)`). Render "live · last trade Ns ago" on the tape/stats
panels when the room is live and the mint is idle. No backend change. Removes the benign
half of the complaint without touching delivery.

**G1.2 — A viewer's room is never empty for long.** When `open_viewed_room` **creates** a
room, seed its tape ledger from the last N `pulse.trades` rows for the mint (the `/open`
snapshot already pays one ClickHouse read; extend it to seed `room_ledger::put_tape`), so
the first tape frame is the recent history, not nothing. Gate:
`rt_viewer_room_first_publish_seconds` p50 for `created` drops from "next trade" to the
seed time (< 1 s). **Read first what `/open` seeds today** — unknown, in §6.

**G1.3 — The subscribe itself reaches the indexer (F1b, F2).** The `room:interest` control
channel from `live-terminal-reliability-plan.md` W1.1 — ws-server publishes on the accepted
`SubscribeRoom` / release paths T48 already instruments; indexer marks interest, creates the
room (same `activate_for_viewer`), and feeds the `viewers` refcount that has no callers, so a
watched room is pinned. The pattern exists already for token data (`TokenSubHook` →
`birdeye:sub_ref`, `st-ws-server/main.rs:50-75`) and the indexer already runs a control
subscriber (`wallets:control`, `st-indexerd.rs:28532`). Flagged `ST_ROOM_INTEREST_WS`.
Gate: `never` population → 0; `rt_rooms_evicted_total{reason="lru_viewed"}` stays 0.

**G1.4 — Cap policy, only after G1.3 has a week of `rt_room_viewer_refcount`.** Viewed rooms
outside the LRU budget; LRU budget = pre-warm budget. Decide the number from data.

## 5. Units and gates

| Unit | Depends on | Gate (prod number that must move) |
|---|---|---|
| G1.0 measure | — | the three series exist at zero from boot; 48 h of data |
| G1.1 idle UI | G1.0 (to prove the share) | user-reported "stale chart" on idle mints → 0; no metric |
| G1.2 seed on create | G1.0 read of `/open` seeding | `rt_viewer_room_first_publish_seconds{created}` p50 < 1 s |
| G1.3 control channel | G1.0 | `ws_subscribe_to_first_frame_seconds{activity="never"}` count → 0 |
| U-C canary forensics | — | `rt_canary_tape_rows_total{missing}` → 0 outside deploys, or the canary corrected |
| G1.4 cap policy | G1.3 + 1 week | `rt_rooms_evicted_total{lru_viewed}` = 0; `rt_rooms_active` < cap |

## 6. Open unknowns (do not design past these)

- What `/terminal/{mint}/open` seeds into a newly created room today (tape? traders? nothing?).
- The split of the 26/day `{ended_silent,quiet}` and the 59/day `quiet` subscribes (G1.0).
- The canary's post-rotation miss mechanism (§3.1 hypothesis).
- Whether any FE path opens a terminal without `/open` (deep links, embedded views).
