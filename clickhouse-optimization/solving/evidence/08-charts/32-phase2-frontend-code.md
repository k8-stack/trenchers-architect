# 08-charts / 32: frontend code for phase 2 (USD companion, top-up, cadence)

Read-only. FE = `trenchers_fe` `origin/main` **f9308dd92** unless marked **prod 4bdab71a3** (read via `gh api ... ?ref=4bdab71a3`; Vercel prod since 2026-10-17 10:42Z). Backend = `solana-terminal` **f16360f82**.
Paths shortened: `pc` = `src/lib/tradingview/pulse-candles.ts`, `df` = `src/lib/tradingview/trenchers-datafeed.ts`, `cwh` = `src/lib/tradingview/candle-window-hit.ts`, `wsch` = `src/lib/tradingview/terminal-chart-warm-scheduler.ts`, `hs` = backend `crates/st-indexer/src/http_server.rs`.
Prod `pc` differs from f9308dd92 in only two lines (`pc:613` `sameSolBar` exported; `pc:3477` patch now `carryUsd`), so `pc` line numbers hold for prod.

Labels: **MEASURED (code)** = read in the code at that line. **INFERRED** = follows from the code but not observed. **UNKNOWN** = not settled by code.

---

## 0. Answer first

1. **A board row draws no chart.** Warm only fills the browser cache for the terminal chart opened later (plus an offscreen hover frame). Everything drawn from that cache is drawn in **USD market cap by default**. SOL mode never reads the USD legs. (MEASURED, §1)
2. **The USD companion is not needed at warm time.** If it is missing at open, the open path asks for it itself and waits at most 1.5 s. After that it paints SOL × current rate, and a repaint swaps in the trade-time USD when it lands. (MEASURED, §1.4)
3. **The biggest USD source is a memo bug, not the 30 s TTL.** On every covered cache hit, warm ones included, `awaitCachedUsd` asks for USD over `[from,to)` (`pc:3081-3083`). The memo matches only an earlier window with `e.to >= to` (`pc:740`). At 1S, `to` moves every second, so **every cache hit more than 1 s after the last ask sends a new 1,500-bucket USD read, even when SOL is not refetched**. That explains USD ≈ 2× SOL (226k vs 113k/day). (MEASURED code; the link to the prod ratio is INFERRED)
4. **Phase 2** needs (a) no companion on warm, (b) USD asked per missing bucket instead of per window, and (c) stale refetch starting at the settle mark instead of `from`. Spec in §2.4. Backend contract in §2.5.

---

## 1. U3: what a board row draws, and when the USD leg is drawn

### 1.1 Board rows draw nothing (MEASURED)
* None of the row components reads candles. `token-list-row.tsx:1240,1257,1267,1270`, `discover-panel-row.tsx:177-178,271,276-278`, `discover-table.tsx:257-258,360-361`, `chart-button.tsx:44,55-57` and `token-avatar-image-preview.tsx:87,134-136` only call `scheduleTerminalChartWarmIntent` or `useTerminalChartVisibilityWarm`. The only components that read candles and draw them are `terminal-chart-instant-preview.tsx:357,375,401` (terminal pane) and `bot-timeline-hover-candles.tsx:56` (bot tooltip). Found by `git grep readCachedTerminalCandles|fetchTerminalCandles|terminalCandleToTvBar` over `src/components`.
* The warm job is `warmTerminalChartForMint` (`preload-terminal-chart.ts:145-185`). It fetches the canonical window with `warm: true` and throws the answer away (`.then(() => undefined)`). Its own comment says: "this warm fetch is the ONE call that fills the visible board; the click then paints from cache".
* Pointer or keyboard intent also schedules an **offscreen pre-render** of the preview frame from cache (`wsch:556-591`, ladder at 280/750/1600 ms). It draws in `DEFAULT_DISPLAY_MODE` (`wsch:582`), so it uses the USD legs when they are cached and SOL × rate when they are not. This frame is shown only when the user clicks.

