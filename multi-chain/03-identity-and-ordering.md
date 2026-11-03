# 03 — Identity and ordering across chains

Source: audit doc 11 B1 (adopts and details rev-2 ADR-014, accepted 2026-09-14), ADR-020 decision 2,
ADR-024 decision 5. Principle: **no identifier is meaningful without its chain**; **no cross-chain order
exists or is promised**.

## 1. Identifiers

| Concept | Definition | Canonical string | Notes |
|---|---|---|---|
| `ChainId` | registry slug; `vm_family ∈ {svm, evm}`; `chain_ref` = EVM chain id (`4663`) or Solana genesis hash, **verified against the provider at boot** | `solana`, `robinhood`, `base` | first component of every key; matches the existing `chain LowCardinality(String)` columns, so `token_card`, wallet tracker and `pulse_evm` stay compatible; an unknown chain **fails closed** (ADR-020 d5) |
| `AssetId` | `(chain, asset_ref)`; Solana: mint, base58, case-sensitive; EVM: 20-byte address, **lowercase hex with `0x`**; native asset = reserved `asset_ref = "native"` per chain | `solana:So111…`, `robinhood:0xabc…`, `robinhood:native` | EIP-55 casing is display-only; parse once at the edge; never compare raw user strings; CAIP-19 mapping optional for external APIs (not verified) |
| `AccountId` | `(chain, address)`, same codec | `robinhood:0xdef…` | the same EOA exists on every EVM chain, but balances, nonces and positions are per chain |
| `PoolId` / `VenueRef` | `(chain, venue_id, pool_ref)`; `pool_ref` = pool address (v3), `bytes32` PoolId (Uniswap v4 hooks), curve address (Pons: one curve contract per token) | `robinhood:pons:0x…` | a single `address` type is insufficient |
| `TxRef` | Solana signature (64 B) or EVM tx hash (32 B) | `solana:5Kx…`, `robinhood:0x…` | |
| `UserWallet` | `(user_id, vm_family, address)` | | one EVM wallet serves all EVM chains; positions carry `chain` |
| `BlockRef` | Solana `(slot)`; EVM `(block_number [L2], block_hash, parent_hash)` | | EVM: L2 number from the header, **never** contract `block.number` |

Numeric domain: raw amounts as unsigned integers — `UInt64` lamports on SVM, `UInt256`/`Decimal(76,0)` on
EVM — with `decimals` on every row (the pipeline already stores `token_decimals`, migration 0023).

## 2. Event identity (ADR-014 confirmed; byte layout from doc 11 B1.1)

```
event_id = blake3_128( chain_slug_bytes || 0x00 ||
                       tx_ref_bytes      ||     # signature (64 B) | tx hash (32 B)
                       position_u32      ||     # SVM: ix_path hash | EVM: log index WITHIN the tx receipt
                       ordinal_u16       ||     # nth same-kind event in that instruction / log group
                       kind_u8 )
```

- Height-independent on every chain: a re-included EVM transaction keeps its id; consumers update height
  and `block_hash` (latest confirmed placement wins).
- **EVM `position` is the log index within its transaction receipt, not the block-scoped `logIndex`.**
  JSON-RPC `logIndex` changes when the same tx lands in a different block [Inferred; standard Ethereum
  behaviour, not re-verified on Robinhood]. Computing it needs `receipt.logs[i]` order, which
  `eth_getBlockReceipts` gives and a bare `eth_getLogs` response does not guarantee without grouping by
  `transactionHash`. **This forces receipt-aware fetching and changes the provider cost model** (X3, X4).
- Account-derived events (Solana holders, pool state, Pyth): `H(chain, pubkey, slot, write_version, kind)`.
  EVM has no counterpart; balances derive from `Transfer` events (identity = the log event) plus optional
  `balanceOf` reconciliation keyed `H(chain, token, holder, block_number, kind)`.
- Arbitrum retryable tickets and ArbOS internal txs have hashes and receipts but usually no logs of interest:
  noise, not a separate identity class [Inferred].
- Enrichment is data, not lookup: oracle price, decimals, metadata are logged events (or their inputs
  recorded) so a rerun is deterministic. ft-1's USD price from on-chain windows + Coinbase fallback
  (`quote_usd.rs:446`) is non-deterministic across reruns unless logged.
