# 03d. st-api side of the botd seams, and every outside writer of bot money state

Commit: e761296ac (origin/main, 2026-10-25), worktree /home/anand/TrenchersAI/st-wt-botd-audit.
All path:line below are against that commit. This file SUPERSEDES the earlier draft written against the
stale checkout fe287fe63 (2026-09-01). Audit only, no code changed.
Tags: CONFIRMED = read in code at this commit. HYPOTHETICAL = inferred race, not reproduced. UNKNOWN = not checked.

## A. st-api command producer (botcmd:{region} XADD)

- Commands: `BotControl` enum crates/st-api/src/botd_control.rs:65. Methods: spawn_bot :150, stop_bot :173,
  restart_bot :205, close_position :240, drain_bot :301 (archive force-close), open_position :355,
  set_position_hold :427, set_mint_rejected :465, adjust_allocation :492. Publisher `BotdControlPublisher` :775.
  Stream MAXLEN 10_000 (:52).
- Wire: `ControlCommand` crates/st-common/src/bot_channels.rs:289; actions `ControlAction` :408 incl. ArchiveFence :415,
  ArchiveQuiesce :418, SetMintRejected :464 (exempt from seq fence; 5 s refresher heals).
- DB-first ordering, CONFIRMED: lifecycle routes write the FSM first, then XADD. `transition()` in
  crates/st-sniper/src/bot_lifecycle.rs:808 does a validity check then `update_state` (crates/st-db/src/repo_bots.rs:1567),
  which is UNCONDITIONAL (no expected-state predicate). A CAS variant exists: `transition_expecting`
  bot_lifecycle.rs:849 -> `update_state_expecting` repo_bots.rs:1585 (`... AND ($3::text IS NULL OR state = $3)`).
  The CAS is only used when the caller sends header `x-mcp-expected-state` (crates/st-api/src/mcp/gate.rs:60,
  parsed in routes/bots.rs:3777). Web UI calls without the header take the unconditional path.
- Two publish modes, CONFIRMED:
  - Fire-and-forget `publish_command` botd_control.rs:1071-1105 (tokio::spawn :1086, WARN only :1096-1101).
    The HTTP caller already got 200. Recovery text `publish_failure_recovery` :1226-1240: ClosePosition/OpenPosition
    "lost - user must reissue"; spawn/stop/etc rely on DB reconcile.
  - Confirmed `publish_command_confirmed` :1113-1144 (awaited, backoff 100/200/400 ms, 500 ms attempt, 2 s deadline,
    :1170-1185). Used for SetMintRejected; the route answers 503 on failure.
- seq = wall-clock micros per st-api pod: `now_seq()` routes/bots.rs:587-588; archive coordinator also uses
  `Utc::now().timestamp_micros()` bot_archive.rs:514. st-api HPA min 1 max 4 (k8s/frankfurt/apps/st-api.yaml:12).
  HYPOTHETICAL: two pods with clock skew can issue spawn/stop for one bot whose seq order inverts real order; the
  engine seq fence then drops the later command. DB reconcile heals spawn/stop, not manual open/close.
- Idempotency, CONFIRMED (REVISED vs stale draft): the engine claims a manual click by `client_attempt_id`
  (bot_channels.rs field docs near :402), so a duplicated XADD of one click runs once. MCP writes also have
  a Redis idempotency journal `mcp:idem:{user}:{grant}:{key}` (crates/st-api/src/mcp/idempotency.rs:1-15).
  `allow_repeat` (:402) bypasses the 45 s double-buy guard; MCP/AI never set it.
- No operation/result store in st-api. st-mcp `get_operation` is stateless and derives verdicts from st-api reads
  (crates/st-mcp/src/tools/operations.rs:1-18); fund/withdraw "submitted" ends as `unknown`.

## B. BOTS_IN_API in-process engine

- Gate CONFIRMED: `bots_in_api_enabled()` = env_flag("BOTS_IN_API", false) crates/st-api/src/main.rs:114-115.
  When on, st-api builds the full engine via `st_botd::build_bot_engine` main.rs:1357 with `enable_reconcile: false`
  (:1382); log warns never to run st-botd alongside (:1353). Off: control via botcmd stream, status via botd:status (:1446).
- Values CONFIRMED: pinned "false" in k8s/frankfurt/apps/st-api.yaml:371-372 and k8s/staging/apps/st-api.yaml:192-193;
  both comments say the env overrides any BOTS_IN_API in trenchers-secrets. k8s/frankfurt/secrets/secrets.enc.yaml:17
  still carries an encrypted BOTS_IN_API (value UNKNOWN, overridden).
