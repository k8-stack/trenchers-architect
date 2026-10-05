<!-- The brief Anand gave on 2026-10-05, verbatim. The plan that answers it is ../01-redesign-plan.md. Do not edit. -->

# ClickHouse Query + Schema Redesign — Architecture Review

## Objective

We currently have a production ClickHouse deployment whose **schema/data organization and query layer have both evolved poorly**.

The goal of this work is NOT to make the existing queries slightly faster or make small modifications to the existing schema.

The goal is to **redesign the ClickHouse data model and query layer together**, based on the actual product access patterns and measured production workload, so that the resulting system is fundamentally more efficient, predictable, scalable, and easier to operate.

Treat this as a **database architecture redesign**, not a query-tuning exercise.

You have access to production metrics and query-family instrumentation. Use that evidence heavily.

Do not make assumptions when production evidence can answer the question.

---

# Current Performance Baseline

The current production baseline is:

| Metric | Current | Target |
|---|---:|---:|
| Bytes read/day | 67.7 TB | < 5 TB |
| Queries killed/day | 3,743 | < 10 |
| Rows read / row returned | 11,544 | < 50 |
| Latency p50 | 7 ms | < 4 ms |
| Latency p95 | 80 ms | < 30 ms |
| Latency p99 | 861 ms | < 200 ms |
| Average disk busy | 70% | < 25% |
| New parts/day | 350,909 | < 200,000 |
| Phantom rows/day | 199 | 0 |
| Daily-rollup safety-check refusals | 36.5% | 0% |
| Backups | none | < 26h old |

These numbers are not merely reporting metrics. They are **acceptance criteria for the redesign**.

The redesign should explain how it is expected to move these metrics toward the targets.

---

# Existing Query Observability

Query-family instrumentation is already live.

Current state:

- 91 query families are visible by name.
- 99.92% of selects have a query family name.
- Only 0.08% are unnamed, and those are human sessions.
- Unattributed queries are ~0.09%.

Use query-family metrics to identify:

1. The highest-cost query families.
2. The highest-volume query families.
3. The worst rows-read/rows-returned ratios.
4. The highest bytes-read families.
5. The highest p95/p99 latency families.
6. Query families responsible for killed queries.
7. Query families causing excessive part reads.
8. Query families responsible for disk pressure.
9. Query families that repeatedly recompute information that could be stored/precomputed.
10. Query families that exist primarily because another subsystem is producing incomplete or unreliable data.

Do not optimize based only on average latency.

Prioritize **total resource consumption and product impact**.

---

# Existing Operational Observability

Production already has alerts and recording rules covering:

- too many parts
- query timeouts
- disk busy
- insert parse errors
- mutations
- other ClickHouse operational problems

All 12/12 rules are loaded and healthy.

Use these metrics and alerts as evidence when evaluating proposed schema changes.

The objective is not simply to reduce query latency.

The objective is to reduce:

- unnecessary reads
- unnecessary CPU
- unnecessary disk I/O
- excessive part creation
- merge pressure
- mutations
- query failures
- repeated recomputation
- operational complexity

---

# Core Principle

Follow this order:

```text
Production workload
       ↓
Product/use-case understanding
       ↓
Query-family analysis
       ↓
Access-pattern identification
       ↓
Data-model redesign
       ↓
Partition-key design
       ↓
ORDER BY / primary-key design
       ↓
Physical-layout considerations
       ↓
Query redesign
       ↓
Benchmark
       ↓
Migration plan
```

Do NOT start by modifying SQL queries one by one.

Do NOT start by blindly changing `ORDER BY`.

Do NOT preserve the current schema merely because existing queries depend on it.

If the current query is bad because the data model is wrong, fix the data model.

If the query exists because an upstream system is broken, fix or remove the upstream dependency.

If the answer should be precomputed, precompute it.

If the answer belongs in Redis or application memory, move it there.

If a table should not exist, remove it.

---

# Step 1 — Understand the Product Use Cases

For every important query family, determine:

### 1. Who needs the answer?

Examples:

- frontend/user screen
- trading terminal
- API
- bot
- indexer
- analytics
- background job
- repair/healing process
- monitoring
- internal tooling

### 2. What answer is actually required?

Describe the semantic requirement, not merely the SQL output.

For example:

> "Show the latest 100 trades for token X."

