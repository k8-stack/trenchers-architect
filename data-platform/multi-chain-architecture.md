# Multi-chain architecture

*Design for N chains. Grounded in the two lanes that exist (`research/code-trace-solana-lane.md`, `research/code-trace-evm-lane.md`), the one chain abstraction the code already has (`st_common::redis_keys::channel_for`, `pulse_evm`'s chain-first keys, `pulse.token_card`'s `(chain, mint)` key), and the finality semantics per chain family (`research/streaming-redis-multiregion-ingestion.md` §D).*

---

## 1. What "a chain" is to the platform

```
Chain
 ├── registry row        id, vm family, chain id, display name, native asset, decimals rule, block-time hint
 ├── providers           primary + secondary (transport, credential ref, region, credits budget)
 ├── finality mapping    provisional / confirmed / final labels, confirmed depth, reorg tail bound
 ├── venues              decoder set (program ids / contract addresses / topic0s), pricing fn per venue, quote-asset rules
 ├── ingestion workers   1 adapter (leader + optional standby), backfill job template
 ├── synchronization     log topics (evt/ctl/backfill), partition count, retention
 ├── block processing    walk vs stream policy, range sizes, header concurrency
 ├── reorg handling      status-marker source (slot status / parent hash / safe-finalized polls), UndoRange policy, tombstone depth
 ├── event processing    1 state builder (+ standby), field-class table, 1 sink, bot shards subscribing
 ├── storage partitions  family database, chain key, placement (cluster), retention policy, tier policy
 ├── serving             /{chain}/… routes, Redis channel namespace, FE registry row, execution adapter (separate track)
 └── observability       per-chain metric labels, per-chain SLOs, per-chain dashboard row
```

Every line is either a **registry field** (config) or an **instance of an existing binary with `CHAIN=`**. The only code a new chain needs is its decoders (and, for a new VM family, a new adapter binary).

## 2. The chain registry (control plane)

Today there is **no registry**: chain is a free-form string at every boundary, `CHAIN_SOLANA` and `CHAIN_ROBINHOOD` are constants in two crates that cannot see each other, and the FE discriminates chains by *address shape* (`isEvmMint`) with a `HOOD_CHAIN` constant (`research/code-trace-serving-path.md` §4). Four different names already exist for one chain (`robinhood` / `hood` / `t-hood-` / `VITE_HOOD_*`).

Target: `chains.toml` in the solana-terminal repo, loaded by `st-config` into a typed `ChainRegistry` that every binary reads, and exposed by st-api as `GET /chains` for the FE (cached at the edge). Example:

```toml
[[chain]]
id            = "solana"           # wire id, lowercase, immutable
vm            = "svm"
chain_id      = 0                  # numeric where the VM has one
display       = "Solana"
native_asset  = { symbol = "SOL", decimals = 9 }
home_region   = "gwc"
ch_cluster    = "gwc-a"            # placement
providers     = [ { kind = "laserstream", region = "fra", secret = "HELIUS_API_KEY" },
                  { kind = "yellowstone", secret = "LASERSTREAM_FALLBACK_*" } ]
finality      = { provisional = "processed", confirmed = "confirmed", final = "finalized", tail_bound = 32 }
venues        = ["pump_fun", "pumpswap", "raydium_launchpad", "meteora_dbc", "boop", "sugar", "send_launchpad", "send_dex", "trench", "moonit", "heaven", "meteora_damm_v2", "meteora_damm_v1", "whirlpool", "meteora_dlmm"]
log           = { partitions = 64, retention_days = 7 }
retention     = { hot_days = 60, derived_days = 30 }

[[chain]]
id            = "robinhood"
vm            = "evm"
chain_id      = 4663
display       = "Robinhood Chain"
native_asset  = { symbol = "ETH", decimals = 18 }
home_region   = "gwc"
ch_cluster    = "gwc-a"
providers     = [ { kind = "arbitrum_feed", url = "wss://feed.mainnet.chain.robinhood.com" },
                  { kind = "alchemy", secret = "ALCHEMY_ROBINHOOD" } ]
finality      = { provisional = "sequencer", confirmed = { depth = 8 }, final = "l1_batch", tail_bound = 64 }
venues        = ["pons"]
quote_rules   = { verified_quotes = "robinhood", rate_source = "uniswap_v3_onchain", anchor = "USDG" }
log           = { partitions = 16, retention_days = 7 }
```

Rules:
- `id` is the one name. Hostnames, env vars, FE labels derive from it (`t-{id}-…` not `t-hood-`); display names come from `display`.
- A binary refuses to start for a chain not in the registry; `check_chain`-style single-value equality becomes registry membership.
- The registry is versioned with the code and deployed as config; it is the **only** thing an operator edits to add a chain (plus secrets).

