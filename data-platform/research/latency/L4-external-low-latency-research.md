# L4. External research: how the fastest terminals reach near-zero perceived latency, and where the physical floors are

*Primary-source research, 2026-09-15. Builds on `architect/data-platform/research/competitors-and-indexers.md` (2026-09-14) and does not repeat it. Where a fact is already there (Axiom's job post, the `cluster-gcp-*` ws regions, `tx.axiomext.net` in ap-southeast-1, LaserStream replay and regions, Triton's shred racing, DoubleZero Edge at launch, the Alpenglow date, SIMD-0525), it is referenced as "(E §x)".*

**Labels.**
- **FACT** is stated by a primary source (URL given). **FACT (vendor)** is a vendor's claim about itself or a benchmark it ran against competitors; treat it as directional.
- **FACT (secondary)** is a news or search summary with no primary page fetched.
- `[measured]` means I measured it this session and give the method. `[obs-prior]` is a first-hand observation recorded in our memory notes on 2026-08-31.
- **INFERENCE** is my own reasoning. **REC-INPUT** is what the finding suggests for TrenchersAI.

**Method caveat.** WebFetch returns a model summary, so quotes are the extractor's quotations. The Netticode leaderboard and the WonderNetwork ping tables were pulled as raw JSON/HTML with curl, so those numbers are exact.

---

## 0. Headline findings

1. **Our lag is not at the physics floor.**
   - Ingest (the time from a trade on Solana to the event reaching our server) is not bounded by physics. With a Frankfurt ingest, a trade by a Frankfurt leader is visible **~10–25 ms** after the leader executes it (shred arrival + deshred). A trade by an Amsterdam leader adds ~5 ms, New York ~41 ms and Tokyo ~109 ms one-way.
   - Our prod ingest lag is **p50 1.57 s / p99 2.49 s** block→applied, with a publish lag p99 of **620 ms** (`live-measurements-2026-09-14.md` §6.2, §10).
   - **INFERENCE:** part of that 1.57 s may be how it is measured (Solana `blockTime` has 1-second resolution). Even so, the gap to the floor is two orders of magnitude and sits in our pipeline, not in the network.
2. **Pre-execution ("preprocessed" / "deshred") is now a commodity feed, and it is only ~6–8 ms ahead of `processed`.**
   - Helius `preprocessedSubscribe` is "up to 8 ms" / "~8 ms faster on average" than processed. It went to public beta on 2026-08-28 as a WebSocket at 0.1 credit per tx, on all paid plans.
   - Triton Deshred measures p50 6.3 ms / p90 20 ms from shred arrival.
   - **INFERENCE:** the big wins are geography and our own pipeline, not preprocessed-vs-processed. Preprocessed matters mainly for *seeing your own submitted tx early*.
