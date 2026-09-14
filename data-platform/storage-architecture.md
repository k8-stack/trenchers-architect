# Storage architecture (rev 2)

*Rev 2, 2026-09-14. This document lists every store that holds data we would miss today, gives each an owner and a target home, defines the data lifecycle from ADR-010, and states how every store is recovered. Evidence: A = `research/code-trace-evm-lane.md`, B = `research/code-trace-solana-platform-redis-clickhouse.md`, C = `research/code-trace-serving-path.md`, D = `research/live-measurements-2026-09-14.md`, E = `research/competitors-and-indexers.md`, F = `research/infra-building-blocks.md`. Labels: **FACT**, **INFERENCE**, **DERIVED** (arithmetic shown), **ASSUMPTION**, **RECOMMENDATION**. ClickHouse schema and topology detail is in `clickhouse-architecture.md`. Redis key-by-key migration is in `redis-role-and-migration.md`.*

---

## 1. Summary

FACT: today the durable state of the data platform is:
- **ClickHouse** in prod: one node, **no replica, no Keeper, no backup of any kind**. `system.backups` is empty, the running pod has no backup sidecar, and there are no volume snapshots (D §6.1, §6.3). It holds 231 GiB of trades.
- **Redis:** a single instance with AOF off and RDB every 15 min. It holds the *only* copy of the Solana fold, several checkpoints and money coordination state (B §1, B §B1).
- **Postgres** (Supabase, managed) holds money and users. It is **already the measured bottleneck on the user axis**: the st-api HPA cap was cut from 6 to 3 on 2026-08-23 because Supabase Micro query throughput saturated (`k8s/frankfurt/apps/hpa.yaml:42-49`), and `require_auth` queries it on every authenticated request (C §1.1).
- **Azure Blob** holds ClickHouse cold parts in the **same storage account** that the (non-running) backup sidecar was configured to write to (B §4.1).
- Everything in ft-1 is single-replica on PVCs. ft-1's Redis has persistence switched off entirely (D §3).

RECOMMENDATION, the target:
- five durable layers, each with one owner and one tested recovery path: raw spool, canonical log, state checkpoints, ClickHouse, Postgres (ADR-001);
- Postgres treated as a capacity-managed store with a write budget for every new table (§5a), not as the free place to move things;
- backups in a separate storage account;
- no derived-state checkpoint, sole-copy fact or coordination state in Redis: Redis is `redis-rt` only (disposable, no persistence, no AOF).

---

## 2. Inventory of stores today

### 2.1 Production (`franktrench-production`, Germany West Central)

