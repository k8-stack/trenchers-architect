# 06 — DoS, DDoS and resource exhaustion

Sources: `_work/dos.md` (DOS-), `_work/observability.md` §1 (timeline), `_work/frontend.md` (FE-007/008),
`_work/input-validation.md` (INJ-003/006/007), `08-CLOUDFLARE-AND-EDGE-SECURITY.md`, live Prometheus samples.
Availability is treated as a security property throughout.

## 1. The 2026-10-27 incident as a case study

### 1.1 Request path and concurrency model (as it was at 11:30Z)

```
botnet (≥100 IPs, ≥32 countries; 2 PEG TECH IPs ≈20 % of sample)
  → Cloudflare: L7 DDoS managed (challenge/block, async detection) + rate limit 600/10 s/IP (10 s mitigation)
  → LB 4.182.101.29:80 (CF-locked) → st-indexerd :8082 (axum, bare `axum::serve`, no timeouts, no connection cap)
  → handle_candles → interest.mark (bounded) → open_check (bounded) → record_candle_request
  → fetch_candle_page: up to 2 ClickHouse queries (1-day then 7-day lookback), each guarded
     (max_execution_time=5 s, 20 M rows, 1 GiB, 2 000 result rows, 2 GB memory, cancel-on-client-close)
  → JSON (≈300 KB) → gzip level 4 → response
```
Before #4049 there was **no admission control** on this route: every request held its heap (rows, buffers,
task) for the full 15–107 s it took under contention. 47 % of ~32.9 M flood requests (15.4 M) were forwarded
to origin; only ~0.34 M got a 200. The rest were abandoned by the client (499) or timed out at the edge (504),
while the origin kept working on them. Memory grew by gigabytes per minute on top of a baseline that already
sat at 89.9 % of the 20 Gi limit because of glibc arena retention (live heap 5–8.5 GB vs working set 19 GB).

### 1.2 Amplification factors (verified)

| Factor | Evidence | Effect |
|---|---|---|
| Client abort does not cancel origin work | FE aborts at 20 s (`pulse-candles.ts:2470-2560`); CF does not guarantee closing the origin connection; no handler deadline | each abandoned request still costs full CH + heap time |
| Immediate re-request after abort (legit tabs) | only successful pages are memoised (`candle-page.ts:496-523`); `pulseFetch` gates on 429 only | every real user on a slow chart adds load; the fix is not on main (FE-007) |
| USD companion request | every window read sends a second `unit=usd` read (`candle-page.ts:309-330`) | 2× per failed attempt |
| First-paint retry ladder | 1.2/3/8 s fixed, no jitter, 20 s deadline each (`trenchers-datafeed.ts:3887-3955`) | up to 8 requests per open per 92 s |
| Per-IP edge limits vs distributed sources | 600/10 s/IP and later 40/10 s/IP; ≥100 IPs each under threshold | edge blocked 3 % |
| Challenge action on an API host | 12.55 M managed challenges that bots never solve, but they still cost the edge nothing and the origin nothing — neutral; harmful to real XHR clients | masks the real block count |
| No request-rate / in-flight signal | only a completion counter exists; first alert = OOM | 41–47 min to first human mitigation |
| Single replica with the ingest in the same process | OOM = ingest outage + leader takeover burst (5 backfills) | restart gaps, data loss risk |

### 1.3 What the fixes changed and what they did not

| Control | Status | Residual |
|---|---|---|
| #4049 semaphores (24 global / 4 per mint stripe, 503 after 500 ms) | live | bounds **memory**, not **availability**: any 6 base58 strings saturate it; legitimate chart history then 503s platform-wide (DOS-001); other routes untouched (DOS-003) |
| #4050 `malloc_trim` every 30 s | live | heap levelled at ~7.0 GB, working set 12.2–12.7 GB (not the 8.5/4.7 GB in TRE-8292); kill switch exists only as a code default (OBS-012) |
| Cloudflare fingerprint rule | live | incident-specific, substring, bypassable by any parameter change (CF-010) |
| Cloudflare ASN/IP rule | live | 20 % of the original load; irrelevant to the botnet |
| Candle rate limit 40/10 s/IP | live | per-IP; blocked normal-looking traffic from one ISP afterwards (OBS-006) |
| Backfills disabled via `kubectl set env` | live, drifted | re-enabled "one at a time" still pending; manifest drift (OBS-012) |
| FE backoff fix | **local branch only**, not in dev/main | FE-007 |
| Request-rate / shed alerts | **absent** | OBS-001 |
| Origin client-IP logging | **absent** | OBS-004 |

