# 11 — Robinhood Chain and the chain-neutral model

Status: DRAFT · 2026-10-29 · Stream 11 (brief PHASE 6) · Sources: `solana-terminal` main `d0dc05d9a` (2026-10-29), `origin/robinhood` tip `a8e025622` (2026-09-14) and trace SHA `379403d60`, `architect/data-platform/` rev 2 (2026-09-14), web pages accessed 2026-10-29 (quotes in `evidence/11-multichain/web-sources-2026-10-29.md`).

Label key: [Verified] [Inferred] [Hypothesis] [Unknown] per CONVENTIONS §3. Prior-package claims are re-labelled by what I re-checked today; anything I did not re-check is marked "[Verified in 09-14 package]" and is stale by 45 days.

## Summary

1. "Robinhood integration" in the plan of record means **Robinhood Chain**, a public chain, not the Robinhood brokerage. The brief says only "first additional chain/environment" (`00-BRIEF.md:14`). The code that exists targets chain id 4663 and one launchpad (Pons). Whether the product also wants Robinhood-issued stock tokens, or trading (writes), is not stated anywhere I could find. Part C lists the exact questions.
2. Robinhood Chain is a permissionless Ethereum-compatible L2 on Arbitrum's Orbit stack ("Arbitrum Dedicated Blockchains"), ETH gas, first-come-first-served sequencer, mainnet 2026-07-01, chain id 4663. It has **no independent stream product** for third parties beyond JSON-RPC/WSS (Alchemy recommended), a public sequencer feed and a delayed feed. It is an EVM log-decoding problem, not a Geyser/gRPC problem.
3. Finality is two-tier plus a third that does not matter for display: soft (sequencer, sub-second, depends on sequencer honesty), parent-chain-posted (about 12–15 min, Arbitrum docs), and a 6d 8h fraud-proof challenge window with 2 whitelisted validators (L2BEAT: "not even a Stage 0 project").
4. Block time is **not documented**. Robinhood-adjacent sources claim "100ms latency"; the 2026-09-14 measurement was 101.5 ms/block, about 145 tx/s, 4.63 logs/tx (~750 logs/s). Order and identity must never use timestamps (blocks can share one) and never `block.number` inside contracts.
5. The existing ft-1 lane is a sibling stack frozen at 2026-09-14: 317 commits on `origin/robinhood` not in main, 11,004 commits on main not in `origin/robinhood`, merge base `232a2f0c2` (2026-09-09). Main has **no** chain abstraction in its core types (`TokenMint(pub Pubkey)`), no `chain` column in any Postgres migration, and most `pulse.*` ClickHouse sort keys have no chain axis. Only `token_card` and the wallet tracker carry one.
6. I list 24 Solana-specific assumptions that break on an EVM chain (§A6). The worst: the 32-byte `Pubkey` wrapper on the internal bus, `slot` as the universal ordering column (19,319 word matches of `slot` in `crates/*.rs`), the `(mint, slot, signature, event_index)` ClickHouse key, account-update-derived holder balances, and `lamports` arithmetic (3,495 matches).
7. Model (Part B): identity is `(chain, family-canonical address)`. EVM addresses are **not unique across EVM chains** (same CREATE2 address can be a different token, or the same token bridged), so address-only keys collide between Robinhood and Base; they cannot collide between Solana and EVM, because a `0x…` string contains `0`, which is not in the base58 alphabet. Events are keyed by `H(chain, tx ref, in-tx position, ordinal, kind)`; ordering key is a per-chain `ChainCursor`; no cross-chain order exists or is promised.
8. Isolation: measured numbers say Robinhood's *chain* is about 7 % of Solana's trade-row rate (derived, §B7, stale), but running it as a sibling stack cost one dedicated D4ps_v6 node at 1.19 cores and 5.9 GiB (09-14). The shared-vs-per-chain choice is therefore driven by failure domains and ClickHouse/Redis headroom, not by raw volume. That choice is for docs 15–17; §B7 gives the numbers each option needs.

## Scope and method

In scope: what the chain is, what ft-1 assumed, what breaks, the identity and adapter models, finality/replay/isolation analysis, open product questions.
Out of scope: choosing a broker or final architecture (docs 15–17), capacity pricing (16).
Method: read prior package (`architect/data-platform/multi-chain-architecture.md`, ADR-006/009/014/015/017, `research/code-trace-evm-lane.md`, `external-research.md`, `competitors-and-indexers.md`, `architecture-review.md` "do not build" list) and memory notes; re-ran today: branch distance, grep for chain-aware types, migration/ClickHouse key check at `d0dc05d9a`; fetched primary pages for chain facts. Streams 05–07 were not written when I started, so workload numbers are the 2026-09-14 package numbers and are marked stale. `architect/multi-chain-data-platform-final-architecture.md` is not in the architect root; copies exist only under `architect/.claude/worktrees/agent-*/` and I did not rely on them (memory records it at commit `6eac68d`). The independent review and the final doc's decisions are cited through the memory notes `multi-chain-data-platform-architecture.md` and `multi-chain-platform-independent-review.md`.

---

## Part A — Facts

### A1. What Robinhood Chain is

| Fact | Value | Source / label |
|---|---|---|
| What | "a permissionless, Ethereum-compatible Layer-2 blockchain" | https://docs.robinhood.com/chain/ , 2026-10-29 [Verified] |
| Stack | "built on Arbitrum Dedicated Blockchains, a modular Layer-2 framework"; L2BEAT: "an Arbitrum Orbit Layer 2 operated by Robinhood" | same; https://l2beat.com/scaling/projects/robinhood [Verified] |
| Settlement / DA | "All of the data needed for proof construction is published on Ethereum L1" (calldata or EIP-4844 blobs per Arbitrum sequencer doc) | L2BEAT 2026-10-29; https://docs.arbitrum.io/how-arbitrum-works/sequencer [Verified] |
| Sequencer | single operator, "first-come, first-served sequencing model"; raising fee "does not move" a tx ahead | docs.robinhood.com/chain/ and /differences-from-ethereum/ [Verified] |
| Sequencer risk | "There is no guaranteed mechanism to have transactions included if the sequencer is down or censoring." | L2BEAT [Verified] |
| Validation | "Fraud proofs only allow 2 WHITELISTED actors"; "not even a Stage 0 project"; "6d 8h challenge period" | L2BEAT [Verified] |
| Fee token | ETH. Fees = "L2 execution gas plus an L1 data (calldata) fee" | /chain/ and /differences-from-ethereum/ [Verified] |
| Mainnet | live; Arbitrum blog dated 2026-07-01 "Robinhood Chain mainnet is live"; testnet public 2026-02-10 (L2BEAT via data-platform E §2.13) | https://blog.arbitrum.io/robinhood-chain-mainnet/ [Verified] |
| Chain id | mainnet 4663, testnet 46630 | https://docs.robinhood.com/chain/connecting [Verified] |
| Block time | Not documented. Blog: "Configurable block times and preconfirmations to achieve 100ms latency." Measured 101.5 ms/block on 2026-09-14 (200 random blocks over 24 h) | blog; `research/competitors-and-indexers.md:382` [Verified-in-09-14-package, stale] |
| Throughput | ~851 K blocks/day, ~12.5 M tx/day, ~145 tx/s, 4.63 logs/tx, ~750 logs/s | `research/competitors-and-indexers.md:382` [stale] |
| Execution client | "Runs Reth" claim has no primary support; Nitro is Geth-based per Arbitrum docs | `external-research.md` row "Robinhood Chain" [Verified as unsubstantiated] |
| Account abstraction | "first-class support for ERC-4337" | /chain/ [Verified] |
| Token standards | Not stated on the Robinhood docs. ERC-20 is what the Pons lane decodes (`Transfer` logs). Stock tokens: Robinhood began "bringing tokenized U.S. stocks and ETPs to market on Arbitrum One" for EU customers; token standard/contract design of Robinhood-chain stock tokens **not established** | Arbitrum blog; [Unknown] |
| Explorer | robinhoodchain.blockscout.com | /connecting [Verified] |

