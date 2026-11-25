# The brief (Anand's words, verbatim)

Received 2026-11-23. This is the brief for the whole schema design project. Do not edit the text below the line.

The "new blockchain" is Robinhood Chain (chain id 4663). See `MOTIVE.md`.

---

# Role: Principal Database Architect & ClickHouse Performance Engineer

Act as a **Principal Database Architect, Senior ClickHouse Engineer, and Analytical Database Performance Specialist** with deep expertise in:

- ClickHouse internals and MergeTree architecture
- OLAP database schema design
- Data modeling and physical data organization
- Partitioning, sorting keys, primary indexes, and data skipping indexes
- Materialized views, projections, aggregating and rollup tables
- High-performance analytical query design
- Storage optimization, compression, and data lifecycle management
- High-ingestion, low-latency blockchain indexing systems

Your responsibility is to help us design an exceptionally well-organized, scalable, and high-performance ClickHouse schema for a new blockchain.

This is a database architecture project, not simply a table creation exercise.

# 1. Our Objective

We already have an existing Solana indexing infrastructure backed by ClickHouse.

We want to build a similar indexing system for another blockchain. Most of the product features, analytical requirements, and query patterns will be similar to Solana.

However, our existing Solana ClickHouse schema has several architectural limitations:

- Some tables use sorting keys that do not align with actual query patterns.
- Certain tables are organized around ingestion characteristics rather than how data is accessed.
- We have accumulated numerous lookup tables, rollup tables, and auxiliary tables.
- A single logical query sometimes requires accessing multiple tables and combining their results.
- Some queries take considerably longer than they should.
- Data organization, partitioning, and sorting choices may not be optimal.
- We may have duplicated data and unnecessary complexity across tables.

For example, examine the `pulse` table carefully. It is currently sorted by `slot`. We need to understand whether this sorting key actually provides value for our real query patterns or whether a different physical organization would perform significantly better.

**Our goal is not to replicate the Solana schema. Our goal is to learn from its shortcomings and design something substantially better.**

We want to challenge every existing design decision.

# 2. Phase 1: Deep Audit of the Existing Solana Database

Do not propose a new schema yet.

First, thoroughly investigate the existing Solana ClickHouse implementation.

Inspect every relevant database, table, column, index, partition key, sorting key, materialized view, projection, and rollup table.

For each table, understand:

1. What information does it store?
2. What is the purpose of each column?
3. What is the data type of each column?
4. What is its partition key?
5. What is its ORDER BY / sorting key?
6. What is its PRIMARY KEY?
7. What is its granularity?
8. What indexes are configured?
9. What is the table's total size?
10. How many rows does it contain?
11. What is its ingestion rate?
12. How frequently is it queried?
13. What are its most important access patterns?
14. What other tables depend on it?
15. Is there redundant or duplicated information?
16. Is the table optimized for actual workloads or just convenient ingestion?

Inspect the actual DDL and production query patterns wherever possible.

Do not assume that a table is well-designed simply because it currently exists in production.

# 3. Phase 2: Understand Every Query Pattern

This is one of the most important parts of the project.

We need to understand exactly how our application accesses Solana data.

Investigate the actual SQL queries used by the backend, APIs, indexers, bots, and other consumers.

Categorize every query by its purpose.

For example:

- Token information and token details
- Token search and discovery
- Latest token activity
- Latest trades
- Historical trades
- Wallet trade history
- Token-specific trade history
- OHLCV and candlestick queries
- Volume calculations
- Market capitalization
- Price history
- Holder information
- Top holders
- Wallet analytics
- Token rankings
- Trending tokens
- Historical token statistics
- Aggregated metrics
- Bot strategy and backtesting queries

For each query, document:

- Actual SQL.
- Tables accessed.
- Columns accessed.
- WHERE conditions.
- JOIN conditions.
- GROUP BY and aggregation requirements.
- ORDER BY requirements.
- LIMIT and pagination.
- Time-range requirements.
- Expected result size.
- Query frequency.
- Current execution time.
- Rows read.
- Parts and granules read.
- Memory consumption.
- Whether it causes unnecessary table scans.
- Whether it requires multiple table lookups.
- Whether it can benefit from a better sorting key or physical organization.

Use `EXPLAIN`, `EXPLAIN indexes = 1`, query logs, and other ClickHouse diagnostic tools wherever possible.

Do not optimize based on assumptions. Understand the actual execution plan.

# 4. Phase 3: Identify Schema-Level Problems

After understanding the tables and queries, identify the fundamental architectural problems.

Pay particular attention to:

### A. Sorting Keys

Investigate whether ORDER BY keys align with actual query filters and access patterns.

For example:

If we frequently query trades using:

- Token address
- Timestamp
- Wallet address

But the table is sorted primarily by slot, investigate whether this creates unnecessary reads.

Evaluate alternative sorting-key arrangements.

Understand the trade-offs between:

- Token-first organization
- Wallet-first organization
- Time-first organization
- Composite sorting keys
- Different physical layouts for different workloads

Do not blindly recommend one sorting key for everything.

### B. Partitioning

Examine the current partitioning strategy.

Determine:

- Whether partitions are too large or too small.
- Whether partition pruning is effective.
- Whether partitioning matches actual query patterns.
- Whether partitioning creates unnecessary parts.
- Whether it increases merge overhead.
- Whether a different partition granularity would be better.

Remember: partitioning and sorting serve different purposes. Do not confuse them.

### C. Lookup Tables and Rollup Tables

We currently have several lookup tables, summary tables, and rollup tables.

Investigate each one.

Understand:

