# 04 — The chain adapter boundary

Source: audit doc 11 B2 (the brief's ten boundary hypotheses tested against both chains), doc 17 §3 (trait
sketch), rev-2 ADR-006 and `multi-chain-architecture.md` §5 (`VenueDecoder`, launchpad lifecycle), ADR-029
(execution). The sketches are prose/pseudocode, **not compilable and not a code proposal**.

## 1. Where the line falls

**Below `ChainEvent`** everything is per VM family: transport, decode, discovery, finality. **Above it**
everything is chain-neutral with a `chain` field: dedupe, state fold, sink, rollups, publish, API/WS/bots.
**Execution and signing are a separate adapter family** that differs entirely between the chains and must not
be assumed to follow the ingestion boundary. Solana's adapter may stay its own implementation (rev-2 ADR-006
decision 4); EVM chains share one adapter with per-flavour finality modules (OP Stack, Arbitrum Orbit, L1 PoS,
BSC).

| Layer | Solana needs | Robinhood needs | Shared? | Test |
|---|---|---|---|---|
| Provider transport | gRPC streams, commitment, ~24 h replay | WSS `eth_subscribe`, optional sequencer feed, `eth_getLogs` ranges, archive RPC | No (per family) | differ |
| Frame → height | slot ← frame | block ← header; `eth_getBlockByNumber` per block or batched `eth_getBlockReceipts` | No | differ |
| Decoding | program id + IDL | contract + topic0 + ABI | trait `VenueDecoder` shared, impls per family | **holds** |
| Token discovery | create instruction + Metaplex | factory `TokenLaunched`; a plain ERC-20 deploy emits nothing special — non-launchpad tokens are discovered from first `Transfer` / `PoolInitialized` | registry model shared, discovery per chain **and venue** | differ |
| Finality | slot status | parent hash + depth + L1 posting | marker contract shared, tracker per family | **holds** |
| Identity and dedupe | sig + ix_path | tx hash + within-tx index | yes (`ChainEvent`) | **holds** |
| State (cards, boards, candles) | per token; price from synthetic reserves | per token; price from pool ratio or curve maths | mostly; price derivation per venue | **holds** |
| Quote and USD | Pyth | on-chain V3 windows or oracle (Chainlink "live at mainnet", reported) | normalisation interface shared | **holds** |
| Storage | `pulse` | `pulse_evm` (family DB) | table families per VM family, chain first in key | **holds** |
| Realtime frames | rooms | rooms `{chain}:{token}` | yes | **holds** |
| Serving API | `/pulse/*` | `/{chain}/pulse/*` | yes | **holds** |
| Execution | tx build, blockhash, Jito/priority, Jupiter | nonce, gas, router calls, approvals/Permit2 | No | **differ entirely** |
| Signing | Privy Solana / local keystore | secp256k1, EIP-1559, optionally ERC-4337 | No | differ |

What the test added to the rev-2 conclusion: (a) ERC-20 token discovery is not free outside a launchpad, so
"token lifecycle" is a **venue** concern; (b) execution is a separate adapter family; (c) the within-tx log
index requirement forces receipt-aware fetching and changes the provider cost model.

## 2. Trait sketch (doc 17 §3)

```
ChainDescriptor            // static registry entry, loaded and verified at boot
  chain: ChainId; vm_family: Svm|Evm; chain_ref
  finality_tiers: [T0 soft, T1 depth-N, T2 posted/finalized]
  ordering: ChainCursor kind; provider_budget; breaker policy

Transport                  // per family; owns the provider session
  connect(cursor) -> FrameStream           // Solana: LaserStream from_slot; EVM: newHeads WSS + range replay
  replay(range|cursor) -> FrameStream      // EVM: eth_getBlockReceipts / eth_getLogs by block range
  health() -> {connected, last_block, lag_vs_head, reconnects}   // adapter_* metrics of ADR-030 §6

VenueDecoder (shared trait, impl per family and venue)
  matches(frame) -> bool                   // program-id / topic0 pre-dispatch (fix 2e)
  decode(frame, ctx: &DecodeContext) -> [ChainEvent]
  // ctx is READ-ONLY: pool lookup, quote book, card exists, native adoption state.
  // Decoders never mutate registry state (this is what makes E9 determinism and decomposition possible).

Discovery                  // per family and venue
  discover(event) -> TokenBorn | PoolInitialized | None

FinalityTracker            // per family
  observe(frame|header) -> [HeightMarker {Confirmed|Final|Dead|Undo|CoverageGap}]
  // Solana: slot status stream. EVM: parent-hash + depth + `removed:true` + posted batch.

ChainEvent                 // the neutral boundary type; immutable
  chain; event_id; cursor: ChainCursor; block_ref; tx_ref; kind; payload (typed); tier (T0/T1/T2); observed_at

ExecutionAdapter           // separate family; not part of ingestion (ADR-029)
  build(intent) -> UnsignedTx ; simulate ; sign(wallet policy) ; submit
  status(tx) -> Landed | Failed | NotLanded(proven) | Unknown
  fee_model ; nonce_or_blockhash_policy ; replacement_semantics
```

