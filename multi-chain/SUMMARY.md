# Multi-chain integration: end-to-end summary

Date 2026-11-03. Design only; nothing built; prod untouched. Sources: audit `../platform-audit-2026-10/`
(docs 11, 12, 15, 16, 17; ADR-018..036) and rev 2 `../data-platform/` (ADR-006/009/014/015). Pins:
main d0dc05d9a (10-29), `origin/robinhood` a8e025622 (09-14, frozen).

## 1. What "Robinhood" is (01)
Robinhood Chain: a permissionless Arbitrum Orbit L2, chain id 4663, mainnet since 2026-07-01, ETH gas,
single FCFS sequencer, ~100 ms blocks (undocumented; measured 101.5 ms in Sept), ~145 tx/s and ~750 logs/s
chain-wide. Soft finality sub-second from the sequencer; L1-posted finality in 12–15 min; a 6 d 8 h fraud
window that does not matter for display. No streaming product: JSON-RPC/WSS (Alchemy recommended) plus a
sequencer feed that carries transactions, not logs. It is an **EVM log-decoding problem**, not a Geyser one.
The one existing lane (`origin/robinhood`, ft-1, decodes Pons only) is frozen since 09-14, 317 commits
ahead / 11,004 behind main, walks at head − 8, drops `block_hash`, ignores `removed:true`, dedupes on
`(block_number, log_index)` without `tx_hash`, never verified the chain id, and spent 300× the trade bytes
on holder-snapshot rewrites. Main has **no chain type anywhere**: `TokenMint(Pubkey)`, no `chain` column in
Postgres, no chain in most `pulse.*` sort keys, bare Redis keys. Only `token_card` and `wallet_tracker` are
chain-first.

## 2. What breaks (02)
Twenty-four Solana assumptions fail on an EVM chain — the worst: the 32-byte `Pubkey` wrapper on the bus,
`slot` as the universal ordering column (19,319 hits), the `(mint, slot, signature, event_index)` key,
account-update-derived holders, lamports arithmetic (3,495 hits), and for execution: FCFS sequencing, nonces
instead of blockhash expiry, no EVM signer (0 hits for secp/eip155 in `st-signing`). Solana and EVM
identifiers **cannot collide by accident** (`0x` is not base58); two EVM chains **do** (same address on
Robinhood and Base) and would merge candles, holder rows and rooms. Of 102 failure rows, 32 widen under a
shared design; they cluster on five shared planes (one indexer heap/recv path, one ClickHouse, one Redis
without chain id or auth, one Postgres pool, one provider budget). Three rows are new: EVM reorg
(FM-IN-13), Redis namespace collision (FM-RM-12), cross-chain execution state (FM-BX-20).

## 3. Identity and boundary (03, 04)
`ChainId` = registry slug + `vm_family` + `chain_ref` verified at boot. `AssetId = (chain, asset_ref)` (EVM
lowercase hex, `native` reserved). `event_id = blake3_128(chain‖tx_ref‖position‖ordinal‖kind)` with EVM
`position` = **log index within the tx receipt** (forces `eth_getBlockReceipts`; changes provider cost).
`ChainCursor` per chain; **no cross-chain order exists or is promised**; cross-chain views are read-time
joins. Sort key generalises to `(chain, asset, height, tx_ref, position)` for new tables. The chain line
falls at `ChainEvent`: Transport, VenueDecoder (pure, read-only `DecodeContext`), Discovery and
FinalityTracker are per VM family; dedupe, fold, sink, publish, API/WS/bots are chain-neutral with a `chain`
field. Execution/signing is a **separate adapter family** (tri-state `status`; never `NotLanded` on a
transport error) and is built only if Q2 = trade.

## 4. Finality (05)
T0 soft → live price (latest wins); T1 depth-N → sink, candles, counters (ClickHouse never gets a
provisional row); T2 posted → accounting final. `HeightMarker{Confirmed|Final|Dead|Undo|CoverageGap}`;
`removed:true` → `Undo`; sequencer-down is a stall, alert chain-head-relative. N comes from a 7-day
parent-hash histogram (X2), not "8 by default". Bot triggers not on T0 for EVM unless the product says so.
None of this exists in main for either chain.

