# Phase 4 Brief: Storage (hand this to a fresh session)

**Written:** 2026-09-30
**For:** a new Claude session that will research Phase 4 and **explain it to Anand as it goes**.
**Output file:** `architect/redesign/04-storage.md` (you write this; it does not exist yet).

---

## 0. Read these first, in this order

1. `architect/redesign/CLAUDE.md`: **the ledger rules. They override anything older, including wording in earlier briefs.**
2. `architect/redesign/HANDOFF.md`: why this program exists. **Section 6 (mistakes) is mandatory.**
3. `architect/redesign/00-plan.md`: section 2 ("understood" and the evidence standard), section 3 (Phase 4 scope),
   section 6 (ground rules, as amended), and the Progress/Status lines at the top.
4. `architect/redesign/01-source-BRIEF.md` §3: environment traps. They apply to you in full.
5. `architect/redesign/03-state.md`: the phase before yours. Read §6 (snapshot and recovery), §7 (duplicates:
   F-153 is a **storage** loss), §10 (Open unknowns: U-3, U-4 and U-10 are routed to Phase 4) and **§11 (WHAT THIS
   DESIGN ASSUMES)**.
6. `architect/redesign/FINDINGS.md`: the Summary table and every row tagged `→4`. **Re-read "Next free ID" right before
   you write each finding** (it was F-156 on 2026-09-30).
7. `architect/redesign/TELEMETRY.md`: "Rules for every metric added here" and the catalogue (the last T-ID was T51 on
   2026-09-30; re-read before adding).
8. `fix-01-restart-and-heal.md` (the heal paths write to ClickHouse) and `fix-02-redis-registry-mirror.md` (the Redis
   snapshot). Read their "current state" sections so you study what is live.
9. Then come back here.

**Boundaries:** Phase 4 covers **what survives a restart and what serves history**. That means ClickHouse (`pulse.*`)
plus any other durable store on the user path, the indexer's write path into it, materialized views and derived
tables, retention and tiering, and where the API reads from. In-RAM state was Phase 3. Redis as a **transport** is
Phase 6. The Redis **snapshot** was studied in Phase 3 and is being fixed in fix-02, so only note how it relates to
ClickHouse. Room/tape delivery is Phase 5.

---

## 1. Your job in one paragraph

Work out **what is stored, how it gets there, what is derived from it, and who reads it back**, from code at the commit
prod runs and live production only. For every stored or derived table, find **where two things should agree and
nothing checks that they do**: raw trades vs a rollup, a materialized view vs a backfill that re-inserts, a table vs
the card that was rebuilt from it, one write path's key scheme vs another's. The data layer has been "correct every
time it was checked against a complaint" (`00-plan.md` §0). Test that claim instead of trusting it: F-153 already
shows real trades dropped from storage by a key collision. Teach Anand as you go. **No fixes.**

---

## 2. The ledger rules (copied from `CLAUDE.md`; binding)

1. **Only TRUE findings go into `FINDINGS.md`, and every true one goes in the moment it is shown.** A finding is a verified
   defect: CONFIRMED (code AND production/chain), or INFERRED only where the code plainly shows the defect (e.g. a missing
   agreement check). Never skip a real defect as "by design", "rare" or "later". An observation not yet shown to be wrong
   (uninvestigated counter, a number that moved, a guessed cause, intended design, comment wording) goes in the phase
   document's "Open unknowns" with what will settle it; it becomes a finding only once verified. (R-006: fifteen unverified
   items were written as findings on 2026-09-29 and removed.)
2. **Every metric goes into `TELEMETRY.md` in the same turn** it is proposed, built, changed, PR'd, merged, deployed or read.
   Exact names and label sets as prod emits them; every row names the F-IDs it serves.
3. **All ledgers move together, same turn, before reporting done:** `FINDINGS.md`, `TELEMETRY.md`, the phase document
   (`04-storage.md`) and the `00-plan.md` Progress line. Say in the reply which files were updated.
4. **Re-read "Next free ID" in `FINDINGS.md` (and the last T-ID in `TELEMETRY.md`) immediately before writing.** Parallel
   sessions assign IDs.
5. **Any agent you launch gets rules 1-4 in its brief.** An agent that cannot write here returns the exact ledger edits in
   its report, and you apply them the turn you receive it.

**FINDINGS.md layout for this phase:** add sections under a new heading `## Phase 4: Storage (studied <date>)`. The
Summary table's Phase column already uses `4` for fix-01 build-work findings (F-079..F-121), so write **`4 (storage)`** for
yours to keep them apart.

---

## 3. How to work with Anand

- Go in small steps. After each sub-topic in §5, **stop and explain** in plain language: what the table or path is,
  why it exists, what surprised you. Then ask whether to continue or dig deeper.
- Concrete: actual file and line, actual DDL, actual query and its result.
- Label everything **CONFIRMED**, **INFERRED** or **UNKNOWN** (see rule 1 for what may be a finding).
- Research sequentially so Anand can follow. You may use an agent for a pure file-location sweep; you read the code yourself.

