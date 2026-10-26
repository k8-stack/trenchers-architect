# Shared context for botd horizontal-scaling audit helpers (2026-10-26)

Repo: /home/anand/TrenchersAI/st-wt-botd-audit (detached worktree at origin/main e761296ac, 2026-10-25; read-only; DO NOT edit code). DO NOT use /home/anand/TrenchersAI/solana-terminal: that checkout is at fe287fe63 (2026-09-01) and stale. File sizes at e761296ac: bot_engine.rs 69293, executor.rs 38801, wallet_ledger.rs 4111, control.rs 2635 lines, so the line counts in the Map below are stale; re-locate symbols with grep -n.
Output folder: /home/anand/TrenchersAI/architect/botd-scaling/ (write your report here, incrementally).

## Rules
- AUDIT ONLY. No code changes. No git writes. Never weaken boot guards.
- Every claim needs path:line evidence. If you cannot verify, write UNKNOWN. Never invent.
- Separate CONFIRMED (seen in code) from HYPOTHETICAL (reasoned).
- Bound every Bash command (head/tail/grep -n -m). Use grep -n to find symbols, then sed -n a,b p to read ranges. Never cat whole files.
- Budget: stop after ~60 tool calls or ~150k context. Write the report incrementally so partial work survives.
- Final chat reply under 300 words: file written, top 5 findings with path:line.

## Map (verified)
- crates/st-botd/src/{main.rs 517, lib.rs 628, control.rs 1521 (Redis stream consumer botcmd:{region}), status.rs 617 (botd:status heartbeat + fleet stats), events.rs 1255 (bots:events pubsub bridge), ledger_drift.rs 238, tx_cost_resolver.rs 259, http.rs 229}
- crates/st-sniper/src/{bot_engine.rs 28949 (BotEngine, BotEngineHandle, spawn_bot/stop_bot, lifecycle_locks DashMap, run_bot_task, reconcile loop, dormancy sweep), bot_decision.rs 5305 (gates), wallet_ledger.rs 3017 (per-user in-RAM WalletLedger, reservations, grounding), wallet_ledger_bootguard.rs 227 (replica_count guards), bot_lifecycle.rs 1617 (DB state transitions), funding_watcher.rs 1010, wallet_balance_consumer.rs 354, coordinator.rs 663, engine.rs 884, spend_limit.rs 146, rebuy_guard.rs 117}
- crates/st-engine/src/{executor.rs 16918 (buy/sell execution, signing, submission, confirmation, trades/fees writes), trade_service.rs 2218, submission_manager.rs 285, lander/rail.rs 1369, jito.rs, client_signed.rs, fee_topup.rs 698, cosign.rs}
- crates/st-signing (Privy + custodial bot keystore)
- crates/st-db (sqlx repositories), migrations/ at workspace root
- docs/architecture/st-botd.md (1809 lines; §4 single-replica constraint L279-300, §8.1 control plane L439-520, §8.2 status L521-645, §8.3 events L646-716, §8.4 reconcile L717-743, §8.7 per-bot lifecycle lock L764-812, wallet-truth spend gate L1666-1782). Read the sections relevant to you, then VERIFY against code; docs may be stale.
- k8s manifests: k8s/ (prod + staging deployments for st-botd; check replicas, strategy, terminationGracePeriodSeconds, PDB).
