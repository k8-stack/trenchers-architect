# Phase 2 Brief: Decode (hand this to a fresh session)

**Written:** 2026-09-25
**For:** a new Claude session that will research Phase 2 and **explain it to Anand as it goes**.
**Output file:** `architect/redesign/02-decode.md` (you write this; it does not exist yet).

---

## 0. Read these first, in this order

1. `architect/redesign/HANDOFF.md`: why this program exists. **Section 6 (mistakes) is mandatory.**
2. `architect/redesign/00-plan.md`: section 2 ("understood" and the evidence standard), section 3 (Phase 2 scope) and
   section 6 (ground rules, **as amended 2026-09-24**). All three bind you.
3. `architect/redesign/01-source-BRIEF.md`: the Phase 1 brief. **Its section 3 (environment traps) applies to you in
   full.** Phase 2 follows the same way of working.
4. `architect/redesign/FINDINGS.md`: read the Summary table, and read in full every row marked `1→2` plus the
   "Carried over from the handoff" table. Those are Phase 2's starting leads (listed again in §5 below).
5. `architect/redesign/TELEMETRY.md`: "Rules for every metric added here". T6 (parser calls) is Phase 2 territory.
6. Then come back here.

Phase 1 ended where a raw transaction is handed to a decoder. **Phase 2 starts there and ends where a typed trade
(or migration/create event) is handed to the registry and writer.** Do not re-study Phase 1.

---

## 1. Your job in one paragraph

Work out **how raw transaction bytes become a typed trade**, for every live venue, from code and live production
only. For every field of a decoded trade, decide whether it is **parsed** (read directly from the transaction),
**derived** (computed from parsed fields), or **guessed** (a default, fallback, hard-coded mapping or inference that
looks like data). The known example is `target_dex`, guessed from an instruction version while the pool address in
the same event is parsed correctly. Your job is to find **every other instance of that pattern**. Teach Anand as you
go. **No fixes.** Every defect goes into `FINDINGS.md`.

---

## 2. How to work with Anand

- Go in small steps. After each sub-topic in §4 (and after each venue or venue family), **stop and explain** in
  plain language: what the decoder does, what the trade looks like, what surprised you. Then ask whether to continue
  or dig deeper.
- Concrete: actual file and line, actual instruction bytes or field names, actual production numbers.
- Label everything **CONFIRMED** (code and live/chain), **INFERRED** (code only), or **UNKNOWN**.
- Research sequentially so Anand can follow. You may use an agent for a pure file-location sweep; you read the
  code yourself.

---

## 3. Environment traps (short version; full list in `01-source-BRIEF.md` §3)

- **Read code at the commit prod runs.** Prod `st-indexerd` was on **`58625438f`** as of 2026-09-25. Confirm from the
  live pod image first, then read from a worktree in your scratchpad:
  `git -C /home/anand/TrenchersAI/solana-terminal worktree add <scratchpad>/src 58625438f`.
  **Never read from `/home/anand/TrenchersAI/solana-terminal` itself** (it is about 2,700 commits stale).
