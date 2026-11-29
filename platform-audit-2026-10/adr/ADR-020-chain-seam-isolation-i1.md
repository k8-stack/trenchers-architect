# ADR-020: Chain seam: process per chain, isolation level I1 default, family database, chain-first keys, deferral rule

**Status:** Proposed (audit 2026-10; accepted when the owner signs)  
**Date:** 2026-10-30  
**Stream:** platform audit 2026-10, document 17 (`../17-target-architecture-roadmap.md`)  
**Supersedes:** nothing; refines ADR-006 and ADR-015  
**Relates to:** ADR-021, ADR-022, ADR-026, ADR-027, ADR-029, ADR-030; doc 11 (identity, adapter), doc 12 section 5, doc 15 section 4, doc 16 section 10  
**Rev-2 position:** Confirms ADR-006 (registry, one binary per VM family, one process per chain, `(chain, address)` identity) and ADR-015 (single trunk). Adds the isolation dial (I0/I1/I2) with a default and a deferral rule for relayouts of Solana tables, which rev 2 did not have.

## Context
- Doc 12 section 5: 32 of 102 failure rows widen under a shared design; process-per-chain, chain-first identity and per-chain provider budgets remove 12, leaving 20 in shared stores (PA-15-02).
- Robinhood Chain is about 7% of Solana's trade rows (September, stale): 31 frame-equivalents/s of 437/s; volume does not justify per-chain stores, failure domain does.
- One Solana-like chain is 16.1 GB RSS in a 20 GiB pod and 2.77 GB of Redis mirror; a second cannot share the process (36.2 GB vs 21.5 GB limit) or the Redis instance (PA-16-03/-04). A Robinhood-like chain is about 2 GB RSS and 0.35 GB of mirror.
- Main has no chain type: `TokenMint(Pubkey)`, no `chain` column in Postgres, most `pulse.*` sort keys have no chain axis; `0x...` strings cannot collide with base58, so Solana-vs-EVM does not collide by accident, but two EVM chains do (candles, holder rows, rooms) (PA-11-02/-03/-04/-14).
- `wallet_tracker` (207 GiB, +150 GB/day) must leave the trading ClickHouse volume anyway (PA-07-02), so a family database can sit on that second server at no extra server cost.
- ft-1's sibling stack for Robinhood cost one D4ps_v6 node at 1.19 cores and 5.9 GiB including its own ClickHouse; it is 317 commits ahead and 11,004 behind main (PA-11-08).

## Decision
1. Default isolation is **I1**: one `st-indexerd` process per chain (own heap, recv task, lanes, DDL writer, leader lease and standby); shared Postgres with a `chain` column; shared Redis bus with a `{chain}:` channel and key prefix; ClickHouse family database per VM family on the second server; per-chain provider budget and breaker; chain-first keys in every **new** table.
2. Identity is `(chain, family-canonical address)`; event identity `event_id = blake3_128(chain || tx_ref || position || ordinal || kind)` with position = log index **within the transaction receipt** on EVM; ordering key `ChainCursor` per chain; no cross-chain order.
3. **Deferral rule:** do not relayout existing Solana `pulse.*` rollups for chain-first keys until a second EVM chain appears. Chain #2 (Robinhood, EVM) gets its own tables (`pulse_evm`), prefixed Redis channels and a `chain` column in Postgres bot tables. The Solana relayout uses the previous-table + refill pattern (P5) and is trigger-gated by 'second EVM chain'.
4. **I2** (per-chain Redis, ClickHouse server, ws pods; about +$390 per chain over I1) is trigger-gated by T-chain; not a default.
5. Chain registry entries carry `vm_family`, `chain_ref` (EVM chain id or Solana genesis hash) verified against the provider at boot; an unknown chain fails closed.
6. A Postgres `chain` column is added as nullable with backfill `solana`; the unique index on `(bot_id, mint, side, slot)` gains `chain` via a concurrent build, violations counted before enforcing.
7. Reconcile `origin/robinhood` onto main before any new EVM code (single trunk); migration numbering must not collide (CI check).