Contract and L1 facts I could not obtain today: the L1 settlement chain is Ethereum (DA statement) but the page does not name the rollup contract addresses; I did not look them up. Not needed for the pipeline.

### A2. Finality and reorg model

Primary statements:

- Robinhood: "Transactions receive a fast soft confirmation from the sequencer." Hard finality after posting to and confirmation on Ethereum. (`/differences-from-ethereum/`)
- Arbitrum: "Soft finality refers to the preliminary confirmation of transactions based on the Sequencer's real-time feed." "The confirmations are provisional and rely on the Sequencer's integrity and availability." "In rare cases, if the Sequencer acts maliciously or encounters issues, the provisional ordering could change." "Once batches post, the transactions achieve parent-chain-level finality", "~2 epochs, roughly 12–15 minutes", batch poster defaults to referencing the L1 `safe` block. (https://docs.arbitrum.io/how-arbitrum-works/deep-dives/finality, 2026-10-29)
- The Arbitrum finality page, as extracted, does not explicitly address feed rollbacks. Whether Robinhood's sequencer has ever re-ordered published blocks: **[Unknown]**; measure with the parent-hash histogram (§B5).

Tiers we can use (my mapping):

| Tier | Signal | Latency after execution | Can the data change after this? |
|---|---|---|---|
| T0 soft-feed | `wss://feed.mainnet.chain.robinhood.com` message, or `newHeads`/`logs` subscription on a provider | ~sub-second (Arbitrum: "sub-second provisional confirmation") | Yes, if the sequencer misbehaves or the provider's node re-syncs; providers surface this as `removed:true` logs (data-platform E §2.12) |
| T1 depth-N | parent-hash continuity for N descendant blocks (ft-1 uses 8 blocks, ~0.8 s) | ~0.8 s at 10 blocks/s | Only by deep sequencer reorder; not observed [Unknown] |
| T2 posted | batch containing the block posted on L1 and L1 block `safe` | ~12–15 min (Arbitrum doc) | No, except L1 reorg below `safe` (rare) [Hypothesis] |
| T3 challenge-final | 6d 8h fraud-proof window elapsed | ~6.3 days | Only if a fraud proof succeeds; irrelevant to a trading display |

Note on terminology: Alchemy-style `safe`/`finalized` block tags on an Arbitrum-family chain refer to the L2 node's view of L1 posting. Whether Robinhood's provider exposes them correctly: **[Unknown]**; ft-1 never requested them (`code-trace-evm-lane.md` §7 `indexer.rs:379-400`).

### A3. Providers and interfaces

| Interface | Detail | Source |
|---|---|---|
| Recommended RPC/WSS | Alchemy `robinhood-mainnet.g.alchemy.com/v2/{KEY}` (HTTPS and WSS). "Alchemy is the recommended infrastructure provider" | /connecting [Verified] |
| Public RPC | `rpc.mainnet.chain.robinhood.com`, "rate-limited and not recommended for production use" | /connecting [Verified] |
| Sequencer feed | `wss://feed.mainnet.chain.robinhood.com` (primary) | /connecting [Verified] |
| Delayed feed | `wss://delayed-feed.mainnet.chain.robinhood.com`, "about 500ms behind the primary feed and is the recommended fallback" | /connecting [Verified] |
| Other RPC | Chainstack, QuickNode, Blockdaemon, dRPC, Validation Cloud, GlobalStake, Pinax (listed, not tested) | /connecting [Verified listing only] |
| Archive | "historical reads and indexing need an archive endpoint" | /connecting [Verified] |
| Stream/indexing product | Alchemy Data API (balances, history). **No** named streaming product; "Data Streams" page link was not retrievable. | /connecting [Unknown on streams] |
| Alchemy method list, CU price, `eth_getLogs` range/size limit | Page 404 on 2026-10-29 | [Unknown]; collect from the Alchemy dashboard/docs by an owner |
| Sequencer feed content | JSON messages with `sequenceNumber`, about 120 KB/s measured 2026-09-14; carries sequenced transactions, not receipts/logs, so logs still need execution results from an RPC node | data-platform E §2.13 and `external-research.md` [Inferred, stale] |

What ft-1 used: one Alchemy key; WSS `logs` (4 Pons topic0s), `newHeads`, ERC-20 `Transfer` (address-filtered); HTTP `eth_getLogs`, `eth_blockNumber`, `eth_getBlockByNumber`, `eth_call@latest`, batched `eth_getBalance`; Alchemy-proprietary `alchemy_getAssetTransfers` in evm-api; no `eth_chainId`, no traces, no `safe`/`finalized` tags (`research/code-trace-evm-lane.md` §0 item 2 @ `379403d60`). The sequencer feed was never used.

### A4. DEX and launchpad venues, as of the sources available

| Venue | Evidence | Date | Label |
|---|---|---|---|
| Uniswap | "Uniswap … public liquidity venue"; 66.4 % of application fees; Temp Check for protocol-fee extension 2026-07-11 | Oak Research, 2026-07-17/20 | [Verified as reported; July] |
| Pleiades AMM | "runs its own AMM for proprietary trading" | search summary (fintech.global / paypers), July | [Inferred] |
| Pons (pons.family) | "currently appears to be standing out following Noxa's decision"; our ft-1 lane decodes it: factory, graduation executor, Uniswap v4 hook (`venues/pons.rs:33-53` @ `379403d60`, via `git show origin/robinhood:crates/st-indexerd-evm/src/venues/pons.rs`) | July; code 09-14 | [Verified] |
| Noxa | "memecoin launchpad that exploded … immediately after launch", later stopped deploying (reported) | Oak, July | [Inferred] |
| Others | "Bags, Flap, Clanker, Doppler, Trench, and Bow" named as successors | Oak, July | [Inferred; unverified contracts] |
| Share of activity | ">99 % of all trading volume … related to memecoin activity"; "DEX volume has now surpassed $750 million" | Oak, July | [Verified as reported; July] |

A web summary claimed Uniswap handles ">99 %" of DEX volume. That conflicts with the 66.4 % fee share and I did not confirm it on a primary page; not used.
**Nothing about October 2026 venue mix, volumes or launchpad set was found.** The venue list the product should support in Oct 2026 is [Unknown]; see Part C Q3. Collect: Blockscout top contracts by log count over 7 days, plus DefiLlama chain page.

### A5. What "Robinhood integration" is in the product plan

[Verified] The only statement in this program is `00-BRIEF.md:14` ("integrate Robinhood as our first additional chain/environment") and the Phase 6 instruction not to assume an asset listing implies a data stream (`00-BRIEF.md:384`).
[Verified] In code: the `robinhood` branch and `anand/evm-lane-ft1` target Robinhood Chain (id 4663), launchpad Pons, read side only (pulse feed, token pages, holders, wallet balances), deployed to testing tenant ft-1 (memory `robinhood-evm-lane-ft1.md`). `grep` for a signer or order path in `crates/st-indexerd-evm` finds none; `st-api`, `st-botd`, `st-db`, `st-bus` are untouched by the branch (`multi-chain-architecture.md` §1, B §8.4, stale 09-14) [Verified in 09-14 package].
[Inferred] What can be built without anyone's permission: public chain data via RPC. What cannot be assumed: that Robinhood the company provides any data feed beyond the chain's public endpoints; the docs list none.
[Unknown] Whether the plan includes (a) memecoin/launchpad trading only, (b) tokenized stocks, (c) read only vs trading, (d) same user wallets. See Part C.

### A6. Solana-specific assumptions that break on Robinhood Chain

Counts are `git grep -w` hits in `crates/**/*.rs` at `d0dc05d9a` and show spread, not defects. Prior traces are cited where I did not re-read the code.

| # | Solana assumption | Where (evidence) | What happens on Robinhood | Severity |
|---|---|---|---|---|
| 1 | Token id = 32-byte `Pubkey` | `TokenMint(pub Pubkey)`, `WalletAddress` `crates/st-common/src/types.rs:47-84` @ `d0dc05d9a`; `Pubkey` 5,770 word hits; `solana_sdk` 859 | 20-byte address cannot be represented; whole bus, registry, API types are Solana-typed | P1 |
| 2 | Order by `slot` | `slot` 19,319 hits; `pulse.trades_v2 ORDER BY (mint, slot, signature, event_index)` `migrations/clickhouse/0092_trades_mint_ordered.sql:247` | Block number plays the role; block ≠ slot semantics (many blocks/s, shared timestamps) | P1 |
| 3 | Event id = `(signature, event_index)` where `event_index` is a per-tx ordinal with per-venue offsets and no instruction path | B §Q5 (09-14); `0092:247` | EVM identity is `(tx_hash, log position)`; ft-1 used `(block_number, log_index)` without `tx_hash` (`code-trace-evm-lane.md` §8) | P1 |
| 4 | Signature = 64-byte base58 | `Signature` 315 hits | tx hash is 32-byte hex; length/encoding checks and URLs differ | P2 |
| 5 | Commitment `processed/confirmed/finalized` | `Commitment` 75 hits; folds at `processed` (09-11 memory, prior trace B §5) | No commitment levels; tiers are soft/depth/posted (§A2) | P1 |
| 6 | Fork/skip = slot skip, dead-slot status stream | Helius status; `SlotGate` in main is a **deploy-handover writer gate**, not a finality gate (`crates/st-indexer/src/slot_gate.rs:1-40`, added `8e1d089ef` 2026-09-28) | Need parent-hash continuity tracker; name clash with ADR-009 "FinalityGate" | P2 |
| 7 | Account-model reads: holders from account updates (stream B), pool state, Pyth account | B §1.3/§1.5 (09-14) | Balances only exist as `Transfer` log deltas (or `balanceOf` calls); no stream of balance writes. ft-1 spent 300× the trade bytes on holder snapshot rewrites (`live-measurements-2026-09-14.md:106`) | P1 |
| 8 | Instruction decoding via IDL/program ids | `parsers::*`, `LaunchpadParsers::production()` (memory `multi-launchpad-architecture.md`) | Log decoding via topic0 + ABI; contract addresses instead of program ids; proxy/upgradable contracts | P1 |
| 9 | Launch = program instruction creating mint + bonding curve PDA | pump.fun, Meteora DBC parsers | Launch = factory emits `TokenLaunched`; each token has its own curve contract (Pons `CurveBuy/CurveSell` per-token) (`pons.rs:25-50`) | P1 |
| 10 | Stream = LaserStream gRPC with 31-slot replay, status stream | `laser.rs`; data-platform E §2.9 | `eth_subscribe` `newHeads`/`logs` on WSS, or sequencer feed; replay = `eth_getLogs` range | P1 |
| 11 | One reconnect = SDK rewind; no consumer dedupe | memory `multi-chain-data-platform-architecture.md` | WSS drop = gap; Alchemy resets WSS 5–12 min into a pass (memory `robinhood-evm-lane-ft1.md`) | P1 |
| 12 | Native unit lamports (u64, 9 dec); `lamports` 3,495 hits | st-api 1,791×, st-db 1,243× at 3f057dbae (B) | wei is 18 decimals, needs 256-bit or decimal; stable USDG likely 6 dec | P1 |
| 13 | Quote leg = WSOL/USDC; SOL/USD from Pyth account | `oracle.rs`; B | WETH/USDG pools; ft-1 used on-chain V3 `Swap` windows + Coinbase fallback (`quote_usd.rs:72-74,446`) | P1 |
| 14 | Priority fee/Jito tip affects inclusion | executor; memory | FCFS sequencer: fee does not buy ordering (`/differences-from-ethereum/`) | P1 for execution |
| 15 | Recent blockhash expiry bounds tx life (`last_valid_block_height`) | executor in `st-engine`; memory | EVM tx lives until its nonce is consumed; replacement by same-nonce higher-fee; pending-nonce management per wallet needed | P1 for execution |
| 16 | Swap routing via Jupiter and direct venue builders | `st-engine` swap executor | Uniswap v3/v4 router, Pons curve contracts, Permit2/approvals; no aggregator selected | P1 for execution |
| 17 | Signing: Privy Solana wallets or local bot keystore (Privy ~175 ms p95 was judged too slow for bots) `crates/st-signing/src/bot_keystore.rs:6-7`; no EVM/secp256k1 code in `crates/st-signing/src/privy.rs` (grep for ethereum/eip155/evm/secp: 0 hits at `d0dc05d9a`) | st-signing | A secp256k1 signer and EVM tx builder are new; Privy EVM wallet support [Unknown], to be checked against Privy docs | P1 for execution |
| 18 | User wallet = one Solana wallet per user; `bot_trades`, `watchlist`, `user_positions` hold `mint TEXT` with no chain | `migrations/20260427000001_bots_and_admin.sql:150,180`, `20260503000001_watchlist.sql:6`, `20260617000002_user_positions.sql:24`; no `chain` column in any `migrations/2*.sql` (grep at `d0dc05d9a`: 0 hits) | Cannot hold a Robinhood position without ambiguity | P1 |
| 19 | PG idempotency `UNIQUE(bot_id, mint, side, slot)` | `migrations/20260428000001_bot_trades_idempotency.sql:25` | `slot` meaning differs; two buys in one L2 block by same bot are both legitimate | P2 |
| 20 | Redis keys have no chain prefix (`tokens:txs:`, `token_card:`, `pulse:events`, `bots:events`, `signals:trades`, `rt:useq:tok:` etc.) | `crates/st-common/src/redis_keys.rs`, `git grep` of key literals @ `d0dc05d9a` | EVM lane uses `<chain>:pulse:events` and `<chain>:holders:wanted` via `channel_for` on `origin/robinhood` only (`redis_keys.rs:152`) | P2 |
| 21 | WS rooms keyed by mint | `crates/st-ws/src/manager.rs` rooms | `{chain}:{token}` room naming needed; ft-1 relayed hood via `WS_CHAINS` default `robinhood` (branch only) | P2 |
| 22 | Token metadata: Metaplex/IPFS/DAS | enrichment | ERC-20 `name/symbol/decimals` via `eth_call`; Pons socials selector `0x53cd512a` (`socials.rs:3-5`) | P2 |
| 23 | `Trade` has `maker` = fee payer / signer | parsers | EVM: `tx.from` (EOA/smart account), router `msg.sender`, and the `Swap` recipient differ; with ERC-4337 the sender is a bundler or smart account. "Trader" attribution needs a rule per venue | P2 |
| 24 | Tx success filter: failed txs are not in streams when `exclude_failed_txs` | `multi-chain-architecture.md` provider block | EVM receipts include failed txs; logs of reverted txs are not emitted, but fee/gas facts need receipt `status` | P3 |

Count caveat: the grep hits include tests and comments and overstate runtime coupling. They show **where the vocabulary lives**, which is what a refactor must touch.

### A7. What the ft-1 lane assumed (summary)

All [Verified in 09-14 package, `code-trace-evm-lane.md` @ `379403d60`] unless marked.

- One chain per process (`check_chain`), one Alchemy URL, chain id never verified against `eth_chainId` (`ST_EVM_CHAIN_ID` used only for a print, `evm_indexer.rs:303`).
- Walk-as-truth: forward `eth_getLogs` at `head − 8` is the only thing that advances the watermark; socket rows are a head start written to the same tables. The 8-block lag is the entire reorg defence (`indexer.rs:379-400`). `block_hash` is parsed and dropped; `removed:true` Pons logs ignored; `build_tombstone` has zero callers (`row.rs:185-198`). A socket trade from an orphaned block stays forever in `trades`, candles and pushed frames (§7).
- Idempotency: in-RAM set keyed `(block_number, log_index)` without `tx_hash`; a reorg that puts a different log at the same key means the canonical trade is never written (§7 scenario 2).
- Storage: `pulse_evm` on a dedicated single-node ClickHouse (`clickhouse-evm`, 64 Gi PVC, no backups), `chain` first in every sort key with a CHECK; 12 tables/3 MVs.
- Two Redis names only: `robinhood:pulse:events` (pub/sub) and `robinhood:holders:wanted` (ZSET).
- Pons coupling: ~36 % chain-generic, ~11 % Pons/Robinhood, ~49 % mixed (22,488 production LOC).
- No metrics, no probes, no leader election (`Recreate`, 1 replica).
- **Moved since:** the branch has not moved since 2026-09-14 (`git log -1 origin/robinhood` = `a8e025622`, 2026-09-14). Main added things relevant to chain-awareness: `migrations/clickhouse/0051_pulse_evm_init.sql` as a *design-record* migration that must not be wired into boot (main's header says so), a different 0051 from the branch's (the collision ADR-015 predicted), and `crates/st-wallet-tracker` whose ClickHouse schema is `chain`-first (`crates/st-wallet-tracker/schema/clickhouse/0001_init.sql:32,51`). Nothing in main's `st-common`/`st-indexer-core` defines `ChainId`/`Chain` (grep for `ChainId|enum Chain\b|struct Chain\b` returned no definitions) [Verified].

### A8. Chain-awareness in main today (ClickHouse and PG)

| Store | Chain in key? | Evidence @ `d0dc05d9a` |
|---|---|---|
| `pulse.trades_v2` | No | `ORDER BY (mint, slot, signature, event_index)` `0092:247` |
| `pulse.candles_1m` | No | `ORDER BY (mint, ts)` `0015:51` |
| `pulse.mint_daily` | No | `ORDER BY (mint, day)` `0022:189` |
| `pulse.holder_state` | No | `ORDER BY (mint, owner)` `0034:121` |
| `pulse.holder_book` | No | `ORDER BY (mint, snap_ts, owner)` `0007:28` |
| `pulse.token_card` | Yes | `ORDER BY (chain, mint)` `0047:195`, `chain DEFAULT 'solana'` (`0047:110`) |
| `wallet_tracker.*` | Yes | `PARTITION BY chain ORDER BY (chain, wallet, height, signature)` `st-wallet-tracker/schema/clickhouse/0001_init.sql:51` |
| `pulse.*` misc (slot_ledger, candidate_log, txs_undecodable, ingest_pins, trade_key_breaks) | `chain` column with default `'solana'`, not in key | e.g. `0043_slot_ledger.sql:110`, `0103_ingest_pins.sql:40`, `0102_trade_key_breaks.sql:60` |
| `pulse_evm.*` | Yes (design record, and branch tables) | `0051_pulse_evm_init.sql:135,232` (`ORDER BY (chain, token, block_number, tx_hash, log_index)`) |
| Postgres | No `chain` column in any `migrations/2*.sql`; 33 `mint TEXT/VARCHAR` column declarations | `git grep` at `d0dc05d9a` |
| Redis | No chain prefix in main's key literals; only `origin/robinhood` has `channel_for(chain, base)` | `redis_keys.rs:152` @ `origin/robinhood` |

[Unknown] Whether production ClickHouse/Postgres/Redis contain rows with `chain != 'solana'`: the `ch_query`/`db_query` MCP path was not available to me (`trenchers-ops-ro` rejected at session start) and streams 06/07 were not written. Safe check: `SELECT chain, count() FROM pulse.token_card GROUP BY chain` and the same on `wallet_tracker.wallet_tx`; expected: only `solana`.

---

## Part B — Model

### B1. Identity

Principle: **no identifier is meaningful without its chain**. The chain is a registry slug (`solana`, `robinhood`, `base`), with the numeric chain id (EVM) or genesis hash (SVM) verified at boot against the provider (closes ft-1 gap #13).

| Concept | Definition | Canonical string form | Notes |
|---|---|---|---|
| `ChainId` | slug from the registry; `vm_family` ∈ {svm, evm}; `chain_ref` = `4663` or the Solana genesis hash | `robinhood` | Used as the first component of every key. Matches existing `chain LowCardinality(String)` columns, which keeps `token_card`, wallet tracker and `pulse_evm` compatible. |
| `AssetId` | `(chain, asset_ref)`. Solana: mint, base58, case-sensitive. EVM: 20-byte address lowercased, hex, `0x` prefix. Native asset: reserved `asset_ref = "native"` per chain | `solana:So1111…`, `robinhood:0xabc…`, `robinhood:native` | Checksummed (EIP-55) casing is display-only. Parse once at the edge; never compare raw strings from users. An optional CAIP-19 mapping can be added for external APIs; I did not verify the CAIP specs. |
| `AccountId` | `(chain, address)` with the same codec as AssetId | `robinhood:0xdef…` | The same EOA exists on every EVM chain but its balances, nonces and positions are per chain. |
| `PoolId`/`VenueRef` | `(chain, venue_id, pool_ref)`; `pool_ref` = pool address (v3), PoolId bytes32 (Uniswap v4 hooks), curve address (Pons) | `robinhood:pons:0x…` | Pons has one curve contract per token (`pons.rs:25-50`); Uniswap v4 pools are `bytes32` ids, not addresses. A single `address` type is insufficient. |
| `TxRef` | Solana signature (64 B) or EVM tx hash (32 B) | `solana:5Kx…`, `robinhood:0x…` | |
| `UserWallet` | `(user_id, vm_family, address)`; chain-agnostic within a family | | One EVM wallet serves all EVM chains; positions carry `chain`. |
| `BlockRef` | Solana `(slot)`; EVM `(block_number [L2], block_hash, parent_hash)` | | EVM: L2 number from the block header, never contract `block.number` (L1 estimate on this chain). |

Numeric domain: store raw amounts as unsigned integer strings or `UInt256`/`Decimal(76,0)` for EVM; keep lamports `UInt64` for SVM; every row carries `decimals` (the pipeline already stores `token_decimals`: `migrations/clickhouse/0023_trades_token_decimals.sql`).

#### B1.1 Event id

Follows ADR-014 (accepted rev 2); I add the concrete byte layout and the Robinhood-specific hazards.

```
event_id = blake3_128( chain_slug_bytes || 0x00 ||
                       tx_ref_bytes      ||           # sig (64B) | tx hash (32B)
                       position_u32      ||           # SVM: ix_path hash | EVM: log index WITHIN the tx receipt
                       ordinal_u16       ||           # nth same-kind event in that instruction/log group
                       kind_u8 )
```

- EVM position must be the log's index **within its transaction receipt**. The JSON-RPC `logIndex` is block-scoped; if the same tx is re-included in a different block, the block-scoped value changes. [Inferred; standard Ethereum behaviour, not re-verified on Robinhood.] Computing the within-tx index needs `receipt.logs[i]` order, which `eth_getBlockReceipts` provides and a bare `eth_getLogs` response does not guarantee without grouping by `transactionHash`.
- Account-derived events (Solana holders/pool state): `H(chain, pubkey, slot, write_version, kind)`. EVM has no counterpart; balance changes derive from `Transfer` events (their identity is the log event), plus optional `balanceOf` reconciliation keyed `H(chain, token, holder, block_number, kind)`.
- Arbitrum-specific: retryable tickets and ArbOS internal transactions appear as system txs; they have tx hashes and receipts but may carry no logs of interest. Count them as noise, not as a separate identity class [Inferred].

#### B1.2 Ordering key

```
ChainCursor
  SVM: (slot u64, tx_index u32, ix_path, ordinal)
  EVM: (block_number u64 [L2], tx_index u32, log_index_in_block u32, ordinal)
```

- Total order only **within one chain**. No cross-chain total order exists or is promised; cross-chain views (a wallet's PnL in USD across chains) are computed at read time from per-chain, per-height facts.
- The ordering key is not time. L2 block timestamps are at least the previous block's and can be equal ("equal to or greater than the previous", Arbitrum docs), at 10 blocks/s many blocks share a second. `block_time` stays a derived attribute (ft-1 caches header times and had to drop them on session end: `block_time.rs:109-124`).
- The sort key `(mint, slot, signature, event_index)` generalises to `(chain, asset, height, tx_ref, position)`; `height` = slot or L2 block number.

#### B1.3 Collision analysis against current keys

| Current key | Solana vs EVM | Robinhood vs another EVM chain (e.g. Base) | Verdict |
|---|---|---|---|
| Redis `token_card:{mint}`, `tokens:txs:{mint}`, rooms `{mint}` (strings) | Cannot collide: `0x…` contains `0`, absent from base58 alphabet; length also differs | **Collide**: same 20-byte address string. Real cases: CREATE2/vanity deployments, canonical bridged tokens, the same stablecoin address pattern. Case variants (EIP-55 vs lowercase) split one asset into two keys | Needs `{chain}:` prefix before a second EVM chain; Solana-vs-EVM alone would not break by accident |
| `pulse.trades_v2` RMT key `(mint, slot, signature, event_index)` | No collision; but `slot`/`signature` columns carry block/hash | Collide only if same address and same `(block_number, tx_hash)`: practically never; yet `mint` sharding/projection reads would **mix** chains in aggregates | Safe from row collision, **unsafe for aggregates**; add chain first |
| `candles_1m (mint, ts)`, `mint_daily (mint, day)` | AggregatingMergeTree merges rows with equal key: Solana and EVM keys differ | **Same key merges two chains' candles** into one row if the address matches | P1 correctness hazard on 2nd EVM chain |
| `holder_state (mint, owner)` | Different domains | Same wallet address on two chains holds same token address: merged | Same |
| `token_card (chain, mint)` | Already chain-keyed | OK | Keep |
| PG `bot_trades UNIQUE (bot_id, mint, side, slot)` | `mint TEXT` can hold either | a second chain with same address and block number equal to some slot number: effectively impossible, but the semantics are wrong | Add `chain` |
| `signals:*`, `bots:events`, `pulse:events` channels | no chain in payload | frames from two chains share one channel; consumers cannot demultiplex | Prefix or add `chain` field; ft-1 chose prefix (`<chain>:pulse:events`) |
| `pulse_evm` key `(chain, token, block_number, tx_hash, log_index)` | n/a | OK by construction; includes block-scoped `log_index`, changes on re-inclusion | Replace position with within-tx index |
| ft-1 insert-once `(block_number, log_index)` | n/a | Within one chain: loses to orphan/canonical swap (§A7) | Replace with `event_id` |

### B2. The adapter boundary, tested against both chains

Hypotheses from the brief (10 boundaries) tested against what each chain actually needs. Result: the identity, state, storage, realtime and serving boundaries hold across both chains; transport, decode, discovery and finality are per VM family; execution and signing differ entirely.

```mermaid
flowchart LR
  subgraph SVM["Solana adapter (family svm)"]
    S1[LaserStream gRPC] -.-> S2[Frame→events: ix decode, account updates]
    S2 -.-> S3[Slot status tracker]
  end
  subgraph EVM["Robinhood adapter (family evm, flavour orbit)"]
    E1[newHeads/logs WSS + feed] -.-> E2[Receipt/log decode: venue decoders]
    E2 -.-> E3[Parent-hash + posted tracker]
  end
  S2 -.-> C[ChainEvent + HeightMarker<br/>event_id, ChainCursor, commitment]
  S3 -.-> C
  E2 -.-> C
  E3 -.-> C
  C -.-> D[Dedupe, state fold, sink, rollups]
  D -.-> P[Publish rt.chain frames]
  P -.-> A[API / WS / bots]
```
Legend: all arrows dashed = target design (inferred), none of the shared boundary exists in code. Solid arrows exist only inside each existing lane.

| Layer | Solana needs | Robinhood needs | Shared? | Test result |
|---|---|---|---|---|
| Provider transport | gRPC streams, commitment, replay ~24 h | WSS `eth_subscribe`, optional sequencer feed, `eth_getLogs` ranges, archive RPC | No (per family) | Differ |
| Frame→height | slot ← frame | block ← header; need `eth_getBlockByNumber` per block or batched `eth_getBlockReceipts` | No | Differ |
| Decoding | program id + IDL | contract address + topic0 + ABI | Trait `VenueDecoder` shared, impls per family | Boundary holds |
| Token discovery | create instruction + Metaplex | factory `TokenLaunched` events; plain ERC-20 creation emits nothing special (every ERC-20 deploy is a contract creation; discovery for non-launchpad tokens must come from first `Transfer`/pool `PoolInitialized`) | Registry model shared, discovery per chain | Differ |
| Finality | slot status | parent hash + depth + posted | Marker contract shared, tracker per family | Boundary holds |
| Identity & dedupe | sig+ix_path | tx hash + within-tx index | Yes (ChainEvent) | Holds |
| State (cards, boards, candles) | per token, price from synthetic reserves | per token, price from pool ratio or curve maths | Mostly; price derivation is per venue | Holds |
| Quote & USD | Pyth | on-chain V3 windows or oracle; Chainlink "live at mainnet" (reported) | Normalisation interface shared | Holds |
| Storage | `pulse` | `pulse_evm` (family DB) | Table families by family, chain first in key | Holds |
| Realtime frames | rooms | rooms `{chain}:{token}` | Yes | Holds |
| Serving API | `/pulse/*` | `/{chain}/pulse/*` | Yes | Holds |
| Execution | tx build, blockhash, Jito/priority, Jupiter | nonce, gas, router calls, approvals/Permit2 | No | Differ entirely |
| Signing | Privy Solana / local keystore | secp256k1 signer, EIP-1559 txs, optionally ERC-4337 | No | Differ |

Where the line falls: everything *below* `ChainEvent` is per VM family (and Solana's adapter may stay its own implementation per ADR-006 decision 4); everything *above* is chain-neutral with a `chain` field. This is the data-platform conclusion and my test did not change it. What the test **adds**: (a) ERC-20 token discovery is not free outside a launchpad, so "token lifecycle" is a venue concern, not a chain one; (b) execution is a separate adapter family from ingestion and must not be assumed to follow the same boundary; (c) the within-tx log index requirement (B1.1) forces receipt-aware fetch, which changes the provider cost model (§B4).

### B3. Partitioning key, ordering boundary, state ownership

| Item | Proposal | Reason |
|---|---|---|
| Log/topic partition key | `hash(chain, asset)` for token-scoped events; `hash(chain, account)` for wallet-scoped lanes | Per-token order is enough for folds (ADR-014 §3). Hot-key salting only with a documented rule; Solana hot token peak 92 trades/s (09-10, stale) is SUBSCRIBER skew, not event skew. |
| Ordering boundary | per `(chain, partition)`, and per height for completeness markers | Cross-token outputs (boards, cohorts) advance on complete heights only (ADR-014 §3). |
| State ownership | one owner per `(chain, asset)` at a time: the chain's state builder; consumers read via the rt frames/APIs | Today the Solana registry owns state inside `st-indexerd`; ft-1 owns state inside `evm-indexer` with ported copies of holder/candle/cohort logic (`code-trace-evm-lane.md` §3). |
| Wallet-scoped state | keyed `(user_id, chain, address)` | Bots and positions. |
| Replay | per chain from that chain's cursor; see §B5 | |

### B4. Replay and history, per chain

| | Solana | Robinhood |
|---|---|---|
| Provider replay window | LaserStream ~24 h replay, ~20 min fork-true in memory, finalized-only beyond (E §2.9, stale) | `eth_getLogs`/`eth_getBlockReceipts` by block range on archive; WSS has no replay (ft-1 recorded heal ranges for gaps and never walked them: "Heal ranges are still dead", `code-trace-evm-lane.md` §0 item 3) |
| Chain age | years | Mainnet 2026-07-01 (≈ 120 days at end Oct) |
| Cheap full history? | No (166 TiB for raw Solana txs, CryptoHouse, E §2.8) | **Plausible**: filtered by factory/venue topics the volume is small; unfiltered it is ~750 logs/s × 86,400 = ~65 M logs/day [derived from stale rate]. Venue-filtered cost is [Unknown] until one day is queried |
| Replay cost driver | Helius credits (134 % of plan in Sept, D §9, stale; prod alert `RpcCreditBurnRateCeiling` firing 2026-10-29) | provider compute units per `getLogs`/receipts call + max range/result limits [Unknown] |
| Raw spool | tee tap exists (`laser.rs:2146-2149`) | none in ft-1; the sequencer feed is a candidate raw source but lacks logs [Inferred] |
| Determinism | enrichment (Pyth, metadata) must be logged (ADR-014 §1) | USD price from on-chain windows and Coinbase fallback is non-deterministic across reruns (`quote_usd.rs:446`) unless logged |

Recommendation-level statement (not a design choice among alternatives): replays must be cursor-addressed per chain and idempotent by `event_id`; ft-1's `(block_number, log_index)` insert-once set does not satisfy this.

### B5. Finality and rollback, per chain, and how it reaches candles, counters, bots

Tiers per ADR-009 (accepted, 09-14; `HeightMarker{Confirmed|Final|Dead|Undo|CoverageGap}`), mapped to our two chains. **None of this exists in main for either chain** (Solana folds at `processed`; EVM walks at `head − 8`).

| Consumer | Solana (view) | Robinhood (view) | On rollback |
|---|---|---|---|
| Live price/last trade (latest-wins) | processed | T0 soft (feed/newHeads) | next trade overwrites; no correction frame needed |
| Candles | confirmed view for sink; live edge from state | T1 depth-N for sink; live edge T0 | recompute affected bucket(s) from corrected facts; ClickHouse never gets provisional rows (ADR-009 §3) |
| Counters (buys/volume/holders) | confirmed (additive) | T1 | UNDO marker reverses additive fold; or display provisional with `corrected` frame (product choice, Part C Q8) |
| ATH | confirmed | T1 | recompute; ATH is monotone, so a false high needs an UNDO path |
| Cohort/boards | complete heights only | complete heights only | rebuild at next complete height |
| Bot triggers (buy) | provisional allowed? | T0 only if product accepts risk | fills must reconcile to receipts, not to the trigger event |
| Bot PnL/accounting | final or confirmed + receipt | T2 posted for "final", receipt `status` for fills | corrections via Postgres ledger |
| Notifications | confirmed | T1 | suppress then send |

Robinhood-specific constraints:
- Rollback source is sequencer behaviour, not fork choice. A depth of 8 blocks (0.8 s) is a *latency* choice, not a safety bound; its adequacy is [Unknown] until we log parent-hash breaks for several weeks (ADR-009 §7 requires the histogram).
- `removed:true` logs are a free signal that ft-1 ignored (`indexer.rs:1129-1133`); honour them.
- T2 posting (12–15 min) is the right "final" for accounting; T3 is irrelevant unless the product holds funds on-chain on behalf of users (then custody/withdrawal risk applies; L2BEAT: no guaranteed inclusion if sequencer down).
- If the sequencer is down: there is no new data; this is a stall, not a reorg. The freshness alert must be chain-head-relative (doc 12).

```mermaid
flowchart TD
  Feed[Sequencer feed / newHeads] -.-> T0[T0 soft: live price, latest-wins]
  RPC[eth_getBlockReceipts depth N] -.-> T1[T1 depth-N: sink, counters, candles]
  L1[Batch posted, L1 safe] -.-> T2[T2 posted: accounting final]
  T0 -.-> Live[st-state live edge → WS]
  T1 -.-> CH[(ClickHouse confirmed-only)]
  T1 -.-> Bots[Bot triggers & PnL]
  T2 -.-> Ledger[(Postgres ledger final)]
  Undo[HeightMarker Undo / removed:true] -.-> Live
  Undo -.-> CH
```
Legend: all dashed; target model, nothing built.

### B6. Isolation levels and the trade-off, quantified

#### B6.1 Measured inputs

Stale: all from the 2026-09-14 package unless noted. Streams 05–07 should replace them; check `05-workload-baseline.md` when written.

| Quantity | Solana (prod) | Robinhood (ft-1) | Source |
|---|---|---|---|
| Trade rows to CH, 7 d 1-min peak | 4,490 rows/s | n/a | `live-measurements-2026-09-14.md:267` |
| Decoded updates 7 d peak | 1,279 /s | n/a | `:270` |
| Ingest lag (1 h) p50 / p99 | 1,573 ms / 2,486 ms | block→CH p50 2,440 ms, p99 3,540 ms | `:271`, `:149` |
| CH hot trades | 590 M rows / 40 d on local disk ≈ 14.8 M rows/day ≈ 171 rows/s average [derived] | `pulse_evm.trades` 6.0 M rows over 7 d; "trades grow ~1 M/day" (memory, 09-12) | `:289`, `:69` |
| CH CPU peak | 3.37 cores 7 d; working set 24.97 GB vs 24 Gi limit | clickhouse-evm 928 m, driven by holder rewrites | `:251`, `:106` |
| Node for the lane | dataarm8 / chpoole4 shared | dedicated D4ps_v6: 1,188 m CPU (30 %), 5.9 GiB (39 %) | `:24` |
| Chain-wide activity | n/a | ~145 tx/s, ~750 logs/s, 10 blocks/s | E §4 |
| WS sessions | 15 now, 41 peak (09-11) | n/a | memory `multi-chain-data-platform-architecture.md` |
| Prod Redis | live 3800 mb maxmemory; fills again ~10-31 absent cold-prune (memory `redis-registry-snapshot-full-deadlock.md`, 10-29) | EVM lane: 2 Redis names | `code-trace-evm-lane.md` §4 |

Derived ratio: Pons trade rows ≈ 1 M/day vs Solana ≈ 14.8 M/day ≈ **7 %** (Sept; October activity [Unknown]). The ratio matters less than two other facts: (a) CH is at its memory limit on the Solana side; (b) the lane's waste was holder-snapshot rewrites at **300×** trade bytes, a design inefficiency, not chain size.

#### B6.2 Options on each axis

| Axis | A: shared | B: per-chain deployment | Measured trade-off |
|---|---|---|---|
| Worker pools / ingest process | one process, multiple chains | one process per chain (ADR-006 §2) | Shared: a Solana OOM (indexerd OOM flood 10-27 per memory) would take Robinhood down too; per-chain costs one extra pod (ft-1: ~1.2 cores + 5.9 GiB incl. CH). Per-chain wins on blast radius; the cost is small versus the $3.8k/mo run-rate (README, ops_overview). |
| Queues | shared topic with `chain` field | topic per chain (`evt.{c}.v1`) | No broker exists yet (doc 15). Topic-per-chain costs hub/partition quota: ADR-006 computes 100 hubs at 25 chains. |
| ClickHouse | `pulse` + chain column | separate DB per family on same server, or separate server | Solana CH peaks 3.37 cores and hits its 24 Gi memory limit; adding any EVM write workload to that instance risks MEMORY_LIMIT_EXCEEDED. ft-1 EVM CH had 5 such errors in a day on a 0.77 GiB dataset (`live-measurements-2026-09-14.md:134`). Per-chain placement by trigger is in `architecture-review.md` "do not build" list: per-chain CH clusters *by default* are unnecessary; separate server only on a trigger. |
| Redis | shared instance with `{chain}:` prefix | separate Redis per chain | Prod Redis maxmemory 3800 mb is near full; pub/sub EVM traffic is tiny (two names) but state keys per token are not. Prefix isolates names, not memory or eviction. |
| WS capacity | shared ws-server with chain rooms | ws-server pool per chain (`WS_CHAINS`) | Sessions 15–41: capacity is not binding; failure isolation matters more (a hot Robinhood room must not starve Solana frames). Per-room limits + `max_rooms_per_session` exist (`manager.rs:3279`). |
| Limits / budgets | global | per-chain provider budgets & breakers | Provider quota is the real shared resource: one Alchemy key for the lane; a runaway `getLogs` walk on Robinhood must not burn Solana's Helius credits (separate vendors already) but could burn Robinhood's own CUs. Per-chain budgets required in either option. |
| Failure domains | one | many | Per-chain: each chain gets its own leader lease/standby; ft-1 had none. |
| Cost of chain #N | low marginal infra | + pod, + alerts, + dashboards, + runbooks | The marginal cost is operational: every per-chain deployment multiplies on-call surface. Vendor model (ADR-006) says marginal = decoders + config + provider contract. |

My read of the evidence (not a recommendation): process-per-chain with shared contract and shared stores keyed by chain gives most of the isolation per measured pain; ClickHouse separation for EVM is justified today by Solana CH memory pressure, not by chain volume. Decision belongs to docs 15–17.

---

## Findings table

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-11-01 | P1 | Open | "Robinhood integration" scope is undefined (chain vs brokerage tokens; read vs trade); build plan cannot be sized | `00-BRIEF.md:14,384`; §A5 |
| PA-11-02 | P1 | Open | Main has no chain type: `TokenMint(Pubkey)`/`WalletAddress(Pubkey)` on the bus | `crates/st-common/src/types.rs:47-84` @ `d0dc05d9a` |
| PA-11-03 | P1 | Open | Rollups sort by `mint` without chain; on a second EVM chain `candles_1m`/`mint_daily`/`holder_state` would merge chains for equal addresses | `0015:51`, `0022:189`, `0034:121` |
| PA-11-04 | P1 | Open | No Postgres table has a `chain` column; `mint TEXT` in 33 declarations; bot idempotency keyed on `slot` | `migrations/20260428000001_bot_trades_idempotency.sql:25`; grep @ `d0dc05d9a` |
| PA-11-05 | P1 | Open | ft-1 idempotency key `(block_number, log_index)` omits `tx_hash`; canonical trade can be lost after a reorg | `code-trace-evm-lane.md` §7 scenario 2 @ `379403d60` |
| PA-11-06 | P1 | Open | ft-1 never retracts orphaned rows; `removed:true` ignored, `block_hash` dropped | §7, `row.rs:185-198`, `indexer.rs:1129-1133` |
| PA-11-07 | P1 | Open | No EVM signer, tx builder, nonce manager or router integration exists; Privy EVM support unverified | `crates/st-signing/src/privy.rs` grep: 0 EVM hits @ `d0dc05d9a` |
| PA-11-08 | P1 | Open | `origin/robinhood` is 11,004 commits behind main (317 ahead), merge base 2026-09-09; migration number 0051 differs between trees | `git log` counts 2026-10-29; ADR-015 |
| PA-11-09 | P2 | Open | Chain id never verified against provider; wrong URL silently indexes another chain | `evm_indexer.rs:303` @ `379403d60` |
| PA-11-10 | P2 | Open | Block time undocumented by Robinhood; only a 09-14 measurement (101.5 ms) and a "100ms latency" marketing line exist; sequence/time assumptions unsupported | A1 |
| PA-11-11 | P2 | Open | Safe depth 8 (0.8 s) has no measured basis; no parent-hash/break histogram anywhere | §B5; ADR-009 §7 |
| PA-11-12 | P2 | Open | Provider limits unknown: Alchemy method list/CU/`getLogs` range page returned 404; single provider, no failover in ft-1 | A3 |
| PA-11-13 | P2 | Open | October 2026 venue mix unknown; all venue facts are July (Pons/Uniswap/others) | A4 |
| PA-11-14 | P2 | Open | Redis keys and WS rooms in main carry no chain; a second EVM chain collides on address strings | A6 #20-21, B1.3 |
| PA-11-15 | P2 | Open | Name clash: main's `SlotGate` is a deploy-handover writer gate; ADR-009's finality `FinalityGate` is a different, unbuilt thing | `crates/st-indexer/src/slot_gate.rs:1-40` |
| PA-11-16 | P2 | Open | Holder snapshot rewrites cost 300× trade bytes on the EVM lane: balance-from-logs model is inefficient as built | `live-measurements-2026-09-14.md:106` |
| PA-11-17 | P3 | Open | Doc of record `architect/multi-chain-data-platform-final-architecture.md` is missing from architect root (only in agent worktrees) | `ls architect` 2026-10-29 |
| PA-11-18 | P3 | Open | Prod chain-column presence not checked (MCP unavailable) | A8 |

## Measurements not available (and the safe way to collect each)

| Needed | Why | Safe collection |
|---|---|---|
| Prod rows with `chain != 'solana'` | confirm no stray chain data | `ch_query`: `SELECT chain, count() FROM pulse.token_card GROUP BY chain` (readonly) |
| Current Robinhood chain rates (blocks/s, tx/s, logs/s, Pons/Uniswap/others share) Oct 2026 | sizing | public RPC `eth_blockNumber`, sample 200 blocks as the 09-14 `chainprobe2.py` did (read-only HTTP) ; Blockscout/DefiLlama for venue mix |
| Reorg/parent-hash break rate | depth choice | subscribe `newHeads` for 7 days, log parent-hash breaks and `removed` logs (read-only, no prod impact) |
| Provider limits (`getLogs` range, CU cost, WSS limits) | replay cost | Alchemy dashboard/docs by the account owner |
| Venue-filtered log volume per day | backfill cost | `eth_getLogs` over one day with topic0 filter on test key |
| Privy EVM wallet support, signing latency | execution | Privy docs / sandbox call by owner |
| Whether the sequencer feed can replace `newHeads` | latency | connect to public feed read-only for 10 minutes, record message fields and rate |
| Workload baseline numbers for Solana | replace stale ones | doc 05 |

## Part C — Open product questions (only Anand/product can answer)

1. **Scope of "Robinhood".** Is the target Robinhood Chain (public L2, chain id 4663) only? Or also Robinhood-issued stock tokens, the brokerage, or Robinhood Wallet? If stock tokens: do users trade them, or only see them?
2. **Read vs write.** Pulse/token pages/holders/wallet tracking only (what ft-1 does), or buying/selling from our wallets on Robinhood Chain on day one? If trading: custodial server wallets via Privy, bot (autonomous) trading, or user-signed in browser?
3. **Venues.** Which are in scope: Pons only, Pons + Uniswap (v3/v4) post-graduation, or all launchpads that exist (Noxa, Bags, Flap, Clanker, Doppler, Trench, Bow)? Is a new launchpad onboarded by config (needs a venue decoder) at what service level?
4. **Assets.** Native ETH and USDG only as quote assets, or WETH and other stables? Which asset prices USD (on-chain pool vs oracle)? Is there any non-ERC-20 asset (stock tokens) in scope?
5. **Parity target.** What must work on Robinhood at launch: Pulse boards, candles, holders, insider/cohort analytics, bots, signals, copy-trade, wallet tracking, alerts? Which Solana features are explicitly out?
6. **Latency promise.** Is "same as Solana" (single-digit ms hop budget, ADR-017) required, or is ~1–3 s acceptable (ft-1 measured block→CH p50 2.4 s)? Do we want the sequencer feed (soft finality) shown?
7. **Reorg stance.** Show soft-finality data (T0) with correction frames, or only depth-N? Do we accept a lost or retracted trade appearing for under a second?
8. **Counters at what tier?** Buys/volume/holder counts provisional with `corrected` frames, or only at confirmed? (This is the open item in ADR-009 §5.)
9. **History.** Do we backfill from chain genesis (2026-07-01) or from go-live? Are older pre-launch testnet data in scope? What retention (class C: 30 d hot, 90 d warm in the registry proposal)?
10. **Accounts.** One user = one EVM address across all EVM chains? Can a user hold Robinhood positions with an existing Solana-only account? Is KYC/jurisdiction gating needed for any Robinhood-branded asset?
11. **Fees.** Do we charge a platform fee on EVM trades, in what token, and how does it map to the Solana fee ledger?
12. **Chain #3 and #4.** Which next? (Base, BSC, Ethereum appear in the ft-1 design record and in competitors' lists.) The adapter test in §B2 changes if a non-EVM, non-SVM family is in the next two.
13. **Environment.** Does "environment" in the brief mean a separate testnet/staging chain (Robinhood testnet 46630) or a production chain? Is testnet support wanted for bots?
14. **Providers and budget.** Which RPC vendors may we pay (Alchemy only, or add QuickNode/Chainstack/dRPC)? Monthly budget? Is a self-hosted Nitro node ever acceptable?
15. **Ownership.** Who owns the Robinhood lane after merge: the ft-1 author (Prakhar per memory) or the platform team?

## Unresolved questions (technical)

1. Does Robinhood's sequencer re-order after publishing to the feed? Not stated by Robinhood or Arbitrum pages I could fetch.
2. Do Alchemy and the public RPC expose `safe`/`finalized` tags correctly for this chain?
3. Does the sequencer feed carry enough (logs/receipts) to avoid per-block receipts fetch? Evidence says transactions only, 120 KB/s (09-14).
4. Are `eth_getLogs` result/range caps tighter than the walk's batch size?
5. What does Privy offer for EVM wallets (latency, delegation, policies)?
6. How are Robinhood stock tokens represented on this chain (contract design, restrictions)?
7. Is Pons still the dominant venue in October?

## Reproducible commands/queries

All read-only.

```
# branch distance (expect 317 / 11004, merge base 232a2f0c2; local `main` ref is stale, use d0dc05d9a)
git -C /home/anand/TrenchersAI/st-wt-audit-main log --oneline d0dc05d9a..origin/robinhood | wc -l
git -C /home/anand/TrenchersAI/st-wt-audit-main log --oneline origin/robinhood..d0dc05d9a | wc -l
git -C /home/anand/TrenchersAI/st-wt-audit-main merge-base d0dc05d9a origin/robinhood

# chain-aware types in main (expect none)
git -C ... grep -nE 'ChainId|enum Chain\b|struct Chain\b' d0dc05d9a -- crates/st-common crates/st-indexer-core

# chain in Postgres migrations (expect none)
git -C ... grep -nE '\bchain\b' d0dc05d9a -- 'migrations/2*.sql' | grep -iE 'chain\s+(TEXT|VARCHAR)|ADD COLUMN.*chain'

# chain in ClickHouse sort keys
git -C ... grep -nE 'ORDER BY' d0dc05d9a -- migrations/clickhouse/0092_trades_mint_ordered.sql migrations/clickhouse/0015_candles_1m.sql migrations/clickhouse/0022_mint_daily_rollup.sql migrations/clickhouse/0047_token_card.sql

# Robinhood code at the frozen branch
git -C ... show origin/robinhood:crates/st-indexerd-evm/src/venues/pons.rs | sed -n 25,60p
git -C ... show origin/robinhood:crates/st-common/src/redis_keys.rs | sed -n 130,175p

# prod check (needs ops MCP): expect only 'solana'
ch_query: SELECT chain, count() FROM pulse.token_card GROUP BY chain
```

Web evidence with quotes: `evidence/11-multichain/web-sources-2026-10-29.md`.
