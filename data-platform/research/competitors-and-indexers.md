# E. External research: competitors, blockchain indexers, chain throughput

*Primary-source research, 2026-09-14. Extends and re-verifies `architect/data-platform/research/competitors-and-data-infra.md` and `external-research.md` (both 2026-09-12).*

**Labels.** **FACT** = stated by a primary source (URL given) or measured by me this session (marked `[measured]`, method given). **INFERENCE** = what we conclude from facts. **REC-INPUT** = what it suggests for TrenchersAI's redesign. `[obs]` = first-hand network observation (HTTP banner, DNS, CT log). Nothing is attributed to a competitor without a source. Where a source is a vendor's marketing claim, it is labelled as such.

**Method note.** WebFetch returns a model summary of the page, so most quotes below are the extractor's quotations. Load-bearing numbers were re-asked as "copy exactly" prompts. Chain throughput was measured directly against public RPCs (`chainprobe2.py` in the scratchpad: 200 random blocks from the last 24 h per chain, receipts for 20 of them), Solana `getRecentPerformanceSamples` / `getBlockTime`, the Robinhood Chain sequencer feed over WebSocket, and the public CryptoHouse ClickHouse instance.

---

## 0. Headline findings (new since 2026-09-12)

1. **Axiom's stack is now public, from its own job post.** The Rust Engineer listing says: "Push Postgres, Redis, Kafka, and ClickHouse hard", "Index Solana and EVM chains in real time, where ten milliseconds is a product difference", "100k+ lines" of Rust, and prefers "high-throughput streaming ingest from gRPC, Geyser, Kafka/Redpanda" and "Websocket fanout to many clients" (https://www.builtinaustin.com/job/rust-engineer/10953767). The prior report said Axiom had no stack disclosure. **That is now wrong.**
2. **Helius ran a three-tier archive and then replaced ClickHouse with RocksDB for point lookups.** The tiers were in-memory (the last 1–2 minutes), Postgres (about the last 2 weeks) and ClickHouse (everything older), behind a "smart router". ClickHouse was slow on 64-byte random-signature lookups: about 20 granules and about 60 disk I/Os per lookup, and some queries took 2–3 s. RocksDB cut storage from about 330 TB to about 190 TB and p95 `getTransactionsForAddress` from 350 ms to 30 ms. Ingest was "~10MB/s … via LaserStream" (https://www.helius.dev/blog/migrating-from-clickhouse-to-rocksdb).
3. **Solana's chain parameters are changing this quarter.** (a) SIMD-0525 halves slot time from 400 ms to 200 ms in 50 ms steps; mainnet feature activations began 2026-08-17 (https://solana.com/upgrades/agave-4-2-release-overview). `[measured]` The last ~10 days averaged **~316 ms per slot**. (b) **Alpenglow** targets ~150 ms finality and "will no longer use vote transactions" (https://solana.com/upgrades/alpenglow). Activation is scheduled for 2026-09-28 in Agave 4.3 (secondary: https://solanacompass.com/news/anza-publishes-agave-43-release-schedule-alpenglow-consensus-targets-september-28-mainnet-activation). (c) Transaction v1 raises the maximum transaction size from 1232 to 4096 bytes, and "Indexers that decode raw transaction bytes will need to recognize the new transaction v1 layout."
4. **Jito ShredStream shut down on 2026-09-05. Jito points users to DoubleZero Edge** (https://docs.jito.wtf/lowlatencytxnfeed/). Triton races four shred sources and takes the first: DoubleZero Edge, Jito ShredStream, Turbine and its own leaders (https://blog.triton.one/rethinking-the-network-beneath-the-blockchain/).
5. **Robinhood Chain facts, now verified:**
   - It is an Arbitrum Orbit L2 with data availability on Ethereum. BoLD fraud proofs run with whitelisted validators and a 6d 8h challenge period. It is "not even a Stage 0 project". Mainnet opened 2026-07-01 (https://l2beat.com/layer2s/projects/robinhood).
   - Chain id 4663. The public sequencer feed is `wss://feed.mainnet.chain.robinhood.com` (https://docs.robinhood.com/chain/connecting).
   - `[measured]` 101.5 ms average block time and about 12.5 M tx/day, including ArbOS internal transactions.
   - `[measured]` 4.6 logs per tx, about 750 logs/s.
   - `[measured]` The feed runs at about 10.3 msg/s and 120 KB/s of JSON, with a p50 gap of 98 ms.
   - L2BEAT ranks it #3 by activity, at 121.65 UOPS (https://l2beat.com/scaling/activity).
6. **Goldsky's current architecture differs from the 2023 ClickHouse blog.** A May 2026 post by its CTO describes Turbo (DataFusion) reading history "directly from our ClickHouse data lake via fast-scan, then flip to WarpStream once the pipeline catches up to the chain tip". Backfill went from ~50 K rows/s over Kafka/Avro to ~600 K rows/s over Arrow (https://goldsky.com/blog/making-historical-blockchain-backfills-faster). The prior claim of "Redpanda + Flink internally" is the Dec-2023 state.
7. **Codex exposes commitment as an API parameter:** "`Preprocessed` — Solana only. The earliest possible signal … before routing is finalized", then `Processed` and `Confirmed` (default). "on Base, `Processed` streams unconfirmed Flashblocks" (https://docs.codex.io/llms-full.txt). Yellowstone gRPC now streams "deshred pre-execution transactions" (https://github.com/rpcpool/yellowstone-grpc).

---

## 1. Trading terminals and data aggregators

### 1.1 Axiom (axiom.trade)

- **FACT (job post, primary).** The Austin in-office Rust Engineer role pays $320K–$465K. It quotes:
  - "Push Postgres, Redis, Kafka, and ClickHouse hard, and recognize when each is the wrong tool"
  - "Index Solana and EVM chains in real time, where ten milliseconds is a product difference"
  - "Build and operate the many Rust services behind the product, across 100k+ lines and growing"
  - "Keep the Rust and TypeScript halves of the fleet in exact agreement on the wire"
  - preferred: "high-throughput streaming ingest from gRPC, Geyser, Kafka/Redpanda" and "high throughput, bursty egress; especially for Websocket fanout to many clients"
  - scale claim: "serves millions of users and facilitates more than $100M in daily trading volume"

  https://www.builtinaustin.com/job/rust-engineer/10953767 (posted ~2026-09-01)
- **FACT `[obs]`, re-verified 2026-09-14:**
  - `api.axiom.trade` returns `uWebSockets/20 Server`. `cluster-gcp-mec1.axiom.trade` returns "Welcome to the main Axiom WebSocket server!". Both are behind Cloudflare.
  - `tx.axiomext.net` resolves to 54.169.55.91, `ec2-…ap-southeast-1.compute.amazonaws.com`, served by `nginx/1.28.0` with no Cloudflare.
  - The wildcard control `zzzrandom1234.axiom.trade` does not resolve.
  - crt.sh shows 153 names. They include 9 `cluster-gcp-*` regions, per-chain fleets (`robinhood-api1..4`, `orders-robinhood`, `pulse-rh1/2`, `eucalyptus-{base,bnb,eth,robinhood}`, `bnb-api1..4`, `eth-api1..4`, `base-api1..4`), `pred-*`, `tx-asia` / `tx-pro` / `tx-custom`, and `socket*` / `us-socket` / `eu-socket`.
- **INFERENCE.**
  - Axiom runs Rust/tokio services over Postgres, Redis, Kafka (or Redpanda) and ClickHouse, ingests Geyser gRPC, and keeps state in memory "to keep reads off the database". This is the same component class as our stack, so our choice of technologies is not a competitive gap.
  - The difference is in the operating model: per-chain fleets replicated by name, user-selectable regions and a separate write apex.
  - Which regions host Kafka or ClickHouse is not public.
- **REC-INPUT.** Benchmark ourselves on per-hop latency. "Ten milliseconds is a product difference" is the bar the category leader states publicly.

### 1.2 GMGN (gmgn.ai)

- **FACT.** The `GMGNAI/gmgn-skills` README lists chains "sol / bsc / base / eth / robinhood / arc / stable". It claims "multi-region deployment, millisecond response — order submission under 0.3 seconds end-to-end" and "No more scraping web pages or getting blocked by Cloudflare" (https://github.com/GMGNAI/gmgn-skills).
- **FACT `[obs]`, re-verified.** `openapi.gmgn.ai` returns `x-envoy-upstream-service-time: 0` behind `server: cloudflare`. The CSP report-only header lists image origins including `static.four.meme`, `pump.mypinata.cloud`, `dd.dexscreener.com` and `static.alchemyapi.io`.
- **INFERENCE.** An Envoy ingress suggests Kubernetes (not stated by GMGN). No data-store disclosure was found.

### 1.3 Photon, BullX, Padre/Terminal, Trojan, Nova, Bloom, Maestro

- **Not re-verified this session**, apart from Trojan's job board. The prior report's corrected sections (Nova on `tradeonnova.net`, Trojan on `trojan.com`, Padre's "Inferno Mode" on-chain arbiter, BullX HyperRouter's 6 edges) stand as cited there.
- **FACT (Trojan, re-verified).** web3.career lists 13 roles, including "Backend Engineer EVM" and "Senior Platform Engineer". Stack quotes: "TypeScript (Bun.js framework)", "Strong command of Postgres and/or Clickhouse" (https://web3.career/web3-companies/trojantrading). I did not re-confirm the Kafka/RedPanda and EKS wording in this pass; the page summary did not surface it.

### 1.4 DEX Screener

- **FACT.** "All DEX Screener data comes directly from the blockchains it tracks, without the use of any external APIs or data sources". It uses a "custom-built indexer to parse, analyze and store raw blockchain logs" (https://docs.dexscreener.com/). The public API is limited to 60 req/min on the profile, boost and meta endpoints (https://docs.dexscreener.com/api/reference).
- **NOT FOUND:** any storage, streaming, region or reorg disclosure. No engineering blog.

### 1.5 Birdeye

- **FACT.** WebSocket topics cover OHLCV, token/pair transactions, token stats, meme stats, new listings, new pairs, large transactions, wallet transactions and transfers (https://data.birdeye.so/docs/llms.txt). The docs index has no page on architecture, freshness, commitment or reorgs.
- **NOT FOUND:** engineering disclosures.

### 1.6 Codex (codex.io, formerly defined.fi)

- **FACT (vendor marketing).** "80+ networks", "70 million tokens", "700 million wallets", data availability in "1 second", "1,000+" RPS (https://www.codex.io/product).
- **FACT (docs).**
  - Three commitment stages are exposed per subscription: `Preprocessed` (Solana only, "many preprocessed events will error and never be processed"), `Processed` ("On Solana, processed events may later be reorged out; on Base, `Processed` streams unconfirmed Flashblocks") and `Confirmed` (the default).
  - Subscription limits: "up to ~100 tokens watched per connection", `onPricesUpdated` capped at 25 tokens, 300 connections on Growth, "Every message the subscription sends you counts as 1 request" (https://docs.codex.io/concepts/subscriptions.md, https://docs.codex.io/llms-full.txt).
  - Wallet PnL refresh is "capped at once every 6 hours per wallet" and runs lazily on query (https://docs.codex.io/concepts/wallet-pnl.md).
- **FACT (vendor blog).** "Reorg‑aware aggregates: chart data (OHLC, candles, volume) … recompute when canonical history changes"; "Idempotent ingestion & webhook deduplication: payloads embed stable identifiers (`eventId`)" (https://www.codex.io/blog/blockchain-reorgs-application-data).
- **NOT FOUND:** internal storage or streaming technology. The Ashby board `jobs.ashbyhq.com/codex` belongs to a *different* Codex, a stablecoin payments company. That is a name collision; do not use it.
- **REC-INPUT.**
  - Make commitment a first-class subscription parameter (`preprocessed | processed | confirmed`) rather than a global setting.
  - Recompute candles on reorg rather than patching them.
  - Give every event a stable id for idempotent delivery.
  - Refresh expensive derived wallet state lazily with a cooldown rather than eagerly.

### 1.7 Moralis

- **FACT.** Streams sends "two webhook payloads per match". The Unconfirmed payload (`confirmed: false`) goes out on inclusion; the Confirmed one (`confirmed: true`) goes out "after the chain's reorg-safety threshold has passed and the same block has been re-fetched". "In rare cases the webhook with confirmed: true may come before the one with confirmed:false". Only confirmed records are billed (https://docs.moralis.com/streams/webhooks/webhook-payloads, as summarised by search).
- **REC-INPUT.** The same event can be delivered twice, once unconfirmed and once confirmed, and the consumer upserts on a stable id. The pattern is simple and maps directly onto our processed→confirmed flip.

### 1.8 Mobula

- **FACT.** "real-time onchain trading & wallet infra focusing on latency, coverage & consistency"; "+50 endpoints & +10 streams" (https://docs.mobula.io/introduction).
- **NOT FOUND:** architecture.

---

## 2. Blockchain data infrastructure with published architecture

### 2.1 StreamingFast Firehose / Substreams (The Graph)

- **Problem.** Fast, fork-aware, re-playable block streams and parallel backfill.
- **Ingestion.** Reader node → one-block files → merger → 100-block bundles; relayer for live blocks.
- **Durable boundary, FACT.** Merged blocks are "Binary files that use the dbin packing format to store a series of bstream block objects, serialized as protocol buffers", with up to 100 blocks per file. One-block files are transient. The `dstore` abstraction supports "local filesystems, Azure, Google Cloud, Amazon S3, and S3-compatible systems like MinIO and Ceph", and Ceph is recommended off-cloud (https://firehose.streamingfast.io/firehose/architecture/data-storage.md).
- **Reorg, FACT (proto).**
  - `enum ForkStep { STEP_NEW = 1; STEP_UNDO = 2; STEP_FINAL = 3; }`. STEP_FINAL means "Block is now final and can be committed (finality is chain specific…)".
  - `cursor`: "Controls where the stream of blocks will start which will be immediately after the Block pointed by this opaque cursor."
  - `final_blocks_only`: "you only receive blocks with STEP_FINAL".

  (https://raw.githubusercontent.com/streamingfast/proto/develop/sf/firehose/v2/firehose.proto)
- **FACT (Substreams).** "The user **must** persist the cursor". "If you commit cursors in the BlockUndoSignals, you don't need to mind about disconnections amid forks" (https://docs.substreams.dev/reference-material/core-concepts/reliability-guarantees.md).
- **INFERENCE.** The durable log is object storage, not a broker. The broker-like live tail is in-memory in the relayer. This is the same two-tier split as LaserStream (memory plus a finalized store) and Goldsky (lake plus WarpStream).

### 2.2 Coinbase ChainStorage, Chainsformer, ChainNode ("ChainStack")

- **Problem.** A single raw-block availability layer for many chains inside Coinbase, so that indexers can be rebuilt quickly.
- **Ingestion, FACT.** It is "inspired by the Change Data Capture paradigm … continuously replicates the changes (i.e. new blocks) on the blockchain, and acts like a distributed file system for the blockchain" (https://github.com/coinbase/chainstorage). It runs poller, streamer, backfiller, benchmarker and monitor workflows. "ChainStorage has a node failover system", with "Merkle hash validation, during data ingestion" (https://www.coinbase.com/blog/part-1-chainstorage-the-enterprise-blockchain-data-availability-layer, fetched via r.jina.ai because coinbase.com returns 403).
- **Durable boundary, FACT.** "Each block finds its home as a file object that can be stored in any blob storage, with key-value storage acting as the meta storage". The current implementation is S3 plus DynamoDB. "each block in ChainStorage contains all the artifacts, including transactions, logs, and traces."
- **Reorg, FACT.** Changes are logged "as a strictly ordered series of events marked by additions (+) or removals (-). Each event is tagged with a monotonically-increasing sequential number". "the canonical chain can be reassembled by grouping these events by height, and selecting the item with the highest sequence number from each cluster" (Part 1 blog). The README gives the sequence `+1, +2, +3, -3, -2, +2', +3'`. `irreversibleDistance` bounds polling to "latest − irreversibleDistance" (search summary of the SDK; not quoted from source).
- **Parser decoupling, FACT.** "We separate data ingestion from processing to preserve raw data, leaving more complex and error-prone tasks like parsing to later stages."
- **Scale, FACT.**
  - Part 1 blog: "Data Freshness: 1 to 2s"; "when we scaled to ~1000 blocks/second, data freshness has reduced to ~1s"; "you can rebuild the database of Etherscan within one hour or less."
  - README: "can serve up to 1,500 blocks per second".
  - The two figures differ (1,000 vs 1,500); cite both.
- **Chainsformer, FACT.** An "Apache Arrow Flight service built on top of ChainStorage as a stateless adaptor service", with a Spark connector, batch plus micro-batch streaming (https://raw.githubusercontent.com/coinbase/chainsformer/master/README.md).
- **Indexers, FACT (Part 3).**
  - ChainNode is Go plus Temporal workflows with "DynamoDB as its data sink".
  - The canonical indexer uses "DynamoDB is used for real-time queries. S3 handles large transactions and payloads. Delta Lake is utilized for data analytics".
  - Targets: "median latency of less than 10 milliseconds and a p99 latency of less than 100 milliseconds", "tens of thousands of requests per second".
  - Balances are stored per block with sequence numbers for reorg correctness.

  (https://www.coinbase.com/blog/part-3-from-block-to-apis-building-indexers-on-chainstack)
- **Solana carve-out, FACT.** "A Dedicated Architecture for Solana at Coinbase" says:
  - the 60-chain "one-size-fits-all" design ran at the "lowest common denominator"
  - sequential processing and RPC polling were bottlenecks
  - the new design combines "Geyser streams for finalized slot heights with parallel RPC calls to retrieve block data"
  - it writes "to [a] dedicated Kafka cluster", uses "High-water mark checkpoints"
  - results: 12× throughput, 8× spike absorption, 20% lower deposit latency

  (https://www.coinbase.com/blog/a-dedicated-architecture-for-solana-at-coinbase, via r.jina.ai)
- **INFERENCE.** Coinbase built a generic multi-chain raw-block layer and then *carved Solana out* because generic sequential semantics could not keep up. That is direct evidence that one abstraction for all chains fails at Solana's rate.
- **REC-INPUT.**
  - Model reorgs as an append-only +/- event log with a global sequence. The canonical view is "max seq per height", and consumers resume by sequence number.
  - Keep raw blocks in object storage and decouple parsing, so decoders can be re-run.
  - Give Solana its own lane rather than forcing it through the EVM-shaped abstraction.

### 2.3 Dune

- **FACT.** "Parquet files as the underlying storage format, with Delta Lake providing additional capabilities"; the engine is Trino. Tables are partitioned by block time, date or number, and pruned with min/max statistics (https://docs.dune.com/query-engine/dunesql-architecture). "Raw data typically arrives within minutes of on-chain finality"; "Curated datasets refresh hourly" (https://docs.dune.com/data-catalog/overview).
- **NOT FOUND:** a Dune move to Iceberg for internal storage. The brief's "Iceberg/Parquet" wording is **not substantiated**; the primary source says Delta Lake.

### 2.4 Allium

- **FACT.** "When a newly fetched block does not descend from the block we already hold at the previous height, that is a reorg". Allium walks back to the common ancestor and re-fetches. "Default" sources publish after confirmation depth; "Latest" sources "may include reorged data". Superseded records are "removed or replaced rather than left in place". Four consumer rules: store the hash, write idempotently, recompute derived state, and set confirmation depth by exposure (https://docs.allium.so/guides/reorgs.md).
- **FACT, finality table** (https://docs.allium.so/guides/finality.md):

  | Chain | Confirmations | Wait |
  |---|---|---|
  | Ethereum | 12 | ~2.4 min |
  | Base | 15 | ~30 s |
  | Arbitrum | 300 | ~1.3 min |
  | BSC | 15 | ~7 s |
  | Polygon | 50 | ~1.2 min |
  | Avalanche | 2 | ~2 s |
  | Tron | 10 | ~30 s |
  | Monad | 2 | <1 s |
  | Solana | 1 slot | <1 s, "Ingested at `confirmed` commitment" |
  | Sui | 0 | deterministic |

  Hyperliquid and Robinhood are not listed.

### 2.5 Goldsky (Mirror → Turbo)

- **FACT (2026).** Turbo's engine is DataFusion over Arrow RecordBatches. History is read from "our ClickHouse data lake via fast-scan, then flip to WarpStream once the pipeline catches up to the chain tip". Backfill ran at ~50 K rows/s over Kafka/Avro, ~350 K with a bloom filter and ~600 K with partition-based pagination. 10 B Base trace rows take 4.6 h instead of 55 h. Jeff Ling (CTO), 2026-05-27 (https://goldsky.com/blog/making-historical-blockchain-backfills-faster).
- **FACT.** Delivery is "at-least-once" with two-phase checkpointing: sinks commit first, then sources commit their read positions. Postgres, ClickHouse and MySQL sinks upsert on `primary_key`. Kafka, webhook and SQS consumers must dedupe themselves (https://docs.goldsky.com/turbo-pipelines/delivery-guarantees).
- **FACT (changelog model).** "whenever a reorg happens, we just need to re-emit all data for a block that's no longer valid with a DELETE marker" (https://goldsky.com/blog/changelogs-streams-blockchain-data).
- **FACT (2023 state).** Redpanda with "one [topic] for each data type" per chain, plus Flink and ClickHouse `ReplacingMergeTree`, at "500k events/sec" insertion and "potentially thousands of ClickHouse clusters" (https://clickhouse.com/blog/clickhouse-redpanda-architecture-with-goldsky, 2023-12-20).
- **INFERENCE.**
  - Goldsky replaced a self-run Redpanda with WarpStream, a Kafka-compatible broker on object storage.
  - It made ClickHouse the history lake, so the broker only carries the tip.
  - It found that per-message Avro decode was the backfill bottleneck, and that columnar Arrow batches straight from ClickHouse beat replaying the log by 12×.
- **REC-INPUT.**
  - Do not size the broker for backfill. Backfill from the analytical store or from object storage in columnar batches, and use the broker only for the live tip.

### 2.6 SQD (Subsquid), Envio HyperSync, Bitquery, Blockscout, Flipside, Chainbase, Token Terminal

- **SQD.**
  - FACT: "Use `/finalized-stream` for production-safe ingestion that automatically handles chain reorganizations". Reorgs are signalled "with a 409"; "140+ networks" (https://docs.sqd.dev/en/portal/overview, docs index).
  - The Parquet-workers architecture is carried from the prior report and was **not re-fetched** this session.
- **Envio HyperSync.**
  - FACT: "up to 1000x faster than traditional RPC methods". The current overview page covers "EVM chains and Fuel", and the Solana beta is not mentioned there (https://docs.envio.dev/docs/HyperSync/overview).
  - The prior "Up to 2000x" figure appears on the same page as a per-example figure (Arbitrum sparse scan ~2000×), not as the headline.
- **Bitquery.**
  - FACT: Kafka proto streams "Messages are retained for **4 hours**", "may have duplicates", "not guaranteed that the message will come in sequence", and the message key is the slot (Solana) or block hash (EVM). Brokers are `rpk0/1/2.bitquery.io`, and the concepts page does not address reorgs (https://docs.bitquery.io/docs/streams/kafka-streaming-concepts/).
  - FACT: Solana topics are `solana.transactions.proto`, `solana.tokens.proto`, `solana.dextrades.proto` and `solana.perpetual.proto`, and amounts carry `…InUSD` fields (https://docs.bitquery.io/docs/streams/protobuf/chains/Solana-protobuf/).
  - FACT (older talk): ClickHouse with a GraphQL "Cubes" layer over "40 blockchains", "100 base tables + aggregates" (https://www.slideshare.net/slideshow/bitquery-graphql-for-analytics-on-clickhouse/239733651).
  - INFERENCE: the `rpk` hostnames are Redpanda's CLI name, which suggests Redpanda brokers. Not stated by Bitquery.
- **Blockscout.**
  - FACT: "Realtime: Imports new block data from the head of the chain"; "Catchup: Imports data down the chain (starting from the head and moving backwards)". Secondary fetchers handle internal transactions, token balances, bytecode and rewards; Postgres is the store (https://docs.blockscout.com/setup/information-and-settings/indexer-architecture-overview).
  - Robinhood Chain's official explorer is `robinhoodchain.blockscout.com` (https://docs.robinhood.com/chain/connecting).
- **Flipside.**
  - FACT: data is delivered as Snowflake data shares across "30+ networks", streamed "in near real-time from Flipside's node network" (https://docs.flipsidecrypto.xyz/snowflake-data-shares/overview, as summarised by search).
  - NOT FOUND: internal architecture.
- **Chainbase, Token Terminal:** **NOT FOUND.** No primary architecture material surfaced.

### 2.7 Nansen

- **FACT.** "100+ terabytes of compressed data", migrated from BigQuery to ClickHouse Cloud on GCP. It moved from hourly batch to real-time materialized views, evaluated AlloyDB and Druid, and cites "orders of magnitude" cost reduction. Published 2024-10-02 (https://clickhouse.com/blog/unlocking-the-power-of-onchain-analytics-how-nansen-transformed-their-data-infrastructure-with-clickhouse-cloud).

### 2.8 CryptoHouse (ClickHouse + Goldsky)

- **FACT (launch blog, 2024-08-07).**
  - Solana `transactions` 79.34 TiB compressed / 468.91 TiB raw; non-voting 17.89 / 162.20 TiB.
  - "6000 rows per second" live and "500k rows/second" backfill.
  - `ReplacingMergeTree` handles at-least-once delivery.
  - Quotas: 10 B rows scanned, 60 s, 60 queries/hour.
  - A materialized view cut a 2.12 B-row, 1.78 s query to 0.007 s.

  (https://clickhouse.com/blog/announcing-cryptohouse-free-blockchain-analytics)
- **FACT `[measured]` 2026-09-14** (`system.tables` on `crypto-clickhouse.clickhouse.com`, user `crypto`):

  | Table | Rows | Compressed |
  |---|---|---|
  | `solana.transactions` | 581.6 B | 166.06 TiB |
  | `solana.transactions_non_voting` | 125.7 B | 65.83 TiB |
  | `solana.instructions` | 1.346 T | 122.52 TiB |
  | `solana.token_transfers` | 218.6 B | 12.16 TiB |
  | `solana.accounts` | 16.9 B | 1.26 TiB |
  | `base.traces` | 165.4 B | 11.13 TiB |
  | `base.logs` | 28.4 B | 1.53 TiB |
  | `base.transactions` | 7.50 B | 1.26 TiB |
  | `ethereum.logs` | 6.7 B | 319 GiB |

  The Solana dataset's latest block was 2026-09-14 06:52 UTC, about 1.5 h behind wall clock when queried.
- **INFERENCE.** Solana raw history in ClickHouse is about 166 TiB for all transactions, or about 66 TiB non-vote, after compression. Keeping only decoded trade facts is orders of magnitude smaller. Base *logs* compress to about 54 bytes per row (1.53 TiB / 28.4 B).

### 2.9 Helius (Solana)

- **LaserStream, FACT.**
  - Replay: "up to ~24 hours (~216,000 slots)". "LaserStream keeps roughly the last ~20 minutes of slots in memory; anything older is served from a historical store that holds finalized blocks only". Older replays have no forked or dropped slots and no intra-slot account updates. The error is "Operation was attempted past the valid range" (https://www.helius.dev/docs/laserstream/historical-replay).
  - Delivery: "Geyser does **not** send explicit rollback notifications for forked-away updates". "All **processed** messages are emitted in ascending slot order unless there is a fork". Confirmed and finalized messages are in order. Processed ~400 ms, confirmed "A few seconds", finalized "~12-15 seconds". Helius connects "to multiple Solana nodes simultaneously and deduplicating" (https://www.helius.dev/docs/laserstream/delivery-guarantees).
  - The same page says "exactly one time", while the overview says "at-least-once" (https://www.helius.dev/docs/laserstream). The inconsistency is confirmed.
  - Regions: 9 mainnet endpoints (`ewr`, `pitt`, `slc`, `lax`, `lon`, `ams`, `fra`, `tyo`, `sgp`) (https://www.helius.dev/docs/laserstream/grpc). The launch blog listed 7 (https://www.helius.dev/blog/introducing-laserstream), so regions were added.
  - Shreds are "approximately 1.2 KB". The LaserStream JS client does "1.3 GB/s" versus Yellowstone JS at "30 MB/s" (https://www.helius.dev/blog/solana-shreds).
- **Archive, FACT.** See headline 2 (https://www.helius.dev/blog/migrating-from-clickhouse-to-rocksdb).
  - Two RocksDB column families map signature → location and slot → block. The history is presorted and bulk-loaded into the bottom level, with WAL disabled because the data is "rebuildable". Signatures are uncompressed and blocks are zstd-compressed. It uses direct I/O, HyperClockCache and io_uring.
  - Scale: "500 billion transactions", "~1.3 trillion row account-to-transaction indexes", "150 Gbit/s of `getBlock` traffic for five to six hours".
  - The getTransactionsForAddress launch post says p99 went from ~3 s to under 300 ms (https://www.helius.dev/blog/introducing-gettransactionsforaddress).
- **INFERENCE.**
  - Hot, warm and cold tiers behind a router is the real-world shape: memory for minutes, a row store for weeks, then a history store.
  - ClickHouse is the wrong engine for random-key point lookups such as signature → tx or address → recent txs, and the right one for scans and aggregates.
- **REC-INPUT.**
  - Do not serve "wallet tx history" or "tx by signature" from ClickHouse at scale. Use a KV/LSM index (RocksDB, Scylla-class) or bound the lookup by `(chain, token/wallet, time)` ordering keys.
  - Keep ClickHouse for candles, aggregates and scans.

### 2.10 Triton One (Old Faithful, Dragon's Mouth, Fumarole)

- **Old Faithful, FACT.**
  - It is "a collection of tooling that can produce Content Addressable Archives (CAR's) from RocksDB archives". Archives can be served from "disk, a CEPH cluster, S3 or alternative compatible object storage services, HTTP (CDN)", or via IPFS or Filecoin, with a full copy at `files.old-faithful.net` (Amsterdam) (https://docs.old-faithful.net/).
  - Indexes: slot-to-cid, sig-to-cid, cid-to-offset-and-size, sig-exists, slot-to-blocktime and gsfa (address → signatures). It serves JSON-RPC and gRPC `getBlock`, `getTransaction` and `getSignaturesForAddress` (https://github.com/rpcpool/yellowstone-faithful).
  - "The Solana ledger has only been available via Google Big Table requests. This has large cost implications".
- **Old Faithful sizes, FACT.** "~500 gb per epoch" (https://blog.triton.one/old-faithful-and-the-x402-hackathon/).
  - **Correction of a search-summary error:** that blog's "12 epochs per hour … 6 TB per hour" is a *download* throughput example, not ledger growth. Solana epochs are 432,000 slots, about 1.5–2 days.
  - A ~250 TB total comes from an older talk summarised on solanacompass (secondary, undated).
- **Dragon's Mouth, FACT.** It is Geyser-fed gRPC. `from_slot` replay "only covers the server's retained replay window", discoverable via `SubscribeReplayInfo`. Compressed cuckoo filters shrink a 2 M-account filter from ~64 MB to ~3 MB. Light Protocol ZK Compression is excluded because each update is a "~10MB blob, resulting in several gigabits per second" (https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions).
- **Fumarole, FACT.**
  - "Data is retained for a rolling 4-day window"; "aggregates data from multiple Solana nodes into a single, consistent timeline"; "Every subscriber gets a server-side cursor"; "Each block is buffered in its entirety before being committed to storage", "at-least-once delivery". 99% of blocks are visible within 410 ms. It left beta on 2026-06-01 at $0.08/GB (https://blog.triton.one/yellowstone-fumarole-persistent-solana-streams-built-for-completeness-2/).
  - It runs as "independent regional clusters" (Amsterdam, New York), and slot offsets "do not replicate across regions" (https://docs.triton.one/project-yellowstone/fumarole).
- **Shred racing, FACT.** DoubleZero Edge covers "14 independent operators spanning 30+ metro areas". "multicast delivery over DoubleZero Edge wins roughly 90% of the time", and Triton races four shred sources (https://blog.triton.one/rethinking-the-network-beneath-the-blockchain/, 2026-05-20). DoubleZero Edge launched with 350 publishers and Jito, Temporal and Triton as participants, claiming a 6 ms average advantage (https://www.theblock.co/news/business/2026-04-16-doublezero-rolls-out-edge-a-low-latency-onchain-data-delivery-service-on-its-global-fiber-depin-infrastructure-397715).
- **REC-INPUT.**
  - A consumer-group-with-server-side-cursor product (Fumarole) now exists for Solana, with 4-day retention. It is an alternative to building our own durable log in front of LaserStream's 20-minute fork-faithful window.
  - Cursors are region-local, so failover has to replay from a slot rather than resume a cursor.

### 2.11 Jito, Geyser, Metaplex DAS, Solana BigTable

- **Jito ShredStream, FACT.** It was sunset on 2026-09-05 with a pointer to DoubleZero Edge. It had 8 regions (Amsterdam, Dublin, Frankfurt, London, New York, Salt Lake City, Singapore, Tokyo), with a maximum of 2 per user (https://docs.jito.wtf/lowlatencytxnfeed/).
- **Geyser, FACT.** Callbacks are `update_account` (with `is_startup` for snapshot accounts), `notify_transaction`, `update_slot_status`, `notify_block_metadata` and `notify_end_of_startup`. "Starting with Agave 3.0, transaction notifications are sent before SlotStatus::Processed." Plugins must not block, so persistence has to be asynchronous (https://docs.anza.xyz/validator/geyser).
- **Metaplex DAS reference indexer, FACT.** It uses the Plerkle Geyser plugin, then "A Redis Cluster (Stream Optimized)", then an ingester with BlockBuster parsers, then Postgres. A backfiller repairs gaps in Bubblegum trees (https://github.com/metaplex-foundation/digital-asset-rpc-infrastructure).
- **Solana BigTable, FACT (search summary of Solana docs).** A default RPC node keeps about 2 epochs, and long-term history goes to Google Bigtable via `--enable-bigtable-ledger-upload` / `--enable-rpc-bigtable-ledger-storage` (https://github.com/solana-labs/solana-bigtable). The implemented-proposal page now redirects to the Anza docs root and was **not re-read**.

### 2.12 EVM infrastructure

- **reth ExEx, FACT.** "post-execution hooks for building real-time, high performance and zero-operations off-chain infrastructure on top of Reth". Notifications are `ChainCommitted`, `ChainReorged` (old and new chain) and `ChainReverted`. `FinishedHeight` provides backpressure and pruning. A Reth-colocated indexer showed "1-2 orders of magnitude improvement" versus JSON-RPC (https://www.paradigm.xyz/2024/05/reth-exex).
- **cryo, FACT.** It extracts "to parquet, csv, json, or a python dataframe"; 40+ datasets; files chunked by block range, default 1000 blocks; "default settings will slam a node too hard for use with 3rd party RPC providers" (https://github.com/paradigmxyz/cryo).
- **Alchemy, FACT.**
  - "When a chain reorganization occurs, logs that are part of blocks on the old chain will be emitted again with the property removed set to `true`." "If `removed` is not included in the response payload then the logs are still a part of the canonical chain." (https://www.alchemy.com/docs/reference/logs, re-verified)
  - Supernode uses an explicit consistency layer, "Vox Nodi", so the API behaves like a single node. Plain load balancing gives different nodes different "latest blocks" (https://www.alchemy.com/blog/data-accuracy).
- **QuickNode Streams, FACT (re-verified).** A reorg is "detected when a new block's parent hash does not match the hash of the previous block that was streamed". Controls are `fix_block_reorgs` and `keep_distance_from_tip`; metadata carries `reorgs` and `blocks_reorged`. Webhooks overwrite when `batch_start_range` is non-sequential. No Solana coverage (https://www.quicknode.com/docs/streams/reorg-handling).
- **Chainlink Data Streams, FACT.** "an active-active multi-site deployment … operating multiple active sites in parallel", "a global load balancer", "automated and transparent failovers"; "WebSockets experience a reconnect" and "failed REST requests must be retried"; "sub-second data latency" (https://docs.chain.link/data-streams/architecture).
- **Uniswap Labs, FACT.** The routing API deploys to AWS via CDK, wraps `@uniswap/smart-order-router`, and takes pool data via a subgraph `GQL_URL` (https://github.com/Uniswap/routing-api). **NOT FOUND:** a Uniswap internal indexing architecture post.
- **Arbitrum sequencer feed, FACT.**
  - The `BroadcastMessage` carries `messages[]`, each with `sequenceNumber`, `message` (with `l2Msg`), `signature` and optional `blockMetadata`. `ParseL2Transactions` decodes it. The L2 block is genesis + `sequenceNumber` (Arbitrum One genesis is 22207817). The header `blockNumber` is the L1 block (https://docs.arbitrum.io/run-arbitrum-node/sequencer/read-sequencer-feed).
  - Soft finality depends on the sequencer being honest and live. Delayed-inbox messages enter the feed only after they are final on L1, which "mitigat[es] reorg risks" (https://docs.arbitrum.io/how-arbitrum-works/deep-dives/sequencer).
- **Base, FACT.**
  - Flashblocks run at ~200 ms with "Under 0.001% Probability of a Reorg". L2 blocks run at ~2 s with "Near 0%". L1 batch posting takes ~2 min, and L1 finality ~20 min. "Only a single Base L2 block has ever reorged, representing .0000003% of transactions" (https://docs.base.org/base-chain/network-information/transaction-finality).
  - Public Base RPC is "HTTP only" (https://docs.base.org/base-chain/flashblocks/app-integration).
  - The Flashblocks stack is rollup-boost, op-rbuilder, a "Websocket proxy … broadcast layer such that many consumers can read the Flashblocks stream without DoS-ing the builder", and node-reth. The tail-flashblock reorg rate fell "from 0.2% to effectively 0" (https://blog.base.dev/flashblocks-deep-dive).

### 2.13 Robinhood Chain (verified)

- **Stack, FACT.**
  - "built on Arbitrum Dedicated Blockchains"; ETH gas; "first-come, first-served sequencing … no transaction can bypass others by paying higher fees"; ERC-4337 (https://docs.robinhood.com/chain/).
  - L2BEAT: "an Arbitrum Orbit Layer 2 operated by Robinhood". "All of the data needed for proof construction is published on Ethereum L1" (DA onchain, blobs or calldata). "Fraud proof system is fully deployed but is not yet permissionless as it requires Validators to be whitelisted" (BoLD). "6d 8h challenge period". "not even a Stage 0 project". Mainnet 2026-07-01, public testnet 2026-02-10. ArbOS `wasmModuleRoot v61` (https://l2beat.com/layer2s/projects/robinhood).
- **Endpoints, FACT.**
  - Chain id 4663 (testnet 46630).
  - Public RPC `https://rpc.mainnet.chain.robinhood.com` ("rate-limited and not recommended for production use"); Alchemy is the recommended provider.
  - Feed `wss://feed.mainnet.chain.robinhood.com`; sequencer `https://sequencer.mainnet.chain.robinhood.com`; explorer `robinhoodchain.blockscout.com` (https://docs.robinhood.com/chain/connecting).
  - Status page: `status.robinhoodchain.offchain.io`.
- **Semantics, FACT.** `block.number` returns an L1 estimate; use `ArbSys.arbBlockNumber()`. `blockhash(n)` is reliable only for recent blocks. Finality is soft from the sequencer, then hard once posted to Ethereum (https://docs.robinhood.com/chain/differences-from-ethereum/).
- **Block time.** The docs do **not** state one. The Arbitrum launch blog says only "configurable block times and preconfirmations" and "100ms latency" (https://blog.arbitrum.io/robinhood-chain-mainnet/).
- **`[measured]`, 2026-09-14:**
  - Average block time is 0.1015 s over both the last 10,000 blocks and the last 24 h, about 851 K blocks/day.
  - 200 sampled blocks averaged 14.7 tx/block (median 11), about 12.5 M tx/day or about 145 tx/s, including one ArbOS internal tx per block (about 851 K/day).
  - Receipts show 4.63 logs/tx, 76 logs/block, about 750 logs/s.
  - The sequencer feed ran at 10.28 msg/s, 120 KB/s of JSON, seq span 617 in 60 s, p50 gap 98 ms, p99 287 ms.
  - On connect the feed replays a backlog (first 30 s at about 25 msg/s).
- **Unsubstantiated.** The secondary claim that Robinhood Chain runs "Rust-based Reth for execution" (eco.com support article) has **no primary support**. Nitro uses a Geth-based execution engine per Arbitrum docs, so treat it as wrong unless Robinhood states otherwise.
- **REC-INPUT.**
  - At 10 blocks/s, Robinhood produces blocks faster than Solana (about 3.2 slots/s today). Per-block processing overhead such as RPC round-trips per block will not scale.
  - Prefer the sequencer feed, or a local feed relay, plus a batched `eth_getBlockReceipts` backfill. Store `arbBlockNumber`, the block hash and `sequenceNumber`.
  - Treat feed messages as soft (processed) and blocks posted to L1 as confirmed/final.

### 2.14 Market-data comparables

- **Chainlink Data Streams:** see 2.12. It is the only primary source here that documents an active-active multi-site design with client reconnect semantics.
- **Hyperliquid, FACT.** HyperBFT (HotStuff variant) latency is "median 0.2 seconds and 99th percentile 0.9 seconds", at "approximately 200k orders/sec" (https://hyperliquid.gitbook.io/hyperliquid-docs/hypercore/overview). HyperEVM "Fast block duration is set to 1 seconds with a 3M gas limit"; "Slow block duration is set to 1 minute with a 30M gas limit" (https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/hyperevm/dual-block-architecture.md).
- **Pyth Pro (ex-Lazer), Kaiko, Amberdata:** not researched to primary depth this session. The Pyth docs page only confirms "Pyth Pro was previously known as Pyth Lazer" (https://docs.pyth.network/lazer).

---

## 3. Patterns that recur across serious platforms, and why

1. **Raw blocks go to object storage; the broker carries only the tip.**
   - Examples: Firehose (dbin merged blocks in S3/GCS/Azure/Ceph), Coinbase ChainStorage (S3 + DynamoDB), Old Faithful (CAR files on S3/Ceph/HTTP/IPFS), Goldsky (ClickHouse lake + WarpStream tip), LaserStream (20-min memory + finalized store).
   - *Why:* replay and backfill must not depend on broker retention, and columnar or bundled reads are far faster than per-message decode (Goldsky: 12×).
   - REC-INPUT: size the bus for live throughput only and backfill from the store.
2. **Reorgs are an append-only correction stream with a sequence or cursor, never an in-place overwrite that consumers cannot see.**
   - Mechanisms: Coinbase's +/- events with a monotonic sequence ("highest sequence number" per height), Firehose NEW/UNDO/FINAL plus opaque cursors, Goldsky's DELETE-marker changelog, Alchemy `removed:true`, Moralis's confirmed:false then confirmed:true, reth `ChainReorged`, QuickNode re-streamed ranges.
   - *Why:* downstream sinks are heterogeneous, and only a sequenced correction stream lets each one converge.
   - The exception is Allium's realtime APIs ("removed or replaced", no retraction message), which works because Allium owns the sink.
3. **Commitment is exposed as a tier, not hidden.**
   - Examples: Codex (`Preprocessed / Processed / Confirmed`), Allium (Default / Latest), Base (Flashblock / L2 block / L1 batch / L1 final), Helius (processed / confirmed / finalized with different replay semantics), Moralis (two deliveries).
   - *Why:* trading UIs want the earliest signal, while PnL and storage want the confirmed view. Both can be served from one pipeline if the tier is part of the event key.
4. **At-least-once plus idempotent sinks; exactly-once is marketing.**
   - Goldsky: "does not provide exactly-once"; Bitquery: "may have duplicates"; Fumarole and CryptoHouse use `ReplacingMergeTree`; Helius docs contradict themselves.
   - *Why:* two-phase commits across heterogeneous sinks are infeasible at these rates.
   - REC-INPUT: stable event ids (`chain, block_hash|slot, tx_idx, log_idx`), ClickHouse dedup tokens, upserts.
5. **Multiple upstream nodes with dedup, and racing for latency.**
   - Examples: LaserStream (multiple nodes per server, deduplicated), Fumarole (multi-node timeline), Triton racing 4 shred sources, Alchemy Vox Nodi consistency voting, ChainStorage node failover plus Merkle validation, Axiom's browser racing 5 transaction relays.
   - *Why:* a single node is both a latency and a correctness risk. Different nodes disagree about the head.
6. **Hot, warm and cold serving tiers behind a router, with engine choice set by access pattern.**
   - Helius: memory, Postgres, ClickHouse, then RocksDB for point lookups. Coinbase: DynamoDB (real time), S3 (payloads), Delta Lake (analytics). Nansen and CryptoHouse: ClickHouse materialized views for aggregates.
   - *Why:* random-key lookups (signature, address history) and scans/aggregates need different storage layouts.
7. **Solana gets a dedicated lane.**
   - Coinbase carved Solana out of its 60-chain generic system. Codex's `Preprocessed` is Solana-only. SQD, QuickNode, Bitquery and Dune write EVM-shaped reorg docs, and only Allium, Helius and Triton state Solana semantics.
   - *Why:* 3–5 slots/s, shred-level pre-execution data, no explicit rollbacks at processed commitment, and imminent protocol changes (200 ms slots, Alpenglow).
8. **Per-chain fleets are normal at terminals; chain-agnostic pipelines are normal at data vendors.**
   - Axiom's DNS shows fleets copied per chain. Goldsky, Allium, Bitquery and ChainStorage use one schema family per VM class.
   - INFERENCE: terminals optimise time-to-market per chain, while vendors optimise marginal chain cost. Our goal of making a chain an instance of a platform matches the vendors.
9. **Multi-region means region-local stateful clusters plus client-side failover, not cross-region consensus.**
   - Examples: Fumarole ("independent regional clusters", cursors do not replicate), LaserStream (9 regions, replay by slot), Chainlink (active-active sites behind a global LB, clients reconnect), Axiom (9 user-selectable WS regions).
   - *Why:* cross-region consensus costs latency. Slot or sequence replay makes regions interchangeable without shared state.

---

## 4. Chain throughput table

All `[measured]` rows were taken on 2026-09-14 between 08:30 and 08:50 UTC.

- **Block time** is the average over the last 24 h, from block timestamps.
- **tx/day** is the mean tx per block across 200 random blocks in the last 24 h, times blocks per day. It includes system transactions: ArbOS internal txs on Arbitrum and Robinhood, OP deposit txs on Base, and Solana votes where noted.
- **Logs/tx** comes from `eth_getBlockReceipts` on 20 sampled blocks.
- These are single-day snapshots. Expect ±30% day-to-day variation (compare the Solana daily series below).

| Chain | Block/slot time | Blocks/day | tx/day | tx/s | Logs per tx | Logs/s | Finality / reorg model (source) |
|---|---|---|---|---|---|---|---|
| **Solana** | **~316 ms** `[measured]`: 216 K slots in 68,193 s; ~361 ms over the prior ~60 days. Target moving 400→200 ms (SIMD-0525) | ~273 K slots | Total **~3,414 tx/s** (1 h RPC sample); daily 283–356 M. Non-vote **~1,276 tx/s** (1 h, Mon 08:30 UTC); daily 99–172 M (1,148–1,991 /s), 2026-09-05..13 via CryptoHouse | votes ~63% of all tx | n/a | n/a | processed ~400 ms, confirmed "a few seconds", finalized ~12–15 s (Helius); finalized = "31+ confirmed blocks" (https://docs.anza.xyz/consensus/commitments); skip rate 0.06% this epoch `[measured]`; Alpenglow ~150 ms target, votes leave the ledger (https://solana.com/upgrades/alpenglow) |
| **Solana DEX-program txs** | — | — | Tx touching PumpSwap-AMM `pAMMBay…` 27.6 M/day (319/s), Meteora DAMM v2 `cpamd…` 7.4 M, Meteora DLMM `LBUZ…` 5.9 M, Jupiter `JUP6…` 5.5 M, pump.fun `6EF8…` 5.3 M, Raydium CLMM 3.9 M, Orca Whirlpool 2.7 M, Raydium CPMM 2.6 M, Raydium AMM v4 2.2 M; 2026-09-12, `solana.tx_signature_by_day_per_program` `[measured]` | **~500–700 tx/s** touching major DEX/launchpad programs (INFERENCE: overlapping sums; program-id→name mapping is my labelling; prop-AMMs such as `Tess…`, `9H6tua…`, `BiSoNH…` add ~50/s each) | — | — | trades per tx > 1 for aggregator routes; **not a primary DEX-trades/s figure** |
| **Robinhood Chain** (Orbit L2, id 4663) | **101.5 ms** `[measured]` | ~851 K | ~12.5 M | ~145 (L2BEAT 121.65 UOPS) | 4.63 | ~750 | soft via FCFS sequencer feed; DA on Ethereum; BoLD whitelisted, 6d 8h challenge (L2BEAT) |
| **Base** (OP Stack) | 2.0 s blocks; ~200 ms Flashblocks (docs) | 43,200 | ~7.9 M (Blockscout `transactions_today` 7.46 M) | ~91 (L2BEAT 90.18 UOPS) | 3.42 | ~310 | Flashblock <0.001% reorg; L2 block ~2 s "near 0%"; L1 batch ~2 min; L1 final ~20 min (docs.base.org) |
| **BSC** | 0.450 s `[measured]`; Fermi / BEP-619 0.45 s since 2026-01-14 (https://docs.bnbchain.org/announce/fermi-bsc/) | ~191,900 | ~14.1 M | ~163 | 6.35 | ~1,120 | fast finality ~1.125 s (secondary: BEP-590 summary); Allium waits 15 blocks (~7 s) |
| **Arbitrum One** | 0.253 s | ~341 K | ~1.6 M (Blockscout 1.44 M) | ~18 (L2BEAT 12.87 UOPS) | 3.29 | ~83 | soft via sequencer; L1 posting then BoLD; Allium 300 blocks (~1.3 min) |
| **Ethereum** | 12.03 s | 7,183 | ~1.57 M | ~18 (L2BEAT 17.44 UOPS) | 4.14 | ~72 | finality 2 epochs / 64 blocks ≈ 12.8 min (docs.base.org stage 4 wording); Allium 12 blocks |
| **Polygon PoS** | 1.5 s | 57,600 | ~5.0 M | ~58 (L2BEAT 61.83 UOPS) | 10.9 | ~640 | Heimdall v2 milestones: "finality … 2 to 5 seconds", "no reorgs beyond two blocks" (https://docs.polygon.technology/pos/concepts/finality/finality, via search summary); Allium 50 blocks |
| **Monad** | 0.305 s `[measured]`; docs "300 ms" | ~284 K | ~5.5 M | ~63 | 6.84 | ~433 | "2 slots (600 ms)" full, "1 slot (300 ms)" speculative (https://docs.monad.xyz/monad-arch/consensus/monad-bft) |
| **TRON** | 3.0 s | 28,791 | ~10.8 M | ~125 | 0.20 (mostly TRX/TRC-20 transfers without logs via JSON-RPC shim) | ~23 | Allium 10 blocks (~30 s) |
| **Sui** | ~221 ms/checkpoint `[measured]`: 345,600 checkpoints in 76,496 s | ~391 K checkpoints | ~7.8 M (networkTotalTransactions delta) | ~91 | n/a | n/a | deterministic finality on commit (Allium: 0) |
| **Avalanche C** | 1.05 s | ~82 K | ~0.59 M | ~7 | 22.7 (few, heavy txs) | ~109 | Allium 2 blocks (~2 s) |
| **HyperEVM** | 0.98 s small blocks ("1 seconds", 3M gas); 1 min big blocks (30M gas) | ~87.8 K | ~0.33 M | ~4 | 4.55 | ~19 | HyperBFT median 0.2 s / p99 0.9 s (HyperCore docs) |
| **Hyperliquid HyperCore** | — | — | — | "approximately 200k orders/sec" capacity (docs) | — | — | HyperBFT |
| **Sonic** | 1.79 s | ~48 K | ~0.11 M | ~1.2 | 3.6 | ~4 | not researched |

**Capacity-modelling notes.**

- **INFERENCE: Solana dominates by an order of magnitude.** At ~1.3–2.0 K non-vote tx/s, Solana alone exceeds all measured EVM chains combined (~700 tx/s). BSC is the heaviest EVM chain by logs, at ~1,100 logs/s; Robinhood is second at ~750 logs/s.
- **INFERENCE: after 200 ms slots and Alpenglow, Solana slot and event rate roughly doubles while the ledger loses votes.** Slot rate goes to ~5 slots/s. Non-vote volume will not change mechanically, but per-slot fan-out overhead (slot status, block meta, markers) roughly doubles, and everything keyed on "vote tx" (62.6% of tx today) changes shape.
- **FACT:** Helius's full Solana archive index ingest is "~10MB/s". CryptoHouse Solana `transactions` is 166 TiB for ~581.6 B rows, about 307 bytes/row compressed.
- **Raw data:** chainprobe outputs are in scratchpad `probe2.out` / `solperf.json`.

---

## 5. Prior research (2026-09-12): confirmed, corrected, unsubstantiated

### Confirmed (re-fetched or re-observed this session)

- Axiom: `uWebSockets/20`, the `cluster-gcp-*` regions, the "Welcome to the main Axiom WebSocket server!" banner, `tx.axiomext.net` on EC2 ap-southeast-1 with nginx/1.28.0 and no CDN, 153 CT names, per-chain fleets including `robinhood`, and no wildcard DNS.
- GMGN: chain list, the "multi-region deployment … under 0.3 seconds" claim, the Cloudflare quote, and the Envoy header.
- LaserStream: ~24 h / ~216 K slot replay, ~20-minute in-memory fork-true window, finalized-only history, no rollback notifications, 9 regional endpoints, and the exactly-once vs at-least-once doc inconsistency.
- Firehose / Substreams: 100-block dbin merged files, dstore backends, Ceph recommendation, `STEP_NEW/UNDO/FINAL`, opaque cursors, `final_blocks_only`.
- Goldsky Turbo: at-least-once, two-phase checkpoint, reorg walkback.
- Allium: parent-hash walkback, Default/Latest tiers, the four rules, and the finality table (Solana at `confirmed`, 1 slot; Ethereum 12; Base 15; Arbitrum 300).
- Nansen: >100 TB, from BigQuery, evaluated AlloyDB and Druid.
- CryptoHouse: 79.34 TiB, 6 K rows/s, 500 K rows/s (launch figures; today's are much larger, see 2.8).
- QuickNode Streams reorg mechanics; Alchemy tri-state `removed`.
- Bitquery: 4-hour retention (on the Kafka concepts page), duplicates, no ordering guarantee, slot/hash partition key, no reorg section.
- Dune: Parquet + Delta Lake + Trino.
- Robinhood Chain: id 4663, FCFS sequencer, sequencer feed URL.
- Trojan: Bun/TypeScript and Postgres/ClickHouse from job posts, including a Backend Engineer EVM role.

### Corrected

1. **"No trading terminal publishes anything about its data stores" / "Axiom job descriptions are login-gated".** Wrong as of 2026-09. Axiom's BuiltIn Austin posting names Postgres, Redis, Kafka and ClickHouse, Geyser/gRPC ingest, Kafka/Redpanda and WebSocket fan-out.
2. **"Goldsky: Redpanda + Flink internally at up to 500 k events/s"** (external-research §2). That is the **Dec-2023** ClickHouse blog. The **2026** architecture per Goldsky's CTO is Turbo on DataFusion, with a ClickHouse data lake for history and WarpStream for the tip.
3. **"Robinhood Chain: block time / finality / DA undocumented".**
   - DA is documented by L2BEAT: onchain on Ethereum, BoLD with whitelisted validators, 6d 8h challenge period, not Stage 0.
   - Block time is still undocumented by Robinhood but measured at **101.5 ms**.
   - Finality model per Robinhood docs: soft from the sequencer, hard once posted to Ethereum.
4. **"HyperEVM numbers unavailable".** Docs give 1 s / 3 M gas small blocks and 1 min / 30 M gas big blocks, and ~0.98 s was measured.
5. **Solana capacity reference "~1.3–3.8 k non-vote TPS, 317 ms blocks".** Measured non-vote rate is ~1.1–2.0 K/s daily and total ~3.4 K/s. The 3.8 K upper figure matches *total including votes*, not non-vote. The ~316 ms slot time is confirmed, but the cause is SIMD-0525's in-flight slot-time reduction (target 200 ms), so it is **not stable** for capacity modelling.
6. **"Jito … 8 mainnet block-engine regions"** is still true for the block engine, but **Jito ShredStream no longer exists** (sunset 2026-09-05). Any design relying on it must move to DoubleZero Edge, LaserStream or Triton.
7. **"LaserStream is deployed across 9 regions".** Current docs list 9 endpoints, but the launch blog said 7. Quote "9 endpoints (per current docs)".
8. **Envio "Up to 2000x faster than RPC".** The current headline is "up to 1000x"; ~2000× is a per-example figure.
9. **Old Faithful sizing.** Use "~500 GB per epoch" (Triton blog). Do not reuse the "6 TB/hour, 1 PB/week" arithmetic from the same post; it is a download-speed example.

### Unsubstantiated (could not verify from a primary source; do not cite)

- "Robinhood Chain uses Rust-based Reth for execution" (eco.com). No primary support; Nitro is Geth-based.
- Dune on Iceberg internally (the brief). The primary source says Delta Lake; Iceberg was only for S3 export per the prior report, and that was not re-verified this session.
- BSC "finality 1.125 s" / "650 ms finality". Only secondary summaries of BEP-590 were found this session; the BNB docs page did not state a finality time.
- Codex / Birdeye / DEX Screener / Mobula / Chainbase / Token Terminal internal storage or streaming technology: **NOT FOUND**.
- Photon, BullX, Padre, Nova, Bloom and Maestro doc claims, Shyft's 150-slot lookback, Ponder internals, SQD Parquet workers, and the Dune Trino Fest numbers were **not re-fetched** this session. They stand on the prior report's citations.
- Solana DEX trades per second: there is still **no primary published figure**. Section 4's ~500–700 tx/s is my inference from CryptoHouse per-program transaction counts.

---

## 6. Bibliography (fetched 2026-09-14)

**Competitors / aggregators**

- https://www.builtinaustin.com/job/rust-engineer/10953767 (Axiom Rust Engineer)
- https://crt.sh/?q=%25.axiom.trade (CT; `[obs]`)
- https://github.com/GMGNAI/gmgn-skills
- https://web3.career/web3-companies/trojantrading
- https://docs.dexscreener.com/ and https://docs.dexscreener.com/api/reference
- https://data.birdeye.so/docs/llms.txt
- https://www.codex.io/product, https://docs.codex.io/llms-full.txt, https://docs.codex.io/concepts/subscriptions.md, https://docs.codex.io/concepts/wallet-pnl.md, https://www.codex.io/blog/blockchain-reorgs-application-data
- https://docs.moralis.com/streams/webhooks/webhook-payloads
- https://docs.mobula.io/introduction

**Data infra**

- https://firehose.streamingfast.io/firehose/architecture/data-storage.md
- https://raw.githubusercontent.com/streamingfast/proto/develop/sf/firehose/v2/firehose.proto
- https://docs.substreams.dev/reference-material/core-concepts/reliability-guarantees.md
- https://github.com/coinbase/chainstorage and https://raw.githubusercontent.com/coinbase/chainsformer/master/README.md
- https://www.coinbase.com/blog/part-1-chainstorage-the-enterprise-blockchain-data-availability-layer
- https://www.coinbase.com/blog/part-2-chainsformer-the-big-data-adapter-of-chainstorage (403, not read)
- https://www.coinbase.com/blog/part-3-from-block-to-apis-building-indexers-on-chainstack
- https://www.coinbase.com/blog/a-dedicated-architecture-for-solana-at-coinbase
- https://docs.dune.com/query-engine/dunesql-architecture and https://docs.dune.com/data-catalog/overview
- https://docs.allium.so/guides/reorgs.md and https://docs.allium.so/guides/finality.md
- https://goldsky.com/blog/making-historical-blockchain-backfills-faster, https://docs.goldsky.com/turbo-pipelines/delivery-guarantees, https://goldsky.com/blog/changelogs-streams-blockchain-data
- https://clickhouse.com/blog/clickhouse-redpanda-architecture-with-goldsky
- https://clickhouse.com/blog/announcing-cryptohouse-free-blockchain-analytics
- https://crypto-clickhouse.clickhouse.com (`[measured]`)
- https://clickhouse.com/blog/unlocking-the-power-of-onchain-analytics-how-nansen-transformed-their-data-infrastructure-with-clickhouse-cloud
- https://docs.sqd.dev/en/portal/overview
- https://docs.envio.dev/docs/HyperSync/overview
- https://docs.bitquery.io/docs/streams/kafka-streaming-concepts/ and https://docs.bitquery.io/docs/streams/protobuf/chains/Solana-protobuf/
- https://www.slideshare.net/slideshow/bitquery-graphql-for-analytics-on-clickhouse/239733651
- https://docs.blockscout.com/setup/information-and-settings/indexer-architecture-overview

**Solana**

- https://www.helius.dev/docs/laserstream, https://www.helius.dev/docs/laserstream/historical-replay, https://www.helius.dev/docs/laserstream/delivery-guarantees, https://www.helius.dev/docs/laserstream/grpc
- https://www.helius.dev/blog/introducing-laserstream, https://www.helius.dev/blog/solana-shreds, https://www.helius.dev/blog/migrating-from-clickhouse-to-rocksdb, https://www.helius.dev/blog/introducing-gettransactionsforaddress
- https://docs.old-faithful.net/, https://github.com/rpcpool/yellowstone-faithful, https://blog.triton.one/old-faithful-and-the-x402-hackathon/
- https://docs.triton.one/project-yellowstone/dragons-mouth-grpc-subscriptions, https://docs.triton.one/project-yellowstone/fumarole, https://blog.triton.one/yellowstone-fumarole-persistent-solana-streams-built-for-completeness-2/, https://blog.triton.one/rethinking-the-network-beneath-the-blockchain/
- https://github.com/rpcpool/yellowstone-grpc
- https://docs.jito.wtf/lowlatencytxnfeed/
- https://www.theblock.co/news/business/2026-04-16-doublezero-rolls-out-edge-a-low-latency-onchain-data-delivery-service-on-its-global-fiber-depin-infrastructure-397715
- https://docs.anza.xyz/validator/geyser, https://docs.anza.xyz/consensus/commitments
- https://solana.com/upgrades/alpenglow, https://solana.com/upgrades/agave-4-2-release-overview
- https://github.com/anza-xyz/agave/wiki/Feature-Gate-Tracker-Schedule
- https://solanacompass.com/news/anza-publishes-agave-43-release-schedule-alpenglow-consensus-targets-september-28-mainnet-activation (secondary)
- https://github.com/metaplex-foundation/digital-asset-rpc-infrastructure
- https://github.com/solana-labs/solana-bigtable
- https://api.mainnet-beta.solana.com (`[measured]`: getRecentPerformanceSamples, getBlockTime, getBlockProduction)

**EVM / L2**

- https://www.paradigm.xyz/2024/05/reth-exex, https://github.com/paradigmxyz/cryo
- https://www.alchemy.com/docs/reference/logs, https://www.alchemy.com/blog/data-accuracy
- https://www.quicknode.com/docs/streams/reorg-handling
- https://docs.chain.link/data-streams/architecture
- https://github.com/Uniswap/routing-api
- https://docs.arbitrum.io/run-arbitrum-node/sequencer/read-sequencer-feed, https://docs.arbitrum.io/how-arbitrum-works/deep-dives/sequencer
- https://docs.robinhood.com/chain/, https://docs.robinhood.com/chain/connecting, https://docs.robinhood.com/chain/differences-from-ethereum/
- https://blog.arbitrum.io/robinhood-chain-mainnet/
- https://l2beat.com/layer2s/projects/robinhood, https://l2beat.com/scaling/activity
- https://docs.base.org/base-chain/network-information/transaction-finality, https://docs.base.org/base-chain/flashblocks/app-integration, https://blog.base.dev/flashblocks-deep-dive
- https://docs.bnbchain.org/announce/fermi-bsc/
- https://docs.monad.xyz/monad-arch/consensus/monad-bft
- https://docs.polygon.technology/pos/concepts/finality/finality (via search summary)
- https://hyperliquid.gitbook.io/hyperliquid-docs/hypercore/overview, https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/hyperevm/dual-block-architecture.md
- https://base.blockscout.com/api/v2/stats, https://arbitrum.blockscout.com/api/v2/stats (`[measured]`)
- Public RPCs `[measured]`: rpc.mainnet.chain.robinhood.com, mainnet.base.org, bsc-dataseed.bnbchain.org, arb1.arbitrum.io/rpc, ethereum-rpc.publicnode.com, polygon-bor-rpc.publicnode.com, api.avax.network, rpc.monad.xyz, rpc.hyperliquid.xyz/evm, api.trongrid.io/jsonrpc, rpc.soniclabs.com, sui-rpc.publicnode.com
- `wss://feed.mainnet.chain.robinhood.com` (`[measured]`)