## Alternatives considered
- I0 (one process, shared stores, `chain` as a column): about $0 marginal but all 32 widened rows remain; a Solana OOM takes Robinhood down.
- I2 by default: removes 13 more rows at about +$390/chain; not justified at 7% volume and 31 frame-equivalents/s; the Redis mirror, not the bus, fills Redis and the EVM lane has no mirror yet.
- Relayout Solana tables now: forces a previous table + refill (the `*_relayout_next` tables wrote 102.5 M + 35.9 M + 10.2 M + 3.9 M rows in 72 h) before it is needed.
- A shared ft-1 sibling stack kept as a long-lived branch: ADR-015 named this failure.

## Consequences
- Positive: 12 of 32 widened rows removed; a chain failure cannot OOM, stall or DDL-block Solana.
- Positive: Robinhood incremental infra is $135-149/month at I1 (node plus a share of the second ClickHouse server), against about $20 shared and $284 isolated with its own Redis.
- Negative: 20 rows stay widened (FM-IN-10, FM-IX-15, FM-BX-08/-13/-15, FM-PS-01..06, FM-RM-01/-02/-03/-08/-09, FM-SO-01/-03/-09, FM-WS-05); they are Phase 0/1 items fixed once for all chains.
- Negative: Solana tables stay chain-less; a Solana-aware query that forgets the family prefix is guarded only by the identifier type.
- Negative: on-call surface per chain grows; alerts must carry `chain` (ADR-030).

## Invariants at risk
- D7 (chain-correct identity), D1 and W1 for `pulse_evm`, FM-IN-13 (reorg) for the EVM lane; I1/I2 for any EVM bot (unique index gains `chain`).
- W5 (one leader per epoch) per chain: each chain gets its own lease and epoch row.

## Rollback
- A chain is a registry entry with `enabled`; disabling it stops the process and leaves Solana untouched.
- Nullable `chain` columns are additive; the new unique index is built concurrently and can be dropped.
- Prefixed channels are new names; the old names are not touched.

## How to validate safely in production
- Registry `enabled=false` dark run into a scratch database; compare with ft-1 for 7 days (P6).
- Reorg injection from recorded heights; chain-head-relative freshness alert tested by a synthetic page.
- Lab-cluster fault drill per chain (OOM, provider stall) with Solana lag as the control.

## Evidence
- PA-15-02, PA-15-06; PA-11-02, PA-11-03, PA-11-04, PA-11-08, PA-11-09, PA-11-14; PA-12 section 5 (32 widened rows); PA-16-03, PA-16-04, PA-16-07; PA-07-02; FM-IX-01/-06/-08/-12/-13.
- Doc 11 B1, B2, B3, B6; doc 15 sections 4 and 9.3; doc 16 section 10.3.

## Acceptance criteria
- A synthetic Robinhood failure in the lab cluster (OOM, provider stall, reorg) leaves Solana ingest lag unchanged and no Solana alert fires.
- Every new metric, alert, key, channel and table for an added chain carries `chain` as the first dimension; a CI check rejects bare keys in new code.
- Postgres migration adds `chain` nullable; zero unique-index violations counted before enforcement; migration-collision CI green.
- `pulse_evm` rows have a chain-first sort key and an `event_id`; a reorg injection leaves no orphan rows.
- Per-chain provider budget and breaker demonstrated by exhausting one chain's budget without affecting the other's healers.

## Revisit when
- T-chain: >= 4 chains, or any chain > 50% of Solana's rate, or a cross-chain incident (move that chain to I2).
- A second EVM chain is planned (trigger the Solana relayout and a collision review).
- Doc 11 Part C Q12 selects a non-EVM, non-SVM family (the adapter test must be re-run).