---

## 4. Environment traps (short version; full list in `01-source-BRIEF.md` §3)

- **Prod has moved again.** On 2026-09-30 prod `st-indexerd` runs **`0450a8009`**. Confirm the live pod image yourself,
  cite `file:line` at whatever commit prod runs, and read from a worktree in your scratchpad:
  `git -C /home/anand/TrenchersAI/solana-terminal worktree add <scratchpad>/src <prod-sha>`.
  **Never read from `/home/anand/TrenchersAI/solana-terminal` itself** (that checkout is thousands of commits stale).
  Also check the st-api image (it reads history) and cite its commit where you use its code. For every finding, check
  `origin/dev` and say whether it is present, changed or fixed there.
- **ClickHouse is read-only.** Use `mcp__trenchers-ops-ro__ch_query`, `ch_tables` and `ch_schema`. **No DDL, no
  INSERT, no OPTIMIZE, no mutations.** Run at most 3 `ch_query` calls at once (the proxy flakes). Always bound queries by
  time or partition: `pulse.trades` is ~1.75B rows / 282 GiB, and old partitions sit on Azure Blob, where a full scan is
  slow and costs money. Prefer `system.parts`, `system.tables`, `system.columns`, `system.query_log` and
  `system.mutations` for structure and cost questions.
- **kubectl read-only:** `get`, `describe`, `logs`. Prod: `--context franktrench-production-admin -n trenchers`.
  Never print secret values.
- **Prometheus via the ops MCP:** always filter `namespace="trenchers"`; `prom_discover` ignores its pattern (use
  `count by (__name__) ({__name__=~"<regex>"})`); `increase()` across a restart lies.
- **An absent Prometheus series usually means the event never happened.** Grep for the call site before calling a
  metric dead.
- **Never run cargo locally.** Measurement-only code is allowed under amended rule 1, but **in Phase 4 only PROPOSE
  metrics** (add them to `TELEMETRY.md` as `PROPOSED`). Build nothing unless Anand says so.

---

## 5. Scope: what Phase 4 must answer

### 5.1 The storage map (do this first, show it to Anand before going deep)

Prod `pulse` has **47 tables** (`ch_tables`, 2026-09-30). The largest: `trades` 1.75B rows / 282 GiB, `transfers` 386M /
38.6 GiB, `candles_1s` 194M / 13 GiB, `trader_pnl_daily` 146M / 10.2 GiB, `holder_state` 159M / 8.6 GiB, `candles_1m` 69M /
4.7 GiB, `trades_unpriced`, `cohorts`, `mint_daily`, `creates`, `token_card`. Many are small ledgers and control tables
(`watermark`, `ingest_breaks`, `ingest_pins`, `trade_key_breaks`, `*_backfill_ledger`, `schema_fingerprint`, ...).

One table, one row per table (and per materialized view):
`table` · `engine` (and ORDER BY / PARTITION BY / TTL) · `raw or derived` · `written by (file:line)` · `read by (API
route / indexer job / bot)` · `on the user path?` · `rows / size / newest row` (live) · `storage tier (local / Blob)`.

Also list any **other durable store on the user path** (Postgres tables the API serves market data from, if any) and say
why it is there.

### 5.2 The write path: indexer → ClickHouse

- Every writer (live writer, heal/replay lanes, backfills, reconcilers, repair jobs): what it writes, batch size and
  interval, the insert settings used, and the dedup it relies on (F-041: the writer's 15-minute dedup window is process
  memory).
- The **trade key**: how `(slot, signature, event_index)` is built per venue, the hand-typed `event_index` bands (F-042),
  and the collision that drops real trades (F-153, with its slot cutover pin in `pulse.ingest_pins`). Settle what happens
  to rows before the cutover.
- Backpressure and failure: what happens when ClickHouse is slow or refuses inserts (buffering, memory, drops, retries,
  `trades_unpriced`, `shed_ranges`). What does the user see, and is it recorded anywhere?
- Which store is the source of truth when RAM and ClickHouse disagree, per field.

### 5.3 Materialized views and derived tables

- Every MV and its target (candles_1s, candles_1m, mint_daily, trader_pnl_daily, mint_price_summary, holder tables,
  ...): source, aggregation, engine, and whether it is **re-insert safe**. Memory note (unverified): heal/backfill
  writers that re-insert rows made the `mint_daily` MV double-fold on ft-1 (148%). Check whether that can happen in prod
  today.
- Which derived tables are rebuilt or repaired by jobs (`candle_repair*`, `candle_day_trust`, `*_backfill_ledger`,
  `mint_daily_confirmed`) and what each repair assumes.
- **Raw vs derived agreement:** F-072 (rollup disagrees with raw for ~2-3% of mints) and T31 (rollup parity check). Read
  the live numbers and say which side is wrong.

