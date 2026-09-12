# Query architecture

*How a request finds the right data, in the right region, from the right store, with the right freshness. Current serving facts from `research/code-trace-serving-path.md` and `research/code-audit-clickhouse-schema.md` §3.*

---

## 1. Today: three surfaces, four base URLs, one singleton

| Surface | Serves | Reads | Auth | CORS | Rate limit | Host |
|---|---|---|---|---|---|---|
| `st-indexerd` HTTP (in the ingest process) | board pages, token card, terminal candles/tape/holders/top-traders/dev-tokens/marks/status/open/snapshot, search, `/img` | RAM registry + rings; ClickHouse `pulse.*` | 3 of 26 routes | permissive | none (one POST has per-IP in-flight) | `pulse.trenchers.ai` (Azure LB, CF grey) |
| `evm-api` | `/{chain}/board`, `/pulse`, `/tokens/{t}`, `/terminal/{t}/*` | ClickHouse `pulse_evm` only (2 s single-flight on two routes) | **none** | `Any/Any/Any` | **none** | `t-hood-<ns>` (testing only) |
| `st-api` | users, auth, money, bots, portfolio, trackers, metadata | Postgres, Redis (`HMGET registry:snapshot`), ClickHouse, RPC | JWT + 4 service-token stacks | allow-list | Redis sliding windows (fail open); 6 concurrency groups | `api.trenchers.ai` |
| `st-ws-server` | `/pulse` board plane, `/ws` session plane | Redis pub/sub; in-cluster HTTP to the indexer for search/resync lanes | JWT optional → guest | — | per-socket lane budgets; pod-wide cap on resync only | `ws.trenchers.ai` |

Consequences: `/pulse` and `/terminal` are down for 60–90 s on every indexer deploy; there is no chain registry (chain is a free-form string; the FE discriminates by address shape); the EVM board recomputes a chain-wide aggregate per poll; the FE renames `volume_quote → volume_sol` so a Robinhood chart renders under a SOL label; no request carries a freshness header; and the AI relay forwards model-authored SQL to ClickHouse uninspected.

## 2. Target: one gateway shape, chain in the path, serving out of the ingest process

### 2.1 Route grammar

```
/{chain}/pulse/{new|final_stretch|migrated}      board pages (from the state builder snapshot)
/{chain}/pulse/token/{address}                   token card
/{chain}/terminal/{address}/{snapshot|candles|trades|holders|top-traders|dev-tokens|marks|status|open}
/{chain}/search
/chains                                          registry (cached at edge, 60 s)
/pulse?chains=solana,robinhood                   board plane WS (per-chain subscriptions)
/ws                                              session plane WS (rooms keyed {chain}:{address})
```

Solana keeps unprefixed aliases (`/pulse/*`, `/terminal/{mint}/*`) until the FE skew window closes. Query grammar (`res`, `from`, `to`, `limit`, `trader`, `before`) is already identical across surfaces and is kept. Wire field names are chain-neutral (`volume_quote`, `quote_usd`, `quote_symbol`) for every chain; the client stops renaming.

### 2.2 Who answers what

