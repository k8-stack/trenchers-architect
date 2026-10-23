# Morning Rounds: the daily DevOps checklist in Slack

Plan written 2026-09-17. Status: proposal, nothing built.

## 1. The problem, in one paragraph

Every morning the same question: what do I check first? The answer is scattered across ops.trenchers.ai, Grafana, Linear, Helius, Azure cost and a 55-deep alert list. This morning, live at 07:55 UTC: 55 alerts firing, 10 critical, every one of them with `rcaStatus: none`. Nine of the 55 are `CPUThrottlingHigh` rows that have been firing since August 22. The Tempo outage sat under six firing alerts for eight days and nobody acted, because a chronic alert and a new alert look identical in a list. So the feature is not "post the alert list to Slack". It is: **one message per morning that says what is new, what is about to run out, and the ordered list of things to do today.**

## 2. What already exists (do not rebuild)

All in `trenchers-ops`. The subagent survey found the pieces are 80 percent there; the missing piece is the assembly and the Slack delivery.

| Piece | Where | State |
|---|---|---|
| Nightly infra snapshot (nodes, PVCs, restarts, OOMs, deploys, Redis, ClickHouse, Azure cost) | `src/lib/infra-day.ts`, Prisma `InfraDaySnapshot`, worker `infra-brief-worker.ts` every 30 min | Live. Yesterday's row was collected at 00:25 UTC. |
| LLM briefing with verdict calm/noisy/degraded/broken, incidents, "quiet" degradations, fixes | `src/lib/infra-brief.ts`, `InfraDayBriefing` | Exists, button-only. Never auto-generated. Never reaches Slack. |
| Standing issue registry ("fifth day running"), Linear filing | `src/lib/infra-issues.ts`, `InfraIssue` | Live. |
| One-call situational awareness | MCP `ops_overview`, `monitoring_health` | Live. |
| Slack posting | `src/lib/slack.ts` `slackPost(channel, text, threadTs)` | Text only, no Block Kit. |
| Idempotent daily-post precedent | `desk-reminder-worker.ts` (ledger row, not timer state); standup bot `chat.update` in place | Copy this pattern. |
| Scheduling doctrine | `instrumentation.ts`: in-process workers, "driven by what is missing, not by a clock" | No cron on the box; CD rewrites `/opt/ops`. |
| Operator runbooks as MCP prompts | `src/lib/mcp/prompts.ts` (`incident_triage`, `deploy_check`, ...) | No `morning_rounds` prompt yet. |

Nothing in the repo collects PSI (pressure stall) metrics, Loki error volume, or Postgres slow queries. Those are the three new collectors.

## 3. The list itself

This is the human checklist. The automation renders exactly this, in this order, with a status per line. Order is by "what hurts most if missed", not by layer.

### A. Is the monitoring itself alive (gate everything else)
- Alertmanager watchdog age (dead-man). Stale means the rest of the message is unreliable. Source: `checkHeartbeat()`.
- Was last night's snapshot `partial`? Which source failed? Source: `InfraDaySnapshot.sources`.
- Can ops reach every configured cluster? Today `trenchers-staging` fails DNS (`ENOTFOUND`), so half of `ops_overview` is dead weight. Source: `loadInfra()` per-cluster `source: error`.
- Prometheus targets down, rules rejected. `PrometheusOperatorRejectedResources` has fired since August 23. Source: `up == 0`, `prometheus_rule_group_last_evaluation_samples`.

### B. What is NEW since yesterday morning
- Alerts firing now whose episode started in the last 24h, grouped by alertname, critical first, with flap count. Source: `Alert` rows, `startedAt`.
- Alerts that resolved overnight and came back (flapping). Source: same, `occurrences > 1`.
- Everything older than 3 days collapses to one line: "12 chronic alerts, oldest CPUThrottlingHigh 26d, see thread". Chronic alerts still get a weekly nag on Monday.
- Diff against yesterday's message: "new today", "gone since yesterday", "still here". Source: yesterday's stored checklist payload.

