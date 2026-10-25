# Issue 15 · Tape page reads: a new per-wallet fill count re-scans a token's lifetime every 35 s, and the tape's own page read scans 30-50 M rows on mega-tokens
**Linear:** [TRE-7913](https://linear.app/trenchersai/issue/TRE-7913) (urgent) (related: TRE-6086 issue 3 (retraction is what the count must track), TRE-7416 issue 11 (same "carry forward, don't re-aggregate" pattern))

**Status:** **KILL SWITCH LIVE IN PRODUCTION 2026-10-24 13:31:41Z** (pod `st-indexerd-66d5649f45-qrjvx`, image `77c133bc2`, `TERMINAL_TRADER_TX_COUNT=0`). Verified 10-25 03:00Z: 0 base reads in 13.5 h (52-94 per 5 min before), tape serves 200 with `null` counts, `tape_page` 13.2 TB (10-24, all before the switch) → 0 (10-25). Build closed: CI topic, branches and clone removed. Open: phases 1-3 and D1. Timeline: st#3911 (switch, prod manifest `0`, staging `1`) merged to dev 12:18Z; st#3915 (Greptile P1: `off` survives `restart()`, tests for all three restart paths, doc line) merged to dev 13:06:36Z; promotion st#3906 merged to main 13:06:51Z (`efe2d7a56`), all by Anand's account. Production: image `b0aa816e5` without the switch at 13:08Z; main pipeline queued. Post-ship checks I15-P01..P04 run once the prod pod carries `TERMINAL_TRADER_TX_COUNT=0`. Clone `~/TrenchersAI/st-wt-tape-txcount`; task CI topic `tape-txcount-flag` (tests still running at merge time; the merges were Anand's call).
**Owner:** Anand · **Opened:** 2026-10-24
**This file is self-contained.** Evidence: `evidence/15-tape-page/` (start at `00-INDEX.md`). §11 holds the rules.

**Labels:**
- **MEASURED:** a production number with its query, or code at the deployed commit `b0aa816e5` with file:line.
- **INFERRED:** follows from measured facts or code, but not checked directly.
- **ESTIMATE:** arithmetic on measured rates.
- **PROPOSED:** a recommended design.
- **UNKNOWN:** not established; §9 says how to settle it.

**Deployed:** st-indexerd `b0aa816e5` since 2026-10-24 09:20Z. It is the first production image that contains the per-wallet fill count (PR **st#3738**, author `sg7342`, merged to dev 10-24 04:54Z; 12 commits 10-21 → 10-23 on `crates/st-indexer/src/terminal/trader_txns.rs`).

---

## 1. The problem in plain words

`tape_page` is the trade tape: the list of fills under a token's chart. Until 10-21 it cost ~0.1-0.3 TB/day. It is now the biggest read family after the two one-time sweeps ended: **7.2 TB by noon on 10-24, ~1 TB/hour.** Two separate causes:

### A. New since 09:20Z today: the per-wallet fill count's "base read" (5.4 TB in 2.5 h)

A new feature (local-mt-14, the Axiom-style "`EgS…Tf6 2`" count after each maker on the tape) shows, on every tape row, how many fills that wallet has on this token. For each **viewed token room** it reads one **base**: every maker's fill count over the token's **whole stored lifetime**, grouped by trader, `LIMIT 50,001`.

- On `pulse.trades` (2.16 B rows, partitioned by day, sorted by slot) a `mint = ?` read with no time bound touches every day part the token ever traded in. For a busy token that is **~19-21 M rows and 265 parts**, EXPLAIN-estimated and measured.
- The read runs under the tape's **5 s deadline** (`TERMINAL_TRADES_MAX_SECS`, default 5). For a busy token it **cannot finish in 5 s**: on 10-24, **2,415 of 2,686 base reads (90 %) ended in `Timeout exceeded … maximum: 5`**, returning nothing.
- A failed base is **retried every 30 s** (`BASE_RETRY`) for as long as the room is viewed, with **no cap on failed attempts** (the only give-up is for tokens with more than 50 K makers). Measured gap between retries: 35 s, p90 36 s.
- One token (`nxPqZ4…pump`) was read 132 times in 2 hours, 386 GB, all 132 timed out. 326 tokens were hit today.

So for every busy token someone is watching, the count is never shown **and** ClickHouse scans ~20 M rows every 35 s.

### B. Since 10-22: the tape's own page read on three mega-tokens (1.1 TB on 10-22, 4.3 TB on 10-23)

The existing page read (`GET /terminal/{mint}/trades`, ClickHouse branch) is bounded to the last 72 h (`TERMINAL_TRADES_WINDOW_HOURS`), newest first, `LIMIT ≤ 200`. On a token with tens of millions of fills in 72 h that is a **31-51 M row** scan per page. Three tokens caused it: `J8PSdNP…pump` 396 pages / 2.1 TB and `Ce2gx9…pump` 204 pages / 1.6 TB on 10-23, `Ai66LHZG…pump` 124 + 57 pages. This is pre-existing behaviour exposed by very large tokens, not a code change.

---

## 2. Live metrics (MEASURED, `01-trend-and-hash.txt`, `02-exceptions-and-repeats.txt`, `03-per-day-hash.txt`)

| Day | Calls | TB | M rows/call | Exceptions | Tokens |
|---|---:|---:|---:|---:|---:|
| 10-18 | 1,642 | 0.27 | 1.4 | 0 | 102 |
| 10-19 | 694 | 0.06 | 0.4 | 0 | 100 |
| 10-20 | 2,121 | 0.28 | 0.7 | 6 | 95 |
| 10-21 | 488 | 0.07 | 0.7 | 5 | 89 |
| 10-22 | 661 | 1.13 | 7.8 | 121 | 57 |
| 10-23 | 3,391 | 4.83 | 9.5 | 114 | 114 |
| 10-24 to 11:54Z | 4,346 | **7.18** | 16.9 | **3,102** | 460 |

Per statement, 10-24:

| Statement | Calls | GB | M rows/call | Zero results | Timeouts | Tokens |
|---|---:|---:|---:|---:|---:|---:|
| **Base read** (`SELECT trader, uniqExact(signature, event_index) … WHERE mint = ? AND (slot <= ? OR block_time <= ?) AND NOT has(?, slot) … GROUP BY trader LIMIT 50001`) | 2,686 | **4,342** | 19.2 | 90 % | 2,415 | 326 |
| Page read, 72 h window | 461 | 1,753 | 18.6 | 86 % | 331 | 98 |
| Base read, two other forms (with `trader IN`, or a different exclusion list) | 328 | 1,045 | 17-55 | | 293 | 28 |
| Page counts for one page (`… AND trader IN ? GROUP BY trader`) | 637 | 88 | 0.8 | 19 % | 0 | 108 |

Hourly today: 09:00 3.06 TB, 10:00 2.02, 11:00 2.09, all from the new indexer pod (10.224.0.114). Before 09:00 the family was under 0.01 TB/hour.

Errors today: 3,097 × code 159 `Timeout exceeded: elapsed 5.0 s, maximum: 5`, 4 × code 394 cancelled.

---

## 3. How it works today (MEASURED, `trader_txns.rs` at `b0aa816e5`)

- **Definition** (module header): a count is `uniqExact(signature, event_index)` over the maker's `pulse.trades` rows on the mint, side pools excluded, the same rule the tape uses.
- **Two sources:**
  - **Hydrate** (`GET /terminal/{mint}/trades`): one grouped read per page over the page's ≤ 200 makers (`build_page_counts_sql`, `:108`). Cheap: 0.8 M rows, 637 calls, 88 GB today.
  - **Live** (room frames): the room counts every fill it folds on top of **one base read per room** (`build_base_sql`, `:127`): all makers' counts for fills at or below the first slot the room folded, minus slots the room saw retracted. **No time bound**, `LIMIT BASE_TRADERS_CAP + 1` (`:63`, 50,000).
- **Retry:** `BASE_RETRY = 30 s` (`:69`). On `Err` the room logs at debug and retries after the wait (`:222`, `:1049`). Nothing counts attempts; the only give-up is `give_up_too_large` (more than 50 K makers or more than `EXCLUDED_SLOTS_CAP` retracted slots, `:898`).
- **Re-reads:** a repair that revises the mint's history (`history_revised`, `:695`), a retraction of a fill inside the base (`slot_retracted`, `:715`), a refused mailbox past `MISSED_TXNS_CAP` (`recover`, `:658`), and every restart start the base over.
- **Deadline:** the tape's guard, `trades_max_secs()` = `TERMINAL_TRADES_MAX_SECS` clamped 1-30, default 5 (`terminal/trades.rs:399`, `:505`).
- **Metrics:** none for this path (no counter for base reads, failures or give-ups; failures are `debug!` logs).
- **Consumer:** the per-row count on the tape (frontend), nothing else.
- **Page read (B):** `build_tape_sql` (`trades.rs:630`): `WHERE mint = ? AND block_time >= now() - INTERVAL 72 HOUR`, newest first, with a first stage over the newest hour that falls through to the full window on a timeout (`:793`).

---

## 4. What must stay exact (invariants)

1. A count shown is `uniqExact` over the maker's stored canonical fills on the mint, side pools excluded, with retracted fills out. A count the base could not provide is shown as **unknown**, never as a smaller number.
2. A tape page shows the stored fills newest first; a timeout never silently returns a shorter page as if it were complete.

---

## 5. Options, ranked

### 5.1 Stop the retry storm (PROPOSED; one small change, same day)

- A base read that times out is **not retried every 30 s for ever**. After N failures (2-3) the room gives the counts up for its life, exactly as it already does for too many makers (`give_up_too_large`), and the rows show unknown (invariant 1 already handles "given up").
- Add counters: base reads by outcome (ok / timeout / error / gave up), re-read reason, rows read.
- **Exact:** unknown is already a legal state. **Effect:** 90 % of today's cost disappears at once (ESTIMATE ~5 TB/day at today's viewing).

### 5.2 Make the base readable for busy tokens (PROPOSED; the real fix)

The base is "all makers' counts up to slot S", and the tape already keeps per-token state in memory and durable rollups per token-day. Two exact ways, both avoid the lifetime scan:
- **Carry it forward:** keep the per-maker counts durably per token (a small `(mint, trader) → n, last_slot` state, written by the room when it folds fills and read back at room start), so a restart or re-view reads one small row set, not 20 M trades. The same "carry forward, full-pass backstop" pattern as issue 11.
- **Or bound the base to what the tape can show:** the tape shows at most 72 h (`TERMINAL_TRADES_WINDOW_HOURS`). A count is only displayed next to a row inside that window, but the count itself is lifetime by definition (Axiom semantics), so this is **not exact** unless the product changes the definition to "fills in the tape window". That is product decision **D1**.
- Until one of these lands, 5.1 keeps the feature correct (unknown) and cheap.

### 5.3 Page read on mega-tokens (B) (PROPOSED, separate small item)

- The first stage already tries the newest hour. For a token whose newest hour alone exceeds the page, the full 72 h fall-through is never needed; today the fall-through runs when the first stage **times out**, which for a mega-token it does, and then the 72 h read times out too (86 % zero results). Serve mega-tokens from the room's RAM tape (it holds the newest rows) and never fall through to the 72 h scan on a timeout; return 503 (the endpoint's existing rule) instead of a 51 M-row scan.
- **Effect:** ~4 TB/day on days a mega-token is open (ESTIMATE).

