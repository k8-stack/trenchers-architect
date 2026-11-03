# 01 — What Robinhood Chain is, and what exists for it today

Source: audit doc 11 Part A (web pages fetched 2026-10-29, quotes in
`../platform-audit-2026-10/evidence/11-multichain/web-sources-2026-10-29.md`), rev-2 research
`../data-platform/research/code-trace-evm-lane.md` @ `379403d60`, memory `robinhood-evm-lane-ft1`.

## 1. The chain

| Fact | Value | Label |
|---|---|---|
| What | permissionless, Ethereum-compatible L2 built on Arbitrum "Dedicated Blockchains" (Orbit); L2BEAT: "an Arbitrum Orbit Layer 2 operated by Robinhood" | [Verified] docs.robinhood.com/chain, l2beat.com |
| Chain id | mainnet **4663**, testnet 46630 | [Verified] |
| Mainnet | live since 2026-07-01 (Arbitrum blog); testnet public 2026-02-10 | [Verified] |
| Sequencer | single operator, **first-come-first-served**; a higher fee does not move a tx ahead; "no guaranteed mechanism to have transactions included if the sequencer is down or censoring" | [Verified] |
| Validation | fraud proofs by 2 whitelisted actors; 6 d 8 h challenge window; L2BEAT "not even a Stage 0 project" | [Verified] |
| DA / settlement | all proof data published on Ethereum L1 (calldata or EIP-4844 blobs) | [Verified] |
| Fee token | ETH; fee = L2 execution gas + L1 data fee | [Verified] |
| Block time | **not documented**; marketing "100 ms latency"; measured 101.5 ms/block on 2026-09-14 over 200 random blocks | [Verified-in-09-14, stale] |
| Throughput (Sept) | ~851 k blocks/day, ~12.5 M tx/day, ~145 tx/s, 4.63 logs/tx, ~750 logs/s chain-wide | [stale] |
| Execution client | Nitro (Geth-based); the "runs Reth" claim has no primary source | [Verified as unsubstantiated] |
| Account abstraction | "first-class support for ERC-4337" | [Verified] |
| Token standard | not stated; the one decoded launchpad (Pons) is ERC-20; Robinhood stock tokens' contract design on this chain **not established** | [Unknown] |
| Explorer | robinhoodchain.blockscout.com | [Verified] |

Two consequences that drive the design: it is an **EVM log-decoding problem**, not a Geyser/gRPC problem;
and order and identity must never use timestamps (many blocks share one second) or `block.number` inside a
contract (an L1 estimate on Orbit chains).

## 2. Finality model

Primary statements (Robinhood "differences from Ethereum" page; Arbitrum finality deep-dive, 2026-10-29):
"Transactions receive a fast soft confirmation from the sequencer"; soft finality is "provisional and
rel[ies] on the Sequencer's integrity and availability"; parent-chain finality "once batches post", "~2
epochs, roughly 12–15 minutes", batch poster references the L1 `safe` block.

| Tier | Signal | Latency | Can it change afterwards? |
|---|---|---|---|
| **T0 soft** | sequencer feed `wss://feed.mainnet.chain.robinhood.com`, or provider `newHeads`/`logs` | sub-second | yes, if the sequencer misbehaves or a provider node re-syncs; providers surface it as `removed:true` logs |
| **T1 depth-N** | parent-hash continuity for N descendant blocks (ft-1 used 8 ≈ 0.8 s) | ~N × 100 ms | only by a deep sequencer reorder; never observed, never measured [Unknown] |
| **T2 posted** | batch posted to L1 and L1 block `safe` | ~12–15 min | only by an L1 reorg below `safe` (rare) [Hypothesis] |
| T3 challenge-final | 6 d 8 h window elapsed | ~6.3 days | only by a successful fraud proof; irrelevant to a trading display |

