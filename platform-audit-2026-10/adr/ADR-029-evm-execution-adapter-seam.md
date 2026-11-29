# ADR-029: EVM execution adapter seam: tri-state status, invariants I1-I12 restated per chain

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; extends ADR-006 to execution  
**Relates to:** ADR-021, ADR-026, ADR-020; doc 09 invariants; doc 11 B2 and PA-11-07; FM-BX-02, FM-BX-20  
**Rev-2 position:** Extends ADR-006 (adapter per VM family) to the execution side, which rev 2 treated as an ingestion mirror. Doc 11 found execution and signing differ entirely and must not be assumed to follow the ingestion boundary.

## Context
- No EVM signer, tx builder, nonce manager or router integration exists in main; Privy EVM support is unverified (PA-11-07).
- The Solana buy path can double-buy after blockhash expiry because a failed status read is mapped to `NotFound` (PA-09-03); EVM has a different ambiguity (pending, replaced, nonce reuse).
- Persist after land is non-transactional (PA-09-04); no durable intent (PA-09-05); the same Postgres pool serves all bots (FM-BX-13).
- Bot idempotency `UNIQUE (bot_id, mint, side, slot)` is keyed on `slot` and has no `chain` (PA-11-04).
- Gas is ETH; funding-gated dormancy and the exit floor are SOL-denominated today.
- Part C Q2 (read vs write on day one) is unanswered; the plan takes read-only as the default.

## Decision
1. Execution is a separate adapter family from ingestion: `build`, `simulate`, `sign` (wallet policy), `submit`, `status`, `fee_model`, `nonce_or_blockhash_policy`, `replacement_semantics`.
2. `status(tx)` returns exactly one of `Landed`, `Failed`, `NotLanded(proven)`, `Unknown`. A transport or parse error is **never** `NotLanded`. A re-sign or re-submit is allowed only on `NotLanded(proven)` (blockhash expired and not found by an independent oracle / nonce consumed by another tx).
3. I1-I12 are restated per chain as acceptance tests; the Solana fixes in R-06/R-07 (durable intent before submit, transactional persist, status-read semantics, sell-side breaker) are hard prerequisites.
4. Postgres: `chain` column nullable with backfill `solana` on bot tables; unique index becomes `(bot_id, chain, mint, side, height)`, built concurrently; violations counted before enforcement.
5. Wallets: `UserWallet = (user_id, vm_family, address)`; positions carry `chain`; ETH gas floor replaces the SOL exit floor in the funding gate.
6. EVM execution is behind a registry flag and a per-user flag; paper mode (I9) first; no live EVM bot until paper-mode parity and the finality tiers (ADR-026) are in place.
7. Provider for execution (RPC/bundler) has its own budget and breaker (ADR-036); the status oracle must not share credits with ingestion backfills.

## Alternatives considered
- Reuse the Solana executor with a chain switch: the two chains differ in nonce, gas, replacement and approvals; ambiguity classes do not map.
- ERC-4337 account abstraction first: unverified at this chain and adds a bundler dependency.
- User-signed in browser only: possible product answer (Q2) but loses bots; not excluded.

## Consequences
- Positive: execution risk on EVM is bounded by the same invariants as Solana.
- Negative: XL work with unverified inputs (Privy EVM support, router addresses, approvals/Permit2).
- Negative: more bots on the same pool (ADR-034 budgets must include them).

## Invariants at risk
- I1 (no double execution), I2 (no lost fill), I3 (ledger = chain), I7 (funds reserved), I8 (exit possible), I9 (paper never touches chain), I12 (persist atomic) restated per chain; FM-BX-20 (cross-chain state mismatch).

## Rollback
- EVM execution is behind a registry flag and per-user flag; disabling leaves read-only data intact.
- No live EVM bot is enabled before paper-mode parity (I9).

## How to validate safely in production
- Paper EVM bots first; then live at minimum size by user flag.
- Fault injection: provider 429/500/timeout on status never yields a second submit; nonce gap and replacement scenarios replayed on a testnet (chain 46630).

## Evidence
- PA-11-04, PA-11-07, PA-09-03, PA-09-04, PA-09-05, PA-09-15, FM-BX-02, FM-BX-08, FM-BX-20; doc 09 I1-I12; doc 11 B2.

## Acceptance criteria
- Fault injection (status 429/500/parse error) never produces a second submit on either chain.
- A kill between submit and persist is reconciled on boot.
- Unique-index migration completes with zero violations counted before enforcement.
- Paper EVM bots produce the same decisions as the reference for 14 days before any live bot.

## Revisit when
- Q2 answer: read-only (this ADR stays dormant) or trading (it becomes Phase 3 critical path).
- Privy (or another signer) lacks EVM support or latency is unacceptable.
- A third chain family (non-EVM, non-SVM) is planned (Q12).