### 5.4 Rejected

- **Raise the 5 s deadline:** it would make the 20 M-row scan succeed sometimes, at 4× the cost per success, and still re-run on every re-view and restart.
- **Drop the count:** it is a shipped product feature; 5.1 keeps it correct.

---

## 6. The plan, in phases (PROPOSED)

| Phase | What | Owner | Depends on |
|---|---|---|---|
| 1 | Give up after N failed base reads; counters | the feature's author (`sg7342`, st#3738) or this program | nothing; today |
| 2 | Durable carried-forward per-maker counts (or D1) | feature author | D1 if the bounded definition is chosen |
| 3 | Page read: no 72 h fall-through after a first-stage timeout on mega-tokens; RAM tape first | this program | nothing |

---

## 7. Expected effect (ESTIMATE, today's rates)

| | 10-24 pace | After 1 | After 1-3 |
|---|---:|---:|---:|
| Base read | ~20 TB/day | ~1 | ~0.1 |
| Page read, mega-tokens | ~4 TB/day (when open) | ~4 | ~0.2 |
| Page counts | ~0.2 | ~0.2 | ~0.2 |
| **`tape_page`** | **~24 TB/day** | **~5** | **~0.5** |

---

## 8. Defects found (to be filed in `architect/redesign/FINDINGS.md` only when Anand says)