- Replaces: ft-1's in-RAM insert-once set on `(block_number, log_index)` (PA-11-05); Solana's `event_index`
  ordinal with per-venue offsets and no instruction path.

## 3. Ordering key

```
ChainCursor
  SVM: (slot u64, tx_index u32, ix_path, ordinal)
  EVM: (block_number u64 [L2], tx_index u32, log_index_in_block u32, ordinal)
```

- Total order **within one chain only**. Cross-chain views (a wallet's PnL in USD across chains) are
  computed at read time from per-chain, per-height facts — never a cross-database ClickHouse join on the hot
  path.
- The ordering key is not time. L2 block timestamps are "equal to or greater than the previous"; at ~10
  blocks/s many blocks share a second. `block_time` stays a derived attribute (ft-1 cached header times and
  dropped them on session end, `block_time.rs:109-124`).
- Sort key generalises from `(mint, slot, signature, event_index)` to **`(chain, asset, height, tx_ref,
  position)`**, `height` = slot or L2 block number. Applies to **new** tables (`pulse_evm.*`, new rollups);
  existing Solana tables are not relaid until a second EVM chain exists (ADR-020 d3, ADR-027 d5).

## 4. Partitioning, ordering boundary, state ownership (doc 11 B3, ADR-024 d5)

| Item | Rule | Reason |
|---|---|---|
| Routing / partition key | `hash(chain, asset)` for token-scoped events; `hash(chain, account)` for wallet-scoped lanes; multi-asset transactions go to the **primary asset's** partition | per-token order is enough for folds; the Solana hot-token peak (92 trades/s, Sept) is subscriber skew, not event skew; same key a later leased pool or key-range split needs |
| Ordering boundary | per `(chain, partition)`; cross-token outputs (boards, cohorts) advance on **complete heights** only | ADR-014 §3 |
| State ownership | one owner per `(chain, asset)` at a time: the chain's state builder (the chain's indexer process); consumers read via frames/APIs | today Solana's registry owns state inside `st-indexerd`; ft-1 owned a ported copy inside `evm-indexer` |
| Wallet-scoped state | keyed `(user_id, chain, address)` | bots, positions |
| Replay | per chain from that chain's cursor; idempotent by `event_id` | ft-1's insert-once set does not satisfy this |

## 5. Where the chain appears in every interface

| Surface | Today | Target |
|---|---|---|
| WS rooms | `{mint}` | `{chain}:{token}`; streams `room:{chain}:{mint}`, `bar:{chain}:{mint}:{res}`, `holders:{chain}:{mint}`, `price:{chain}` (ADR-032) |
| WS envelope | `seq`/`useq`/`bar_seq`, `epoch` ignored by `RoomSeqTracker` | `(chain, stream, epoch, seq)` on every frame class |
| API routes | `/pulse/*` | `/{chain}/pulse/*` (rev-2 ADR-006; `st-market` path ADR-008/028) |
| Redis channels and keys | bare | `{chain}:` prefix; per-bucket room channels hashed on `(chain, mint)` |
| ClickHouse | `pulse.*` no chain axis; `token_card`, `wallet_tracker` chain-first | `pulse_evm.*` chain-first; Solana relayout deferred |
| Postgres bot tables | `mint TEXT`, unique on `(bot_id, mint, side, slot)` | `chain` nullable, backfilled `solana`; unique `(bot_id, chain, mint, side, height)` built concurrently, violations counted before enforcing (ADR-020 d6, ADR-029 d4) |
| Metrics and alerts | no `chain` label anywhere (PA-13-01) | `chain` first label on every series and alert; closed set ≤ 8 chains (ADR-030) |
| Secrets | one 89-key Secret | EVM keys in their own per-service Secret (ADR-035) |

Rule from ADR-020 acceptance: every new metric, alert, key, channel and table for an added chain carries
`chain` as the first dimension; **a CI check rejects bare keys in new code**.

## 6. Open points on identity

- Whether `logIndex` semantics on Robinhood's Nitro match standard Ethereum (block-scoped): [Inferred], verify in X3.
- Trader attribution on EVM (`tx.from` vs router `msg.sender` vs `Swap` recipient vs ERC-4337 bundler): a
  rule per venue decoder is needed; nothing chosen (A6 #23).
- Stock-token representation (non-ERC-20?) would need an asset model beyond `AssetId` (Q1, Q4).