3. **Alpenglow changes what "confirmed" means from 2026-09-28** (E §0.3).
   - Votor finalizes a block in ~100 ms (fast path, ≥80% stake) or ~150 ms (two rounds, 60%). "confirmed and finalized become the same thing", and every Geyser event gains a `bank_id` (https://solana.com/upgrades/alpenglow, https://www.helius.dev/blog/alpenglow).
   - Rotor, the Turbine replacement, is "not yet scheduled".
   - **INFERENCE:** from October, a confirmed badge can follow the processed trade by roughly the rest of the slot plus ~150 ms. The long "processed → confirmed (a few s) → finalized (12.8 s)" gap that justified heavy optimistic UI mostly disappears.
4. **Slot time is 300 ms on mainnet today, not 400 ms.**
   - 350 ms went live 2026-08-19 (epoch 1019) and 300 ms on 2026-08-25 (epoch 1023). 250 ms and 200 ms are pending, gated on skip rate (https://solana.com/upgrades/reduced-slot-times).
   - Ticks per slot stay at 64, so a tick is ~4.7 ms at 300 ms (INFERENCE: 300/64).
   - Blockhash expiry is ~60 s now and will be ~40 s at 200 ms.
5. **Leaders are concentrated in Frankfurt**, so Frankfurt is the right ingest *and* submission metro.
   - Frankfurt holds 35.3% of leader slots, Germany 36.1% and Europe 72.9% (Sept 2026; FACT (secondary), cryptobriefing citing Validators Solutions).
   - TeraSwitch hosts "~59% of validators and produces ~59% of leader slots", and Amsterdam has "roughly one-quarter of all slots" (Glassnode, April 2026: https://latency.glassnode.com/solana/about).
6. **The transaction path, not the data path, is where terminals compete publicly.**
   - GMGN claims "<0.3 s end-to-end order submission" (E §1.2).
   - Jupiter Beam lands in "0–1 block (~50–400 ms)" (https://developers.jup.ag/docs/ultra).
   - On the independent Netticode leaderboard, the best Frankfurt sender (Nozomi) shows p50 **135 ms** at p50 slot offset 0 (n=31). Jito's block engine shows p50 **633 ms** at slot offset 2 `[measured, JSON]`.
   - Chorus One found Jito tips and priority fees have "insignificant" effect on landing latency, and SWQoS is the lever.
7. **Signing location is a ~50–150 ms item.**
   - Turnkey claims enclave signing at "sub-100ms" (https://x.com/turnkeyhq/status/1947385692470055347; 50–100 ms per https://blog.quicknode.com/feature-friday-turnkey/).
   - Privy's own README says TEE signing is benchmarked separately and "on-device signing [is] typically 5–20 ms" (https://github.com/privy-io/slate).
   - Privy multi-region cut signing latency "~50–75%" for global users (https://privy.io/blog/lowering-latency-with-multi-region-wallet-infrastructure, 2025-08-20).
   - Axiom uses Turnkey (https://docs.axiom.trade/faqs.md). Per [obs-prior] it signs client-side and fans the signed tx out from the browser to Jito, Nozomi, 0slot and Astralane.

---

## 1. Solana timing physics

### 1.1 Block production: when a transaction first exists on the wire

- **FACT.** The leader "produces continuously throughout the slot, emitting shreds as they're ready". Entries of "up to 64 transactions per entry" are "sent out" as soon as they are executed and hashed into PoH, not at the end of the slot. There are 64 ticks per slot (FACT (secondary, technical blog): https://www.ruggero.io/blog/how_solana_builds_blocks/). Tick verification is documented at https://docs.anza.xyz/proposals/tick-verification.
- **FACT.** Turbine fanout is 200 per layer and "most validators are only 2–3 hops away". A 6 MB block with erasure coding crosses us-east-1 → eu-north-1 in ~100 ms over UDP (https://www.helius.dev/blog/turbine-block-propagation-on-solana).
- **FACT (vendor blog, secondary).** Nodes 2–3 hops from the leader wait an extra 100–300 ms for Turbine. ShredStream-style feeds were 100–200 ms faster than public RPC and 30–50 ms faster than a local Geyser node (Chainstack, https://chainstack.com/how-to-improve-solana-rpc-latency-with-shredstream/).
- **FACT.** Triton defines the slot lifecycle as FirstShredReceived → CreatedBank → Completed → Processed/Frozen → Confirmed → Finalized. It warns that "an endpoint 40 ms away will show 40 ms additional waiting time regardless of processing speed" and that "HTTP/2 window size for heavy subscriptions matters a lot" (https://blog.triton.one/how-to-benchmark-solana-rpc-endpoints/).
- **FACT.** Since Agave 3.0, Geyser transaction notifications are sent *before* `SlotStatus::Processed` (E §2.11). Processed tx events therefore stream mid-slot, not at the slot boundary.

### 1.2 Visibility stages (a third-party trade, ingest in Frankfurt)

| Stage | Typical delay after leader execution | Source / basis |
|---|---|---|
| Entry shredded and broadcast by leader | ~0–5 ms (one tick ≈ 4.7 ms at 300 ms slots) | INFERENCE from continuous broadcast + 64 ticks/slot |
| First shred at an ingest box in the same metro as the leader | ≤1–3 ms network; best feeds differ by p50 ~1.7–3 ms, p95 ~15–27 ms | Shreder benchmarks (vendor), §2 |
| First shred, leader in another metro | + one-way RTT: AMS→FRA ~5 ms, NY→FRA ~41 ms, TYO→FRA ~109 ms, SGP→FRA ~79 ms | `[measured]` WonderNetwork ping RTT/2, §1.4 |
| Deshredded tx (pre-execution) | p50 6.3 ms, p90 20 ms after shred arrival | FACT: https://blog.triton.one/deshred-transactions-the-fastest-path-to-solana-data/ |
| `processed` (executed, Geyser) | ~8 ms after preprocessed on average | FACT (vendor): https://www.helius.dev/blog/solana-shreds, https://www.helius.dev/laserstream |
| `confirmed` today (TowerBFT) | optimistic confirmation ~0.5–1 s (secondary); Helius docs say "a few seconds" | https://www.ruggero.io/blog/how_solana_builds_blocks/; E §2.9 |
| `finalized` today | ~12.8 s | https://solana.com/upgrades/alpenglow |
| `confirmed` = `finalized` under Alpenglow Votor | block finality ~100 ms (≥80% stake) / ~150 ms (60%, two rounds) after the block | FACT: https://www.helius.dev/blog/alpenglow ("2x multiplier on the raw network floor"; with ~70 ms longest one-way latency, fast path 120–150 ms) |
| Rotor (Phase 2, unscheduled) | 1,500 shreds in 18 ms at 1 Gb/s; ~150 nodes (80% of stake) in ~2 ms | FACT (Anza simulation via Helius): https://www.helius.dev/blog/alpenglow |

**INFERENCE (per-transaction confirmed latency under Alpenglow).** Votor works on whole blocks. A tx executed early in a 300 ms slot therefore waits for the rest of the slot, then propagation, then ~100–150 ms. Expect "processed → confirmed" of roughly **150–450 ms** (not ms-level) from October, falling further at 200 ms slots.

### 1.3 Leader geography

- **FACT (secondary, Sept 2026).** Frankfurt 35.3% of leader slots, Germany 36.1%, Europe 72.9%. In July these were Frankfurt 25.9% and Europe ~67–68.5%. Frankfurt and Amsterdam together produce 52% of blocks and hold 53% of stake (https://cryptobriefing.com/europe-solana-leader-slots-germany-dominance/, https://coinfomania.com/frankfurt-and-amsterdam-drive-53-of-solanas-block-production/).
- **FACT.** "TeraSwitch Networks hosts ~59% of validators and produces ~59% of leader slots"; "the majority of leader slots are produced in Western Europe (Germany, Netherlands, UK)"; Amsterdam is roughly one-quarter of slots (Glassnode Latency Monitor, April 2026: https://latency.glassnode.com/solana/about).
- **FACT.** DoubleZero's delegation program Phase II (2026-03-09) gives the largest delegations to São Paulo, Singapore, Hong Kong and Tokyo validators, up to 600 K SOL per region (secondary: https://bex.co/blog/2026/03/11/doublezero-phase-2-solana-geographic-decentralization).
- **INFERENCE.**
  - Roughly 60% of slots are produced within ~5 ms one-way of Frankfurt. Most of the rest are in London (~7 ms), NY/Chicago (~41–52 ms) or Tokyo/Singapore (~80–110 ms).
  - A single Frankfurt ingest sees the median trade ~within 10 ms of the earliest possible observer anywhere. A US or Asia ingest would see *most* trades 40–110 ms later.
  - This confirms the earlier "keep ingest in Frankfurt" decision (memory `multi-region-fanout-plan`). Watch the Asia delegation push: if Tokyo/Singapore share rises materially, a second shred source there wins those slots.

### 1.4 Physical network floors `[measured]`

WonderNetwork public ping RTT, first (latest) hourly average in ms, fetched 2026-09-15 with curl from `wondernetwork.com/pings/<A>/<B>`:

| Pair | RTT avg | One-way ≈ |
|---|---|---|
| Frankfurt ↔ Amsterdam | 11.6 (min 10.1) | 5 |
| Frankfurt ↔ London | 14.2 | 7 |
| Frankfurt ↔ New York | 83.0 | 41 |
| Amsterdam ↔ New York | 76.4 | 38 |
| Frankfurt ↔ Chicago | 104.5 | 52 |
| Frankfurt ↔ Mumbai | 132.1 (one hourly row showed 184) | 66 |
| Amsterdam ↔ Mumbai | 118.0 | 59 |
| Frankfurt ↔ Singapore | 158.2 | 79 |
| Frankfurt ↔ Tokyo | 218–230 | 109 |
| Singapore ↔ Tokyo | 66.0 | 33 |
| Mumbai ↔ Singapore | 155.9 | 78 |
| New York ↔ Tokyo | 173.1 | 87 |
| Los Angeles ↔ Tokyo | 105.3 | 53 |

**INFERENCE.**
- From Mumbai, Amsterdam (~118 ms RTT) is closer than Singapore (~156 ms). An India user is better served by an EU edge than an SG edge, which matches Axiom's picker showing EU-W at ~150 ms RTT from India (memory `multi-region-fanout-plan`).
- A US-East edge region saves US users ~80 ms RTT; an APAC edge saves Tokyo/SG users ~150–200 ms RTT.

---

## 2. Data-feed options ranked by latency

Most latency numbers here are vendor benchmarks. The Shreder figures are *deltas behind Shreder's own feed* in Frankfurt (TeraSwitch FRA2), not absolute latency.

| Rank / option | What you get | Published latency | Consumption / cost | Source |
|---|---|---|---|---|
| **1. DoubleZero Edge (raw leader shreds, multicast)** | Raw UDP shreds straight from leaders; deshred yourself | Launch claim: average 6 ms advantage (E §2.10). "Up to 20 ms faster in Europe, 80 ms in the U.S., and over 100 ms in Asia" at congestion (secondary). Triton: wins ~90% vs alternatives (E §2.10). Post-enforcement 2026-09-10: "leader shreds on DoubleZero beating all competitors by 70%+" (claim, undefined metric). Shreder vendor bench: DZ p50 1.69 / p95 15.06 / p99 24.45 ms behind Shreder Binary | **GRE tunnel + multicast** (groups `233.84.178.1:7733` leader, `.16` root), BGP/PIM, Solana CLI + DZ client. **$1,500/mo** Frankfurt/Amsterdam, $900 London/NY/SG/Tokyo, $450 others. Earlier pricing was 30–100 USDC/epoch. Jito's recommended ShredStream replacement | https://docs.malbeclabs.com/Edge%20Subscriber%20Connection/; https://solanacompass.com/news/doublezero-removes-unauthorized-shred-retransmitters-claims-70-plus-lead-over-all-competitors; https://shreder.xyz/benchmarks/ |
| **1b. Shreder (raw / decoded / binary shreds, "Fastlane" Geyser)** | Raw UDP, decoded shreds, Yellowstone-compatible gRPC | Vendor: beats Jito ShredStream 97.28% (Jito p50 4.61 ms behind), Helius raw shreds 83% (Helius p50 2.31 ms behind), DZ 81% | Frankfurt-centric; pricing not fetched | https://shreder.xyz/benchmarks/ (vendor) |
| **1c. bloXroute OFR Shred Stream** | UDP shreds from bloXroute's relay | "the earliest point at which block data becomes available"; no numbers | FRA (TeraSwitch FRA2, Latitude FRA2), AMS, TKY, NY (EWR2, Latitude NYC), SGP | https://docs.bloxroute.com/solana/optimized-feed-relay/shred-stream |
| ~~Jito ShredStream~~ | — | — | **Shut down 2026-09-05** (E §2.11) | https://docs.jito.wtf/lowlatencytxnfeed/ |
| **2. Triton Deshred (Dragon's Mouth `SubscribeDeshred`)** | Pre-execution txs over gRPC: slot, signature, is_vote, raw tx, ALT-loaded addresses; **no** status, logs, balances or inner instructions | p50 6.3 ms / p90 20 ms from shred arrival. Triton races DZ Edge, (ex-)Jito, Turbine and its own leaders (E §2.10) | "All plans", paid beta. The open-source yellowstone server returns `UNIMPLEMENTED`; the feature is on the `master-triton-ext` branch only | https://blog.triton.one/deshred-transactions-the-fastest-path-to-solana-data/; https://github.com/rpcpool/yellowstone-grpc |
| **2b. Helius preprocessed transactions** | Decoded pre-execution txs, "primarily shreds … supplemented by preconfirmation signals"; no meta | "up to 8 ms before processed" | **WebSocket `preprocessedSubscribe`**, 0.1 credit/message, all paid plans, 10 connections/key; public beta 2026-08-28. The gRPC route is to be deprecated (secondary) | https://www.helius.dev/docs/preprocessed-transactions/overview; https://solanacompass.com/news/helius-launches-preprocessedsubscribe-stream-pre-execution-solana-transactions |
| **3. Helius LaserStream (processed/confirmed gRPC)** | Full Yellowstone gRPC with meta | Vendor bench vs Shreder Fastlane: p50 2.92 / p95 26.58 / p99 45.08 ms behind, 13.6% first (2026-06-02). Helius WSS became LaserStream-backed, "reducing latency … by up to 200 ms" | 9 regions (E §2.9); Business plan+; 20 credits/MB (~$100/TB) since 2026-04-07; data add-ons $400/5 TB … $6,000/100 TB | https://shreder.xyz/benchmarks/shreder-fastlane-vs-helius-laserstream/; https://www.helius.dev/blog/laserstream-websockets; https://www.helius.dev/laserstream |
| **4. Other Geyser gRPC (Alchemy, QuickNode, Shyft, Triton standard)** | Yellowstone gRPC | Vendor bench deltas behind Shreder: Shyft p50 14.0 / p95 59.5 ms; Alchemy p50 19.6 / p95 67.2 ms; QuickNode p50 20.6 / p95 122.8 / p99 255.7 ms; Triton Geyser FRA p50 160.5 ms (an outlier; likely plan or endpoint, treat with suspicion) | — | https://shreder.xyz/benchmarks/ (vendor) |
| **5. Own RPC node + Geyser plugin** | Everything, at our own node's replay speed | No primary number. INFERENCE: an unstaked RPC sits deep in the stake-weighted Turbine tree, so it is *slower* than shred feeds unless paired with one; Chainstack's 30–50 ms figure is secondary | Anza RPC spec: 16c/32t recommended, **512 GB+ RAM for all account indexes**, separate NVMe for accounts, ledger and snapshots, 1 Gbps unstaked / 10 Gbps recommended staked | https://docs.anza.xyz/operations/requirements |
| **6. Standard RPC WebSocket / webhooks** | JSON logs/account notifications | "hundreds of milliseconds" to "400 ms to 30 s depending on commitment" | — | https://www.helius.dev/blog/solana-shreds |

**What "ten milliseconds is a product difference" implies (INFERENCE).**
- The difference between the top three feed classes is 2–25 ms at p50–p95. Axiom's bar (E §1.1) is at that granularity. It means *every* internal hop must be single-digit ms: decode, aggregate, publish and fan-out. Seconds-scale batching or DB round-trips on the hot path cannot be there.
- It also means they measure p95, not averages. Vendor tables show p95 deltas 5–10× the p50.

**REC-INPUT (feeds).**
1. Keep LaserStream processed as the system of record.
2. Add Helius `preprocessedSubscribe` as a cheap, same-vendor early lane, used for (a) own-tx "seen by network" and (b) the new-token / first-trade signal. It is a WebSocket priced per message, with no new infra.
3. Treat raw shreds (DoubleZero Edge at $1.5 K/mo Frankfurt, GRE + multicast, x86-only, own deshredder) as a later step. It buys ~2–25 ms, which only matters once our internal p50 is under ~20 ms.
4. Get written ToS clarity on redistribution first. The Helius ToS §7 concern is noted in memory `multi-region-fanout-plan`; Edge has its own redistribution clause.

---

## 3. Transaction submission paths

| Path | Mechanism | Published latency / landing | Regions / access | Source |
|---|---|---|---|---|
| **Helius Sender** | Dual-routes to SWQoS + Jito (and "Harmonic, Rakurai, etc.") | "typical land-time ≤ 1.5 slots" (search summary of docs); Netticode `beta.helius-rpc.com` FRA p50 248 ms / p95 800 ms, p50 slot 1 (n=556) | `http://{slc,ewr,lon,fra,ams,sg,tyo}-sender.helius-rpc.com/fast` for servers, `https://sender.helius-rpc.com/fast` for **browsers**; `/ping` keep-warm (idle > 5 s); 50 TPS default; tip ≥0.001 SOL for all paths, ≥5,000 lamports SWQoS-only; `?mev-protect=true` | https://www.helius.dev/docs/sending-transactions/sender |
| **Nozomi (Temporal)** | Multi-region relay | Netticode `fra2.secure.nozomi.temporal.xyz` p50 **135** / p95 233 / p99 307 ms, slot offset p50 0 / p90 1 (n=31, 2026-06-03). bloXroute's Jan-2025 vendor bench: P90 1.875 s, +4 slots | Newark, Pittsburgh, Ashburn, LA, Frankfurt, Amsterdam, London, Tokyo, Singapore. Per the search summary of the Nozomi docs, "Cloudflare-fronted hosts add one more CDN hop", so use direct hosts | https://leaderboard.netticode.com/ `[measured JSON]`; https://orbitservers.io/blog/solana-transaction-senders-latency-guide |
| **Jito Block Engine** | Bundles (≤5 tx, atomic, same slot) / `sendTransaction` | Netticode `mainnet.block-engine.jito.wtf` p50 **633** / p95 1,960 ms, slot p50 2 / p90 4 (n=1,157). Chorus One: tips have "insignificant" effect on latency | Amsterdam, Dublin, Frankfurt, London, NY, SLC, Singapore, Tokyo; 1 req/s/IP/region default; min tip 1,000 lamports; `tip_floor` API | https://docs.jito.wtf/lowlatencytxnsend/; https://chorus.one/reports-research/transaction-latency-on-solana-do-swqos-priority-fees-and-jito-tips-make-your-transactions-land-faster |
| **Public `api.mainnet-beta` (control)** | Plain RPC | Netticode p50 147 / p95 715 ms, slot p50 1 (n=1,972) | — | Netticode JSON |
| **bloXroute Trader API** | BDN + SWQoS | Vendor Jan-2025: swQoS P90 1.414 s / +3 slots. GMGN case study (2024-08-27): inclusion 92%→98%, "finality" 3–5 s → 1–3 s | `{uk,ny,germany,amsterdam,tokyo,global}.solana.dex.blxrbdn.com`. Docs: send to the closest region **and** `global` in parallel; use EDNS-Client-Subnet DNS resolvers for correct geo | https://docs.bloxroute.com/solana/trader-api/introduction/regions; https://bloxroute.com/pulse/gmgn-case-study/ |
| **Astralane Iris** | Jito + Paladin + SWQoS, leader-aware | Vendor: "0–1 p90 slot latency" | AMS, FRA, NY, LA; WebSocket tx submission supported | https://marketplace.quicknode.com/add-on/iris-transaction-sender; https://astralane.gitbook.io/docs/low-latency/submit-transactions |
| **0slot** | Relay | No neutral numbers. OrbitServers excluded it because its hostnames resolve to CDN anycast IPs | NY, FRA, AMS, TYO, LA names | https://orbitservers.io/blog/solana-transaction-senders-latency-guide |
| **Jupiter Ultra (Beam)** | Aggregator with its own landing engine | "Lands in 0–1 block (~50–400 ms)"; `/order` ~300 ms; `/execute` roundtrip Metis 700 ms / JupiterZ 2 s; "95% of all swaps executed under 2 seconds" | — | https://developers.jup.ag/docs/ultra |
| **BullX HyperRouter** | BullX-exclusive BDN; falls back to bloXroute | No ms numbers; at a 0.002 SOL fee it broadcasts across Tokyo, Frankfurt, Amsterdam, London, US West and US East | — | https://bullx.gitbook.io/bullx-neo-docs/fees-and-gas |

**Mechanics that set the floor.**
- **FACT: SWQoS.** "80% of a leader's TPU capacity" is reserved for stake-weighted traffic. RPCs gain "virtual stake" via `--staked-nodes-overrides` on the validator and `--rpc-send-transaction-tpu-peer` on the RPC, and "will not work unless BOTH sides are properly configured" (https://solana.com/developers/guides/advanced/stake-weighted-qos). Chorus One (Nov 2024): swQoS is "the most reliable for reducing latency", while priority fees have a "minuscule effect on landing times".
- **FACT: blockhash.**
  - Fetch with `confirmed`, poll frequently so a fresh blockhash already exists when the user clicks, and replace it right before signing.
  - Always set `preflightCommitment` to the same commitment as the blockhash.
  - Track `lastValidBlockHeight` (https://solana.com/developers/guides/advanced/confirmation).
  - Validity is ~60 s at 300 ms slots and ~40 s at 200 ms (https://solana.com/upgrades/reduced-slot-times).
- **FACT (vendor).**
  - `skipPreflight: true`, because preflight can add "upwards of 100 ms".
  - `maxRetries: 0`.
  - Ping idle connections.
  - Tip at the 75th percentile of Jito `tip_floor`, and simulate to set compute units rather than defaulting to 200 K (https://www.helius.dev/blog/zero-slot).
- **FACT: signing.**
  - Turnkey enclave "sub-100ms" / 50–100 ms, versus "5–10 s" for MPC (vendor).
  - Privy on-device 5–20 ms (vendor).
  - Privy's SLATE is an open signing-latency benchmark across Privy, CDP, Dfns, Dynamic, Para and Turnkey. Its README sample shows ~152 ms median for Privy TEE on Ethereum; that is a sample output, not a published result (https://github.com/privy-io/slate).
- **INFERENCE: the latency budget from click to landed** for a Frankfurt leader and an India user:

  | Step | Remote-signing path | Browser-signing path |
  |---|---|---|
  | UI → sign | ~50–150 ms (remote TEE) | ~5–20 ms (on-device) |
  | Signed tx → sender | ~66 ms one-way to a Frankfurt server (FRA sender) | ~5–30 ms to a nearby sender PoP, plus the sender's internal hop to the leader |
  | Sender → leader TPU / Jito | ~1–5 ms | ~1–5 ms |
  | Wait for inclusion in the leader's current or next block | 0–300 ms | 0–300 ms |
  | **Total** | ~150–500 ms | — |

  This is why GMGN (<0.3 s) and Padre ("~300 ms fills", secondary) quote ~300 ms. The floor is roughly one slot. Only the pre-slot overhead can be removed: signing, the RTT to the sender, and a stale blockhash.

**REC-INPUT (submission).**
1. Place the submission server in **Frankfurt next to the leaders**, not near users.
2. Or send from the browser to Helius Sender's global HTTPS plus Nozomi direct in parallel (our `browser-rails.ts` exists, flag OFF per memory).
3. Prefetch and rotate blockhashes every ≤2 slots.
4. Warm the sender connections.
5. Skip preflight.
6. Prefer SWQoS-carrying senders over Jito-only for speed.
7. Keep Jito for MEV-protected mode.
8. Measure with Netticode-style shred-timestamped landing (slot offset + ms), not "time to RPC confirmation".

---

## 4. Competitor delivery patterns (only what sources substantiate)

| Competitor | Data delivery | Execution | Evidence |
|---|---|---|---|
| **Axiom** | `uWebSockets/20` servers; 9+ `cluster-gcp-*` regional WS origins behind Cloudflare anycast (E §1.1). The client measures per-region HTTPS RTT and **halves it for display**; picking a region changes only the WS hostname (REST fixed to `api2`) | Client-side signing with Turnkey wallets. The signed tx is fanned from the browser to Jito, Nozomi, 0slot and Astralane. "Secure" MEV mode sends only to Jito/whitelisted validators, while "Off" "broadcast[s] to both Jito and standard block leaders". Defaults: 0.001 SOL priority fee + 0.001 SOL tip. Non-CF host `tx.axiomext.net` on EC2 ap-southeast-1 (E §1.1) | [obs-prior] 2026-08-31 bundle read; https://docs.axiom.trade/getting-started/fees/solana-fees; https://docs.axiom.trade/faqs.md. `[measured]` 2026-09-15: `tx.axiomext.net` → 54.169.55.91 (ap-southeast-1), `socket8`/`cluster-gcp-mec1`/`tx-custom` → CF 172.66.41.35/42.221; `tx-asia`/`tx-pro` NXDOMAIN; no other `*.axiomext.net` names in CT (wildcard cert only) |
| **GMGN** | "Multi-region deployment, millisecond response" | "Order submission under 0.3 s end-to-end"; used bloXroute Trader API for submission, anti-MEV and status (2024) | E §1.2; https://bloxroute.com/pulse/gmgn-case-study/ |
| **BullX** | Frontend `neo.bullx.io` on Vercel `[measured]` (CNAME `cname.vercel-dns.com`) | HyperRouter, a private BDN with 6 edges and bloXroute fallback; 0.002 SOL fee buys all-region propagation | https://bullx.gitbook.io/bullx-neo-docs/fees-and-gas |
| **Padre / Terminal** | — | "Inferno Mode": automatic priority fee + multi-builder routing, "~300 ms fills" | FACT (secondary / X post): https://x.com/PadreApp/status/1892612445589668280 |
| **Photon, Trojan, Maestro, Nova, Bloom** | — | Only review-site claims ("<0.3 s", "0.15 s snipe"); **unsubstantiated** by primary docs | — |
| **Jupiter** | — | Beam: 0–1 block | https://developers.jup.ag/docs/ultra |
| **Codex (data vendor)** | Per-subscription commitment `Preprocessed / Processed / Confirmed`; ≤25 tokens per `onPricesUpdated`; each message billed | — | E §1.6 |
| **DEX Screener / Birdeye** | No latency or architecture disclosures (E §1.4–1.5) | — | — |

**Optimistic-UI patterns with primary support.**
- **Commitment as a visible tier.** Codex exposes all three tiers. Moralis delivers the same event twice, `confirmed:false` then `true` (E §1.7). Base's `pending` tag is the current Flashblock, updated every ~200 ms, usable "up to 1.8 seconds before block finalization" (https://docs.base.org/base-chain/flashblocks/app-integration).
- **Pre-execution is not truth.**
  - Helius: "can fail, be dropped, or land on a different fork"; dedupe by signature and reconcile against processed/confirmed.
  - Triton: "may fail execution, land on a forked slot, or never confirm".
  - Codex: "many preprocessed events will error and never be processed".
- **Deterministic client-side prediction for bonding curves.** Pump.fun's curve is a constant-product AMM over virtual reserves with a 1.25% total fee (https://pump.fun/docs/bonding-curve). The buy output follows y_old − k/(x_old+Δx) (secondary SDK doc: https://github.com/nirholas/pump-fun-sdk/blob/main/docs/bonding-curve-math.md).
  - **INFERENCE:** given the last processed reserves, the client can render its own trade's fill, the new price and a market-cap tick *at click time*.
  - It then corrects when the processed event arrives; the only error is trades that landed ahead of it in the same slot.

---

## 5. WebSocket fan-out at scale

| Topic | Primary facts | INFERENCE / REC-INPUT |
|---|---|---|
| **Server library** | uWS: single-threaded per loop (scale by thread); `ws.send` returns `BACKPRESSURE / SUCCESS / DROPPED`; "maxBackpressure is an essential setting when using pub/sub as a slow receiver otherwise could build up a lot of backpressure". Axiom runs `uWebSockets/20` (E §1.1) (https://github.com/uNetworking/uWebSockets, `misc/READMORE.md`) | Whatever the library (axum / tokio-tungstenite is fine), copy uWS semantics: per-socket bounded queue, drop or conflate for slow consumers, never an unbounded buffer. That is exactly our st-ws-server / st-api pubsub OOM history (memory) |
| **permessage-deflate** | uWS: `SHARED_COMPRESSOR` means "every message is an isolated compression stream" at zero memory; `DEDICATED_COMPRESSOR_4KB…256KB` costs that much memory per socket; "if doing binary messaging you probably want to disable it completely"; "compression should be seen as a last resort". npm `ws`: "adds a significant overhead in terms of performance and memory consumption", off by default on servers | Compress only large snapshots. Keep tick messages small, binary and uncompressed |
| **Streaming compression and deltas** | Discord: per-message zstd was worse than zlib until streaming. With streaming, MESSAGE_CREATE went from ~250 B (zlib) to ~166 B, ratio ~6 → ~10, at 45 µs/byte vs 100. Deltas instead of snapshots cut passive-session traffic 35% → 5% of the cluster; 40% total bandwidth reduction (https://discord.com/blog/how-discord-reduced-websocket-traffic-by-40-percent) | Delta encoding beats compression tuning. Send a snapshot on subscribe, then deltas with a sequence number |
| **Cadence / conflation** | Coinbase Exchange: `level2` guarantees delivery (snapshot + updates carrying absolute size per price level); `level2_batch` batches "every 50 milliseconds"; `ticker_batch` every 5 s; `matches` "can be dropped", so use `heartbeat` (1/s with sequence and last trade id) to detect gaps (https://docs.cdp.coinbase.com/exchange/websocket-feed/channels). Binance: trades, aggTrade and bookTicker "Real-time"; depth `@100ms` or `@1000ms`; kline 1 s for `1s` and 2 s otherwise; ticker 1 s; diff depth with `U`/`u` ids for local book continuity (https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams) | **Two-lane model**: trades for the focused token and your own orders in real time, unconflated; boards, lists and aggregates conflated at 100–250 ms, latest value wins. Heartbeat carries the sequence so clients detect gaps and refetch |
| **Cloudflare in the WS path** | "When Cloudflare releases new code … we may restart servers, which terminates WebSockets connections"; idle close; only the upgrade counts as a request (https://developers.cloudflare.com/network/websockets/). No primary ms-overhead figure found. Our memory `cloudflare-pro-architecture-audit` records 1.45 M 504s/day invisible to origin | Cloudflare adds a PoP hop, since TLS terminates at the local PoP and traffic is then carried to the origin. It also forces reconnect-and-resume design: sequence replay on reconnect. Measure CF vs direct-origin RTT ourselves; do not assume zero |
| **Anycast vs regional hostnames** | bloXroute: GeoDNS with EDNS-Client-Subnet caveats, and send to regional + global in parallel. Nozomi: direct hosts beat CF-fronted ones (summary). 0slot: anycast hides server location. Axiom: CF anycast front + explicit regional hostnames chosen by client-measured RTT [obs-prior] | Use explicit regional WS hostnames with client RTT probing, as Axiom does, rather than trusting DNS geo |
| **TCP_NODELAY** | No primary source fetched this session | INFERENCE: set `TCP_NODELAY` on all WS/HTTP sockets. Nagle combined with delayed ACK can add tens of ms to small writes. Verify it in the st-ws-server socket options |

---

## 6. EVM L2 fast signals

- **Arbitrum One.**
  - FACT: blocks 250 ms. Timeboost delays non-express transactions by "a default 200-millisecond artificial delay". Express-lane control is auctioned per 1-minute round. Live on Arbitrum One and Nova; optional for Orbit chains (https://docs.arbitrum.io/how-arbitrum-works/timeboost/gentle-introduction).
  - The feed's `BroadcastMessage` carries `sequenceNumber` (E §2.12).
- **Robinhood Chain.**
  - FACT: FCFS sequencing (E §2.13).
  - FACT (Chainstack repo): "blockMetadata … really is empty — 0 for 550" messages, so "no Timeboost: no express lane". Decode cost is ~4 µs for cheap fields and ~70 µs with sender recovery, about 14 K tx/s per core. On connect the feed replays a backlog of up to 1,278 messages or 131 s old (https://github.com/chainstacklabs/robinhood-chain-sequencer-feed).
  - Our measurement: feed p50 gap 98 ms (E §2.13).
  - The claim that the sequencer runs in AWS us-east-2 appeared only in a search summary: **unverified**.
  - INFERENCE: with FCFS and no Timeboost, submission latency *to the sequencer* is queue position. A submission relay near the sequencer (verify its region by traceroute first) is the EVM analogue of Frankfurt-for-Solana.
- **Base Flashblocks.**
  - FACT: ~200 ms Flashblocks, "<0.001%" reorg probability (E §2.12).
  - The `pending` block tag returns the current Flashblock. Public Base RPC is HTTP-only, so WebSocket subscriptions need a provider (https://docs.base.org/base-chain/flashblocks/app-integration).
  - Provider subscriptions: `eth_subscribe` `newFlashblocks` (one Flashblock per message, ~200 ms), `pendingLogs`, and pending transactions (FACT (secondary): QuickNode/Alchemy/Chainstack docs, e.g. https://docs.chainstack.com/docs/flashblocks-on-base).
  - Base runs a dedicated WebSocket proxy so many consumers can read the stream (E §2.12).
  - REC-INPUT: ingest Base at Flashblock granularity (`processed` = Flashblock, as Codex does) and mark L2-block inclusion as confirmed.
- **Glassnode** monitors transaction-submission timing to the Arbitrum One, Base, OP, X Layer, Ink, ZKsync and Mantle sequencers (https://latency.glassnode.com/solana/about). It is a ready external yardstick for picking EVM submission regions.

---

## 7. Latency floor table (Solana, end-user view)

| Stage | Best achievable | How | Source |
|---|---|---|---|
| Leader executes tx → shred on wire | ~0–5 ms | Continuous entry broadcast; 64 ticks/slot (~4.7 ms/tick at 300 ms) | ruggero.io (secondary); solana.com/upgrades/reduced-slot-times |
| Shred → ingest (same metro as leader, ~60% of slots near FRA/AMS) | ~1–5 ms | Colocated shred feed (DoubleZero Edge / Shreder / bloXroute OFR) in Frankfurt | docs.malbeclabs.com; shreder.xyz (vendor); Glassnode |
| Shred → ingest (leader in NY / Tokyo) | +41 ms / +109 ms one-way | Physics. The only fix is a second shred source in that metro | `[measured]` WonderNetwork |
| Deshred → pre-execution tx | p50 ~6 ms, p90 ~20 ms | Triton Deshred / Helius preprocessed | blog.triton.one; helius.dev |
| Pre-execution → processed | ~8 ms average | Geyser after replay | helius.dev |
| Processed → confirmed | today ~0.5 s to "a few s"; **Alpenglow: rest of slot + ~100–150 ms** | Votor certificates (from 2026-09-28) | helius.dev/blog/alpenglow; solana.com/upgrades/alpenglow |
| Server decode → aggregate → publish | ~1–5 ms (INFERENCE target) | In-memory, no DB on hot path; Axiom's public bar is "10 ms is a product difference" | E §1.1 |
| Server → user WS (from Frankfurt) | AMS 5, LON 7, NY 41, Mumbai 59–66, SGP 79, TYO 109 ms one-way | Regional WS edge cuts US/APAC by 40–100 ms; India is already best served from EU | `[measured]` WonderNetwork |
| Browser → render | ≤1 frame (~16.7 ms at 60 Hz) | Batch DOM updates per animation frame; binary decode off the main thread | INFERENCE |
| **Own trade: click → visible "filled" (predicted)** | **~16 ms (one frame)** | Local bonding-curve prediction from the last processed reserves | pump.fun docs; INFERENCE |
| Own trade: click → signed | 5–20 ms on-device / 50–150 ms remote TEE | Local or embedded signing, multi-region TEE | privy-io/slate README; Turnkey (vendor) |
| Own trade: signed → sender → leader | ~1–5 ms if the sender is in FRA; + user→sender RTT if sent from the browser | Frankfurt submission box, or browser → nearest sender PoPs in parallel; warm connections, skipPreflight, prefetched blockhash | helius.dev/docs/sending-transactions/sender; helius.dev/blog/zero-slot |
| Own trade: at leader → included | 0–1 slot (~0–300 ms); best neutral measurement p50 135 ms, slot offset 0 | SWQoS-carrying senders (Nozomi, Helius Sender), not Jito-only | leaderboard.netticode.com; chorus.one |
| Own trade: included → "seen" on our feed | ~10–25 ms | Match own signature on the preprocessed stream | helius.dev; blog.triton.one |

---

## 8. Techniques that most reduce *perceived* latency (ranked)

1. **Predict your own trade locally.**
   - Render the fill, balance, PnL and price tick at click time from the last processed curve reserves.
   - Show states: `predicted → sent → seen (preprocessed) → landed (processed) → confirmed`.
   - Reconcile on the processed event, keyed by signature.
   - This takes user-visible latency from hundreds of ms to one frame, and nothing else comes close.
2. **Remove pipeline lag before buying faster feeds.**
   - Our block→applied p50 is 1.57 s against a ~20 ms floor.
   - Keep hot-path decode, aggregate and publish in memory, single-digit ms, per-hop instrumented. Axiom's "10 ms" bar applies here.
3. **Stream processed (and preprocessed) directly to clients; never wait for confirmed.** After 2026-09-28, confirmed follows within ~150–450 ms, so upgrade badges in place rather than delaying display.
4. **Keep ingest and submission in Frankfurt next to leaders; move only the *read* edge toward users.**
   - A stateless regional WS edge fed by a 37 KB/s processed tee (memory) cuts 40–110 ms for US and APAC.
   - India is already best served from the EU.
5. **Fast submission hygiene.**
   - Prefetch and rotate the blockhash (`confirmed`); skip preflight; warm keep-alive connections to senders.
   - Fan out in parallel to ≥2 SWQoS-carrying senders (Helius Sender + Nozomi direct) plus Jito only when MEV protection is on.
   - Sign on-device or in a region-local TEE.
6. **Two-lane WebSocket protocol.**
   - Real-time, unconflated lane for the focused token and own orders.
   - Conflated lane (latest value wins, 100–250 ms) for boards and lists.
   - Snapshot + sequenced binary deltas; no permessage-deflate on ticks; bounded per-socket queues with drop or conflate for slow clients (uWS `maxBackpressure`).
   - Heartbeat carries the sequence so clients detect gaps.
7. **Client-chosen regional WS host by measured RTT** (Axiom pattern), plus resume-from-sequence on reconnect, which Cloudflare restarts make mandatory.
8. **Render discipline.** Coalesce updates per `requestAnimationFrame`, decode off the main thread, and virtualize lists. Otherwise a 5 ms feed shows up as 50+ ms jank (INFERENCE).
9. **EVM.**
   - Base: consume Flashblocks (`pending` / `newFlashblocks`) as processed.
   - Robinhood (FCFS, no Timeboost): feed plus a submission relay near the sequencer, after verifying its region.
   - Arbitrum One: non-express transactions eat a 200 ms Timeboost delay, so a UI cannot beat that.
10. **Raw shreds (DoubleZero Edge, $1.5 K/mo Frankfurt) last.** They are worth ~2–25 ms only after items 1–6 are done, and require GRE + multicast + our own deshredder.

---

## 9. Unsubstantiated or not found

- **Photon, Trojan, Maestro, Nova, Bloom speed figures:** only review sites ("<0.3 s", "0.15 s"); no primary docs.
- **Helius Sender "≤1.5 slots typical":** from a search summary of the docs; the fetched docs page did not show the number.
- **No primary ms figure for Cloudflare WS proxy overhead.**
- **Robinhood sequencer in AWS us-east-2:** search summary only.
- **Leader-slot share for NY, Tokyo and Singapore individually:** not found in primary form; only Europe, Germany, Frankfurt and Amsterdam, plus TeraSwitch ~59%.
- **Privy SLATE per-provider numbers** are published only as images; the README shows a sample output, not results.
- **Own-validator cost and latency gain:** no primary number. The Chainstack "30–50 ms vs local Geyser" figure is a vendor blog.
- **Triton Geyser Frankfurt p50 160 ms behind Shreder** looks anomalous (plan or endpoint mismatch); do not cite as Triton's latency.
- **The Netticode sample sizes are small** for some rows (Nozomi n=31). The data runs 2026-05-29 → 2026-07-13, before the 300 ms slot activation.

## 10. Bibliography (fetched 2026-09-15)

**Solana protocol and timing**
- https://solana.com/upgrades/alpenglow
- https://www.helius.dev/blog/alpenglow
- https://solana.com/upgrades/reduced-slot-times
- https://www.ruggero.io/blog/how_solana_builds_blocks/
- https://www.helius.dev/blog/turbine-block-propagation-on-solana
- https://blog.triton.one/how-to-benchmark-solana-rpc-endpoints/
- https://solana.com/developers/guides/advanced/stake-weighted-qos
- https://solana.com/developers/guides/advanced/confirmation
- https://docs.anza.xyz/operations/requirements

**Geography**
- https://cryptobriefing.com/europe-solana-leader-slots-germany-dominance/
- https://coinfomania.com/frankfurt-and-amsterdam-drive-53-of-solanas-block-production/
- https://latency.glassnode.com/solana/about
- https://wondernetwork.com/pings/ (`[measured]`)

**Feeds**
- https://github.com/rpcpool/yellowstone-grpc
- https://blog.triton.one/deshred-transactions-the-fastest-path-to-solana-data/
- https://blog.triton.one/rethinking-the-network-beneath-the-blockchain/
- https://www.helius.dev/docs/preprocessed-transactions/overview
- https://solanacompass.com/news/helius-launches-preprocessedsubscribe-stream-pre-execution-solana-transactions
- https://www.helius.dev/laserstream
- https://www.helius.dev/blog/laserstream-websockets
- https://www.helius.dev/blog/solana-shreds
- https://shreder.xyz/benchmarks/
- https://shreder.xyz/benchmarks/shreder-fastlane-vs-helius-laserstream/
- https://docs.malbeclabs.com/Edge%20Subscriber%20Connection/
- https://solanacompass.com/news/doublezero-removes-unauthorized-shred-retransmitters-claims-70-plus-lead-over-all-competitors
- https://docs.bloxroute.com/solana/optimized-feed-relay/shred-stream
- https://chainstack.com/how-to-improve-solana-rpc-latency-with-shredstream/

**Submission and signing**
- https://www.helius.dev/docs/sending-transactions/sender
- https://www.helius.dev/blog/zero-slot
- https://docs.jito.wtf/lowlatencytxnsend/
- https://leaderboard.netticode.com/ (+ `/v1/api/leaderboard` JSON, `[measured]`)
- https://orbitservers.io/blog/solana-transaction-senders-latency-guide
- https://bloxroute.com/pulse/benchmarking-solana-transaction-speeds-and-landing-rates/
- https://docs.bloxroute.com/solana/trader-api/introduction/regions
- https://chorus.one/reports-research/transaction-latency-on-solana-do-swqos-priority-fees-and-jito-tips-make-your-transactions-land-faster
- https://marketplace.quicknode.com/add-on/iris-transaction-sender
- https://developers.jup.ag/docs/ultra
- https://github.com/privy-io/slate
- https://privy.io/blog/introducing-slate-open-benchmark-for-wallet-signing-latency
- https://privy.io/blog/lowering-latency-with-multi-region-wallet-infrastructure
- https://x.com/turnkeyhq/status/1947385692470055347
- https://blog.quicknode.com/feature-friday-turnkey/

**Competitors**
- https://docs.axiom.trade/getting-started/fees/solana-fees
- https://docs.axiom.trade/faqs.md
- https://docs.axiom.trade/llms.txt
- https://bullx.gitbook.io/bullx-neo-docs/fees-and-gas
- https://bloxroute.com/pulse/gmgn-case-study/
- https://github.com/GMGNAI/gmgn-skills
- https://x.com/PadreApp/status/1892612445589668280
- https://pump.fun/docs/bonding-curve
- https://github.com/nirholas/pump-fun-sdk/blob/main/docs/bonding-curve-math.md
- DNS `[measured]`: tx.axiomext.net, socket8/cluster-gcp-mec1/tx-custom.axiom.trade, neo.bullx.io
- crt.sh `%.axiomext.net`

**WebSockets**
- https://github.com/uNetworking/uWebSockets (`misc/READMORE.md`)
- https://github.com/websockets/ws (README)
- https://discord.com/blog/how-discord-reduced-websocket-traffic-by-40-percent
- https://docs.cdp.coinbase.com/exchange/websocket-feed/channels
- https://developers.binance.com/docs/binance-spot-api-docs/web-socket-streams
- https://developers.cloudflare.com/network/websockets/

**EVM**
- https://docs.arbitrum.io/how-arbitrum-works/timeboost/gentle-introduction
- https://github.com/chainstacklabs/robinhood-chain-sequencer-feed
- https://docs.base.org/base-chain/flashblocks/app-integration
- https://docs.chainstack.com/docs/flashblocks-on-base
