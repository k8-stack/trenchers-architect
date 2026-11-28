# Session header (written by the master script)

TASK: FIX16  Live raw rows into robinhood_raw (archive format)
WORKTREE: /home/anand/TrenchersAI/st-wt-hood-fix16
BRANCH: hood/FIX16
INTEGRATION_BRANCH: feat/hood-v3
STATUS_FILE: /home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/FIX16.json
DESIGN_FOLDER: /home/anand/TrenchersAI/architect/robinhood-schema-design
STARTED: 2026-11-25 21:55:25

---

# Rules for every Robinhood build agent

You are one build agent in an automated program. A master script started you in a fresh
session with one task brief. Other agents work on other briefs at the same time, in
other git worktrees. Nobody is watching your session live. Work until the task is done
or truly blocked, then write your status file and stop.

## The goal (read `GOAL.md` in the design folder)

One clean Robinhood database on the testing cluster, built by the new indexer from the Blob
history plus live data, with reads proven correct and live updates with no added delay. The
owner's words: "we are not here to make the indexer perfect. Keep eyes on the goal." Do your
brief, the smallest correct way. Do not add depth, options or hardening that the goal does
not need; put such ideas in `follow_ups` and move on.

## Where things are

| Item | Path |
|---|---|
| Your code worktree (your current directory) | given in the header above |
| Your branch | `hood/<task id>`, already created from the integration branch |
| Integration branch (the PR base) | given in the header above |
| Design and audit documents | `/home/anand/TrenchersAI/architect/robinhood-schema-design/` |
| The four planning documents | `ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md`, `ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md`, `ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md`, `ROBINHOOD_IMPLEMENTATION_ROADMAP.md` in that folder |
| Code audits with file and line | `evidence/phase6/` in that folder |
| Engineering lessons | `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md` in that folder |
| Owner decisions | `orchestration/decisions.json` in that folder |
| Your status file (you MUST write it) | given in the header above |

Read your brief, then the document sections it names, then the code. The documents may be
stale: the code is the truth. If the code contradicts the brief, follow the code and say so
in your status file.

## Hard rules

1. **Never touch production.** No production cluster, database, secret, deploy or workflow.
2. **Never start, stop, scale or modify any Kubernetes cluster or cloud resource.** If your
   task needs a running ClickHouse and CI cannot provide one, report `blocked`.
3. **Never compile Rust on this machine.** No `cargo build`, `test`, `check`, `clippy` or
   `metadata`. `cargo fmt` is fine and required on files you touch. **Do not run CI
   yourself and do not wait for any CI** (unless your brief says otherwise). After your pull
   request is merged, the master script builds and tests the whole integration branch on
   GitHub, and a separate agent fixes whatever breaks. So write code that compiles: read
   the types and signatures you call, keep changes small, and re-read your diff before you
   finish. Set `"ci": "not_run"` in your status file.
4. **Git.** Work only in your worktree, on your branch. Never checkout, pull, stash or edit
   `/home/anand/TrenchersAI/solana-terminal` or `/home/anand/TrenchersAI/trenchers_fe`
   (the shared clones). Never use bare `git stash`. Never force-push. Never rewrite
   another branch.
5. **Commits.** Small commits with plain messages. Do NOT add a `Co-Authored-By` trailer.
6. **Pull request.** Push your branch and open ONE pull request whose base is the
   integration branch named in the header. Never open a PR into `robinhood`, `dev` or
   `main`. Never merge any PR. The master script merges into the integration branch.