Whether Robinhood's sequencer has ever re-ordered blocks after publishing them: **[Unknown]** — the
measurement is experiment X2 (seven days of `newHeads`, log parent-hash breaks and `removed` logs). Whether
Alchemy/public RPC expose `safe`/`finalized` tags correctly for this chain: **[Unknown]**; ft-1 never asked.

Sequencer down = **stall, not reorg**: no new data arrives; the freshness alert must be chain-head-relative.

## 3. Providers and interfaces

| Interface | Detail | Label |
|---|---|---|
| Recommended RPC/WSS | Alchemy `robinhood-mainnet.g.alchemy.com/v2/{KEY}` — "the recommended infrastructure provider" | [Verified] |
| Public RPC | `rpc.mainnet.chain.robinhood.com`, "rate-limited and not recommended for production use" | [Verified] |
| Sequencer feed | `wss://feed.mainnet.chain.robinhood.com`; delayed feed ~500 ms behind as fallback; carries sequenced **transactions, not receipts/logs** (~120 KB/s measured Sept) | [Verified listing; content Inferred, stale] |
| Other vendors listed | Chainstack, QuickNode, Blockdaemon, dRPC, Validation Cloud, GlobalStake, Pinax (not tested) | [Verified listing only] |
| Archive | "historical reads and indexing need an archive endpoint" | [Verified] |
| Streaming product | none named; Alchemy Data API only (balances, history) | [Unknown on streams] |
| Alchemy method list, CU prices, `eth_getLogs` range/result caps | page returned 404 on 2026-10-29 | [Unknown] — X3, owner must read the dashboard |

What ft-1 actually used: one Alchemy key; WSS `logs` (4 Pons topic0s), `newHeads`, address-filtered ERC-20
`Transfer`; HTTP `eth_getLogs`, `eth_blockNumber`, `eth_getBlockByNumber`, `eth_call@latest`, batched
`eth_getBalance`; Alchemy-proprietary `alchemy_getAssetTransfers` in `evm-api`. **Never:** `eth_chainId`,
traces, `safe`/`finalized` tags, the sequencer feed.

## 4. Venues (all July 2026; October mix [Unknown], PA-11-13)

| Venue | What the sources say | Label |
|---|---|---|
| Pons (pons.family) | memecoin launchpad: factory, graduation executor, Uniswap v4 hook; **the only venue ft-1 decodes** (`venues/pons.rs:33-53` @ `379403d60`) | [Verified in code; standing July] |
| Uniswap | "public liquidity venue"; 66.4 % of application fees (Oak Research, July) | [Verified as reported] |
| Pleiades AMM | Robinhood's own AMM for proprietary trading | [Inferred] |
| Noxa, Bags, Flap, Clanker, Doppler, Trench, Bow | launchpads named as Noxa's successors | [Inferred; contracts unverified] |
| Share | ">99 % of all trading volume related to memecoin activity"; DEX volume > $750 M (July) | [Verified as reported] |

Collect before sizing: Blockscout top contracts by log count over 7 days; DefiLlama chain page (X1).

## 5. What "Robinhood integration" means in the plan

- [Verified] The only statement in the program is `00-BRIEF.md:14`: "integrate Robinhood as our first
  additional chain/environment", plus the instruction not to assume an asset listing implies a data stream.
- [Verified] In code it means **Robinhood Chain**, the public L2, launchpad Pons, **read side only** (pulse
  feed, token pages, holders, wallet balances). No signer, order path, or `st-api`/`st-botd`/`st-db` change
  exists on the branch.
- [Unknown] Whether the product also wants Robinhood-issued stock tokens, the brokerage, trading (writes),
  or the same user wallets. These are Part C Q1, Q2, Q4, Q10 (09-open-questions.md).

## 6. The frozen ft-1 lane (`origin/robinhood`, PA-11-08)