- **`dev` is far ahead of prod and has already changed decode-adjacent code** (for example the six fix-01 PRs,
  #2714's migration guard and #2718's store rule). For **every** finding, also check `origin/dev` and say whether it
  is still present, changed or fixed there. Example: the `target_dex` guess is at
  `crates/st-indexer/src/parser/pumpfun.rs:69-72` on `58625438f` (the handoff's `st-indexerd.rs:~3461` pointer is
  stale), and that literal match is gone on `origin/dev`, replaced by `GraduationVersion::{wire_target_dex,
  live_target_dex}`. Verify what replaced it before calling it fixed.
- **kubectl read-only:** `get`, `describe`, `logs`. Prod: `--context franktrench-production-admin -n trenchers`.
  Never print secret values.
- **Ops MCP read-only** (`mcp__trenchers-ops-ro__*`): `ch_query` (at most 3 at once), `prom_query` (always
  `namespace="trenchers"`), `logs_query`. `prom_discover` ignores its pattern; use
  `count by (__name__) ({__name__=~"<regex>"})`.
- **Verify against the chain, not our own tables.** The last session asserted a Raydium migration from our own
  mislabelled field. To prove a decode is right or wrong, compare with the transaction itself (public RPC
  `getTransaction`, or Solscan/Helius parsed output) and with `pulse.pools`. **Axiom addresses tokens by pool
  address, not mint.**
- **An absent Prometheus series usually means the event never happened.** Grep for the call site before calling a
  metric dead.
- **Never run cargo locally.** Measurement-only code is allowed under amended rule 1, but **in Phase 2 only
  PROPOSE metrics** (add them to `TELEMETRY.md` as `PROPOSED`). Build nothing unless Anand says so.

---

## 4. Scope: what Phase 2 must answer

### 4.1 The venue map (do this first, show it to Anand before going deep)

One table, every row verified in code and production:

`program id` · `venue name` · `decoder function (file:line)` · `instructions/events decoded` ·
`subscribed? (from Phase 1)` · `trades stored last 24h` (ClickHouse) · `tx delivered last 24h` (if measurable).

Parser files at `58625438f` (confirm, and look for ones this list misses):
`parser/mod.rs`, `parser/pumpfun.rs`, and in `parsers/`: `pump_fun*.rs` (event, create, migrate, collect),
`pump_swap.rs`, `raydium_amm.rs`, `raydium_cpmm.rs`, `launchlab.rs`, `meteora_dbc.rs`, `meteora_damm_v1.rs`,
`meteora_damm_v2.rs`, `meteora_dlmm.rs`, `whirlpool.rs`, `boop.rs`, `heaven.rs`, `moonit.rs`, `printr.rs`,
`send_fun.rs`, `sugar.rs`, `trench.rs`, `token_metadata.rs`. Also `discriminators.rs`, `idl.rs`, `dex_metas.rs`,
`venue.rs`, `tx.rs`.

Flag every mismatch: subscribed but not decoded, decoded but not subscribed, delivered but not stored (F-018:
DLMM and DAMM v1 stored zero trades since 2026-09-21), and venues with no graduation/migration detection.

### 4.2 What a decoded trade contains, field by field

For the trade struct (and the migrate/create event structs), list **every field** with:
`field` · `type` · `where it comes from (file:line)` · **`parsed / derived / guessed`** · `fallback if missing` ·
`who consumes it downstream`.

The **guessed** column is the point of this phase. A guess includes: a hard-coded mapping (version → venue), a
default that looks like a real value (`decimals = 6`), a quote mint assumed from context, a brand used as a program
label (F-019: `pulse.trades.venue` is the token's brand, not the executing program), an inferred side or amount.
For each guess, measure how often it is wrong in production, against the chain.

### 4.3 Decimals

- How decimals are resolved: which source, which fallbacks, and when.
- What `token_decimals_known = 0` and `token_decimals_source = 'unknown'` mean, and what the trade uses instead.
- Query prod: share of trades and cards with unknown decimals, by venue.
- Downstream: which numbers are wrong (price, market cap, amount) when the fallback is wrong, and by how much.

### 4.4 Price and market cap

- Exactly how price and market cap are computed per venue (curve maths vs pool reserves vs swap amounts), with
  `file:line`.
- Which quote mints are handled (SOL, USDC, USDT, others), and how a non-SOL quote is converted. Note F-036: the
  quote-mint lists diverge between the tee and the lane router.
- Supply used for market cap: from where, and whether it can be stale or guessed.
- Pick one real trade per major venue and recompute its price by hand from the chain transaction. Compare with what
  we stored.

### 4.5 Graduation and migration detection, per launchpad

- For every launchpad (pump.fun, LaunchLab, Meteora DBC, boop, heaven, moonit, printr, send_fun, sugar, trench,
  stonkfun, others found): **is graduation detected?** How, where, and to which destination?
- Re-verify the handoff claims against prod and `origin/dev`:
  - `target_dex` guessed from the version (about 49/day `v1` labelled raydium actually on PumpSwap; about 27/day `v2`
    wrong). Measure the current mislabel rate with `pulse.graduations` joined to `pulse.pools` on mint.
  - **stonkfun has zero graduation detection** (4th busiest venue).
  - **Tokens go permanently stale after graduation** (we ingest nothing afterwards). Measure: graduations joined to
    post-graduation trades, grouped by destination venue.
- F-066 (v1 pump.fun graduates blacked out on their own PumpSwap pool) was fixed on dev by #2714. Check what that
  fix assumes.

### 4.6 Failure modes and drift

- What happens when a program upgrades its IDL or instruction layout: does the decoder fail loudly, return nothing,
  or return wrong values? (Memory: parser drift research on 09-13 found no watcher and an unalerted WARN. Verify it,
  including `program_watch.rs`.)
- What happens on a transaction the decoder half-understands: router transactions, multi-hop swaps, CPI-wrapped
  trades, one transaction with several venues.
- Investigate F-029: a pump.fun trade stored with USDC as its mint. Find the cause in the decoder.
- Every parser runs on every transaction (F-022: 17 parsers, not 13). Note what that costs, but only record it as
  hygiene.

### 4.7 Trace one real record

Pick one real trade from the last hour. Show the raw transaction (instruction data, accounts, inner
instructions/logs), the decoder path it took (`file:line`), every field of the decoded trade with its value, and
the row it became in `pulse.trades`. Mark any field whose stored value differs from what the chain says.

---

## 5. Starting leads (from Phase 1 and the handoff; verify each, trust none)

| Lead | Source |
|---|---|
| F-018 · DLMM (12.6M tx/day delivered) and DAMM v1 stored zero trades since 2026-09-21 | FINDINGS.md, `1→2` |
| F-019 · `pulse.trades.venue` is the token's brand, not the executing program | FINDINGS.md |
| F-022 · every transaction runs all parsers; no program-presence gate | FINDINGS.md |
| F-029 · a pump.fun trade stored with USDC as its mint | FINDINGS.md, `1→2` |
| F-036 · divergent quote-mint lists (tee has no USDT; lane router has it) | FINDINGS.md |
| F-042 · `event_index` venue bands hand-typed in 5 write paths | FINDINGS.md |
| F-066 · v1 graduates blacked out on their PumpSwap pool (fixed on dev, #2714) | FINDINGS.md |
| `target_dex` guessed from the version | handoff §5 |
| stonkfun: no graduation detection | handoff §5 |
| Tokens permanently stale after graduation | handoff §5 |
| Decimals often `unknown` | handoff §5 |
| R-001 (retracted): "venues sharing an `event_index` band collide and drop trades". Read why before re-deriving it | FINDINGS.md |

---

## 6. What `02-decode.md` must contain

Follow the "understood" standard in `00-plan.md` §2:

1. **Venue map** (4.1).
2. **Decoded trade field table** with the parsed / derived / guessed column (4.2), and the same for migrate and
   create events.
3. **Every guess found**, each with its measured wrong-rate in prod against the chain.
4. **Decimals** (4.3) and **price / market cap** (4.4), with the hand recomputation per venue.
5. **Graduation matrix**: launchpad → detected? → how → destination parsed or guessed → post-graduation coverage.
6. **One real record traced** (4.7).
7. **Failure modes**: how each decoder fails and **what that looks like from outside**. "It looks fine" is a finding.
8. **Config table**: every decode-related constant, allowlist and env flag, with its code default (`file:line`) and
   live prod value.
9. **Open unknowns**: what you could not determine and why.
10. **WHAT THIS DESIGN ASSUMES**: the invariants the decoders rely on that could silently stop being true
    (instruction layouts, program ids, a launchpad adding a new destination, quote mints, decimals conventions,
    event ordering inside a transaction). **This is the most important section.** Phase 10 is built from it.

Every code claim cites `file:line` at `58625438f`, plus its `origin/dev` status. Every production claim includes
the query and its result.

---

## 7. Keep the ledgers current (same turn, never later)

- **Every defect → `FINDINGS.md`**: next free F-ID (check the bottom of the Summary table first; another session may
  be adding rows), a row in the Summary table plus a section under a new heading `## Phase 2: Decode (studied
  <date>)`, with severity (S1–S4), status, evidence and `origin/dev` status. When you confirm or disprove a
  carried-over handoff item, give it an F-ID and mark it in the "Carried over" table.
- A disproved hypothesis goes under "Retracted hypotheses" with the next free R-ID. Never delete it.
- **Every proposed metric → `TELEMETRY.md`**, next free T-ID, status `PROPOSED`, and the finding it serves.
- When you finish, update the status at the top of `00-plan.md` to say Phase 2 research is done and where its file is.

---

## 8. Done means

- `02-decode.md` is written with every section in §6.
- `FINDINGS.md`, `TELEMETRY.md` and the `00-plan.md` status are updated.
- Anand has had each sub-topic explained and could ask questions.
- Nothing in the codebase or cluster was changed.
- Then stop. **Do not start Phase 3.** Anand decides when.
