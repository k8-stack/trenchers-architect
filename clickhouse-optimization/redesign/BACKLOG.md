# Redesign backlog: approved work not yet started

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

## Index of other deferred items

- **Q-W** (on-screen wording for a tracked fee total): deferred, not ClickHouse scope (`DECISIONS.md`).
- Remaining questions 5 to 28 in `../workload-map.md` §6.