Branch distance at 2026-10-29: **317 commits ahead of main, 11,004 behind**, merge base `232a2f0c2`
(2026-09-09); last commit `a8e025622` 2026-09-14. Deployed once into testing tenant ft-1 on its own
D4ps_v6 node (1.19 cores, 5.9 GiB incl. its ClickHouse); `t-hood-ft-1.trenchers.ai/robinhood/pulse` was
flaky-502 by 09-12 (a 7.1 M-row dedup CTE at the 10 s `max_execution_time`).

What it assumed (all [Verified in 09-14 trace], `code-trace-evm-lane.md`):

- one chain per process (`check_chain`), one Alchemy URL, **chain id never verified** (`ST_EVM_CHAIN_ID` only printed);
- **walk-as-truth**: forward `eth_getLogs` at `head − 8` advances the watermark; socket rows are a head start into the same tables; the 8-block lag is the entire reorg defence;
- `block_hash` parsed and dropped; `removed:true` Pons logs ignored; `build_tombstone` has zero callers; an orphaned socket trade stays forever in `trades`, candles and pushed frames;
- idempotency = in-RAM set on `(block_number, log_index)` **without `tx_hash`**: a reorg placing a different log at the same key means the canonical trade is never written;
- storage `pulse_evm` on a dedicated single-node `clickhouse-evm` (64 Gi PVC, no backup), `chain` first in every sort key with a CHECK; 12 tables, 3 MVs;
- two Redis names only: `robinhood:pulse:events`, `robinhood:holders:wanted`;
- Pons coupling: ~36 % chain-generic, ~11 % Pons/Robinhood, ~49 % mixed of 22,488 LOC;
- no metrics, no probes, no leader election (`Recreate`, 1 replica);
- holder-snapshot rewrites cost **300× the trade bytes** (PA-11-16): a design inefficiency, not chain size;
- heal ranges for WSS gaps were recorded and never walked ("Heal ranges are still dead"); Alchemy reset the WSS 5–12 min into every pass.

Main moved since: `migrations/clickhouse/0051_pulse_evm_init.sql` exists on main as a **design-record
migration that must not be wired into boot**, and differs from the branch's 0051 (the collision ADR-015
predicted); `crates/st-wallet-tracker` has a `chain`-first ClickHouse schema. Nothing in main's
`st-common`/`st-indexer-core` defines `ChainId`/`Chain` [Verified by grep @ d0dc05d9a].

## 7. Chain-awareness in main today (PA-11-02..04, A8)

| Store | Chain in key? | Evidence @ d0dc05d9a |
|---|---|---|
| `pulse.trades_v2` | No | `ORDER BY (mint, slot, signature, event_index)` `0092:247` |
| `pulse.candles_1m` | No | `ORDER BY (mint, ts)` `0015:51` |
| `pulse.mint_daily` | No | `ORDER BY (mint, day)` `0022:189` |
| `pulse.holder_state` | No | `ORDER BY (mint, owner)` `0034:121` |
| `pulse.token_card` | **Yes** | `ORDER BY (chain, mint)`, `chain DEFAULT 'solana'` `0047:195,110` |
| `wallet_tracker.*` | **Yes** | `PARTITION BY chain ORDER BY (chain, wallet, height, signature)` |
| `pulse.*` misc (slot_ledger, ingest_pins, trade_key_breaks…) | column with default `'solana'`, not in key | e.g. `0043:110`, `0103:40` |
| Postgres | **no `chain` column in any migration**; 33 `mint TEXT/VARCHAR` declarations; `bot_trades UNIQUE(bot_id, mint, side, slot)` | `git grep` @ d0dc05d9a |
| Redis | no chain prefix in main's key literals; only `origin/robinhood` has `channel_for(chain, base)` | `redis_keys.rs:152` @ branch |
| Bus types | `TokenMint(pub Pubkey)`, `WalletAddress(Pubkey)` | `crates/st-common/src/types.rs:47-84` |

[Unknown] whether prod ClickHouse/Postgres/Redis hold any row with `chain != 'solana'`. Safe check:
`SELECT chain, count() FROM pulse.token_card GROUP BY chain` (expect only `solana`).