- No boot guard refuses BOTS_IN_API=1 while st-botd runs; the replica bootguard reads REPLICA_COUNT
  (crates/st-sniper/src/wallet_ledger_bootguard.rs:135, default 1; called bot_engine.rs:2713). st-api.yaml sets no
  REPLICA_COUNT, so an in-process engine on an HPA-scaled st-api would each think it is alone. HYPOTHETICAL risk;
  today blocked only by the pinned "false".

## C. Status reader (botd:status:{region})

- `BotdStatusReader` botd_control.rs:1245; reads one key `botd_status_key(region)` (:1316-1320,
  bot_channels.rs:242), cached 1 s (`STATUS_CACHE_TTL` :56). Writer: crates/st-botd/src/status.rs:223.
- Freshness: `fresh_and_present` :1528 = engine_present && age <= BOTD_STATUS_STALE_SECS (6 s, bot_channels.rs:565);
  offline claim after 45 s (:582, `claims_offline` :1656). `derive_engine_task` :1735 returns engine_offline when stale.
- Honesty CONFIRMED: stale doc never reports "running". Gap: ONE key per region. With more than one botd
  replica each heartbeat overwrites the other, so running_bot_ids flaps between replicas' sets. Needs a per-shard
  key or merge before horizontal botd scaling. New fields dormant_bot_ids :538, blocked_bots :559 have the same issue.
  Watching now reads a doc key first, legacy key fallback (:1444, :1464-1481).

## D. Writers outside botd to bots, bot_positions, bot_trades, allocations

- bots.state: lifecycle routes (A); archive coordinator (E); account deletion
  `UPDATE bots SET state='archived' WHERE user_id=$1 AND paper_mode ...` crates/st-api/src/account_deletion/commit.rs:339,
  no botcmd stop found in that file (HYPOTHETICAL: paper task keeps running until reconcile notices).
- bots.allocated_lamports: paper `apply_paper_allocation` routes/bots.rs:2452 -> `paper_allocate` repo_bots.rs:3040
  (advisory lock + FOR UPDATE), then AdjustAllocation XADD (bots.rs:~2471, fire-and-forget). Live
  `apply_live_allocation` bots.rs:2512 -> `live_allocate` repo_bots.rs:3550; own-wallet bots refused
  (`refuse_own_wallet_ledger_write` bots.rs:~2492). Migrate zeroes allocation `set_allocated_lamports(bot_id,0)`
  routes/bot_wallet/migrate.rs:309.
- bot_positions + bot_trades: write-off `write_off_position` routes/bot_wallet/writeoff.rs:851 -> `write_off`
  repo_bots.rs:4586 (SELECT ... FOR UPDATE, migration-freeze check, DELETE bot_positions, INSERT bot_trades).
  No engine stop or command. HYPOTHETICAL race: running task holds an in-memory position and sells it after the
  write-off deleted the row.
- bots.config / bots.name by st-ai (Python, direct DB): config tx with FOR UPDATE crates/st-ai/src/st_ai/db/writes.py:720,
  UPDATE :813; name :1021/:1041. Then POST /internal/ai/bots/{id}/config-applied (engine/client.py:867;
  st-api router.rs:621) -> `drive_config_reload` bots.rs:3332 -> restart_bot :3353.
- Raw SQL in st-api outside tests: tuner/testing.rs (:239, :301, :327, :562) inside `pub(crate) mod testing`
  (tuner/mod.rs:21); runtime gating UNKNOWN. st-ws-server, st-mcp: no raw bot-table writes found.

## E. Fund/withdraw/archive: who signs, how botd learns

- Custodial withdraw: `withdraw_bot` routes/bots.rs:4511 -> `withdraw_to_main` (bot_lifecycle.rs:1141; allowed from
  Funded|Active|Paused). st-api signs and sends the drain (call bots.rs:4552), THEN stop_bot "drained" (:4568,
  fire-and-forget). CONFIRMED order: money leaves before the engine is told. HYPOTHETICAL: buy in flight on an Active
  bot races the drain.