`DecodeContext` (seam S5, R-26) is the precondition: today 17 parsers read mutable registry maps
(`pumpswap_pools`, `pending_pumpswap`, `bc_pda_cache`, `evicted_markets`, the quote book), so no decode
pool, no decomposition and no determinism test is possible (PA-14-05). The refactor is behaviour-preserving
and gated by a zero-diff dual decode on the tee.

## 3. Decoder rules (rev-2 §5.1, kept)

- Decoders are **pure**: no RPC, Redis or ClickHouse call inside `decode`. ft-1 mixed sequential
  `eth_call`s into its main loop; that was its hang risk.
- Enrichment the decoder cannot derive from the frame (decimals, curve params, pool token order) is requested
  via `enrichment_needs`, resolved on the adapter's enrichment lane, cached, and **emitted as events**
  (`TokenMeta`/`PoolState`), never inline on the decode lane.
- `DecodeError::UnknownVersion { program_or_contract }` is a parser-drift marker routed to the control lane and
  alerted; a new contract version never shows up as silent mis-decodes.
- Every decoder ships **golden vectors** (captured frames + expected `ChainEvent`s) run in CI; `Malformed = 0`
  on a 24 h shadow is an onboarding gate.
- Shared launchpad lifecycle: `Created → CurveTrade* → Graduated(to_pool) → PoolTrade*` (pump.fun →
  PumpSwap; Pons curve → Uniswap v4 hook). `Graduated` carries `to_pool` and the adapter adds it to the
  subscription filter in the same height — ft-1 never subscribed the Pons meme hook, so graduated tokens
  silently stopped trading while coverage advanced. Sniper/bundler/dev windows are expressed **in time** and
  converted to heights through the observed block rate.

## 4. Normalisation: what every adapter produces, what is derived

| Layer | Content | Owner |
|---|---|---|
| Per-chain events | fills, creates, migrations, transfers, balance deltas, pool state, finality markers | adapter (below `ChainEvent`) |
| Neutral facts | `Fill{asset, quote_asset, side, base_raw, quote_raw, price_native}`, `Create`, `Migrate`, `Transfer`, `HolderDelta` | chain-neutral fold |
| Enrichment | USD price, metadata — logged as events or inputs recorded for deterministic reruns | enrichment stage |
| Per-chain derivation | price from synthetic reserves (SVM) vs pool ratio/curve (EVM); holders from account updates (SVM) vs `Transfer` deltas (EVM; **do not port ft-1's snapshot rewrite**, 300× trade bytes) | per venue |
| Ordering | total order per chain only; cross-chain views at read time | read side |

Adapter observability requirements (ADR-030 §6, doc 13 7.6): `adapter_connected`, `adapter_last_block`,
`adapter_reconnects_total`, `adapter_replay_requests_total{kind}`, `adapter_expected_blocks_total` /
`adapter_received_blocks_total`, the provider's own claim when it has one, unit conversion and identity as
info gauges, an `rpc_sample_reconcile` job at 1 in N blocks, every row tagged `chain`, `adapter`, `lane`;
fail closed on an unknown chain.

## 5. The two adapters, concretely

**Solana (family svm, existing, may stay bespoke):** LaserStream gRPC (`from_slot`, ~24 h replay, status
stream) → instruction decode by program id + account updates → slot-status tracker (processed → confirmed →
finalized; dead slot → `Undo`). Credit budget per lane with a reserved status-oracle budget (ADR-036).

**Robinhood (family evm, flavour orbit, all new):** `newHeads` WSS (sequencer feed optional, Q6) +
`eth_getBlockReceipts` at head − N + `eth_getLogs` range replay on an archive endpoint → log decode by
contract + topic0 + ABI, position = within-tx log index; discovery from factory events (Pons
`TokenLaunched`), `PoolInitialized`, first `Transfer` → parent-hash + depth-N + L1-posted tracker;
`removed:true` → `Undo`; chain id 4663 verified at boot. Own CU budget and breaker; second endpoint configured
before exposure (FM-IN-10). Vendor is Q14.

## 6. Execution adapter (ADR-029; built only if Q2 = trade)

- `status(tx)` returns exactly one of `Landed | Failed | NotLanded(proven) | Unknown`. **A transport or parse
  error is never `NotLanded`**; a re-sign or re-submit is allowed only on `NotLanded(proven)` (blockhash
  expired and not found by an independent oracle on Solana; nonce consumed by another tx on EVM). This is
  the same rule that fixes the Solana buy double-execution (PA-09-03, R-07) and is a hard prerequisite.
- EVM specifics: nonce manager, EIP-1559 gas and same-nonce replacement, router calls (Uniswap v3/v4, Pons
  curve), approvals/Permit2, secp256k1 signer (Privy EVM support **unverified**, PA-11-07), fills reconcile to
  receipts not to the trigger event, ETH gas floor replaces the SOL exit floor in the funding gate.
- Invariants I1–I12 from doc 09 are restated per chain as acceptance tests; paper mode (I9) first; no live EVM
  bot before 14 days of paper parity and the finality tiers exist.
- Provider for execution has its own budget and breaker; the status oracle never shares credits with
  ingestion backfills (ADR-036).
- Rejected: reuse the Solana executor with a chain switch (ambiguity classes do not map); ERC-4337 first
  (unverified, adds a bundler dependency); user-signed-in-browser-only is a possible Q2 answer, not excluded.