## 3. Chain adapters: per VM family, one process per chain

| | `st-adapter-svm` | `st-adapter-evm` |
|---|---|---|
| Today's code | `st-indexerd` ingest: `laser.rs` supervisor, router, lanes, venue parsers, slot ledger, resume planner | `evm-indexer`: transport (WSS logs/newHeads), `eth_getLogs` walk, Pons decoder, block-time resolver, holder transfer walk |
| Provider hot path | LaserStream `processed` (compression enabled — today it is not) | **sequencer feed** (officially documented, unused today) or WSS `logs`+`newHeads` |
| Truth path | `from_slot` resume + finalized replay beyond 20 min | `eth_getLogs` walk `[watermark+1, head−depth]` = truth (kept) |
| Identity | `(signature, top_ix<<16 \| inner_ix, sub)` — no height | `(tx_hash, log_index, sub)` — reorgs via `UndoRange`, block hash as attribute |
| Finality tracking | slot-status subscription (`filter_by_commitment=false`) → `CONFIRMED`/`DEAD`/`FINAL` markers; not-ancestor detection via parent chain | parent-hash tracker on every header; `safe`/`finalized` polled; `UndoRange(from, to)` on mismatch; markers at configured depth |
| Backpressure | byte ring; ring full ⇒ `CoverageGap` + backfill; socket never blocks | walk is pull-based; socket channel bounded with counted drops (kept) |
| Emits | `ChainEvent{ Swap \| TokenCreated \| PoolCreated \| LiquidityChanged \| Graduated \| Transfer }` + markers | same envelope; `EvmExt` for gas/log topics |
| Does **not** do | fold cards, write ClickHouse, serve HTTP, snapshot to Redis, publish frames, run backfills inline | fold candles/holders, write ClickHouse, publish `robinhood:pulse:events`, compute USD rates for serving |

Onboarding a second EVM chain = a decoder module for its launchpad (if not Pons) + a registry row + `CHAIN=base` instances. The Pons constants, verified-quote table and Uniswap V3 factory/fee tiers move from compile-time constants to per-chain registry entries (`quote_rules`), which is the last code-level chain assumption in the EVM lane.

## 4. The canonical event (chain-agnostic contract)

The prior work's envelope is kept (`research/prior-work.md`; `ingestion-architecture.md` §3 has the proto). The rules that make it chain-agnostic *without* over-normalising:

- Normalise the facts consumers reason about (swap, create, pool, liquidity, graduation, transfer) and nothing below them; raw instructions/topics go in `SvmExt`/`EvmExt`, read only by chain-aware code.
- **Amounts are raw integers + decimals + explicit quote asset, always.** The Solana implicit-SOL numeraire and the "0 decimals means 6" fallback do not exist on the event; the EVM lane's `*_known` companions become the platform rule.
- **USD is never on the event**; it is joined at read time from a named rate series per `(chain, quote_asset)`.
- Addresses are `bytes`; the WS wire stops depending on base58 never containing `|` (length-prefixed `{chain, address}` header).
- `event_key = blake3(chain ‖ tx ‖ ix_path ‖ sub)` is the dedupe key everywhere.

## 5. Chain-agnostic consumers

| Consumer | Instances | Keyed by | Chain-specific bits (injected, not coded) |
|---|---|---|---|
| `ch-sink` | one per chain | topic | family database name; table set; per-chain `insert_deduplication_token` prefix |
| `st-state` | one per chain (+ standby) | topic | venue pricing fn (`post_reserves` → price), field-class table (shared; per-VM overrides allowed), board column rules (new / final-stretch / migrated are launchpad semantics; a chain without a curve declares its own columns in the registry) |
| `st-botd` | live + paper, sharded by user later | subscribes chains of its bots | execution adapter per VM (separate track) |
| wallet writer, notifications, analytics | one per chain or shared | topic | none |
| `st-serve` | one per chain | `/{chain}/…` | none — it reads the builder's snapshot and the family database with `chain = ?` |

## 6. Storage: family database + chain key + placement