| # | Store | Contents | Size (measured) | Owner / writer | Durability today | Backup today | Target home |
|---|---|---|---|---|---|---|---|
| P1 | ClickHouse `pulse.*` (local SSD, 512 Gi managed-premium PVC, zonal) | Solana trades, transfers, creates, graduations, candles, rollups, holder tables, `token_card`, audit tables | 139.1 GiB compressed local (of which ~10 GiB system logs); `pulse.trades` 590 M rows / 92.5 GiB covering **40 d** local (D §6.3) | st-indexerd writer loop; **st-api also writes** `pulse.ingest_breaks` (B §4.5) | single PVC, single node; no replica | **none** (D §6.3). The manifest defines a `clickhouse-backup` sidecar to container `ch-backups` in account `trenchchcold` (B §4.1), but it is not on the running pod | Replicated cluster (1 shard × 2 replicas + Keeper) with native backups to a separate account (ADR-005, §6) |
| P2 | ClickHouse cold volume (`blob_cached` over account `trenchchcold`, container `ch-cold`) | trades and transfers parts after the TTL move | `pulse.trades` 870 M rows / 138.2 GiB in 1,365 parts; `pulse.transfers` 19.6 GiB (D §6.3) | ClickHouse TTL moves | LRS Blob; metadata lives on the local disk only (F §1.8: "object storage does not imply shared metadata") | none; **losing the local disk orphans the cold parts** (INFERENCE from F §1.8) | Warm volume of the replicated cluster (each replica keeps its own copy because zero-copy is off), then Parquet cold (§4) |
| P3 | ClickHouse `wt.*` | wallet-tracking ledger (`fills`, `flows`, `user_feed`, positions) | `wt.fills` 2.34 M rows / 222 MiB in **1,726 parts / 1,221 partitions** (D §6.3) | st-api (`wallet_ledger/ch.rs`) | as P1 | none | same cluster, `wt` DB, own user; partition scheme fixed (monthly, §4.3) |
| P4 | ClickHouse `pulse_evm` (prod) | only `0051` DDL exists on main; MANUAL, not applied at boot (B §4.2) | — | — | — | — | `pulse_evm` DB on the home cluster (Stage 2c) |
| P5 | Redis `registry:snapshot` + `registry:ledger` + `registry:meta` | gzip-JSON per card: the **only** persisted Solana fold | 819.6 MB + 239.1 MB (D §7) | st-indexerd snapshot task, every 1 s (B §Q2 hop 9) | AOF off, RDB `save 900 1`; `maxmemory` 1.95 GB reached (peak 1.96 GB) | RDB file on an 8 Gi PVC | **`st-state` checkpoint** (PVC + Blob mirror, ADR-011); removed from Redis |
| P6 | Redis sole-copy control state | `backfill7d:*`, `heal:*`, `backfill:trade_pending`, `registry:closed_mints`, `registry:cpmm_watch`, period leaderboards (B §B1, B risk 3) | small | indexer, st-api | as P5 | as P5 | Postgres control tables / `st-state` checkpoint / Postgres award log (ADR-002) |
| P7 | Redis money coordination | `swap:idem` (fails open), `swap:intent:*` (sole copy of a prepared swap), `botcmd:{region}` stream + PEL, leader keys (C §6, B §B2) | small | st-api, st-botd | as P5; an empty restart loses commands, an RDB restore replays ≤ 15 min (B risk 3) | as P5 | `swap:idem`, `swap:intent` → Postgres intent rows; `botcmd` → Postgres queue (`FOR UPDATE SKIP LOCKED`); leader keys → Kubernetes `Lease` with Postgres-minted fencing epochs; money rate limits → `redis-rt` with in-process fallback |
| P8 | Redis caches and pools | `pumpswap:pools` 16.6 MB, `meteora:pools` 13.7 MB, `price:SOL_USD`, `chain:blockhash`, TTL caches (D §7, C §1.1) | small | indexer, st-api | re-derivable | n/a | `redis-rt` (disposable) |
| P9 | Postgres (Supabase, transaction pooler) | users, bots, bot trades, orders, positions, notifications, `runtime_config` | not measured here | st-api, st-botd | managed | managed PITR (provider) | unchanged role; gains `order_intents`, `botcmd` queue, control cursors, award log, fencing epochs (§5a, with row-rate estimates); **Stage 0.9: compute step + st-api session/auth cache** |
| P10 | st-indexerd image cache | token images | in-container, lost on every deploy (C §1.3) | indexer | none | n/a | image CDN in Blob (already used by the EVM mirror, A §3); st-market serves redirects |
| P11 | st-indexerd RAM | 857,558 cards, ~12.4–14.1 GB (D §6.2) | RAM | indexer | lost on restart; rehydrated from P5 | n/a | `st-state` RAM + checkpoint |
| P12 | Provider replay (external) | LaserStream ~24 h replay, ~20 min fork-true (E §2.9) | — | Helius | external | n/a | used only for gap closure; raw spool is ours (ADR-013) |

### 2.2 Testing tenant `ft-1` (`trenchers-testing`)

