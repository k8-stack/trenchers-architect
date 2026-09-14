# Multi-chain architecture (rev 2)

*Rev 2, 2026-09-14 (amended after the independent review, `architecture-review.md` §2). Supersedes rev 1. This document designs for **N chains**, not for Robinhood. It builds on `target-architecture.md` §3.4 and §4, ADR-006 (multi-chain isolation), ADR-009 (finality), ADR-014 (identity), ADR-015 (single trunk) and ADR-016 (control-plane distribution).*

*Evidence: A = `research/code-trace-evm-lane.md`, B = `research/code-trace-solana-platform-redis-clickhouse.md`, C = `research/code-trace-serving-path.md`, D = `research/live-measurements-2026-09-14.md`, E = `research/competitors-and-indexers.md`, F = `research/infra-building-blocks.md`. Labels: **FACT** (code, measurement or primary source), **INFERENCE**, **RECOMMENDATION**, **DERIVED** (arithmetic shown).*

---

## 1. Where we start

FACT, prod `main` @ `3f057dbae` (B §8):
- There is **no chain abstraction** at all: no `enum Chain`, no `ChainId`, no registry, no `channel_for`.
- `TokenMint(pub Pubkey)` and `WalletAddress(pub Pubkey)` in `st-common/src/types.rs:47-84`, so an EVM address **cannot be represented** on the internal bus.
- Grep counts: `lamports` appears 1,791× in st-api and 1,243× in st-db.
- No Postgres table has a `chain` column.
- `pulse.trades ORDER BY (slot, signature, event_index)` has no chain axis. Only `pulse.token_card` and `wt.*` carry `chain` in the sort key.

FACT, `robinhood` @ `379403d60` (A §12, §15; B §8.4; C §3, §7b):
- The EVM lane is a **sibling stack**: `evm-indexer`, `evm-api`, a dedicated `clickhouse-evm`, its own ingress host `t-hood-<ns>` and FE var `VITE_HOOD_API_BASE_URL`.
- Its integration with shared services is string-keyed Redis channels plus st-ws-server `WS_CHAINS`. `st-api`, `st-botd`, `st-db`, `st-bus` and the Postgres migrations are untouched.
- The crate is 22,488 production LOC: ~36 % chain-generic EVM, ~11 % Robinhood/Pons-specific, ~49 % generic mechanics interleaved with Pons launchpad semantics.
- `check_chain` serves one chain per process. CI asserts `/base/pulse` returns 404.
- `ST_EVM_CHAIN_ID` is never verified against the endpoint (no `eth_chainId` call).
- The FE picks the chain by address shape (`/^0x[0-9a-fA-F]{40}$/`), which cannot tell Base from Robinhood.

INFERENCE: today, "add chain #2" means either a second copy of the stack (a fork) or a refactor of ~11 k interleaved LOC. Neither scales to 12 or 25 chains.

