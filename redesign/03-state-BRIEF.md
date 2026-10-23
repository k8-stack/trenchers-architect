# Phase 3 Brief: State (hand this to a fresh session)

**Written:** 2026-09-28
**For:** a new Claude session that will research Phase 3 and **explain it to Anand as it goes**.
**Output file:** `architect/redesign/03-state.md` (you write this; it does not exist yet).

---

## 0. Read these first, in this order

1. `architect/redesign/HANDOFF.md`: why this program exists. **Section 6 (mistakes) is mandatory.**
2. `architect/redesign/00-plan.md`: section 2 ("understood" and the evidence standard), section 3 (Phase 3 scope),
   section 6 (ground rules, **as amended 2026-09-24**), and the Progress lines at the top. All bind you.
3. `architect/redesign/01-source-BRIEF.md` §3: environment traps. They apply to you in full.
4. `architect/redesign/02-decode.md`: the phase before yours. Read §2 (decoded trade field table) and
   **§10 (WHAT THIS DESIGN ASSUMES)** closely. Phase 2 ends where a typed trade is handed to the registry, and
   Phase 3 starts there.
5. `architect/redesign/FINDINGS.md`: the Summary table, every row tagged `→3`, and the "Carried over" table.
   **Parallel sessions add findings. Re-read "Next free ID" right before you write each one** (it was F-100 on 2026-09-28).
6. `architect/redesign/fix-01-restart-and-heal.md` and `fix-01-pr2c-design.md`: fix-01 **changed boot, hydrate
   and handover** (standby pre-build, the handover record, resume at H+1), which is Phase 3 territory. Read their
   "Current state" sections so you study what is actually live, not what the Phase 3 bullet in the plan remembers.
7. `architect/redesign/TELEMETRY.md`: "Rules for every metric added here".
8. Then come back here.

**Boundaries:** Phase 3 starts where a decoded trade (or create/migrate event) reaches the registry. It ends where
state is read out: by the board/column publisher, rooms, the ClickHouse writer, and the HTTP API. Room lifecycle is
Phase 5, storage schema is Phase 4, and Redis transport is Phase 6. Note where state is handed to them, but do not
study them.

---

## 1. Your job in one paragraph

Work out **what the in-RAM truth is**: the registry and its token cards, the phases a token moves through, the
column indexes users browse, every cap, TTL and eviction, and how all of it survives a crash or deploy
(`registry:snapshot`, the write fence, boot hydrate, the standby pre-build). Do it from code and live production
only. For every piece of state, find **where two things should agree and nothing checks that they do**: a card
field versus ClickHouse, the snapshot versus live RAM, a column index versus the cards it indexes, a live writer
versus a reconciler. Teach Anand as you go. **No fixes.** Every defect goes into `FINDINGS.md`.

---

## 2. How to work with Anand

- Go in small steps. After each sub-topic in §4, **stop and explain** in plain language: what the structure is, why
  it exists, what surprised you. Then ask whether to continue or dig deeper.
- Concrete: actual file and line, actual constant, actual live number.
- Label everything **CONFIRMED** (code and live), **INFERRED** (code only), or **UNKNOWN**.
- Research sequentially so Anand can follow. You may use an agent for a pure file-location sweep; you read the
  code yourself.

---

## 3. Environment traps (short version; full list in `01-source-BRIEF.md` §3)

- **Prod has moved.** Phases 1 and 2 cited `58625438f`. On 2026-09-28 prod `st-indexerd` runs **`ce0df48df`**.
  Confirm the live pod image yourself first, cite `file:line` at whatever commit prod runs, and read from a worktree
  in your scratchpad:
  `git -C /home/anand/TrenchersAI/solana-terminal worktree add <scratchpad>/src <prod-sha>`.
  **Never read from `/home/anand/TrenchersAI/solana-terminal` itself** (that checkout is thousands of commits stale).
  For every finding, also check `origin/dev` and say whether it is present, changed or fixed there.
- **kubectl read-only:** `get`, `describe`, `logs`. Prod: `--context franktrench-production-admin -n trenchers`.
  Staging is the same context with `-n staging`. Never print secret values.
- **Redis is read-only too.** You may need to size `registry:snapshot` (`MEMORY USAGE`, `HLEN`, `TYPE`, `TTL`). Use
  only read commands, never `DEL`, `SET` or `CONFIG SET`, and never dump full values (they are large). If you cannot
  reach Redis without an exec that the permission classifier blocks, say so and use metrics and logs instead.
