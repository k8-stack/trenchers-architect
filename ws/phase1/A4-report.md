# A4 — FE client: `room_lifecycle` in the realtime telemetry report (M13)

**Agent:** A4 · **Repo:** `trenchers_fe` · **Branch:** `obs/ws-p1-client` (off `origin/dev` @ `72142304d`) · **Date:** 2026-10-02
**PR:** https://github.com/TrenchersAI/trenchers_fe/pull/7310 (commit `ff57cfa4c`; labels at open: none, so no `autopilot-working` — not touched further per rule 7)
**Build (`pnpm install --frozen-lockfile && pnpm build`):** **pass** (`tsc -b && vite build` + all post-build guards, exit 0; `✓ built in 26.16s`)
**Tests (`pnpm test`):** all 7 telemetry test files + the 3 touched files green (216 + 87 tests). Full suite: 8557 passed; the worktree has no gitignored `.env`, so 150 files failed on `Missing required env var VITE_PRIVY_APP_ID` / `ECONNREFUSED :8080` until the repo `.env` was copied in — with it 149/150 pass; the 2 remaining failures are copy-string assertions in `src/components/ai-agent/ai-agent-page-tours.test.ts` (untouched file, pre-existing on `origin/dev`).
**Lint (eslint on the touched files):** clean.

Everything below was read from `origin/dev` of both repos; `file:line` are on the branch after the change (FE) or on `origin/dev` (solana-terminal).

---

## 0. Where the report lands (the server side, verified first)

- Route: `POST /telemetry/realtime` — `crates/st-api/src/routes/telemetry.rs:100` (`post_realtime_telemetry` `:215`), behind `ST_CLIENT_TELEMETRY`; body cap `MAX_BODY_BYTES = 12 KiB` (`:67`), 4 reports / min / IP (`:69`).
- Wire struct: `st_common::metrics_realtime::RealtimeClientReport` (`crates/st-common/src/metrics_realtime.rs:802-843`). **No `deny_unknown_fields`** (`:846` says so explicitly for `delivery_class`), so an unknown top-level field is ignored, never rejected — the same door `anomaly_details` and `dropped_sections` already use.
- Validation: `validate_realtime_client_report` (`:1082-1186`) checks every map key against the `RT_CLIENT_*` label arrays (`:136-306`) and rejects the WHOLE body with 400 on any unknown value. **Nothing I added goes into an existing validated map**: everything is under ONE new top-level field, `room_lifecycle`. Today's server drops it on the floor and counts the report `accepted`.

Therefore: **no server change is needed for the client to ship safely**, and **a server change IS needed before any of M13 is readable in Prometheus** (§4).

## 1. What was added — one field, five summaries

`RtReport.room_lifecycle` (`src/lib/realtime-telemetry.ts:135`, type `RtRoomLifecycle`). Every member is omitted when empty; the whole field is omitted when nothing was recorded. ~300 bytes fully populated (test pins `< 600` and "no mint string in it"). Position in `RT_TRIM_ORDER` (`:1397`): **after `worst_tokens`, before `connection`** — i.e. with the evidence, after all seven context sections (`latency, longtasks, network, delivery_class, clock_offset, room_silence, events`) that `trimReport` drops first.