rather than:

> "SELECT rows from trades WHERE mint = X."

### 3. How fresh must the answer be?

Classify it as something appropriate such as:

- realtime
- sub-second
- seconds
- minute
- hourly
- daily
- historical/static

Do not assume every screen requires realtime data.

### 4. How frequently does the answer change?

Compare:

```text
rate at which underlying data changes
vs
rate at which the application asks for the answer
```

If the answer changes once but is requested 10,000 times, it probably should not be recomputed 10,000 times.

### 5. Where should the answer live?

Evaluate:

- ClickHouse
- Redis
- application memory
- materialized/precomputed table
- rollup
- value maintained during ingestion
- another storage system

---

# Step 2 — Build the Access Pattern Map

For every important table, explicitly document:

```text
TABLE
  ↓
What data does it represent?
  ↓
Who writes it?
  ↓
Who reads it?
  ↓
What are the top query families?
  ↓
What columns are filtered?
  ↓
What columns are ordered?
  ↓
What time ranges are queried?
  ↓
Typical result size?
  ↓
Typical rows scanned?
  ↓
Typical bytes read?
  ↓
Typical latency?
```

Identify the **dominant access patterns**.

Do not design a schema until these patterns are understood.

---

# Step 3 — Diagnose the Current Schema

For every important table, inspect:

- engine
- partition key
- `ORDER BY`
- primary key
- index granularity
- data types
- codecs
- projections
- materialized views
- TTLs
- partition count
- part count
- merge behavior
- mutation history
- insert rate
- read rate
- query patterns

Then determine whether the current physical organization matches the workload.

Explicitly identify mismatches such as:

```text
Queries filter by mint
but ORDER BY starts with slot
```

or:

```text
Queries request one token
but data is physically spread across hundreds of parts
```

or:

```text
Point lookup returns 1 row
but millions of rows are scanned
```

or:

```text
A value is recomputed repeatedly
even though it could be maintained incrementally
```

---

# Step 4 — Redesign the Data Model

For each table classified as needing redesign, propose the **ideal logical and physical model**.

Consider:

- whether the table should exist
- whether it should be split
- whether multiple workloads should use separate tables
- whether raw and aggregated data should be separated
- whether frequently queried state should be maintained separately
- whether a rollup should replace repeated raw-data scans
- whether immutable history and mutable/current state should be separated
- whether some data belongs outside ClickHouse

Do not assume one table must serve every workload.

It is acceptable and often preferable to have:

```text
raw historical data
        +
token-level aggregates
        +
latest/current state
        +
specialized query tables
```

if that matches the actual product requirements.

---

# Step 5 — Design PARTITION BY Carefully

Do not choose partitions merely because "monthly partitions are standard."

Evaluate:

- query time ranges
- data volume
- retention
- number of parts
- number of partitions touched per query
- merge behavior
- insert frequency
- operational overhead

Avoid designs where a normal token query touches hundreds or thousands of partitions/parts unnecessarily.

The partition strategy should support the actual workload without creating excessive part counts.

---

# Step 6 — Design ORDER BY / Primary Key Around Access Patterns

This is one of the most important parts.

For every major query family, answer:

> What columns should ClickHouse encounter first in the sorting key so it can skip the maximum amount of irrelevant data?

Evaluate candidates based on actual filtering patterns.

For example, if the dominant workload is:

```sql
WHERE mint = ?
AND timestamp BETWEEN ? AND ?
```

then investigate whether an ordering such as:

```sql
ORDER BY (mint, timestamp)
```

is appropriate.

But do not blindly use this example.

Derive the actual ordering from production query patterns.

Explain:

- why each key is present
- what data it clusters
- what granules can be skipped
- which query families benefit
- which query families may become worse

Every `ORDER BY` recommendation must have a workload-based justification.

---

# Step 7 — Redesign Queries Together With the Schema

After designing the physical layout, rewrite the major query families.

For each redesigned query show:

```text
OLD QUERY
↓
Why it is expensive
↓
NEW DATA ORGANIZATION
↓
NEW QUERY
↓
Expected rows scanned
↓
Expected bytes read
↓
Expected latency
```

Do not optimize SQL syntax while leaving a fundamentally wrong access path intact.

Prefer:

```text
precomputed answer
```

over:

```text
recompute answer from billions of raw rows
```

