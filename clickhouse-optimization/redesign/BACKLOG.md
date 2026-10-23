# Redesign backlog: approved work not yet started

**Note (2026-10-23):** still accurate; U1, U2 and U3 are not started. T1 (table organization) is being answered in practice by issue 9's `pulse.transfers` rebuild plan and the issue 7 day-high table.

Units Anand has approved but asked to start later. Each has what is known so far, so it can be picked up without re-investigation. Nothing here is built. Code references are at `origin/dev` as read on 2026-10-05.

---

## U1 · Bot fee-floor gate outcome metric

**Status:** APPROVED 2026-10-05, DEFERRED ("we will start working after some time later"). Not started; no branch, no PR.
**Why:** today a fee-floor block is not recorded as "unknown" or "below floor". `bot_gate_stats` stores only evaluated / passed / skipped per gate, and `bots.candidate_log` has no writer. Without the split, the effect of the fee-state redesign on bots cannot be measured (`R3-R4-fee-state-and-bots.md` §4.4 item 4, §4.5).

**What it is:** a Prometheus counter, labels `entry` (launch | migration), `mode` (live | paper), `outcome` (pass | below | unknown). Counted only for candidate frames, so it matches `bot_gate_stats`.

**Where (found 2026-10-05):**
- The gate: `crates/st-sniper/src/bot_decision.rs:1329` `push_min_global_fees_gate`, called at `:1766` (launch) and `:1971` (migration). It writes `GateResult { name: "min_global_fees_paid", pass, actual }`, with `actual = "unknown"` when the value is unknown.
- **Do not count inside the gate.** `evaluate_buy_signals_at` is pure and is also run offline by `st-replay` (`engine/not_held.rs:50`, `tests/cost_probe.rs`). Counting there would pollute replay runs and change the measured cost.
- **Count in the engine** next to the existing tally: `crates/st-sniper/src/bot_engine.rs:9063`, `tally_gates(&ctx.gate_tally, ctx.bot_id, now_ts, &eval.gates)` inside `if candidate`. `ctx.config.entry_mode` and `ctx.config.paper_mode` give the labels.
- A small pure helper next to the gate (in `bot_decision.rs`) that maps the gate result to `Option<&'static str>` keeps the "unknown" string in one place and is unit-testable.
- Metric pattern to copy: `BOT_BUY_GATE_WOULD_REJECT_TOTAL` and `record_bot_buy_gate_would_reject` in `crates/st-common/src/metrics.rs:448`, `:1421`; add the static to the keep-alive list near `:15446`.
- Volume: about 40 M paper and 0.3 M live candidate evaluations a day; pre-resolve the label children (no per-call hash lookup).
- Docs that must change in the same PR (repo rule): `docs/architecture/st-sniper.md` (gate section near `:2636-2659`) and the metrics table in `docs/architecture/st-common.md`.

**Done when:** live and paper outcomes visible in Prometheus for a day; the unknown-vs-below split is written into `R3-R4-fee-state-and-bots.md` §2.2.

---

## U2 · Build check: no ClickHouse or indexer HTTP on the bot path

**Status:** APPROVED 2026-10-05, DEFERRED. Not started.
**Why:** the bot buy path cannot reach ClickHouse today, but only by accident (`R3-R4-fee-state-and-bots.md` §4.4 item 1). A check makes it a guarantee.

**What it is:** a CI step that fails when the normal dependency tree of `st-botd` contains the `clickhouse` crate or `st-indexer`.