| # | Store | Contents | Size (measured, D §1–§5) | Durability / backup | Note | Target |
|---|---|---|---|---|---|---|
| T1 | `clickhouse-0` (64 Gi PVC) | Solana `pulse.*` copy fed by the tee | **70.3 % used**; trades 125 M rows / 19.4 GiB; **system logs ~18.3 GiB** | none | a 30 d TTL needs ~73 GiB for trades alone, so the disk is **full in ~6–7 days (≈ 2026-09-20)** (D §5) | Stage 0: system-log TTLs 3–7 d and hot TTL sized to the PVC; later fed from the canonical log mirror or raw spool |
| T2 | `clickhouse-evm-0` (64 Gi PVC) | `pulse_evm.*` (12 tables) | 10.9 GiB used: **0.77 GiB data, ~9 GiB system logs**; holders rewrite writes 392 M rows / 55.4 GiB/day and merges 142 GiB/day (D §2.1, §2.3) | none; MVs not applied on the running pod (manual `EVM_MV_PASS` only; candle tables empty, A §1, D §2.2) | ClickHouse CPU 212 m → 928 m from holder amplification | test fixture; production `pulse_evm` on the home cluster; holder state in `st-state` (§4.5) |
| T3 | `redis-0` (4 Gi PVC) | shared by both lanes: `registry:snapshot` 616,719 fields / 779 MB, `registry:ledger` 128 MB, 68,603 `wallet:created:*` zsets, `robinhood:holders:wanted` (569 members), `botcmd:us-east` | 993 MB of 1.5 GB | **persistence fully off** (`save ""`, AOF off), a regression since 09-12 | a restart wipes the fold's only checkpoint | Stage 0: restore RDB `save` while the snapshot still lives there; Stage 3: `redis-rt` only (no persistence needed) |
| T4 | `postgres-0` (8 Gi PVC, timescaledb pg17) | tenant users, bots | 201 Mi RSS | none | tenant-local | unchanged |
| T5 | tee (network, not a store) | raw `SubscribeUpdate` bytes from prod via staging | — | **no replay, plaintext, no auth**; the ft-1 copy stores 4–10 % fewer trades/day than prod (D §5 vs §6.3) | — | replaced by canonical-log consumer groups and raw-spool bootstrap (ADR-013) |

### 2.3 What the inventory shows

INFERENCE:
1. **Every durable store except Postgres is a single copy on a single zonal disk**, and ClickHouse has no backup. The worst credible storage event is not a node failure. It is loss of the ClickHouse PVC, which loses 139 GiB of local data **and** makes the 158 GiB of Blob cold parts unreadable (their metadata is on the local disk).
2. **Redis is used as a database in four distinct ways** (P5, P6, P7, T3), and the one that is largest (P5) is also the one causing the memory ceiling.
3. **System logs are the cheapest capacity lever**: about 9 GiB on clickhouse-evm and about 18 GiB on ft-1 ClickHouse, which equals or exceeds the business data on both.
4. **Write amplification, not chain volume, dominates EVM storage cost** (T2).

---

## 3. Target durable layers

| Layer | Store | Owner | Written by | Read by | Durability | Recovery source |
|---|---|---|---|---|---|---|
| L0' raw spool | Blob account `stdataraw{env}` (GWC, LRS in hot/cool; ZRS optional for the elephant chain) | ingest | `st-ingest-{vm}` socket tap | re-decode jobs, backfill, testing bootstrap, reconciliation | immutable objects + manifest | provider replay / RPC backfill for gaps (`CoverageGap` markers) |
| L1 canonical log | Event Hubs namespace per environment, Kafka protocol; tier (Standard vs Premium) chosen by the Stage 2b bake-off (ADR-004) | ingest | ingest producer (with local spool) | st-state, st-sink, bots, edges, testing consumers | managed, 7 d | raw spool re-decode |
| L3 state checkpoint | PVC (embedded KV) + Blob mirror hourly, 48 h (ADR-011) | st-state | st-state | st-state standby, new regions, st-market bootstrap (via snapshot RPC) | local + Blob | checkpoint + log replay; else raw spool |
| L5 analytics | ClickHouse home cluster: local SSD hot, Blob-backed warm volume, Parquet cold (ADR-005, ADR-010) | sink / platform | st-sink only (plus backfill user) | st-market, st-api, st-ai (via chproxy) | 2 replicas + backups in a separate account | restore from backup; or re-sink from log or raw spool |
| L6 money / users / control | Postgres (Supabase) | st-api / st-botd | st-api, st-botd, ingest (control cursors), lease holders (fencing epochs) | same | managed PITR | provider PITR |
| coordination | **Kubernetes `Lease`** (etcd, linearizable within a cluster) for leadership; **Postgres sequence** for fencing epochs (monotonic across a standby-home promotion); Postgres queue for `botcmd` | owners | ingest, st-state, st-api writers, st-botd | same | etcd / Postgres | leases expire; epochs never regress |
| disposable | `redis-rt` (per region, no persistence) | st-state / st-api | st-state, st-api | ws relays, st-market | none | snapshot + resync |
| images | Blob image CDN container | ingest/state media worker | media worker | browsers via CDN | LRS | re-mirror from source URI |
| backups | Blob account `stchbackup{env}`, **separate from all data accounts**, with soft delete + versioning | platform | ClickHouse `BACKUP` | restore drills | LRS + soft delete (GRS optional) | — |

---