- **Ops MCP read-only** (`mcp__trenchers-ops-ro__*`): `ch_query` (at most 3 at once), `prom_query` (always
  `namespace="trenchers"`; a bare `sum()` includes staging), `logs_query`. `prom_discover` ignores its pattern; use
  `count by (__name__) ({__name__=~"<regex>"})`. `increase()` across a pod restart lies.
- **An absent Prometheus series usually means the event never happened.** Grep for the call site before calling a
  metric dead.
- **Never run cargo locally.** Measurement-only code is allowed under amended rule 1, but **in Phase 3 only PROPOSE
  metrics** (add them to `TELEMETRY.md` as `PROPOSED`). Build nothing unless Anand says so.

---

## 4. Scope: what Phase 3 must answer

### 4.1 The map of in-RAM state (do this first, show it to Anand before going deep)

One table of **every long-lived in-memory structure** in `st-indexerd` that holds per-token or per-market state:
`structure` · `file:line` · `keyed by` · `what it holds` · `bounded? (cap / TTL / eviction)` · `persisted? where` ·
`live size in prod` (metric or log).

Starting pointers at `ce0df48df` (confirm, and look for ones this list misses):
`registry/mod.rs`, `registry/durable_mints.rs`, `registry/evicted_markets.rs`, `registry/pending_fills.rs`,
`registry/frame_seq.rs`, `persistence/snapshot.rs`, `persistence/cpmm_watch.rs`, `token_card.rs`, `window_ring.rs`,
`rate_window.rs`, `memory_budget.rs`, `pool_book.rs`, `pool_topology.rs`, `holder_state.rs`, `holder_book.rs`,
`trades_recent.rs`, `board_publisher.rs` (only the part that reads state), `leader.rs`.

### 4.2 The token card, field by field

For the card struct: every field, with `type` · `who writes it (file:line)`, where there can be several writers
(live apply, reconcilers, backfills, boot hydrate) · `persisted in the snapshot?` · `restored on boot from where` ·
`who reads it`. The **multiple-writers** column is the point: for each field with more than one writer, say who
wins and whether anything checks that they agree. Phase 1 §4.7 (other sources) and Phase 2 found reconcilers and
backfills that overwrite card fields, so cross-reference them.

### 4.3 Token phases

The phases a token can be in (new, curve, graduating, graduated, migrated, dormant, evicted, ...) as the code defines
them. For each transition: what moves the token (`file:line`), whether it can be missed or reversed, and what the
user sees when it is. Link to Phase 2's graduation matrix (`02-decode.md` §5) and F-096 (LaunchLab/stonkfun
graduates go dark on CPMM).

### 4.4 Column indexes and sort keys

The columns users browse (new pairs, about to graduate, graduated, and so on): how each is built, its sort key, its
size cap, how often it updates, and whether a card can be missing from a column it belongs in, or stuck in one it
left. Does anything check that the index matches the cards?

### 4.5 Every cap, TTL and eviction path

For each: `constant` · `code default (file:line)` · `env override` · `live prod value` · `what gets evicted and when`
· `what the user sees for an evicted token` · `can an evicted token come back, and with what state`.
Include memory: how much the registry holds live, how that grows, and what bounds it.

### 4.6 Snapshot and crash recovery

- What `registry:snapshot` holds, its format and size in prod and staging, and its write cadence.
- The Lua write fence: what it guarantees, and what happens when a non-leader writes.
- Boot: hydrate from the snapshot, its age gate, the ClickHouse replay on top, and the standby pre-build fix-01
  added. What is exact and what is approximate after a boot?
- What is lost on a crash compared with a planned handover. Trace one real deploy from logs: snapshot age at boot,
  cards hydrated, cards replayed, time taken.
- Does the snapshot ever disagree with live RAM, or with ClickHouse? Is that ever checked?

### 4.7 Duplicates and ordering at the registry

- F-039: the registry has no signature dedup. Confirm on the prod commit and `origin/dev`, then measure its effect
  with T9 (`st_indexer_trade_duplicate_lane_pairs_total`, live since 2026-09-26): how many duplicates were applied
  twice, and to which fields.
- F-020: cross-lane reorder. T3 (`st_indexer_registry_out_of_order_fills_total`) is live. Read it and say what an
  out-of-order fill does to each card field (the card price is guarded by design; check the others).

### 4.8 Trace one real record

