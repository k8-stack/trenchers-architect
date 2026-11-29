# Conventions for every document in this folder

Read this before writing or editing anything here. These rules are the
contract between the parallel investigation streams and the synthesis.

## 1. Read-only, always

Nothing in this program changes production, code, manifests, schemas, flags
or runtime state. Allowed:

| Surface | Allowed | Forbidden |
|---|---|---|
| Git | `git show`, `git log`, `git grep`, reading the pinned worktrees | commits, branches, checkouts in the pinned trees |
| kubectl (`--context franktrench-production-admin -n trenchers`) | `get`, `describe`, `logs`, `top`, `exec` for READ commands only | `apply`, `edit`, `patch`, `delete`, `scale`, `rollout`, `cp` into pods, any `exec` that writes |
| Redis via `exec redis-cli` | `INFO`, `CLIENT LIST`, `PUBSUB CHANNELS/NUMSUB`, `XLEN`, `XINFO`, `MEMORY STATS`, `MEMORY USAGE <key>`, `CONFIG GET`, `SCAN ... COUNT 1000` (bounded iterations), `TYPE`, `TTL`, `OBJECT ENCODING`, `SLOWLOG GET` | `KEYS *`, `MONITOR`, `DEBUG`, `FLUSH*`, `CONFIG SET`, any write |
| ClickHouse | `ch_query` (MCP, readonly=2) or in-pod `clickhouse-client` `SELECT` on `system.*` and `pulse.*` | DDL, `OPTIMIZE`, `ALTER`, `KILL`, `SYSTEM` |
| Postgres | `db_query` (MCP, read-only transaction, 30 s cap) | anything else; never `psql` as a privileged role |
| Prometheus | `prom_query`, `prom_query_range`, `prom_discover` (MCP) | – |
| Logs | `logs_query` (MCP Loki), `kubectl logs` | – |

MCP `ch_query`: at most 2–3 concurrent calls; a transport error on a batch is
a proxy flake, retry singly before concluding anything.

## 2. Pinned sources (cite these SHAs)

| Source | Path | SHA | Note |
|---|---|---|---|
| `solana-terminal` main | `/home/anand/TrenchersAI/st-wt-audit-main` | `d0dc05d9a` (2026-10-29) | all backend crates, `k8s/frankfurt/`, `docs/architecture/` |
| `trenchers_fe` main | `/home/anand/TrenchersAI/fe-wt-audit-main` | `96fd1238a` (2026-10-27) | frontend |
| `trenchers-ops` | `/home/anand/TrenchersAI/trenchers-ops` (`origin/main`) | `c97869e` | ops control plane; read via `git show origin/main:<path>` |
| Deployed prod images (2026-10-29 17:50Z) | – | `5a5c9f8a6` (indexerd, api, botd, ws-server, ai, rt-canary); `b02340a44` (mcpd, labd, wallet-tracker*, alt-fleetd) | deployed lags main; run `git -C st-wt-audit-main log --oneline 5a5c9f8a6..d0dc05d9a` before claiming a main-only behaviour is live |

Cite as `path:line @ SHA` or `path::symbol @ SHA`.

## 3. Evidence labels (mandatory on every non-trivial claim)

- **[Verified]** read directly from code at the pinned SHA, from live read-only telemetry (state the UTC window), or from the applied manifest.
- **[Inferred]** several pieces of evidence agree, but the path was not fully traced.
- **[Hypothesis]** plausible, needs a named piece of evidence to confirm.
- **[Unknown]** no evidence either way; say what would settle it and how to collect it safely.

Never write a number without its source, window and unit. Never describe a
benchmark, test or verification that did not run.

## 4. Diagrams

Mermaid. Solid arrows = verified connections. Dashed arrows (`-.->`) =
inferred. Put the legend under every diagram. One diagram per plane
(control, ingestion, persistence, live distribution, execution), not one
diagram for everything.

## 5. Document skeleton

```
# NN — Title
Status: DRAFT | REVIEWED · Date · Author stream · Sources: SHAs/windows
## Summary (≤ 15 lines: what was found, what matters)
## Scope and method
## Findings (numbered sections, each claim labelled)
## Findings table   | ID | Severity (P0–P3) | Status | One line | Evidence |
## Measurements not available (and the safe way to collect each)
## Unresolved questions
## Reproducible commands/queries (read-only, with window and expected shape of output)
```

Finding IDs: `PA-<doc>-<n>` (e.g. `PA-03-07`). Severity: P0 = money or data
loss now; P1 = correctness or outage risk; P2 = capacity/latency; P3 = hygiene.

## 6. Reuse prior work; do not redo it

Prior packages hold verified traces and measurements. Cite them, state what
has changed since their SHA, and only re-trace what is stale or disputed:

- `architect/data-platform/` (2026-09-12/14, rev 2 + 17 ADRs; code traces at `3f057dbae`, live measurements 2026-09-14, independent review)
- `architect/redesign/FINDINGS.md` (realtime/data-path findings ledger, CONFIRMED/INFERRED/UNKNOWN)
- `architect/clickhouse-optimization/` (`workload-map.md`, `LEDGER.md`, `evidence/`, `final-production-clickhouse.md`)
- `architect/realtime-*`, `architect/rev5-*`, `architect/websocket-reliability-audit-2026-09-21.md`
- `architect/security-audit/` (2026-10-27/28, 134 + 55 findings)
- `architect/botd-scaling/`, `architect/candles/`, `architect/botdf.md`, `architect/dataarm4.md`, `architect/apparm.md`, `architect/obsd4.md`
- `solana-terminal/docs/architecture/*.md` (per-service docs; treat as claims to verify, not truth)

## 7. Secrets and sensitive data

Never paste env values from `*.enc.yaml`, tokens, keys, connection strings,
wallet addresses tied to users, user ids or emails. Redact to the first 4
characters if an identifier is needed.

## 8. Writing

Plain, specific, short sentences. No marketing adjectives. Say "we do not
know" when we do not know. A reader with no context should be able to
follow the evidence to the conclusion.