- **S1.** The fill-count base read scans a token's whole stored lifetime (~20 M rows, 265 parts for a busy token) under a 5 s deadline, so it times out 90 % of the time and shows nothing.
- **S2.** A failed base read is retried every 30 s with no attempt cap, for as long as the room is viewed: one token was read 132 times in 2 h, all timeouts.
- **S3.** No metric for base reads, failures or give-ups; failures log at `debug`.
- **S4.** The tape page read falls through to a 72 h scan when its newest-hour stage times out, which on mega-tokens is a 31-51 M row scan that also times out (396 pages / 2.1 TB on one token on 10-23).
- **S5.** The feature reached production (10-24 09:20Z) with no read-cost measurement on staging; the program's read dashboard caught it 2.5 h later.

---

## 9. Unknowns and how each is settled

| # | Unknown | Settled by |
|---|---|---|
| U1 | How many viewed rooms are "busy tokens" (base > 5 s) vs small (base succeeds) | Counters from phase 1; or `query_log` success share per token today (10 % succeed) |
| U2 | Size of a durable per-maker count state (makers per token × viewed tokens) | `uniqExact(trader)` per mint for the 326 tokens of today (bounded read) |
| U3 | Why three mega-tokens were opened 124-396 times a day (one user scrolling, or a poll) | `st_indexer_terminal_http_requests_total{route}` by hour; access logs |
| U4 | Whether the author's session is already aware (the merge was 7 h before this write-up) | Ask; Linear TRE for st#3738 |