### C. Overnight damage
- Restarts per workload (yesterday: tempo 34, st-api 4). OOM kills. CrashLoopBackOff now. Source: snapshot `damage`, `k8s_pods problemsOnly`.
- Deploys in the last 24h and any alert that started within 20 min after one (deploy-correlated). Source: snapshot `changes.deploys` joined to alerts.
- Failed Jobs and CronJobs (yesterday: `KubeJobFailed` in chatwoot). Source: `kube_job_failed`.
- HPA at max, pods Pending or unschedulable. Source: `kube_horizontalpodautoscaler_status_condition`, `kube_pod_status_unschedulable`.

### D. Nodes (per node, all 8, one row each)
- CPU used avg/peak 24h, CPU requested. botdf4 sat at 74% avg, 87% peak, 88% requested yesterday and it is a one-node pool. Source: snapshot `nodeDetail`.
- Memory used avg/peak, memory requested (dataarm8 at 93% requested means nothing else can schedule there).
- **PSI**: memory `full` stall %, IO `full` stall %, CPU `some` wait % over the last 1h and the 24h max. Metrics exist in Prometheus (`node_pressure_memory_stalled_seconds_total`, `node_pressure_io_stalled_seconds_total`, `node_pressure_cpu_waiting_seconds_total`) but are not collected today. This morning chpoole4 shows 1.1% memory stall, everything else near zero.
- Root disk free GiB and growth per day, with days-to-full.
- Node NotReady, kubelet version drift, node age (autoscaler churn).
- Per-node cost per month so a hot node is priced.

### E. Pods and workloads
- Memory above 80% of limit (yesterday: st-api, 415 min). CPU throttled above 25% (node-exporter 54%, loki 11%). Source: snapshot `damage.throttled`, `container_memory_working_set_bytes / limit`.
- Working-set trend over 7 days for the four services (leak detection: st-api, st-ws-server, st-indexerd, st-botd all have OOM history). Source: `max_over_time` per day.
- Replica count vs desired for every Deployment and StatefulSet.
- Image or config drift between cluster and `main` (the 09-16 drift reconcile found plenty). Phase 3.

### F. Datastores
Postgres (Supabase, external, not scrapeable):
- Pool saturation episodes overnight (`DbPoolSaturated` fired 4 times yesterday; `StApiErrors` "pool timed out" is critical right now). Source: `db_pool_connections_*`.
- Top 5 statements by total time in the last 24h, and any statement whose mean time doubled versus its 7-day mean. Source: `extensions.pg_stat_statements`. **Blocked today**: the ops read role gets `<insufficient privilege>` on the query text. Needs `GRANT pg_read_all_stats TO <ops role>`.
- Queries running longer than 60s right now, and lock waits. Source: `pg_stat_activity`.
- Connections used vs `max_connections`, and pooler (port 6543) vs direct.
- Dead tuples and last autovacuum on the ten largest tables.

ClickHouse:
- Queries over 5s, errors, max duration, p99 in the last 24h. Yesterday: 1.68M queries, 6,412 over 5s, 2,921 errors, one query ran 460s. Source: `system.query_log` via `ch_query`.
- Top 5 slow query shapes by `normalizedQueryHash`.
- Parts waiting to merge (8,663 yesterday), failed inserts, memory tracking, disk free on `clickhouse-data`.
- Ingest freshness: newest row age in `pulse.trades`, `pulse.creates`, `pulse.holder_snapshots` (staging went silent 5h yesterday).

Redis:
- Memory used vs max (88% yesterday under `noeviction`, meaning writes get rejected, not evicted). Evictions, blocked clients, connected clients, hit rate. Source: snapshot `datastores.redis`.
- `bots:events` backlog and drop ratio (this is the known st-api and st-ws-server OOM trigger). Source: `ws_event_loop_lagged_total`, `RealtimeBotDropRateElevated`.

