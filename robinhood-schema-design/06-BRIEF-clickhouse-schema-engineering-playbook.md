# Brief: the ClickHouse Schema Engineering Playbook

Saved verbatim from Anand on 2026-11-24. This is the task brief, not the playbook itself.

- **What it asks for:** one comprehensive Markdown document, `CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`, in this folder, that captures everything learned across the Solana audits, the wallet tracker investigation and the Robinhood schema project.
- **Status:** not started. The playbook file does not exist yet.
- **Do not edit the text below.** It is the reference for what the playbook must contain.

---

# Task: Create the Definitive ClickHouse Schema Engineering Knowledge Base From Our Robinhood Schema Project

You have already worked on designing, implementing, testing, and validating our Robinhood Chain ClickHouse schema.

I want you to step back and deeply analyze everything we have done throughout this project — every investigation, audit, experiment, architectural decision, benchmark, failure, correction, discussion, and lesson.

Your task is **NOT to design another schema right now. Your task is to write one exceptionally comprehensive Markdown document that captures everything we have learned about designing excellent ClickHouse schemas and operating them correctly at scale.**

This document will become our long-term engineering reference for future database work.

We will use it whenever:
1. We design a completely new ClickHouse database for another blockchain or product.
2. We redesign or optimize our existing Solana ClickHouse database.
3. We improve our wallet tracker and portfolio infrastructure.
4. We investigate expensive queries, storage amplification, ingestion bottlenecks, or incorrect derived state.
5. We make architectural decisions about physical data layout, materialized views, indexing, aggregation, and data ownership.

The document must preserve the actual knowledge gained from the Robinhood project. Do not produce a generic ClickHouse best-practices article.

---

## 1. First: Investigate the entire Robinhood project

Before writing anything, thoroughly inspect the project repository and all available project documentation.

Read the relevant files from all phases, including:

- Phase 1: Solana database audit.
- Phase 2: Solana query workload analysis.
- Phase 3: Root-cause analysis and optimization opportunities.
- Phase 4: Robinhood architecture design.
- All nine product decisions.
- Existing Robinhood codebase audits.
- Logical data model.
- Physical ClickHouse schema.
- Query-to-table mapping.
- Capacity and performance models.
- Architecture alternatives.
- Benchmark results.
- Full-history validation.
- Ingestion and reorg tests.
- Wallet tracker investigations.
- Any additional notes, agent reports, SQL scripts, benchmark outputs, and evidence files.

Do not rely only on executive summaries. Read the underlying evidence wherever available.

Inspect the actual DDL, SQL queries, table engines, sorting keys, partitioning, codecs, materialized views, writers, readers, and application code.

Trace important architectural decisions back to their original reasoning and experimental results.

**Important:** The Robinhood schema we built is a case study. The goal is to extract reusable engineering knowledge, not to declare every Robinhood-specific decision universally correct.

## 2. Capture the complete Solana investigation

The document must preserve the lessons from all three Solana investigations.

### Database audit

Capture the findings around:

- `pulse.trades` sorting by `(slot, signature, event_index)`.
- The mismatch between the actual sorting key and dominant token-filtered queries.
- The measured 41–158× read amplification.
- Why the earlier 1,100× claim was incorrect.
- Why `count()` can misrepresent actual read cost.
- Token-sorted trade table experiments.
- Part-count amplification despite improved sorting.
- Auxiliary tables and materialized-view write amplification.
- Repeated signatures and inefficient identifier storage.
- Codec and compression experiments.
- One-row-per-token lookup problems.
- Duplicated facts and inconsistent values.
- Large raw payloads inside frequently accessed tables.
- Old tables and safe deprecation.

### Query workload audit

Capture:

- The 41.3 TB/day workload.
- The 196 query families.
- The distribution between wallet tracker, background jobs, and user-facing queries.
- The 53 query families reading trades.
- Warm versus cold token-page behaviour.
- Query frequency, rows read, bytes read, CPU, and repeated work.
- The distinction between actual repeated work and merely repeated reads.
- The methodology used to avoid misleading measurements.

### Root-cause analysis

Explain the four major overlapping causes:

1. State reconstruction from historical data.
2. Part-count amplification during lookups.
3. Sorting-key mismatch.
4. Repeated processing and unnecessary reads.