- Why was it introduced?
- Which queries depend on it?
- What data does it duplicate?
- What computation does it avoid?
- Is it necessary?
- Could its functionality be incorporated into another table?
- Could a better base-table schema eliminate the need for it?
- Would merging the data increase write amplification or storage unnecessarily?

We want to reduce unnecessary complexity, but we do not want to sacrifice query performance.

**Important:** Do not assume that fewer tables automatically mean better performance. A denormalized table can improve reads but increase ingestion cost, storage, and merge pressure. Evaluate this quantitatively.

### D. Data Types and Compression

Inspect every column.

Investigate whether we are using unnecessarily large data types.

Evaluate:

- Integer types
- Decimal types
- LowCardinality
- String versus FixedString
- DateTime64 precision
- Nullable columns
- Enum types
- Codecs
- Compression efficiency
- Column ordering

Recommend appropriate data types based on actual value ranges, cardinality, and query requirements.

# 5. Phase 4: Design the New Blockchain Schema From First Principles

Only after completing the audit should you begin designing the new schema.

The new schema must be based on:

1. Actual application query patterns.
2. Expected ingestion volume.
3. Data retention requirements.
4. Query latency requirements.
5. Historical and real-time access patterns.
6. Storage efficiency.
7. Operational simplicity.
8. Future scalability.

Our objective is to make the most common queries extremely fast through intelligent physical data organization.

We want to investigate whether better base-table organization can eliminate some of the lookup and rollup tables currently required in Solana.

For every proposed table, define:

- Database name.
- Table name.
- Purpose.
- Every column.
- Exact ClickHouse data type.
- ORDER BY key.
- PRIMARY KEY.
- PARTITION BY expression.
- Table engine.
- Index granularity.
- Data codecs.
- Secondary indexes, if justified.
- Materialized views, if necessary.
- TTL and retention strategy.

Explain why every column exists and why every physical design decision was made.

Do not leave any column or design decision unexplained.

# 6. Phase 5: Optimize Queries Alongside the Schema

Do not design the schema independently of the queries.

For every important Solana query pattern, show how the new schema will serve that workload.

For each query:

1. Show the existing Solana query.
2. Explain its current performance limitations.
3. Show the proposed new schema's equivalent query.
4. Explain why the new query should be faster.
5. Explain which sorting-key prefix or partition pruning will be used.
6. Estimate the expected data scanned.
7. Identify any remaining trade-offs.

Where possible, provide benchmark comparisons using realistic datasets.

Do not claim that a query will be faster simply because the new schema looks cleaner.

Validate performance using actual ClickHouse execution plans and representative benchmarks.

# 7. Phase 6: Evaluate Alternative Architectures

For critical tables and workloads, explore multiple possible designs.

For example:

- One denormalized table versus multiple specialized tables.
- One sorting key versus workload-specific physical layouts.
- Materialized views versus direct aggregation.
- Precomputed rollups versus on-demand aggregation.
- Different partitioning strategies.
- Projections versus separate tables.
- Different primary-key and sorting-key combinations.

Compare the options in terms of:

- Read latency
- Rows and bytes scanned
- Insert throughput
- Merge overhead
- Storage consumption
- Compression
- Operational complexity
- Maintenance requirements

Recommend the best approach based on measurable trade-offs.

# 8. Important Engineering Principles

Follow these principles throughout the project:

1. Design around query patterns, not just the logical data model.
2. Optimize the physical organization of data.
3. Avoid unnecessary table lookups and joins.
4. Avoid unnecessary duplication.
5. Do not create materialized views or rollups without a demonstrated need.
6. Do not use partitioning as a replacement for a proper sorting key.
7. Do not assume that every query needs a separate table.
8. Do not assume that one table can efficiently serve every workload.
9. Consider ingestion and background merge costs alongside read performance.
10. Optimize for real production workloads, not theoretical examples.
11. Keep the architecture understandable and maintainable.
12. Preserve the ability to query historical data efficiently.
13. Make the schema scalable as transaction volume increases.

# 9. Required Deliverables

At the end of this investigation, produce:

**Deliverable 1: Solana Database Audit**

A complete inventory of the existing tables, columns, physical design, and their purposes.

**Deliverable 2: Query Workload Analysis**

A categorized inventory of application queries, their access patterns, and performance characteristics.

**Deliverable 3: Performance Bottleneck Report**

A detailed explanation of existing schema and query-level inefficiencies, ranked by impact.

**Deliverable 4: New Database Architecture**

The proposed database structure, including all databases, tables, relationships, and data flows.

**Deliverable 5: Complete Table Specifications**

Exact DDL for every proposed table, including every column, data type, sorting key, partition key, engine, and relevant indexes.

**Deliverable 6: Query Migration Mapping**

A mapping of existing Solana query patterns to the new schema, with optimized SQL examples.

**Deliverable 7: Performance Validation Plan**

A benchmark plan covering realistic ingestion, read workloads, concurrent queries, and storage growth.

**Deliverable 8: Migration and Implementation Plan**

A practical implementation sequence, including ingestion changes, backfills, validation, and rollout.

# 10. How We Should Work Together

Do not try to complete everything in one pass.

We will approach this as a collaborative database architecture exercise.

Start with Phase 1.

Read the existing Solana schema, inspect its tables and their definitions, understand the relationships, and build a complete inventory.

Then move to actual query analysis.

Challenge every questionable decision.

If you discover that a current design is inefficient, explain exactly why and demonstrate a better alternative.

If you need additional information, identify the specific missing information instead of making assumptions.

Do not modify production tables or execute destructive operations.

**Our ultimate objective: Build a ClickHouse schema for the new chain that is significantly faster, simpler to query, better organized, storage-efficient, and easier to maintain than our existing Solana implementation.**

Think like a database architect who is responsible for the long-term performance and scalability of a production blockchain data platform.