FACT, comparables (E §2.2, §3.7–3.8):
- Coinbase ran one generic pipeline for 60 chains, then **carved Solana out** because the generic design ran at the "lowest common denominator".
- Data vendors (Goldsky, Allium, Bitquery, ChainStorage) keep one schema family per VM class.
- Terminals (Axiom's DNS) clone per-chain fleets by name.

RECOMMENDATION (ADR-006): run as a data vendor — marginal chain cost equals decoders plus configuration plus provider contracts — with Solana allowed its own adapter implementation.

---

## 2. The chain abstraction, filled in

The brief's tree, with the concrete component that owns each node.

```
Chain  (registry entry in chains.toml; the only place a chain is named — ADR-016)
 ├── Chain metadata ............ id, VM family, chain id (verified at boot), timing, native unit/decimals,
 │                               quote assets, capacity class, retention class, home region, enabled flag
 ├── RPC / stream providers .... ≥2 per chain: primary + secondary, strategy race|failover, per-provider
 │                               credit budget and circuit breaker (st-ingest-{vm} provider module)
 ├── Ingestion workers ......... ONE st-ingest-{vm} process CHAIN=c (leader + cold standby; Kubernetes
 │                               Lease ingest-{c} + Postgres-minted fencing epoch); raw tap → raw spool;
 │                               decode lanes; producer + spool
 ├── Synchronisation state ..... chain cursor of last produced event; head tracker (tip, confirmed,
 │                               final); producer (epoch, seq); coverage map; per-consumer cursors
 │                               (sink in CH ingest_checkpoints, state in its checkpoint, bots in PG)
 ├── Block processing .......... VM-family transport (Yellowstone gRPC | JSON-RPC/WSS | sequencer feed)
 │                               → frame-to-height assignment → venue decoders (plugins)
 ├── Reorg handling ............ VM-family finality tracker (SVM slot status | EVM parent hash + depth
 │                               | L2 L1-posting) → HeightMarker on ctl.{c}; FinalityGate views downstream
 ├── Event processing .......... canonical ChainEvent (target §4) → evt.{c}.v1; chain-agnostic
 │                               st-state / st-sink / bots consume by cursor
 └── Storage partitions ........ raw/{c}/… prefix in Blob; topics evt/ctl/rt/dlq.{c}.v1; ClickHouse
                                 database per VM family with chain first in every sort key; placement
                                 ch_cluster per chain; Redis channel namespace {c}:*
```

---

## 3. The chain registry

### 3.1 Schema (RECOMMENDATION)

`chains.toml` lives in git, is validated in CI, and compiles into generated ConfigMaps per environment (ADR-016; the signed Blob bundle is deferred until region #2). Services refuse to start when:
- their `CHAIN=` is missing or `enabled=false` in the bundle for their environment;
- the provider-reported chain id differs from `chain_id` (closes A §12 #13);
- the registry's `schema_version` is newer than the binary supports;
- the Postgres fencing-epoch mint fails at lease acquisition (refuse to produce, page).

Fields that change data semantics (venue addresses, finality depth, decimals) take effect only on restart, with the config version recorded on every event (`ChainEvent.producer.config_version`).

### 3.2 Example entries

Values marked `# measured` come from D or E §4 (2026-09-14). Values marked `# published` come from a vendor or chain source in E. Everything else is a proposed default.

```toml
schema_version = 1

# ────────────────────────────── SOLANA (class A, dedicated adapter) ──────────────────────────────
[[chain]]
id              = "solana"
display_name    = "Solana"
vm_family       = "svm"
chain_id        = "mainnet-beta"          # verified via getGenesisHash at boot
enabled         = true
capacity_class  = "A"
retention_class = "A"                     # ADR-010: Parquet kept indefinitely
home_region     = "germanywestcentral"

[chain.timing]
slot_ms_nominal = 400                     # published; moving to 200 (SIMD-0525)
slot_ms_observed = 316                    # measured ~316 ms over ~10 d (E §4) — informational only
# The tracker must NOT hard-code slot time; timeouts are expressed as slot counts from observed rate.

[chain.native]
symbol = "SOL"; decimals = 9; unit = "lamports"

[chain.finality]
model       = "svm-slot-status"           # consumes processed/confirmed/finalized slot status
confirmed   = "confirmed"                 # sink view (Allium ingests at confirmed, 1 slot; E §2.4)
final       = "finalized"                 # ~12–15 s today (E §2.9)
alpenglow   = { watch_feature_gate = true, expect_activation = "2026-09-28" }   # secondary source (E §0.3)
max_undo_slots = 150                      # alert if a Dead marker arrives deeper than this

[[chain.provider]]
name = "helius-laserstream"; role = "primary"; transport = "yellowstone-grpc"
endpoint_ref = "secret://helius/laserstream-fra"; region = "fra"
streams = ["transactions", "holder-accounts", "oracle-account"]   # all tapped into the raw spool
exclude_failed_txs = true                 # never use this stream for our-bot fee/PnL analytics
compression = "zstd"                      # A/B billing measurement required first (open question)
credit_budget_monthly = "plan"            # plan tracked in ops; Helius at 134 % this cycle (D §9)
[[chain.provider]]
name = "fallback-grpc"; role = "secondary"; transport = "yellowstone-grpc"
endpoint_ref = "secret://solana/fallback"; strategy = "failover"   # code exists, not armed in prod (B §1.1)

[[chain.venue]]
id = "pumpfun";       decoder = "svm.pumpfun";      programs = ["6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"]
[[chain.venue]]
id = "pumpswap";      decoder = "svm.pumpswap";     programs = ["pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA"]
[[chain.venue]]
id = "meteora-dbc";   decoder = "svm.meteora_dbc";  programs = ["<from laser.rs:739-755>"]
# … the 15 venue programs + CPMM create-pool fee receiver that build_stream_a_request subscribes today (B §1.1)

[chain.quote_assets]
native = "So11111111111111111111111111111111111111112"
stable = ["EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"]
oracle = { kind = "pyth-account", account = "<PriceUpdateV2 SOL/USD>" }

[chain.storage]
clickhouse_cluster  = "gwc-home"
clickhouse_database = "pulse"             # SVM family database
raw_spool_prefix    = "raw/solana/"
topics              = { evt = "evt.solana.v1", ctl = "ctl.solana.v1", rt = "rt.solana.v1", dlq = "dlq.solana.v1" }   # partitions from class A

[chain.history]
depth = "from_onboarding+30d"             # older history needs a costed getBlock backfill
backfill_credit_estimate = "required before any job"

[chain.state]
card_idle_evict_hours = 24                # ADR-011 explicit eviction; tune from measured 857,558 cards (D §6.2)
node_pool = "dataarm8"                    # dedicated

[chain.serving]
read_model_budget_bytes = "2GiB"          # st-market hot read model per pod; dedicated CHAINS=solana pool
st_market_pool = "solana"

# ────────────────────────────── ROBINHOOD CHAIN (class C, Arbitrum Orbit) ──────────────────────────────
[[chain]]
id = "robinhood"; display_name = "Robinhood Chain"; vm_family = "evm"; evm_flavour = "arbitrum-orbit"
chain_id = 4663                           # published (E §2.13); verified via eth_chainId at boot
enabled = true; capacity_class = "C"; retention_class = "C"; home_region = "germanywestcentral"

[chain.timing]
block_ms_observed = 101.5                 # measured (E §4); not documented by Robinhood

[chain.native]
symbol = "ETH"; decimals = 18; unit = "wei"

[chain.finality]
model      = "evm-orbit"                  # soft = sequencer feed; confirmed = parent-hash-continuous at depth; final = posted to L1
confirmed_depth_blocks = 8                # today's ST_EVM_SAFE_DEPTH (A §2.3) ≈ 0.8 s — to be validated by reorg histogram
final      = "l1-posted"
use_arb_block_number = true               # block.number returns L1 estimate; use ArbSys (E §2.13)

[[chain.provider]]
name = "robinhood-sequencer-feed"; role = "hot"; transport = "arbitrum-feed"
endpoint = "wss://feed.mainnet.chain.robinhood.com"   # published, unused today (E §2.13)
[[chain.provider]]
name = "alchemy"; role = "truth"; transport = "json-rpc"; endpoint_ref = "secret://alchemy/robinhood"
methods_allowed = ["eth_getBlockReceipts","eth_getLogs","eth_getBlockByNumber","eth_blockNumber","eth_call","eth_chainId"]
# alchemy_getAssetTransfers is NOT allowed in the platform (A §12 #14): provider-specific methods live behind an optional enrichment capability.
[[chain.provider]]
name = "second-rpc"; role = "truth-secondary"; transport = "json-rpc"; strategy = "failover"

[[chain.venue]]
id = "pons"; decoder = "evm.pons_launchpad"
contracts = { factory = "<pons.rs:33-53>", graduation_executor = "<…>", meme_hook = "<…>" }
lifecycle = "bonding-curve→uniswap-v4-hook"
[[chain.venue]]
id = "uniswap-v3"; decoder = "evm.uniswap_v3"; factory = "<onchain_quotes.rs:75-126>"   # post-graduation + USD pricing

[chain.quote_assets]
native = "WETH:<address>"; stable = ["USDG:<address>"]
verified_table = "quotes/robinhood.toml"  # replaces verified_quotes.rs compile-time table (57 rows today, A §12 #6)

[chain.storage]
clickhouse_cluster = "gwc-home"; clickhouse_database = "pulse_evm"
raw_spool_prefix = "raw/robinhood/"; topics = { evt = "evt.robinhood.v1", ctl = "ctl.robinhood.v1", rt = "rt.robinhood.v1", dlq = "dlq.robinhood.v1" }   # partitions from class C

[chain.balances]
source = "transfer-logs"
unsupported = ["native-value-transfers", "rebasing", "fee-on-transfer", "non-standard-erc20"]   # declared per venue
balanceof_reconcile = { every_minutes = 30, max_calls_per_hour = 2000 }   # budgeted; emits BalanceUpdate{source=balanceof_reconcile}

[chain.history]
depth = "from_onboarding"                 # archive eth_getBlockReceipts backfill costed per venue before running

[chain.state]
holder_tracking = { mode = "live-transfers", max_tokens = 1000 }   # today 500 budget + 500 wanted (A §2.3)
node_pool = "shared-small-chains"

[chain.serving]
read_model_budget_bytes = "256MiB"; st_market_pool = "shared"

# ────────────────────────────── BASE (class B, OP Stack) ──────────────────────────────
[[chain]]
id = "base"; display_name = "Base"; vm_family = "evm"; evm_flavour = "op-stack"
chain_id = 8453; enabled = false; capacity_class = "B"; retention_class = "B"; home_region = "germanywestcentral"

[chain.timing]
block_ms_nominal = 2000; flashblock_ms_nominal = 200      # published (E §2.12)

[chain.native]
symbol = "ETH"; decimals = 18; unit = "wei"

[chain.finality]
model = "evm-op"
provisional = "flashblock"                # <0.001 % reorg probability (published)
confirmed_depth_blocks = 15               # Allium's Base wait, ~30 s (E §2.4); product may choose L2-block (depth 1) — decide at onboarding with reorg histogram
final = "l1-final"                        # ~20 min (published)

[[chain.provider]]
name = "flashblocks-ws"; role = "hot"; transport = "op-flashblocks"; endpoint_ref = "secret://base/flashblocks"
[[chain.provider]]
name = "rpc-a"; role = "truth"; transport = "json-rpc"; endpoint_ref = "secret://base/rpc-a"
[[chain.provider]]
name = "rpc-b"; role = "truth-secondary"; transport = "json-rpc"; strategy = "race"

[[chain.venue]]
id = "uniswap-v3"; decoder = "evm.uniswap_v3"
[[chain.venue]]
id = "aerodrome"; decoder = "evm.aerodrome"
[[chain.venue]]
id = "<launchpad>"; decoder = "evm.<launchpad>"   # e.g. a bonding-curve launchpad; chosen by product at onboarding

[chain.storage]
clickhouse_cluster = "gwc-home"; clickhouse_database = "pulse_evm"
raw_spool_prefix = "raw/base/"; topics = { evt = "evt.base.v1", ctl = "ctl.base.v1", rt = "rt.base.v1", dlq = "dlq.base.v1" }   # partitions from class B

# ────────────────────────────── BSC (class B, fast-finality PoSA) ──────────────────────────────
[[chain]]
id = "bsc"; display_name = "BNB Smart Chain"; vm_family = "evm"; evm_flavour = "bsc"
chain_id = 56; enabled = false; capacity_class = "B"; retention_class = "B"; home_region = "germanywestcentral"

[chain.timing]
block_ms_observed = 450                   # measured (E §4); Fermi/BEP-619 0.45 s since 2026-01-14 (published)

[chain.native]
symbol = "BNB"; decimals = 18; unit = "wei"

[chain.finality]
model = "evm-bsc-fast-finality"
confirmed_depth_blocks = 15               # Allium ~7 s (E §2.4)
final = "fast-finality-vote"              # 1.125 s figure unsubstantiated (E §5) — measure

[[chain.provider]]
name = "rpc-a"; role = "truth+hot"; transport = "json-rpc+wss"; endpoint_ref = "secret://bsc/rpc-a"
[[chain.provider]]
name = "rpc-b"; role = "truth-secondary"; transport = "json-rpc+wss"; strategy = "race"

[[chain.venue]]
id = "four-meme"; decoder = "evm.four_meme"   # launchpad; confirm at onboarding
[[chain.venue]]
id = "pancakeswap-v3"; decoder = "evm.uniswap_v3_fork"

[chain.storage]
clickhouse_cluster = "gwc-home"; clickhouse_database = "pulse_evm"
raw_spool_prefix = "raw/bsc/"; topics = { evt = "evt.bsc.v1", ctl = "ctl.bsc.v1", rt = "rt.bsc.v1", dlq = "dlq.bsc.v1" }   # partitions from class B
```

Classes are registry values that drive defaults (node pools, partitions, hot-key salting, read-model budgets, retention, alert thresholds). Partition counts follow the review's quota analysis (`architecture-review.md` §2 row 5). Partitions buy per-token ordering and headroom, not consumer parallelism: one `st-state` and one `st-sink` per chain read every partition. Event Hubs Premium allows 200 partitions and 100 hubs per PU; Standard allows 32 partitions per hub and 10 hubs per namespace.

```toml
[capacity_class.A]  node_pool = "dedicated";           evt_partitions = 8; rt_partitions = 2; ctl_partitions = 1; dlq_topics = 1; hot_key_events_per_s = 300; hot_key_salt_k = 4; read_model_budget_bytes = "2GiB";   state_standby = "warm"
[capacity_class.B]  node_pool = "shared-busy-chains";  evt_partitions = 4; rt_partitions = 1; ctl_partitions = 1; dlq_topics = 1; hot_key_events_per_s = 100; hot_key_salt_k = 4; read_model_budget_bytes = "512MiB"; state_standby = "warm"
[capacity_class.C]  node_pool = "shared-small-chains"; evt_partitions = 2; rt_partitions = 1; ctl_partitions = 1; dlq_topics = 1; hot_key_events_per_s = 50;  hot_key_salt_k = 2; read_model_budget_bytes = "256MiB"; state_standby = "cold"
[retention_class.A] ch_hot_days = 30; ch_warm_days = 180; parquet = "indefinite"; raw_spool_days = 30
[retention_class.B] ch_hot_days = 30; ch_warm_days = 180; parquet = "1y";         raw_spool_days = 30
[retention_class.C] ch_hot_days = 30; ch_warm_days = 90;  parquet = "1y";         raw_spool_days = 14
```

DERIVED topic and partition count at 25 chains (1 A + 6 B + 18 C) in one namespace:
- hubs = 25 × 4 (evt, ctl, rt, dlq) = 100;
- partitions = evt (8 + 6·4 + 18·2 = 68) + rt (2 + 6 + 18 = 26) + ctl 25 + dlq 25 = 144.

That is within 1 Premium PU on partitions but exactly at the 100-hubs-per-PU limit, so ~25 chains need 2 PUs. On Standard (10 hubs per namespace) the same plan needs ~10 namespaces. ADR-004's bake-off decides the tier.

**History depth policy** (review §6.3): every venue declares `history.depth` (`from_onboarding`, `from_onboarding+30d` via the raw spool, `Nd`, or `genesis`). Anything older than the raw spool needs a Solana `getBlock` or EVM archive-receipts backfill, whose credit cost is estimated and approved before the job runs.

---

## 4. What is chain-specific, VM-family-specific, chain-agnostic, workload-specific and global

The test is the same as in target §3.4: if onboarding chain #N requires touching an item, the item must be chain-specific (a registry value or a decoder) or it is a platform defect.

### 4.1 The mapping, with today's code

| Layer | Chain-specific (registry + decoder plugin) | VM-family-specific (one implementation per family) | Chain-agnostic (platform) | Where it lives today (FACT) |
|---|---|---|---|---|
| Metadata | id, chain id, timing, decimals, quote assets, classes | address type (32-byte pubkey vs 20-byte address), native-unit arithmetic | registry loader, `/chains`, config bundle | nowhere; `CHAIN_ROBINHOOD`/`ROBINHOOD_CHAIN_ID` constants in `st-indexerd-evm/src/lib.rs:63-73` (B §8.1) |
| Providers | endpoints, credentials, budgets, allowed methods | Yellowstone gRPC client and supervisor (`st-indexer/src/laser.rs` supervise/run_stream_once); JSON-RPC/WSS/sequencer-feed clients (`st-indexerd-evm/src/{transport,http_rpc,rpc}.rs`) | circuit breaker, credit metering, race/failover policy | Solana: `laser.rs` with fallback env unarmed (B §1.1). EVM: one Alchemy URL, no failover (A §2.1) |
| Raw tap and spool | spool prefix | frame format and height assignment | spool writer, manifest, gap markers | the tee tap (`laser.rs:2146-2149`, `tee/`) is the only raw tap (B §1.4) |
| Decoding | **venue decoders** and contract/program addresses | shared ABI/IDL helpers (`st-indexerd-evm/src/abi.rs`; Solana `parsers::*`) | `VenueDecoder` trait, decoder registry, golden-vector CI | Solana: `make_stream_a_handler` closure at `bin/st-indexerd.rs:1688` (~4,600 lines, per-venue arms) (B §Q2). EVM: `venues/pons.rs` plus Pons logic interleaved in `indexer.rs` (347 hits), `read.rs`, `http_server.rs` (A §12 #3) |
| Lifecycle semantics | which venue creates, curves, graduates, migrates | — | `LaunchLifecycle` model (create → curve trades → graduation → pool trades) | Solana: registry phases; EVM: `curve.rs`, `registry.rs` (Pons-only) |
| Finality | depth values, feature-gate watches | SVM slot-status tracker; EVM parent-hash tracker with flavours (OP, Orbit, BSC, L1) | `HeightMarker`, `FinalityGate` library | none (B §5.5–5.6, A §7) |
| Identity | — | cursor shape `(slot, tx_idx, ix_path, ordinal)` vs `(block, tx_idx, log_idx)`; account-derived events `(pubkey, slot, write_version)` on SVM | `ChainEvent`, `event_id`, dedupe window, completeness markers (`ingestion-architecture.md` §6.2) | EVM key `(block_number, log_index)` without `tx_hash` (A §8); Solana `event_index` is a per-tx ordinal with per-venue offsets and no ix path (B §Q5); no Solana registry dedupe (B §5.3) |
| Pricing | quote tables, oracle source, stable list | on-chain pool price readers (V3 `slot0`, AMM reserves) | USD normalisation at the adapter from logged `OraclePrice` events; `Trade.price_usd` carries the oracle `event_id` used | `verified_quotes.rs`, `onchain_quotes.rs`, `quote_usd.rs` (Robinhood-only, A §12 #6-8); Solana `oracle.rs` Pyth |
| Derived state | card eviction hours, holder tracking mode | — | cards, boards, rooms, windows, candles ring, holders, cohorts, bundles, snipers, search index | Solana: `TokenRegistry`, `board_publisher`, `terminal/rooms`, `holder_stream` in the ingest process (B §Q2). EVM: ported copies in `holder_ledger.rs`, `candles.rs`, `vitals.rs`, cohorts in `indexer.rs` (A §3) |
| Analytical storage | placement cluster, retention class | database (`pulse` SVM, `pulse_evm` EVM), numeric domains (u64 lamports vs u128 wei) | table families, rollup MVs, sink, deterministic versions | `pulse.*` has no chain axis; `pulse_evm.*` has `chain` first with CHECK (B §8.2, A §12) |
| Real-time | channel namespace `{c}:*` | — | `rt.{c}.v1` frames, ws rooms `{c}:{token}`, board contract | `channel_for(chain, base)` on rh only, 2 of 7 helpers used (B §8.1) |
| Serving | — | address validation | `st-market` routes `/{c}/…`, read models, FE chain registry | st-indexerd HTTP (Solana) + evm-api (one chain) (C §1.3–1.4) |
| Execution | signer rails per VM (Privy Solana vs EVM signer), submission endpoints | transaction building | order intents, bot shards | Solana only; `st-api`/`st-botd` untouched by rh (B §8.4) |

### 4.1.1 Identity per event kind

| Kind | Derived from | `event_id` | Notes |
|---|---|---|---|
| `Trade`, `Create`, `Graduate`, `FeeClaim`, `Transfer` (SVM) | transaction instruction | `H(chain, signature, ix_path, ordinal, kind)` | `ordinal` = nth event of that kind in the instruction (Jupiter routes and multi-fill instructions emit several) |
| `Trade`, `Create`, `Graduate`, `Transfer` (EVM) | receipt log | `H(chain, tx_hash, log position within the tx receipt, kind)` | height-independent; re-inclusion keeps the id |
| `BalanceUpdate`, `PoolState`, `OraclePrice` (SVM) | account update (stream B, pool accounts, Pyth account) | `H(chain, pubkey, slot, write_version, kind)` | commitment from that slot's status |
| `BalanceUpdate` (EVM reconciliation) | budgeted `balanceOf` read | `H(chain, token, holder, block_number, kind)` | only where `chain.balances` declares reconciliation |
| `TokenMeta` | enrichment (create frame, RPC, DAS/IPFS) | `H(chain, token, meta_version, kind)` | logged so re-decode is deterministic (`ingestion-architecture.md` §6.3) |
| `DecoderFailure` (ctl) | undecodable or truncated instruction | `H(chain, tx_ref, ix_path, "decoder_failure")` | never silent |

### 4.2 Workload-specific and globally shared

| Workload-specific | Globally shared |
|---|---|
| bot shards (`botcmd:{shard}`, renamed from `REGION`; C §4); paper vs live lanes; per-tenant allow-lists and quotas; AI query class (`st_ai_ro` user); backfill jobs per chain × height range; testing tenants (own consumer groups on the prod log) | `chains.toml` / `regions.toml`; generated ConfigMaps (signed bundle deferred to region #2); Postgres fencing-epoch sequences per singleton; auth issuers (`JWT_SECRET` per environment, Privy); Postgres money ledger; observability stack; image registry; deploy workflows (generated per chain × region); Cloudflare zone |

---

## 5. Venue decoders and the launchpad lifecycle

### 5.1 `VenueDecoder` trait (RECOMMENDATION, Rust sketch)

```rust
/// One implementation per venue (pump.fun, PumpSwap, Pons, Uniswap V3, Aerodrome, …).
/// Registered by `decoder` id in chains.toml; instantiated per chain with that chain's venue config.
pub trait VenueDecoder: Send + Sync + 'static {
    type Frame;                                   // VM-family frame: SvmTx | EvmReceiptLogs
    fn id(&self) -> &'static str;                 // "evm.pons_launchpad"
    fn vm_family(&self) -> VmFamily;

    /// Provider-side filter this venue needs (program ids / (address, topic0) pairs).
    /// The adapter merges all venues' filters into the subscription and the walk.
    fn subscription(&self, cfg: &VenueConfig) -> SubscriptionFilter;

    /// Pure decode: no I/O, no clock, no global state. Deterministic for golden-vector CI
    /// and for raw-spool re-decode parity (ADR-013).
    fn decode(
        &self,
        cfg: &VenueConfig,
        ctx: &FrameContext,                       // chain, cursor base, height, height_hash, commitment
        frame: &Self::Frame,
        out: &mut Vec<ChainEvent>,
    ) -> Result<(), DecodeError>;

    /// Optional: facts the decoder cannot derive from the frame (decimals, curve params, pool token order).
    /// Resolved asynchronously by the adapter's enrichment lane, cached, and emitted as `TokenMeta`/`PoolState`
    /// events — never inline on the decode lane.
    fn enrichment_needs(&self, ev: &ChainEvent) -> Option<EnrichmentRequest> { None }

    /// Lifecycle mapping for the shared launchpad model.
    fn lifecycle(&self) -> LifecycleKind;         // None | BondingCurve { graduates_to } | Pool
}

pub struct FrameContext {
    pub chain: ChainId,
    pub height: u64,
    pub height_hash: Option<[u8; 32]>,
    pub commitment: Commitment,
    pub tx_index: u32,
    pub config_version: u64,
}

pub enum DecodeError {
    NotMine,                                      // frame touches another venue — ignored
    Malformed { reason: &'static str },           // counted per (chain, venue); golden vector added
    UnknownVersion { program_or_contract: String } // parser-drift signal (memory: parser-drift-detection-research)
}
```

Rules:
- Decoders are **pure**. No RPC, Redis or ClickHouse calls happen inside decode. Today's EVM path mixes sequential `eth_call`s into the main loop (A §2.3), which is the hang risk in A §0.7.
- `UnknownVersion` is routed to `ctl.{chain}` as a drift marker and alerted. A new program/contract version never shows up as silent mis-decodes.
- Every decoder ships golden vectors: raw frames captured from the raw spool, plus expected `ChainEvent`s. CI runs them.

### 5.2 Shared launchpad lifecycle model

Every memecoin venue we index today follows the same lifecycle. Pump.fun → PumpSwap on Solana and Pons curve → Uniswap V4 hook on Robinhood are instances of:

```
Created(token, creator, venue, params) ─► CurveTrade* ─► Graduated(token, from_venue, to_pool, block) ─► PoolTrade*
                                            │                                                         │
                                            └── Swept / Abandoned (venue-specific terminal states) ◄──┘
```

- `st-state` owns phase transitions: board columns (new / final stretch / migrated), progress percent, graduation.
- Decoders emit only the facts.
- A token's post-graduation venue must be subscribed automatically. FACT: the EVM lane today never subscribes the Pons meme hook, so graduated tokens silently stop getting trades while coverage still advances (A risk 13). RECOMMENDATION: `Graduated` events carry `to_pool`. The adapter adds it to the subscription filter within the same height, and the coverage map records the transition.
- Sniper, bundler and dev windows are expressed **in time**, converted to heights through the chain's observed block rate. FACT: `DEFAULT_SNIPER_WINDOW_BLOCKS` is derived from Robinhood's block rate (A §12 #9).

---

## 6. Robinhood's crate, decomposed

RECOMMENDATION, from A §12 and §15. Production LOC ≈ 22,488.

| Today (`crates/st-indexerd-evm/src/`) | LOC (A §12) | Target home | Notes |
|---|---|---|---|
| `abi`, `rpc`, `http_rpc`, `transport`, `retry`, `block_time`, `supervise` | ~2,100 | **`st-ingest-evm`** transport and provider modules | add timeouts on every call (A §9.2), `eth_chainId` verification, provider failover, sequencer-feed client, `eth_getBlockReceipts` |
| `venues/pons.rs`, `curve.rs`, `registry.rs`, `socials.rs` | ~1,050 | **`evm.pons_launchpad` decoder plugin** plus a Pons enrichment module | curve maths is venue-specific; the registry becomes lifecycle events |
| `verified_quotes.rs`, `onchain_quotes.rs`, `quote_usd.rs`, `known_funders.rs` | ~1,410 | **registry quote tables** plus a shared `evm.uniswap_v3` price reader plus a `QuoteRate` service in `st-state` | one USD rate refresher per chain, not two per key (A §2.3 "two rate refreshers") |
| `ver.rs`, `row.rs`, `writer.rs` | ~1,640 | **`st-sink`** (EVM family writer) | deterministic versions from `event_id`, confirmed view only (ADR-009); the insert-once RAM set disappears |
| `holder_ledger.rs`, `vitals.rs`, `candles.rs`, `tape.rs`, `price.rs`, cohort/bundle/sniper logic in `indexer.rs` | ~1,500 + part of indexer.rs | **`st-state`** (chain-agnostic) | holder state in the builder, not 392 M ClickHouse rows/day (D §2.3; ADR-011) |
| `publisher.rs` | 750 | **`st-state`** real-time output → `redis-rt` + `rt.{chain}` | frames carry commitment; `(epoch, tick)` per chain |
| `wanted.rs` | 339 | **`st-market` → `redis-rt` interest set** read by `st-state` (not ingest); size tracked against the holder-tracking cap (trigger T19) | written only by authenticated or rate-limited reads, with timeouts. Today anonymous reads steer tracking (A §13) |
| `read.rs`, `http_server.rs`, `coalesce.rs`, `bin/evm_api.rs` | ~5,900 | **`st-market`** (multi-chain, `CHAINS=` pools) | `check_chain` becomes a registry lookup; caches keyed by chain; class-C chains share a pool, Solana has its own |
| `image_mirror.rs` | 877 | shared media service (Solana image cache too) | out of the ingest loop |
| `indexer.rs`, `indexer/catch_up.rs`, `bin/evm_indexer.rs` | ~5,380 | split: walk/feed/head tracking → `st-ingest-evm`; lifecycle and holder catch-up → `st-state`; backfill → backfill job | the single sequential main task with inline Redis read (A §0.7) goes away |
| `bin/evm_probe.rs` | 865 | tooling | never runs against a live ClickHouse (A §1) |

INFERENCE: after decomposition, the Robinhood-specific code is the Pons decoder, the Pons enrichment and the quote table: roughly the ~2,460 LOC classed Robinhood/Pons-specific in A §12. Onboarding a second Pons-type launchpad chain is configuration. Onboarding a different venue type is a decoder (hundreds of LOC), not the ~11 k "mixed" block.

The same treatment applies to Solana (B §Q2):
- `laser.rs` + `tee/` + `resume.rs` + the venue arms of `make_stream_a_handler` become `st-ingest-svm` plus the SVM decoder plugins (`parse_pump_fun_*`, `parse_launchlab_*`, `parse_dbc_*`, `parse_damm_*`, …).
- `registry/`, `board_publisher`, `terminal/rooms`, `holder_stream` fold logic and candle rings become `st-state`.
- `persistence/clickhouse.rs` (17,215 lines) becomes `st-sink`.
- `http_server.rs` becomes `st-market`.
- `persistence/snapshot.rs` is replaced by the `st-state` checkpoint.

---

## 7. `(chain, address)` identity across API, WS and FE

FACT: the gaps are catalogued in C §7b and B §8.3–8.5. RECOMMENDATION, in the order it must land (migration Stage 1 unless noted):

| Surface | Change |
|---|---|
| `st-common` types | `Address { chain: ChainId, bytes: AddressBytes }` where `AddressBytes = Svm([u8;32]) \| Evm([u8;20])`; `TokenRef = (ChainId, Address)`. `TokenMint(Pubkey)` stays as the SVM-internal type behind a conversion. Serialisation is `{chain}:{canonical-string}` (base58 or 0x-lowercase) |
| Redis / real-time channels | every channel `{chain}:{base}`. Solana keeps unprefixed aliases for one release (`channel_for` exists on rh; wire the 5 unused helpers — B §8.1). Chain moves into the envelope as well as the channel name |
| st-ws | registry-validated `set_pulse_chains` and room keys (unvalidated client strings today, C §3); rooms `{chain}:{token}` for all chains, including Solana after the alias release; per-chain lane upstreams (`st-market` per chain path) replacing `is_safe_mint` base58-only validation; lag resync not Solana-gated; a per-session room cap sized for multi-chain boards (≤5 today, C §7b) |
| st-market | `/{chain}/…` for every route, `/chains`; Solana aliases for one FE release; per-chain bulkheads; deployed as `CHAINS=` pools (`solana` dedicated from day one, `robinhood,base,…` shared); `X-Tick: epoch.tick` with monotonic reads; per-chain `read_model_budget_bytes` |
| st-api (read-only chains) | nothing required until trading exists on the chain |
| st-api / Postgres (trading on chain #2, Stage 5) | `chain` column on positions, trades, orders, watchlists, alerts, bots (additive, default `'solana'`); idempotency and rate-limit keys include chain; `botcmd` (a Postgres queue after Stage 3) rows carry chain; EVM signer rail; every new table carries a row-rate estimate against the Postgres trigger T18. The larger project (C §7b #4) is sequenced after the data platform proves chain #2 read-only |
| FE | route `/terminal/:chain/:token`; a chain registry from `/chains` replacing `isEvmMint`, `HOOD_CHAIN` and `HOOD_API_BASE_URL`; one `apiPathForChain(chain, path)` on one base URL; mint-keyed caches keyed by `(chain, token)`; `TrenchesChain` becomes registry-driven; the WS chain gate dispatches per chain (C §2, §7b #5) |
| Metrics / logs | `chain` label on every series (bounded cardinality: registry ids only) |

---

## 8. Per-chain isolation mechanisms

| Failure or pressure | Mechanism that contains it to one chain |
|---|---|
| Provider outage or throttling | per-chain provider sets, circuit breakers and credit budgets; one chain's 429s cannot consume another's budget |
| Decoder bug or crash loop | process per chain (`st-ingest-{vm} CHAIN=c`); Kubernetes Lease and Postgres fencing epoch per chain; `DecodeError` counters and `DecoderFailure` markers per `(chain, venue)` |
| Burst (a launchpad frenzy on chain c) | per-chain topics and partitions; per-chain consumer groups (sink, state), so chain c's lag does not delay others; byte-bounded rings inside chain c's adapter; **hot-key salting** for a single mania token (`hot_key_events_per_s`, `ingestion-architecture.md` §5.3) |
| State builder RAM growth | process per chain with its own memory limit and eviction policy; dedicated node for class A |
| ClickHouse pressure | per-chain sink consumer; per-workload users with quotas; `chain` first in sort keys so reads stay chain-local; placement move (`ch_cluster`) on trigger (ADR-005) |
| Read hot-spot on one chain | `st-market` per-chain concurrency bulkheads; `CHAINS=` pools (Solana dedicated from day one); per-chain `read_model_budget_bytes` (ADR-008) |
| Real-time fan-out | channels namespaced per chain; ws relays subscribe only to chains with active sessions |
| Bad configuration | config version per chain; data-semantics fields apply only on restart of that chain's processes; CI validation; chain-level `enabled` kill switch |
| Reorg storm | FinalityGate per chain; `Undo` markers bounded by the chain's `max_undo`; range-rewrite runbook scoped to (chain, height range) |

---

## 9. Chain classes and measured throughput

FACT, measured 2026-09-14 (E §4, single-day snapshots ±30 %) and D:

| Chain | Class | Block/slot time | tx/s (all) | logs/s | What we decode today | Source |
|---|---|---|---|---|---|---|
| Solana | A | ~316 ms (moving to 200 ms) | ~3,414 total; ~1,276 non-vote (1 h); 1,148–1,991 daily non-vote | n/a | decoded updates 491–595/s avg, 1,279/s 7 d peak; trades into ClickHouse 469/s (24 h), 4,490/s 1-min peak; 19.4–21.4 M trades/day | E §4, D §6.2–6.3 |
| Solana DEX/launchpad programs | — | — | ~500–700 tx/s (INFERENCE from CryptoHouse per-program counts) | — | — | E §4 |
| BSC | B | 450 ms | ~163 | ~1,120 | — | E §4 |
| Robinhood | C (by decoded events) | 101.5 ms | ~145 | ~750 | 1.02–1.31 M trades/day (11.2/s last hour, 45.6/s peak minute); 16.6–21.3 k launches/day | E §4, D §2.6 |
| Base | B | 2 s (200 ms Flashblocks) | ~91 | ~310 | — | E §4 |
| Polygon PoS | B/C | 1.5 s | ~58 | ~640 | — | E §4 |
| Monad | B/C | 305 ms | ~63 | ~433 | — | E §4 |
| Arbitrum One | C | 253 ms | ~18 | ~83 | — | E §4 |
| Ethereum | C (by DEX event rate for our venues) | 12 s | ~18 | ~72 | — | E §4 |
| HyperEVM | C | ~1 s / 1 min | ~4 | ~19 | — | E §4 |

INFERENCE on classes:
- **Class A (elephant)** is defined by decoded-event rate and state size, not raw TPS. Solana alone exceeds all measured EVM chains combined (E §4).
- **Class B** chains produce 300–1,100 logs/s, of which our venues decode an unknown fraction. The DEX share is an ASSUMPTION until the adapter runs with the chain's decoders; `scaling-and-capacity-model.md` carries the assumption explicitly.
- **Class C**: Robinhood shows that **block rate is not a class signal**. At ~10 blocks/s it produces more heights than Solana produces slots (E §2.13), so per-block RPC round trips do not scale. Its decoded rate is small (11–45 trades/s). Per-height overhead (markers, head tracking, raw bundles) must stay O(1) and batched.
- **Write amplification is a class-independent risk.** Robinhood's holder snapshot rewrite produced 392 M ClickHouse rows/day for 1.3 M trades (D §2.3). A class is sized on decoded events **plus** derived-state writes, which is why holder state moves to `st-state` (ADR-011).

---

## 10. Onboarding chain #N: the acceptance test

A chain is onboarded when **every** item below is done and the resulting diff touches only `chains.toml` (plus `quotes/{chain}.toml`), decoder plugin crates and golden vectors, and generated manifests and dashboards. Any other diff is filed as a platform defect before the chain is enabled.

| # | Step | Owner | Done when |
|---|---|---|---|
| 1 | Registry entry with `enabled=false` (§3.2): chain id, VM family and flavour, timing, finality model and proposed depth, providers (≥ 2), quote assets, classes, home region, placement | platform | CI validates; bundle published |
| 2 | Provider contracts and credentials in the secret store; budgets set | ops | boot check passes `eth_chainId`/genesis verification on both providers |
| 3 | Venue decoders: existing plugin reused, or new plugin with **golden per-venue fixtures in CI** captured from ≥ 1 h of live frames (raw spool) | chain team | CI golden vectors green; `DecodeError::Malformed` = 0 and `DecoderFailure` markers = 0 on a 24 h shadow |
| 3a | **Decoder schema evolution check**: `buf breaking` passes against the released `st-events` schema; new event kinds are additive within `v1`; `decoder_version` set | chain team | CI green (`ingestion-architecture.md` §12.1) |
| 3b | **Balance semantics declared**: which ERC-20 behaviours are unsupported for this chain's venues (native value, rebasing, fee-on-transfer, non-standard), and the budgeted `balanceOf` reconciliation settings | chain team | registry `chain.balances` present |
| 4 | Generated manifests (ingest, state, sink; standby per class) deployed dark to the testing cluster, then home region | platform (generated) | processes healthy; lease held; `config_version` metric matches bundle |
| 5 | Topics `evt/ctl/rt/dlq.{chain}.v1` created with class partitions (A = 8 / B = 4 / C = 2 for `evt`); consumer groups registered; namespace hub and partition quotas re-checked | platform (generated) | producer p99, consumer lag and completeness-stall metrics within ADR-004 gates; quota headroom ≥ 20 % |
| 6 | Raw spool writing (all consumed streams, incl. account and oracle streams); Blob manifest lines and filter changes appear; gap lines recorded | platform | spool parity test: re-decode 1 h with logged enrichment → identical `event_id` set and payload digest |
| 7 | **Reorg-depth histogram collected for ≥ 72 h** on the testing cluster; confirmation depth fixed in registry | chain team | p99.99 observed depth < configured depth |
| 7a | **History depth and backfill cost stated**: `chain.history.depth` per venue; credit estimate for any archive or `getBlock` backfill approved | chain team + ops | registry entry + approved estimate |
| 8 | Parity: canonical events vs independent source (explorer/RPC walk) per 1,000-height range | chain team | 100 % match on confirmed ranges |
| 9 | `st-state` board, room and holder parity against a reference read (for example a ClickHouse recompute) | platform | parity SLO met 7 d |
| 10 | ClickHouse rows land in family database with `chain = {id}`; rollups populate; backup includes it | platform | per-chain row-count reconciliation job green |
| 11 | `st-market` `/{chain}/…` serves from the assigned `CHAINS=` pool within `read_model_budget_bytes`; FE registry row shows the chain behind a flag | platform + FE | synthetic checks green; pod ready ≤ 30 s; no FE code change beyond registry-driven UI |
| 12 | Dashboards and alerts rendered from template with `chain` label | platform (generated) | alerts inert for 7 d |
| 13 | `enabled=true` for the environment; flag opened to users | product | — |

---

## 11. Risks specific to multi-chain

| Risk | Why it is real | Mitigation |
|---|---|---|
| **Solana protocol changes this quarter** | Alpenglow targets ~150 ms finality with no vote transactions, activation scheduled 2026-09-28 (secondary source); SIMD-0525 halves slot time toward 200 ms (observed ~316 ms); transaction v1 raises the max size to 4096 bytes with a new layout that "indexers that decode raw transaction bytes will need to recognize" (E §0.3) | the SVM tracker keys on commitment signals, not slot-time constants; nothing keys on vote transactions; decoders use the Yellowstone decoded form plus golden vectors for v1 transactions before the feature activates; the raw spool enables re-decode if a layout change slips through |
| **EVM flavour sprawl** | OP Stack (Flashblocks, L1 batch finality), Arbitrum Orbit (sequencer feed, `ArbSys` block numbers, L1 posting, BoLD whitelisted validators, Robinhood "not even Stage 0"), BSC fast finality, L1 PoS epochs (E §2.12–2.13) | one `st-ingest-evm` with per-flavour finality and hot-path modules selected by `evm_flavour`; a new flavour is a module, a new chain of a known flavour is configuration |
| **Venue drift** | launchpads upgrade contracts or programs; Pons semantics already leaked across ~11 k LOC | pure decoders; `UnknownVersion` drift markers; golden vectors; re-decode from raw spool |
| **Provider-specific APIs creeping in** | `alchemy_getAssetTransfers` powers a user feature today (A §12 #14) | registry `methods_allowed`; provider-specific enrichment is an optional capability with a fallback, never on the ingest path |
| **Chain count × per-chain processes** | at 25 chains, 25 ingest + 25 state + 25 sink processes plus standbys | class-C packing on shared nodes; generated manifests; ADR-006 revisit at ~40 class-C chains (batch into one process with per-chain task isolation) |
| **Cross-chain product features** | the "same token on two chains" view, cross-chain leaderboards | merge per-chain results in `st-market` or Postgres; never a cross-database ClickHouse join on the hot path |
| **Identity migration on Solana** | renaming rooms and channels risks FE/BE skew | aliases for one release; tests assert Solana bytes identical during the alias window |
| **Branch divergence recurs** | 106 robinhood commits in two days, 342/309 divergence (B preface) | ADR-015: chains ship dark on `main`; no long-lived chain branches |

---

## 12. Diagram: multi-chain architecture

```mermaid
flowchart TB
  subgraph CP["Control plane (git → CI → generated ConfigMaps; signed bundle from region #2)"]
    REG["chains.toml · quotes/{chain}.toml · regions.toml"]
    GEN["generated manifests + dashboards per chain × region"]
    REG --> GEN
  end

  subgraph SOL["chain = solana (class A, dedicated pool)"]
    SP1["LaserStream fra (primary)"] & SP2["fallback gRPC (secondary)"] --> SI["st-ingest-svm CHAIN=solana<br/>SVM decoders: pumpfun · pumpswap · dbc · damm · …<br/>slot-status finality"]
    SI --> SRAW[("raw/solana/…")]
    SI --> SLOG[["evt/ctl.solana.v1"]]
  end

  subgraph RH["chain = robinhood (class C, shared small-chain pool)"]
    RP1["sequencer feed (hot)"] & RP2["Alchemy RPC (truth)"] & RP3["second RPC (failover)"] --> RI["st-ingest-evm CHAIN=robinhood<br/>flavour: arbitrum-orbit<br/>decoders: pons_launchpad · uniswap_v3"]
    RI --> RRAW[("raw/robinhood/…")]
    RI --> RLOG[["evt/ctl.robinhood.v1"]]
  end

  subgraph BASE["chain = base (class B, enabled=false)"]
    BP1["Flashblocks (hot)"] & BP2["RPC A / RPC B (truth, race)"] --> BI["st-ingest-evm CHAIN=base<br/>flavour: op-stack<br/>decoders: uniswap_v3 · aerodrome · launchpad"]
    BI --> BRAW[("raw/base/…")]
    BI --> BLOG[["evt/ctl.base.v1"]]
  end

  subgraph AGN["Chain-agnostic platform (instances per chain, same binaries)"]
    STS["st-state CHAIN=solana"]; STR["st-state CHAIN=robinhood"]; STB["st-state CHAIN=base"]
    SKS["st-sink CHAIN=solana"]; SKR["st-sink CHAIN=robinhood"]; SKB["st-sink CHAIN=base"]
  end

  SLOG --> STS & SKS
  RLOG --> STR & SKR
  BLOG --> STB & SKB

  subgraph STORE["Home-region storage"]
    CHP[("ClickHouse db pulse (SVM)<br/>chain first in keys")]
    CHE[("ClickHouse db pulse_evm (EVM)<br/>chain first in keys")]
  end
  SKS --> CHP
  SKR & SKB --> CHE

  RTB[("redis-rt channels {chain}:*")]
  STS & STR & STB --> RTB
  MK["st-market (one binary, CHAINS= pools)<br/>/chains · /{chain}/pulse · /{chain}/terminal/{token}"]
  WS["st-ws-server<br/>rooms {chain}:{token} · registry-validated"]
  STS & STR & STB -. "snapshots + deltas" .-> MK
  RTB --> WS
  CHP & CHE --> MK
  FE(["FE: /terminal/:chain/:token · registry from /chains"])
  MK & WS --> FE
  CP -.-> SOL & RH & BASE & AGN & MK & WS
```
