# Fix 02: Redis registry mirror (F-148, F-150)

**Opened:** 2026-09-29 by Anand ("lets fix this redis issue cleanly", then "apply on production").
**Findings:** F-148 (prod Redis 97.7% full, the registry mirror 73% of it, cannot shrink once writes fail),
F-150 (Redis OOM-killed 2026-09-27 21:10Z), related F-149 (no Redis password).
**Rules:** `CLAUDE.md` in this folder. Ledgers (FINDINGS, TELEMETRY, `00-plan.md` Progress) move with every step.

## The problem in one paragraph

`st-indexerd` mirrors all 600k in-RAM cards (`registry:snapshot`, ~1.35 KB each) and one holder book per card
(`registry:ledger`) into the shared prod Redis, with no TTL, under `noeviction`. That Redis also holds the leader
lock, the handover record, the write fence and all pub/sub. It grew 0.80 → 0.977 of `maxmemory` in 7 days. When a
snapshot write fails, the indexer stops deleting evicted cards' fields (`evicted_drain_gate`,
`persistence/snapshot.rs:1257`), which in a full Redis is the only thing that frees space, so a full Redis stays full.
The same happened on 2026-08-11 (98.5%, corruption) and on staging on 2026-09-29 (crash loop).

## Steps

| # | Step | State |
|---|---|---|
| 1 | Buy time: `maxmemory` 2000mb → 2600mb, limit 3584Mi → 5Gi, request 2Gi → 2816Mi | **LIVE in prod 2026-09-29** (no restart); persist PR **st#2916** (manifest + `RedisMaxmemoryNotManifest` constant + `OnDelete`) open |
| 2 | Break the deadlock: run the evicted-card HDEL drain even when the last snapshot write failed (the evicted image is already acked into `pulse.token_card`, and an evicted card is not wanted at boot) | not started |
| 3 | Mirror less: only paged and recently traded cards; holder books only for mints the ledger tracks (~20k, not 600k) | not started; measure first how many of the 600k are paged/warm (T47, T51) |
| 4 | Isolate: move `registry:snapshot` / `registry:ledger` to their own Redis with its own cap, so a full cache can never block the lock, fence, handover or pub/sub | not started |

## Evidence (2026-09-29, read-only on `redis-0`)

- `INFO memory`: `used_memory` 2,048,153,184 / `maxmemory` 2,097,152,000; peak 1.96G; fragmentation 1.06; policy `noeviction`.
- `registry:snapshot` 600,039 fields / 951,746,042 B; `registry:ledger` 599,890 fields / 482,733,748 B; TTL -1 on both.
- Field sizes (400 random fields each, `HSTRLEN`): snapshot median 1,353 B (max 1,977); ledger median 336 B, p90 1,932 B,
  max 165,142 B, mean 1,596 B.
- Other keys: `wallet:created:*` 335,699 small zsets (~56 MB+), `dbc:curve_params` 2.6 MB, KOL PnL strings up to 1 MB.
- `INFO errorstats`: `OOM` 62, `EXECABORT` 519, `LOADING` 3,054 since the restart of 09-27.
- `INFO persistence`: `rdb_last_bgsave_time_sec` 13, `rdb_last_cow_size` 245,567,488, 188 saves in 47 h.
- Pod: args `--appendonly no --save "900 1" --maxmemory 2000mb --maxmemory-policy noeviction`; limit 3584Mi; last
  termination `OOMKilled` exit 137 at 2026-09-27T21:10:53Z; 7-day peak working set 3.72 GB.
- Trend `redis_memory_used_bytes / redis_memory_max_bytes{namespace="trenchers"}`: 0.80 (09-22) → 0.977 (09-29 20:55Z).
- Boot still depends on the snapshot: `hydrate_registry_from_env` (`bin/st-indexerd.rs:21895`) restores every card with
  its counters, ATH and windows; ClickHouse replays only the few seconds after the snapshot slot.

## Log

- **2026-09-29 ~21:20Z** In-place resize of `redis-0` (`kubectl patch pod redis-0 --subresource resize`): requests memory
  2Gi → 2816Mi, limits memory 3584Mi → 5Gi. Verified: same container `c63737…`, restartCount 1 (unchanged), status
  resources show 5Gi / 2816Mi.
- **2026-09-29** `CONFIG SET maxmemory 2600mb` (run by Anand): `maxmemory` 2,726,297,600; `used_memory` 2,035,848,392 =
  **74.7%**.
- **2026-09-29** PR **st#2916** (`fix/redis-maxmemory-2600` → dev): manifest (2600mb, 2816Mi, 5Gi, `updateStrategy:
  OnDelete` with `rollingUpdate: null`), `RedisMaxmemoryNotManifest` constant 2097152000 → 2726297600, `ALERTS.md`.
  Server-side `kubectl diff` against live: only those four changes. **`RedisMaxmemoryNotManifest` fires until it is
  applied.**

- **2026-09-29** st#2916 review: autopilot updated the Grafana "Memory - % of limit" panel text (1.95 GiB → 2.54 GiB, text
  only, `7ae3ab73c`); Greptile's P0 scope finding on it was withdrawn in-thread; the PR description now lists that change and
  explains that `kubectl diff --server-side (repo vs cluster)` fails on `dev` too (7 unapplied monitoring manifests; `redis.yaml`
  not among them). Fresh Greptile review requested. PR labelled `autopilot-off`. Needs a code-owner approval.

## Open checklist

- [ ] Merge st#2916 (dev, then main) and apply the Redis manifest + alert rules; confirm `RedisMaxmemoryNotManifest`
      clears and Redis did NOT restart.
- [ ] Watch Redis for 48 h: used ratio, `rdb_last_cow_size`, peak working set vs 5Gi, OOM errors.
- [ ] Step 2 PR (deadlock).
- [ ] Measure paged/warm share for step 3 (T47 live; T51 in st#2915).
- [ ] Step 4 design.
- [ ] Separately: Redis auth (F-149) needs every client updated.
