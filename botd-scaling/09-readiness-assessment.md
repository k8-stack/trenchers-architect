# 09 - Readiness verdict (Deliverable G)

Commit **e761296ac** (origin/main, 2026-10-25, prod). Audit only.

## Verdict: **NOT SAFE** to run st-botd with more than one replica.

Running two replicas today, with no code change, is CONFIRMED by code shape to make every Active bot in the region
run twice within 10 s (bot_engine.rs:3231, :6239-6709), spend from per-process RAM ledgers (B:4322, B:4873-4884,
B:4338), deliver control commands to a random replica under one shared consumer name (control.rs:903), accept
archive fences from a non-owner (B:5799, archive.rs:62-64), and pass both boot guards because REPLICA_COUNT defaults
to 1 (wallet_ledger_bootguard.rs:135-158). The only protection against this today is `replicas: 1` + `Recreate`
in k8s/frankfurt/apps/st-botd.yaml:15-17.

## Secondary verdict: the single replica is not financially safe in six edge cases either
S1 weak-NotFound buy re-sign (duplicate buy), S2 rail-timeout refund (duplicate buy or sell), S3 non-atomic fill
persistence, S4/S5 landed-but-unrecorded buys with no durable intent and no adoption, S6 drain abort after landing.
All are CONFIRMED paths; their production frequency is UNKNOWN until Phase 0 numbers exist. They must be fixed
before scaling because each additional replica multiplies the exposure.

## Exact conditions for SAFE
1. Phase 1 complete: I-UNKNOWN, I-ATOMIC, I-INTENT, I-DRAIN hold with tests T1-T6 green and 7 days of prod with zero timeout-class refunds and zero orphan-report delta.
2. Phase 2 complete: a second engine is refused by live heartbeats (T7); status is per instance (T8); consumer name is the pod name.
3. Phase 3 complete: fenced lease in Postgres, epoch on every durable financial write and on archive acks, owner-routed commands, persisted seq fence; 7 days enforce mode at 1 replica with zero violations; T9-T14 green in CI.
4. Phase 4 complete: user_id placement; grounding guard expresses "owner of the user"; REPLICA_COUNT guard retired only at this point; 7-day staging soak at 2 replicas with chaos (T15-T18) clean.
5. Prod scale-out only by manual replica count, RollingUpdate maxSurge 1 / maxUnavailable 0, grace >= 120 s, PDB minAvailable 1, no HPA.

## INSUFFICIENT EVIDENCE items (do not change the verdict, change priorities)
- Prod values of CONTENTION_BACKEND, WALLET_LEDGER_BACKEND, WALLET_LEDGER_GROUNDING_MODE, EXPIRY_RETRY (SOPS).
- Production frequency of S1 and S2 (Loki).
- Whether tx_cost_resolver and the facts consumer behave at N (not read).
- Bots-per-user distribution (decides whether user_id placement balances CPU).

## What NOT to do
- Do not set REPLICA_COUNT>1 or remove the guards to "see what happens"; the grounding guard refusal (B:1078-1080) is correct.
- Do not enable WALLET_LEDGER_BACKEND=redis as a substitute for ownership; it does not cover per-bot-wallet or paper ledgers, routing, or archive acks.
- Do not add a Redis lock around spawn_bot; it would hide M1 while leaving every durable write unfenced.
- Do not retry any swap whose error lacks finalized-height proof of absence.