**Facts found 2026-10-05:**
- `st-botd` depends on `st-common`, `st-obs`, `st-config`, `st-db`, `st-solana`, `st-signing`, `st-engine`, `st-sniper`; `st-sniper` adds `st-bus`, `st-analysis`. None declares `clickhouse` directly.
- `st-common` and `st-engine` depend on `reqwest`, so "no HTTP client" cannot be the rule; the rule is "no `clickhouse` crate and no `st-indexer` crate", plus no indexer base URL read in `st-botd` / `st-sniper` (`redis_keys.rs:246-247` already documents that).
- **Still to verify before writing the check:** that no crate in that tree pulls `clickhouse` transitively (e.g. `st-obs`, `st-analysis`, `st-bus`). Run the check once in task CI (`scripts/ci/task-ci.sh`) to see it pass on today's tree before adding it to `ci.yml`.
- Candidate form: `cargo tree -p st-botd -e normal --prefix none` grepped for `^clickhouse ` and `^st-indexer `, in `.github/workflows/ci.yml`. Never run cargo locally.

**Done when:** the check runs on every PR and passes on `dev`.

---

## U3 · One-time lifetime dev-ratio baseline (pump.fun, DBC, LaunchLab)

**Status:** DEFERRED by Anand 2026-10-06 ("we will do later"). Not started. Builds on Decision 13 (in force), which keeps the window count and per-creator running state.
**Why:** the dev ratio today is "since 2026-06-12" only. The per-dev lifetime fill cannot work on Helius (classic `getProgramAccounts` on pump.fun is refused: > 10 M accounts; `getProgramAccountsV2` per dev would page the whole program for every dev, ~1,000 credits each).

**What it is:** scan each launchpad program once with `getProgramAccountsV2` (creator + "complete" bytes only) → starting (launched, migrated) per creator → stored in the existing `pulse.creator_launch_history` → from then on the live +1s of Decision 13 point 3.

**Known so far (2026-10-06):**
- Helius: V2 = 1 credit per page, up to 10,000 accounts per page, cursor `paginationKey`, pages can be short when filtered, `changedSinceSlot` supported. Classic = 10 credits.
- pump.fun program > 10 M accounts (prod error). Our window: 3.72 M pump.fun creates, 772,459 creators, ~49,700 pump.fun creates/day.
- ESTIMATE: 1,000 to 3,000 credits once (DBC and LaunchLab a few hundred more), 2 to 4 GB download, 1 to 3 h, 2 to 4 M creator rows (~0.1 to 0.2 GB). Ongoing RPC 0. Optional periodic full re-scan at the same cost reconciles drift.
- Exactness: record the scan's start slot; creates and graduations during the scan are checked against the scanned curve set before being counted.
- Gap: legacy pump.fun curves with no creator field cannot be attributed (share UNKNOWN; the scan counts them). Such devs stay labelled as a minimum; "lifetime" only when proven.
- Code to replace: `crates/st-indexer/src/dev_lifetime.rs` (per-dev fill). Evidence: `../evidence/2026-10-06-decisions/q13-dev-ratio/README.txt` §7.

**Done when:** every on-screen dev's ratio carries lifetime or an explicit minimum, and a re-scan agrees with the running counts.

## T1 · Table organization for exact daily verification (issue 1 dependency)

**Status:** RECORDED 2026-10-06 (Anand: "our table should be really really great but currently we don't have and data is not organized; store that we have to fix it; we will go to the next step after this step"). To be done in the schema redesign (step 5 of `../01-redesign-plan.md`), after the current step.
**Requirements it must meet** (from `../solving/01-counters-exact-and-cheap.md` §5.4): one day of trades readable once cheaply with FINAL semantics; one token's rows for one day readable without scanning the day; one token's lifetime sums in one small read; a defined "day sealed" point for late rows.
**Tables:** `pulse.trades` (sorted by slot today; one token-day read = 13 to 21 M rows), `pulse.mint_daily` (month partitions, 8,192-row granules; one lifetime read = ~180,000 rows over 43 to 50 parts; 73 % of bytes are first/last-trade states).

---

## Index of other deferred items

- **Q-W** (on-screen wording for a tracked fee total): deferred, not ClickHouse scope (`DECISIONS.md`).
- Remaining questions 5 to 28 in `../workload-map.md` §6.
