# 02 — What breaks when a second chain is added to today's design

Source: audit doc 11 §A6 and §B1.3, doc 12 §5 and rows FM-IN-13 / FM-RM-12 / FM-BX-20. Grep counts are
`git grep -w` over `crates/**/*.rs` at d0dc05d9a; they show where the vocabulary lives (what a refactor must
touch), not defects.

## 1. The 24 Solana assumptions that fail on Robinhood Chain (doc 11 A6)

| # | Solana assumption | Where | On Robinhood | Sev |
|---|---|---|---|---|
| 1 | token id = 32-byte `Pubkey` (`TokenMint(pub Pubkey)`; `Pubkey` 5,770 hits, `solana_sdk` 859) | `st-common/src/types.rs:47-84` | 20-byte address cannot be represented; the whole bus, registry and API types are Solana-typed | P1 |
| 2 | order by `slot` (19,319 hits); CH key `(mint, slot, signature, event_index)` | `0092:247` | block number plays the role; many blocks per second; shared timestamps | P1 |
| 3 | event id = `(signature, event_index)`, a per-tx ordinal with per-venue offsets | `0092:247` | EVM identity is `(tx_hash, log position)`; ft-1 used `(block_number, log_index)` without `tx_hash` | P1 |
| 4 | signature = 64-byte base58 (`Signature` 315 hits) | everywhere | 32-byte hex hash; length/encoding checks and URLs differ | P2 |
| 5 | commitment `processed/confirmed/finalized` (75 hits); fold at `processed` | registry | no commitment levels; tiers are soft/depth/posted | P1 |
| 6 | fork = slot skip, dead-slot status stream; main's `SlotGate` is a deploy-handover **writer** gate | `slot_gate.rs:1-40` | needs a parent-hash continuity tracker; name clash with ADR-009's finality gate (PA-11-15) | P2 |
| 7 | holders from account updates (stream B); pool state and Pyth from accounts | registry | balances only as `Transfer` log deltas or `balanceOf` calls; ft-1's snapshot rewrites cost 300× trade bytes | P1 |
| 8 | instruction decoding by program id + IDL | `parsers::*` | log decoding by contract address + topic0 + ABI; proxies/upgradable contracts | P1 |
| 9 | launch = instruction creating mint + bonding-curve PDA | pump.fun, DBC parsers | launch = factory emits `TokenLaunched`; one curve contract per token (Pons) | P1 |
| 10 | stream = LaserStream gRPC with slot replay + status stream | `laser.rs` | `eth_subscribe newHeads/logs` on WSS or sequencer feed; replay = `eth_getLogs` ranges | P1 |
| 11 | reconnect = SDK rewind, no consumer dedupe | | WSS drop = gap; Alchemy resets WSS 5–12 min into a pass | P1 |
| 12 | native unit lamports u64, 9 dec (`lamports` 3,495 hits) | st-api 1,791×, st-db 1,243× | wei is 18 dec → 256-bit or decimal; USDG likely 6 dec | P1 |
| 13 | quote leg WSOL/USDC; SOL/USD from Pyth account | `oracle.rs` | WETH/USDG pools; ft-1 used on-chain V3 `Swap` windows + Coinbase fallback (non-deterministic, `quote_usd.rs:446`) | P1 |
| 14 | priority fee / Jito tip buys inclusion | executor | FCFS sequencer: fee does not buy ordering | P1 (exec) |
| 15 | blockhash expiry bounds tx life (`last_valid_block_height`) | `st-engine` | tx lives until its nonce is consumed; same-nonce replacement; pending-nonce management per wallet | P1 (exec) |
| 16 | routing via Jupiter and direct venue builders | swap executor | Uniswap v3/v4 router, Pons curve contracts, Permit2/approvals; no aggregator chosen | P1 (exec) |
| 17 | signing: Privy Solana or local bot keystore; **0 hits for ethereum/eip155/evm/secp in `st-signing`** | `privy.rs` | secp256k1 signer + EVM tx builder are new; Privy EVM support [Unknown] | P1 (exec) |
| 18 | one Solana wallet per user; `bot_trades`, `watchlist`, `user_positions` hold `mint TEXT` with no chain | migrations | a Robinhood position cannot be held without ambiguity | P1 |
| 19 | PG idempotency `UNIQUE(bot_id, mint, side, slot)` | `20260428000001:25` | `slot` means block; two buys by one bot in one L2 block are both legitimate | P2 |
| 20 | Redis keys have no chain prefix (`tokens:txs:`, `token_card:`, `pulse:events`, `bots:events`, `signals:trades`, `rt:useq:tok:`…) | `redis_keys.rs` | only `origin/robinhood` has `<chain>:` channels | P2 |
| 21 | WS rooms keyed by mint | `st-ws/src/manager.rs` | `{chain}:{token}` rooms needed; ft-1 relayed via `WS_CHAINS` on the branch only | P2 |
| 22 | metadata: Metaplex/IPFS/DAS | enrichment | ERC-20 `name/symbol/decimals` via `eth_call`; Pons socials selector `0x53cd512a` | P2 |
| 23 | `Trade.maker` = fee payer / signer | parsers | `tx.from`, router `msg.sender` and `Swap` recipient differ; ERC-4337 sender is a bundler or smart account; attribution rule per venue | P2 |
| 24 | failed txs excluded from streams (`exclude_failed_txs`) | provider block | receipts include failed txs; reverted txs emit no logs, but fee/gas facts need receipt `status` | P3 |

## 2. Where identifiers collide (doc 11 B1.3)

