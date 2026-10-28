# Gap file: edge controls versus real client behaviour (2026-10-28)

Author: the incident session (the one that handled TRE-8292). This is written after the audit snapshot and covers events
of 2026-10-28 that the audit could not have seen. Evidence is Cloudflare GraphQL analytics (read), the prod
indexer logs (read), the FE source at `trenchers_fe@96fd1238a` (prod), and the ruleset API (read). One write
happened during the day, done by the owner and not by this file: deletion of rate-limit rule `74a8f190…`
(the `/candles` 40 req/10 s per-IP rule) at about 07:19Z on 10-28. A backup of the rule body is in the incident
session's scratchpad (`cf-rl-candles-backup.json`).

## 1. What happened

| Time (UTC) | Event | Evidence |
|---|---|---|
| 10-27 ~12:20 | Emergency rate-limit rule R2 added: `(host in prod API hosts) and path contains "/candles"`, 40 req / 10 s per (ip, colo), block for 60 s | ruleset `e946b7da…` |
| 10-27 → 10-28 | Normal users trip R2. Board hover preloads (`/candles?res=1S&from=…&to=…&warm=1`) alone exceed 40 per 10 s, and Cloudflare then blocks **every** `/candles` request from that IP for 60 s | top blocked queries for the busiest IP were all `res=1S&…&warm=1` |
| 10-28 06:08–07:19 | **38,926** R2 blocks in 60 min across 7 IPs: 4 IPs in one Indian ISP /64 (the team's own browsers; one Linux browser alone had 29,653), and real users in NL and FI | firewall events `source=ratelimit`, rule `74a8f190…` |
| 10-28 ~07:00 | User report: 1s charts blank in USD mode on most tokens; SOL mode works | screenshot, TRE-8292 follow-on |
| 10-28 07:19 | R2 deleted by the owner. Blocks per minute: 07:16 3,085 · 07:17 3,467 · 07:18 2,571 · 07:19 1,239 · **07:20 6** | GraphQL per-minute series |

**Why USD and not SOL:** since fe `5152dc69e` (TRE-7113 H7, live 10-26 20:18Z) a USD chart draws only bars that carry
trade-time USD legs. Those come from a separate `unit=usd` request to `/candles`, which R2 blocked. SOL bars still
arrived from the warm cache and the live WebSocket. The H7 flag (`VITE_USD_LEGS_ONLY`) is **forced off under
vitest** (`pulse-candles.ts`, `usdLegsOnlyOn()`: `import.meta.env.MODE !== "test"`). A harness run against
production in USD mode therefore drew SOL×rate bars and passed, which hid the failure.

## 2. Findings

### CF-014 · High / High / CM — Per-IP edge rate limits cannot separate this platform's browsers from bots

- **Essence:** one real browser on the terminal sends **about 2,000 `/candles` requests per minute** (peak IP-minutes
  2,332 / 2,261 / 2,237 on 10-28 06:55–07:17Z; much of it repeated attempts while blocked). Its count-mode
  history requests alone peak at 170/min (07:21Z, right after the block lifted).
  - A per-IP budget tight enough to slow a single bot IP is therefore inside the normal range of a real user.
  - A budget loose enough for real users (≥600/10 s) gives a 100-IP botnet ≥6,000 req/s.
  - On Pro, `ip.src` + `cf.colo.id` are the only characteristics, so no per-IP threshold works for `/candles`.
- **Consequence for the existing recommendations:** **`08` E3 ("R2 → pulse `/terminal/*` … e.g. 20/10 s/IP") and the
  matching `12` roadmap item would recreate the 10-28 outage at half the threshold, and must be withdrawn.**
- **Evidence:** CF GraphQL `httpRequestsAdaptiveGroups` by `clientIP`×`datetimeMinute`, last 6 h at 07:25Z; rule
  `74a8f190…` firewall events.
- **Remediation direction:**
  1. Edge per-IP limits on market-data paths only as a coarse ceiling, sized from measured p99.9 per-IP rates
     with headroom: today that means R1 (600/10 s) or higher, never a path-specific tight limit.
  2. Protect the origin with what does separate bots from users:
     - edge caching of identical requests (E6: count-mode pages keyed by the full URL, 2–10 s TTL);
     - origin fairness that does not trust volume (DOS-001: registry-known mints only, single-flight by
       `(mint,res,limit,to_bucket)`, per-client fair share by `CF-Connecting-IP` inside the permit pool);
     - cutting the client's own volume (FE-021).
  3. Before any new edge limit, run an analytics-only dry run: replay the proposed expression over the last 7 days in
     GraphQL and count distinct IPs that would have been blocked, broken down by ASN and by authenticated users if
     joinable. Pro has no `log` action for rate limits, so the dry run must be offline.
- **Verification:** for any proposed threshold T, the number of IP-minutes over T in 7 days of analytics among
  IPs that also issued authenticated `api-production` calls is 0.

### CF-015 · High / High / CM — An emergency edge mitigation caused a day-long availability incident with no detection

- **Essence:** R2 was added during an incident without:
  - a pre-change dry run (CF-014);
  - a canary: no synthetic real-user chart load after the change;
  - an expiry;
  - an owner;
  - an alert on "our own users being rate-limited".
  It silently blocked legitimate users for about 19 h. It was found only because a team member saw blank charts.
- **Detection gap:** no alert on the edge's 429/403 counts for **authenticated** traffic, or on the share of
  `/candles` requests blocked. The FE has no telemetry for "chart request blocked by edge" (opaque CORS-less 429,
  see CF-006).
- **Remediation direction:**
  - an emergency edge-change runbook: owner, expiry date in the rule description, a dry run where possible, and a
    synthetic logged-in chart load (SOL and USD, 1s and 1m) within 5 min of any rule change;
  - a Cloudflare notification or GraphQL-polled alert when rate-limit or custom-rule blocks against IPs that also
    carry valid sessions exceed N/min;
  - FE beacon on 429/403 from `pulse-production` (counted, sampled);
  - edge rules as code (see GOV- findings in `gap-agents-governance.md` for the IaC gap).
- **Verification:** a game-day where a deliberately wrong staging rule is caught by the canary and alert within
  10 min.

### FE-021 · Medium / High / CM — The terminal's own request volume is an availability and abuse liability

- **Essence:** board hover preloads (`warm=1`) plus 1S live polls plus USD companions plus retry ladders put one
  browser at hundreds to thousands of `/candles` requests per minute.
- **Effects:**
  - it masks bot traffic, since bots and users look alike per IP (CF-014);
  - it multiplies load during any partial outage: blocked or failed requests are re-asked (FE-007, fixed only in
    the unmerged trenchers_fe#10287);
  - it makes every edge or origin budget hard to size.
- **Remediation direction:**
  - a per-tab request budget for warms (token bucket; drop warms first under 429/503 or `Retry-After`);
  - coalesce SOL and USD into one request (a backend field) instead of a companion call;
  - pause warms and 1S polls when the tab is hidden;
  - stop warm preloads entirely for the 60 s after any 429/503;
  - merge #10287 (count-page guard, `Retry-After` as a floor on backoff, halt and resume on chart input).
- **Verification:** a logged-in session idling on Discover plus one open 1S USD chart for 10 min stays under X
  requests/min/tab (set X from the measured p50 after the fix); under a 100 % 503 origin the tab stays under N
  requests/min (the `06` §6 test).

### FE-022 · Medium / High / CM — USD charts fail closed with no degraded mode, and the test suite cannot see it

- **Essence:** under H7 a USD chart whose `unit=usd` companion fails draws **nothing**. That is correct for accuracy
  (no SOL×rate guesses), but there is:
  - no user-visible "USD prices unavailable, showing SOL" fallback or banner;
  - no telemetry for "USD legs missing";
  - no test coverage of the production setting, because the flag is forced off under vitest. The H7 tests turn
    it on only for their own cases, so the general datafeed and harness runs exercise the non-prod path.
- **Impact:** any partial failure of one sub-request (edge block, backend USD rung lag, CORS-less 429) becomes a
  blank chart platform-wide, which users read as an outage. Attackers or misconfiguration only need to break the
  smaller USD path.
- **Remediation direction:**
  - on missing legs past the wait cap, switch the series to SOL with a visible notice (or a "USD unavailable"
    state), and record a metric;
  - run the datafeed suite in both flag states (matrix), and default tests to the **production** value of
    production flags;
  - add a live synthetic check that loads a USD 1S chart.
- **Verification:** with the USD route returning 429 in a staging test, the chart shows SOL bars plus a notice
  within 7 s, and the metric increments.

### DOS-016 · Medium / High / CM — With R2 gone, `/candles` relies on DOS-001's brownout-prone pool alone

- **Essence:** after the 10-28 deletion, the remaining controls in front of `/candles` are:
  - the R1 general limit (600/10 s per IP);
  - the incident fingerprint rule (`to=1793073114`, CF-010);
  - the AS54600 rule;
  - L7 DDoS (challenge);
  - #4049's 24/4 permits.

  None of these stops a distributed flood that varies `to` and mints. That reaches the DOS-001 brownout: chart
  history 503s for everyone, though memory stays bounded.
- **Remediation direction:** in order:
  1. E6 edge cache for count-mode pages;
  2. DOS-001 fairness (registry-known mints only, single-flight, per-client share);
  3. a request-rate / shed alert (OBS-001);
  4. FE-021.

  Do **not** reintroduce a tight per-IP `/candles` limit (CF-014).
- **Verification:** the `06` §6 k6 test (8 fake mints × 30 rps, rotating `to`) keeps the probe mint's 503 rate under 5 %.

## 3. Status updates to existing findings (as of 2026-10-28 ~08:00Z)

| ID | Change |
|---|---|
| CF-004 | Rate-limit slots: **1 of 2 used** (R1 only). R2 deleted 10-28 07:19Z. The free slot should **not** be used for a tight per-IP `/candles` limit (CF-014) |
| CF-010 | The duplicate AS54600 rule was removed 10-27 (`35ddb065…`); one ASN rule (`ab0584f9…`) and the fingerprint rule (`cb881fc2…`) remain, still with no owner or expiry |
| FE-007 | Fix in trenchers_fe#10287, now also covering count-mode pages (the incident request); `Retry-After` is a floor on backoff; halt and resume on chart input inside the TradingView iframe; per-view release refcount. **Not merged** at writing |
| OBS-006 | Confirmed and quantified: R2 blocked real users at scale (CF-015). Close OBS-006 as superseded by CF-014/CF-015 |
| `08` E3 / `12` matching task | **Withdrawn** (see CF-014). Replace with: E6 cache first, then origin fairness, then FE-021 |
| DOS-010 / TRE-8292 numbers | Post-#4050 prod after the 15:26Z redeploy: working set 9.6–11.7 GB versus live heap 6.1–6.8 GB, malloc_trim releasing 340–570 MiB per 30 s pass at 90–210 ms. A slow working-set creep of ~0.8 GB/h was seen on one pod before a redeploy reset it. Keep the jemalloc staging soak (solana-terminal#4057) on the roadmap |
