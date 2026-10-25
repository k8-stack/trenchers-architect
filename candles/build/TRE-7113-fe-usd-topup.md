# TRE-7113 · FE phases 2a, 2b, 2c (issue 8): USD sources, warm top-up, warm companion

**Answer.**
- **2a done: fe#10004** (to `dev`, ready, CI green, hosted Greptile 5/5). A reader that draws no USD now sends no `unit=usd` at all, a window read's USD companion starts at the first bucket that can still need legs (the settle mark's bucket, not `from`), count pages ask USD only for a USD reader, and the floor probe reads SOL only. Biggest measured target: the floor probe's USD companion is the whole of hash `14198015302267284060` (`candles_usd_1m` 1 HOUR, 4,014 calls / **0.136 TB** on 10-24, per the 1h lane's record), which goes to ~0. 1S USD windows of ≥1,400 s (22,862 calls / 98 GB on 10-24) become ~90-120 s tails on revalidation.
- **2b done: fe#10006** (to `dev`, ready, CI green, hosted Greptile 5/5). Scoped to WARMS, because the spec as written would break invariant 1 for warm-only segments (§3). Bytes only.
- **2c and H7 not done.** H7 cannot be fixed in the FE alone without blanking the chart (§4). 2c stays held. One decision for Anand in §4.

Labels: MEASURED (prod `system.query_log`, read-only, 2026-10-25), CODE (trenchers_fe `dev` `8b6a1dd46`), INFERRED, ESTIMATE.

## 1. What was still live after fe#9326 / fe#9327 (CODE, dev 8b6a1dd46)

| REPORT I5 item | Live? | Where |
|---|---|---|
| USD sent in SOL mode | yes: fe#9326 only removed the WAIT. A SOL covered hit still ran `void enrichCachedUsd`, and every SOL window read, revalidation and SOL live-edge catch-up (`usdWaitMs: 0`) still sent the companion | `pulse-candles.ts` `fetchTerminalCandles`, `startCandleFetch`; datafeed catch-up |
| 28-day `res=60&from=0` USD floor probe | yes, every first paint / hover warm, memo 5 min | `terminal-history-floor.ts` `startFloorProbe` (no `needUsd`) |
| Uncached count pages | yes: every page sent SOL + USD, SOL readers included; memo keyed on the moving seam | `candle-page.ts` `requestTerminalCandlePage` |
| USD on every catch-up read | yes: the SOL live-edge catch-up, and every ~1 s attempt of the young-token catch-up (mostly empty answers) | datafeed `fetchTerminalCandlesFresh`, `readFreshBefore` |
| Full-window USD on every revalidation (H6 twin) | yes: `startCandleFetch` asked `[from, to)`, 1,500 buckets at 1S, though settled legs were held | `startCandleFetch` |

## 2. Phase 2a: fe#10004 (`perf/tre-7113-2a-usd-sources`)

Fix (CODE):
1. `needUsd: false` means no companion (`startCandleFetch` option `usd: false`). Covered SOL hits no longer enrich. A USD reader joining a SOL-only read asks for its own legs (`noUsd` on the in-flight entry, then `awaitCachedUsd`).
2. `usdCompanionStart`: the companion starts at `max(from, settle-mark bucket)`, lowered to the first settled cached bar with no legs and no answered ask. After the merge, `withCachedLegs` hands the reader the legs `carryUsd` kept, and `enrichCachedUsd(from, usdFrom)` asks for any settled bar that changed or is new, alone; the read waits for it inside what is left of its one 1.5 s USD wait (Greptile round 1 and 2).
3. Callers set SOL only: floor probe, emptiness proof read (`probeOlderThan` near window), SOL live-edge catch-up (`needUsd` replaces `usdWaitMs`), every young-token catch-up attempt; a USD chart then asks the legs once for the bars that came back (`withTerminalUsdLegs`).
4. Count pages: lazy companion (`PageUsd`), started beside the page for a USD reader, never for a SOL reader, kept in the memo.

Not changed (follow-ups, small): reset probes and reload reads (`readTerminalCandleWindow(s)`, `prepareTerminalCandleReload`) still send USD in SOL mode (revision-driven, ≤1 per 5 s per open series); the `/open` seed enrichment; the `warm=1` companion (2c).