- `pulse` (SVM) and `pulse_evm` (EVM) remain the two family databases (`clickhouse-architecture.md` §3). `pulse_evm` already has `chain` first in every `ORDER BY`; `pulse` gets it with the `trades_v2` re-key (`(chain, mint, block_time, slot, signature, ix_path, sub)`), and new Solana tables already carry `chain DEFAULT 'solana'` (R11).
- Partition by month (`toYYYYMM`), never by chain: chain in the partition key multiplies parts and manufactures "too many parts" (`research/clickhouse-distributed-patterns.md` §5). Per-day `DROP PARTITION` repair becomes per-`(chain, day)` `DELETE`-by-range or a chain-scoped re-sink from the log — the repair primitive changes from "drop the day" to "replay the range".
- Placement: `ch_cluster` in the registry. Two chains that must not share a merge budget are placed on different clusters; the move is `BACKUP DATABASE … TO AzureBlobStorage` / `RESTORE` on the target plus a sink cursor reset, not a reshard.

## 7. Serving and the frontend

- Every serving route is `/{chain}/…`; Solana keeps unprefixed aliases for the skew window.
- Redis channels are `{chain}:base` with Solana unprefixed (the existing `channel_for`) — extended to `board_pulse(chain)`, `room_events(chain)`, `signals_trades(chain)`, all of which exist with zero call sites today.
- The FE reads `/chains` once, holds a `chain` in the URL (`/{chain}/token/{address}`), routes every request by chain, and never infers chain from address shape. Candle fields are `volume_quote`/`quote_usd` on the wire for every chain (the `volume_sol` rename is a correctness trap: `research/code-trace-serving-path.md` §4).
- Postgres gets `chain TEXT NOT NULL DEFAULT 'solana'` on positions, trades, watchlists, tracked wallets, alerts, intents; unique keys include `chain`. This gates "two chains in one session", not a single-chain launch.

## 8. Failure isolation between chains

| Failure in chain X | Effect on chain Y |
|---|---|
| adapter down / provider outage | none (own process, own topics, own consumer groups); X shows STALE |
| adapter floods (launch burst) | own partitions lag; shared brokers sized by gate; Y's groups unaffected |
| sink stalls on X's inserts | X's group lags; Y's sink is a different process on a different table; `parts_to_throw_insert` is per table |
| state builder OOM | own pod; own node pool if placed so |
| bad decoder deploy | X's producer epoch fenced; Y untouched |
| ClickHouse cluster down | every chain on that cluster stale for history; boards still served from builders; sinks lag |
| Redis leaf down | every chain's live frames in that region pause; ingest continues |

The shared components (brokers, ClickHouse cluster, Redis leaf, relays) are sized by the triggers in `scaling-and-capacity-model.md` §9, and each has a per-chain observability dimension so blame is attributable.

## 9. Onboarding a chain — the checklist

1. Registry row in `chains.toml` (+ provider secrets in the environment's secret).
2. Decoders for its launchpads/DEXes emitting canonical bodies, with golden-vector tests replayed from captured provider frames.
3. Topics created by the deploy (`evt.{id}.v1`, `ctl.{id}.v1`, `evt.{id}.backfill.v1`) with the registry's partition count and retention.
4. Deploy instances: adapter (+ standby if class A/B), state builder (+ standby), sink, `st-serve`; bots subscribe by config.
5. Family database rows land with `chain = id`; MV ladder is already chain-keyed.
6. FE: nothing but `/chains` returning the new row (display, native asset, decimals, columns).
7. Dashboards/alerts: templated per chain from the registry (`observability.md`).
8. Execution adapter: a separate track; the data platform does not wait for it.

Anything else that must change to add a chain is a defect in the platform, tracked as such.

## 10. What is shared vs. isolated, at a glance

```mermaid
flowchart LR
  subgraph SHARED["Shared (sized by trigger, observable per chain)"]
    BR[["JetStream cluster (per region)"]]
    CHC[("ClickHouse cluster(s) per home region")]
    RL[("Redis leaf per region")]
    WSR["ws relays · st-api · gateway"]
    REGY["chains.toml / placement map"]
  end
  subgraph SOL["Chain: solana"]
    A1["adapter-svm"] --> T1[["evt.solana.v1"]] --> S1["sink"] & B1["state (+standby)"] --> V1["st-serve-solana"]
  end
  subgraph RH["Chain: robinhood"]
    A2["adapter-evm CHAIN=robinhood"] --> T2[["evt.robinhood.v1"]] --> S2["sink"] & B2["state"] --> V2["st-serve-robinhood"]
  end
  subgraph BASE["Chain: base (future)"]
    A3["adapter-evm CHAIN=base"] --> T3[["evt.base.v1"]] --> S3["sink"] & B3["state"] --> V3["st-serve-base"]
  end
  T1 & T2 & T3 -.- BR
  S1 --> CHC; S2 --> CHC; S3 --> CHC
  B1 & B2 & B3 --> RL --> WSR
  REGY -.-> SOL & RH & BASE
```
