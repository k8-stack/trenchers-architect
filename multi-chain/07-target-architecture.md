# 07 — Target architecture with two chains

Source: audit doc 17 §1, §2, §4, §5, §6; ADR-018, 020, 021, 022, 027, 032. Diagram:
<https://claude.ai/artifact/9CEFo2K4ZRKtu5xomDXeu7> (same content as the Mermaid below, drawn). Legend
throughout: solid = exists today and is kept; dashed = new or changed.

## 1. The shape

Option D now, B as destination, no broker (ADR-018/019). Today's shape with five structural changes — money
and security state out of Redis into Postgres; the registry mirror off the bus instance; a second ClickHouse
server plus a backup; a ring-and-spill in front of the indexer's routers with a writer decoupled from DDL;
**a process per additional chain with chain-first keys**. Everything else is unchanged or flag-gated.

```mermaid
flowchart LR
  subgraph SOL[Solana domain · own process, heap, lanes, writer, lease, provider budget]
    HEL[Helius LaserStream A + ams failover<br/>credit budget + breaker] --> RING[ring + bounded spill]
    RING -.-> ROUTE[router key = chain + primary mint<br/>P=32 static over 4 workers]
    ROUTE -.-> IDX[st-indexerd solana<br/>DecodeContext, ChainEvent in-process]
  end
  subgraph RH[Robinhood domain · same isolation · READ-ONLY, DARK FIRST]
    PRV[EVM provider: newHeads WSS + eth_getBlockReceipts<br/>own CU budget + breaker, 2nd endpoint] -.-> RIDX[st-indexerd robinhood<br/>EVM adapter: Transport, VenueDecoder, FinalityTracker]
  end
  IDX -.-> WQ[writer queue + WAL<br/>decoupled from CH_* DDL] --> CH[(ClickHouse A<br/>pulse.* trading volume)]
  IDX --> BUS[(Redis bus<br/>pub/sub frames + TTL caches only<br/>per-bucket channels, chain prefix)]
  IDX -.-> MIR[(redis-mirror<br/>own instance, boot cache, epoch-tagged)]
  IDX -.-> PG
  RIDX -.-> CHB[(ClickHouse B<br/>pulse_evm.* chain-first + wallet_tracker.* + wt.*)]
  RIDX -.-> BUS
  WT[wallet-tracker walker] -.-> CHB
  BUS --> WSS[st-ws-server ×2<br/>rooms chain:mint, envelope chain/stream/epoch/seq] --> FE[Browsers via Cloudflare]
  BUS --> BOTD[st-botd ×1 · Postgres lease<br/>ExecutionAdapter solana now, evm on Q2]
  BOTD --> PG[(Postgres · authority<br/>ledger, intents, revocation, botcmd, lease, epochs · chain column)]
  API[st-api ×2 · pool budget · auth cache<br/>/{chain}/pulse/*] --> PG
  API --> CH
  API -.-> CHB
  WSS -.-> PG
  CH -.-> BKP[(backup · separate account)]
  CHB -.-> BKP
```

Not drawn: Cloudflare detail, st-ai, st-mcpd, st-labd (unchanged apart from pool budgets and
NetworkPolicies); the raw spool and canonical log (gated on T-det, ADR-031); observability (attaches to
every component, ADR-030).

Kept: LaserStream + `from_slot` + `gap_heal`; four-worker fold over one registry; ClickHouse as history;
Redis pub/sub for frames; ws-server design (one socket, three planes); botd single replica; writer queue +
48 GiB WAL. Refused with the number that refuses it: broker (8.9 k Redis cmd/s, 0.165 core), `st-state` out
of process (boot 227 s undecomposed), canonical log before E9, per-chain CH/Redis by default (7 % volume),
regional WS fan-out, ledger microservice, actor-per-token, second socket.

## 2. The indexer process, per chain (doc 17 §2)

Both chains run the same stage code; the adapter below `ChainEvent` differs.