### 5.4 Retention, tiering and partitioning

- Partition key and ORDER BY of `trades`, and what that means for the reads users actually make (by mint vs by slot:
  F-071, full-history reads that cannot finish).
- TTLs and the Blob cold tier: what moves when, what reading it costs, and which user reads hit it.
- **Backups:** memory note (unverified): prod ClickHouse has no backups. Verify from config and the cluster, and say what
  a disk loss would cost.

### 5.5 Where history is read from

- Every API route and indexer job that reads history (candles, trades tape backfill, token page, PnL, holders, boot
  replay and counter rebuild): which table, which query shape, and whether it prefers RAM, ClickHouse or Redis.
- The boot and rebuild paths that read ClickHouse back into RAM: F-151 (the boot replay drops every trade except pump.fun
  curve trades), F-147 (the counter rebuild gives up on some mints), F-127 (card counters never compared with
  `pulse.trades`), F-155 (rolling windows disagree with `pulse.trades`), and 03-state open unknowns U-4 (history rebuild
  failures) and U-10 (how 24h windows are re-primed at boot).
- Query cost: use `system.query_log` to rank the user-path queries by read bytes and duration over 24h.

### 5.6 Trace one real record

Pick one real trade from the last hour. Show its row in `pulse.trades` (every column), each derived row it feeds
(candle 1s/1m, mint_daily, trader_pnl_daily, ...) with the values it contributed, and what the API returns for it. Mark
every place where a derived value does not match what the raw row implies.

---

## 6. Starting leads (verify each, trust none)

| Lead | Source |
|---|---|
| F-153 · two venues' trades share a key; about 37/h real trades dropped from storage; fixed only from a slot cutover | FINDINGS.md, 03-state §7 |
| F-041 · writer dedup window is process memory, so post-restart replays can double-fold MVs | FINDINGS.md `1→4` |
| F-042 · hand-typed `event_index` bands in 5 write paths | FINDINGS.md `1→4` |
| F-046 · live and heal used different dust rules (fix merged, check it is in prod) | FINDINGS.md `1→4` |
| F-067 · healer stamped `block_time = now()`; historic rows not re-dated | FINDINGS.md `1→4` |
| F-071 / F-073 · full-history reads cannot finish on slot-ordered trades with old partitions on Blob | FINDINGS.md `1→4` |
| F-072 · rollup disagrees with raw for about 2-3% of mints (T31) | FINDINGS.md `1→4` |
| F-127 / F-147 / F-151 / F-155 · card vs ClickHouse disagreements from Phase 3 | FINDINGS.md, 03-state |
| 03-state U-3, U-4, U-10 · supply drift counter, history rebuild failures, window re-priming at boot | 03-state §10 |
| Memory (unverified): prod ClickHouse has no backups (P0) | memory |
| Memory (unverified): the storage review said the Blob cost is driven by bundle scans of old mints | memory |
| Memory (unverified): the `candles_1m` backfill has been dead since 09-13 (Code 452) | memory |
| Memory (unverified): `trades_v2` was due to be dropped after 09-26 (it is not in today's table list; confirm what replaced it) | memory |
| `02-decode.md` §10 and `03-state.md` §11 assumptions that land in storage | Phases 2, 3 |

---

## 7. What `04-storage.md` must contain

Follow the "understood" standard in `00-plan.md` §2:

1. **Storage map** (5.1).
2. **Write path**, per writer, with the key scheme and dedup (5.2).
3. **Materialized views and derived tables**, each marked re-insert safe or not (5.3).
4. **Retention, tiering, partitioning and backups** (5.4).
5. **Read path**: every history reader, with its query shape and cost (5.5).
6. **Config table**: every batch size, interval, TTL, dedup window, pin and insert setting, with code default
   (`file:line`) and live prod value.
7. **One real record traced** from raw row to every derived row and the API (5.6).
8. **Failure modes**: for each, how it fails and **what that looks like from outside**. "It looks fine" is a finding
   only once shown (rule 1). Otherwise it is an open unknown.
9. **Open unknowns**: every observation not yet shown to be a defect, with what will settle it.
10. **WHAT THIS DESIGN ASSUMES**: the invariants storage relies on that could silently stop being true (keys never
    collide, writers never re-insert, MVs see each row once, ClickHouse is always there, history fits a read budget, Blob
    is cheap enough, a restart never loses the writer's buffer). **This is the most important section.** Phase 10 is
    built from it.

Every code claim cites `file:line` at the prod commit, plus its `origin/dev` status. Every production claim includes
the query and its result.

---

## 8. Done means

- `04-storage.md` is written with every section in §7.
- `FINDINGS.md`, `TELEMETRY.md` and the `00-plan.md` Progress line are updated in the same turns as the work (rule 3).
- Anand has had each sub-topic explained and could ask questions.
- Nothing in the codebase, cluster, ClickHouse or Redis was changed.
- Then stop. **Do not start Phase 5.** Anand decides when.