## 2. Classification of availability threats against this platform

| Class | Where it lands | Current defence | Gap | Findings |
|---|---|---|---|---|
| Volumetric network-layer | Cloudflare edge (proxied hosts); Vercel (SPA) | Cloudflare always-on L3/4 | 5 LBs reachable by IP without Cloudflare (K8S-008); origin IPs public | K8S-008, CF-002 |
| HTTP-layer floods (high rate) | pulse/api hosts | L7 DDoS managed (default sensitivity, challenge), 2 IP rate limits | challenge on API hosts; no managed WAF; any CF tenant can bypass the zone; WS/mcp hosts unlimited | CF-003/004/006, CF-002 |
| Application-layer resource exhaustion (expensive requests) | st-indexerd CH-backed reads; st-api CH/PG-backed reads; AI; `/solana/rpc` | candle semaphores; per-query CH guards; st-api group concurrency limits (queueing) | no admission on trades/holders/search/snapshot…; new CH client per request; no timeouts; limiter outside auth; `/solana/rpc` unlimited | DOS-001/003/005, API-006 |
| Distributed low-rate | all public routes | per-IP only | invisible at origin (no IP logs), per-IP limits useless; 24-permit pool saturates at tens of rps spread over mints | DOS-001, OBS-001/004 |
| Expensive legitimate operations | `/tax/trades`, `/portfolio/history`, `/bots/stats` (50 sequential bots), traders full refresh, AI streams | per-user Redis windows (60/min read) | hold protected slots for seconds; queue, not shed | DOS-005 |
| Authentication / credential abuse | `/auth/privy`, `/auth/refresh` | 20/min/IP, 120/min/IP, per-user | free signups (whitelist off) make per-account limits weak | APP-003, OBS-013 |
| WebSocket exhaustion | `/ws`, `/pulse` | per-session buffer bounds, slow-client kick, room cap 5, `/pulse` session cap | no connection/IP cap on `/ws`, 64 MiB frames, unbounded subscription sets, in-cluster resync lane bypasses CF | DOS-007/008 |
| Database / Redis exhaustion | one ClickHouse (56 shared slots with the writer), Supabase pooler, Redis | CH guards; PG pool 18/5 s; Redis `noeviction` 2 000 MB | shared CH user/profile; no CH bulkheads; no Redis response timeouts (hang = global stall); no client statement timeout | DOS-004/006/015 |
| Retry amplification | FE candle/live polls; WS reconnect; backend CH retries | jittered WS ladder (15 s cap) | FE 503/5xx not honoured; USD companion; no origin negative cache; no CH circuit breaker | FE-007/008 |
| Internal cascading failure | indexer → ws readiness; CH → api/indexer; Redis → everything; Supabase → botd | priority classes; PDBs for api/ws/mcp/CH | Redis stall hangs st-api/ws/botd; indexer single replica; surge pod may not fit; HPA CPU-only | DOS-006/009 |
| On-chain-triggered work | token creates → metadata/image fetches | 3 s timeout, 25 MiB image cap | metadata JSON unbounded (`resp.text()`); SSRF (INJ-001) | INJ-003, INJ-001 |
| Billing / quota exhaustion | Helius credits via `/solana/rpc` and the leaked browser key; LLM spend | metering only | no per-user budget; browser key public | API-006, FE-001 |
| Cost-based DoS | autoscaler max 3 apparm nodes; WS egress 75 % of zone | — | low ceiling; anonymous WS firehose | DOS-007, DOS-009 |

## 3. Endpoint risk table (origin)