when the product semantics allow it.

---

# Step 8 — Identify Queries That Should Disappear

This is mandatory.

For every expensive query, explicitly ask:

> Should this query exist at all?

Look for:

### Repeated recomputation

Example:

```text
raw trades
→ calculate metric
→ return answer
```

when the metric could be incrementally maintained.

### Upstream repair queries

If a repair job exists because an upstream pipeline produces incorrect data:

```text
upstream bug
→ bad data
→ repair job
→ huge ClickHouse scan
```

prefer:

```text
fix upstream bug
→ repair job becomes unnecessary
```

### Application-owned state

If the indexer already knows a fact, do not automatically query ClickHouse to rediscover it.

### Cacheable answers

If the answer changes rarely but is requested frequently, consider Redis/application memory.

### Existing rollups

If a rollup already contains the required answer, don't scan raw data.

---

# Step 9 — Use the Metrics as the Judge

Every proposed redesign must connect back to production metrics.

For each major change estimate or measure:

```text
bytes read/day
rows read/returned
queries killed/day
p50
p95
p99
disk busy
new parts/day
merge pressure
```

Do not accept:

> "This query looks cleaner."

Accept:

> "This change reduces rows scanned from X to Y and bytes read from X to Y."

---

# Step 10 — Build a New-vs-Old Benchmark

For the highest-cost query families, create representative benchmarks.

Compare:

```text
                    CURRENT        NEW
Rows read
Bytes read
Parts read
Partitions read
p50
p95
p99
CPU
Disk I/O
Result correctness
```

Use realistic production data and realistic parameters.

Do not benchmark only toy datasets.

---

# Step 11 — Preserve Correctness

Performance improvements must not silently change:

- trade ordering
- timestamps
- decimals
- price calculations
- volume calculations
- token identity
- holder balances
- PnL
- market cap
- aggregation semantics
- historical completeness

Where possible, run old and new implementations against the same data and compare results.

---

# Step 12 — Migration Strategy

Do NOT immediately modify production tables.

For each redesigned table propose:

```text
current table
      ↓
new table
      ↓
backfill
      ↓
validate
      ↓
shadow/read comparison
      ↓
switch reads
      ↓
monitor
      ↓
retire old table
```

The migration must be reversible.

Account for:

- backfill cost
- production load
- replication/backup
- correctness validation
- rollback
- dual writes if necessary
- cutover strategy

---

# Prioritization

Do not redesign all tables simultaneously.

Rank work using:

```text
total bytes read
×
query frequency
×
latency
×
user/product importance
×
failure rate
```

Prioritize the smallest number of changes that can produce the largest production improvement.

The current target is to move:

```text
67.7 TB/day
        ↓
< 5 TB/day
```

and:

```text
3,743 killed queries/day
        ↓
< 10
```

Do not achieve these numbers by simply hiding failures or dropping useful functionality.

---

# Important Existing Findings

Previous investigation has already identified several major issues.

Use these as starting evidence, not as assumptions that cannot be challenged:

### Trades

- ~62 TB/day of reads.
- Most reads ask for a single token.
- Current organization is poorly aligned with token-based access.
- Some queries scan ~3.2M rows for a token-level result.
- ~2,800 queries/day were previously killed for running too long.

Investigate the correct physical organization and query model for token-centric access.

### Transfers

- Data is split across ~890 daily partitions.
- Token history queries can touch a very large number of parts.
- Typical query scans ~26.6M rows.
- p95 is ~12 seconds.

Determine whether partitioning and ordering are fundamentally wrong.

### Token creations

- ~179k point lookups/day.
- A lookup for one result reads ~169k rows.

Determine whether this should be a specialized lookup structure/table rather than a broad analytical scan.

### Daily token rollup

- ~151k point lookups/day.
- Each reads ~202k rows to return roughly two rows.
- ~1.6 TB/day of reads.

Investigate why point lookups are scanning such large ranges.

### Holder state

- ~8.3M new rows/day.
- No expiry.
- A typical query scans ~2.2M rows to return ~45 rows.

Determine whether current-state data is being modeled incorrectly for ClickHouse.

### Counters rebuild

- ~27.9 TB/day.
- Rebuilds token counters from raw trades ~20k times/day.
- Triggered partly because the daily rollup safety check rejects ~36.5% of answers.

