# CONTEXT: fixing old-token fetch (handover for a new session)

Written 2026-11-24 12:10 UTC. Read this file first, then `PROGRESS.md`
(day-by-day log and the full remaining-work list). Everything else in this
folder is reference.

---

## 1. What this work is

**Problem.** On Trenchers (a Solana trading terminal), a token that had not
traded recently opened as a blank page: chart said "No trades yet", header
showed `$0`, trades table empty. About 4.75M of 6.46M indexed tokens were
affected.

**Cause.** The data was stored and fast. Every read looked back from "now"
over a fixed window and never asked when the token last traded.

**State today.** Fixed for users. An old token now opens with its chart,
last trades, a dated last price, fees, liquidity and ATH. The owner
confirmed charts and trades on trenchers.ai on 2026-11-23. What is left is
one open frontend PR, approval-gated production work, and planned steps
that were never started (section 8).

**Owner.** Anand (they/them). Short, direct messages; wants plain-language
summaries, not internals. Wants work done in parallel with background
agents and wants the md files in this folder kept current.

---

## 2. Repos, environments, access

| Thing | Where |
|---|---|
| Backend | `solana-terminal` (GitHub TrenchersAI/solana-terminal), Rust, crate `crates/st-indexer` (service `st-indexerd`) |
| Frontend | `trenchers_fe` (GitHub TrenchersAI/trenchers_fe), React + Vite + TradingView |
| This folder | `/home/anand/TrenchersAI/architect/fixing_old_token_fetch/` (not a git repo) |
| Production API (public, read-only) | `https://franktrench-pulse.trenchers.ai` |
| Production site | `https://trenchers.ai` (login required) |
| Dev site | `https://dev.trenchers.ai` (uses the STAGING backend `pulse-dev.trenchers.ai`) |

**Reading code.** The checkouts at `/home/anand/TrenchersAI/solana-terminal`
and `/home/anand/TrenchersAI/trenchers_fe` are stale and belong to the
owner: never checkout, pull or stash there. Read with
`git -C <repo> fetch origin main dev` then
`git -C <repo> show origin/main:<path>`. For changes, create a worktree:
`git -C <repo> worktree add /home/anand/TrenchersAI/wt-<name> -b <branch> origin/dev`.

**Production ClickHouse (database `pulse`), read-only.**
- MCP tools `mcp__trenchers-ops__ch_query` / `ch_schema` / `ch_tables`
  (30 s limit, occasional flake: retry once). The `trenchers-ops-ro` MCP
  server is down (401); use `trenchers-ops`.
- For longer reads:
  `kubectl --context franktrench-production-admin -n trenchers exec -i clickhouse-0 -- clickhouse-client --readonly 1 -q "..."`.
  ALWAYS `--readonly 1` (in that mode you cannot pass SETTINGS that change
  limits). Staging ClickHouse is `-n staging` in the same cluster.
- Never scan `pulse.trades` without bounding by mint AND day.

**Production API with curl.** Send a non-empty generic User-Agent
(`audit-probe/1.0`) or the request is blocked. Network commands need the
sandbox disabled. Routes: `/terminal/{mint}/open?res=60`, `/candles`,
`/trades?limit=50`, `/first-candle`, `/status`, `/holders`,
`/top-traders`, and `/pulse/token/{mint}`.

**Metrics, logs.** `mcp__trenchers-ops__prom_query`, `prom_query_range`,
`logs_query`. **Fixes tracker:** `mcp__trenchers-ops__fixes_list`,
`fixes_add`, `fixes_check`. **Linear:** `mcp__claude_ai_Linear__save_issue`
(the connector is signed in as `abhi@...`, so "me" is not Anand).

**Vercel.** `vercel` CLI is logged in; scope `trenchers`, project
`trenchers-fe`. `vercel ls trenchers-fe --scope trenchers --environment production`.

---

## 3. Rules that must be followed

1. **No production writes without Anand's explicit approval** for that
   specific operation. Read-only queries are fine. One production write was
   made in this work (four trust verdicts, on an explicit "go").
2. **Branch flow.** Both repos: feature branch off `dev` → PR into `dev` →
   promotion `dev` → `main`. `main` is production. Never push to `dev` or
   `main` directly. Anand merges and promotes; agents never merge.