| Need | Answered by | From | Freshness |
|---|---|---|---|
| board pages, token card, terminal snapshot, search | `st-serve-{chain}` | state builder snapshot (RAM copy fed by the builder's read runtime or the Redis leaf), ≤ 250 ms old | `epoch`, `tick`, `height`, `age_ms` in the response |
| live board / rooms | `st-ws-server` | Redis leaf (`board:{chain}`, `{chain}:room:events`) | `(epoch, tick)` / `(epoch, seq)` per plane + 1 s heartbeat |
| candles (recent) | `st-serve-{chain}` | builder's closed-candle ring (RAM) | ring edge |
| candles (history), tape, holders, top traders, marks, dev tokens | `st-serve-{chain}` → chproxy → ClickHouse | family DB with `chain = ?` first in every predicate | `settled_through` height in the response |
| portfolio, trades, orders, bots (reads) | `st-api` | Postgres (replica at the edge), scalar state from Redis `state:{chain}:{token}` | — |
| money, auth, settings (writes) | `st-api` **home** | Postgres | — |

`st-serve-{chain}` is a stateless process: it owns no data, so it restarts without a blackout, scales by pods, and runs at the edge against a local snapshot copy. `evm-api` is retired into it (its read code — `EvmReader`, the coalescer, the rate provider — is the seed of the EVM serve; its `/pulse` query is replaced by the builder's board).

### 2.3 Routing by chain and region

- Cloudflare geo-steers `api`/`ws`/`serve` hostnames to the nearest region **that serves the chain** (the placement map is the steering config). Any region can serve any chain's derived frames once it mirrors them; history reads go home until an edge replica exists.
- Inside a region, the ingress routes `/{chain}/…` to `st-serve-{chain}` by path prefix (nginx/Cloudflare path routing — no new Rust service).
- Mutations always route home: st-api at the edge proxies `POST/PUT/PATCH/DELETE` and the `money` router to the home region (a split `swap:idem`/`walletfree` is a double-spend — `redis-role-and-migration.md` §3).
- Unknown chain ⇒ 404 from the registry check at the gateway, not from a per-process equality test.

### 2.4 ClickHouse access

- Every reader goes through **chproxy**: per-consumer users (`serve`, `api`, `ai`, `backfill`) with rate, concurrency and duration limits enforced by `KILL QUERY`; replica selection (sink replica vs read replica); response cache for aggregate endpoints.
- Every interactive statement carries a guard (`max_execution_time`, `max_memory_usage`, `max_rows_to_read`, `max_result_rows`, `read_overflow_mode='throw'`) — today three do not (`traders.rs:1107`, `holder_book.rs:515`, `traders.rs:249`).
- Workload classes: `interactive`, `background`, `ai` (`clickhouse-architecture.md` §2.6).
- Read-path debts closed in the same program, none needing new infrastructure: `trades_v2` mint-first key (93 % of read bytes today are bloom-filtered scans on a slot-first key); decimals-aware `trader_pnl_daily` so the rollup becomes reachable (the two heaviest terminal reads have a rollup that is hard-coded unreachable); `TERMINAL_CANDLE_MV_TRUSTED_AFTER_UNIX` set so the candle ladder actually serves; skip index or projection on `pulse.creates(creator)` (dev-tokens and search creator arms full-scan an untiered, never-TTL'd table); `wt.fills` read bounded by slot; `pulse_evm.tokens`/`holders` joins bounded by the candidate set.

### 2.5 Freshness contract

Every serving response carries `X-Data-Height` (last applied height), `X-Data-Age-Ms`, and for board/state responses `X-Board-Epoch`/`X-Board-Tick`; ClickHouse-backed responses carry `X-Settled-Through` (the sink's committed height for the chain). The board plane keeps the rev-5 `status`/`diag` frames. SLOs (per chain, in `observability.md`): board age p95 < 1 s, terminal snapshot age p95 < 1 s, settled lag (chain head → ClickHouse) p95 < 5 s, history query p95 < 500 ms.

## 3. Read replicas and caching, by data class

| Data class | Cacheable? | Where |
|---|---|---|
| board pages, token cards | yes, seconds | in `st-serve` (single-flight, TTL = tick) and at Cloudflare (`s-maxage` 1–2 s) — a hot token's card is the same bytes for every viewer |
| candles (aligned, settled) | yes, 60 s edge TTL when `settled && MV && aligned` (exists today) | Cloudflare + chproxy cache |
| tape (last N trades) | briefly | `st-serve` single-flight |
| holders, top traders | 20 s (exists) | `st-serve`; chproxy cache for the aggregate SQL |
| search | RAM index in the builder | `st-serve` |
| portfolio | no (per user) | — |
| `/chains` | 60 s | Cloudflare |

An edge region serves the cacheable classes from its local snapshot copy and caches; history (ClickHouse) from home until its own replica exists; user data from a Postgres read replica.

## 4. Backpressure and admission at the edge

- WS: rev-5 contracts kept (parked-not-dropped conflation, `LATEST_BACKLOG_MAX_KEYS` 4096, `RELIABLE_BACKLOG_MAX` 512 → `user_resync`, 10 s all-refused → 4008); **pod-wide ceilings on every lane** (search lane has none today); admission control (per-IP/user caps, handshake bucket, 32 KiB inbound, deny guests on `/ws`).
- HTTP: `tower` load-shed + timeout layers in every serving binary (today concurrency is a semaphore with no timeout, which is how slow ClickHouse reads queued buys behind them); `st-serve` per-route in-flight caps; chproxy per-user concurrency; Cloudflare rate-limit rules in version control (today none are in the repo).
- ClickHouse: workload scheduling + quotas; the AI relay's SQL gets a hard `max_bytes_per_second` and `max_memory` via its own user/profile.

## 5. Chain-neutral serving contract

- Addresses are opaque strings on the wire, validated per chain by the registry (base58 32–44 for SVM; `0x` + 40 hex for EVM); no surface infers chain from address shape.
- Room ids and cache keys are `{chain}:{address}`; WS envelopes carry a length-prefixed `{chain, address}` header (the `mint|{json}` split on the first `|` cannot carry `0x…:…` safely).
- Every numeric field states its denomination (`quote_asset`, `quote_decimals`, `quote_usd` with `quote_usd_source`); USD is joined at read time from `(chain, quote_asset)` rate series.
- Board columns (`new`/`final_stretch`/`migrated`) are launchpad semantics; a chain declares its column set and thresholds in the registry, and `st-serve` renders whatever the builder publishes.

## 6. What changes for the FE

- Reads `/chains` once; keeps `chain` in the URL; routes every request by chain through one client; drops `HOOD_API_BASE_URL`, `HOOD_CHAIN`, `isEvmMint`, and the candle field renames.
- Board plane subscribes `/pulse?chains=` instead of a 4 s HTTP poll for EVM chains.
- Reads freshness headers and shows `provisional`/`corrected` markers the builder emits on dead-height evictions.

## 7. Diagram

```mermaid
flowchart LR
  FE(["browser"]) --> CF["Cloudflare: geo steer · cache · rate rules (in repo)"]
  CF --> ING["ingress: /{chain}/… path routing"]
  ING --> S1["st-serve-solana ×N"]
  ING --> S2["st-serve-robinhood ×N"]
  ING --> API["st-api ×N (reads local, writes → home)"]
  ING --> WS["st-ws-server ×N (/pulse?chains, /ws)"]
  S1 & S2 --> SNAP[("builder snapshots (RAM copies)")]
  S1 & S2 & API --> CHP["chproxy: users · quotas · KILL · cache · replica select"]
  CHP --> CHR[("ClickHouse read replica")]
  CHP -.->|"never"| CHW[("ClickHouse sink replica")]
  WS --> RL[("Redis leaf")]
  API --> PG[("Postgres (replica at edge, writer home)")]
```
