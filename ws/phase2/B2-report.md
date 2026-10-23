# B2 — FE: an idle room is shown as live, not broken (G1.1) — report (2026-10-02)

Branch `fix/terminal-idle-state` (trenchers_fe, off `origin/dev` @ f2e66b23f = the merge of fe#7310).
PR: https://github.com/TrenchersAI/trenchers_fe/pull/7324 (to `dev`).

## Premise correction
The brief said fe#7310 (`room_lifecycle`) was not in dev yet. It is: `origin/dev` HEAD at branch
time is its merge commit (f2e66b23f). I still did NOT wire the recorder's per-room state into the
UI, as instructed: the status is driven by `getMintLastUpdateAt(mint, feed)` + the room
subscription's `ackedAt` through one exported selector, and the selector REUSES fe#7310's
`RT_ROOM_IDLE_MS` (30 s) so the two definitions cannot drift. The recorder's state can replace
the selector's inputs later without a component change (seam named in the component header).

## States, thresholds, wording (all behind `VITE_TERMINAL_IDLE_STATE`, default OFF)

| State | Definition (client, per mint) | Rendered |
|---|---|---|
| `none` | no ACKED `room` subscription for the mint (not subscribed / unanswered / refused / guest) | nothing |
| `pending` | acked < 15 s ago, no data frame yet | nothing (a cold room is allowed its first frame) |
| `dead` | acked, no data frame of any kind for ≥ `TERMINAL_ROOM_DEAD_MS` = 15 s after the ack | nothing from this line; the EXISTING affordances are untouched (header `Price · stale` label swap at 20 s via `useWsFeedStaleness`, global reconnect handling). The tape has had no stale strip since 2026-09-26 (owner's ask) and still has none |
| `live` | a `trades` stamp ≥ ack within the last `TERMINAL_ROOM_IDLE_MS` = `RT_ROOM_IDLE_MS` = 30 s, or frames but no trade yet for < 30 s since the ack | nothing new |
| `idle` | data frames since the ack (newest `price`/`trades` stamp ≥ ack) and no trade for ≥ 30 s | **"Live · last trade 42s ago"** — relative, ticking once a second (`formatAge`: 42s → 1m → …). When this socket has seen NO trade stamp ≥ ack for the mint: **"Live · no trades for 42s"**, counted from the ack (the longest quiet spell the client can vouch for). Tooltip: "The feed is live; this token has not traded recently" |

Data-frame = anything that stamps the `price` (bar / stats / token_price_tick) or `trades` feed for
the mint; control frames (`status` / `refresh`) never stamp a feed (`feedTypeForRoomFrame`), so they
cannot keep a dead room looking alive — same rule as the report. Stamps older than the ack belong to
a previous socket and are ignored (a reconnect restarts the clock, as the report's `waitFrom` does).

Divergence from the recorder, deliberate and small: the recorder's "live until first-frame + 30 s
when no trade" uses the FIRST data frame; the client registry only keeps the NEWEST stamp, so with no
trade the selector counts the 30 s from the ack. Same answer for any room older than 30 s.

Where it renders (inline chip in chrome that already exists; NEVER an in-flow bar above rows — the
reason the old tape strip was removed):
- tape, column variant: beside the pause mark at the far end of the filter-chip header
  (`trades-table.tsx:1226`);
- tape, stacked toolbar: in the chip cluster after the pause mark, trades tab only
  (`trades-table.tsx:1287`);
- header, desktop market-stat strip: last item after the seven metrics (`terminal-token-header.tsx:1388`);
- header, compact layout: first item on the Px / Vol line (`terminal-token-header.tsx:1224`).
- NOT rendered: the lone-`trades`-tab tape that has no toolbar at all (wide-chart bottom row, mobile
  `Trade` tab) — no chrome to sit in without overlapping a column label or shifting rows; the header
  strip shows the same status on every layout. Open question below.

Guarantees: no new network calls; no change to subscriptions (`useTerminalRoom` unchanged); nothing
added to the telemetry report; flag OFF = `null` render and no timer.

## Files touched (branch vs origin/dev)
New:
- `src/lib/terminal-room-liveness.ts` — pure selector `selectTerminalRoomLiveness` (:79), constants
  `TERMINAL_ROOM_DEAD_MS` (:42, 15 s), `TERMINAL_ROOM_IDLE_MS` (:44, = `RT_ROOM_IDLE_MS`), closed set
  `TERMINAL_ROOM_LIVENESS_STATES` = none|pending|dead|idle|live.
- `src/hooks/use-terminal-room-liveness.ts` — `readTerminalRoomLiveness` (:26, one read of
  `wsClient.getSubscriptionHealth("room", mint)` + `getMintLastUpdateAt(mint,"price"|"trades")`),
  `useTerminalRoomLiveness` (:71): 1 s `setVisibleInterval` (hidden tab skipped, catch-up on return),
  `setState` only on change, no timer while disabled.
- `src/components/terminal/terminal-room-idle-status.tsx` — the chip; header comment documents the
  three states, the flag, the selector seam and the layout rule.
- `src/lib/terminal-room-liveness.test.ts`, `src/components/terminal/terminal-room-idle-status.test.tsx`.
Modified:
- `src/lib/env.ts:254-270` — `TERMINAL_IDLE_STATE = parseBoolFlag(read("VITE_TERMINAL_IDLE_STATE","false"))`.
- `src/vite-env.d.ts:85-90` — typed env entry.
- `src/components/terminal/trades-table.tsx:57,1219-1227,1279-1289`.
- `src/components/terminal/terminal-token-header.tsx:19,1221-1224,1385-1388`.
- `src/locales/{en,es,pt-BR,fr,de,tr,id,vi,ru,uk}/terminal.json` — `terminal.roomIdle.lastTrade`,
  `.noTrades`, `.hint` (the i18n guard requires parity across all ten locales; build's `check-i18n` passes).
- `docs/realtime-telemetry.md:530-551` — "User-facing state" table under the Room lifecycle section.

## Tests
- `src/lib/terminal-room-liveness.test.ts` (9): closed set + shared threshold; `none` without an ack;
  `pending` → `dead` at exactly 15 s; stamps older than the ack ignored (reconnect); `live` with a
  trade < 30 s; `idle` at exactly 30 s measured from the trade while frames still arrive; frames but
  no trade: live for 30 s then idle from the ack with `tradeSeen=false`; a trade stamp older than the
  ack is not this socket's; a trades frame alone counts as a frame.
- `src/components/terminal/terminal-room-idle-status.test.tsx` (7, happy-dom, fake `wsClient`, fake
  timers, a fresh module graph per flag state): flag OFF (unset) renders nothing for an idle room;
  live → nothing; idle → exact text "Live · last trade 42s ago", `role=status`, ticks to 43s then
  "1m ago"; idle without a trade seen → "Live · no trades for 42s"; dead → nothing; pending and
  not-subscribed → nothing; live → idle on the tick → live again when a trade lands.
- Results: `pnpm install --frozen-lockfile` ok; `pnpm build` EXIT 0 (tsc -b, vite build, all dist
  guards incl. check-i18n parity); eslint clean on the new files (one pre-existing warning in
  trades-table.tsx:168); vitest: `pnpm test` 757/758 files, 11145/11147 tests pass; the 2 failures are `ai-agent-page-tours.test.ts` (Fleet Ask AI copy vs test), reproduced identically on a clean `origin/dev` checkout, unrelated to this change; the touched suites (16 new tests) and every terminal / i18n / hooks suite pass.
  Note: the worktree has no gitignored `.env`, so suites that load `lib/env.ts` need
  `VITE_PRIVY_APP_ID` in the shell (13 untouched suites, e.g. `ws-feed-staleness.test.ts`, fail
  without it on a clean checkout — pre-existing, not from this change).

## Open questions (for Anand)
1. Wording for the no-trade-seen case: "Live · no trades for 42s" (from the ack). Alternative is to
   read the newest tape row's timestamp (the tape already holds it from the snapshot) for a true
   "last trade Xm ago" even before this socket sees a trade — more truthful on the tape, not
   available to the header. Kept to the ws stamps per the brief; easy to add.
2. The lone-trades-tab tape (wide-chart bottom row, mobile `Trade` tab) carries no copy of the line
   (no toolbar; the only chrome is the sticky column header, where a chip would cover a label). The
   header strip shows it on every layout. If the tape must carry it there too, the options are a
   wider reserved header spacer (reflows the last column heading) or an overlay on the first header
   cell.
3. Dot colour: `bg-emerald-400/80` (used elsewhere for "complete/positive"); the stale badge's rule is
   neutral-only. Swap to `bg-white/40` if a green dot reads as a promise.
4. The 15 s dead threshold is a client constant (`TERMINAL_ROOM_DEAD_MS`); the recorder has no dead
   threshold (it counts dead seconds continuously). Fine for the UI; flagged so the numbers stay known.
5. Screenshots: not produced (no running app in this worktree); the PR body carries the exact wording
   and placement; Anand judges on staging with the flag on.

## Round 2 (B2b) — Greptile 1/5, five threads (2026-10-02)

Took over from the lost B2 session. Worktree re-created at the scratchpad path on
`origin/fix/terminal-idle-state` (3836b1070); every thread read in full via the reviewThreads
GraphQL; all five judged against the code; none resolved; nothing merged.

| # | Thread (file:line) | Verdict | Action |
|---|---|---|---|
| 1 | `terminal-room-liveness.ts:84-92` "Stopped room still reads live" (P1) | **valid** — `frameSinceAck` stayed true forever, so one frame + silence = `idle` ("Live · …") for good | second `dead` rule: `now - frameAt >= TERMINAL_ROOM_DEAD_MS` (15 s). Safe for a quiet-but-alive room: a viewed room heartbeats `live_bars` every 1 s (st-indexer `room_bars.rs:476-479`, `:1461-1466`); `stats`/`trades`/`cohorts` are change-driven (`rooms.rs:2035-2066`) |
| 2 | `use-terminal-room-liveness.ts:30-39` "Other channels mask room silence" (P1) | **valid** — `getMintLastUpdateAt` → `lastDataForKey` merges room + `token_data` + `price` entries (`ws-subscriptions.ts` `lastDataForKey`); the chart does `subscribeTokenData` (`terminal-chart-panel.tsx:293`) when pulse candles are off | new single-channel accessor `wsClient.getChannelLastDataAt(kind, key, feed?)` → `SubscriptionRegistry.lastContentFor`; the hook reads the ROOM entry only. One merged read kept on purpose: `priceStale` (see 4) |
| 3 | `use-terminal-room-liveness.ts:32-40` "Cohorts frames leave room dead" (P1) | **valid** — `feedTypeForRoomFrame("cohorts")` = null, so no per-feed stamp; the recorder's `isRoomDataKind` counts it | `Entry.lastContentAt` + `data(…, content)` 5th arg; the room path in `ws.ts` passes `isRoomDataKind(frame.kind)` (the report's own predicate), so the screen and the report draw the same line; control frames (`status`/`refresh`) still never count |
| 4 | `terminal-token-header.tsx:1385-1388` "Live chip contradicts stale price" (P1) | **valid as a guarantee gap** — nothing in the FE prevented both labels; in practice the server makes it near-impossible (every trade sets `dirty_stats`, heartbeat is a price frame) but the PR should not lean on that | selector input `priceStale`, computed in the hook with the header's own `computeFeedStale(getMintLastUpdateAt(mint,"price"), ackedAt, now, DEFAULT_STALE_MS.price)` (exported from `use-ws-feed-staleness.ts`); stale ⇒ `dead` ⇒ nothing rendered. Only residual: the header measures from its mount, the chip from the ack (the later), and the header polls at 5 s |
| 5 | `use-terminal-room-liveness.ts:75-90` "Previous token age briefly appears" (P2) | **valid** — `TradesTable`/header are reused without a mint key (`terminal-page.tsx:1613-1623`, `:1823-1827`); the first render after a prop change precedes the effect's re-read | state is `{ mint, view }`; the hook returns `none` whenever `held.mint !== mint`; the effect's first `check()` lands the new mint's reading on the next commit |

Commit `5fa0f873f` (one commit, pushed behind the label gate, `autopilot-working` absent).
origin/fix/terminal-idle-state = `5fa0f873fb1cbd6cf09ad8253392b01c25452c12`.
Replied on all five threads with file:line reasoning + the SHA (r4168625274 … r4168626247).

Files changed in round 2: `src/lib/ws-subscriptions.ts` (+`lastContentAt`, `data(…, content)`,
`lastContentFor`), `src/lib/ws.ts` (`isRoomDataKind` on the room path, `getChannelLastDataAt`),
`src/hooks/use-ws-feed-staleness.ts` (`DEFAULT_STALE_MS` exported), `src/lib/terminal-room-liveness.ts`
(+`priceStale`, two new `dead` rules, header rewritten), `src/hooks/use-terminal-room-liveness.ts`
(room-scoped reads, mint-tagged state), `src/components/terminal/terminal-room-idle-status.tsx`
(header comment), `docs/realtime-telemetry.md` (`dead` row + source paragraph + the one remaining
definitional gap vs the report), tests: `terminal-room-liveness.test.ts` (11, fixtures updated so frames
keep arriving), `terminal-room-idle-status.test.tsx` (11; +4), `ws-subscriptions.test.ts` (+2),
`ws-hardening.test.ts` (cohorts test extended + 1 new), NEW `src/hooks/use-terminal-room-liveness.test.tsx` (2).

Design constraints kept: flag `VITE_TERMINAL_IDLE_STATE` default OFF (untouched); no new network
calls; no change to subscriptions (`subscribeRoom`/`useTerminalRoom` untouched — the registry only
gained a stamp); the telemetry report is unchanged (the `isRoomDataKind` import is read-only reuse);
inline chips only (no layout change this round).

Build/test: `pnpm install --frozen-lockfile` ok; `pnpm build` EXIT 0 (tsc, vite, check-i18n parity);
eslint clean on the changed files (one pre-existing warning in `use-ws-feed-staleness.ts:88`);
`pnpm test` 758/759 files, 11156/11158 tests — the 2 failures are the pre-existing
`ai-agent-page-tours.test.ts` pair; the ws/terminal/hooks suites (238 tests across the 8 adjacent
files) all pass. The worktree got a copy of the main checkout's `.env` for the suites that load `lib/env.ts`.

Open questions added this round (for Anand):
6. The screen's `dead` is now stricter than the report's (`room_lifecycle` has no stopped-room or
   price-feed rule: a room that stopped is `idle` there and `dead` on screen). Documented in
   `docs/realtime-telemetry.md`. If the report should adopt the stopped-room rule, that is a Phase 1
   recorder change, not this PR.
7. `priceStale` measures from the ack; the header from its mount. Same rule, two clocks, a gap of at
   most the subscribe→ack time plus the header's 5 s poll. Collapsing them means the header reading
   the room's `ackedAt` too — a header change outside B2's scope.

### Round 2b — Greptile 4/5, "design-system requirement for the new indicator" (2026-10-03)

Greptile re-scored 5fa0f873f at 4/5, 0 threads, one note: "The new chip uses styling outside the
documented design tokens." The written rule is `docs/design-system.md` (listed in `.greptile/files.json`
with scope `src/components/**`): §1 Accent table — "PnL up / buy / live | `#2FE0A4` (`--color-pnl-up`)";
§4 text-opacity ladder — `white/45` is the muted rung (`/55` is not on it); §9 Rules of thumb 1-2 —
"Import the token… New hue → use `#4D68FF`. Neither → justify it in a comment."

Change (`src/components/terminal/terminal-room-idle-status.tsx` only): dot `bg-emerald-400/80` →
`bg-pnl-up` (the token already has that utility spelling in use, `bot-timeline-tune-aside.tsx:358`);
copy `text-white/55` → `text-white/45`; 11px caption size and `gap-1.5` already matched; header
comment names the rule. This settles round-1 open question 3: the dot is the system's `live` hue, not
a neutral — the rule reserves that token for exactly this signal.

Commit `0887d5836`; `pnpm build` EXIT 0; chip suites 24/24; eslint clean; pushed behind the label gate
(`autopilot-working` absent). origin/fix/terminal-idle-state = `0887d5836cf7a47cc556235e71333eafcff50ffd`.
PR body carries one line naming the rule and the change.