## 4. Data lifecycle

### 4.1 Diagram

```mermaid
flowchart LR
  subgraph PROV["provider frames"]
    F["socket frames (filtered subscription)"]
  end
  subgraph ING["st-ingest-{vm}"]
    TAP["raw tap"]
    DEC["decode + dedupe + finality"]
  end
  F --> TAP & DEC
  TAP -->|"byte-bundled .zst objects ≤64 MB<br/>tx frames + account frames + oracle frames"| RAWH[("raw spool HOT<br/>Blob Hot · 7 d")]
  TAP -->|"manifest + filter changes"| MAN[("Blob index per day")]
  RAWH -->|"lifecycle rule day 7"| RAWC[("raw spool COOL<br/>Blob Cool · to 30 d")]
  RAWC -->|"day 30"| RAWX(["delete<br/>(optional Archive for elephant chain)"])
  DEC -->|"ChainEvent + HeightMarker"| LOG[["canonical log<br/>Event Hubs · 7 d<br/>~44 d fits 1 TB at S1"]]
  LOG --> STATE["st-state (provisional)"]
  STATE -->|"every 60 s"| CKP[("checkpoint PVC")]
  CKP -->|"hourly, keep 48 h"| CKPB[("checkpoint mirror Blob")]
  LOG -->|"confirmed view"| SINK["st-sink"]
  STATE -->|"bundles · holder top-N · compact snapshots (confirmed)"| SINK
  SINK --> HOT[("ClickHouse HOT<br/>local SSD · facts 30 d · rollups forever · candles_1s 30 d")]
  HOT -->|"TTL TO VOLUME day 30"| WARM[("ClickHouse WARM<br/>Blob-backed volume · to 180 d")]
  WARM -->|"monthly export"| PQ[("Parquet COLD<br/>Blob Cool · A: indefinite · B/C: 1 y")]
  WARM -->|"after export verified: DROP PARTITION"| DROP(["removed from ClickHouse"])
  HOT -. "BACKUP daily/hourly" .-> BK[("backups<br/>separate storage account")]
  WARM -. "BACKUP weekly" .-> BK
  RAWC -. "re-decode / backfill" .-> DEC
  PQ -. "ad-hoc history via azureBlobStorage()" .-> Q["analyst queries"]
  HOT -->|"system logs"| SYS(["TTL 3–7 d"])
```

### 4.2 Retention per layer (from ADR-010)

| Data | Hot | Warm | Cold | Delete |
|---|---|---|---|---|
| Raw spool | Blob Hot 7 d | Blob Cool to 30 d | optional Archive (elephant chain, on request) | 30 d |
| Canonical log | 7 d (Event Hubs Premium could hold ~44 d per included 1 TB at the S1 rate of ~22.8 GB/day, not 90 d) | — | — | 7 d |
| State checkpoint | PVC latest | Blob hourly × 48 h | — | 48 h |
| ClickHouse facts (confirmed) | SSD 30 d | Blob-backed volume to 180 d | Parquet (A indefinite; B/C 1 y) | after export verification |
| ClickHouse rollups ≥ 1 m | SSD, indefinitely | — | — | never |
| `candles_1s` and other fine-grain | SSD 30 d | — | — | 30 d |
| ClickHouse system logs | 3–7 d on **every** cluster, including testing | — | — | 7 d |
| Backups | see §6 | | | |

### 4.3 Partitioning rules that make the lifecycle work

- FACT: partitioning is for data management; keep partition counts at roughly 100–1,000 per table (F §1.7).
- FACT: `wt.fills` has 1,221 partitions for 222 MiB (D §6.3). That is the anti-pattern (`PARTITION BY intDiv(slot, 216000)` ≈ one per day; B §4.4).
- RECOMMENDATION:
  - Monthly partitions for every table **except** the elephant chain's hot fact table, which stays daily so TTL moves and `DROP PARTITION` remain day-granular. That keeps ~210 partitions over 30 d hot + 180 d warm (DERIVED: 30 + 180 = 210 days).
  - `chain` is never in the partition key (ADR-005).
  - `wt.*` is re-partitioned monthly at the Stage 2c schema cutover.

### 4.4 Sizes per chain class

The inputs come from D and E. Every figure below is DERIVED unless marked otherwise.

