# 10 — ADR map for multi-chain

Two ADR series apply. Rev 2 (`../data-platform/adr/ADR-001..017`, **Accepted** 2026-09-14) set the
direction; the audit (`../platform-audit-2026-10/adr/ADR-018..036`, **Proposed** 2026-10-30, accepted when the
owner signs) confirms, sequences, defers or supersedes each. Read the audit ADR first; it states its rev-2
position in its header.

## 1. Audit ADRs that define the multi-chain design

| ADR | Decision (one line) | Rev-2 relation |
|---|---|---|
| **ADR-020** chain seam | process per chain, **I1** default, family database on CH B, chain-first keys in new tables, `{chain}:` prefix, `chain` column in Postgres, **deferral rule** for the Solana relayout (trigger: second EVM chain), I2 on T-chain, registry entry verified at boot and fail-closed | confirms ADR-006 and ADR-015; adds the isolation dial and the deferral rule |
| **ADR-026** EVM finality | T0/T1/T2 views per consumer; ClickHouse confirmed-only on every chain; `HeightMarker`; `removed:true` honoured; N from X2 not 8; sequencer-down is a stall; Solana processed-phantom gate tracked with it | confirms and details ADR-009 for Robinhood; pending Q7/Q8 |
| **ADR-029** EVM execution seam | execution is a separate adapter family; tri-state `status` (never `NotLanded` on a transport error); I1–I12 restated per chain; `chain` on bot tables; `UserWallet=(user_id, vm_family, address)`; ETH gas floor; paper first; built only on Q2 = trade | extends ADR-006 to execution, which rev 2 treated as an ingestion mirror |
| **ADR-030** observability contract | doc 13 Part 7 verbatim; `chain` first label on every series and alert; conservation rule per (chain, plane, stage); adapter metrics; hash-sampled traces | new; relates rev-2 `observability.md` |
| **ADR-032** WS envelope | `(chain, stream, epoch, seq)` on every frame class; coalescing rules; per-bucket interest routing hashed on `(chain, mint)`; per-chain room budgets | new; retires rev-2 ADR-017 hot lane for display |
| **ADR-036** provider budget | per-lane credit budgets; reserved status-oracle budget; **per-chain provider budget and breaker**; second endpoint before exposure | new; amends ADR-012's Helius assumptions |
| **ADR-027** ClickHouse placement | backup first; **second server for `wallet_tracker` and the EVM family**; replica on trigger; chain-first keys for new tables only | confirms ADR-005 order (backups first, DB per VM family, no per-chain clusters by default); defers its replica topology |
| **ADR-024** multi-mint ordering | route by `(chain, primary mint)`; EVM key `(chain, asset)` / `(chain, account)` | new; refutes rev-2 ingestion Q3 (lane 0 for multi-token) |

## 2. Audit ADRs that are prerequisites for any chain

| ADR | Decision | Why multi-chain needs it |
|---|---|---|
| ADR-018 processing model | Option D now, B destination, C on triggers; seams S1 (`ChainEvent`/`event_id`) and S5 (`DecodeContext`) unconditional | S1 and S5 are the EVM identity and the adapter boundary |
| ADR-019 no broker | none until T-det/T-chain/T-pub; shadow-first if ever | Robinhood's provider is already a block-addressed replay source; a log buys the EVM lane less |
| ADR-021 authority in Postgres | `swap:idem`, `auth:revoked`, `botcmd`, bot lease, cursors → Postgres; fail closed; after pool budgets | guards get a `chain` namespace when they move; a second chain cannot share a bare `swap:idem` |
| ADR-022 Redis split | bus vs `redis-mirror`; epoch arbiter in Postgres | a Robinhood mirror (0.35 GB) cannot fit the bus instance; one lease/epoch row per chain |
| ADR-023 overload policy | ring + spill; written shed order; never shed the money path | the same policy per chain process |
| ADR-025 card tiering | parking only after E5/E6/E7; 24 GiB bridge | memory decides how many chains a process holds |
| ADR-028 read plane | terminal HTTP out of the ingest process | the same read process serves `/{chain}/…` |
| ADR-031 spool/log gated | none before E9 + a replay requirement; tap never blocks | less valuable on EVM; the Solana lane decides |
| ADR-033 ClickHouse budget | lane users and CPU budget before indexer fixes | ClickHouse is the first limit in every multi-chain scenario |
| ADR-034 Postgres budgets | per-service pool budgets; single writer per table | EVM bots would multiply pool load |
| ADR-035 security isolation | Redis ACL per service; NetworkPolicies; Secret split; **EVM keys in their own Secret** | FM-SO-03 widens with EVM signing keys |