Investigate whether the correct solution is to fix the safety check/upstream correctness rather than optimize the rebuild query.

### Coverage/completeness lookups

- ~270k calls/day.
- The indexer asks ClickHouse about data completeness that may already be known by the indexer.

Determine whether this state should be maintained in memory or another low-latency store.

### Repair jobs

Investigate candle repair, transfer backfill, cohort backfill, creator repair and similar workloads.

Determine whether each query represents a legitimate historical operation or is compensating for an upstream correctness problem.

### Top traders

- ~1.6 TB/day.
- Reads raw trades despite an existing per-trader daily PnL table.

Determine whether the existing aggregate can satisfy the product requirement.

### ATH

- ~1.2 TB/day.
- Recomputes the all-time high repeatedly.

Evaluate maintaining a running maximum instead.

### Exec fee

- ~9.8 TB/day.

Before optimizing it, determine:

- who consumes it
- which product surface needs it
- required freshness
- whether it needs historical raw data
- whether it can be precomputed

---

# Deliverables

Produce the following.

## 1. Executive diagnosis

Explain:

- why the current architecture is expensive
- whether the primary problem is schema, queries, data model, or all three
- the biggest structural problems
- the highest-leverage changes

## 2. Workload map

For every important query family:

```text
Query family
Consumer
Product requirement
Freshness
Frequency
Current cost
Current access pattern
Current schema dependency
Recommended storage
Recommended access pattern
Verdict
```

## 3. Table-by-table redesign

For every important table:

```text
Current purpose
Current writers
Current readers
Current size
Growth
Current partitioning
Current ORDER BY
Main queries
Main problems

Proposed model
Proposed columns/types
Proposed PARTITION BY
Proposed ORDER BY
Potential rollups
Potential projections
Potential TTL
Migration strategy
Expected benefit
```

## 4. Query redesign

For each major query family:

```text
Current query
Problem
New query
Why it is better
Expected rows scanned
Expected bytes read
Expected latency
```

## 5. Queries to eliminate

Explicitly list queries that should disappear because they are:

- redundant
- caused by upstream bugs
- duplicating existing aggregates
- better served by Redis
- better served by application memory
- better maintained incrementally
- unnecessary product behavior

## 6. New architecture

Show the proposed overall architecture:

```text
                    DATA INGESTION
                          │
          ┌───────────────┼────────────────┐
          ↓               ↓                ↓
      Raw history      Aggregates       Current state
          │               │                │
          ↓               ↓                ↓
      ClickHouse      ClickHouse          Redis/
      analytical      optimized            memory
        tables         tables
```

Adapt this diagram to the actual workload rather than assuming this exact structure.

## 7. Prioritized implementation plan

Break the work into phases.

Each phase should contain:

- exact problem
- exact change
- affected tables
- affected queries
- expected metric improvement
- risk
- validation
- rollback strategy

---

# Rules

1. **Do not optimize blindly.**
2. **Do not preserve a bad schema merely because current queries depend on it.**
3. **Do not preserve bad queries merely because the schema currently requires them.**
4. **Do not redesign based solely on theoretical ClickHouse best practices.**
5. **Use production query-family metrics as primary evidence.**
6. **Use product requirements to determine whether a query should exist.**
7. **Separate analytical history from current state when appropriate.**
8. **Prefer precomputation when an answer is repeatedly derived from immutable data.**
9. **Prefer Redis/memory when the workload is mutable point state rather than analytical history.**
10. **Use ClickHouse for workloads that actually benefit from analytical storage.**
11. **Every `PARTITION BY` and `ORDER BY` decision must have a query/workload justification.**
12. **Every major query rewrite must have a measurable reason.**
13. **Do not make production changes during this analysis.**
14. **Do not recommend migration until correctness and rollback are understood.**
15. **Challenge existing assumptions. If the current architecture is fundamentally wrong, say so clearly.**

The final result should not be "optimized versions of the current system."

The goal is a **cleaner data model + appropriate physical organization + appropriate query patterns + appropriate storage location**, designed around what the product actually needs.

The standard for success is not merely "faster queries."

The standard is:

> **The system should read dramatically less data, perform dramatically less unnecessary work, create fewer parts, produce fewer failures, and answer the product's actual questions through the simplest appropriate storage path.**