Solana vs EVM **cannot collide by accident**: a `0x…` string contains `0`, which is not in the base58
alphabet, and lengths differ. **Two EVM chains collide**: the same 20-byte address exists on Robinhood and
Base (CREATE2/vanity deploys, canonical bridged tokens, the same stablecoin pattern), and EIP-55 vs lowercase
casing splits one asset into two keys.

| Current key | Solana vs EVM | Robinhood vs another EVM chain | Verdict |
|---|---|---|---|
| Redis `token_card:{mint}`, `tokens:txs:{mint}`, rooms `{mint}` | cannot collide | **collide** | `{chain}:` prefix before a second EVM chain |
| `pulse.trades_v2` RMT `(mint, slot, signature, event_index)` | no collision; but `slot`/`signature` carry block/hash | row collision practically never; **aggregates mix chains** | add chain first |
| `candles_1m (mint, ts)`, `mint_daily (mint, day)` | different domains | **AggregatingMergeTree merges two chains' candles into one row** | P1 hazard on 2nd EVM chain |
| `holder_state (mint, owner)` | different domains | same wallet, same token address on two chains: merged | same |
| `token_card (chain, mint)` | already keyed | OK | keep |
| PG `bot_trades UNIQUE(bot_id, mint, side, slot)` | `mint TEXT` holds either | effectively impossible, semantics wrong | add `chain` |
| `signals:*`, `bots:events`, `pulse:events` channels | no chain in payload | frames from two chains share one channel | prefix or `chain` field (ft-1 chose prefix) |
| `pulse_evm (chain, token, block_number, tx_hash, log_index)` | n/a | OK by construction, but block-scoped `log_index` changes on re-inclusion | replace position with within-tx index |
| ft-1 insert-once `(block_number, log_index)` | n/a | loses to orphan/canonical swap | replace with `event_id` |

Also: the `price:updates` consumer parses with `Pubkey::from_str`, so EVM addresses would be **silently
dropped** (FM-RM-12).

This is why ADR-020 defers the Solana relayout: Robinhood alone cannot collide with Solana; the relayout of
`candles_1m`/`mint_daily`/`holder_state`/`trades_*` to `(chain, …)` is triggered by the **second EVM chain**.

## 3. Failure rows a second chain widens under today's shared design (doc 12 §5)

Of 102 rows in the failure matrix, **32 widen, 37 partly, 33 do not** [Inferred]. The "Yes" rows cluster on
five shared planes; these, not raw volume (Robinhood ≈ 7 % of Solana's trade rows, Sept), set the isolation
decision:

| Shared plane | Rows | Why it widens |
|---|---|---|
| One indexer process, one receive path, one lane 0, one heap | FM-IX-01/04/06/08/12/13, FM-IX-09, FM-IX-15 | a second chain's cards (15.2 KB each), pinned router txs, replay bursts, poison events and DDL freezes share fate with Solana; 100 k Robinhood tokens ≈ +2.7 GB RSS in a pod with 3.9 GiB headroom |
| One ClickHouse instance and disk, no backup | FM-PS-01/02/03/04/05/06/08 | a second tenant on the unreplicated store; `pulse.*` sort keys without chain merge equal addresses |
| One Redis, no chain id, no auth | FM-RM-01/02/03/08/09/12 | every key and channel is bare; `swap:idem` has no chain namespace; the 85 %-full instance is the bus |
| One Postgres pool, no `chain` column | FM-BX-08/13/15, FM-BX-20 | more bots on 20 server connections; idempotency keyed on `slot` |
| One provider budget, no second vendor | FM-IN-04/09/10/13 | a shared key couples chains; EVM provider has its own unknown CU limits |
| Edge, secrets, alerts, WS | FM-SO-01/03/09, FM-WS-05 | new unauthenticated cost surface; EVM keys in the shared Secret; alerts without `chain`; every ws pod receives every chain's firehose |

## 4. Rows that are new, not widened

| Row | Mechanism | Invariant | Mitigation (design) |
|---|---|---|---|
| **FM-IN-13** EVM reorg loses or duplicates logs (P1, score 9.6) | key without `tx_hash`; `removed:true` ignored; `block_hash` dropped; depth 8 unmeasured | D1, D7 | `event_id` with within-tx position; retract on `removed`; tiers T0/T1/T2 (05-finality-and-reorg.md) |
| **FM-RM-12** cross-chain namespace collision in Redis (P1, score 8.1) | bare keys/channels; `price:updates` drops EVM addresses; EVM addresses alias across EVM chains | D7 | `(chain, canonical address)` prefix; per-chain channels |
| **FM-BX-20** cross-chain transaction state mismatch (P1, score 5.4) | no EVM signer, nonce manager, router; idempotency on `slot`; replacement txs | I1, I3, D7 | per-chain executor, nonce manager, intent table with `chain` (ADR-029) |

## 5. What this implies

1. Identity must change **before** the second chain, not after (R-25 in Phase 2): `ChainEvent` + `event_id`
   dual-computed against today's key for 7 days on the tee, then the key change.
2. Robinhood gets **its own tables, prefixed channels and a `chain` column in Postgres**; Solana's tables are
   left alone until a second EVM chain exists (ADR-020 decision 3).
3. The shared planes are fixed **once, for every chain**, in Phase 0/1 — the same 17 of the top-20 failure
   rows are fixed identically under every architecture option (doc 15 PA-15-01). That work, not the indexer
   redesign, is the isolation program.
4. Execution (rows 14–17) is a separate problem from ingestion and is not built unless Part C Q2 says "trade".