- Per-bot wallet withdraw: `withdraw_bot_wallet` routes/bot_wallet.rs:1829. Checks: MCP journal replay (:~1858),
  wallet row Delegated (:1863-1864). NO bot-state, open-position or archive-pending check (CONFIRMED by grep of
  :1829-2080). Amount = live balance via `resolve_withdraw_amount` (:650, "all" = balance minus fee), st-api signs
  via `drive_funding_hop` (:~1915). Compare the sweep path which does call `ensure_bot_not_running` (:237, :2066).
  HIGHEST RISK: user can drain a running own-wallet bot while it buys.
- Archive (live) REVISED vs stale draft: `archive_bot` bots.rs:4390 routes live bots to the durable coordinator
  `bot_archive::request` (:4435). Coordinator crates/st-api/src/bot_archive.rs: per-bot
  `pg_try_advisory_xact_lock` in `tick_one` :454-459; `advance` :500 phases fencing (ArchiveFence :547) -> selling
  (drain_bot, max 3 attempts) -> quiescing (Paused, ArchiveQuiesce :609) -> settle +300 block heights (:617-662)
  -> sweep (`execute_sweep` :756). Engine handles ArchiveFence by mailbox with ack (bot_engine.rs:7008, :10919).
  Other transitions call `ensure_not_pending` (bots.rs:3857). The old "sweep races running task" finding is FIXED
  for archive. Paper archive still uses plain transition_handler.
- Restore transition can still call `execute_sweep` directly (bots.rs:4203) after a fire-and-forget spawn/stop.
- Balance learning: no direct st-api -> botd notice for live funding (only AdjustAllocation for paper). botd learns
  via indexer wallet balance stream and periodic getBalance resync (carried from stale draft; re-verify UNKNOWN at
  this commit).
- Signer: `resolve_privy_signer` bot_engine.rs:1990, `unseal_signer_for` :7983. Call sites at spawn only were not
  re-verified at this commit (UNKNOWN).

## F. MCP / AI paths

- st-mcp (new crate) is a REST client of st-api only: base URL `ST_API_INTERNAL_URL` crates/st-mcp/src/config.rs:112,331;
  no sqlx use outside tests/errors. Its own Redis use is rate limits (crates/st-mcp/src/limits.rs:13,162).
- MCP writes go through st-api routes with idempotency (mcp/idempotency.rs) and optional expected-state CAS (gate.rs:60).
- st-ai: direct DB writes for config and name (D), lifecycle via /internal/ai/* routes; never allow_repeat.

## Table

| External actor | Action | DB write (path:line) | Redis write | Race with botd task? | Protection |
|---|---|---|---|---|---|
| Web/MCP user | start/pause/resume | update_state repo_bots.rs:1567 (or CAS :1585 with MCP header) | spawn/stop XADD, fire-and-forget | Yes: cross-pod seq inversion (HYPO) | DB reconcile; CAS only for MCP |
| Web/MCP user | manual open/close | none in st-api | OpenPosition/ClosePosition XADD | Lost XADD = lost action | client_attempt_id dedupe; user reissue |
| Web/MCP user | reject mint | (rejection store) | SetMintRejected confirmed XADD botd_control.rs:1113 | Low | awaited retry, 503, 5 s refresher |
| Web user | archive live bot | bot_archives + state via bot_archive.rs:500 | ArchiveFence/Quiesce, drain | Fenced | advisory lock, ack, +300 block settle |
| Account deletion | archive paper bots | commit.rs:339 | none found | Yes (HYPO), paper only | reconcile (UNKNOWN) |
| Web/MCP user | custodial withdraw | withdraw_to_main bot_lifecycle.rs:1141 | stop_bot after send bots.rs:4568 | Yes, Active allowed | none before sign |
| Web/MCP user | per-bot wallet withdraw | funding row, bot_wallet.rs:1829 | none | Yes, no state check | Delegated check, journal only |
| Web/MCP user | paper allocate | paper_allocate repo_bots.rs:3040 | AdjustAllocation XADD | Low | advisory lock + FOR UPDATE |
| Web user | live allocate | live_allocate repo_bots.rs:3550 | none | Low | own-wallet refused |
| Web user | write-off position | write_off repo_bots.rs:4586 | none | Yes (HYPO) | FOR UPDATE + freeze check |
| Migrate hop | zero allocation | migrate.rs:309 | none | UNKNOWN | ensure_bot_not_running |
| st-ai | config/name edit | writes.py:813, :1021 | restart via bots.rs:3353 | restart window | FOR UPDATE tx, versioned config |
| Operator | BOTS_IN_API=1 | n/a | n/a | double engine | pinned "false" st-api.yaml:371 only |