Pick one real token that traded in the last hour. Show its card as held in RAM (via the API or a debug endpoint),
its entry in `registry:snapshot` if readable, the ClickHouse facts it was built from, and which column(s) it sits
in. Mark every field where those sources disagree, and explain why.

---

## 5. Starting leads (verify each, trust none)

| Lead | Source |
|---|---|
| F-039 · no signature dedup in the registry; duplicates double-count the card | FINDINGS.md `1→3` |
| F-020 · cross-lane reorder; the card price is guarded, frequency now measurable via T3 | FINDINGS.md |
| F-057 · a handover resume band refused CPMM card edges (fixed on dev #2712): check what the fix assumes | FINDINGS.md |
| F-087 · Mayhem-mode tokens have 2B supply, so their card market cap is 2x low (fix on dev #2830) | FINDINGS.md |
| F-091 / F-096 · graduate brand lost; LaunchLab/stonkfun graduates go dark on CPMM (fix on dev #2831) | FINDINGS.md |
| F-052 · indexer reserves about 2x the memory it uses | FINDINGS.md |
| Memory note (unverified): carded mints never evict their per-mint window tracker, about +0.10 GB/h in prod, about 5–6 days to 26 GiB | memory, 2026-09-21 |
| Memory note (unverified): staging holds about 1.1M cards against prod's about 600k; `registry:snapshot` about 1.3 GB filled staging Redis twice; the proposed real fix is a registry cold-prune | memory + HANDOFF §3 |
| fix-01 standby pre-build and handover: what the boot now does, and what it assumes | fix-01 docs |
| `02-decode.md` §10 assumptions that land in state (decimals, supply, quote mints, brand) | Phase 2 |

---

## 6. What `03-state.md` must contain

Follow the "understood" standard in `00-plan.md` §2:

1. **State map** (4.1).
2. **Token card field table** with the writers / who-wins / checked? columns (4.2).
3. **Token phase diagram** with every transition and how each can fail (4.3).
4. **Column indexes** (4.4).
5. **Config table**: every cap, TTL, eviction and interval, with code default (`file:line`) and live prod value (4.5).
6. **Snapshot and recovery**: what is exact after a boot and what is not, with one real deploy traced (4.6).
7. **Duplicates and ordering** with live T3 and T9 numbers (4.7).
8. **One real record traced** (4.8).
9. **Failure modes**: for each, how it fails and **what that looks like from outside**. "It looks fine" is a finding.
10. **Open unknowns**: what you could not determine and why.
11. **WHAT THIS DESIGN ASSUMES**: the invariants the state layer relies on that could silently stop being true
    (volume growth against caps, the snapshot fitting in Redis, one writer, boot finishing before users notice,
    reconcilers never racing live apply, token phases only moving forward). **This is the most important section.**
    Phase 10 is built from it.

Every code claim cites `file:line` at the prod commit, plus its `origin/dev` status. Every production claim includes
the query and its result.

---

## 7. Keep the ledgers current (same turn, never later)

> **Rules 5-8 of `00-plan.md` §6 (Anand, 2026-09-29) apply in full:** every problem noticed goes into `FINDINGS.md` proven or
> not (UNKNOWN/INFERRED is fine, unrecorded is not); every metric into `TELEMETRY.md` the same turn; all ledgers + the
> phase doc + the Progress line move together; any agent brief restates these rules and returns exact ledger edits if it
> cannot write here.

- **Every defect → `FINDINGS.md`**: re-read "Next free ID" immediately before writing, add a row to the Summary
  table, add a section under a new heading `## Phase 3: State (studied <date>)`, and bump "Next free ID". Each
  entry gets a severity (S1–S4), status, evidence and `origin/dev` status. When you confirm or disprove a
  carried-over item, give it an F-ID and mark it in the "Carried over" table.
- A disproved hypothesis goes under "Retracted hypotheses" with the next free R-ID. Never delete it.
- **Every proposed metric → `TELEMETRY.md`**, next free T-ID, status `PROPOSED`, and the finding it serves.
- Keep the Progress line at the top of `00-plan.md` current as you go: Phase 3 in progress, then done, and where
  its file is.

---

## 8. Done means

- `03-state.md` is written with every section in §6.
- `FINDINGS.md`, `TELEMETRY.md` and the `00-plan.md` Progress line are updated.
- Anand has had each sub-topic explained and could ask questions.
- Nothing in the codebase, cluster or Redis was changed.
- Then stop. **Do not start Phase 4.** Anand decides when.