### 1.2 Display mode in the terminal chart (MEASURED)
* The default is USD market cap: `DEFAULT_DISPLAY_MODE = {currency:"usd", value:"marketcap"}` (`pc:396-399`).
* The setting is plain React state in the chart component, `useState<CurrencyMode>("usd")` (`src/components/terminal/tradingview-chart.tsx:452`), with value mode at `:466`. **It is not persisted.** Every mount starts in USD, and the choice carries across tokens only while the component stays mounted (`:455-459` comment). The toolbar toggle goes through `onCurrencyModeChange={setCurrencyMode}` (`:2255`).
* The instant preview always draws in `DEFAULT_DISPLAY_MODE` (`terminal-chart-instant-preview.tsx:377`).
* USD legs are read **only** in USD mode: `const usd = mode.currency === "usd" ? usableUsdOhlc(c.usd) : null` (`pc:465`). The comment says "SOL mode never reads them" (`pc:462-464`). A bucket without legs is drawn as SOL × `solUsd` (`pc:466-472`).
* SOL mode does not need the USD leg. The header and market-cap figures come from the card or stats frames, not from candles. (INFERRED: no candle `usd` consumer exists outside `terminalCandleToTvBar`, the hover tooltip `src/lib/bot-timeline-hover-candles.ts:88-90` and the datafeed's USD-mode repair.)

### 1.3 Is USD needed at warm time? (MEASURED + INFERRED)
* No. The warm answer is not drawn (§1.1). The first thing that draws it is the click, and the click path attaches legs on its own (§1.4). The only loss without a warm-time companion: a cached-paint first frame, or a pre-render, of a token whose history spans a large SOL/USD move is drawn at today's rate for the up to 1.5 s before the open's own USD answer arrives (INFERRED). At a 1,500 s 1S window the SOL/USD drift is negligible, so the frame would differ by far less than a pixel (INFERRED).

### 1.4 What happens if USD legs are missing when the user opens in USD mode (MEASURED)
* TradingView `getBars` → `fetchTerminalCandles` (non-warm, `df:3572`) → covered or `servableAtHead` hit → `awaitCachedUsd` (`pc:3081-3083`) → `enrichCachedUsd` (`pc:791-829`) sends `?unit=usd` for `[from,to)`. It waits at most `USD_HIT_WAIT_MS = USD_COMPANION_WAIT_MS = 1_500` ms (`pc:633`, `:730`, `:844-850`). Then it answers with whatever the cache holds: SOL bars, which convert at the series rate.
* A late answer lands through `applyUsdLegsToCache` (`pc:668-704`) → `announceUsdLegs` (`pc:1518`), a `usdOnly` merge that the painted-bar repair repaints (comment `pc:698-700`).
* A cold open (cache miss) goes through `startCandleFetch`, which sends SOL and USD in parallel (`pc:2146-2156`) and waits at most 1.5 s for USD (`usdLegsWithin`, `pc:2163-2167`).
* **So the time to draw the USD bars is about one USD round trip, capped at 1.5 s. If it is slower, the SOL × rate bars draw first and are repainted when USD lands.** Nothing breaks if the warm skipped USD.

---

## 2. P2: settle marks, `covered`/`stale`/`unsettled`, the full-refetch choice, revisions

### 2.1 How the cache knows which buckets are final (MEASURED)
There are two marks, and **neither one is the window memo**:
* **`settledThrough`** (`pc:1338`; doc `pc:1325-1337`) is a **client-side, time-based** rule. A bucket is final when its copy was fetched at least `CANDLE_SETTLE_SEC = 90` s after it ended (`cwh:48`, `candleSettledHorizonSec` `cwh:52-54`). It is set in `recordSettledThrough` (`pc:1369-1394`): `answeredFinal = max(addFrom, min(addTo, fetchedAt - 90))`, and it advances **only when the answer starts at or before the bucket that holds the current mark** (`pc:1389-1393`; a disjoint answer replaces the mark, `pc:1384-1387`).
  * It ignores the server's `complete_to`. The comment at `cwh:38-40` says "the `/candles` response does not carry the marker (checked 2026-09-23)". That is **out of date**: the backend now sends `complete_to` (`hs:931-934`), and also on USD responses (`hs:1786`).
* **`provenThrough`** (`pc:1350`, `recordProvenThrough` `pc:1403-1416`) is the server-proven mark. It comes from `answerProvenTo` (`src/lib/tradingview/first-paint-truth.ts:76-96`), which uses the response's `complete_to` when present (`:95-96`). `complete_to` reaches the merge as `completeTo: data.complete_to` (`pc:2214`, `:3545`). It gates only the first paint and the reset logic, **not** refetch decisions.
* USD answers: `parseUsdCandlesAnswer` (`pc:517-545`) reads `unit`, `mint`, `usd_from` and `candles`. It **ignores `complete_to` and each bar's `provisional`**. USD legs carry no mark of their own. They attach by `ts` to a SOL bar and are kept only while that SOL bar is unchanged (`sameSolBar` `pc:613-622`, `carryUsd` `pc:607-610`, `applyUsdLegsToCache` `pc:681-692`).

### 2.2 What `covered`, `stale`, `unsettled` mean in code (MEASURED, `cwh:200-218`, `pc:2925-2939`)
* `covered` = `seg.from <= from && seg.to >= to - resSec`: the segment holds the whole window except possibly the forming bucket (`cwh:152-159`, `:209-210`).
* `servableAtHead` = the segment holds the history start, the window reaches the last 2 buckets, and `to - seg.to <= 90` s (`cwh:211-215`, `LIVE_HEAD_GAP_TOLERANCE_SEC` `cwh:82`).
* `stale` = `now - seg.at >= CANDLE_CACHE_TTL_MS (30_000)` (`cwh:216`, `:30`). `seg.at` is refreshed by **every** merge, head top-ups included.
* `unsettled` = `to > settledThrough` (`windowReachesUnsettled`, `cwh:60-65`; computed `pc:2938-2939`). For any window ending at now, this is always true.
* `historyAnsweredWithinTtl` (warm only) = an earlier ask reaching at least as far back landed within 30 s (`pc:2965-2974`).

### 2.3 Where the full-window refetch is chosen (MEASURED)
* `pc:2999-3001`: `needsRefetch = warm ? (!covered && !servableAtHead && !historyAnsweredWithinTtl) || (stale && unsettled) : !covered || (stale && unsettled)`.
* `pc:3053-3056`: `firstUnsettled = floor(settledTo/resSec)*resSec`, and `topUpFrom = CANDLE_REPAINT ? firstUnsettled : floor((seg.to-1)/resSec)*resSec`.
* **`pc:3057`: `let refetchFrom = covered || stale ? from : Math.max(from, topUpFrom);`** Both `covered` and `stale` fall back to the full `from`.
* `pc:3058-3071`: the live poll's `reconcileUnsettled` widening (lane only).
* `pc:3072`: `startCandleFetch(key, mint, {res, from: refetchFrom, to, warm, lane})`. That call also sends the USD twin for `[refetchFrom, to)` when `lane !== true` (`pc:2146-2156`).
* `pc:3081-3083`: **after** that, and **on every hit whether or not it refetched**, `awaitCachedUsd(key, mint, res, from, to)` runs for the full window.
* The comment at `pc:3025-3036` explains why `|| stale` was added. Without it, a stale and head-gapped re-open took the head top-up from `seg.to`, which stamped `at` and left the interior unrevalidated. With `CANDLE_REPAINT` on (the default, `src/lib/env.ts:546`), the top-up starts at the **settle-mark bucket**. That re-reads every bucket not yet final and advances the mark contiguously (`pc:1389-1393`). So the regression the comment describes cannot happen through a settle-mark top-up (INFERRED).

### 2.4 Phase-2 change spec (minimal)
**2a: stop the per-second USD re-ask (largest, simplest).**
* Change `usdAskedFor` (`pc:732-749`) from "an entry whose window covers `[from,to)`" to "every bar in `[from,to)` that is before the settle mark already has usable `usd`, or an in-flight entry covers `[firstMissing, to)`".
  * Concretely, in `enrichCachedUsd` (`pc:791`), compute `firstMissing` = the smallest `c.ts` in `[from, settledThrough)` with `!usableUsdOhlc(c.usd)`. If there is none, return immediately. Otherwise ask `[firstMissing, to)`.
  * The head (`>= settledThrough`) is left to SOL × rate, exactly as for the live poll (`pc:2140-2141`, "its head buckets traded at about the current rate").
* Skip the companion entirely when `warm === true`: in `startCandleFetch` (`pc:2147`, add `&& opts.warm !== true`), and in the covered-hit branch (`pc:3081`, add `&& warm !== true`).
  * `bot-timeline-hover-candles.tsx:56-59` passes `warm: true` but **draws** USD (`src/lib/bot-timeline-hover-candles.ts:88-90`). It must either drop `warm` from its companion decision or accept SOL × rate for its 88 px tooltip line.

**2b: top-up instead of a full refetch on `stale`.**
* `pc:3057` becomes: `refetchFrom = !holdsHistoryStart ? from : Math.max(from, firstUnsettled)` (with `CANDLE_REPAINT`), where `holdsHistoryStart = seg.from <= from`.
  * This keeps the full read only for a real coverage gap (`!covered` because the segment starts late).
  * Every `stale && unsettled` revalidation reads `[firstUnsettled, to)`. At 1S that is ~92-122 buckets instead of 1,500 (bucket counts from `cwh:120-123`).
* The USD twin of that top-up then covers `[firstUnsettled, to)`. With 2a, the covered-hit enrichment finds no missing settled legs (they were attached on an earlier read), so no full-window USD read follows.
* `recordSettledThrough` already advances on a top-up that starts at the mark bucket (`pc:1389-1393`). No change is needed there.
* Optional: feed the server's `complete_to` into the settle mark. Use `max(fetchedAt - 90, complete_to)` in `recordSettledThrough`, or the tighter `provenThrough` mark that already exists. This shortens the top-up from ~90-120 s to a few seconds. It is safe only under the contract in §2.5.

### 2.5 How revisions reach the cache today (MEASURED), and the backend contract phase 2 needs

| Signal | FE handler | Effect on cached SOL bars | Effect on USD legs |
|---|---|---|---|
| `bar_reset {from_ts}` (room) | `df:7683-7691` → `scheduleServerReset` (`df:6693-6710`) → probe `readTerminalCandleWindows` (`df:6520-6523`; `pc:3346-3394`, up to `SERVER_BAR_PROBE_MAX_WINDOWS = 3` windows, `server-live-bar.ts:265`) | Unchanged on screen: `forgetUnverifiedTerminalCandles` (`pc:3400-3429`) drops **other** resolutions and unread ground, then `patchCachedTerminalCandles` (`df:6599-6616`). Differs: swap `prepareTerminalCandleReload` (`pc:3499-3557`), which **invalidates the whole mint cache** (`pc:3533`) and merges the canonical read. | Every probe window and every swap sends its own USD companion (`usdCompanionFor` `pc:3316`, `:3513`; `withUsdLegs` `pc:856-864`). |
| `bar_patch` (room, caps `src/lib/terminal-room.ts:319`) | `df:7693-7700` → `applyBarPatch` (`df:7592-7666`) → sparse `patchCachedTerminalCandles` (`pc:3443-3491`) | Patched buckets are replaced in place. A non-contiguous patch returns `false` (`pc:3489-3490`), and the caller then calls `scheduleServerReset("bar_reset", firstTs)` (`df:7634`), which is one read. | f9308dd92: legs of patched buckets are **dropped** (`pc:3477` `byTs.set(c.ts, c)`, and `liveBarToCandle` carries no `usd`, `server-live-bar.ts:192-209`). Prod: `carryUsd` keeps legs only when the SOL bar is unchanged (prod `pc:3477`). |
| `trades_retracted` | `src/lib/live-retract-chart.ts:70-86` → `reset(fromTs)` = `scheduleServerReset("retraction", ts)` (`df:7160`) | Same read path as `bar_reset` (SOL series, not server-led). | Same as `bar_reset`. |
| `refresh` / reconnect / resume / lost frame | `df:7826-7850` → `scheduleServerReset` | Same as `bar_reset`. | Same. |
| `marks_patch` | `src/components/terminal/tradingview-chart.tsx:2078-2081` (trade marks only) | none | none |
| `candle_revision` | **no FE frame by that name.** It is a backend module that emits `bar_reset` (`crates/st-indexer/src/bin/st-indexerd.rs:23503-23504`). | n/a | n/a |

* All of these reach **only a mounted chart subscription for that mint**. A warm-only segment (a board row) gets **no** revision. Its only path to fresh data is the TTL refetch, or the `invalidateTerminalCandleCache` of a swap on the same mint. (MEASURED: handlers sit in `subscribeBars`.)

**Backend contract phase 2b relies on:**
1. A SOL bucket before `max(fetch time - 90 s, complete_to)` does not change later, except through a room `bar_reset`, `bar_patch` or `trades_retracted` sent to viewers.
   * Status: **UNKNOWN** for heals or backfills landing more than 90 s late on mints with no viewer. Today the FE trusts the 90 s rule anyway: a settled bucket never re-reads (`cwh:24-29`), so 2b adds no new assumption. 2b only removes the re-read of buckets that are already final.
2. The response's `complete_to`, if the FE starts using it, is aligned down and proves every bucket before it final (`hs:931-934`). The SOL response sends it (`hs:1470-1471`), and the USD response sends it too (`hs:1786`).
3. USD bars change only when their SOL bar changes (the same trades). The FE already assumes this through `sameSolBar` and `carryUsd`. The backend states it implicitly: "bars are flagged `provisional` under `complete_to` like every served bar" (`hs:1706-1707`), and the USD rung has no separate revision feed (INFERRED).
4. The USD route has no ring and no coalescer (`hs:1704-1705`). Every FE USD request is therefore one ClickHouse read, and the FE memo is the only dedup.

---

## 3. X: cadence per leg

### 3.1 Mounted visible board row (Trenches `virtual-token-rows.tsx:157`; Discover via `use-terminal-chart-visibility-warm.ts`)
* **Publish triggers** (MEASURED):
  * the visible set changes (leading and trailing debounce, 200 ms, `wsch:120`);
  * the rung moves;
  * the freshness lane fires every **60 s** (`wsch:171`, tick `wsch:180-188`).
  * Hidden tabs publish nothing (`wsch:155-166`, `publishScope`).
* Every publish **replaces** the scope and re-queues **every** row. The queue has no "already cached" skip (`src/lib/tradingview/terminal-chart-warm-queue.ts:90-133`). `warmTerminalChartForMint` dedups only an in-flight read of the same key (`preload-terminal-chart.ts:160-161`). 8 workers, one reserved for intent (`wsch:49`).
* **SOL leg:** a warm reads SOL only when not covered, or when `stale && unsettled` (`pc:2999-3001`), so at most one full 1,500 s read per row per 30 s. On a resting board this is once per 60 s freshness tick. (MEASURED)
* **USD leg:** **every** warm job on a cached row runs `awaitCachedUsd` (`pc:3081-3083`). It misses the memo whenever `to` has moved at least 1 s since the last ask (`pc:740`), and then sends a new full-window USD read (`pc:812-816`, **without** `warm=1`).
  * The SOL refetch registers its own entry first (`pc:2268`). That entry covers the window only when `refetchFrom = from`, so a stale tick costs one SOL plus one USD.
  * Every non-stale republish costs **one USD and zero SOL**. (MEASURED code)
  * Resting board: SOL about 1 per 60 s and USD about 1 per 60 s per row. **Churning board** (Trenches rows rotate continuously, comment `wsch:160-162`): each republish re-runs all rows, so USD per row ≈ one per queue pass. A pass is ~66-72 rows ÷ 7 workers × 0.2-1.5 s (each job can wait up to 1.5 s for USD, `pc:844-850`), which comes to **roughly one USD read every 2-14 s per row per tab**, while SOL stays at 1 per 30 s. (INFERRED from code constants)
* **Hover intent** (`scheduleTerminalChartWarmIntent`, `wsch:620-640`): every mouseenter, pointerdown or focus enqueues the mint ahead of the band. One USD read per hover once 1 s has passed since the last one. (MEASURED)

### 3.2 Open terminal chart
* Live poll every 2 s with `lane: true` (`df:7242-7251`): it **never** sends USD (`pc:2147`, `:3081`). SOL reads its last 2 buckets, and once per 30 s it widens to the settle mark (`pc:3058-3071`, `cwh:94`). It skips while parked or hidden (`df:7185-7186`).
* `getBars` runs on open and on **every** TradingView rebuild: `resetCallback` after a reset swap, and a bar-patch flush at most once per 30 s (`BAR_PATCH_FLUSH_MIN_GAP_MS`, `src/lib/tradingview/bar-patch.ts:26`). Each one is a covered hit with a new `to`, so one full-window USD read each. (MEASURED)
* Reset reads (`bar_reset`, retraction, invalid bar, reconnect): at least 5 s apart per series (`SERVER_BAR_RESET_MIN_GAP_MS`, `server-live-bar.ts:253`). Each costs a probe of 1-3 windows of SOL plus USD, possibly a swap (canonical SOL plus USD), and up to 2 re-reads (`MAX_RELOAD_REREADS = 2`, `pc:3267`). Failed reads back off 2 s → 30 s (`server-live-bar.ts:259-260`).
  * **An open chart on a mint the room keeps resetting can send a USD read about every 5 s** (≈720/h per tab). (INFERRED; the rate of `bar_reset` per mint is a backend fact, UNKNOWN here)
* **Prod 4bdab71a3 adds USD reads.** In USD mode, a visible `bar_patch` that changes a closed bar on screen is no longer fetch-free:
  * `applyBarPatch` records it in `usdPatches` / `nativeRequired` (prod `df:8008-8021`);
  * the flush then turns it into `scheduleServerReset("bar_reset", min(usdPatches))` (prod `df:7974-7976`);
  * the probe re-reads (`startRead` again, up to `MAX_RELOAD_REREADS`) when the read's USD does not match the patch (prod `df:6799-6860`, `needsFreshUsd`).
  * So since 10:42Z, **every corrected visible closed bar in USD mode (the default) costs at least one SOL plus USD reset read**, at most one per 5 s per series. Before, it was a memory-only rebuild that already cost one covered-hit USD read. (MEASURED code; volume UNKNOWN)
  * The maps are declared at prod `df:3011-3015` (`usdPatchRepairs`, `usdNativeRequired`, `usdHistoryHandoff`). `usdHistoryHandoff` itself only reuses proven legs and adds no reads (prod `df:3036-3049`).

### 3.3 Loops checked
* `enrichCachedUsd` forgets its entry on a null answer (`pc:817-819`) or on a bar corrected in flight (`pc:823-825`). `startCandleFetch` forgets on a SOL or USD failure or a stale late answer (`pc:2271-2276`). **No timer re-asks.** The re-ask happens on the next caller's hit. At 1S, though, the `to` rule (`pc:740`) already makes every hit re-ask, so the forget makes no difference there. On a persistent USD 5xx or 429, each hit re-asks, which is the same rate. (MEASURED)
* `patchCachedTerminalCandles` returning `false` leads to one read via `scheduleServerReset` (`df:7634`), behind the 5 s gate. No tight loop. (MEASURED)
* Warm-of-young-token loop: already closed by `historyAnsweredWithinTtl` (`pc:2965-2974`) for SOL, but **not for USD**. That branch still reaches `awaitCachedUsd` (`pc:3081`). (MEASURED)
* **Can one tab reach one mint 2,446 times per hour (one read per ~1.5 s)?** The live poll cannot (no USD), and a reset chart is capped near 1 per 5 s per leg. A churning board plus hover can reach one per 2-14 s per row. One mint at ~1.5 s therefore needs **several tabs or users**, or one tab with a reset-heavy open chart plus a churning board showing the same mint. (INFERRED; per-client attribution UNKNOWN, because the backend logs no `warm` or caller, see `30-code-references.md` §7)

---

## 4. /ai-agent pages (coordinator question)
* **No /ai-agent component publishes a warm scope.** The only scope or visibility warm users are Discover (`discover-panel-list.tsx`, `discover-panel-row.tsx`, `discover-surge-card.tsx`, `discover-surge-view.tsx`, `discover-table.tsx`) and Trenches (`virtual-token-rows.tsx:157`). (MEASURED, grep for `replaceTerminalChartWarmScope|useTerminalChartVisibilityWarm|TerminalChartVisibilityWarmProvider`)
* Gesture-only intent warms, each one window of SOL plus USD per gesture (more than 1 s apart):
  * `chart-button.tsx:55-57` (hover, pointerdown, focus) on position rows;
  * `open-positions/open-positions-panel.tsx:927,938` (click, pointerdown);
  * the global navbar strips, which are also on /ai-agent: `navbar-active-positions-strip.tsx:88,104-111`, `navbar-watchlist-strip.tsx:127,152-157`, `navbar-ticker-chip.tsx:102,121-126`.
* `ai-agent/bot-timeline-hover-candles.tsx:56-59`: one `warm: true` window per tooltip open, from token birth through the sell, at the finest rung that fits 2,000 buckets (`src/lib/bot-timeline-hover-candles.ts:66-85`). That is 1S when the span is ≤ 2,000 s. It sends SOL plus USD and draws USD price (`:88-90`). Mount-only, no refresh.
* **Position mini charts** (`bot-position-cards.tsx:2005`, `bot-positions/closed-positions-table.tsx:301`): `POST /terminal/candles/mini` batches (≤25 items, one in flight), re-read **every 60 s** per live visible card, and on tab return (`src/lib/position-mini-chart-store.ts:14-29,54,174`). **No USD and not the 1,500 s shape**, but on the backend they are `chart_1s`/`chart_1m` reads of 30-240 bars (`30-code-references.md` row H).
* A parked persistent TradingView widget (the user left /terminal for /ai-agent) skips the live poll (`df:7185`), patch flushes (`df:7575`) and reset repaints (`df:6500`).
* **An /ai-agent page left open with no gestures sends no 1,500 s SOL or USD candle windows**, only mini-chart batches every 60 s per live card. (MEASURED code) So heavy /ai-agent sessions would explain `chart_1s` **mini** volume, not S1 or S2, unless the same users also keep Trenches or terminal tabs open (INFERRED).

---

## 5. Flags
| Flag | Where | Default | Effect |
|---|---|---|---|
| `usdCandleCompanion` | `pc:571` (`import.meta.env.MODE !== "test"`) | ON in every build; test seam only (`pc:574`) | every USD companion; no runtime or env switch |
| `VITE_USE_PULSE_TERMINAL_CANDLES` | `src/lib/env.ts:227-228` | true | whole pulse candle path (warm returns early when off, `preload-terminal-chart.ts:165-167`) |
| `VITE_WS_CANDLES_LANE` | `src/lib/env.ts:531` | ON (opt-out) | live poll over the socket instead of HTTP |
| `VITE_CANDLE_REPAINT` | `src/lib/env.ts:540-546` | ON (opt-out) | wide reconcile reads, settle-mark top-up (`pc:3054`) |
| Live retraction | `src/lib/live-retract-chart.ts` / `src/lib/live-retract.ts` | no FE env flag found (memory: flags removed 10-17) | `trades_retracted` → reset read |
| Room caps | `src/lib/terminal-room.ts:319` `ROOM_CLIENT_CAPS = ["bar_patch","marks_patch"]` | always sent | enables `bar_patch` / `marks_patch` frames |
| Constants | `CANDLE_CACHE_TTL_MS 30_000` (`cwh:30`), `CANDLE_SETTLE_SEC 90` (`cwh:48`), `LIVE_HEAD_GAP_TOLERANCE_SEC 90` (`cwh:82`), `USD_COMPANION_WAIT_MS 1_500` (`pc:633`), `MAX_USD_ASKED_PER_KEY 16` (`pc:724`), `WARM_FRESHNESS_INTERVAL_MS 60_000` (`wsch:171`), `MAX_TERMINAL_CHART_WARM_CONCURRENCY 8` (`wsch:49`), `SERVER_BAR_RESET_MIN_GAP_MS 5_000` (`server-live-bar.ts:253`), `BAR_PATCH_FLUSH_MIN_GAP_MS 30_000` (`bar-patch.ts:26`) | | |