3. **No local cargo** (build/test/check/clippy/metadata): the laptop is
   shared and has 2 to 3 GiB free. `cargo fmt -p <crate>` is fine. CI on
   the non-draft PR compiles and tests. Frontend: targeted vitest, `tsc -b`
   are fine with `nice -n 10 ... --maxWorkers=2`.
4. **Never poll CI in a loop.** One background
   `gh pr checks <n> --repo <repo> --watch`, then read once.
5. **Every PR names its Linear issue** (`TRE-xxxx`) in title or body, adds
   a test, and updates the matching architecture doc
   (`docs/architecture/st-indexerd.md` etc. in the backend, `docs/*.md` in
   the frontend).
6. **No `Co-Authored-By` trailer and no "Generated with" line** in commits
   or PR bodies, in either repo.
7. **`gh pr edit` silently no-ops** on the backend repo: use `gh api` REST
   for PR body or labels.
8. **Greptile credits are scarce.** Never trigger a review; never resolve
   review threads.
9. **Fixes tracker (hard rule from the owner's CLAUDE.md).** Log every fix
   with `fixes_add` as soon as its PR exists (call `fixes_list` state `all`
   first to avoid duplicates), owner `anand@trenchers.ai`, with baseline,
   measurable expected result and check date. When checking, look at
   production first; record what was seen with `fixes_check`. A previous
   fix that did not hold is `reopened` on the same entry, not a new entry.
   Tell Anand the check date, expected result and card link.
10. **Frontend changes must be seen in a real browser** against production
    data before being called ready (section 7). Unit tests and a green
    Vercel preview missed real bugs twice.
11. **Privacy.** Never send Anand's name or email to outside services.
12. **Context window is 1M tokens; never suggest `/compact`.**
13. **Delegation pattern Anand asked for:** one Linear sub-issue per job
    under TRE-10797, one background agent per job in its own worktree, each
    opens a PR into `dev` and reports; the coordinator verifies key claims
    against production, logs the fix, updates `PROGRESS.md`, and reports to
    Anand in plain language. Backend agents working in the same crate must
    be told which files each owns.

---

## 4. How the system works (only what matters here)

- **Registry (memory).** Up to 600k live token cards. A token in memory is
  "warm": header, last trades, holders come from memory. Candles always
  come from ClickHouse.
- **Cold token.** Not in memory. The backend builds a **cold card** from
  ClickHouse (`pulse.token_card` identity + metrics). If there is no
  `token_card` row but the token has trades, it serves a **minimal card**
  (`minimal: true`).
- **Key tables (`pulse`).** `trades` (sorted by slot, daily partitions,
  never deleted, only about 8 days on local disk, the rest on Azure blob
  with a filesystem cache); `candles_1m` (sorted by mint, 13-month TTL);
  `candles_1s` (30-day TTL); `candles_1m_last_close` (last price per mint,
  no TTL); `mint_daily` (per mint per day rollup, no TTL: trading days,
  fees, highs, slot range); `candles_1m_day_high`; `token_card` (identity,
  supply); `candle_day_trust` (per-day trust verdicts; keeps only the
  newest row per day after merges); `candles_1m_backfill_ledger`;
  `mint_price_summary` (INCOMPLETE: no row for 1.88M old mints; never use
  it as an anchor).
- **Candle trust.** A day older than 28 days is served only if it has a
  trusted verdict under the current candle formula (192) made at the day's
  current trades watermark. The verifier compares raw trades with folded
  candles per mint. The 1m backfill writes one verdict per day about 22
  days behind.
- **USD candles** only exist from 2026-10-06; older bars are drawn in SOL.

---

## 5. Everything that was done

### 5.1 Live on production (all verified unless noted)

Backend image on production: `715d18e1a3` (deployed 2026-11-24 11:50 UTC).
Frontend `main`: `1cbe00456`.

| What | PR | Linear | Notes |
|---|---|---|---|
| Token anchor: first/last bar, last close, trading days on `/first-candle` and cold `/open` | st#4821 | TRE-10798 | 31 to 80 ms. Flag `TERMINAL_TOKEN_ANCHOR` |
| Verifier counts a fork-duplicated trade once | st#4825 | TRE-10801 | Root cause of four wrongly untrusted days |
| Trust alerts; slack alert phones on-call | st#4824 | TRE-10799 | Pager call never exercised |
| September trust restoration (production write, approved) | none | TRE-10801 | 4 operator verdicts, `RESTORE-SEP-TRUST.md` |
| Cold header price from stored last close, never zero | st#4839 | TRE-10852 | `price_source`, `price_as_of_ms`, `price_status`. Flag `TERMINAL_COLD_LAST_CLOSE` |
| Minimal card instead of 404; backfill lane coded, OFF | st#4840 | TRE-10853 | Flags `TERMINAL_MINIMAL_COLD_CARD`, `TOKEN_CARD_BACKFILL_MISSING` |
| Trust per token and day; spanning windows; `trust_cut` | st#4841 | TRE-10851 | Migration 0198 applied. `TERMINAL_CANDLE_TRUST_PER_MINT` OFF, `TERMINAL_CANDLE_TRUST_SPAN` ON. New paths never exercised |
| Cold card ATH, fees, liquidity | st#4855 | TRE-10870 | Flag `TERMINAL_COLD_HEADER_FILL` |
| Trades table for old tokens | st#4856 | TRE-10869 | Reads trading days from `mint_daily`; failed read is 503. Flag `TERMINAL_DORMANT_TAPE` |
| Minimal-card price on `/pulse/token` | st#4864 | TRE-10896 | |
| ATH matches the chart (100x volume rule removed) | st#4909 | TRE-11009 | WOTF ATH now about $236M |
| Skip needless day rebuild; faster verifier retry | st#4910 | TRE-11011 | Flags `CANDLE_1M_BACKFILL_SKIP_VERIFIED`, `CANDLE_DAY_TRUST_FAST_RETRY`. Not yet exercised |
| ATH-gate alerts + rule-hash guard test | st#4912 | TRE-11012 | Two warnings firing now, intended |
| Market cap on old trade rows | st#4913 | TRE-11010 | |
| Chart opens on the token's own history | fe#13228, #13242, #13241, #13250 | TRE-10850 | First attempt (#13228) failed in a browser; #13241 fixed it. Old bars drawn in SOL |
| Header: dash not `$0`, "as of" date, minimal-card price kept | fe#13259 | TRE-10871 | Confirmed by owner |
| Trades table paging, empty/error states, search dash | fe#13301 | TRE-10897 | Paging not yet confirmed on the live page |

### 5.2 Open, not merged

| What | PR | Linear | State |
|---|---|---|---|
| Supply shows a dash on a minimal card (not an invented 1B) | [fe#13415](https://github.com/TrenchersAI/trenchers_fe/pull/13415) | TRE-11014 | CI green, browser-verified. Needs merge + promotion |

### 5.3 Investigations (read-only, written up in this folder)

- `ATH-GATE-CLOSED.md` (TRE-10899): the daily-rollup ATH gate has been
  closed since 2026-11-17 21:08 UTC because a candle formula change
  (TRE-10020) changed the rule hash of `pulse.mint_daily_high_mv` and no
  migration rewrote the view. Live-token ATH seeding falls back to raw
  `pulse.trades` scans (4 to 8 TiB/day); many live cards lack a historical
  ATH; quote repairs are blocked. Reopen procedure is in the file and is
  **approval-gated**.
- `RESEED-BLANK-WINDOW.md` (TRE-10898): on 2026-11-23 a new venue's
  seven-day backfill (`wavebreak`) wrote 393 trades into 25 old days; each
  day went untrusted twice (after the insert, and after a needless rebuild).
  NOT caused by opening old tokens. Fixed by st#4910.
- `CARD-BACKFILL-STUDY.md` (TRE-10853): 2,423,623 traded mints have no card
  row; 2,092,795 can be backfilled from `pulse.creates`; runbook in
  section 9. **Approval-gated, never run, not even on staging.**
- `REVIEW.md`: the independent review of the first research.

---

## 6. Test tokens (production)

| Token | Mint | State |
|---|---|---|
| WOTF | `2EmpacsA5czi6MKS9QKkbkoAAZdbyN5KQktcqzpEpump` | Dead since 2026-09-28; full card; supply 999.98M; ATH peak 0.00334 SOL on 22 Sep |
| USOH | `DcRFwZpEEVpLxCRG2B7aLKTQZqkW3ihAFmXxb4QEPump` | Dead since 2026-08-15; MINIMAL card (no supply, no pool); traded only 28-30 Jul and 15 Aug |
| RUMP | `C2aCQp3iJ7ZvGWPcnXYnoC4TcoZ45LVs7TvmFV8bf3n7` | Silent since 2026-11-05 |
| STONKS | `7CLBRXBp534WyZfgMDnR3E4VyedeHVPFQe3P1EHDpump` | Active |
| Other cardless old mints | `5xMtxogUHYbrQAErgGb83F5zY16d3Nbae9TTket69bkz`, `GvXX6cqYGaZMjQm89rtYoMiEaWQfqtk843RtpCh87Hnq`, `6pHyGpVhcqRj64i4cVjVsfebdsbJTzTXN7znBstMpump` | |
| Unknown mint | `11111111111111111111111111111111` | Honest-empty case |

`4dtkNfX8DvBMV2JWkbULn8UusWj58NZbUsKoAEmBpump` traded again on 2026-11-24
and is no longer dormant. On staging, old tokens before 2026-09-27 cannot
be served (staging has trust verdicts only from that date).

Reference values on the live API (2026-11-24): WOTF `/pulse/token` →
price about 1.26e-6 USD (`stale_price`, as of 2026-09-28), market cap about
$1.26k, `ath_price_sol` 0.003336878815860352, ATH about $236M, fees
0.917 SOL (`tracked_with_gaps`), liquidity about $18. WOTF `/trades` → 50
rows, all with a market cap. USOH `/pulse/token` → minimal, price about
1.3e-6, no market cap.

---

## 7. Real-browser harness for the frontend (proven)

The terminal page needs a login, so the check runs a local dev server with
an uncommitted login-gate skip, against PRODUCTION data.

1. Worktree: `/home/anand/TrenchersAI/wt-fe-chart-anchor` (node_modules
   installed). `git fetch origin dev && git switch -c <branch> origin/dev`.
2. Uncommitted edit in `src/components/auth-guard.tsx`, right after
   `export default function AuthGuard({ children }: { children: ReactNode }) {`:
   `if (import.meta.env.VITE_LOCAL_SKIP_AUTH_GUARD === "1") return <>{children}</>;`
   NEVER commit it. Stage files explicitly. `git checkout` it when done.
3. Settings: `mkdir -p .vercel && cp /home/anand/TrenchersAI/trenchers_fe/.vercel/project.json .vercel/ && vercel env pull .env.local --environment=dev --yes --scope trenchers`
   (do not print values; delete `.env.local` and `.vercel/` when done).
4. Server:
   `VITE_LOCAL_SKIP_AUTH_GUARD=1 VITE_PULSE_HTTP_URL=https://franktrench-pulse.trenchers.ai nohup npx vite --port 519x --strictPort --host 127.0.0.1 > <log> 2>&1 &`
   Wait for "Local:". Stop it by the PID on that port
   (`ss -ltnp | grep :519x`), never `pkill -f vite`.
5. Playwright:
   `/home/anand/TrenchersAI/trenchers_fe/node_modules/.pnpm/playwright@1.59.1/node_modules/playwright`,
   Chromium in `~/.cache/ms-playwright`. Scripts used so far live in the
   session scratchpad and may be gone; they are short to rewrite: load
   `/terminal/<mint>`, log `/open` and `/candles` responses, wait 30 to
   60 s, screenshot, and LOOK at the screenshot. A saved resolution can be
   preset with `sessionStorage['trenchers.terminal.preferred_resolution.v1']`.
6. Limits: without a login some `api-dev` calls fail (`ERR_ABORTED`), and
   the WebSocket does not stream live rows. One server and one browser at a
   time.

---

## 8. What is left

### 8.1 Finish what is in flight
- [ ] Merge fe#13415 (supply dash) and promote the frontend.
- [ ] A logged-in look on trenchers.ai: WOTF header ATH about $236M with the
      chart's ATH line at the top; WOTF trade rows show a market cap;
      scrolling WOTF's trades table loads older trades; USOH supply is a
      dash (after fe#13415).

### 8.2 Needs Anand's approval (production data changes)
- [ ] **Reopen the ATH gate** (`ATH-GATE-CLOSED.md`): `DROP VIEW pulse.mint_daily_high_mv`,
      `ALTER TABLE pulse.mint_daily DROP COLUMN high`, restart st-indexerd,
      then an automatic day-long refold. Off-peak. After it, set
      `KNOWN_STALE_DEPLOYED_RULE_HASH` to `None` in
      `crates/st-indexer/src/ath_daily_high_tests.rs`. The two firing
      warnings clear when it completes.
- [ ] **Card backfill** (about 2.09M rows): staging first, then production
      with `TOKEN_CARD_BACKFILL_MISSING=1` on the leader (needs a restart).
- [ ] Remove the 13-month TTL on `candles_1m` (472k tokens lose charts in
      mid-2027 otherwise).
- [ ] Liquidity history backfill (`liquidity_events` only starts 2026-11-19).

### 8.3 Planned, not started
- [ ] **Browser canary:** open random old tokens (sampled from `mint_daily`,
      not from `mint_price_summary`) in a real page on a schedule and alert
      on a blank chart. Recommended next; needs no approval.
- [ ] Honest empty answers on the remaining routes; `/status` that says
      what the page can show (plan step 8).
- [ ] Check `mint_daily` before probing raw trades on a dead-token open
      (plan step 10).
- [ ] Faster paging for old charts (plan step 14).
- [ ] Holders for old tokens (lower priority: count matched a competitor's).

### 8.4 Small items
- [ ] Frontend: show a `trust_cut` range as a gap, not "no trades".
- [ ] Frontend: the app's bottom bar covers the last 32 px of the trades
      table (where the paging footer sits).
- [ ] Product decision: `$0` for a missing market cap in Discover, top-bar
      and Trenches rows (a documented project display rule).
- [ ] A pin-regeneration script for the st-ai tuner hash tests (they were
      re-pinned by hand three times in a day).
- [ ] Mayhem tokens burned below 1B show a slightly different market cap in
      the trades table than in the header (under about 1.5% of them).

### 8.5 Bigger product gaps against the competitor (Axiom)
- [ ] USD charts for bars before 2026-10-06 (needs a historical SOL/USD
      series; `pulse.sol_usd_minute` covers only 22 Sep to 29 Oct).
- [ ] 1-second candles kept longer than 30 days.

### 8.6 Housekeeping
- [ ] Prove the pager call actually rings.
- [ ] Remove merged worktrees under `/home/anand/TrenchersAI/`:
      `wt-token-anchor`, `wt-verifier-dedup`, `wt-trust-alerts`,
      `wt-cold-price`, `wt-missing-cards`, `wt-trust-per-mint`,
      `wt-old-tape`, `wt-cold-header`, `wt-minimal-price`, `wt-ath-chart`,
      `wt-tape-mc`, `wt-reseed-skip`, `wt-ath-alerts`. Keep
      `wt-fe-chart-anchor` (harness; currently on the fe#13415 branch).
- [ ] Staging was skipped for every backend deploy in this work.
- [ ] Reassign Linear TRE-10797 to Anand if wanted.

---

## 9. Fixes tracker: entries still open

| Fix | Why open | Check date | Card id |
|---|---|---|---|
| Trust alerts (st#4824) | Pager call unproven | 2026-11-30 | `cmws958xt0zv6qo24lnxd8skl` |
| Trust per token (st#4841) | New paths never exercised | 2026-11-30 | `cmwsxcjyu24ezqo24wu2ygb26` |
| Trades table paging, search dash (fe#13301) | Not seen on the live page | 2026-11-28 | `cmwtfy2z20d85no2308eftk0e` |
| Supply dash (fe#13415) | Not merged | 2026-11-28 | `cmwuhrtpd00mcs023gphl1r5m` |
| Re-seed fix (st#4910) | Needs an old-day insert to prove it | 2026-12-04 | `cmwuj5wbe02wfs023nsnj1j9n` |

All other entries from this work are marked working. Card URL pattern:
`https://ops.trenchers.ai/fixes-tracker?fix=<id>`.

---

## 10. Decisions already taken (do not reopen)

- Do NOT re-sort `pulse.trades` by mint. Do NOT add a daily candle table.
  Do NOT move trades back to local disk (blob reads are cached).
- Never use `pulse.mint_price_summary` as the anchor source.
- ATH matches the chart (owner, 2026-11-24): no volume-based rejection.
- Old bars before USD history are drawn in SOL with the USD toggle
  disabled, rather than converted at today's rate.
- A value the backend does not send renders as a dash, never `$0`; a real
  zero stays zero.
- A pump.fun supply is NOT assumed to be 1B (tokens burn below it).
- The four September days were restored by operator verdict, not by repair
  or re-seed (the candles were complete; the verifier miscounted).

---

## 11. Traps learned the hard way

- **Unit tests and a green preview are not proof for the frontend.** The
  first chart fix passed both and did nothing in a browser.
- **`dev.trenchers.ai` cannot show tokens older than 2026-09-27** (staging
  trust starts there). Test old tokens against production data.
- **A PR can be merged with red checks.** fe#13241 went in with the bundle
  guard red (chunk 160 bytes over 280,000); always read the checks.
- **Frontend bundle guard:** keep new code out of `src/lib/tradingview/**`
  when it does not belong in the chart chunk.
- **Agents' reports must be verified.** Wrong claims passed on this week
  included "trades expire after 30 days", "opening old tokens triggers the
  re-seed", "`/open` uses an invented 1B supply", and "holders are wrong".
  Check the key claim against production before relaying it.
- **`pulse.candle_day_trust` keeps only the newest verdict per day** after
  merges; it is not an audit trail.
- **Reading a busy day of `pulse.trades` whole is expensive** (18M rows for
  one 82k-trade day): bound by the day's slot range too.
- **Opening a token on the production API can warm it into memory** and
  change later answers; record the first response.
- **Alert-rule tests do not run on PRs into `dev`**, only on promotion to
  `main`; run promtool locally.
- **The saved chart resolution** (session storage) wins over the automatic
  one when it is 1m or coarser; a screenshot at 1m of an old token shows
  only its last minutes.
- **Clock.** Session dates in tool output are UTC; Anand is on IST
  (UTC+5:30).

---

## 12. Files in this folder

| File | What it is |
|---|---|
| `CONTEXT.md` | This handover |
| `PROGRESS.md` | Day-by-day log, PR and tracker tables, full "Next, in order" list |
| `README.md` | Original research, corrections, the 15-step plan with status, design decisions, "done" checklist |
| `REVIEW.md`, `REVIEW_PROMPT.md` | Independent review and its prompt |
| `RESTORE-SEP-TRUST.md` | The September trust procedure and result |
| `CARD-BACKFILL-STUDY.md` | Missing-cards study and backfill runbook |
| `ATH-GATE-CLOSED.md` | Why the ATH gate closed and how to reopen it |
| `RESEED-BLANK-WINDOW.md` | Why 25 old days went blank on 2026-11-23 |
| `evidence/` | Short-mint audit TSV and script; the four restoration statements as run |

Linear: parent TRE-10797. Sub-issues TRE-10798, 10799, 10801, 10850 to
10853, 10869 to 10871, 10896 to 10899, 11009 to 11014.

---

## 13. Suggested first moves for the new session

1. Check state: `gh pr view 13415 --repo TrenchersAI/trenchers_fe`, the
   production image (`kubectl --context franktrench-production-admin -n trenchers get deploy st-indexerd -o jsonpath='{.spec.template.spec.containers[0].image}'`),
   and the head of `main` in both repos.
2. Ask Anand for: a merge of fe#13415, a screenshot of WOTF and USOH after
   it, and a go/no-go plus an off-peak time for the ATH gate reopen.
3. Without waiting: start the browser canary (section 8.3) as a background
   agent with its own Linear sub-issue under TRE-10797.
4. Keep `PROGRESS.md` and this file current after every result.