Explain why each occurred, how we discovered it, what evidence supported it, and what general engineering principle we should carry forward.

Preserve corrections to earlier assumptions. We should learn from our incorrect hypotheses as well as our successful experiments.

## 3. Capture everything we learned from Robinhood schema design

This is particularly important.

Explain the complete reasoning behind our Robinhood architecture:

- Why we started from product requirements instead of copying the old `pulse_evm` schema.
- How we inspected the existing backend and indexer.
- How we decided which features and queries actually needed to exist.
- How we separated token registration, token-page eligibility, and board eligibility.
- How we chose data ownership.
- How we separated immutable events from current state.
- Why certain tables were introduced.
- Why other tables or representations were deliberately excluded.
- How we selected sorting keys.
- How we considered partitioning, granularity, parts, and merges.
- How we designed token state, trades, bars, trader aggregates, and holder-related representations.
- How we handled USD pricing, liquidity, market identity, and missing values.
- How we considered different launchpads and market types.
- How we handled trader attribution and cohort labels.
- Why we avoided adding certain copies for per-trader queries without sufficient evidence.
- Why we considered sub-minute candles query-time computations rather than automatically storing another representation.
- How we thought about storage efficiency and write amplification.
- How we approached historical backfill and state reconciliation.

For every significant design decision, explain:

1. The original problem.
2. The alternatives considered.
3. The selected approach.
4. Why we selected it.
5. The evidence supporting it.
6. Its trade-offs.
7. What would justify changing that decision in another database.

Do not simply list the final tables. Explain the reasoning that produced them.

## 4. Include all nine product decisions and their architectural implications

Preserve the discussions and decisions around:

1. Sniper, bundler, and insider labels across launchpads.
2. Wallet page, tracker, portfolio, and historical reconstruction scope.
3. Trader attribution for routed trades.
4. Board counters and eligibility windows.
5. Per-trader filters on trade tape.
6. Sub-minute chart resolutions.
7. USD versus quote-asset charts.
8. Pools, routing, reserves, and liquidity.
9. Token-page eligibility and supported token types.

Explain how product decisions affect database architecture.

One of our most important lessons is that **schema design must understand the product, but must not blindly reproduce every existing query.**

A query may exist because the current architecture is inefficient. A feature may be valuable even if its current implementation is poor.

The engineering process must validate both.

## 5. Include the full wallet tracker investigation

Give wallet tracking its own major section. Do not treat it as a small subsection of general schema design.

Capture the actual findings:

- 23.8 TB/day wallet-tracker workload.
- User-request workload versus background history-walking and writer workload.
- Approximately 10,285 wallets with stored summaries.
- Approximately 2.6 million queries/day.
- Extremely expensive wallet queries.
- The 19.1 TB query for five wallets.
- The 7.2 TB associated with one wallet.
- Raw transaction payloads occupying approximately 85.6% of the audited table.
- Reparse jobs reading large raw payload batches.
- Part-count and granule amplification.
- Count-before-read behaviour.
- Summary read-before-write behaviour.
- Why the wallet table's sorting key was not the primary root cause.
- Missing durable checkpoints.
- Reprocessing wallet history from the beginning after late events, gaps, restarts, or parser changes.

Then extract the complete architectural lessons.

The document must explain:

### A. Wallet data ownership

How to separate:

- Raw transaction archive.
- Normalized immutable events.
- Wallet activity.
- Wallet-token totals.
- Current balances.
- Transfers.
- Portfolio summaries.
- Cost basis.
- Lots.
- Realized PnL.
- Unrealized PnL.
- Historical portfolio snapshots.
- Checkpoints and replay metadata.

### B. Wallet accounting semantics

What must be defined before implementing wallet PnL:

- Buy and sell definitions.
- Transfers, mint, burn, fees, and bridge movements.
- Multi-hop swaps.
- Router and beneficiary attribution.
- Token decimals.
- Historical USD valuation.
- Missing prices.
- Cost-basis method.
- Partial fills.
- Airdrops and other non-trade movements.
- Parser corrections.

Do not assume every wallet feature requires full lot-matched accounting.

### C. Checkpointing and resumability

Explain why checkpointing is essential.

Cover:

- Durable progress tracking.
- Atomic relationship between state and checkpoint.
- Bounded replay.
- Late-event processing.
- Gap filling.
- Reorg handling.
- Parser-version changes.
- Restart recovery.
- Idempotency.
- Full rebuild capability.

A wallet tracker must never needlessly reread years of history because a small correction occurred.

### D. Wallet physical layout

Explain why sorting by wallet is not sufficient.

Compare wallet history, wallet-token lookups, token-wallet lookups, precomputed summaries, and other physical representations.

Every additional representation must be justified by measured query benefits versus storage, write, merge, and correction costs.

### E. Wallet testing

Define how to benchmark median wallets, heavy wallets, largest wallets, and wallets with long histories.

Explain how to prove balances, totals, and PnL against independently reconstructed source events.

## 6. Explain ClickHouse physical design deeply

Build a substantial technical section covering:

- MergeTree engine selection.
- ORDER BY and primary-key design.
- Partitioning.
- Index granularity.
- Parts and marks.
- Insert batching.
- Merge behaviour.
- Compression codecs.
- Data types.
- Binary addresses and hashes.
- Decimal precision.
- Nullable and unknown values.
- LowCardinality.
- Wide versus narrow tables.
- Large payload separation.
- TTL and retention.
- Materialized views.
- Projections, where relevant.
- Replication.
- Object storage and tiered storage, where relevant.
- Query settings and memory limits.

For each topic, explain:

- What it controls.
- Why it matters.
- When it helps.
- When it hurts.
- What we should measure.
- Common mistakes.
- How to validate it.

Pay special attention to the interaction between sorting keys, part counts, insert batches, granularity, and merges.

Do not explain these concepts in isolation. Show how they influence one another.

## 7. Explain ingestion and write-path architecture

Our Robinhood experiments showed that a fast read path does not prove that the complete database design is good.

Document how to design and measure:

- Event ingestion.
- Historical backfill.
- Live catch-up.
- Batch sizes.
- Concurrent writers.
- Insert latency.
- Write amplification.
- Dependent materialized views.
- Retries.
- Partial insert failures.
- Duplicate events.
- Idempotency.
- Reorg corrections.
- State updates.
- Merge pressure.
- Checkpoint progression.
- Recovery after process restart.

Explain how to prove the system can sustain chain throughput rather than merely load a historical dataset successfully.

Clearly distinguish RPC/archive bottlenecks from ClickHouse bottlenecks.

## 8. Explain correctness, reconciliation, and failure handling

Capture the difference between:

- Data successfully inserted.
- Data correctly deduplicated.
- Derived tables correctly updated.
- State matching source events.
- Indexer being caught up.
- Data being final or still subject to reorg.

Cover independent reconciliation for:

- Trade counts.
- Token state.
- Bars.
- Trader aggregates.
- Holder data.
- Wallet balances.
- Cohort labels.
- Liquidity.
- USD valuation.

Explain how to test:

- Retries.
- Partial failures.
- Duplicate deliveries.
- Process crashes.
- Restarts.
- Late events.
- Missing ranges.
- Parser changes.
- Small reorgs.
- Deep reorgs.
- Materialized-view consistency.

Document what our existing tests actually proved and what they did not prove.

## 9. Preserve actual Robinhood benchmark results

Include the actual full-history results and their limitations.

At minimum preserve:

- 2,213,827 `token_state` rows.
- 1,801,687/1,801,687 traded-token recount match.
- 403,897,664 rows across the four relevant tables.
- Approximately 7.03 million trades in the busiest tested token.
- Header, newest-trades, chart, holder, trader, and early-buyer latency results.
- Board query of approximately 38,453 rows in 34–38 ms versus approximately 7.7 million rows in the previous implementation.
- 72.9 bytes/trade versus 114.5 bytes/trade.
- The 51-part trades-table condition before planned merges.
- Remaining heavy-wallet/per-trader performance concerns.
- Search scaling observations.
- Limited market-type coverage for liquidity validation.

Explain the context of every measurement.

Explicitly preserve the limitations:

- ClickHouse 25.3 test results do not prove compatibility with production 24.8.
- Historical correctness does not prove sustained live ingestion.
- A small reorg test does not prove deep-reorg safety.
- The indexer catch-up problem was caused by RPC throughput limitations, not automatically by schema design.
- Some holder-pair and future wallet-storage figures were estimates.
- Some market types and liquidity paths remained unvalidated.