**Class A (Solana, measured):**
- `pulse.trades` daily partitions 09-03 → 09-13 (D §6.3): 2.80, 2.41, 2.32, 2.27, 2.71, 2.79, 3.15, 3.13, 3.34, 3.01, 3.10 GiB. Mean = 31.03 / 11 = **2.82 GiB/day**.
- All local tables together are ~4.5 GiB/day (D implication 9).
- Rows are ~168–171 B each (D §6.3).
- Raw subscribed stream: **504 GB/day uncompressed** (D §9). ASSUMPTION: ~3.2× zstd ratio, the ratio implied by the 2026-08-31 Helius billing observation (memory `multi-region-fanout-plan`). Whether that observation reflects compression is itself open (target §10 #3 context), so treat the ratio as ±50 %.

**Class B (busy EVM: BSC, Base):**
- FACT: BSC ~1,120 logs/s, Base ~310 logs/s (E §4).
- ASSUMPTION: 10–20 % of logs are tracked-venue trades → 30–220 trades/s.

**Class C (small L2: Robinhood, measured):**
- 1.07–1.31 M trades/day at 113.5 B/row → 09-13 partition 143.5 MiB (D §2.2). Mean of 09-11..09-13 partitions (118.1 + 113.3 + 143.5) / 3 = **125 MiB/day**.
- Feed: 120 KB/s of JSON (E §2.13).

| Quantity | Class A (Solana) | Class B (ASSUMPTION band) | Class C (Robinhood) |
|---|---|---|---|
| Trades/day | 19.4–21.4 M (D §6.3) | 2.6–19 M (30–220/s × 86,400) | 1.07–1.31 M |
| ClickHouse facts/day (compressed) | 2.82 GiB trades; ~4.5 GiB all tables | 0.27–2.0 GiB (2.6–19 M × 113.5 B ÷ 1.073 × 10⁹ B/GiB) | 0.125 GiB trades; holder/transfer tables per §4.5 |
| Hot 30 d (facts) | 85 GiB trades (2.82 × 30); ~135 GiB all tables (4.5 × 30) | 8–60 GiB | 3.75 GiB (0.125 × 30) |
| Warm to 180 d (150 d on Blob, per replica) | 423 GiB trades (2.82 × 150) | 41–300 GiB | 19 GiB |
| Parquet/year (≈ ClickHouse-compressed size, INFERENCE) | ~1.0 TiB trades (2.82 × 365 = 1,029 GiB) | 0.1–0.7 TiB | 46 GiB |
| Raw spool/day (compressed) | ~157 GB (504 ÷ 3.2) | ASSUMPTION 2–10 GB (logs + headers for the filter) | ~1–2 GB (10.4 GB/day JSON = 120 KB/s × 86,400; ASSUMPTION 5–10× zstd on JSON) |
| Raw spool steady state (7 d Hot + 23 d Cool) | 1.1 TB Hot + 3.6 TB Cool | 14–70 GB Hot + 46–230 GB Cool | 7–14 GB Hot + 23–46 GB Cool |
| Canonical log (7 d) | ASSUMPTION ~300 B/event × 595 events/s (D §6.2 24 h avg) = 179 KB/s → 15.4 GB/day → **108 GB** | 5.4–40 GB (30–220/s × 300 B × 86,400 × 7) | 2.0–2.7 GB (11–15/s × 300 B × 86,400 × 7) |
| State RAM (all-in) | ~16 KB/card × 857,558 cards ≈ 13.7 GB (D §6.2) | ASSUMPTION 50–200 k cards → 0.8–3.2 GB | ~130 k tokens in dimension (D §2.2) → ~2 GB at the same ratio (INFERENCE; the EVM builder does not exist yet) |

Storage cost at list price (DERIVED; unit prices from F §1.8 and §7; Blob Cool price ≈ $0.01/GB as used in ADR-013, ASSUMPTION):
- Class A raw spool: 1.1 TB × $0.018 ≈ **$20/month** Hot + 3.6 TB × $0.01 ≈ **$36/month** Cool.
- Class A ClickHouse warm tier, two replicas (zero-copy off, F §1.8): 2 × 423 GiB × $0.018 ≈ **$15/month** in bytes. INFERENCE: **operation charges dominate** Blob-backed ClickHouse volumes (July 2026 cold-tier lesson), so the warm tier must keep `prefer_not_to_merge` and minimum moves.
- Parquet cold, 1 TiB/year: ≈ $10/month per year of history in Cool.

### 4.5 EVM holder data: from snapshot rewrite to state-owned

FACT: `holders` receives 392 M rows/day (4,542 rows/s, 55.4 GiB uncompressed) to maintain a 1.78 M-row table, driving 142 GiB/day of merges and 0.93 cores on a 0.77 GiB dataset (D §2.3).

INFERENCE: the write volume scales with holders × wanted tokens × walk frequency, not with chain activity.

RECOMMENDATION (ADR-011 §6):
- The holder ledger lives in `st-state`.
- ClickHouse receives (a) confirmed transfer facts for tracked tokens and (b) **top-N holder snapshots only for tokens whose holder set changed**, at a bounded cadence.

DERIVED bound:
- Rows/day = active tokens × N × snapshots/day.
- At 21,832 active tokens/day (D §2.6), N = 20, hourly: 21,832 × 20 × 24 = **10.5 M rows/day**, roughly 37× fewer than today (392 ÷ 10.5).
- At ~50 B/row (D §2.2 holders B/row) that is ~0.5 GB/day uncompressed.
- The actual changed-token count is lower. The cadence and N are registry values per chain.

---

## 5. Object storage layout

| Account (per environment) | Container | Prefix / object layout | Access | Lifecycle | Purpose |
|---|---|---|---|---|---|
| `stdataraw{env}` | `raw` | `raw/{chain}/{stream}/{yyyy}/{mm}/{dd}/{from_height}-{to_height}.{format}.zst` with `stream ∈ {tx, accounts, oracle, feed}`; **bundles are byte-driven** (close at ≤ 64 MB or ≤ 60 s, whichever first) — slot-count bundles already reach ~57 MB/100 slots today and would overflow at 5× peak or 200 ms slots (independent review C25) | ingest: write (managed identity); replay jobs: read; testing clusters: read via SAS scoped to the container | Hot → Cool at 7 d → delete at 30 d | L0' |
| `stdataraw{env}` | `checkpoints` | `state/{chain}/{epoch}/{cursor}.kv.zst` | st-state: write; standby, new regions: read | delete at 48 h | L3 mirror |
| `stchwarm{env}` | `ch-warm` | ClickHouse object disk, opaque layout, **one prefix per replica** (`{cluster}/{replica}/`) | ClickHouse server identity only | none (ClickHouse owns lifecycle) | L5 warm volume |
| `stchcold{env}` (existing `trenchchcold` renamed/retained) | `parquet` | `parquet/{database}/{table}/chain={chain}/month={yyyymm}/part-*.parquet` | backfill/export user: write; analyst: read | Cool; Archive after 1 y for class A if requested | L5 cold |
| `stchbackup{env}` (**new, separate account**) | `ch-backups` | `{cluster}/{yyyy-mm-dd}/{full|incr}-{id}/` | backup identity: write; restore drill: read; **no data-plane identity has access** | soft delete 14 d, blob versioning; retention per §6 | backups |
| `stmedia{env}` | `img` | `img/{chain}/{token}/{hash}.{ext}` | media worker: write; CDN: public read | none | images |

The raw-spool manifest is a **Blob index**, not a Postgres table (Postgres is the saturated store; §5a): one append-only JSONL index object per chain per day, `raw/{chain}/_index/{yyyy-mm-dd}.jsonl`, with rows `{stream, from_height, to_height, object_key, frames, bytes, sha256, written_at}`. **Subscription filter changes** (Solana's dynamic account sets: CPMM pools, tracked wallets, bot wallets, the stream-B wanted mints; B §1.1, §1.3) are recorded in the same index as `{kind: "filter_change", at_height, filter_hash, added, removed}` rows, so a re-decode knows which accounts a bundle could contain. The spool taps **stream B account frames and oracle frames** as well as transaction frames, because holder balances and SOL/USD are decode inputs (independent review C11–C12).

RECOMMENDATION: cold data and backups must be in different accounts. A single account-level deletion, key compromise or throttling event must not take out both the cold tier and its backup (B §4.1 shows the current configuration puts both in `trenchchcold`).

---

## 5a. Postgres as a capacity-managed store

FACT: Supabase Micro compute already saturated at single-digit st-api req/s (hpa.yaml 2026-08-23), every authenticated request does a Postgres session check (C §1.1), and prior audits found `FREE_BALANCE` ≈ 47 % of DB time (memory: `free-balance-cost-lamports-gap`) with a hardening plan in progress (memory: `postgres-prod-hardening-plan`).

RECOMMENDATION: every table this architecture adds to Postgres carries a write budget, and Postgres gets its own trigger (**T18** in `scaling-and-capacity-model.md`).

| New Postgres data | Introduced | Row-rate estimate (DERIVED / ASSUMPTION) | Notes |
|---|---|---|---|
| `order_intents` (+ prepared-swap intents) | Stage 0.8 | ≈ orders + prepares: ASSUMPTION ≤ 5/s peak today (money routes are 0.06 % of st-api requests at 7.4 req/s total; memory `redis-bus-and-edge-architecture`, D §8) | indexed by `(user, idempotency_key)`; retention 30 d then archive |
| `botcmd` queue (`FOR UPDATE SKIP LOCKED`) | Stage 3 | ≈ bot control commands: `botcmd:us-east` stream had 41 entries total in ft-1 (D §3); prod low single digits/min (ASSUMPTION) | replaces the Redis stream; negligible |
| control cursors (`heal`, `backfill7d`, `closed_mints`, `cpmm_watch`) | Stage 1–3 | updates every ≤ 30 s per job, ≤ 10 rows/min | upsert rows, not append |
| leaderboard award log | Stage 3 | per award event; ASSUMPTION ≤ 1/s | zsets in `redis-rt` rebuilt from it |
| fencing epochs | Stage 3 | one row per lease acquisition per component per chain; ≤ a few per day | Postgres sequence, one transaction |
| notifications row-first | existing pattern | per bot trade event (confirmed) | already present; not multiplied by this design |
| **Session/auth cache** (removes load) | **Stage 0.9** | removes one PG lookup per authenticated request (the dominant read) | in-process + `redis-rt` cache with short TTL and revocation broadcast |

**Stage 0.9** pairs the session cache with a Supabase compute step so the Stage 0.8 intent writes land on headroom, not on a saturated primary.

---

## 6. Backups

| Target | Method | Schedule | Retention | Verification |
|---|---|---|---|---|
| ClickHouse hot tables (facts, rollups, dimensions, `wt.*`, checkpoints, `ops.sink_batches`) | native `BACKUP … ON CLUSTER TO AzureBlobStorage(...)` (F §1.8) into `stchbackup{env}`, a **separate storage account** — the manifest's `clickhouse-backup` sidecar targets `trenchchcold`, the same account as the cold tier (B §4.1), which is a design flaw, not just drift | weekly full; daily incremental on top of it; hourly incremental for `trades_v2`, `creates`, `graduations`, `mint_daily`, `ingest_checkpoints` | full × 4 weeks; daily × 14 d; hourly × 48 h; monthly full × 3 | monthly restore drill into the testing cluster: row counts per `(table, partition)` equal to source within the backup timestamp; RTO recorded |
| ClickHouse warm (Blob-backed) partitions | same `BACKUP`; immutable parts mean incrementals carry little | weekly | 4 weeks | included in the drill (one month) |
| Parquet cold | none beyond Blob soft delete (it is itself an export) | — | — | export verification: row count parity per partition before `DROP PARTITION` |
| Raw spool | none (re-fetchable from providers only within their windows; loss of a day = accepted re-decode gap) | — | — | manifest continuity check daily |
| State checkpoints | the Blob mirror is the backup | hourly | 48 h | CI test: checkpoint + replay digest equals live digest |
| Postgres | Supabase PITR | provider | provider | quarterly PITR restore to a branch |

INFERENCE: a full at prod size includes ~139 GiB local plus ~158 GiB warm, about 297 GiB, so daily fulls would keep roughly 2 TiB. ADR-010 (as adjudicated) uses weekly full plus daily and hourly incrementals, reflected above.

---

## 7. Recovery matrix

RTO and RPO values are **targets** (RECOMMENDATION), validated by the drills in §6 and `reliability-and-failure-model.md`.

| Store | Failure | Lost today | Rebuilt today | Target: lost | Target: rebuilt from | RPO target | RTO target |
|---|---|---|---|---|---|---|---|
| ClickHouse node / PVC | disk loss | all local data (139 GiB) **and** readability of Blob cold parts; unrecoverable beyond chain re-walk (B risk 7) | re-walk via backfill (days, provider credits) | nothing (replica B survives) | replica B serves; replica A re-clones from B | 0 | reads 0 (router failover); replica rebuild ≤ 12 h |
| ClickHouse cluster (both replicas or Keeper quorum lost) | correlated loss | as above | as above | writes since last backup | restore from `stchbackup` + re-sink from log (7 d) or raw spool (30 d) as **non-live** batches (`sink_batches.live = 0`), which trigger rollup partition rebuilds; restored warm partitions corrected only via staging + `REPLACE PARTITION` | ≤ 1 h (hourly incremental), then 0 after re-sink | ≤ 4 h for hot tables; warm/cold later |
| Keeper quorum | 2 of 3 lost | n/a | n/a | nothing; replicated tables go read-only (F §1.1) | replace nodes; writes resume; sink lag drains | 0 | ≤ 30 min |
| Raw spool object/day | deletion, write gap | n/a (does not exist) | n/a | frames for that range (recorded as a gap in the Blob index) | best-effort in Stage 2a: provider replay (≤ 24 h Solana) or RPC `getBlock`/`eth_getBlockReceipts` backfill; automated gap-fill and a 99.99 % completeness SLO only at high scale | provider-window dependent | ≤ 1 d |
| Canonical log | namespace outage | n/a | n/a | nothing (producer spool + raw spool) | producer spool drains; consumers resume by cursor | 0 | = broker outage + drain |
| State checkpoint | PVC loss | Redis snapshot today: if Redis also lost, a cold registry needs hours from live traffic (rev-1 current state) | live traffic | nothing | Blob mirror (≤ 1 h old) + log replay | 0 | ≤ 5 min (Solana at today's size; ADR-011 target ≤ 60 s from PVC) |
| Redis (`redis-rt`) | wipe or loss | registry checkpoint (P5/T3), control state (P6), `swap:intent`, `botcmd` commands, leader keys | re-seed from another environment or rebuild | nothing durable (no coordination or money state lives there) | snapshot resync; rate limits fall back to in-process limiters | n/a | ≤ 1 min |
| Leases / fencing | etcd or Postgres incident | Redis leader keys lost with Redis today | — | nothing: Kubernetes `Lease` expires and is re-acquired; epoch from Postgres sequence never regresses | Lease re-acquisition; publishing refuses without a fresh epoch | 0 | Lease duration (≤ 15 s) |
| Postgres | provider incident | n/a | provider | per provider | PITR | provider | provider |
| Image CDN | container loss | images | re-fetch | images | re-mirror from `source_uri` | n/a | hours |
| ft-1 stores | any | tenant data | respawn | tenant data (by design) | respawn + log mirror / raw spool bootstrap | n/a | ≤ 1 h |

---

## 8. Stage mapping

| Stage | Storage change |
|---|---|
| 0 | ClickHouse backups to a new separate account + first restore drill; system-log TTLs on every ClickHouse (prod, staging, ft-1 both); ft-1 disk relief; ft-1 Redis RDB persistence restored; prod Redis container limit 5 Gi with `maxmemory` 2.9 GB (preserving `maxmemory ≤ limit/1.7`, **no AOF**); `swap:idem` fail-closed; **0.9 Supabase compute step + st-api session/auth cache** |
| 1 | Postgres control tables for P6 keys (shadow writes) |
| 2a | raw spool account (best-effort tap of tx, account and oracle frames), Blob index manifest with filter changes, lifecycle rules |
| 2b | Event Hubs namespace (tier by bake-off: Standard vs Premium), producer spool PVC |
| 2c | `trades_v2` and `pulse_evm` (new key) on the home cluster written by `st-sink` with complete-height batches; `ingest_checkpoints`, `sink_batches`, `sink_placements`; history copy with `legacy_event_id` + no-replay boundary; `wt.*` monthly partitions |
| 3 | `st-state` checkpoint PVC + Blob mirror; `registry:snapshot`/`ledger` deleted; holder snapshots replace rewrites; Redis reduced to `redis-rt`; leases on Kubernetes `Lease` + Postgres epochs; `botcmd` on a Postgres queue |
| 4 | ClickHouse Cloud buy-vs-build re-run; then Replicated engines + Keeper + replica B; warm volume per replica; monthly Parquet export + `DROP PARTITION`; ClickHouse version aligned across environments |
| 6 | edge regions hold no durable data; a standby home adds raw spool replication and Event Hubs geo-replication (Premium tier required) |