| Member | Type | Closed set (labels file) | Answers | Recording site |
|---|---|---|---|---|
| `subscribe` | counts | `RT_ROOM_SUBSCRIBE_OUTCOMES = [acked, rejected, lost]` (`realtime-telemetry-labels.ts:537`) | what became of each `subscribe_room` on the wire: `subscribed` ack / `unsubscribed` while still wanted (the session room cap, F15) / no answer by `SUB_ACK_DEADLINE_MS` on a server that acks | `ws.ts:2838` (ack, routed by `parseChannel`, only when the registry still has the channel), `ws.ts:2850` (nack → `rejected`), `ws.ts:3050` (ack watchdog → `lost`); recorder `realtime-telemetry.ts:810/826/832` |
| `ack_latency` | histogram, `RT_LATENCY_BOUNDS` ladder (13 counts) | — | subscribe frame written → `subscribed` received, from the registry's own `requestedAt` read **before** `subs.ack` clears it | `ws.ts:2831-2839`; `realtime-telemetry.ts:813` |
| `first_frame.{trades,bar,stats}` | histogram per kind, **new ladder** `RT_FIRST_FRAME_BOUNDS = [0.1,0.25,0.5,1,2,5,10,15,30,45,60,120]` + Inf (`labels:571`) = the server's T48 `WS_SUBSCRIBE_FIRST_FRAME_BUCKETS` (`metrics.rs:5008`) minus its 0.05 rung, so both read on one ladder with `RT_BUCKET_COUNT` counts | `RT_ROOM_FIRST_FRAME_KINDS` (`labels:543`); `bar` groups `bar|live_bars|bar_reset` exactly as `eventForRoomKind` does (`firstFrameKindForRoomKind`, `labels:577`) | ack → the FIRST frame of that kind for that room, **once per kind per room** (the cold-open wait, not a frame rate). Measured from the subscribe when data arrived before any ack (data IS an ack, `ws-subscriptions.ts` `data()`). A reconnect's re-ack re-stamps the clock for kinds not yet seen | `realtime-telemetry.ts:936` inside `roomFrame`, fed from `ws.ts:2321/2323` |
| `state_seconds.{dead,idle,live}` | seconds (float, 3 dp), summed over rooms | `RT_ROOM_STATES` (`labels:549`); `RT_ROOM_IDLE_MS = 30_000` (`labels:562`, same 30 s as the server's T48 `quiet`) | per the spec: `dead` = acked, no DATA frame of any kind yet (control kinds `status`/`refresh` do not count — `isRoomDataKind`, `labels:594`); `live` = a `trades` frame in the last 30 s (or the first data frame, before any trade); `idle` = frames seen, no trade ≥ 30 s. Closed form (`settleRoomState`, `:881`): no timer, the room is live until `tradeClock + 30 s` and idle from there. Counted **only while the socket is open** (settled on every status edge, `setSocketStatus`, `:1040`), and nothing before the ack | `realtime-telemetry.ts:889/894/895`; settled at every data frame, ack, socket edge, unsubscribe and report |
| `terminal_open.{ok,failed,skipped,none}` | counts, **once per room** | `RT_TERMINAL_OPEN_RESULTS` (`labels:557`) | did the mount have a `/terminal/{mint}/open` result? `ok` = 200 with a valid candle part; `failed` = requested, no result (404, non-2xx, network error, 10 s deadline, malformed candle part, a throw); `skipped` = never requested (warm peek hit, in-flight warm, endpoint known unsupported); **`none` = no run for this mint within `RT_OPEN_MATCH_WINDOW_MS` (60 s) of the subscribe — the "opens without /open" population of w1-g1-design §3** | `terminal-open-prefetch.ts:197/227/238` (`skipped`), `:246` (`pending`), `:248/312/316/324/344` (`failed`), `:395` (`ok`) → `rtTerminalOpen`; resolved per room at its first data frame, its unsubscribe (a run still in flight then counts `none`) or the report (`resolveTerminalOpen`, `realtime-telemetry.ts:860`) |

Other plumbing: `restoreReport` folds back `subscribe`, `terminal_open` and `state_seconds` after a 429/5xx/network refusal (seconds are a plain sum, no double counting); the two histograms are lost like every other histogram (documented trade-off). `window.__rt().rooms[mint]` now also shows `state` (`unacked|dead|idle|live`) and `open` (`pending|ok|failed|skipped|none`) per room. `snapshot()` does not drain.

Behaviour change: **none**. `ws.ts` reads `parseChannel` + `subs.health` on control frames it already handles; `terminal-open-prefetch.ts` adds one call per return path; no control flow was altered. The `pending`-open bookkeeping is a bounded Map (32 mints, insertion-evicted).

Docs: module headers of `realtime-telemetry.ts`, `realtime-telemetry-labels.ts` (new section) and `terminal-open-prefetch.ts`; a new section at the end of `docs/realtime-telemetry.md` with the table above and the backend contract.

## 2. Tests (vitest)

- New `src/lib/realtime-telemetry-rooms.test.ts` — 29 tests: closed sets and ladder parity; ack count + latency bucket (incl. no-stamp ack); rejected/lost; drained by the report; first frame per kind from the ack / from the subscribe when data came first / not for cohorts, control kinds or unknown mints / reconnect re-ack; state time dead→live→idle with the exact split (4 s dead, 40 s live, 55 s idle), a trade extending the live window and one starting a new one, nothing before the ack and nothing while the socket is closed, sum over rooms + drain + survive unsubscribe; `terminal_open` ok/failed/skipped at first frame, `none` without a run, deferred while pending and classified at the report once settled, unsubscribe-while-pending = `none`, previous-visit run not matched, slow settle keeps the START stamp, bounded map; omitted when empty; snapshot state/open; restore counts+seconds not histograms; trim-order position; size bound (`< 600` bytes, no mint in it, whole report `< 3 KiB`).
- `src/lib/ws-realtime-telemetry.test.ts` → `describe("room lifecycle: subscribe acks (M13)")` (`:438`) — 5 tests through the real `TrenchesWsClient` with a fake socket: ack latency from the send stamp (120 ms → `sum_seconds ≈ 0.12`); no count for an abandoned or non-room ack; `unsubscribed` while wanted → `rejected` (and the existing `subscribe_error` still counted); no answer for 20 s on an acking server → `lost`; ack → `stats` first frame 2 s + 2 s `dead` + `terminal_open.none`.
- `src/lib/tradingview/terminal-open-prefetch.test.ts` → `describe("realtime telemetry: the run's fate (M13)")` (`:944`) — 4 tests: 200 → `ok`; 500 / 404 / malformed candle part → `failed`, and the open AFTER the sticky 404 → `skipped`; warm row → `skipped` while a joined run keeps the run's `ok`; in flight → `pending`. (The block imports its own module graph because an earlier test in that file calls `vi.resetModules()`.)
- All pre-existing telemetry tests (`realtime-telemetry*.test.ts`, 7 files, 216 tests) still pass.

## 3. Reading it (once the server reads the field)

Proposed series names (not yet in prod; §4): `rt_client_room_subscribe_total{env,surface,outcome}`, `rt_client_room_ack_latency_seconds_bucket{le}`, `rt_client_room_first_frame_seconds_bucket{kind,le}`, `rt_client_room_state_seconds_total{state}`, `rt_client_terminal_open_total{result}`.

- Cold-open split (G1.0 from the browser): `histogram_quantile(0.5, sum by (kind, le)(rate(rt_client_room_first_frame_seconds_bucket[1h])))` per kind, next to T48 `ws_subscribe_to_first_frame_seconds` by `activity`.
- The bypass population: `sum(rate(rt_client_terminal_open_total{result="none"}[1h])) / sum(rate(rt_client_terminal_open_total[1h]))`.
- Rooms that never deliver: `rt_client_room_state_seconds_total{state="dead"}` share, and `rt_client_room_subscribe_total{outcome=~"rejected|lost"}`.
- Until then, in a browser: `window.__rt().pending.room_lifecycle` and `window.__rt().rooms`.

## 4. Server change needed (NOT made — the lead schedules it)

In `crates/st-common/src/metrics_realtime.rs` (and `materialize_*` + `docs/architecture/st-common.md`):

1. Struct: add to `RealtimeClientReport`
   ```rust
   #[serde(default)] pub room_lifecycle: Option<RtClientRoomLifecycle>,
   ```
   with
   ```rust
   pub struct RtClientRoomLifecycle {
       #[serde(default)] pub subscribe: BTreeMap<String, u32>,          // acked|rejected|lost
       #[serde(default)] pub ack_latency: Option<RtClientBuckets>,      // RT_LATENCY_LE_LABELS (13)
       #[serde(default)] pub first_frame: BTreeMap<String, RtClientBuckets>, // trades|bar|stats, 13 counts
       #[serde(default)] pub state_seconds: BTreeMap<String, f64>,      // dead|idle|live
       #[serde(default)] pub terminal_open: BTreeMap<String, u32>,      // ok|failed|skipped|none
   }
   ```
2. Label sets (exact spellings, closed): `RT_CLIENT_ROOM_SUBSCRIBE_LABELS = ["acked","rejected","lost"]`, `RT_CLIENT_ROOM_FIRST_FRAME_KIND_LABELS = ["trades","bar","stats"]`, `RT_CLIENT_ROOM_STATE_LABELS = ["dead","idle","live"]`, `RT_CLIENT_TERMINAL_OPEN_LABELS = ["ok","failed","skipped","none"]`, and a new 13-rung `RT_CLIENT_FIRST_FRAME_LE_LABELS = ["0.1","0.25","0.5","1","2","5","10","15","30","45","60","120","+Inf"]`.
3. `validate_realtime_client_report`: one-level `check_counts` equivalent on `subscribe`/`terminal_open` (keys in set, `n ≤ RT_CLIENT_MAX_COUNT`), `check_buckets(ack_latency, 13)`, each `first_frame` key in the kind set + `check_buckets(_, 13)`, each `state_seconds` key in the state set with a finite `0 ≤ v ≤ 1e8`.
4. `record_realtime_client_report`: five families, labels `{env, surface, …}` like every `rt_client_*` family — `rt_client_room_subscribe_total{outcome}`, `rt_client_room_ack_latency_seconds_{bucket,count,sum}` (cumulative fold as `RT_CLIENT_LATENCY_BUCKET`), `rt_client_room_first_frame_seconds_{bucket,count,sum}{kind}`, `rt_client_room_state_seconds_total{state}` (`CounterVec` f64), `rt_client_terminal_open_total{result}`; materialize all label combinations at zero.

No FE change is needed when that lands: the client already sends exactly these keys.

## 5. Answer: every code path that mounts a terminal room WITHOUT `terminal-open-prefetch`

Facts first (all `trenchers_fe` `origin/dev`):

- There is exactly **one** `wsClient.subscribeRoom` call in the app: `src/hooks/use-terminal-room.ts:99` (`useTerminalRoom`). `src/lib/ws.ts:2217` `onRoomFrame` has two more consumers that **ride on** that subscription without creating one — `src/hooks/use-trades.ts:169` (the tape, `ROOM_TAPE`) and `src/lib/tradingview/trenchers-datafeed.ts:6720` (the chart's `live_bars`) — so they never mount a room on their own.
- `useTerminalRoom` has exactly **one** caller: `src/hooks/use-terminal-fast-paint.ts:143`, whose only caller is `src/pages/terminal-page.tsx:374` (`useTerminalFastPaint(mint)`, `mint` from `useParams`, `:221`). `TerminalPage` is mounted by the routes `terminal` and `terminal/:mint` only (`src/main.tsx:402-403`); there is no embed/iframe route and no other component mounts it.
- `/terminal/{mint}/open` has exactly **two** triggers, both inside that same page: `src/hooks/use-terminal-snapshot.ts:61` (`snapshotViaTerminalOpen`, gated `USE_TERMINAL_SNAPSHOT`, default **on**, `env.ts:239`) and `src/components/terminal/tradingview-chart.tsx:581` (`prefetchTerminalOpen`, gated `USE_PULSE_TERMINAL_CANDLES`, default **on**, `env.ts:227`), with `TradingViewChart` mounted by `terminal-chart-panel.tsx:696` from `terminal-page.tsx:1862/1989`.

So **no code path mounts a room while structurally bypassing the `/open` module** — a deep link (`/terminal/<mint>` pasted, bot timeline's `appNavigate(\`/terminal/${position.mint}\`)` at `trade-activity-timeline.tsx:548`, a Discover click) all land on `TerminalPage`, which runs both. The bot-timeline **hover** (`src/components/ai-agent/bot-timeline-hover-candles.tsx:56`) fetches one warm candle window over HTTP (`fetchTerminalCandlesReleasable`) and **mounts no room**. The "opens without `/open`" population is therefore made of mounts where the module **runs and self-skips, or runs and fails**, which is exactly what `terminal_open` now splits:

| Path | Result the client now records | Where |
|---|---|---|
| Warmed row: candle window already cached for the open resolution (board hover / visible-band warm `terminal-chart-warm-scheduler.ts:53` → `preload-terminal-chart.ts:145`; a restored persisted window at boot `main.tsx:113` → `terminal-candle-persist.ts:134`, i.e. **a reload of a recently viewed terminal**) | `skipped` | `terminal-open-prefetch.ts:226-228` (`hasCachedTerminalCandleWindow`) |
| Touch open: the intent warm's candle fetch still airborne | `skipped` | `:237-239` (`hasCoveringInflightTerminalCandleFetch`) |
| Backend answered 404 once this session (sticky `openEndpointUnsupported`) | `skipped` (the 404 itself: `failed`) | `:196-198`, `:310-313` |
| `/open` non-2xx, network error, backoff refusal (`pulseFetch`), the 10 s deadline on headers or body, a 200 with a malformed candle part | `failed` | `:314-317`, `:320-325`, `:341-345` |
| `useTerminalSnapshot` disabled (`VITE_TERMINAL_SNAPSHOT=false`) **and** the chart not mounted (`USE_PULSE_TERMINAL_CANDLES=false`) | `none` — the only configuration in which the module never runs; not the prod configuration | `use-terminal-snapshot.ts:44`, `tradingview-chart.tsx:569` |
| `/terminal` with no mint | no room (`useTerminalRoom` returns at `:93`) | — |

Important for G1: a **`skipped` open on a warmed row does NOT imply the indexer has a room**. The warm fills the browser's candle cache from `/candles` (`fetchTerminalCandles`, `preload-terminal-chart.ts:168`), which goes through `interest::mark` on the indexer only if that route marks interest (A1's M5 `source=candles` will say); the `/open` route — the one that calls `activate_for_viewer` (`http_server.rs:4457`) — is not hit for that mount. So the `skipped` share of `terminal_open` is the upper bound on the "no room until the first trade with interest / pre-warm" population, and the cross-read is `terminal_open{skipped}` vs A2's T48 `activity="never"`.

## 6. Open questions

1. `state_seconds` and `first_frame` are from a browser clock across one tab; they are summed over rooms and tabs by the server — fine for shares and p50s, not for per-session reasoning. If per-session is wanted it belongs in `worst_tokens`-style logs, not labels.
2. `terminal_open` matches an `/open` run to a room by mint within 60 s of the subscribe. The snapshot query starts its run on mount; the room hook subscribes in the same commit; the 10 s `/open` deadline is inside the window. A second `/open` for the same mint inside the window (a remount) overwrites the first — intended (latest run = this mount).
3. `lost` depends on `SubscriptionRegistry.serverAcks` (one ack seen on this connection); on a backend that never acks nothing is counted, by design (F15).
4. The pre-push hook's ssh-banner parse bug: pushed with `GREPTILE_SKIP=1` as the spec says.

---

## Round 2 (2026-10-02) — Greptile 3/5, two unresolved threads, both P1, both VALID

Read every thread via `gh api graphql` (reviewThreads on PR 7310): exactly two. Fixed in commit `3bdae3134` (pushed through the label gate — `autopilot-working` absent — origin head verified `3bdae3134`). Replied on both threads with the SHA and reasoning; neither thread resolved by me. Not merged.

| Thread | Verdict | What was wrong | Fix | Test(s) |
|---|---|---|---|---|
| `realtime-telemetry.ts:924` "Later waits start too late" | **valid** | `roomFrame` did `r.ackedAt ??= now` on the first data frame, so with data before any `subscribed` reply every LATER kind measured from that frame (stats +2 s, trades +10 s → 8 s) | `ackedAt` removed. Each room carries `waitFrom` (init = subscribe) + `dataSinceWait`; `roomSubscribeAcked` moves `waitFrom` to the ack **only while no data has arrived on this socket**; `socketOpened` restarts it (the re-subscribe is a new wait); `roomFrame` only reads it — one start per room for every kind, a late ack cannot shorten a wait. State accounting keeps its own `stateSince` | `measures EVERY kind from the subscribe when data arrives before any ack` (2 s / 10 s / 14 s), `a LATE ack (after data) does not move the start either`; the reconnect test now calls `socketOpened` |
| `realtime-telemetry.ts:870` "Requested opens look bypassed" | **valid** | with `VITE_TERMINAL_SNAPSHOT=false` the only `/open` caller is the lazy `TradingViewChart`; a room frame (or report) before its chunk loaded made `resolveTerminalOpen` count `none`, and `openCounted` froze it | "no run" is an answer only at the unsubscribe or at a report once the room is `RT_OPEN_DECIDE_MS` = 30 s old (new constant, `realtime-telemetry-labels.ts`; past the chunk load + the 10 s request deadline). A settled run still answers at once; a pending run still waits; pending-at-unsubscribe still `none` | `a run that starts AFTER the first frame (lazy chart) still answers for the mount`, `none … decided only once the mount had time to ask` (undefined at 0.2 s and 29.999 s, `none` at 30 s), `an unsubscribe with no run at all decides none at once`; ws-level test asserts deferral then `none` after `unsubscribeRoom` |

Docs: `docs/realtime-telemetry.md` table rows for `first_frame` and `terminal_open` updated. Section 1's `terminal_open` row above should be read with this amendment (resolution of `none` is now deferred).

**Build:** `pnpm build` pass (exit 0). **Tests:** the 7 telemetry files + the 3 touched files: 225 passed. eslint on touched files clean.

---

## Round 3 (2026-10-02) — Greptile 4/5, one unresolved thread

Read all threads (`reviewThreads` on PR 7310): T0 (`Later waits start too late`) was resolved by Greptile after 3bdae3134; the ONE unresolved thread is round 1's T1 `realtime-telemetry.ts:870` "Requested opens look bypassed" (outdated, no new Greptile comment on it; Greptile's PR-body summary flags nothing else).

**Verdict: valid residual.** 3bdae3134 covered the thread's first alternative (defer `none` 30 s); its second ("let a later matching run replace that provisional answer") was still open when `/open` starts AFTER a report already counted `none` (a chart chunk slower than `RT_OPEN_DECIDE_MS`) — `openCounted` froze it.

**Fix (commit `55b028896`, pushed through the label gate — `autopilot-working` absent — origin head verified `55b028896`):** `terminalOpen` retracts a room's provisional `none` when that count belongs to the current report window (`RoomState.openResult` + `openCountedEpoch` vs the recorder's `drainEpoch`, bumped by every `drain`) and the run started inside the match window, then resolves the room again from the new run (pending waits, settled answers). A `none` already drained has left the browser and is neither retracted nor re-counted: one answer per mount. Docs row updated in `docs/realtime-telemetry.md`.

**Tests:** `a run that starts after a provisional none retracts it while the report window is open` (none → pending → undefined → ok; nothing in the next window) and `a none already sent (drained) is not retracted or re-counted by a later run` in `realtime-telemetry-rooms.test.ts`. Telemetry suites (7 files + the touched files): 227 passed. `pnpm build`: pass (exit 0). eslint clean. Replied on-thread with the SHA (not resolved, not merged).