| Stage | Bound | Overload policy | Solana today → target | Robinhood |
|---|---|---|---|---|
| 1 receive | byte-bounded ring; spill to disk | socket never blocks; shed order: pre-warm room folds → replaceable publication → nothing else; never money-path updates | `send().await` stalls recv (PA-03-02) → ring + spill (2b) | same ring; `newHeads` + receipts as frames |
| 2 route | per-partition queue | a full partition blocks only its assets | 4 lanes + lane 0 for multi-mint → key `(chain, primary mint)`, P=32 static (2a) | key `(chain, asset)` / `(chain, account)`; router/aggregator events to the primary asset's partition (ADR-024 d5) |
| 3 fold | worker CPU | control lane never queued behind trades | sweeps off workers (2d), parse pre-dispatch (2e), `DecodeContext` (S5) | same fold code; price derivation per venue; holders from `Transfer` deltas |
| 4 persist | 100 k queue + 48 GiB WAL | pause on DDL, spool, repay via heal | 269 s freeze on `CH_*` flip → writer pauses, fold runs (S2) | own writer to CH B, confirmed-only (T1) |
| 5 publish | broadcast 16,384 | coalesce replaceable classes only (ADR-032) | stop folding pre-warm rooms nobody views (S7) | `robinhood:*` per-bucket channels |
| cards | RSS | evictor tiers (2c); parking on T-mem | 24 GiB limit; parking shadow after E5–E7 | ≈ 75 k cards × 4.62 KB ≈ 0.35 GB [Modelled] |
| finality | – | – | confirmed-slot gate exists for the sink; processed phantoms reach live consumers (FM-IN-12) | `FinalityTracker` T0/T1/T2, `Undo` on `removed:true` |
| control | – | – | leader + warm standby, Redis lock, Postgres epoch arbiter | own lease and epoch row per chain (W5 per chain) |
| read plane | – | – | terminal HTTP leaves the ingest process in Phase 2 (ADR-028) | the same read process serves `/{chain}/…` |

Stages 3 and 5 share one process until T-pub. Every parsed event also carries `event_id` beside the existing
row key for 7 days (S1) so the 1:1 check precedes any key change.

## 3. Data ownership per store (doc 17 §4, ADR-034 rules: one writing service per table; per-service pool budget; append-only logs out of Postgres)

| Store | Holds | Writers | Chain rule |
|---|---|---|---|
| **Postgres** (authority, Supabase, PITR to verify) | bot ledger (`bot_trades`, positions, bots, claims, attempts), wallet balances/deposits/fees/points, **new:** `order_intents`, swap idempotency, `account_state` revocation, `botcmd` queue, bot lease, leader epochs; flags, whitelist | botd owns ledger writes; st-api owns notifications and user state; wallet-tracker owns tracked-wallet history | `chain` column nullable, backfilled `solana`, before any EVM bot; unique index gains `chain`; `UserWallet = (user_id, vm_family, address)` |
| **ClickHouse A** (trading) | `pulse.trades`, candles, `mint_daily`, `trader_pnl_daily`, `token_card`, `holder_state`, cohorts, creates, coverage | Solana indexer | stays Solana-only and chain-less until a second EVM chain; `token_card` already `(chain, mint)` |
| **ClickHouse B** (second server, new) | `wallet_tracker.*`, `wt.*` (off the trading disk), **`pulse_evm.*`** chain-first keys with `event_id`, `tracked_wallet_trades` history | wallet-tracker; Robinhood indexer | own CPU, merges, disk, lane users; backed up from day one |
| **Redis bus** (disposable) | pub/sub frames, TTL caches, interest sets, non-money rate limits | all services, authenticated per service (ADR-035) | `{chain}:` prefix on every channel and key; per-bucket room channels hashed on `(chain, mint)`; `noeviction` until the last durable item has left |
| **redis-mirror** (new) | registry snapshot + ledger, byte-budgeted, epoch-tagged, rebuildable from CH `token_card` | each chain's indexer leader | per-chain key space; a Robinhood mirror ≈ 0.35 GB |
| **Backup** (new, separate account) | CH A + CH B daily, throttled; one restore drill on the lab cluster | – | includes `pulse_evm` from day one |