---

## 10. Product decisions (genuine, for Anand)

- **D1.** Is the per-wallet fill count a **lifetime** count (Axiom semantics, needs carried-forward state) or a **tape-window** count (last 72 h, cheap, different number)? Phase 1 needs no decision; phase 2 does.

---

## 11. Rules for working on this issue

- Correctness first (C1). A count is either exact or unknown. Never a smaller number.
- Coordinate with the feature's author (st#3738); do not open a competing PR on `trader_txns.rs` without Anand saying who builds.
- **Production is read-only:** `evidence/15-tape-page/chq.sh <file> < sql`; every data-table read bounded, `EXPLAIN ESTIMATE` first, under 2 GB / 20 M rows. Never run a base read yourself (it is ~20 M rows).
- Code: read-only via `git -C /home/anand/TrenchersAI/solana-terminal show/grep <sha>`. Never checkout, pull, fetch or modify that repo. Never run cargo.
- Keep this file and the evidence folder current in the same turn. Commit in `/home/anand/TrenchersAI/architect`, no Co-Authored-By Claude trailer.

---

## 12. History

- 2026-10-24 13:31Z: prod handover to `77c133bc2`; I15-P01 preliminary pass (0 base reads), I15-P02 pass. Base reads before the switch over the day: 2,686 + 328, 5.4 TB.
- 2026-10-24 13:06Z: st#3915 (three Greptile rounds: restart drops `off`; docs line; test's expected count) merged to dev, then st#3906 promoted to main `efe2d7a56`. Prod rollout pending.
- 2026-10-24 12:18Z: st#3911 merged into dev by Anand's account (k8-stack) with the first commit only; Greptile's P1 (restart drops `off`) arrived at 12:18:23Z; fix pushed 12:19Z, re-opened as st#3915 into dev. Promotion st#3906 pending; prod still `b0aa816e5` with no switch.
- 2026-10-24 (later): kill switch built and PR st#3911 opened into dev. Design: a per-room `off` flag set at room creation from a process-cached env read; `base_request`, `apply`, `count_fill` and `count` short-circuit; `fetch_page_counts` answers empty. Two tests. Manifests: prod `0`, staging `1`. Docs: env table row + feature paragraph in `st-indexerd.md`.

- 2026-10-24: research (read-only) after the daily read check showed `tape_page` at ~1 TB/hour. Two causes separated: the new fill-count base read (st#3738, live 09:20Z) with its 30 s retry on 5 s timeouts, and the pre-existing 72 h page read on three mega-tokens from 10-22.