### G. Capacity runway (the "about to run out" section, always near the top)
- Every PVC with free GiB, growth per day, and **days to full**. Yesterday: glitchtip-pg 2.5 GiB free at 74.6%; phoenix-pg 1.4 GiB free growing 3.2 points/day (about 9 days); tempo grew 25.8 points in one day. Source: snapshot `volumes`.
- Node root disks, same math.
- Cluster CPU and memory requested percent, and the peak. 60% requested peak yesterday.
- Helius credits: used, pace vs cycle, days to exhaustion, product split. Today 7.3% used at 8% through the cycle; fine. `RpcCreditBurnRateCeiling` critical since yesterday says RPC is above 3M/day. Source: `helius_usage`.
- Azure cost yesterday vs 7-day average, top mover. Source: snapshot `cost` (fix: yesterday's row said "no cost row, outside MTD window" on the 16th, which is a collector bug worth a line in section A).

### H. External dependencies
- Provider throttling and breakers: Jupiter `lite-api.jup.ag` throttling (916 occurrences), X API breakers open on 5 pods, `ExternalApiErrorSpike`. Source: alerts, `external_api_errors_total`.
- LaserStream: bytes per day, reconnects, ingest watermark lag (5.4M slots behind live edge is firing).
- Cloudflare: 5xx and 504 rate at the edge (1.45M 504s/day were invisible to origin in the Pro audit). Phase 3, needs the Cloudflare analytics API.
- Vercel: last production deploy status for trenchers_fe.

### I. Backlog and hygiene
- Linear "Alerts" project: Todo count, how many created overnight, oldest untouched. Five new since 03:00 today.
- Open `InfraIssue` rows with `dayCount`, sorted by days. This is where "TunerFailing for 26 consecutive runs" belongs.
- Alerts firing with no RCA. Today: 55 of 55.
- Silences expiring today. Source: Alertmanager `/api/v2/silences`.
- Certificates and secrets expiring within 30 days (Cloudflare origin cert, Privy keys, Azure SP secrets). Phase 3.

### J. Security
- Defender secure score delta and new High recommendations. Source: `SecurityDaySnapshot` (worker already runs daily).
- New CVEs on running images (Defender container scan). Phase 3.

### K. Today's to-do
The ordered list, derived from A through J by rules (section 5). Five to eight items, each with a one-line action and a deep link into ops.trenchers.ai. Example for this morning:
1. 🔴 st-api pool timeouts, critical since 07:48, restarting steadily (5 in 6h). Check `DbPoolSaturated` history and the FREE_BALANCE query.
2. 🔴 botdf4 single node at 74% avg CPU, 88% requested. Add a node or move paper-bot fan-out.
3. 🟠 phoenix-pg PVC about 9 days from full. Expand or prune.
4. 🟠 staging Redis rejecting writes (OOM under noeviction) since 22:55.
5. 🟠 ops cannot reach cluster `trenchers-staging`; fix `INFRA_CONTEXTS`.
6. 🟡 Grant `pg_read_all_stats` to the ops role so slow queries show up tomorrow.
7. 🟡 12 chronic alerts, oldest 26 days: silence or fix, do not leave them.

## 4. Architecture

```
every 10 min (in-process worker, instrumentation.ts)
  │
  ├─ is there a MorningRound row for (cluster, today-in-Asia/Kolkata)?  yes → done
  ├─ is local time >= MORNING_ROUNDS_TIME (08:30)?                        no  → done
  │
  ├─ collect()   ──  ops_overview data, checkHeartbeat, getInfraDay(yesterday),
  │                  listInfraIssues(open), yesterday's MorningRound payload,
  │                  + NEW collectors: psi, pg-stats, ch-query-log, loki-error-volume,
  │                    silences, linear-alerts-backlog
  ├─ evaluate()  ──  pure rules → items[{section, status: ok|warn|crit, line, action, link}]
  │                  + diff vs yesterday → new / gone / still
  ├─ render()    ──  Slack Block Kit: header + verdict + "today's to-do" in the channel,
  │                  sections A..J as threaded replies (channel stays readable)
  ├─ post()      ──  slackPost with blocks → store messageTs, channel, payload, itemsJson
  └─ (optional)  ──  generateBriefing(yesterday) if MORNING_ROUNDS_LLM=on, prose goes in thread
```

Design rules, all taken from what the repo already does:
- **Ledger, not timer.** `MorningRound` Prisma model unique on `(cluster, day)` with `channel`, `messageTs`, `payload` JSON, `items` JSON, `verdict`, `postedAt`, `partial`. A deploy at 08:29 or a crash at 08:31 self-heals on the next tick. This is the `desk-reminder-worker` pattern and the standup bot's `standup_reports` pattern.
- **Collect never throws, it records.** Every collector goes through the same `runSource` wrapper as `infra-day.ts` so a failed source prints "PSI: collector failed (timeout)" instead of silently reading as calm.
- **Rules are deterministic and testable.** `evaluate()` is a pure function of the collected JSON. Thresholds live in one table (section 5), with unit tests in `tests/` using a fixture built from yesterday's real snapshot.
- **The LLM is optional and last.** The existing `generateBriefing()` already produces the verdict and story; it is button-gated on purpose because it costs money. Phase 3 turns it on for one call per day (cost is already tracked in `genCostMicrosUsd`). Phase 1 ships with rule-based verdict only.
- **Own channel, own credential.** New channel `#morning-rounds`, existing `SLACK_BOT_TOKEN`, bot invited. Nothing goes to `#alert-and-monitering`, which is deliberately muted.
- **Same content, three surfaces.** The `items` JSON is rendered to Slack, to a new ops page `/analytics/infra/morning`, and to an MCP tool `morning_rounds_get` so the Claude session on the ops box can be asked "walk me through this morning's list".
- **A `morning_rounds` MCP prompt** that encodes the human order (A → K) for the days you want to do it by hand or the worker is down. It is the sibling of `incident_triage`.

Timezone: `MORNING_ROUNDS_TZ=Asia/Kolkata`, `MORNING_ROUNDS_TIME=08:30`, every day including weekends (`MORNING_ROUNDS_WEEKDAYS_ONLY=false`). The "day" key is the local date, not UTC, so a post at 08:30 IST on the 18th is keyed to the 18th even though it is 03:00 UTC.

## 5. Rules and thresholds (first cut)

| Signal | warn | crit | Action text |
|---|---|---|---|
| Watchdog age | > 5 min | > 30 min | "Monitoring stack down; nothing below is trustworthy" |
| Snapshot partial | any source failed | 2+ failed | "Re-run `infra_day_collect` for yesterday" |
| Cluster unreachable | any | | "Fix INFRA_CONTEXTS or the cluster" |
| New critical alert (< 24h) | | any | Link to `/alerts?id=` |
| Flapping alert | occurrences ≥ 3 in 24h | ≥ 10 | "Fix or raise `for:`" |
| Chronic alert | > 3 days | > 14 days | "Silence with expiry or fix" |
| Restarts per workload / 24h | ≥ 3 | ≥ 10 or any OOM | Link to pod detail, previous logs |
| Alert started ≤ 20 min after a deploy | any | | "Suspect deploy X at HH:MM" |
| Node CPU avg 24h | > 60% | > 80% | Name pool, note if single-node pool |
| Node mem requested | > 85% | > 95% | "Nothing else can schedule here" |
| PSI mem full 1h | > 2% | > 10% | "Memory stalls; find the over-limit pod" |
| PSI io full 1h | > 5% | > 20% | "Disk-bound; check ClickHouse merges" |
| PSI cpu some 1h | > 20% | > 50% | |
| Disk / PVC days-to-full | < 14 | < 5 or < 1 GiB free | "Expand or prune" |
| Container mem vs limit | > 80% | > 90% | |
| CPU throttled | > 25% | > 50% | "Raise CPU limit or remove it" |
| PG pool saturated episodes / 24h | ≥ 1 | ≥ 3 | |
| PG statement mean time vs 7d | 2x | 4x | Print normalized query |
| PG query running now | > 60s | > 300s | pid, state, query |
| CH queries > 5s / 24h | > 1,000 | > 10,000 | Top shapes |
| CH parts to merge | > 5,000 | > 20,000 | |
| CH failed inserts / 24h | ≥ 1 | ≥ 100 | |
| CH table freshness | > 5 min | > 30 min | per table |
| Redis mem (noeviction) | > 75% | > 90% | "Writes will be rejected" |
| Helius pace | projected > 90% of plan | over pace | |
| Azure cost vs 7d avg | +20% | +50% | Top mover |
| Linear Alerts Todo | > 20 | > 50 | Oldest |
| Alerts without RCA (crit) | any | > 5 | "Run `alerts_drain_rca`" |
| Secure score drop | any | new High | |

Verdict: crit anywhere in A → **broken**; any crit → **degraded**; more than 5 warn → **noisy**; else **calm**.

## 6. Phases

### Phase 0: prerequisites (half a day, mostly outside the repo)
1. Create `#morning-rounds`, invite the ops bot, confirm `SLACK_BOT_TOKEN` can post (use `slack_post` once with a test line).
2. Fix the `trenchers-staging` context in `INFRA_CONTEXTS` on the ops box (the cluster was replaced; either point at the testing cluster's real context or drop it).
3. `GRANT pg_read_all_stats` to the ops read-only Postgres role in Supabase so `pg_stat_statements` shows query text.
4. Add `blocks?: unknown[]` to `slackPost` in `src/lib/slack.ts` and return `ts`.

### Phase 1: MVP, rule-based, text-heavy (2 to 3 days)
- `src/lib/morning/collect.ts`, `evaluate.ts`, `render.ts`, `worker.ts`; Prisma `MorningRound`; `scripts/morning-once.ts` (`pnpm morning:now [day]`) for manual runs.
- New collectors: PSI (three `prom_query_range` calls), Postgres stats (`pg_stat_statements`, `pg_stat_activity`), ClickHouse `system.query_log` rollup, Linear Alerts count, Alertmanager silences.
- Add PSI, `pg_stat_*` and query_log fields to `InfraDaySnapshot` (bump `COLLECTOR_VERSION` to 3) so history accrues for free.
- Register worker in `instrumentation.ts` behind `MORNING_ROUNDS=on`.
- Post: one channel message (verdict, five-line summary, today's to-do), one thread reply per section.
- MCP: `morning_rounds_get` tool and `morning_rounds` prompt.
- Tests: fixture from the 2026-09-16 snapshot, assert the to-do list above.

### Phase 2: memory and interaction (2 days)
- Diff versus yesterday's `MorningRound` (new, gone, still). "Still" items carry a day counter.
- Block Kit checkboxes on the to-do; ticking one hits the existing `/api/slack/interactivity` route, which updates `items` and `chat.update`s the message in place. Unticked items roll into tomorrow's list with "carried 2 days".
- "Investigate" button per critical item that reuses the Holmes RCA path already wired for Alertmanager buttons.
- `/analytics/infra/morning` page with the last 30 days and a tick-through history.

### Phase 3: intelligence and coverage (ongoing)
- `MORNING_ROUNDS_LLM=on`: call `generateBriefing(yesterday)` at post time so the verdict and story come from the existing prompt; run `alerts_drain_rca` for overnight criticals **before** the post so the message already contains causes. Budget-capped by the existing `OPS_MCP_LLM_CALLS_PER_HOUR` style limit.
- Drift check main vs cluster, Cloudflare edge 5xx, cert and secret expiry, Defender image CVEs, Vercel last deploy.
- Monday rollup: chronic alerts, 7-day cost, restarts by workload, issues opened vs closed.

## 7. Open questions for you

1. Channel name and time. I assumed `#morning-rounds` at 08:30 IST, every day.
2. Should the post go to a DM as well as the channel? The standup bot already DMs; a DM is harder to ignore.
3. Turn on the LLM briefing from day one (about one call per day) or ship Phase 1 rule-only first? I recommend rule-only first so the thresholds get tuned on real mornings before prose hides them.
4. Who else reads it? If the backend team reads it too, section K needs an owner column.

## 8. Things I found this morning that belong on today's list regardless

- `ops_overview` fails on `trenchers-staging` with `ENOTFOUND`; the context is stale.
- The ops read role cannot see `pg_stat_statements` query text.
- Yesterday's snapshot has no Azure cost row ("outside the month-to-date window" on the 16th of the month), which looks like a collector bug.
- botdf4 is a one-node pool at 74% average CPU and 88% requested.
- phoenix-pg PVC: 1.4 GiB free, growing about 3 points a day.
- Redis at 88% of maxmemory under noeviction (the snapshot does not say which namespace; the firing alerts point at staging).
- 55 firing alerts, none with an RCA, 12 of them older than three days.
