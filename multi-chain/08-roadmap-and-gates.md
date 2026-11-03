# 08 — Roadmap, gates, triggers and the chain-#N acceptance test

Source: audit doc 17 §10–§11 and §13; rev-2 `multi-chain-architecture.md` §10. Phases are **gated, not
dated**; the Gantt in doc 17 is a planning aid. Sizes S/M/L/XL are [Judgement]. Nothing below is started.

## 1. Where multi-chain sits in the four phases

| Phase | Entry | Multi-chain content | Exit |
|---|---|---|---|
| **0 Correctness** (~30 d) | now | the shared-plane fixes that every chain inherits: R-01 CH disk, R-02 backup, R-03 Redis headroom + mirror out, R-04 Redis auth + NetworkPolicy, R-05 pool budgets, R-06 money/security authority → Postgres, R-07 buy double-exec + durable intent, R-08 Helius budget + reserved status oracle, R-11 number unsequenced frame classes, R-12 secrets split, R-13 edge policy | disk, Redis, authority, pool, status-read exits met; E3/E6/X5 run |
| **1 Bottlenecks** (8–10 w) | Phase 0 exits | **R-15 second ClickHouse server** (the EVM database's home), **R-16 observability contract with `chain` label**, R-14 CH CPU headroom (CH is the first limit in every multi-chain scenario), R-22 S2 writer decoupled from DDL, R-17..21 fixes 2d/2e/2a/2b/2c, R-23 WS per-bucket routing + per-chain room budgets, R-24 | CH p99 ≤ 2.4 of 4 cores and no 5-min max > 3.0 for 7 d; freeze < 10 s; conservation alert silent 14 d; E1/E4/E10 run |
| **2 Seams** (~8 w, then continuous) | Phase 1 exits | **R-25 `ChainEvent` + `event_id` dual-computed (S1)**, **R-26 `DecodeContext` (S5)**, R-27 parked cards (T-mem), R-28 read plane out of the ingest process (serves `/{chain}/…`), R-29 triggered steps | S1 1:1 over 7 d; read plane parity |
| **3 Multi-chain** (~90 d, branches on Part C) | **R-15 exists; R-12/R-04 done; Q1 and Q2 answered; X1–X4 run; provider decided (Q14)** | R-32..R-38 below | Robinhood read-only live to the agreed audience with SLOs from Q6; freshness and conservation alerts per chain; no cross-chain incident in 30 d; cost per chain within $135–149 ± 25 % |

## 2. Phase 3 items (ten-field form, condensed)

### R-32 Reconcile `origin/robinhood` onto main (ADR-015; PA-11-08) — XL
- **Problem:** 317 ahead / 11,004 behind, merge base 2026-09-09; migration 0051 differs between trees; no chain type in main. A long-lived chain branch is the failure ADR-015 named.
- **Depends:** R-25. **Risk:** migration collisions (CI check from ADR-015), D7.
- **Do:** rebase/merge; renumber `pulse_evm` migrations into a separate directory with a chain-family prefix; keep prod pins; CI fails when the same migration version exists with different content.
- **Rollback:** the lane stays `enabled=false`. **Accept:** EVM crates build on main with the registry disabled by default; collision CI green. **Validate:** dark run into a scratch database.

### R-33 Robinhood dark read-only lane (ADR-020, ADR-026) — XL
- **Problem:** the lane is a stale sibling stack; no reorg handling; Pons is the only decoded venue; October venue mix Unknown (PA-11-05/-06/-09/-10..13, FM-IN-13).
- **Why better:** a process per chain contains heap, receive path, DDL writer and standby (FM-IX-01/-06/-08/-12/-13).
- **Depends:** R-15, R-25, R-26, R-34, R-35, X1–X4. **Risk:** D1, W1, D7 for `pulse_evm`.
- **Rollback:** disable the registry entry. **Accept:** 7-day parity with ft-1 on trades per venue; reorg injection from recorded heights leaves no orphan rows; chain-head-relative freshness alert; **no user exposure**. **Validate:** dark into scratch tables (P6), then `pulse_evm` on CH B.

### R-34 EVM finality and reorg (ADR-026; FM-IN-13) — L
- **Problem:** none exists in main for either chain; depth 8 has no measured basis; `removed:true` ignored by ft-1.
- **Depends:** X2 (7-day parent-hash histogram), Q7/Q8. **Risk:** D1, D2.
- **Accept:** parent-hash break and `removed` logs handled in replay from recorded heights; `Undo` reverses an additive counter exactly. **Validate:** recorded-height replay on ft-1 / lab.

### R-35 Per-chain budgets, alerts and runbooks (FM-SO-09, FM-IN-10) — M
- **Problem:** alerts carry no chain label; a runaway EVM `getLogs` walk burns its own CUs; single provider, no failover.
- **Depends:** R-16. **Accept:** every alert has `chain`; breaker trips per chain; second endpoint configured; exhausting one chain's budget does not touch the other's healers. **Validate:** fault proxy on the lab cluster.

### R-36 Exposure ramp
- Gates before any user sees EVM data: R-34 done; parity numbers; WS room budgets per chain; frame envelope live for EVM classes; the freshness alert in the pager path and **tested with a synthetic page**.
- Ramp: internal flag → whitelist (`platform_whitelist`) → all, one tier per week. Rollback is the flag.

### R-37 EVM execution adapter (ADR-029) — **not started without Q2 = trade**
- Needs: nonce manager, gas/replacement semantics, Permit2/approvals, Privy (or other) EVM signing (unverified, PA-11-07), tri-state `status`, I1–I12 restated per chain, FM-BX-20, an EVM funding gate (gas in ETH), paper mode first (14 d parity), per-user flag.
- All of R-06/R-07 must already hold; the unique index `(bot_id, mint, side, slot)` gains `chain` (nullable backfill `solana`, concurrent build, violations counted before enforcing).
- Fault injection: provider 429/500/timeout on `status` never yields a second submit; nonce gap and replacement scenarios replayed on testnet 46630.

### R-38 Solana relayout and a second EVM chain — deferred; **trigger: a second EVM chain is planned**
- Relayout `candles_1m`, `mint_daily`, `holder_state`, `trades_*` to `(chain, …)` via P5 (previous table + refill). The `*_relayout_next` precedent wrote 102.5 M + 35.9 M + 10.2 M + 3.9 M rows in 72 h and its disk effect was not separable (PA-05-10). Not before. Every key then needs the `{chain}:` prefix first (02 §2).

Reversible: everything up to R-36 (disable the chain). Not trivially reversible: R-37, R-38 — gated on explicit answers.

## 3. Experiments that must run before exposure (none has run; prod is never the test bed)

| ID | Question | Where / how | Before |
|---|---|---|---|
| **X1** | October Robinhood rate, venue mix, per-event CPU | public RPC read-only sampling of 200 blocks (as the 09-14 `chainprobe2.py`); Blockscout top contracts 7 d; DefiLlama; ft-1 per-lane CPU | R-33 sizing; cost per chain |
| **X2** | reorg / parent-hash break histogram | 7 d `newHeads` subscription logging breaks and `removed:true`, read-only | R-34 depth N |
| **X3** | provider limits: `getLogs` range/result caps, CU cost per method, WSS limits, `safe`/`finalized` tag correctness | provider dashboard/docs by the account owner | R-33; Q14 |
| **X4** | venue-filtered log volume per day | one day of `eth_getLogs` with topic0 filter on a test key | R-33 backfill cost; Q9 |
| X5 | ClickHouse CPU by lane and background job | in-pod `system.query_log` ProfileEvents, SELECT only | R-14 ordering — run first |
| E9 | fold replay determinism | same recording twice from one checkpoint; card digests ≥ 99.99 % | only if T-det (spool/log) |
| Also | sequencer feed content and rate (can it replace `newHeads`?) | connect read-only for 10 min, record fields | Q6 |
| Also | Privy EVM wallet support and signing latency | Privy docs / sandbox call by owner | R-37 |

## 4. Triggers that move multi-chain decisions (doc 17 §11.2; thresholds are initial proposals)

| Trigger | Threshold | Moves to |
|---|---|---|
| **T-chain** | ≥ 4 chains, or any chain > 50 % of Solana's rate, or a cross-chain incident | I2 for that chain; re-run the broker bake-off only if T-det also holds |
| **T-product** | Part C answers: EVM trading day one, same-latency promise, soft-finality display | EVM execution seam (R-37) and ADR-026 finality earlier |
| T-redis | used/maxmemory > 75 % or projected full < 14 d | R-03 mirror out — a Robinhood mirror (0.35 GB) cannot be added before this |
| T-chcpu | CH p99 > 3.2 of 4 for 3 d or any 5-min max > 3.7 | R-14 first, then second node/replica; effectively fired at the 72 h window |
| T-det | E9 ≥ 99.99 % **and** a product requirement for replay | C1–C4 spool + log + sink in shadow (less valuable on EVM: the provider is already block-addressed) |
| T-quota | Event Hubs hub quota at chain #3 (only if a broker is ever built) | second namespace vs Premium |
| Second EVM chain planned | – | R-38 Solana relayout + collision review (02 §2) |
| Q12 = non-EVM, non-SVM family | – | re-run the adapter boundary test (04 §1); third trait family; I2 sooner |

## 5. Gates between phases

| Gate | Needs |
|---|---|
| 0 → 1 | Phase 0 exits 1–5 (disk, Redis, authority, pool, status-read); E3/E6/X5 run |
| 1 → 2 | CH p99 ≤ 2.4, freeze < 10 s, conservation silent 14 d; E1/E4/E10 run |
| **2 → 3** | **R-15 exists; S1 1:1; Q1 and Q2 answered; X1–X4 run; provider contract decided (Q14)** |
| **3 exposure** | **R-34 done; parity numbers; per-chain alerts proven by a synthetic page** |

## 6. Onboarding chain #N: the acceptance test (rev-2 §10, adjusted to the audit's target)

A chain is onboarded when **every** item is done and the resulting diff touches only `chains.toml` (plus
`quotes/{chain}.toml`), decoder plugin crates and golden vectors, and generated manifests and dashboards. Any
other diff is a platform defect filed before the chain is enabled.

| # | Step | Done when |
|---|---|---|
| 1 | Registry entry `enabled=false`: id, VM family and flavour, timing, finality model and proposed depth, ≥ 2 providers, quote assets, classes, placement (CH B family DB) | CI validates; bundle published |
| 2 | Provider contracts and credentials in a per-service Secret; per-chain budgets and breaker set | boot check passes `eth_chainId` / genesis verification on both providers |
| 3 | Venue decoders: plugin reused or new, with **golden per-venue fixtures in CI** from ≥ 1 h of live frames | golden vectors green; `Malformed = 0`, drift markers = 0 on a 24 h shadow |
| 3a | Decoder schema evolution check (additive within `v1`; `decoder_version` set) | CI green |
| 3b | Balance semantics declared (unsupported ERC-20 behaviours; `balanceOf` reconciliation budget) | registry `chain.balances` present |
| 4 | Generated manifests (own `st-indexerd` process + warm standby) deployed dark to the lab cluster, then prod | process healthy; lease held; `config_version` metric matches bundle |
| 5 | Channels `{chain}:…` and per-bucket room channels created; Redis ACL user for the service | publish/consume counters conserve |
| 6 | **Reorg-depth histogram ≥ 72 h** (X2); depth N fixed in the registry | p99.99 observed depth < configured N |
| 6a | History depth and backfill cost stated per venue (X4); any archive backfill estimate approved | registry entry + approved estimate |
| 7 | Parity: canonical events vs an independent source (explorer / RPC walk) per 1,000-height range | 100 % match on confirmed ranges |
| 8 | Board, room and holder parity against a reference recompute | parity SLO met 7 d |
| 9 | ClickHouse rows land in the family database with `chain = {id}` and `event_id`; rollups populate; **backup includes it** | per-chain row-count reconciliation green |
| 10 | Read plane serves `/{chain}/…`; FE registry row behind a flag; no FE code change beyond registry-driven UI | synthetic checks green |
| 11 | Dashboards and alerts rendered from template with `chain`; **synthetic page fired and received** | alerts inert for 7 d |
| 12 | Lab-cluster fault drill (OOM, provider stall, reorg) with Solana lag as the control | Solana unchanged; no Solana alert |
| 13 | `enabled=true`; flag opened to users one tier per week | – |

Items dropped from the rev-2 list because the audit defers them: broker topics `evt/ctl/rt/dlq.{chain}.v1`
(ADR-019), raw spool writing and spool parity (ADR-031), `st-market` read-model budget (ADR-028 takes only the
process split).