Invariants kept:
- USD = `unit=usd` legs only (`candles_usd_1s`/`_1m`); no new SOL x rate path; a USD reader's bounded wait is unchanged.
- Every bucket at or after the settle mark (`min(fetch - 90 s, complete_to)`) is re-asked with its SOL read. A settled bar whose SOL changed is re-asked and its new legs reach the caller. Legs land only on `sameSolBar` bars.
- USD-only rewrites of settled buckets never reached the FE cache before either (`applyUsdLegsToCache` skips bars that already hold legs), so 2a adds no new assumption there.

Before / after (MEASURED before, ESTIMATE after):

| Metric | 10-24 (before) | Expected after | Measured by |
|---|---:|---:|---|
| `candles_usd_1m` 1 HOUR reads (floor probe companion, hash `14198015302267284060`) | 4,014 calls / 0.136 TB (3,699 of them 10-60 d spans from the 10-06 floor, 133.5 GB) | ~0 (only real 1H USD charts) | query below, `INTERVAL 1 HOUR`, span ≥ 10 d |
| 1S USD calls with span ≥ 1,400 s | 22,862 / 98.1 GB (89 % of 25,672) | cold opens only (a few thousand) | span split query below |
| 1S USD total | 25,672 calls / 0.101 TB | ≤ 0.05 TB at equal traffic (tail calls ~1.1 MB vs ~4.3 MB) | same |
| USD/SOL 1S call ratio | 0.14 | ≤ 0.10 | same |
| SOL-mode session `unit=usd` from chart reads | 1 per read | 0 | HAR on a SOL-mode open |

```sql
-- per day, 1S USD by window span (read-only, system.query_log)
WITH toInt64OrZero(extract(query, 'ts <  fromUnixTimestamp\\((\\d+)\\)'))
   - toInt64OrZero(extract(query, 'ts >= fromUnixTimestamp\\((\\d+)\\)')) AS span
SELECT toDate(event_time) d, multiIf(span>=1400,'>=1400s', span>=300,'300-1399s', span>0,'<300s','?') b,
       count() c, round(sum(read_bytes)/1e9,1) gb
FROM system.query_log
WHERE event_date >= today()-1 AND type='QueryFinish' AND is_initial_query
  AND log_comment LIKE '%shape=chart_1s%' AND query LIKE '%candles_usd_1s%'
GROUP BY d, b ORDER BY d, b;
-- floor probe companion: same with candles_usd_1m, shape=chart_1m, INTERVAL 1 HOUR, span >= 10*86400
```

MEASURED 10-25 to ~10:30Z: 1S USD 8,624 calls / 0.034 TB, 6,047 of them ≥ 1,400 s.

## 3. Phase 2b: fe#10006 (`perf/tre-7113-2b-topup`)

What the spec asked: `refetchFrom = covered || stale ? from : …` becomes `max(from, firstUnsettled)` when the segment holds the history start.

What the code showed (CODE):
- A MOUNTED chart never reaches that line stale: its 2 s live poll merges and stamps `seg.at`, and a long gap goes through the poll's catch-up, which already starts at the settle mark. It also gets every revision (`bar_reset`/`refresh`/lost frame -> reset probe or reload with `invalidateTerminalCandleCache`; `bar_patch` -> `patchCachedTerminalCandles`; `trades_retracted` -> reset; `gap_heal` mint refresh -> `invalidateTerminalCandleCache`). Kept unchanged.
- A WARM-ONLY segment (board rows, hover) has no subscription, so no revision reaches it. The stale full re-read was its only revalidation of settled buckets. The response carries no revision word (backend `CandlesResponse` has `complete_to`, `epoch`, `bar_seq`, no history generation). Doing the spec literally would let an open draw a settled bucket rewritten while only warms held the segment. The doc's "2b adds no new assumption" (`32-…` §2.5) is wrong for warm-only live windows.