## 3. Rev-2 ADRs and their status after the audit

| Rev-2 ADR | Decision | Status |
|---|---|---|
| ADR-001 source of truth | ordering of authorities | kept, with a shorter chain |
| ADR-002 Redis role | disposable tier; money guards to Postgres | confirmed and sequenced by ADR-021/022; Kubernetes Lease move dropped from near term |
| ADR-003 durable ingestion boundary | raw spool + canonical log at the adapter | **deferred** (ADR-031); trigger-gated by T-det |
| ADR-004 streaming architecture | Kafka-protocol broker by bake-off | **deferred** (ADR-019); kept as the design if ever built |
| ADR-005 ClickHouse topology | backups first; DB per VM family; chain first in keys; replicas | confirmed order; replica/Keeper deferred to trigger (ADR-027) |
| **ADR-006 multi-chain isolation** | registry; one binary per VM family, one process per chain; `VenueDecoder` plugins; Solana adapter bespoke; identity `(chain, address)`; per-chain budgets/breakers | **confirmed** (ADR-020); isolation dial added |
| ADR-007 multi-region | home region + edge kit | not re-examined |
| ADR-008 query routing | `st-market` read models, chain in path | used as the path by ADR-028; not required in full |
| **ADR-009 reorg handling** | adapter emits `HeightMarker`; `FinalityGate` views; CH confirmed-only; range-rewrite runbook; depth measured | **confirmed** (ADR-026); EVM tiers and Q7/Q8 added |
| ADR-010 retention | tiering and retention classes | applied by ADR-027 |
| ADR-011 state-builder persistence | checkpoint + cursor + standby; explicit eviction | direction confirmed, `st-state` out of process deferred (ADR-018); eviction → parking (ADR-025) |
| ADR-012 scaling triggers | trigger form | kept; Helius assumptions amended (ADR-036); T1 no longer fires |
| ADR-013 raw spool | spool design | deferred (ADR-031) |
| **ADR-014 event identity** | `event_id` height-independent; `ChainCursor`; completeness markers; pending/committed checkpoints; fencing | **confirmed and adopted early as S1** (ADR-018/020); byte layout in 03 |
| **ADR-015 single trunk** | no long-lived chain branches; Robinhood reconciliation is Stage 0; migration-collision CI | **confirmed**; becomes R-32 |
| ADR-016 control-plane distribution | registry bundle to regions | not re-examined |
| ADR-017 hot lane | in-cluster sequenced stream for display and bots | **retired for display** (ADR-032: hops are milliseconds in process) |

## 4. Rev-2 statements the audit retires or relabels

- "Canonical log required before a multi-chain UI" → **trigger-gated** (PA-15-13).
- "Nearly flat cost from 1 to 25 chains" → retired for Solana-like chains; holds for Robinhood-like (doc 16 §13).
- Event Hubs / Redpanda choice and the 25-chain cost sketch → deferred.
- Stage 0 interim "raise Redis to 5 Gi / 2.9 GB" → replaced by raise-together + mirror out (ADR-022).
- Nine baseline numbers corrected (doc 16 §13).

Kept from rev 2 and used verbatim here: the chain registry schema (`chains.toml`), the `VenueDecoder` trait
sketch and decoder rules, the shared launchpad lifecycle, the chain-#N onboarding acceptance test (minus
broker and spool steps), and the multi-chain risk list (Solana protocol changes, EVM flavour sprawl, venue
drift, provider-specific APIs, cross-chain product features, identity migration aliases, branch divergence).