| Endpoint | Service | Auth | Edge limit | Origin limit | Timeout | Max work / request | Risk |
|---|---|---|---|---|---|---|---|
| `GET /terminal/{mint}/candles?limit=` (count mode) | indexerd | none | 40/10 s/IP + fingerprint | 24 global / 4 per stripe, 503 @ 500 ms | CH 5 s; no HTTP | 2 000 bars, ≤8 d lookback, 20 M rows / 1 GiB | High (DOS-001) |
| `GET /terminal/{mint}/candles` (window) | indexerd | none | same | raw arm 2 permits; coalescer | CH 5 s | 2 000 bars / 32 d; quote raw 2 d | Medium |
| `GET /terminal/{mint}/trades` | indexerd | none | 600/10 s/IP | **none**; new CH client each | CH 60 s guard | 200 rows (higher with trader filter), 720 h anchored read | High (DOS-003) |
| `/holders`, `/top-traders`, `/snapshot`, `/open`, `/dev-tokens`, `/status`, `/first-candle` | indexerd | none | 600/10 s | **none** (traders full-refresh semaphore only) | CH 60 s | aggregates over mint history | High |
| `GET /search` | indexerd | none | 600/10 s | none; RAM index then cold CH LIKE + metrics scan ≤50 mints | CH guard | `q` unbounded length | Medium |
| `/discover/*`, `/pulse/*` | indexerd | none | 600/10 s | served from RAM boards | — | ≤60–200 rows | Low |
| `POST /pulse/tokens`, `/terminal/candles/mini`, `/marks/wallets` | indexerd | none | CF | permits + per-IP slot + body limit | CH guard | 100 mints / 25 ranges | Low–Medium |
| `GET /img/{mint}` | indexerd | none | CF + cache rule | 16 upstream permits, decode 4, 1 GiB disk cap | 3 s fetch, 25 MiB | registry mints only | Low (DoS) / High (SSRF, INJ-001) |
| `/admin/*`, `/debug/*` | indexerd | token / 404 | CF | none | none | backfills, ATH reset | Low (DoS) |
| `/ws` | ws-server | none (guest) | **none** | rooms 5, slow-kick; **no conn cap, 64 MiB msg, unbounded subs** | write 10 s | unbounded | High (DOS-007) |
| `/pulse` (WS) | ws-server | optional | none | session cap 4 096/pod | write timeout | board frames | Medium |
| `/protected/*` (~170 routes) | st-api | JWT | 600/10 s | ConcurrencyLimit 20 (queued, outside auth); Redis 60/min/user | **none** | CH/PG reads; 50-bot walks | High (DOS-005) |
| `POST /trade/*`, `/orders` | st-api | JWT | CF | own 10 slots; 30/min/user | none | on-chain | Low (bulkheaded) |
| `POST /solana/rpc` | st-api | JWT | CF | none beyond group 20 | none | 1 MiB JSON to Helius | Medium (API-006) |
| `/ai/*/stream` | st-api → st-ai | JWT | CF | per-user limits (not inspected in depth) | stream | LLM spend | Medium (open) |
| `/auth/privy`, `/auth/refresh` | st-api | none | CF | 10 slots; 20/min/IP | none | Privy call | Low |
| `/mcp` | st-mcpd | OAuth | CF | per-grant/user windows, 120/min/IP unauth, 256 KiB body, 500 ms Redis timeout | drain | tool calls | Low (good model) |
| `st-support-public` `/internal/*`, `/webhook/…` | st-support | header/path token | **none (open LB)** | none; unbounded body; task per call | — | LLM turn | Medium (K8S-008) |

## 4. Layered-defence gap analysis

