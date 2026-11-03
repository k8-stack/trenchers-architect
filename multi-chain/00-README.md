# Multi-chain integration: Robinhood Chain as chain #2 — design of record (draft)

Date 2026-11-03. Design only, nothing implemented, no production change. This folder consolidates every
multi-chain decision from the platform audit (`../platform-audit-2026-10/`: doc 11, doc 12 §5, doc 15 §4,
doc 16 §6/§10, doc 17 §1–§7 and §10–§13, ADR-018..036) and the parts of the rev-2 data-platform package it
confirms (`../data-platform/`: ADR-006, 009, 014, 015, `multi-chain-architecture.md`) into one place, the way
`../botd-scaling/` does for st-botd. Where the two packages disagree, this folder states the audit's position
and names what it supersedes.

Evidence pins: `solana-terminal` main **d0dc05d9a** (2026-10-29), `origin/robinhood` tip **a8e025622**
(2026-09-14, frozen), `trenchers_fe` main **96fd1238a**. Measurements are the 72 h window 2026-10-26 17:30Z →
10-29 17:30Z (doc 05) unless marked; everything about Robinhood's own rate is the 2026-09-14 ft-1 measurement
and is **stale by 50 days**.

Verdict: **Robinhood Chain (EVM, Arbitrum Orbit, chain id 4663) is added as its own `st-indexerd` process at
isolation level I1** — own heap, receive task, lanes, writer, leader lease, provider budget; shared Postgres with
a `chain` column, shared Redis bus with a `{chain}:` prefix, its own `pulse_evm` database on the second
ClickHouse server; chain-first keys in every new table; **read-only and dark first**. It is Phase 3 of the
roadmap and cannot start before the second ClickHouse server exists (R-15), `ChainEvent`/`event_id` are live
on Solana (R-25) and Part C questions Q1 and Q2 are answered. No broker, no per-chain ClickHouse or Redis by
default, no Solana table relayout until a second EVM chain exists.

| File | Content |
|---|---|
| 01-robinhood-chain-facts.md | what the chain is, finality model, providers, venues, what "Robinhood integration" means, the frozen ft-1 lane, chain-awareness in main today |
| 02-what-breaks-today.md | the 24 Solana assumptions that break on an EVM chain, the key-collision analysis, the 32 failure rows a second chain widens, the 3 new rows |
| 03-identity-and-ordering.md | `ChainId`, `AssetId`, `PoolId`, `UserWallet`; `event_id` byte layout; `ChainCursor`; sort-key generalisation; what collides and what does not |
| 04-chain-adapter-boundary.md | where the chain line falls (`ChainEvent`), Transport / VenueDecoder / Discovery / FinalityTracker per VM family, the separate ExecutionAdapter family, decoder rules |
| 05-finality-and-reorg.md | tiers T0/T1/T2 and the five consumers, `HeightMarker`, `removed:true`, sequencer stall vs reorg, the Solana counterpart |
| 06-isolation-and-capacity.md | isolation levels I0/I1/I2, the 12 rows I1 removes and the 20 shared-plane rows that remain, capacity scenarios S2/S3/S5b, cost per chain |
| 07-target-architecture.md | the end-to-end target with two chain domains, the per-chain indexer stages, data ownership per store, Redis and WS chain rules |
| 08-roadmap-and-gates.md | Phases 0–3 as they bear on multi-chain, R-32..R-38 in ten-field form, gates, triggers, experiments X1–X5, the chain-#N onboarding acceptance test |
| 09-open-questions.md | the 15 Part C product questions with both branches, technical unknowns, measurements still missing and how to collect each safely |
| 10-adr-map.md | every ADR that touches multi-chain (rev 2 and audit), one line each, what confirms / supersedes / defers what |
| SUMMARY.md | the whole folder in two pages |

Evidence convention (CONVENTIONS.md of the audit): **[Verified]** seen in code or measured; **[Inferred]**
reasoned from verified facts; **[Hypothesis]** plausible, untested; **[Unknown]** nobody has checked. IDs:
`PA-<doc>-<n>` findings, `FM-<block>-<n>` failure rows, `R-nn` roadmap items, `ADR-nnn`, `Q1..Q15` Part C
questions, `X1..X5` / `E1..E10` experiments, `S1..S7` indexer seams, `T-*` triggers.

Companion diagrams (private artifacts, Anand's account): target architecture
<https://claude.ai/artifact/9CEFo2K4ZRKtu5xomDXeu7>; current-state system map
<https://claude.ai/artifact/7qZLnSaf9D1Z17cPHJ5uhz>.

Not in this folder: Solana-only indexer work (doc 14, ADR-023/024/025), the Redis authority move (ADR-021/022),
ClickHouse CPU work (ADR-033), Postgres pool budgets (ADR-034). They are prerequisites and are referenced by
R-number only.