Fix (CODE):
- Warm + stale + `seg.from <= from` + `VITE_CANDLE_REPAINT`: re-read from the settle mark's bucket (SOL and twin). The skipped `[from, topUpFrom)` is recorded in `warmTopUps` (sorted disjoint stretches).
- Every network answer merged into the segment removes the ground it SERVED. A drawing read (not warm, not lane) whose window touches skipped ground, settled or not (pans count), revalidates its window in the background (the re-read a stale open got before), queued behind a read already on the wire. The record dies with the segment and on invalidation.

Invariants kept: buckets after the settle mark are always re-read; a settled bucket a warm skipped is revalidated at the first drawing read within the old 30 s bound (painted-bar repair redraws a changed bucket); USD unchanged.

Before / after: bytes only (cost per call is part-bound, `08-…` §13.6). ESTIMATE: warm-only 1S SOL revalidations (`source="mv"`, 13.5 K/day on 10-16) become tail reads (~half the bytes each); their USD twins shrink the same way (2a already narrows them when legs are held). Measure: `chart_1s` SOL span split (same query on `candles_1s`), share of ≥ 1,400 s should fall; once phase 0 labels are live, `caller=warm` reads by span.

## 4. Phase 2c and H7: not done, and why

H7: in USD mode the chart draws SOL x rate for any bar without legs. Sources (CODE): the 1.5 s cap on open (`USD_COMPANION_WAIT_MS`), a failed companion, bars older than `usd_from`, and the live edge itself (room bars convert at the live rate by design, fe#9327 "The live edge converts at the live rate"). The FE can remove only the first: wait for the legs uncapped (up to the 20 s request deadline) and show loading. That still leaves the live edge and failures at SOL x rate, so the invariant would not hold, and the chart would blank for a slow USD answer. A full fix is REPORT M3 (room folds USD per trade and sends it on `live_bars`/`bar_patch`; FE draws USD only from legs) plus a defined "no USD" state, which is backend + FE.

2c (no companion on `warm=1`): after 2a a warm sends at most one small USD request per revalidation (the settle-mark tail; covered hits ask nothing when legs are held). Removing it moves one USD round trip (~0.4-0.6 s through Cloudflare, INFERRED from `02-…` latency notes) onto every warmed open, or, with the 1.5 s cap, raises H7 paints. Phase 0 labels (st#3959) will show the warm share of USD calls; decide then.

**Decision for Anand (product):** when a USD chart has no trade-time legs for a bar (slow or failed USD answer), should it show loading/blank for that bar, or SOL x current rate as today? Only that choice unblocks 2c and the FE half of H7.

## 5. CI and review state (2026-10-25)

| PR | Branch | CI | Greptile |
|---|---|---|---|
| fe#10004 (2a) | `perf/tre-7113-2a-usd-sources` head `9de6fe057` | lint, test, bundle pass; chart chunk 215.87 kB (ceiling 220,000 B) | hosted 5/5, gate pass; one P2 (young-token USD wait past its deadline) fixed in `9de6fe057`, replied, thread left open; local pre-push 5/5 after 3 rounds |
| fe#10006 (2b) | `perf/tre-7113-2b-topup` head `d9571d291` | lint, test, bundle pass; chart chunk 215.22 kB | hosted 5/5, gate pass, no threads; local pre-push 5/5 after 5 rounds (overlapping open, moving window, narrowed answer, settled pan, partial pan: skipped ground is now tracked as stretches) |

Both ready for review, not merged (Anand's). Both PRs touch `pulse-candles.ts` in different hunks and `docs/terminal-chart.md` in different sections. Merged together the chart chunk is ESTIMATE ~217-218 kB, under 220,000; no ceiling change in either PR.

Local checks: vitest `src/lib/tradingview` (+ terminal components for 2b) with one worker; eslint on changed files. No local `tsc`/`pnpm build` (box memory).

## 6. Follow-ups

- SOL-mode USD on reset probes / reload reads (pass the series mode to `readTerminalCandleWindow(s)` and `prepareTerminalCandleReload`).
- Count pages are still uncached across opens at 1S (memo keyed on the moving seam): a USD chart re-pages SOL + USD per first paint of a sparse token. Fix = cache pages into the segment (REPORT C4).
- 2c and H7: §4.