| Layer | Present | Missing | Owner findings |
|---|---|---|---|
| Edge filtering | always-HTTPS, L7 DDoS managed, 2 IP rate limits, 5 custom rules, cache for `/img` and static assets | managed WAF; block instead of challenge on API hosts; cache for idempotent market data; WS/mcp rate limit; any-tenant origin bypass | CF-002/003/004/006/007 |
| Admission control | candle pages (24/4), raw candle scans (2), batch routes per-IP, `/pulse` WS session cap, st-mcp | every other indexer route; st-api (queues); `/ws` connects/frames; RSS-aware shedding | DOS-001/003/005/007/010 |
| Bounded concurrency / deadlines | per-query CH guards (time/rows/bytes/memory/cancel); money routes bulkhead | no HTTP timeouts anywhere; no `LoadShed`; no handler deadlines; Redis response timeouts (3 services) | DOS-002/005/006 |
| Per-tenant fairness | per-user Redis windows in st-api (fail-open); per-IP slots on batch/marks lanes | none on indexer main routes; none per-IP on `/ws`; limiter keyed on forged-proof `CF-Connecting-IP` only while LBs stay CF-locked | DOS-001/007, CF-002 |
| Data-tier limits | CH profile caps, PG pool bounds, Redis `noeviction` | CH bulkheads (writer vs readers vs AI vs ops); `<min>` constraints; client statement timeouts; stream trimming (unverified) | DOS-004/015 |
| Observability | strong ingest/freshness alerts; CPU/crash-loop pagers | request rate, in-flight, shed ratio, per-client attribution, 401/403/429 ratios; CF notifications | OBS-001/004/005/013 |
| Recovery | cgroup-confined OOM, resume-from-frontier, ch_wal, priority classes, PDBs for api/ws/mcp/CH | single replicas (indexer/botd/Redis/CH), no CH backups, surge capacity, HPA on CPU only, manual drifted mitigations | DOS-009, INF-004, OBS-012 |

## 5. Recommended layered mitigations (not implemented; ordering matters)

1. **Origin admission everywhere** (DOS-003/005): one generic tower layer per service — global in-flight cap +
   per-route-class semaphores with `try_acquire`, per-client (CF-Connecting-IP) fairness, `503 + Retry-After`;
   `TimeoutLayer` (8–15 s) and `LoadShed`; move st-api's limiter inside `require_auth`; reuse one ClickHouse
   client; adopt the `st_interactive`/`st_background` CH users so the writer keeps reserved slots.
2. **Make the candle semaphore fair** (DOS-001): take a permit only for registry-known mints; bucket `to` to the
   bar boundary and cache pages for a few seconds (single-flight by `(mint,res,limit,to_bucket)`); reject `to`
   outside retention; prioritise live pages over deep history.
3. **Client-side correctness** (FE-007/008): merge and extend the backoff fix (honour 503/`Retry-After`,
   jitter, dedupe after abort, no USD companion on failure, live-poll backoff, pause when hidden); raise the WS
   reconnect cap after repeated failures.
4. **WebSocket caps** (DOS-007/008): frame/message size 16–64 KiB, per-IP and global connection caps, bounded
   subscription sets, Origin allow-list, separate permits for the resync lane.
5. **Dependency timeouts and bulkheads** (DOS-006/015/004): Redis response timeouts; CH circuit breaker on read
   paths; client `statement_timeout`; Redis stream `MAXLEN`.
6. **Edge** (08 §4): block-not-challenge on API hosts; cache historical candle pages; re-cut the two rate
   limits to origin capacity; managed WAF; origin authentication so other tenants cannot bypass the zone.
7. **Detection** (11 §5): started-requests counter + in-flight gauge + shed counter with step-change alerts;
   origin access log with client IP; CF notifications; memory alerts on headroom.
8. **Capacity and recovery** (DOS-009/010): PDBs for indexerd/botd; surge capacity on `dataarm8`; RSS-aware
   shedding; finish the jemalloc soak; persist the backfill toggles in the manifest; re-enable backfills one by one.

## 6. Verification tests to run later (staging only, separately authorised)

| Test | Pass criterion |
|---|---|
| k6: 8 fake mints × 30 rps rotating `to` against `/candles`; probe mint on a 9th stripe | probe-mint 503 rate < 5 %; indexer RSS flat |
| k6: 200 rps `/terminal/{mint}/trades` from 50 IPs | writer INSERT error rate 0; CH `max_concurrent_queries` headroom; admission 503s present |
| Drop TCP mid-request on `/candles` | `system.processes` shows cancellation within 1 s |
| `redis-cli DEBUG SLEEP 10` on staging Redis | st-api p99 < 1 s; limiter degrades to local fallback |
| 3 000 idle guest sockets + one 40 MiB frame to `/ws` | connection cap 503s; close 1009 on oversized frame; pod RSS < 70 % |
| 100 % 503 from a fake indexer in front of the SPA | ≤ N requests/min/tab with jittered spacing honouring `Retry-After` |
| promtool unit test: 100× rate step on candle requests | request-rate and shed alerts fire within 2 min |