Never turn an estimate into a measured result.

## 10. Create a reusable decision-making framework

The document must teach future engineers how to make decisions, not simply list what we did.

For every future schema decision, require:

1. What product requirement does this support?
2. Which actual query or write pattern needs it?
3. How frequently does it run?
4. What is its data cardinality?
5. What does it read and write?
6. What are its p50/p95/p99 and worst-case costs?
7. What are the alternative designs?
8. What additional storage and write amplification does the design create?
9. How does it affect merges and parts?
10. How does it behave under retries, late events, and reorgs?
11. How can it be independently reconciled?
12. What evidence would make us reject this design?

The framework must work for both brand-new databases and existing database optimization.

## 11. Include a practical end-to-end workflow for future projects

Document a reusable workflow:

1. Product and requirements discovery.
2. Existing codebase and data-flow audit.
3. Query and workload inventory.
4. Existing schema and storage audit.
5. Root-cause analysis.
6. Logical data model.
7. Data ownership and lifecycle.
8. Physical schema alternatives.
9. DDL and query prototype.
10. Full-history benchmark.
11. Write-path benchmark.
12. Merge and part-count validation.
13. Retry, reorg, and recovery validation.
14. Independent reconciliation.
15. Capacity and cost model.
16. Operational monitoring.
17. Migration and rollback planning.
18. Production-readiness approval.

Explain the required evidence and outputs for every phase.

## 12. Required output document

Create one substantial, well-structured Markdown document in the project directory:

`CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md`

This must be the definitive reference document.

It should have:

- A clear table of contents.
- An executive summary.
- The history of what we investigated.
- Solana audit lessons.
- Robinhood architecture lessons.
- Wallet tracker deep dive.
- ClickHouse physical-design principles.
- Product and query validation methodology.
- Ingestion and write-path design.
- Correctness, replay, and reorg design.
- Benchmarking methodology.
- Capacity and operational guidance.
- Reusable engineering workflow.
- Anti-patterns and common mistakes.
- Checklists for future schema projects.
- A reference section containing the actual project measurements.
- Links or references to the original evidence files wherever possible.

Make it a genuinely useful engineering document, not a short summary.

It should be detailed enough that an engineer who was not involved in this project can read it and understand:

- What we learned.
- Why we learned it.
- What mistakes we made.
- Which assumptions were corrected.
- What decisions worked.
- What decisions remain uncertain.
- How to apply these lessons to a completely different database.

## 13. Quality requirements

Follow these rules strictly:

- Do not rush the research.
- Do not rely exclusively on previous summaries.
- Read source evidence wherever available.
- Do not invent measurements.
- Do not hide failed experiments.
- Do not silently resolve contradictory evidence.
- Clearly separate facts, recommendations, assumptions, and open questions.
- Preserve important numerical findings and their measurement conditions.
- Explain the reasoning behind decisions.
- Include practical examples from our actual project.
- Avoid generic advice without connecting it to a real engineering lesson.
- Do not turn Robinhood-specific architecture choices into universal rules.
- Do not omit wallet tracking.
- Do not focus only on read performance.
- Do not forget write amplification, merges, retries, and operational recovery.
- Do not modify production schema or deploy anything as part of this documentation task.

If evidence is missing, state what is missing rather than guessing.

## 14. Final review before completion

Before declaring the document complete, review it against these questions:

- Did you capture all four project phases?
- Did you include the actual Solana database and workload findings?
- Did you include the corrected measurement claims?
- Did you explain why the Robinhood architecture was designed as it was?
- Did you preserve all nine product decisions?
- Did you deeply cover wallet tracking?
- Did you include both read and write performance?
- Did you explain part-count amplification and merge behaviour?
- Did you cover source-of-truth ownership and derived-state consistency?
- Did you cover retries, idempotency, checkpoints, late events, and reorgs?
- Did you distinguish measured results from estimates?
- Did you include actual benchmark numbers and their limitations?
- Can another engineer use this document to design a new ClickHouse database?
- Can we use it to guide a serious Solana schema redesign?

If any answer is no, improve the document before finishing.

**The purpose is to preserve the engineering knowledge accumulated through this project so that we never have to rediscover these lessons from scratch.**

Take this seriously. This document will guide future database architecture decisions across our systems.