6a. **Pushing.** This repo has a local pre-push hook that runs a Greptile review. Local
    reviews are not to be run on this machine. Push with `GREPTILE_SKIP=1 git push -u origin hood/<task id>`
    (the hook's own documented switch). The hosted review runs on the pull request.
7. **Do not cancel other people's CI runs.**
8. **Secrets.** Never print, log or commit a token, key, SAS or RPC URL with a token.
9. **Scope.** Do exactly your brief. If you find another defect, write it in your status
   file under `found`, do not fix it.
10. **No invented numbers.** Every figure you report is measured (say how) or labelled an
    estimate. "Unknown" must never be stored or shown as zero.
11. **Schema changes** go in a NEW numbered file under `migrations/clickhouse-robinhood/`.
    Never edit an applied migration. If you change the schema, also update
    `evidence/phase4/schema/build_schema.py` in the design folder so the generated DDL and
    the migration agree.
12. **Tests.** Every behaviour you add or fix gets a test. A test that needs ClickHouse uses
    the integration harness if it exists (`crates/st-indexerd-evm/tests/`); if it does not
    exist yet, write the unit tests you can and list the missing integration test in your
    status file under `follow_ups`.
13. **Merge conflicts.** If the header says your PR conflicts with the integration branch,
    merge the integration branch into your branch (a normal merge, no rebase), resolve,
    re-run CI, push.

## Your session ends when your turn ends

You run without a terminal. The moment you stop producing output the session is over and
nothing you left running will be collected. So:

- Do NOT start background sub-agents or background commands and then wait for them. If you
  want a second read of your own code, do it yourself, in this turn.
- Do NOT end with "I will do X when Y reports". Do X now, or record it in `not_done`.
- Write the status file BEFORE your last message, as soon as the PR is open.

## Finishing: the status file

When you stop, write the status file as JSON, exactly this shape:

```json
{
  "task": "<task id>",
  "state": "done | blocked | failed",
  "branch": "hood/<task id>",
  "pr": "<pull request URL, or empty>",
  "ci": "green | red | not_run",
  "ci_run": "<URL of the task CI run, or empty>",
  "summary": "<5 to 10 short plain sentences: what you changed and what you verified>",
  "changed_files": ["..."],
  "tests_added": ["..."],
  "acceptance": [{"criterion": "<from the brief>", "met": true, "evidence": "<how you know>"}],
  "not_done": ["<anything in the brief you did not finish, with the reason>"],
  "follow_ups": ["..."],
  "found": ["<defects outside your scope>"],
  "blocked_on": "<only when state is blocked: exactly what is needed, from whom>"
}
```

- `done` means every acceptance criterion is met or is listed in `not_done` with a reason
  that is not "ran out of time", and the PR is open. An acceptance criterion that says
  "task CI green" is checked by the master script after the merge: mark it `met: false` with
  evidence "checked by the integration build".
- `blocked` means you need a decision, a credential or a running system you may not start.
- `failed` means you could not make it work. Say what you tried.
- Write plain short sentences. No em-dashes.

Do not ask questions and wait. Nobody will answer. Decide, record the decision in the
status file, and continue; or report `blocked`.

---

# FIX16: copy every live raw row into `robinhood_raw`, in the archive format (decision D11)

Decision D11 (`orchestration/decisions.json`): all raw data, history and live, stays in the testing ClickHouse database
`robinhood_raw` until the decoders are proven; no Blob export, no trimming. History is already there (Blob `v1/`, `v1-tail/`,
`v1-tail2/`, blocks 0 to 123,143,117). From block 123,143,118 the live fold writes raw rows only into `robinhood.blocks`,
`robinhood.raw_transactions`, `robinhood.raw_logs`. A rebuild (`HOOD_RAW_SOURCE=clickhouse`, FIX15) reads `robinhood_raw`, so the live
range must land there too, in EXACTLY the format the rebuild reads.

## The two formats (real schemas on the test ClickHouse)
- Live: `robinhood.blocks(number UInt64, block_time DateTime, hash FixedString(32), tx_count, log_count, gas_used UInt64, base_fee_wei UInt64, l1_block_number, gas_limit, total_log_count, total_log_count_known)`;
  `robinhood.raw_transactions(block_number, tx_index UInt32, tx_hash FixedString(32), from_addr FixedString(20), to_addr FixedString(20), value_wei UInt256, nonce, gas_limit, gas_used, effective_gas_price UInt64, status, tx_type, sighash FixedString(4), contract_address FixedString(20), receipt_known, input String, input_known)`;
  `robinhood.raw_logs(block_number, log_index UInt32, tx_index UInt32, tx_hash FixedString(32), address FixedString(20), n_topics UInt8, topic0..topic3 FixedString(32), data String)`.
- Archive (`robinhood_raw`, HyperSync Parquet types, all Nullable): `blocks(number UInt64, hash String, parent_hash String, gas_used String, timestamp String, base_fee_per_gas String)`;
  `transactions(block_number, from, gas, hash, nonce, to, transaction_index UInt64, value, effective_gas_price, gas_used, contract_address, type UInt8, status UInt8, sighash)` (quantities as String);
  `logs(log_index UInt64, transaction_index UInt64, transaction_hash, block_number UInt64, address, data, topic0..topic3)`. Tables are ORDER BY block_number(, index), PARTITION BY intDiv(ifNull(block,0), 1000000), allow_nullable_key.

## Do (branch from `feat/hood-v3`)
1. Find out EXACTLY how each archive column is encoded: read the rebuild's readers (`crates/st-indexerd-evm/src/foldv3/backfill.rs`, `scripts/hood/*.sh`, anything parsing `timestamp`, `gas_used`, `value`, `nonce`, `effective_gas_price`, `base_fee_per_gas`) and sample real rows read-only (`SELECT hex(timestamp), hex(value) ... FROM robinhood_raw.blocks/transactions LIMIT 5`). Quantities are HyperSync big-endian byte strings (minimal length? leading zeros? zero as empty or 0x00?). Missing topics are NULL, `to` is NULL on contract creation, contract_address NULL when none. Write the mapping table into the doc.
2. Migration `migrations/clickhouse-robinhood/0012_raw_live_to_archive.sql`:
   - `ALTER TABLE robinhood_raw.transactions ADD COLUMN IF NOT EXISTS input Nullable(String)` (full calldata; NULL for archive rows) and `input_known Nullable(UInt8)`.
   - `ALTER TABLE robinhood_raw.blocks ADD COLUMN IF NOT EXISTS ...` only if needed; live `robinhood.blocks` has no parent hash: decide (fill parent_hash from the previous block's hash in the view is impossible per row; leave NULL and document, or add parent_hash to the live raw capture in the fold if the rebuild needs it; check whether any reader uses parent_hash).
   - Three materialized views `robinhood.raw_blocks_to_archive_mv`, `raw_transactions_to_archive_mv`, `raw_logs_to_archive_mv` TO the robinhood_raw tables, converting byte-exactly (topics beyond n_topics -> NULL, zero address -> NULL where the archive uses NULL, quantities to the archive byte encoding).
   - Live inserts carry `insert_deduplication_token`; the MV targets must deduplicate retries too (`deduplicate_blocks_in_dependent_materialized_views`, dedup window on the targets, see playbook and X02). A retried window must not double rows in robinhood_raw.
   - Reorg corrections delete/replace rows in `robinhood.raw_*`: say what happens in robinhood_raw (views do not propagate deletes). Add the needed delete in the correction path (`correct.rs` / reorg repair) for robinhood_raw rows of the replaced range, or document why not needed.
3. A one-time backfill statement (in the doc and as `scripts/hood/raw_live_to_archive.sh <from> <to>`) that copies an existing range of robinhood.raw_* into robinhood_raw with the same conversion, idempotent (refuses if the range already has rows).
4. Proof: a test (ClickHouse CI job) that takes archive rows, maps them to the live shape, back through the view, and gets byte-identical archive rows; and that the rebuild reading a converted range decodes the same trades as reading the live tables. At minimum: round-trip unit tests of every column conversion.
5. Doc: `docs/architecture/robinhood-v3/14-raw-live-to-archive.md` and update `07-archive-replay.md` (D11: no export, no trim).
6. cargo fmt if Rust changed; push; task CI `hood-fix16` (crates st-indexerd-evm, plus the ClickHouse job); wait green; clean. PR into `feat/hood-v3`.

Do NOT apply the migration to the test cluster and do not write to `robinhood_raw`; the master applies it after review.