## 5. Isolation and capacity (06)
**The shared stores set blast radius, not the processing model.** Default **I1**: a process per chain (own
heap, recv task, lanes, writer, lease + standby, provider budget), shared Postgres/Redis/CH keyed by chain,
EVM family database on the second ClickHouse server. Removes 12 of 32 widened rows; the other 20 are
Phase 0/1 items fixed once for every chain. I2 (own Redis/CH/ws per chain, +$390/chain) only on T-chain.
Robinhood ≈ 7 % of Solana's rows (stale) is harmless to the indexer even at 10×; the binding constraint in
every multi-chain scenario is **ClickHouse CPU** (p99 3.10 of 4 today), then Redis memory if the mirror
stays on the bus. Memory, not CPU, decides how many chains one process can hold (a second Solana-like chain
cannot share the process or the Redis). Cost per Robinhood-like chain at I1 ≈ $135–149/month plus the
provider contract (Unknown).

## 6. Target (07)
Today's shape plus five structural moves; Robinhood is its own `st-indexerd` process running the same stage
code (ring → route by `(chain, asset)` → fold → confirmed-only writer to CH B → publish to `robinhood:*`
per-bucket channels), reading an EVM provider with its own CU budget and a second endpoint. Postgres gains a
`chain` column; Redis channels gain a `{chain}:` prefix; WS frames carry `(chain, stream, epoch, seq)` with
per-chain room budgets; every metric and alert carries `chain`; EVM keys in their own Secret; CH A + CH B
backed up to a separate account. A chain is a registry entry with `enabled`; disabling it is the rollback.

## 7. Roadmap (08)
Phase 0 fixes the shared planes (cliffs, backup, Redis auth + mirror out, pool budgets, Postgres authority,
buy fix, Helius budget). Phase 1 builds what Robinhood needs: **R-15 second ClickHouse server**, **R-16
observability with `chain`**, CH CPU headroom, writer decoupled from DDL, WS routing. Phase 2 lands the seams:
**R-25 `ChainEvent`/`event_id`** dual-computed 7 days, **R-26 `DecodeContext`**, read plane out of process.
Phase 3 (~90 d): R-32 reconcile the branch onto main, R-33 dark read-only lane into `pulse_evm` on CH B,
R-34 finality/reorg, R-35 per-chain budgets/alerts/runbooks, R-36 exposure ramp (flag → whitelist → all),
R-37 execution adapter only on Q2, R-38 Solana relayout only when a second EVM chain is planned. Gate 2→3:
R-15 exists, S1 1:1, Q1+Q2 answered, X1–X4 run, provider decided. Gate to exposure: R-34 done, parity, a
synthetic page received per chain.

## 8. What only Anand can answer (09)
Q1 scope (chain only vs stock tokens), **Q2 read-only vs trading on day one**, Q3 venues, Q4 quote assets,
Q5 launch parity, Q6 latency promise, Q7 reorg display, Q8 counters tier, Q9 history, Q10 accounts/KYC, Q11
fees, Q12 chain #3/#4 family, Q13 testnet, **Q14 providers and budget (and Helius plan)**, Q15 ownership. Q2,
Q6, Q12 and Q14 change sequencing, not only scope. Until answered: chain only, read-only, Pons, ETH+USDG,
pulse/candles/holders, 1–3 s, depth-N, confirmed-only, from go-live, one EVM address, no fee, EVM next, prod
chain, one vendor + backup, platform team.

## 9. Still unknown
Robinhood's October rate and venue mix (X1); whether the sequencer ever re-orders (X2); provider caps and
`safe`/`finalized` tags (X3); venue-filtered log volume (X4); Privy EVM support; stock-token representation;
whether any prod row already has `chain != 'solana'`. All collectable read-only; none has been collected.