Rule for a chain-N database: a family database per VM family on CH B (`pulse_evm` for all EVM chains, chain
first in every key); not a server per chain unless T-chain.

## 4. Redis and messaging with a `chain` (doc 17 §5)

| Path | Target store | Durability | Chain handling |
|---|---|---|---|
| `pulse:events`, `room:events`, `board:pulse` | Redis pub/sub | at-most-once; repaired by `seq`/keyframe/resync | `{chain}:` prefix; per-bucket channels |
| `price:updates`, `blockhash`, `fee`, `tip` | pub/sub | last value wins | `price:{chain}`; the consumer must stop parsing with `Pubkey::from_str` (FM-RM-12) |
| `signals:trades` | pub/sub | at-most-once; botd gates on age (I5) | `chain` in the frame |
| `botcmd` | **Postgres queue** (`FOR UPDATE SKIP LOCKED`), Redis as wake-up | at-least-once, apply-once | `chain` on the bot row |
| `swap:idem`, `swap:intent` | **Postgres `order_intents`** | exactly-once claim; **fails closed** | `chain` in the claim key |
| `auth:revoked` | **Postgres `account_state`**, Redis cache | fails closed on authority error | chain-agnostic |
| Leader locks | Redis lock, **Postgres epoch as arbiter** | advisory lock; correctness from the epoch | one lease and epoch row per chain |
| Registry mirror | `redis-mirror` | disposable | per chain |
| Sole-copy cursors (`backfill7d:*`, `heal:*`, `closed_mints`) | Postgres control tables | durable | per chain |

## 5. WS distribution with a `chain` (doc 17 §6, ADR-032)

- Envelope `(chain, stream, epoch, seq)` on **every** frame class; `stream` ∈ `board`, `room:{chain}:{mint}`,
  `bar:{chain}:{mint}:{res}`, `holders:{chain}:{mint}`, `user:{id}`, `signals`, `price:{chain}`.
- Recovery: a hole or a new epoch resyncs **that stream only**; the receiver counts
  `ev_lost_total{reason=seq_gap}`.
- Never coalesced: trades, `terminal_trade`, retractions, marks/dev_tokens/callouts, per-user facts, control.
  May supersede within a visible chain: live candles (`bar_seq`), holders (`holder_seq`), board ticks. May
  coalesce at 100 ms: replaceable state (price, token stats, absolute balances).
- Interest routing at the publisher: per-bucket channels hashed on `(chain, mint)`; a pod subscribes only to
  buckets with watchers (removes the 91 % `no_subscriber` discard).
- **Per-chain room budgets** from day one (`max_rooms_per_session` 5; 2,000 warm rooms per chain) so a hot
  Robinhood room cannot starve Solana frames.
- If Q7/Q8 choose provisional display: a `corrected` frame kind is added.

## 6. Observability with a `chain` (ADR-030)

Labels `chain`, `adapter`, `plane`, `stage`, `reason`, `lane` as closed sets (≤ 8 chains); counters `ev_in`,
`ev_out`, `ev_rejected{reason}`, `ev_dup`, `ev_lost`, gauge `ev_inflight`; conservation rule per (chain,
plane, stage); per-block dual-entry ledger per plane; adapter metrics (04 §4); 1-in-10,000 hash-sampled
traces to Loki/ClickHouse (Tempo is down); every alert carries `chain`; a synthetic page per chain proves the
pager path before exposure (R-36).

## 7. What a chain is, operationally

A chain is a **registry entry** (`chains.toml` in git, validated in CI; rev-2 ADR-006/016): slug,
`vm_family`, `evm_flavour`, `chain_ref` verified at boot, timing (observed, never hard-coded), finality
model and depth N, native unit/decimals, quote assets, venues (decoder id + addresses/topics), providers
(≥ 2) and budgets, ClickHouse placement, capacity class, `enabled`. Services refuse to start when `CHAIN=` is
missing or disabled, when the provider-reported chain id differs, when the registry schema is newer than the
binary, or when the Postgres epoch mint fails. Disabling the entry is the rollback for everything up to
exposure.
