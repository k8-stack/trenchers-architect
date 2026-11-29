# 12 — System-wide failure-mode and edge-case matrix (Phase 7)

Status: DRAFT · 2026-10-30 · stream 12 (wave 2, synthesis) · Sources: wave-1 documents 01–11 of this package (windows as stated there; the 2026-10-29 17:40Z incident window applies), `architect/redesign/FINDINGS.md`, `architect/security-audit/01-EXECUTIVE-SUMMARY.md` §8 and `17-GAP-ANALYSIS-2026-10-28.md`, project memories named in `00-README.md`. Pinned source `st-wt-audit-main @ d0dc05d9a` was used only to cite a mechanism the wave-1 doc already traced. No new telemetry was pulled. Machine-readable matrix: `evidence/12-failures/failure-matrix.csv`.

## Summary

- This document turns the findings of documents 01–11 into **102 failure-mode rows** across the seven Phase 7 blocks, each with the ten fields the brief requires, a severity (P0–P3), a likelihood (observed in last 30 d / plausible / rare), a blast-radius grade, a detectability estimate and the finding IDs it rests on. Counts: P0 12, P1 48, P2 35, P3 7; Confirmed 83, Inferred 13, Hypothetical 6; observed in the last 30 days 62.
- [Verified] The failures that matter most are not independent. Four common-mode causes explain most of the top 20: (1) **Redis full or restarted** turns off the money idempotency guard, the per-user fact script and the session tombstone together (FM-RM-01/02/04/06); (2) the **Postgres pool of 20 server connections** is shared by auth, money routes, 577 bot tasks and a runaway recompute (FM-PS-09/14, FM-BX-08/13); (3) **one ClickHouse instance with no backup, no replica and a disk that fills in about three days** carries every chain's history (FM-PS-01/02); (4) **flat network plus one shared 89-key Secret plus unauthenticated Redis** make any single compromise a custody event (FM-RM-09, FM-SO-03/04/06).
- [Verified] The worst detectability gaps are on the money path: the buy double-execution after blockhash expiry (FM-BX-02), the fail-open swap guard (FM-RM-02), the manual-trade persist loss (FM-BX-16) and the revoked-session tombstone (FM-RM-04) have no alert, no counter and no reconciler. Several top rows (FM-RM-09, FM-SO-04/06) would never be noticed by today's telemetry at all.
- [Verified] Recovery is coupled: healers refill ClickHouse from RPC, but RPC is 83 % of Helius credits with 7.9 days to exhaustion (FM-IN-09), and the same RPC reads decide whether a buy landed (FM-BX-02). A ClickHouse event and a credit event in the same week would compound (PA-12-04).
- [Inferred] Adding a second chain under today's shared design widens the blast radius of 32 of 102 rows (section 5); the rows that do not widen are mostly Solana-specific logic bugs or single-service hygiene.
- Two corrections to the working hypotheses in the task brief are recorded in section 4: the traced code does **not** support 'CH writer stall → indexer queue → HOL' (the writer is decoupled by a 100,000-entry queue plus WAL and overflow drops rows with a frontier note, PA-03-16); HOL arises from restart catch-up and lane-0 load instead.
- Seven new synthesis findings PA-12-01..07 are listed at the end.

## Scope and method

**Scope.** Every bullet under every block of PHASE 7 of `00-BRIEF.md`. Bullets with no row are listed in section 6 with the evidence needed. Bots and execution rows incorporate the 18 failure rows EX-01..18 and the 12 invariants I1–I12 of document 09 by reference (rows FM-BX-01..19 map one-to-one with EX-nn; they do not restate doc 09's analysis).

**Method.** Read-only synthesis. Each row cites wave-1 finding IDs (PA-nn-nn), the realtime ledger (F-nnn), document 09 rows (EX-nn, I1–I12), security-audit IDs, or a project memory. Where two wave-1 documents overlap I used the more recent measurement. Evidence labels follow CONVENTIONS §3: *Confirmed* = it has happened or the code path is verified [Verified]; *Inferred* = several pieces of evidence agree but the path was not fully traced; *Hypothetical* = plausible, a named piece of evidence is missing.

**Ranking formula.** `score = severity weight × likelihood weight × blast × (1 − detectability)` with P0=4, P1=3, P2=2, P3=1; observed=3, plausible=2, rare=1; blast 1 (one user/bot/table), 2 (a service or user class), 3 (platform-wide or money/custody); detectability is my estimate (0–1) of the probability that today's alerts and counters would flag the failure within one hour, based on the 'detection today' field. The detectability and blast numbers are judgement, stated in the CSV, and are the first thing a reviewer should challenge. Ties are broken by severity then likelihood.

**Invariants.** Rows name an invariant. I1–I12 are defined in document 09 §invariants and reused unchanged. Eight additional system-wide invariants are defined here:

| ID | Invariant | Where it is weakest today |
|---|---|---|
| D1 | Every parsed trade is stored durably exactly once (never lost, never duplicated) | Live-lane replay overlap, restart-gap bands, writer overflow, frozen duplicate partitions (FM-IN-04/05, FM-PS-07) |
| D2 | Derived aggregates equal the sum of their sources within a stated tolerance (rollup identity) | candles_1m vs mint_daily, holder_state, counters (FM-PS-08, FM-IX-09) |
| D3 | Every live frame reaches the browser or the browser knows that it did not | Unsequenced frame classes, pub/sub loss, coalescing (FM-WS-04, FM-RM-05) |
| D4 | Security state survives a store failure and fails closed | Redis tombstone, unauthenticated Redis, guest downgrade (FM-RM-04/09, FM-WS-06) |
| D5 | A failure of class X is detected by a named alert within a stated time | Money-path rows with detectability <= 0.3 (see ranking) |
| D6 | Any store can be rebuilt from backup or replay within a stated RTO/RPO | ClickHouse, Redis, Postgres PITR unknown (FM-PS-02, FM-SO-12) |
| D7 | Identity is chain-correct: no key, channel or row can alias across chains | Redis keys, rollup sort keys, PG tables (FM-RM-12, FM-BX-20) |
| D8 | Fills for one mint are applied in on-chain order | Cross-lane reorder at 1.2e-4 (FM-IN-06) |

## Findings

### 1. Coverage map: every PHASE 7 bullet to its rows

| Block / bullet | Rows |
|---|---|
| Ingestion: provider disconnects, silent stalls, reconnect storms | FM-IN-01, FM-IN-02, FM-IN-03 |
| Ingestion: duplicate, missing, delayed, out-of-order events | FM-IN-04, FM-IN-05, FM-IN-06 |
| Ingestion: malformed payloads and schema changes | FM-IN-07, FM-IN-08 |
| Ingestion: rate limiting and partial provider failures | FM-IN-09, FM-IN-10 |
| Ingestion: gaps during failover | FM-IN-11, FM-IN-14 |
| Ingestion: reorgs and finality changes | FM-IN-12 (Solana forks), FM-IN-13 (EVM) |
| Indexer: OOM kills and leaks | FM-IX-01, FM-IX-02, FM-IX-03 |
| Indexer: task leaks and unbounded registries | FM-IX-02, FM-IX-03 |
| Indexer: CPU starvation and lock contention | FM-IX-04, FM-IX-05 |
| Indexer: hot-token bursts and mass token creation | FM-IX-06, FM-IX-07 |
| Indexer: poison events | FM-IX-08 |
| Indexer: partial state and inconsistent derived data | FM-IX-09, FM-IX-14 |
| Indexer: duplicate processing after retries or restart | FM-IX-10 |
| Indexer: shutdown during in-flight work | FM-IX-11, FM-IX-12 |
| Indexer: backpressure and queue exhaustion | FM-IX-06, FM-IX-13, FM-IX-15 |
| Persistence: timeouts and partial writes | FM-PS-03, FM-PS-09, FM-PS-11, FM-PS-15 |
| Persistence: pool exhaustion | FM-PS-09, FM-PS-14 |
| Persistence: long transactions and lock contention | FM-PS-11 |
| Persistence: duplicate inserts and inconsistent materialized state | FM-PS-07, FM-PS-08 |
| Persistence: storage exhaustion, I/O saturation, merge backlogs | FM-PS-01, FM-PS-04, FM-PS-05, FM-PS-06 (I/O saturation: not assessed, section 6) |
| Persistence: delayed writes and restart recovery | FM-PS-03, FM-PS-02, FM-PS-10 |
| Persistence: incorrect counters or aggregates | FM-PS-08, FM-IX-10 |
| Redis: eviction of critical state | FM-RM-01, FM-RM-02, FM-RM-04 |
| Redis: Pub/Sub loss | FM-RM-05, FM-RM-06 |
| Redis: consumer lag and stream retention | FM-RM-10 |
| Redis: slow consumers and blocked clients | FM-RM-07 |
| Redis: hot keys, memory exhaustion, network saturation | FM-RM-08, FM-RM-01 (NIC saturation: not assessed) |
| Redis: snapshot/delta inconsistency | FM-RM-13, FM-RM-01 (registry mirror deadlock) |
| Redis: duplicate command delivery | FM-BX-01 (EX-01) |
| Redis: cross-chain namespace collisions | FM-RM-12 |
| WebSockets: reconnect storms and stale connections | FM-WS-01, FM-WS-02 |
| WebSockets: slow clients and backpressure | FM-WS-03 |
| WebSockets: lost frames and stale UI | FM-WS-04, FM-RM-13 |
| WebSockets: oversized payloads and fan-out | FM-WS-05 |
| WebSockets: authentication failures and unauthorized subscriptions | FM-WS-06, FM-RM-04, FM-WS-07 |
| WebSockets: subscription churn and room eviction | FM-WS-08 |
| WebSockets: duplicate rendering and client CPU | FM-WS-09 |
| Bots: duplicate commands and retry ambiguity | FM-BX-01, FM-BX-02 |
| Bots: stale prices and delayed signals | FM-BX-03, FM-BX-14 |
| Bots: restart with in-memory state | FM-BX-04, FM-BX-15 |
| Bots: wallet-ledger inconsistencies | FM-BX-05, FM-BX-19 |
| Bots: failed swaps, timeouts, ambiguous outcomes | FM-BX-06, FM-BX-07, FM-BX-08 |
| Bots: insufficient funds for fees | FM-BX-09, FM-BX-10 |
| Bots: provider outages during execution | FM-BX-11, FM-BX-12 |
| Bots: cross-chain transaction state mismatches | FM-BX-20 |
| Security/ops: DDoS and abusive request patterns | FM-SO-01, FM-WS-07 |
| Security/ops: resource exhaustion via expensive endpoints | FM-SO-02, FM-PS-14, FM-PS-15 |
| Security/ops: secret leakage and overprivileged identities | FM-SO-03, FM-SO-04 |
| Security/ops: publicly exposed databases or Redis | FM-SO-05, FM-RM-09, FM-SO-14 |
| Security/ops: missing network isolation | FM-SO-06 |
| Security/ops: malicious or malformed input | FM-SO-07, FM-IN-07 |
| Security/ops: deployment-induced downtime | FM-SO-08, FM-IX-11, FM-IX-12, FM-BX-18, FM-SO-13 |
| Security/ops: alert gaps and ineffective recovery | FM-SO-09, FM-SO-10, FM-SO-11, FM-SO-12 |

### 2. Ranked top 20

Ranking by `severity × likelihood × blast × (1 − detectability)` (section Scope). Rows 16–20 are tied at 13.5 and are exactly the last five of the cut; row 21 scores 12.6.

| Rank | ID | Failure mode | Sev | Likelihood | Blast | Detect. | Score |
|---:|---|---|---|---|---:|---:|---:|
| 1 | FM-SO-01 | Abusive request pattern at the edge (candles flood) and over-tight mitigation | P0 | observed in last 30 d | 3 | 0.4 | 21.6 |
| 2 | FM-RM-09 | Redis unauthenticated in a flat network | P0 | plausible | 3 | 0.1 | 21.6 |
| 3 | FM-BX-02 | Buy double-execution after blockhash expiry (EX-02) | P0 | plausible | 3 | 0.2 | 19.2 |
| 4 | FM-SO-03 | Secret leakage through a shared 89-key Secret and env inlining | P0 | plausible | 3 | 0.2 | 19.2 |
| 5 | FM-BX-08 | Persist-after-land failure (EX-08) | P0 | observed in last 30 d | 3 | 0.5 | 18.0 |
| 6 | FM-PS-01 | ClickHouse disk full (wallet_tracker burst, 3 days to full) | P0 | observed in last 30 d | 3 | 0.5 | 18.0 |
| 7 | FM-PS-09 | Postgres pool exhaustion (176-254 client conns over 20 server conns) | P0 | observed in last 30 d | 3 | 0.5 | 18.0 |
| 8 | FM-RM-02 | swap:idem fails open on Redis error -> duplicate swap | P0 | plausible | 3 | 0.3 | 16.8 |
| 9 | FM-PS-10 | Postgres restart with cold cache | P1 | observed in last 30 d | 3 | 0.4 | 16.2 |
| 10 | FM-SO-04 | Over-privileged identities (CI cluster-admin, operator agents) | P1 | plausible | 3 | 0.1 | 16.2 |
| 11 | FM-SO-06 | No network isolation (no NetworkPolicies, staging beside prod) | P1 | plausible | 3 | 0.1 | 16.2 |
| 12 | FM-SO-14 | Supabase Data API / anon exposure unknown | P1 | plausible | 3 | 0.1 | 16.2 |
| 13 | FM-RM-01 | Redis memory exhaustion (noeviction) with mirror as the only growth | P0 | observed in last 30 d | 3 | 0.6 | 14.4 |
| 14 | FM-SO-05 | Publicly exposed admin surfaces without source ranges | P1 | observed in last 30 d | 2 | 0.2 | 14.4 |
| 15 | FM-WS-04 | Lost frames on classes with no counter; useq gap accepted | P1 | observed in last 30 d | 2 | 0.2 | 14.4 |
| 16 | FM-IN-12 | Processed-commitment phantoms reach live consumers | P1 | observed in last 30 d | 3 | 0.5 | 13.5 |
| 17 | FM-IX-02 | Read-runtime task accumulation (46k-102k tasks before OOM) | P1 | observed in last 30 d | 3 | 0.5 | 13.5 |
| 18 | FM-IX-06 | Hot-token burst / HOL blocking stalls the gRPC read | P1 | observed in last 30 d | 3 | 0.5 | 13.5 |
| 19 | FM-IX-12 | CH_* schema knob flip forces a 4-5 min no-writer window | P1 | observed in last 30 d | 3 | 0.5 | 13.5 |
| 20 | FM-PS-14 | st-api position-card recompute and tuner scan saturate the pool | P1 | observed in last 30 d | 3 | 0.5 | 13.5 |

Why each ranks where it does:

**1. FM-SO-01 — Abusive request pattern at the edge (candles flood) and over-tight mitigation.** This is the only top-5 row that is both observed in the last 30 days and caused by our own mitigation. The 10-27 flood took indexerd into an OOM loop; the emergency per-IP rule then blocked 252 real IPs for about 19 h with no alert, because one terminal legitimately sends about 2,000 candle requests a minute. It scores high on blast radius (all users at the edge plus the indexer behind it) and low on detectability (the false-positive block had no canary). It is not fixed structurally: #4049 sheds at the origin, but edge configuration is not in the repo, per-client fairness does not exist, and the same request mix would hit a second chain's pages.

**2. FM-RM-09 — Redis unauthenticated in a flat network.** Ranked first because three properties multiply: the target is every money-adjacent control plane (botcmd, auth:revoked, swap:idem, leader locks), the blast radius is the whole platform, and nothing detects use of it. Redis has the `default` user with no password, no clients are named, command frames are unsigned, and there are zero NetworkPolicies, so any pod in the flat cluster, including staging, can publish a bot command. It has not been exploited as far as anyone can tell, but 'as far as anyone can tell' is the problem: with no auth there is no audit trail. The security audit already lists it as a P0; this matrix's contribution is that it also defeats FM-RM-02 and FM-BX-15 defences that depend on Redis state being trustworthy.

**3. FM-BX-02 — Buy double-execution after blockhash expiry (EX-02).** A live bot can spend a buy size twice. The mechanism is verified in code: a status-read failure (HTTP error, 429, parse failure) is mapped to NotFound, and the buy re-sign loop treats NotFound as proof the first transaction did not land. Frequency is Unknown, but the precondition is exactly what Helius credit exhaustion produces (FM-IN-09 is firing: 7.9 days to exhaustion). There is no counter for why a NotFound happened, so the first sign of an occurrence is a user or a wallet balance. Invariant I1 and I7 are both violated. The fix is design-small (return Unknown, block re-sign) and testable off prod.

**4. FM-SO-03 — Secret leakage through a shared 89-key Secret and env inlining.** Seven Deployments, including the public-facing ws-server and st-ai, mount one 89-key Secret that includes the treasury seed, keystore master key and Privy secret. A code-execution bug in any of them is a custody compromise, and staging is reported to hold equal values. Likelihood is plausible rather than observed; detectability is poor because nothing watches secret reads. Blast radius is every user's funds. The security audit's P0 list already places secret separation first; the matrix ranks it high because it silently multiplies the impact of every other row that gives an attacker code execution (FM-WS-07, FM-SO-07).

**5. FM-BX-08 — Persist-after-land failure (EX-08).** A swap lands on chain and the database write fails. The persist is three auto-commit statements, a failed persist leaves a RAM-only position and a committed-pending wallet reservation, and nothing rebuilds it after restart. The 17:48Z burst was paper only (62 lines, all paper=true), which is why the severity of the page was overstated, but the code path is shared with live and the same pool collapse would give the same state. Invariants I2 and I12 do not hold today. The live count over 7 days is Unknown because the Loki query timed out.

**6. FM-PS-01 — ClickHouse disk full (wallet_tracker burst, 3 days to full).** The only top-5 row with a clock on it. ClickHouse local disk was 564 GB used and 445 GB free at 18:15Z on 10-29 and grew about 150 GB/day because wallet_tracker import jobs write 631 GiB/day into a database that is not tiered. At 100 % the failure is a deadlock, not just a refusal: every cleanup path needs a 1 MiB reserve first. The platform's detection for this is partial (the MCP read-only role cannot see wallet_tracker, 23 % of bytes), and the recovery recipe is a race against the live writer. Consequence chain: writer queue fill, drop with frontier note, gaps, and healers that write only into the same full store.

**7. FM-PS-09 — Postgres pool exhaustion (176-254 client conns over 20 server conns).** The pool arithmetic does not close: 176 client connections (254 at HPA maximum) share 20 PgBouncer server connections, with a 5 s acquire timeout and no per-service budget. The 17:10-17:52Z incident is the observed instance: one position-card recompute statement returned up to 99,786 rows, ran up to the 120 s statement timeout and held on average 5.4 of 36 pooled connections, while auth does two uncached reads per request. It scores high because money routes (swap prepare, orders) fail at the auth step and bot persistence shares the pool. Detection is partial: DbPoolSaturated fires but there is no per-pod idle==0 alert and the observation role is blind to application sessions.

**8. FM-RM-02 — swap:idem fails open on Redis error -> duplicate swap.** Duplicate-swap protection switches off exactly when Redis is full, which is the state Redis has been in three times in 18 days (9.12 M -OOM replies served since the last restart). swap_idempotency::claim treats a Redis error as success, the key is optional on manual swaps, and the claim is lost on restart. The scenario needs a client retry inside a full or restarting Redis window, so likelihood is plausible, but nothing records a fail-open claim, so even a past occurrence would be invisible. Blast is any manual swap user; the loss is money.

**9. FM-PS-10 — Postgres restart with cold cache.** Postgres restarted at 14:54:14Z on 10-29 for an unknown reason and then read 653 GiB from storage in three hours against a 27 GB database. The pool-timeout burst fell inside the cold-cache window, so a restart is a plausible amplifier of FM-PS-09, but the causal link is Inferred by timing. It is ranked here because the restart is observed, the cause is unknown, and there is no restart alert or cache-warm procedure. Supabase manages the instance, which limits what can be changed.

**10. FM-SO-04 — Over-privileged identities (CI cluster-admin, operator agents).** Cluster-admin CI credentials, agent permission rules that pre-approve cluster-admin kubectl, an old admin certificate and an under-demoted SOPS service principal give any single compromise a path to the whole platform, including production secrets. Nothing alerts on use of those identities. Likelihood is plausible; the matrix puts it above many observed incidents because detectability is close to zero and the blast radius is everything. It also quietly undermines the safety of every drill proposed in this document (FM-SO-06).

**11. FM-SO-06 — No network isolation (no NetworkPolicies, staging beside prod).** There are no NetworkPolicies and no Ingress objects; staging, prod and observability share one flat network, the same control plane and the same Prometheus. This converts every single-pod compromise and every staging mistake into a prod-reachable event (the ft-1 tee pointing at a prod pod IP, F-013, is an instance). It is also the reason several 'validate in staging' strategies in this document need the lab cluster instead (PA-12-05). Cheap to fix in design, high in effect.

**12. FM-SO-14 — Supabase Data API / anon exposure unknown.** Whether the Supabase Data API and anon key expose tables is Unknown, which is why this is Hypothetical; it is ranked on the security audit's P0 list and the downside (direct reads of user data) with zero detectability. It cannot be confirmed read-only from the cluster; an owner-run check is required.

**13. FM-RM-01 — Redis memory exhaustion (noeviction) with mirror as the only growth.** Redis is the platform's most coupled failure. At 85 % of maxmemory with +0.34 GB/day and noeviction, a full instance refuses writes for the idempotency guard, the per-user event script, the tombstone, botcmd XADD and snapshot flush, and refuses SUBSCRIBE (seen 10-12). It is detected (RedisOOMRejections, memory gauge) which is why it is not first, but detection did not prevent three full events in 18 days, and the cleanup path deadlocks (a failed flush skips HDEL). A live manual raise to 3800mb/6656Mi bought days, not a fix.

**14. FM-SO-05 — Publicly exposed admin surfaces without source ranges.** Four public LoadBalancers (Grafana, GlitchTip, Chatwoot web, st-support-public) have no source ranges and sit behind HTTP-only origins with Cloudflare Flexible SSL. Observed, not hypothetical, as a configuration; exploitation is not observed. These are the services holding incident data and user support content. Detectability is low because no alert covers scans or logins to them.

**15. FM-WS-04 — Lost frames on classes with no counter; useq gap accepted.** Five frame classes (marks_patch, dev_tokens, callout, terminal_trade, status/refresh) carry no counter, Redis pub/sub has no replay, and the client accepts useq gaps. A loss anywhere before the ws pod is invisible to client, server and canary (the canary only checks sequenced classes). The consequence is a wrong UI state with no error, which for a trading terminal is a correctness problem, not only latency. The detection score is low because the only signal, RealtimeRoomFramesUnsequenced, counts frames of the class rather than loss.

**16. FM-IN-12 — Processed-commitment phantoms reach live consumers.** The fix for phantom trades (F-001) is a downstream gate at the ClickHouse writer. The same processed-commitment trades still reach cards, WS fan-out and bot signals, so a trade that never finalised can open a paper (and in principle live) position (F-003). The extent of live_retract is unverified. It matters more for a second chain, where soft-feed rollbacks create the same class. Detection is partial: T7 recounts skipped slots hourly but there is no counter of phantoms that reached a bot.

**17. FM-IX-02 — Read-runtime task accumulation (46k-102k tasks before OOM).** The read runtime has one worker and nothing bounds in-flight read tasks globally; four pods reached 46k-102k alive tasks before OOMKill on 10-27. #4049 bounds candle pages only, so any other read shape reproduces the pattern. Detection exists as a metric but not as an alert. It sits in the top 20 because it turns any burst into a full-indexer outage (FM-IX-01) whose blast radius is every user and bot.

**18. FM-IX-06 — Hot-token burst / HOL blocking stalls the gRPC read.** A full lane queue blocks the single receive task, which stalls all lanes and the socket. It is lossless but converts a local overload into a global ingest-lag event: p99 ingest lag was 117-296 s on 10-27/28, and saturation events were 73 k in the 6 h to 18:01Z on 10-29. The trigger so far has been catch-up after restarts, not hot tokens. Stale prices feed bot decisions (I5). No per-mint or per-lane hot-key metric exists, so attribution is manual.

**19. FM-IX-12 — CH_* schema knob flip forces a 4-5 min no-writer window.** Any of about 30 CH_* knobs in the manifest changes the DDL identity, aborts the shadow cutover and leaves a 4-5 minute window with no ClickHouse writer and no SOL/USD publisher, which st-api reads, so /price/sol returns 5xx, canary mints go stale and ws readiness flaps. It was observed 10-28 (freeze 268.8 s). It is cheap to cause by accident, and the resulting pages look like four separate incidents. The mitigation today is operator discipline.

**20. FM-PS-14 — st-api position-card recompute and tuner scan saturate the pool.** The position-card recompute and the per-bot tuner scan are the workload that triggers FM-PS-09 in practice. They run when TRACKED_TRADE_DB_WRITES=0, i.e. on data nothing uses. Ranked separately because it is the concrete, fixable root of the observed incident and because bounding it removes most of the pool pressure at low cost.

Rows that the formula places below the cut but that a reader should not skip: FM-IX-01 (indexerd OOM; observed, P0, but well detected so it scores 7.2), FM-PS-02 (no ClickHouse backup; P0, rare, score 9.6 — it is low only because likelihood is 'rare'; the cost if it happens is the whole history, D6), FM-BX-15 (second botd replica; P0, rare, undetectable, 10.8), FM-IN-13 (EVM reorg; P1, only exists after a second chain is added).

### 3. The matrix, by block

Each row lists ten fields in the order of the brief. Sev/likelihood/status/score appear on the heading line. Source IDs are on the last line of each row. Short rows for bots/execution (FM-BX-nn) point to the full analysis in document 09 and restate only the fields needed to rank them.

#### 1. Ingestion and parsing

##### FM-IN-01 · Mid-life stream reconnect rejoins at live edge (no replay)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 9.0 (rank 35)*
- **Preconditions and mechanism:** gRPC stream drops (Helius restart, network, idle timeout). Prod has ST_RESUME_FROM_SLOT=0; a from_slot replay happens only if the boot obtained a handover/frontier anchor, otherwise the resubscribe starts at the live edge and only RPC healers (gap_heal, gap_queue, chain_catchup) cover the band.
- **Symptoms:** Short hole in live cards, WS tape and bot signals for the band; ClickHouse later gets the rows from RPC healers; ingest_breaks rows open for days.
- **Detection today / missing telemetry:** stream_enabled a/b/t, HeliusStreamASilent, resume_subscribes counter, ingest_breaks. Missing: a per-reconnect 'slots uncovered live' number and a live-consumer (cards/signals) loss metric.
- **Blast radius:** All users of live cards and WS; all paper and live bots (signals); ClickHouse is eventually repaired. Solana only.
- **Data-loss / correctness (invariant):** D1 (stored once) holds eventually for CH only; D3 (live frame reaches browser) broken; I5 (stale signals) irrelevant, but a missed exit signal is possible.
- **Recovery today:** Healers refill ClickHouse from RPC; live-registry state is not repaired for the band (PA-02-01).
- **Existing mitigation:** gap_heal / chain_catchup / gap_queue / restart_gap healers; F-012 frontier resume (crashes) and handover resume (deploys) fixed in prod; watchdog (F-061).
- **Proposed mitigation (design level):** Make from_slot replay unconditional with a persisted frontier anchor; run the live registry fold from the same replay so cards/signals are not skipped; emit slots-uncovered-live per reconnect.
- **Safe validation:** Staging tee replay: kill the staging stream mid-run and compare registry cards with ClickHouse for the band (staging NEVER connects to Helius: use the tee). Read-only: sum resume_subscribes vs restart_gap rows over 7 d.
- **Sources:** PA-02-01, F-012, F-043, F-053, F-061

##### FM-IN-02 · Silent stall: socket open, no data (or only pings)
*P1 · plausible · Inferred [Inferred] · blast 3 · detectability 0.7 · score 5.4 (rank 69)*
- **Preconditions and mechanism:** Provider keeps TCP/HTTP2 alive but sends no transactions (upstream node stuck). The code checks data arrival only; ping/pong liveness is not checked (PA-02-12). Stream-A watchdog (15 s) exists; streams B/T/slot-status have alert-only detection.
- **Symptoms:** Frames/s falls to 0 while connection gauge stays up; prices stale; canary mints stale; ClickHouse watermark lags.
- **Detection today / missing telemetry:** HeliusStreamASilent, HeliusStreamBSilent, CanaryMintsStale, watermark_slots_behind. Missing: auto-resubscribe for B/T/slot-status (F-061 residual), ping-level liveness.
- **Blast radius:** Everything downstream on the affected stream; if slot-status stalls, the confirmed gate stops releasing rows (see FM-IN-14).
- **Data-loss / correctness (invariant):** D1 (no loss once healers run); I5 for bots (decisions on stale price).
- **Recovery today:** Stream A: watchdog resubscribes; B alert-only: human.
- **Existing mitigation:** F-061 (A watchdog 15 s on by default), F-062/F-065 per-stream silent alerts, F-024 lag split.
- **Proposed mitigation (design level):** Auto-resubscribe on B/T/slot-status; add HTTP/2 keepalive ping check; stall drill each quarter.
- **Safe validation:** Staging: block the tee/stream at the network layer on the lab cluster for 60 s and verify detection and recovery time. Prod read-only: 7-day history of watchdog fires.
- **Sources:** PA-02-12, F-061, F-062, F-065

##### FM-IN-03 · Reconnect / resubscribe churn (stream A re-subscribed every ~2 s)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 49)*
- **Preconditions and mechanism:** The account filter is full-replacement and rewritten on every tracked-wallet / pool change; F-016 measured ~43k resubscribes/day (1,067/h on 10-23). A failed filter write is counted but not self-healed (PA-02-10).
- **Symptoms:** Provider credit churn, small per-resubscribe gaps (F-017 found none in T5), stale filter after a failed write until the next change.
- **Detection today / missing telemetry:** note_filter_update_write_failed counter; LaserStreamBytesSpike alert. Missing: alert on stale-filter age; per-resubscribe frame gap.
- **Blast radius:** All stream-A consumers; cost (Helius credits).
- **Data-loss / correctness (invariant):** D1: no loss measured (F-017 DONE); stale filter silently drops new wallets/pools (missing trades for those).
- **Recovery today:** Next filter change rewrites the set.
- **Existing mitigation:** Filter-write failure counter; design options A/B/C in TRE-5289 (F-016).
- **Proposed mitigation (design level):** Diff-based filter updates or fixed superset filter with local post-filter; self-heal retry with age alert.
- **Safe validation:** Staging tee: replay a recorded burst of filter writes and count frame gaps; prod read-only: count note_filter_update_write_failed over 30 d.
- **Sources:** F-016, F-017, PA-02-10, PA-02-11

##### FM-IN-04 · Duplicate events (replay overlap, healer + live double delivery)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 9.0 (rank 36)*
- **Preconditions and mechanism:** No insert-time dedup on the live lane and none in the registry; from_slot replay and healers deliberately overlap the live band; vendor docs conflict on at-least-once vs exactly-once (PA-02-04, PA-02-06). 13 settled days of pulse.trades hold duplicate keys (frozen on cold tier).
- **Symptoms:** SettledDaysHoldDuplicateKeys alert; inflated additive MVs for those days; 24,142 duplicate counter updates refused in 7 d (PA-03-14).
- **Detection today / missing telemetry:** SettledDaysHoldDuplicateKeys (critical, no pager), dedup-probe failures (0 in 7 d). Missing: per-boundary duplicate-rate counter on the live lane (doc 13).
- **Blast radius:** Historic aggregates for 07-31..08-13 only (old data); live lane has no evidence of new duplicates in 7 d.
- **Data-loss / correctness (invariant):** D2 (rollup identity) broken for the 13 days; F-039 Trade frames and bot signals emitted unconditionally.
- **Recovery today:** Owner-run dedup repair not applied; ReplacingMergeTree merges cannot run on frozen cold partitions.
- **Existing mitigation:** Probe + refusal counters on the registry counters path; TRE-4220 committed probe.
- **Proposed mitigation (design level):** Stable event id (chain, tx ref, position) enforced at the ClickHouse writer and the registry; run repair per data-integrity-dedup-repair.md.
- **Safe validation:** Read-only: re-run the 1-hour physical-vs-distinct sample on three recent days (expected 0 excess); staging replay of a handover band counting dup keys.
- **Sources:** PA-02-04, PA-02-06, PA-04-02, PA-07-07, PA-03-14, F-039

##### FM-IN-05 · Missing events: stream-reset holes and provider omissions
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 60)*
- **Preconditions and mechanism:** Helius 'deployment restart' resets leave whole-slot holes (F-068); expected_lost, phantom_finalized, recount_delta, slot_missing_rows breaks have no close path (PA-02-08); gap_queue 17,296 open and slot_missing_rows 150,439 (PA-03-18).
- **Symptoms:** Open ingest_breaks rows for 30-50 days; cards with partial history; candles_1m 92.7-96.5 % of mint_daily (PA-04-03).
- **Detection today / missing telemetry:** ingest_breaks gauges, J1 slot audit, T17 live-loss measure. Missing: closing semantics (F-008 only fixed for restart_gap/gap_queue) so the gauge cannot be read as 'still broken'.
- **Blast radius:** Per-mint history and analytics for affected slots; no live-money effect.
- **Data-loss / correctness (invariant):** D1 stored-once/never-lost for the open ranges; D2 for candles.
- **Recovery today:** Gap queue and backfill_scan heal what they can (7 stream_reset holes resolved 09-26..10-02).
- **Existing mitigation:** gap_queue, loss floors, T7/T17 measures, #2755 absorb.
- **Proposed mitigation (design level):** Close-path for every break kind with an explicit 'provider omission' terminal state; doc 13 reconciliation per boundary.
- **Safe validation:** Read-only: ClickHouse ingest_breaks 7-day group by kind/status; sample 20 open ranges against an RPC getBlock to classify omission vs our loss.
- **Sources:** F-008, F-068, PA-02-08, PA-03-18, PA-04-03

##### FM-IN-06 · Out-of-order / delayed events
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.6 · score 2.4 (rank 94)*
- **Preconditions and mechanism:** Multi-mint (router) and no-mint txs are pinned to lane 0 while single-mint txs go to lane fnv(mint)%4, so the same mint's fills can be applied out of order across lanes (F-020). Out-of-order fills rose to 1.2e-4 (17,759 of 152.4 M in 7 d), including 3.8 k on single-mint routes that hash routing should preclude (cause Hypothesis).
- **Symptoms:** Card price/volume computed from an older fill; counters corrected later by reconcile; rare wrong last-price on cards.
- **Detection today / missing telemetry:** registry_out_of_order_fills_total. Missing: per-lane ordering test; cause of single-mint out-of-order.
- **Blast radius:** Individual tokens; small fraction of fills.
- **Data-loss / correctness (invariant):** Per-mint ordering invariant (new D8: fills for one mint are applied in on-chain order) is violated at 1.2e-4.
- **Recovery today:** Daily reconcile and candle repair correct history; live card may stay off until next fill.
- **Existing mitigation:** Slot/event_index ordering in storage; reconcile (issue 1).
- **Proposed mitigation (design level):** Route multi-mint txs by all their mints or serialise per mint via a keyed actor; measure single-mint out-of-order cause first.
- **Safe validation:** Read-only: log sample of out-of-order cases with lane ids; staging replay with lane-count 1 vs 4 and diff final cards.
- **Sources:** F-020, PA-03-15, PA-03-01

##### FM-IN-07 · Malformed payload / undecodable transaction
*P3 · plausible · Confirmed [Verified] · blast 1 · detectability 0.8 · score 0.4 (rank 101)*
- **Preconditions and mechanism:** gRPC protobuf Err ends the run and forces reconnect (run_stream_once); a tx that parses at gRPC but not at venue parsers is counted, not dropped (programs_undecoded 1,439 inserts/day). A parser panic kills its lane and the supervisor re-raises (laser.rs:5120-5140).
- **Symptoms:** Reconnect on protobuf error; programs_undecoded growth; WARN lines.
- **Detection today / missing telemetry:** programs_undecoded table, decode funnel (stages not additive: PA-05-06), process restart counters. Missing: 'rejected with reason' per parser (doc 13).
- **Blast radius:** Single stream or the process (panic path, see FM-IX-08).
- **Data-loss / correctness (invariant):** D1 for undecodable txs: recorded, not lost, but not parsed.
- **Recovery today:** Automatic reconnect; undecoded programs retried by repair jobs (state machine runs as ALTER UPDATE, PA-07-14).
- **Existing mitigation:** Counted not silently dropped; quarantine for implausible quote legs.
- **Proposed mitigation (design level):** Per-parser reject-reason counters; fuzz corpus from prod undecoded txs run in CI.
- **Safe validation:** Offline fuzz of parsers on staging with archived txs (no prod touch). Read-only: programs_undecoded 7-day shape.
- **Sources:** PA-02 §3, PA-03 §2, PA-05-06, PA-07-14

##### FM-IN-08 · Venue program upgrade / IDL or schema change
*P1 · plausible · Inferred [Inferred] · blast 2 · detectability 0.5 · score 6.0 (rank 59)*
- **Preconditions and mechanism:** A venue (pump.fun, PumpSwap, Meteora DAMM/DLMM, Raydium) changes instruction layout or adds an event; parsers return empty (96.7 % of parser calls already find nothing, F-022) so the loss looks like normal traffic. F-018 showed DLMM and DAMM v1 storing zero trades for weeks while 12.6 M tx/day were delivered.
- **Symptoms:** A venue's trade count falls to ~0 while delivered tx stay high; graduated tokens lose post-graduation trades (F-066 class).
- **Detection today / missing telemetry:** venue-idl-watch (st#3288 RSS), per-venue stored-trades alerts (some). Missing: delivered-vs-parsed ratio per program id alert.
- **Blast radius:** All tokens on the venue; whole product sections (board, holders) for that venue.
- **Data-loss / correctness (invariant):** D1 broken silently for the venue until noticed.
- **Recovery today:** Manual parser fix; healers backfill from RPC after the fix (hole is recoverable while RPC history exists).
- **Existing mitigation:** venue-idl-watch, 'Venue upgrade early signals' ConfigMap process (memory), F-066 graduation fix.
- **Proposed mitigation (design level):** Alert on per-program parsed/delivered ratio drop; synthetic canary tx per venue.
- **Safe validation:** Replay recorded txs of a venue through a parser built from the new IDL in CI; read-only: per-venue parsed vs delivered ratio over 30 d.
- **Sources:** F-018, F-022, F-066, memory: venue-upgrade-early-signals, pump-idl-rss-feed

##### FM-IN-09 · Provider rate limit / credit exhaustion
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.6 · score 10.8 (rank 24)*
- **Preconditions and mechanism:** Helius cycle at 65 % of credits at 49 % of the cycle; RPC is 83 % of credits (108.3 M of 130.0 M) at 37 req/s, driven by cohort_backfill, st-api, wt_walk, holder_book, transfers_backfill; 7.9 days to exhaustion at 10-29. Healers, confirm-status reads (EX-02) and st-api all draw on one key.
- **Symptoms:** 429s from RPC; healers stall; status reads fail and are mapped to NotFound (the EX-02 double-buy path); alerts RpcCreditBurnRateCeiling and HeliusCreditsProjectedExhaustion firing.
- **Detection today / missing telemetry:** RpcCreditBurnRateCeiling, HeliusCreditsProjectedExhaustion, helius_usage. Missing: per-lane hard budgets, priority reservation for money-path reads.
- **Blast radius:** Gap healers, all RPC-backed features, bot confirmations, tx building; possibly stream-A if the plan tier is exceeded.
- **Data-loss / correctness (invariant):** I1/I7 (double execution on ambiguous status), D1 (healers cannot refill).
- **Recovery today:** Wait for new cycle, or buy credits.
- **Existing mitigation:** Lane counters, burn-rate alerts, 3M/day ceiling alert.
- **Proposed mitigation (design level):** Separate keys/budgets per class (money reads, healers, background), shed background first; make status read failure return Unknown.
- **Safe validation:** Read-only: helius_usage by lane; staging chaos on the lab cluster with a stub RPC returning 429 for a lane.
- **Sources:** PA-02-05, PA-05-19, PA-10-07, EX-11

##### FM-IN-10 · Partial provider failure: B, T, slot-status, gap_heal and wallet tracker have no fallback
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.6 · score 7.2 (rank 47)*
- **Preconditions and mechanism:** Failover to an ams region exists for stream A only, same vendor and key. Streams B, T, slot-status, gap_heal and the wallet tracker have none; failover has never fired in prod (stream_provider_failovers_total empty).
- **Symptoms:** Partial blindness: e.g. wallet-tracked fills or slot-status lost while main trades flow; gate releases stall (FM-IN-14).
- **Detection today / missing telemetry:** Per-stream silent alerts. Missing: failover drills, second-vendor health.
- **Blast radius:** Features dependent on that stream; platform-wide if the vendor itself is down.
- **Data-loss / correctness (invariant):** D1 for the affected streams during the outage.
- **Recovery today:** None automatic; vendor recovery.
- **Existing mitigation:** Stream-A region failover (code), manual DR.
- **Proposed mitigation (design level):** Second vendor path for stream A and slot-status; quarterly failover drill on staging with the tee.
- **Safe validation:** Staging chaos: sever the primary endpoint with a fault proxy and observe failover; never exercised in prod.
- **Sources:** PA-02-02, F-010

##### FM-IN-11 · Gap during failover / region switch
*P1 · rare · Inferred [Inferred] · blast 2 · detectability 0.4 · score 3.6 (rank 85)*
- **Preconditions and mechanism:** Primary and fallback are never connected simultaneously; the switch is a resubscribe at from_slot (if enabled) or the live edge (PA-02 §4). Vendor replay window is documented 24 h vs 48 h; code guard is 24 h (200,000 slots).
- **Symptoms:** Hole equal to detection time plus resubscribe if resume disabled; replay refused if beyond the window.
- **Detection today / missing telemetry:** stream_provider_failovers_total (never fired), ingest_breaks. Missing: measured failover RTO.
- **Blast radius:** Stream-A consumers.
- **Data-loss / correctness (invariant):** D1 for the gap, healed from RPC (costs credits).
- **Recovery today:** Healers.
- **Existing mitigation:** from_slot guard sized at 24 h.
- **Proposed mitigation (design level):** Overlap standby subscription for failover (dual-connect for a few seconds) and dedup by event id.
- **Safe validation:** Staging tee: simulate switch with from_slot on/off and diff stored slots.
- **Sources:** PA-02-01, PA-02-02, PA-02-06

##### FM-IN-12 · Processed-commitment phantoms reach live consumers
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 13.5 (rank 16)*
- **Preconditions and mechanism:** Stream A is at processed commitment; fork rows are filtered only at the ClickHouse writer by a confirmed gate (ST_SLOT_STATUS=1). Cards, WS fan-out and bot signals are not behind the gate (live_retract extent unverified). ~370 phantom trades/day before the gate (F-001).
- **Symptoms:** A trade that never finalised appears on cards/tape and can trigger a paper or live bot entry (F-003: paper bots opened on slot 449693763).
- **Detection today / missing telemetry:** T7 skipped-slot recount (0 rows/7 days post-gate), J7 recount (blind to skipped slots: F-006). Missing: phantom-reaching-bot counter.
- **Blast radius:** All users seeing live data; all bots using signals.
- **Data-loss / correctness (invariant):** I5 (stale/invalid signals), I2/I3 for a bot position opened on a phantom.
- **Recovery today:** live_retract frames for some consumers; ClickHouse never stores the phantom.
- **Existing mitigation:** Confirmation gate (TRE-6086) for storage; flagless since 10-16.
- **Proposed mitigation (design level):** Gate signals to bots on confirmed (or on N-slot depth) for entries; retract path for cards.
- **Safe validation:** Read-only: join bot_trades.slot against skipped slots (J7 SQL) for last 7 days; staging: inject a fork slot via tee replay.
- **Sources:** PA-02-03, F-001, F-002, F-003, F-006

##### FM-IN-13 · EVM reorg / finality change loses or duplicates logs
*P1 · plausible · Inferred [Inferred] · blast 2 · detectability 0.2 · score 9.6 (rank 31)*
- **Preconditions and mechanism:** ft-1 idempotency key (block_number, log_index) omits tx_hash; a reorg placing a different log at the same key means the canonical trade is never written. removed:true is ignored and block_hash dropped, so orphaned rows are never retracted. Safe depth 8 (0.8 s) has no measured basis; sequencer reorder history Unknown.
- **Symptoms:** Phantom trades after a soft-confirmation rollback; a canonical trade silently missing; holder balances drift.
- **Detection today / missing telemetry:** None today (no parent-hash/break histogram anywhere).
- **Blast radius:** The EVM chain only (Robinhood), but if sharing writers and sort keys, also the shared tables' integrity.
- **Data-loss / correctness (invariant):** D1 (stored once, never lost) and new D7 (chain-correct identity) for EVM rows.
- **Recovery today:** None.
- **Existing mitigation:** 8-block lag on the walker.
- **Proposed mitigation (design level):** Key = (chain, tx_hash, log_index, block_hash) with retract on removed; finality tiers T0/T1/T2 (doc 11 B5).
- **Safe validation:** ft-1 on the lab cluster: replay recorded reorg fixtures; read-only: parent-hash discontinuity histogram on a provider for 7 d.
- **Sources:** PA-11-05, PA-11-06, PA-11-11, PA-11-10

##### FM-IN-14 · Slot-status feed loss stalls or mis-gates ClickHouse rows
*P1 · rare · Hypothetical [Hypothesis] · blast 3 · detectability 0.5 · score 4.5 (rank 79)*
- **Preconditions and mechanism:** The ClickHouse writer holds rows until a slots-only feed says the slot is confirmed (confirmed_gate.rs). Slot-status has no fallback (PA-02-02). If it stalls the gate cannot release; the held-rows bound and release timeout were not traced.
- **Symptoms:** ClickHouse insert stops while live cards still update; ingest-to-CH lag grows; writer queue grows.
- **Detection today / missing telemetry:** writer queue fill (3.8 % peak), gate metrics (not verified). Missing: gate-held-rows gauge alert.
- **Blast radius:** All persisted history during the stall.
- **Data-loss / correctness (invariant):** D1 delayed; if the process then dies, the held rows are lost beyond the WAL (WAL scope not verified).
- **Recovery today:** Not traced.
- **Existing mitigation:** Slot-status watchdog (F-061 residual).
- **Proposed mitigation (design level):** Time-bounded release with 'unconfirmed' tag, or fallback to RPC getSlot confirmation; gauge+alert for held rows.
- **Safe validation:** Staging: block slot-status for 60 s and watch writer lag and released rows. Source check: confirmed_gate.rs release rules at d0dc05d9a.
- **Sources:** PA-02-03, PA-02-02, F-001

#### 2. Indexer

##### FM-IX-01 · Indexerd OOMKill (memory is the binding resource)
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.8 · score 7.2 (rank 43)*
- **Preconditions and mechanism:** Working set 14.6-19.9 GiB against a 20 GiB limit; live heap 9.1 GB vs 16.1 GB resident (RSS/live 1.77, glibc retention); 5 OOMKills in 7 d; one pod hit 20.39 GB on 10-27. Triggers: candle-page flood (10-27, fixed by #4049 + #4050), catch-up after restarts, overlap of two pods during handover.
- **Symptoms:** Pod killed, new pod boots 140-227 s, gap slots 78-163 in 7 of 24 handovers, 5,114 trade rows dropped (counted) in the 10-27 flood, SOL price and canary go dark.
- **Detection today / missing telemetry:** IndexerCgroupUsageHigh (firing), OOM restart count, ch_rows_total{dropped}. Missing: pre-OOM page (alert fires at >85 % sustained, not at headroom), per-structure memory attribution.
- **Blast radius:** Every user and bot (single replica): live data, SOL/USD price, signals; ClickHouse writes pause.
- **Data-loss / correctness (invariant):** D1 (rows dropped counted but lost until healers), D3; I5 for bots during the dark window.
- **Recovery today:** Restart + boot + healers; two OOM loops on 10-27 recovered after #4049/#4050.
- **Existing mitigation:** Candle-page semaphores (#4049), malloc_trim every 30 s (#4050), memory_budget evictor, WAL.
- **Proposed mitigation (design level):** Registry sharding by mint hash across pods; move registry:snapshot out of Redis; hard per-structure budgets with alert at 70 %.
- **Safe validation:** Read-only: 30-day memory.current vs limit; staging soak with replayed 72 h traffic via tee at 2x volume watching RSS/live ratio.
- **Sources:** PA-03-04, PA-05-03, PA-04-17, memory: indexerd-oom-flood-2026-10-27, st-indexerd-memory-two-layer-fix

##### FM-IX-02 · Read-runtime task accumulation (46k-102k tasks before OOM)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 13.5 (rank 17)*
- **Preconditions and mechanism:** The read runtime (1 worker) accumulated 46k-102k alive tasks on four pods before OOMKill; nothing bounds in-flight read tasks globally. #4049 adds semaphores for candle pages only.
- **Symptoms:** Memory climbs with request pile-up, then OOM; reads time out.
- **Detection today / missing telemetry:** tokio_runtime_alive_tasks{runtime=read}. Missing: alert, global in-flight cap for non-candle reads.
- **Blast radius:** Whole indexer pod.
- **Data-loss / correctness (invariant):** D3 and D1 via FM-IX-01.
- **Recovery today:** Restart.
- **Existing mitigation:** #4049 (candle pages only), CF rules.
- **Proposed mitigation (design level):** Global admission control on the read runtime with shed and a task-count alert.
- **Safe validation:** Staging load test with the candle flood fixture (to=constant) against a staging indexerd; read-only: 7-day task-count peaks.
- **Sources:** PA-03-05, memory: indexerd-oom-flood-2026-10-27

##### FM-IX-03 · Unbounded registry structures and maps
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 50)*
- **Preconditions and mechanism:** Five maps have no removal path (bc_pda_cache 611,584 entries, +100k/h; pool maps; uncarded_fill_slots); window ring capacity never shrunk; 73k trackers idle; room tasks 4,529 vs cap 2,256; 600k card budget.
- **Symptoms:** Slow monotonic growth, higher OOM frequency over weeks.
- **Detection today / missing telemetry:** side_map_entries gauge. Missing: growth-rate alert, window-ring size metric.
- **Blast radius:** Indexer pod.
- **Data-loss / correctness (invariant):** D1 via OOM.
- **Recovery today:** Restart clears.
- **Existing mitigation:** Budget evictor for cards only.
- **Proposed mitigation (design level):** TTL/size caps for every map plus growth alert.
- **Safe validation:** Read-only: side_map_entries 30-day slope.
- **Sources:** PA-03-10, PA-03-19, PA-03-20

##### FM-IX-04 · Lane 0 CPU starvation (single-thread ceiling)
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.5 · score 9.0 (rank 38)*
- **Preconditions and mechanism:** Lane 0 receives 43 % of updates (all multi-mint, no-mint, account, control frames) at 1.31 ms/update, ceiling ~760/s; 7-day peak 0.96 core. Current mean 261/s leaves 3x headroom; headroom is consumed by catch-up after restarts.
- **Symptoms:** Lane 0 queue (4096) fills; the receive task blocks; all lanes stall (FM-IX-06).
- **Detection today / missing telemetry:** Per-lane busy and queue gauges. Missing: lane-0 saturation alert before stall.
- **Blast radius:** All streams for all users.
- **Data-loss / correctness (invariant):** D3; D1 delayed.
- **Recovery today:** Clears when load falls; restart replays push it again.
- **Existing mitigation:** Per-lane queue 4096.
- **Proposed mitigation (design level):** Split multi-mint processing, work-stealing, or per-mint actors (doc 14).
- **Safe validation:** Staging tee at 2x rate with router-heavy mix; read-only: lane busy p99 over 7 d.
- **Sources:** PA-03-01, F-021, F-022

##### FM-IX-05 · Lock contention and whole-registry sweeps on ingest workers
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 61)*
- **Preconditions and mechanism:** Sync locks (DashMap shards, RwLock BTreeMaps, adoption_fence) on tokio workers; cold_card_prune, budget_evict, board_pages overlap 30 % of 96,117 slow (>=50 ms) handler calls; holder_book_evict up to 251 s per pass; recompute_all_cards clones 600k cards every 600 s in a no-await loop; board publisher p99 163 ms vs 100 ms window.
- **Symptoms:** Latency spikes (event loop lag), slow handler calls, board window overrun.
- **Detection today / missing telemetry:** stall_probe, periodic_job_seconds_max, board_window_seconds. Missing: alert on slow-handler share.
- **Blast radius:** All ingest lanes.
- **Data-loss / correctness (invariant):** D3 (late frames).
- **Recovery today:** Self-clears per pass.
- **Existing mitigation:** stall_probe visibility only.
- **Proposed mitigation (design level):** Move sweeps off ingest workers; incremental recompute.
- **Safe validation:** Read-only: slow handler overlap query; staging flamegraph under tee load.
- **Sources:** PA-03-07, PA-03-08, PA-03-17, F-023

##### FM-IX-06 · Hot-token burst / HOL blocking stalls the gRPC read
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 13.5 (rank 18)*
- **Preconditions and mechanism:** One recv task feeds all lanes through bounded queues (4096) with send().await; a full lane blocks the receive loop, so every lane and the socket stall. 59k saturation events and p99 ingest lag 117-296 s on 10-27/28 (catch-up after >=7 restarts, not organic); 73k in the 6 h to 18:01Z 10-29.
- **Symptoms:** Ingest lag p99 minutes; stale prices; CanaryMintsStale; provider-side backlog.
- **Detection today / missing telemetry:** queue_saturated_total, ingest lag p99. Missing: per-mint hot-key metric, lane attribution; saturation alert is not a page.
- **Blast radius:** All users and bots.
- **Data-loss / correctness (invariant):** D3; I5 (stale signals drive entries); I2 not affected.
- **Recovery today:** Drains when replay load ends.
- **Existing mitigation:** Backpressure is lossless (never drops); hash routing.
- **Proposed mitigation (design level):** Per-lane receive isolation, drop-oldest for non-money frames with explicit gap record, per-mint rate shed.
- **Safe validation:** Staging tee with a synthetic hot-mint fixture at 10x; compare lag. Read-only: minute-by-minute saturation vs handover logs.
- **Sources:** PA-03-02, PA-03-03, PA-02-09, F-025

##### FM-IX-07 · Mass token creation / launch burst
*P2 · rare · Inferred [Inferred] · blast 2 · detectability 0.4 · score 2.4 (rank 95)*
- **Preconditions and mechanism:** Each new mint adds a 15 KB card and a room if viewed; 10-100x burst (4-40 creates/s) adds adoption_fence shared holds and allocations. The memory evictor fires at the soft tier: 419,777 emergency vs 8,167 budget evictions in 7 d, so memory pressure is already the steady-state evictor.
- **Symptoms:** Eviction of live cards (users see missing tokens), heap growth, OOM risk.
- **Detection today / missing telemetry:** memory budget gauges. Missing: create-rate metric and alert; mislabelled 'emergency' (PA-03-06).
- **Blast radius:** Indexer cards; boards.
- **Data-loss / correctness (invariant):** D3 and card correctness after eviction (rebuild from CH, F-071 old mints cannot finish).
- **Recovery today:** Re-hydrate from rollups; old-mint rebuilds can fail.
- **Existing mitigation:** Budget evictor, cold prune.
- **Proposed mitigation (design level):** Admission control on card creation with priority classes; fix the evictor labels.
- **Safe validation:** Staging tee with a synthetic 20x create-rate fixture; no launch-burst event exists in the 7-day window to measure.
- **Sources:** PA-03-06, PA-03-07, PA-03-19, F-071

##### FM-IX-08 · Poison event repeatedly crashes processing
*P1 · rare · Hypothetical [Hypothesis] · blast 3 · detectability 0.6 · score 3.6 (rank 86)*
- **Preconditions and mechanism:** A panic in a lane handler kills the lane and the supervisor re-raises after joining (laser.rs:5120-5140). On restart the process resumes from the frontier/from_slot and re-reads the same band; a deterministic panic on one tx would loop. No poison quarantine was found in the traced path. No such incident is recorded.
- **Symptoms:** Crash loop with identical last-slot in logs; restart_gap rows repeat; botd/ws unaffected but data stops.
- **Detection today / missing telemetry:** Restart counters, CrashLoopBackOff alerts. Missing: panic-on-same-slot detector, skip-and-quarantine.
- **Blast radius:** Whole indexer.
- **Data-loss / correctness (invariant):** D1 frozen at the poison slot until fixed.
- **Recovery today:** Manual hot-fix or skip the slot by hand.
- **Existing mitigation:** Parsers return Result; panic path exists but unobserved.
- **Proposed mitigation (design level):** Catch_unwind per tx with quarantine table and counter; replay-from-slot skip list.
- **Safe validation:** Staging: inject a synthetic panicking fixture tx via tee replay in a test build; read-only: grep for panic logs in 30 d.
- **Sources:** PA-03 §2 (laser.rs:5120-5140), PA-02 §3

##### FM-IX-09 · Partial state update / inconsistent derived data
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 10.8 (rank 25)*
- **Preconditions and mechanism:** Writer overflow is drop plus frontier note, but room feeds and ATH have already applied the row; rooms repair via candle_revision. A crash between fold and flush loses <=5 s of buffered rows plus RAM-only derived state (rooms, trader books, counter overlay, live-retract). Candles K1: 5.26 M trades missing from candles_1m on 10-10; candles_1m is 92.7 % of mint_daily.
- **Symptoms:** Cards, candles, holder state and rollups disagree; RollupDriftFromMintDaily; blank charts.
- **Detection today / missing telemetry:** J9 integrity passes, RollupDriftFromMintDaily. Missing: continuous cross-store reconcile for room/RAM state; J9 floor 90 % will page on a legitimate state (PA-04-03).
- **Blast radius:** Charts and analytics for affected mints/days.
- **Data-loss / correctness (invariant):** D2 (rollup identity) broken for 1 closed day and drifting.
- **Recovery today:** Candle repair jobs (460-498 GB/day of mutations), daily reconcile.
- **Existing mitigation:** Persist frontier + boot-band filter, ST_RESUME_FROM_FRONTIER, durable WAL.
- **Proposed mitigation (design level):** Single write path with outbox semantics; reconcile with explicit tolerance per rollup.
- **Safe validation:** Read-only: candles_1m vs mint_daily per day for 30 d; staging kill -9 of indexerd mid-flush and diff.
- **Sources:** PA-03-16, PA-04-03, PA-04-09, PA-04-11, PA-07-08

##### FM-IX-10 · Duplicate processing after retry, restart or handover
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 51)*
- **Preconditions and mechanism:** Handover resume bands replay slots already processed by the old leader; the registry has no signature dedup; Trade frames and bot signals are emitted unconditionally (F-039); counters have an overlay and distrusted-card path (10-27 burst = restarts -> distrusted cards -> lifetime scans).
- **Symptoms:** Double counts on cards until reconcile; duplicate signals to bots.
- **Detection today / missing telemetry:** refused duplicate counter updates (24,142 in 7 d). Missing: duplicate Trade frame counter.
- **Blast radius:** Cards, WS tape, bot signals.
- **Data-loss / correctness (invariant):** D1/D2; I1 depends on bot-side dedup.
- **Recovery today:** Daily reconcile.
- **Existing mitigation:** R12 boot band, TRE-4220 committed probe, counter overlay (issue 1).
- **Proposed mitigation (design level):** Registry signature dedup keyed on event id.
- **Safe validation:** Staging handover replay with signal counting; read-only: duplicate counter trend.
- **Sources:** PA-03-14, F-039, F-041, memory: counters-exact-build

##### FM-IX-11 · Shutdown during in-flight work (deploy discard)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.6 · score 7.2 (rank 44)*
- **Preconditions and mechanism:** SIGTERM: lane queues drain for 3 s per lane (rest discarded, recorded as deploy_discard), writer drains with WAL, hard stop at 20 s zombie guard; drain (18 s) is 90 % of the guard; standby boot grew 141 -> 227 s; 24 handovers in 7 d (median freeze 5.6 s, 6 over 18 s, worst 269 s, 7 with gap_slots 78-163).
- **Symptoms:** Gap slots after deploy; freeze with no price/frames; deploy_discard break rows.
- **Detection today / missing telemetry:** Handover log lines, deploy_discard breaks. Missing: freeze-time SLO alert, discard counts per deploy in a dashboard.
- **Blast radius:** Everything fed by the indexer during the freeze.
- **Data-loss / correctness (invariant):** D1 delayed (healers), D3.
- **Recovery today:** Healers + resume band.
- **Existing mitigation:** Rolling handover with shadow cutover (F-011/F-055), WAL.
- **Proposed mitigation (design level):** Pre-warmed hot standby with state sync; shorter boot via snapshot.
- **Safe validation:** Read-only: handover log history; staging deploy rehearsal under tee load.
- **Sources:** PA-03-11, PA-03-13, F-011, F-043, F-055

##### FM-IX-12 · CH_* schema knob flip forces a 4-5 min no-writer window
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 13.5 (rank 19)*
- **Preconditions and mechanism:** A CH_* env flip changes the DDL identity so the cutover is aborted_schema; the new leader runs full DDL (+ relayout copy 265 s) with no writer and no sol_usd publisher; ~30 such knobs live in the manifest; occurred 10-28 11:14-11:21Z (freeze 268.8 s).
- **Symptoms:** st-api /price/sol 5xx, CanaryMintsStale critical, ws-server readiness 503 flaps, StApiErrors(pyth) pages.
- **Detection today / missing telemetry:** Alerts fire as side effects (confusing). Missing: pre-deploy check that classifies the change as schema-identity.
- **Blast radius:** SOL/USD price for all users; every bot that sizes by SOL price.
- **Data-loss / correctness (invariant):** D3; I5 (price staleness for sizing).
- **Recovery today:** Spool replays after DDL completes.
- **Existing mitigation:** Operator rule: pre-announce, low traffic (memory indexerd-knob-flip-handover-gap).
- **Proposed mitigation (design level):** Separate DDL identity from runtime knobs; publisher not co-located with writer.
- **Safe validation:** Staging rehearsal of a knob flip; read-only: list CH_* knobs from the manifest.
- **Sources:** PA-03-12, memory: indexerd-knob-flip-handover-gap

##### FM-IX-13 · Pulse/room broadcast receiver lag -> global resync
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.6 · score 4.8 (rank 72)*
- **Preconditions and mechanism:** pulse and room broadcast receivers lag daily (5.14 M events dropped in 7 d; 0.25 M in the last 24 h = 2.9/s); each lag sends a global resync to every browser.
- **Symptoms:** Terminals refetch everything; momentary load on API; RealtimeEventsDropped alert.
- **Detection today / missing telemetry:** RealtimeEventsDropped, rt_events_dropped. Missing: scoped resync cost metric.
- **Blast radius:** All connected browsers.
- **Data-loss / correctness (invariant):** D3 (repaired by coarse resync).
- **Recovery today:** Resync.
- **Existing mitigation:** Buffer 16,384; coalescing.
- **Proposed mitigation (design level):** Per-room lag scope, bigger buffer or per-consumer queues with scoped resync.
- **Safe validation:** Staging tee at 2x; read-only: dropped events per hour for 30 d.
- **Sources:** PA-04-08, PA-08-06

##### FM-IX-14 · Holder-walk backfill silently never runs (SQL syntax error)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.2 · score 7.2 (rank 45)*
- **Preconditions and mechanism:** Missing space in holder_walk/lanes.rs:490 ('OFFSET 0SETTINGS'); ClickHouse rejects the query every 5 min (288/day) since 10-12 (0219aa00a, in the deployed image). Unit test checks only contains('LIMIT 50 OFFSET 0').
- **Symptoms:** Holder backfill lane never obtains candidates; holder data for backfill-dependent tokens stays incomplete; 288 syntax errors/day in system.query_log.
- **Detection today / missing telemetry:** Only visible in ch query_log; not alerted. Missing: error-rate alert per background lane.
- **Blast radius:** Holder pages for backfill-dependent tokens.
- **Data-loss / correctness (invariant):** D2 (holder aggregates incomplete).
- **Recovery today:** None until fixed.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Fix the query; alert on any background lane with 0 successes for N hours; execute lane SQL in a test against a CH container.
- **Safe validation:** Read-only: query_log count of Code 62 syntax errors by query hash for 30 d.
- **Sources:** PA-04-01, PA-07-11

##### FM-IX-15 · Background jobs consume CH read and RPC budget (starve interactive)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 52)*
- **Preconditions and mechanism:** 65 % of CH read bytes (10.5 of 16.1 TiB/24 h) come from the indexer's own background lane (candle_backfill ~4.2 TiB/day-eq, tape_page 6.5 TiB/day-eq at 1.9 GiB per query); cohort_rederive cost 5.55 TiB in 11 h on 10-28; RPC credits dominated by background lanes.
- **Symptoms:** TOO_MANY_SIMULTANEOUS_QUERIES refusals (66 at 12:00Z today, 701 on 10-27 01:00Z), slow user reads.
- **Detection today / missing telemetry:** Query refusals visible in query_log only. Missing: per-lane CH budget dashboards and alerts.
- **Blast radius:** All CH readers.
- **Data-loss / correctness (invariant):** None directly; delays D2 repairs.
- **Recovery today:** Self-heals.
- **Existing mitigation:** Lane profiles exist but are not bound to users (PA-07-04).
- **Proposed mitigation (design level):** Bind lane profiles to users; hard per-lane concurrency caps.
- **Safe validation:** Read-only: refusals per user per hour 30 d.
- **Sources:** PA-04-07, PA-04-16, PA-07-04, PA-07-16

#### 3. Persistence (ClickHouse, Postgres, API pool)

##### FM-PS-01 · ClickHouse disk full (wallet_tracker burst, 3 days to full)
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 18.0 (rank 6)*
- **Preconditions and mechanism:** Local disk 564 GB used / 445 GB free at 18:15Z, +144-150 GB/day (wt_walker inserted 631 GiB into raw_tx in 24 h; merges removed 473.7 GB vs 122.7 GB new; wallet_tracker is not tiered). 100 % full is a deadlock: every DROP/TRUNCATE/TTL merge needs 1 MiB reserve first.
- **Symptoms:** INSERT errors Code 243, writer stall, indexer queue fill, then FM-IX-06 and gap -> heal into a store that cannot accept it.
- **Detection today / missing telemetry:** kubelet volume series; the MCP ch_query role cannot see wallet_tracker (23 % of bytes). Missing: disk-forecast alert tied to a page, per-database quota.
- **Blast radius:** Every user: all ClickHouse reads/writes; trades, candles, holders; bots do not use CH for decisions.
- **Data-loss / correctness (invariant):** D1 (writes refused), D2; WAL up to 48 GiB then drop.
- **Recovery today:** Manual recipe (delete detached parts, retry DROP PARTITION loop); disk expand P20->P30 online (10-28).
- **Existing mitigation:** Online PVC expand; old_parts_lifetime lever; disk alerts (not verified as paging).
- **Proposed mitigation (design level):** Per-database policy (tier or TTL for wallet_tracker), throttle wbf-import, quota alert at 70 %, second volume; cap walker re-insert.
- **Safe validation:** Staging full-disk drill (documented recipe) on the lab cluster; read-only: parts by disk/database every day.
- **Sources:** PA-07-02, PA-01-07, PA-05-10, memory: ch-full-disk-deadlock-and-old-parts-lever, clickhouse-p20-disk-expand

##### FM-PS-02 · ClickHouse has no backup and no replica (node/disk loss)
*P0 · rare · Confirmed [Verified] · blast 3 · detectability 0.2 · score 9.6 (rank 30)*
- **Preconditions and mechanism:** One pod, one container, 1 TiB disk (491 GiB local, 409 GiB Azure Blob cold tier), no CronJob, system.backups empty, no Replicated* tables; backup manifests exist in clickhouse.yaml but are not deployed; PDB blocks drains (disruptionsAllowed 0); node chpoole4 is single.
- **Symptoms:** Total loss of history on disk corruption/node loss; long outage on node failure (reschedule + attach + start of 2.35 B-row trades).
- **Detection today / missing telemetry:** None (no restore test; RPO/RTO undefined: security VND-004).
- **Blast radius:** Entire platform history; live paths degrade.
- **Data-loss / correctness (invariant):** D6 (new: any store can be rebuilt from backup or replay). Violated. Replay from chain is bounded by RPC cost.
- **Recovery today:** Rebuild from chain via healers: weeks, enormous credits, and incomplete for wallet_tracker.
- **Existing mitigation:** Cold tier on Blob (data durable there for tiered parts only).
- **Proposed mitigation (design level):** Backup to Blob with restore test; replica or at least object-tier of all databases; DR runbook.
- **Safe validation:** Restore drill on the lab cluster from a Blob copy; read-only: confirm system.backups/replicas empty.
- **Sources:** PA-07-01, PA-01-09, PA-01-02, security-audit VND-004

##### FM-PS-03 · Writer stall / delayed writes / restart recovery
*P1 · plausible · Inferred [Inferred] · blast 3 · detectability 0.5 · score 9.0 (rank 39)*
- **Preconditions and mechanism:** Writer queue peak 3.8 % of 100,000 in 7 d, one flush error; behaviour with a stalled ClickHouse was never exercised. Crash between fold and flush loses <=5 s (~1,000 rows) plus RAM-only state; WAL held 1 record. Under FM-PS-01 the queue fills then drops rows (counted).
- **Symptoms:** Event-to-CH latency grows from p99 10 s; spool/WAL grows; trades dropped counted.
- **Detection today / missing telemetry:** CH writer gauges, ch_rows_total{dropped}. Missing: alert on WAL age/size; stall drill result.
- **Blast radius:** Persistence for all chains.
- **Data-loss / correctness (invariant):** D1.
- **Recovery today:** WAL replay on next boot; healers.
- **Existing mitigation:** Durable WAL (48 GiB cap), batching.
- **Proposed mitigation (design level):** Disk-aware backpressure policy; stall drill in staging.
- **Safe validation:** Staging: block CH writes for 5 min under tee load; measure queue, WAL, drops, recovery.
- **Sources:** PA-04-09, PA-04-10, PA-05-02

##### FM-PS-04 · Merge backlog and part explosion (write amplification)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 53)*
- **Preconditions and mechanism:** One trades flush fires 16 MVs, mints ~17 parts, 4.8 MV rows per trade (trades_marks 15.3); ~22.8 k new parts/hour; background write is 8.3x new data (merge 1,030 + mutate 498 GB vs new 184 GB/24 h); 11,033 active parts; transfers_v2 4,145 parts / 921 partitions; candle repair mutations 460-498 GB/day.
- **Symptoms:** Too-many-parts risk, merge lag, disk growth, read slowdown.
- **Detection today / missing telemetry:** part_log/query_log (7-day retention only). Missing: parts-per-partition alert, merge backlog gauge in Grafana, 30-day history.
- **Blast radius:** All CH users.
- **Data-loss / correctness (invariant):** None directly; amplifies FM-PS-01.
- **Recovery today:** Merges catch up.
- **Existing mitigation:** Small-table batching (TRE-4218, incomplete).
- **Proposed mitigation (design level):** MV consolidation, async insert, partitioning review.
- **Safe validation:** Read-only: parts per partition and merge queue, 7-day series.
- **Sources:** PA-04-13, PA-07-13, PA-07-14, PA-07-24, PA-04-04, PA-07-25

##### FM-PS-05 · ClickHouse concurrency cap shared by writers, interactive, background and AI
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 54)*
- **Preconditions and mechanism:** One 'trenchers' user (profile default, 56 slots) for all traffic; lane profiles st_interactive/st_background exist but are unbound; refusals 66 at 12:00Z, 701 on 10-27.
- **Symptoms:** TOO_MANY_SIMULTANEOUS_QUERIES on user reads or inserts.
- **Detection today / missing telemetry:** query_log only. Missing: refusal alert.
- **Blast radius:** All CH consumers.
- **Data-loss / correctness (invariant):** D1 if inserts are refused (writer retry).
- **Recovery today:** Retry.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Per-class users with caps.
- **Safe validation:** Read-only: refusals by user/shape 30 d.
- **Sources:** PA-07-04

##### FM-PS-06 · ClickHouse OOM after deploy burst
*P1 · rare · Confirmed [Verified] · blast 3 · detectability 0.6 · score 3.6 (rank 87)*
- **Preconditions and mechanism:** 10-16: after deploy, reconnect burst of candle reads took memory 9.8 -> 19.9 GiB, cap hit, kernel OOM at 24 Gi (jemalloc resident ~5 GiB above allocated). Live sizing differs from main's manifest (24 Gi vs 48 Gi).
- **Symptoms:** clickhouse-0 restart; writer stall; read errors.
- **Detection today / missing telemetry:** OOMKilled restart count. Missing: pre-OOM memory alert on tracked vs limit.
- **Blast radius:** All users.
- **Data-loss / correctness (invariant):** D1 delayed.
- **Recovery today:** Restart; WAL.
- **Existing mitigation:** Read semaphores #4049; 20e9 cap.
- **Proposed mitigation (design level):** Right-size the node; per-query memory limits; shed reads during deploy window.
- **Safe validation:** Staging replay of a post-deploy candle-read burst on the lab ClickHouse.
- **Sources:** PA-07-12, PA-01-02, memory: ch-oom-deploy-burst-2026-10-16

##### FM-PS-07 · Duplicate keys on frozen cold-tier partitions; inflated additive MVs
*P1 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.7 · score 2.7 (rank 93)*
- **Preconditions and mechanism:** 13 settled days of pulse.trades (07-31..08-13) hold duplicate keys (worst 58.5 % excess); 120 frozen partitions on the Blob volume never merge; 65 of 464 frozen partitions hold 2-14 active parts. Additive MVs that folded the copy stay inflated. Old data: 10-27 sample shows 0 excess.
- **Symptoms:** SettledDaysHoldDuplicateKeys critical (no pager); wrong historical totals for those days.
- **Detection today / missing telemetry:** SettledDaysHoldDuplicateKeys via J9; live-lane dedup probe (0 failures in 7 d).
- **Blast radius:** Historic analytics for 13 days.
- **Data-loss / correctness (invariant):** D2.
- **Recovery today:** Owner-run repair not applied.
- **Existing mitigation:** Live dedup probe.
- **Proposed mitigation (design level):** Run repair; page the alert; cold-tier merge exemption policy.
- **Safe validation:** Read-only: probe 3 recent days; staging dry-run of repair script.
- **Sources:** PA-04-02, PA-07-07

##### FM-PS-08 · Rollup/aggregate drift (candles_1m vs mint_daily; counters)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.6 · score 7.2 (rank 46)*
- **Preconditions and mechanism:** candles_1m 10-10 has 13.28 M trades vs 18.54 M in mint_daily (K1, 5.26 M missing); since 10-12 candles_1m holds 92.7-96.5 % of mint_daily (side-pool 8.2 % in a sample hour); J9 floor 90 % will page on a legitimate state; 35.2 % of per-mint rollup reads fall back to raw scans; counters issue 1 reopened after 10-27 burst.
- **Symptoms:** RollupDriftFromMintDaily firing; wrong ATH/candles/PnL for affected mints.
- **Detection today / missing telemetry:** J9, rollup_answer_total. Missing: reconcile tolerance by design, trader_pnl_daily prod vs staging attribution.
- **Blast radius:** Charts and analytics on drifting days.
- **Data-loss / correctness (invariant):** D2.
- **Recovery today:** Candle repair jobs; K1 repair not restored.
- **Existing mitigation:** J9, repair lanes.
- **Proposed mitigation (design level):** Define identities with side-pool handled explicitly; reconcile per boundary (doc 13).
- **Safe validation:** Read-only: daily ratio candles_1m/mint_daily 30 d.
- **Sources:** PA-04-03, PA-04-11, PA-07-08, PA-07-09, memory: counters-exact-build

##### FM-PS-09 · Postgres pool exhaustion (176-254 client conns over 20 server conns)
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 18.0 (rank 7)*
- **Preconditions and mechanism:** App pool maxima total 176 (254 at HPA max) over 20 PgBouncer server connections; acquire timeout 5 s; no per-service budget. 17:10-17:52Z incident: position-card recompute holds 5.4 of 36 pool conns (99,786 rows, 120 s timeouts), bursts empty the pool; botd pool idle hit 0 at 15:32Z and 17:51Z.
- **Symptoms:** StApiErrors 'pool timed out', PersistTradeFailed (paper), auth fails at require_auth for money routes, health 503 (402 times), analytics dropped.
- **Detection today / missing telemetry:** StApiErrors, DbPoolSaturated, ApiHighLatencyP99. Missing: pool idle==0 for N min alert per pod; pg_stat_activity is blind for the postgres role (PA-07-23).
- **Blast radius:** Every logged-in user; money routes (swap prepare, orders); bots persist.
- **Data-loss / correctness (invariant):** I2/I12 for live bots (persist after land); I1 via auth gate failures.
- **Recovery today:** Self-heals when slow statement ends.
- **Existing mitigation:** Pool 18/pod, HPA max 3, route semaphores (10 for money).
- **Proposed mitigation (design level):** Separate pools per class (money, read, background), bound the recompute, put auth reads in cache.
- **Safe validation:** Staging: replay the recompute shape against a staging Postgres; read-only: pool gauges 7 d.
- **Sources:** PA-07-06, PA-10-01, PA-10-02, PA-10-03, PA-09-02, PA-05-15

##### FM-PS-10 · Postgres restart with cold cache
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.4 · score 16.2 (rank 9)*
- **Preconditions and mechanism:** Postgres restarted 2026-10-29 14:54:14Z (cause unknown); 653 GiB read from storage in 3 h against a 27 GB DB with shared_buffers 2.5 GB; tracked_wallet_trades 51.9 % hit and bot_trades 65 seq scans; the pool-timeout burst fell in this window.
- **Symptoms:** Latency spike, pool timeouts, PersistTradeFailed.
- **Detection today / missing telemetry:** pg_postmaster_start_time. Missing: restart alert, restart cause, cache-warm procedure.
- **Blast radius:** All services using Postgres.
- **Data-loss / correctness (invariant):** I2/I12.
- **Recovery today:** Cache warms over hours.
- **Existing mitigation:** Supabase managed.
- **Proposed mitigation (design level):** Pre-warm, index fixes for seq scans, restart notification.
- **Safe validation:** Read-only: pg_stat_database blks_read over the next days; Supabase logs for the restart cause.
- **Sources:** PA-07-05, PA-07-21, PA-07-17

##### FM-PS-11 · Long transactions, idle-in-transaction and per-row loops through the pooler
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 62)*
- **Preconditions and mechanism:** idle_in_transaction_session_timeout=0 on the shared role (10,071 s idle in 3 h); per-row INSERT loops in one transaction (repo_bot_notifications.rs:105-125); bot_gate_stats 172 updates/s after the batching hotfix; 10-26 incident pinned 1 of 20 server conns.
- **Symptoms:** Pinned pool connections, row locks, lock-timeout cancellations.
- **Detection today / missing telemetry:** pg logs; MCP blind to application roles. Missing: idle-in-tx alert.
- **Blast radius:** All DB users.
- **Data-loss / correctness (invariant):** Delayed writes.
- **Recovery today:** Timeouts cancel.
- **Existing mitigation:** Batching hotfix #4022.
- **Proposed mitigation (design level):** Role timeouts, batch all loops.
- **Safe validation:** Read-only: pg_stat_activity (allowed role) for idle-in-tx.
- **Sources:** PA-07-18, PA-07-22, PA-07-23, memory: supabase-pooler-gate-stats-hotfix

##### FM-PS-12 · Postgres table bloat and seq scans on hot paths
*P3 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.4 · score 1.8 (rank 98)*
- **Preconditions and mechanism:** tracked_wallets 22 KB/row, wallet_balances 9.5 KB/row bloat (autovacuum default); seq scans bot_tx_attempts 822/64 M tuples, rakeback_accruals 824/48.7 M, fee_ledger 96/11 M; 10 indexes on bot_notifications.
- **Symptoms:** Slow queries, I/O on cold cache.
- **Detection today / missing telemetry:** pg_stat_user_tables. Missing: bloat alert.
- **Blast radius:** Services reading those tables.
- **Data-loss / correctness (invariant):** None.
- **Recovery today:** VACUUM.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Tune autovacuum, add indexes.
- **Safe validation:** Read-only: pgstattuple on a copy is not allowed; use pg_stat_user_tables.
- **Sources:** PA-07-19, PA-07-20, PA-07-21

##### FM-PS-13 · Unmanaged tenant jobs write into prod stores (wbf-import, wt_walker)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 10.8 (rank 26)*
- **Preconditions and mechanism:** wbf-import Jobs on a 3-node unmanaged pool run an image from a commit not on main and write to prod CH + PG; walker inserts hit the profile memory cap (11x/24 h), 306 SELECT deadline timeouts/24 h, re-inserts discarded rows.
- **Symptoms:** Disk growth (FM-PS-01), PG load during incident.
- **Detection today / missing telemetry:** kubectl Job inventory. Missing: tenant quotas.
- **Blast radius:** All stores.
- **Data-loss / correctness (invariant):** D1/D6.
- **Recovery today:** Stop jobs.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Quotas, repo-managed jobs, kill-switch.
- **Safe validation:** Read-only: Job list and inserted bytes by user.
- **Sources:** PA-01-07, PA-07-15, PA-07-02

##### FM-PS-14 · st-api position-card recompute and tuner scan saturate the pool
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 13.5 (rank 20)*
- **Preconditions and mechanism:** list_trades_by_user_mint reads every tracked_wallet_trades row for (user, mint) (up to 99,786) even with TRACKED_TRADE_DB_WRITES=0; tuner runs a full-history window query per active bot every 60 s (385 slow runs/42 min).
- **Symptoms:** Pool empties in bursts; same symptoms as FM-PS-09.
- **Detection today / missing telemetry:** Slow statement logs. Missing: statement attribution on the dashboard.
- **Blast radius:** All API users.
- **Data-loss / correctness (invariant):** As FM-PS-09.
- **Recovery today:** Self-heals.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Bound by LIMIT/aggregate in SQL, move to CH or cache.
- **Safe validation:** Read-only: pool-connection-seconds by statement query.
- **Sources:** PA-10-01, PA-10-04

##### FM-PS-15 · No handler timeout; 120 s statement_timeout; 276 permits vs 18 conns
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.4 · score 10.8 (rank 28)*
- **Preconditions and mechanism:** Server statement_timeout 120 s, idle_in_transaction 0, lock_timeout 0; no axum handler deadline; per-group ConcurrencyLimitLayer adds ~276 in-flight per pod vs pool 18; acquire 5 s.
- **Symptoms:** Requests wait 5 s then 500 while queries hold conns up to 120 s.
- **Detection today / missing telemetry:** Latency/error alerts. Missing: queue-depth gauge.
- **Blast radius:** All API users.
- **Data-loss / correctness (invariant):** As FM-PS-09.
- **Recovery today:** Self-heals.
- **Existing mitigation:** Route semaphores for some groups.
- **Proposed mitigation (design level):** Handler deadline, statement timeouts per role.
- **Safe validation:** Staging load test with a slow query fixture.
- **Sources:** PA-10-03, security-audit DOS-005/DOS-015

##### FM-PS-16 · AI market-SQL guardrail permanently unavailable (CH auth)
*P3 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.2 · score 2.4 (rank 96)*
- **Preconditions and mechanism:** st_ai_ro ClickHouse role fails authentication (Code 516); guardrail probe returns 503 on 2,553 of 2,554 calls in 7 d; st-ai withholds free-form query tool.
- **Symptoms:** Feature silently off.
- **Detection today / missing telemetry:** Prom counter only. Missing: alert.
- **Blast radius:** AI users.
- **Data-loss / correctness (invariant):** None.
- **Recovery today:** None.
- **Existing mitigation:** Fail-closed.
- **Proposed mitigation (design level):** Fix credential; alert on sustained 503.
- **Safe validation:** Read-only: probe count.
- **Sources:** PA-10-06

##### FM-PS-17 · wt_token_identity INSERT failures (21.4 %)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.3 · score 4.2 (rank 82)*
- **Preconditions and mechanism:** 7,176 of 33,530 INSERTs fail with CANNOT_READ_ALL_DATA / ATTEMPT_TO_READ_AFTER_EOF (cause Hypothesis: connection or proxy aborts).
- **Symptoms:** Identity lookups missing.
- **Detection today / missing telemetry:** query_log only.
- **Blast radius:** Identity enrichment.
- **Data-loss / correctness (invariant):** D1 for identity rows.
- **Recovery today:** Retry next cycle.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Find transport cause; retry with backoff and alert.
- **Safe validation:** Read-only: errors by hour and client.
- **Sources:** PA-10-08

#### 4. Redis and messaging

##### FM-RM-01 · Redis memory exhaustion (noeviction) with mirror as the only growth
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.6 · score 14.4 (rank 13)*
- **Preconditions and mechanism:** 3.39 GB of 3.98 GB (85 %), +0.34 GB/day, registry:ledger 1.68 GB + registry:snapshot 1.09 GB = 81.5 %; noeviction; 9.12 M -OOM replies since last restart (32 d); third 'full' in 18 days. Once full, failed snapshot flush skips HDEL so it cannot shrink (deadlock, staging 09-29/10-11).
- **Symptoms:** Writes refused: SET NX, XADD, EVALSHA scripts fail; SUBSCRIBE refused (10-12); indexer crash-loops on staging.
- **Detection today / missing telemetry:** RedisOOMRejections, memory gauge. Missing: page at 90 %, headroom-days forecast alert.
- **Blast radius:** Every service using Redis: ws fan-out, bots, idempotency, auth tombstone, leader locks.
- **Data-loss / correctness (invariant):** I1 via FM-RM-02, D4 via FM-RM-04, I10 via FM-RM-07.
- **Recovery today:** Raise maxmemory/limit (10-29 live 3800 mb / 6656Mi, STS applied OnDelete), FLUSH on staging; cold-prune TRE-5451 not landed.
- **Existing mitigation:** Manual raise; alerts.
- **Proposed mitigation (design level):** Move mirror out of the bus instance (ADR-002 sequence), TTL/prune, separate instances by durability class.
- **Safe validation:** Staging: fill a clone to 100 % and run the documented recovery; read-only: INFO memory trend.
- **Sources:** PA-06-01, PA-06-03, memory: redis-registry-snapshot-full-deadlock, PA-05-05

##### FM-RM-02 · swap:idem fails open on Redis error -> duplicate swap
*P0 · plausible · Confirmed [Verified] · blast 3 · detectability 0.3 · score 16.8 (rank 8)*
- **Preconditions and mechanism:** swap_idempotency::claim treats any Redis error as success; noeviction turns SET NX into an error at full (9.12 M OOM replies served); claim TTL 900 s and lost on restart; the key is optional on manual swaps.
- **Symptoms:** Two identical swaps land when a client retries during a Redis-full or restart window.
- **Detection today / missing telemetry:** None specific. Missing: counter of fail-open claims, alert.
- **Blast radius:** Manual swap users.
- **Data-loss / correctness (invariant):** I1 (no double execution of one intent) broken exactly when Redis is full.
- **Recovery today:** None (money moved).
- **Existing mitigation:** Admission Lua, PG unique index on slot (bots), HandledManualBuys RAM.
- **Proposed mitigation (design level):** Fail closed for money (return retryable error), durable idem record in Postgres.
- **Safe validation:** Staging: fill staging Redis and fire duplicate swap prepare/submit with a test wallet; code check at swap_idempotency.rs.
- **Sources:** PA-06-02, EX-01, I1

##### FM-RM-03 · Redis pod restart: no AOF, no replica, RDB horizon 15 min
*P1 · rare · Confirmed [Verified] · blast 3 · detectability 0.5 · score 4.5 (rank 80)*
- **Preconditions and mechanism:** appendonly no, save 900 1; BGSAVE time 19 -> 41 s; stale 1.14 GB temp RDB on a 7.8 GiB PVC; restart with a smaller memory limit crash-loops (live STS vs manifest drift).
- **Symptoms:** Loss of botcmd entries, auth:revoked tombstones, leader locks, rate limits, pub/sub subscribers all reconnect.
- **Detection today / missing telemetry:** Pod restarts. Missing: persistence-lag metric.
- **Blast radius:** All.
- **Data-loss / correctness (invariant):** D4, I6 (commands at-most-once), I1.
- **Recovery today:** Restart; mirror rehydrate from nothing = cold cards.
- **Existing mitigation:** RDB 15 min.
- **Proposed mitigation (design level):** AOF everysec for durable classes or move them to Postgres (ADR-002).
- **Safe validation:** Staging kill -9 of redis; verify what is lost.
- **Sources:** PA-06-03, PA-06-12, PA-01-09

##### FM-RM-04 · Revoked-session tombstone lives only in volatile Redis
*P1 · rare · Confirmed [Verified] · blast 2 · detectability 0.2 · score 4.8 (rank 71)*
- **Preconditions and mechanism:** auth:revoked:{user} is read by ws-server; written to Redis only (15-min RDB horizon); write is refused when Redis is full. Invalid/expired WS tokens downgrade to guest instead of rejecting.
- **Symptoms:** A revoked or deleted user's session stays valid on WS after a Redis restart or while full.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Revoked users.
- **Data-loss / correctness (invariant):** D4 (security state survives store failure) violated.
- **Recovery today:** Token expiry.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Persist revocation in Postgres with Redis cache; fail closed.
- **Safe validation:** Staging: revoke, restart Redis, reconnect.
- **Sources:** PA-06-04, PA-08 §1.1

##### FM-RM-05 · Pub/Sub message loss for non-sequenced consumers
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.3 · score 12.6 (rank 21)*
- **Preconditions and mechanism:** Redis pub/sub has no replay. wallets:control, ops_view:control (loss = stale membership until reconcile), bots:events:critical (stream fix built but off), botcmd group starts at $; unsequenced WS frame classes.
- **Symptoms:** Stale membership, missed bell rows, undetected frame holes.
- **Detection today / missing telemetry:** Per-class counters only for sequenced classes.
- **Blast radius:** Per-class users.
- **Data-loss / correctness (invariant):** D3, I10 (facts delivered once) not met.
- **Recovery today:** Reconcile loops; user refresh.
- **Existing mitigation:** useq numbering, seq on signals, keyframes.
- **Proposed mitigation (design level):** Enable bots:facts; add counters to unsequenced classes; streams with consumer groups where loss matters.
- **Safe validation:** Staging: kill a subscriber for 60 s and compare facts.
- **Sources:** PA-06-06, PA-06-07, PA-08-02, PA-09-14

##### FM-RM-06 · Per-user bot events stop while Redis is full
*P2 · plausible · Confirmed [Verified] · blast 2 · detectability 0.4 · score 4.8 (rank 75)*
- **Preconditions and mechanism:** USEQ_PUBLISH_SCRIPT runs deny-oom SET NX/INCR under redis.call with no pcall; failed EVALSHA 309,288 and EXEC 3.16 M lifetime.
- **Symptoms:** Trade facts, points and bell rows missing in UI.
- **Detection today / missing telemetry:** Prom failed EVALSHA. Missing: alert.
- **Blast radius:** Bot users.
- **Data-loss / correctness (invariant):** I10.
- **Recovery today:** None until space.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** pcall fallback, durable facts stream.
- **Safe validation:** Staging with full Redis.
- **Sources:** PA-06-17, PA-09-14

##### FM-RM-07 · Slow consumer / output-buffer blow-up / unbounded pubsub backlog
*P1 · rare · Confirmed [Verified] · blast 2 · detectability 0.5 · score 3.0 (rank 89)*
- **Preconditions and mechanism:** redis-rs 0.27.6 pub/sub uses unbounded_channel (st-api OOM ~3x/day in July; st-ws-server OOMKill 08-31 to 1 GiB); a pub/sub client output buffer reached 27.3 MB of the 32 MiB hard limit with no recorded cause; ConnectionManager has no response timeout.
- **Symptoms:** Pod OOM, client disconnect on hard limit, stall.
- **Detection today / missing telemetry:** ws_event_loop_lagged_total (discriminator). Missing: output-buffer alert at 50 %.
- **Blast radius:** ws or api pods.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Restart.
- **Existing mitigation:** Bounded subscriber path in places, glibc trim.
- **Proposed mitigation (design level):** Bounded channels on all 7 ws subscribers; client name and per-client limits.
- **Safe validation:** Staging: stall one consumer; watch buffer and RSS.
- **Sources:** PA-06-08, PA-06-14, memory: st-api-oom-redis-pubsub-leak, st-ws-server-oom-pubsub-backlog

##### FM-RM-08 · Single-thread stalls from registry flush EVALSHA and hot keys
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 55)*
- **Preconditions and mechanism:** Registry flush EVALSHA (~3,700 args, 10-44 ms) is 69 % of command CPU; hourly HKEYS 167 ms x 1,295; fork stalls 112 ms/15 min; botd:watching + doc rewritten every 5 s (~16 MB/s = 53 % of ingress).
- **Symptoms:** Every pub/sub delivery delayed behind the script; latency jitter.
- **Detection today / missing telemetry:** Slowlog (128 entries). Missing: alert on slowlog growth.
- **Blast radius:** All Redis users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Self-clears.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Split instance; diff-publish botd:watching.
- **Safe validation:** Read-only: slowlog and cmdstats.
- **Sources:** PA-06-05, PA-06-10

##### FM-RM-09 · Redis unauthenticated in a flat network
*P0 · plausible · Confirmed [Verified] · blast 3 · detectability 0.1 · score 21.6 (rank 2)*
- **Preconditions and mechanism:** default user nopass, timeout 0, no clients named; zero NetworkPolicies; botcmd frames are unsigned; staging shares network and (per security audit) secrets.
- **Symptoms:** Any pod compromise or mis-routed staging client can read/write bot commands and tombstones.
- **Detection today / missing telemetry:** None.
- **Blast radius:** All money paths.
- **Data-loss / correctness (invariant):** D4, I6.
- **Recovery today:** None.
- **Existing mitigation:** Cloudflare/LB source ranges apply only to public services.
- **Proposed mitigation (design level):** Authenticate Redis, signed command frames, NetworkPolicies.
- **Safe validation:** Staging: test client from another namespace.
- **Sources:** PA-06-13, PA-01-04, security-audit 01 §8 items 1-2

##### FM-RM-10 · Consumer lag and stream retention (botcmd, signals)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 56)*
- **Preconditions and mechanism:** botcmd consume lag 199 s on spawn/stop after a crash loop, no alert; signals:frames XADD 239/s with 30,000 entries (~125 s) is the only replayable stream; botcmd ~2,270/day, 182 XADD rejected under OOM on 10-29.
- **Symptoms:** Stale commands re-applied, missed catch-up beyond 125 s.
- **Detection today / missing telemetry:** botd_control_consume_lag_seconds (no alert).
- **Blast radius:** Bots.
- **Data-loss / correctness (invariant):** I6.
- **Recovery today:** Reconcile.
- **Existing mitigation:** 30 s age gate for manual only.
- **Proposed mitigation (design level):** Age bound for all; retention sized to recovery time.
- **Safe validation:** Staging crash botd with a backlog.
- **Sources:** PA-09-10, EX-14, PA-04-15, PA-06-07, PA-06-16

##### FM-RM-12 · Cross-chain namespace collision in Redis keys, channels and hashes
*P1 · rare · Inferred [Inferred] · blast 3 · detectability 0.1 · score 8.1 (rank 42)*
- **Preconditions and mechanism:** No key, channel or hash carries a chain id; pulse:events is one fat channel; price:updates consumer parses with Pubkey::from_str so EVM addresses are dropped; EVM addresses alias across EVM chains.
- **Symptoms:** Wrong token cards, missed prices, cross-chain fan-out.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Both chains.
- **Data-loss / correctness (invariant):** D7 (new): chain-correct identity.
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** (chain, canonical address) key prefix; per-chain channels.
- **Safe validation:** ft-1 lane with two chains in staging.
- **Sources:** PA-06-09, PA-11-14, PA-11-02

##### FM-RM-13 · Snapshot/delta inconsistency (room snapshot vs stream, pulse epoch)
*P2 · plausible · Inferred [Inferred] · blast 2 · detectability 0.4 · score 4.8 (rank 76)*
- **Preconditions and mechanism:** Room snapshot and WS stream share no watermark visible to the client; consistency relies on rehydrate-on-gap; RoomSeqTracker ignores epoch (recreated room reads ok); /pulse (epoch,tick) is sound.
- **Symptoms:** Stale tape, duplicated or missing rows after a room recreation.
- **Detection today / missing telemetry:** Canary diff of window vs REST.
- **Blast radius:** Room viewers.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Rehydrate.
- **Existing mitigation:** bar_seq, holder_seq.
- **Proposed mitigation (design level):** Epoch in tracker; watermark in snapshot.
- **Safe validation:** Staging room recreation test.
- **Sources:** PA-08-15, PA-08-18

#### 5. WebSockets and frontend

##### FM-WS-01 · Reconnect storm after ws or indexer restart
*P2 · plausible · Hypothetical [Hypothesis] · blast 2 · detectability 0.4 · score 4.8 (rank 77)*
- **Preconditions and mechanism:** ~26 sessions today; VITE_WS_CLOSE_POLICY default off (jitter only 1.05-1.95 s unless prod sets it); /pulse resume is 1/s per client; a global 'loss' refresh makes every terminal refetch everything.
- **Symptoms:** Spike in connects, st-api load, Redis subscribe churn.
- **Detection today / missing telemetry:** ws_connections_total. Missing: scale test.
- **Blast radius:** All users at scale.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Backoff.
- **Existing mitigation:** Backoff ladder with jitter.
- **Proposed mitigation (design level):** Enable close policy; scoped refresh.
- **Safe validation:** Staging load test (not runnable read-only).
- **Sources:** PA-08-08, PA-08-06, PA-08-16

##### FM-WS-02 · Stale connections: 36 % of sessions reaped after 90 s without pong
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.3 · score 8.4 (rank 40)*
- **Preconditions and mechanism:** 6,087 of 16,654 sessions (36 %) end by server reap, median lifetime 112 s, ~900/day; cause unknown (browser throttling, proxy idle, or client bug).
- **Symptoms:** Short sessions, repeated catch-up.
- **Detection today / missing telemetry:** ws_session_end_total. Missing: cause label.
- **Blast radius:** Many users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Reconnect.
- **Existing mitigation:** Reap and reconnect.
- **Proposed mitigation (design level):** Instrument by user-agent/visibility, client ping.
- **Safe validation:** Read-only: session end by reason and lifetime.
- **Sources:** PA-08-04

##### FM-WS-03 · Slow-client backpressure and structural frame loss
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.6 · score 4.8 (rank 73)*
- **Preconditions and mechanism:** 256-frame channel with ordered/latest/reliable classes and 10 s grace kick (1 slow_consumer kick in 7 d); 10,558 structural frames evicted from the 4,096-key backlog in one burst on 10-24.
- **Symptoms:** Missing rows until coarse resync.
- **Detection today / missing telemetry:** ws_frames_dropped_total.
- **Blast radius:** Slow sessions.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Resync.
- **Existing mitigation:** Class-based drop policy.
- **Proposed mitigation (design level):** Counters on drop; scoped resync.
- **Safe validation:** Staging with an artificial slow client.
- **Sources:** PA-08-03

##### FM-WS-04 · Lost frames on classes with no counter; useq gap accepted
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.2 · score 14.4 (rank 15)*
- **Preconditions and mechanism:** marks_patch, dev_tokens, callout, terminal_trade, status/refresh frames carry no counter; client accepts useq gaps; Redis pub/sub has no replay; RealtimeRoomFramesUnsequenced fires.
- **Symptoms:** UI shows wrong marks/callouts until refresh; no signal.
- **Detection today / missing telemetry:** RealtimeRoomFramesUnsequenced (only counts class). Missing: loss detection.
- **Blast radius:** Room viewers.
- **Data-loss / correctness (invariant):** D3 broken invisibly.
- **Recovery today:** User refresh.
- **Existing mitigation:** Canary for sequenced classes.
- **Proposed mitigation (design level):** Counters on all classes; client gap anomaly.
- **Safe validation:** Staging fault injection on subscriber.
- **Sources:** PA-08-02

##### FM-WS-05 · Oversized payloads and excessive fan-out cost
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 65)*
- **Preconditions and mechanism:** Every ws pod receives all room:events (~1.2k/s) and discards 91 % as no_subscriber; WS egress 425.6 GB/72 h for 21-35 connections (60-115 KB/s each), 89-92 % uncompressed pulse msgpack; HPA CPU on a 300m request.
- **Symptoms:** Egress cost, CPU, no scale-out benefit.
- **Detection today / missing telemetry:** ws_egress_bytes_total.
- **Blast radius:** Cost, all users.
- **Data-loss / correctness (invariant):** None.
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Shard room channels, compress, delta frames.
- **Safe validation:** Read-only egress by kind.
- **Sources:** PA-08-10, PA-08-11, PA-05-13

##### FM-WS-06 · Auth failure and unauthorized subscription
*P2 · plausible · Inferred [Inferred] · blast 2 · detectability 0.3 · score 5.6 (rank 67)*
- **Preconditions and mechanism:** Invalid/expired token downgrades to guest rather than reject; shared JWT_SECRET with st-api (and in the shared 89-key secret); no per-IP or session cap.
- **Symptoms:** Guests receive public rooms; revoked sessions persist (FM-RM-04).
- **Detection today / missing telemetry:** None.
- **Blast radius:** Public.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** None.
- **Existing mitigation:** Guest scope limited to public data.
- **Proposed mitigation (design level):** Key rotation, asymmetric JWT.
- **Safe validation:** Staging test with forged token.
- **Sources:** PA-08 §1.1, PA-01-03

##### FM-WS-07 · No total session cap / per-IP limit / inbound size on /ws
*P2 · plausible · Confirmed [Verified] · blast 3 · detectability 0.2 · score 9.6 (rank 32)*
- **Preconditions and mechanism:** Nothing bounds sockets, no explicit inbound message size in st-ws-server.
- **Symptoms:** Memory and CPU exhaustion by a connection flood (baseline 20-25 MB RSS per pod).
- **Detection today / missing telemetry:** None.
- **Blast radius:** All WS users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Restart.
- **Existing mitigation:** Cloudflare edge only.
- **Proposed mitigation (design level):** Caps and limits.
- **Safe validation:** Staging flood test.
- **Sources:** PA-08-09, security DOS

##### FM-WS-08 · Subscription churn, room cap and eviction
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.5 · score 3.0 (rank 91)*
- **Preconditions and mechanism:** Rooms pinned at 2,029 of 2,000, 430k evictions/7 d, room_evicted over-counts; per-session cap 5, rejected_cap 0; 4,529 peak rooms.
- **Symptoms:** Room miss on first view.
- **Detection today / missing telemetry:** rt_rooms_active.
- **Blast radius:** Viewers of cold tokens.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Re-create.
- **Existing mitigation:** room:interest + viewer keys fix.
- **Proposed mitigation (design level):** Warm set policy.
- **Safe validation:** Read-only.
- **Sources:** PA-08-07, PA-04-06

##### FM-WS-09 · Browser tail latency and duplicate rendering/CPU on main thread
*P3 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.2 · score 2.4 (rank 97)*
- **Preconditions and mechanism:** Browser p95 2.88 s vs server 45 ms; /ws decode/inflate on main thread; telemetry trimReport drops anomalies first.
- **Symptoms:** Janky UI; undetected stale UI.
- **Detection today / missing telemetry:** rt_client_latency (no alert).
- **Blast radius:** Users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** None.
- **Existing mitigation:** Worker for /pulse.
- **Proposed mitigation (design level):** Worker for /ws; clock-offset correction.
- **Safe validation:** Browser lab tests.
- **Sources:** PA-08-01, PA-08-13, PA-08-12

##### FM-WS-10 · Deploy flap: ws readiness depends on indexer/price during handover
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.6 · score 4.8 (rank 74)*
- **Preconditions and mechanism:** 10-28 knob flip made ws-server readiness 503 flap; CanaryMintsStale; WS depends on indexer-published prices.
- **Symptoms:** Brief WS drops.
- **Detection today / missing telemetry:** Alerts.
- **Blast radius:** WS users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Auto.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Decouple readiness from indexer.
- **Safe validation:** Staging rehearsal.
- **Sources:** memory: indexerd-knob-flip-handover-gap

#### 6. Bots and execution

##### FM-BX-01 · Duplicate command (EX-01)
*P2 · plausible · Inferred [Inferred] · blast 1 · detectability 0.3 · score 2.8 (rank 92)*
- **Preconditions and mechanism:** XAUTOCLAIM redelivery or manual copy within 30 s after restart; HandledManualBuys is RAM.
- **Symptoms:** Second trade for one click.
- **Detection today / missing telemetry:** botd_control_applied_total; no per-click dup metric.
- **Blast radius:** One user.
- **Data-loss / correctness (invariant):** I1, I6.
- **Recovery today:** Manual sell.
- **Existing mitigation:** Age gate 30 s, RAM dedup.
- **Proposed mitigation (design level):** Durable per-click claim row.
- **Safe validation:** Staging botd kill between read and ACK (EX-01).
- **Sources:** EX-01

##### FM-BX-02 · Buy double-execution after blockhash expiry (EX-02)
*P0 · plausible · Confirmed [Verified] · blast 3 · detectability 0.2 · score 19.2 (rank 3)*
- **Preconditions and mechanism:** signature_status_searched maps HTTP error/429/parse failure to NotFound; the buy re-sign loop treats NotFound as not landed and signs a new tx up to 3 times; Helius credit exhaustion (FM-IN-09) raises probability; frequency Unknown.
- **Symptoms:** Two buys, one tracked; extra spend.
- **Detection today / missing telemetry:** None; no cause counter for NotFound.
- **Blast radius:** One bot trade per event; any live bot.
- **Data-loss / correctness (invariant):** I1, I7.
- **Recovery today:** Manual sell.
- **Existing mitigation:** Sells fixed (same-signature recovery).
- **Proposed mitigation (design level):** Return Unknown on status error and block re-sign; count NotFound causes.
- **Safe validation:** Unit/sim with mock RPC (off prod) per EX-02.
- **Sources:** EX-02, PA-09-03, PA-09-15

##### FM-BX-03 · Stale price / delayed signal (EX-03)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 48)*
- **Preconditions and mechanism:** A long swap in the bot task stalls its mailbox; landing delay p95 77.5 slots; no decision-time signal age check.
- **Symptoms:** Buy at stale price.
- **Detection today / missing telemetry:** Frame age histogram on producer side only.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** I5.
- **Recovery today:** None.
- **Existing mitigation:** Slippage bound.
- **Proposed mitigation (design level):** Decision-time max frame age and re-check.
- **Safe validation:** Replay a lagged frame in the two-engine harness.
- **Sources:** EX-03, PA-09-09

##### FM-BX-04 · Restart with RAM state and in-flight trade (EX-04)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 9.0 (rank 33)*
- **Preconditions and mechanism:** Deploy/crash; drain budget 35 s < confirm window 30 s + fill read + persist; ~21 restarts/week; wallet ledger and positions in RAM.
- **Symptoms:** Landed trade with no row, lost reservations.
- **Detection today / missing telemetry:** PersistTradeFailed only if the persist path runs; bot_tx_attempts vs bot_trades diff missing.
- **Blast radius:** Bots with in-flight trade at SIGTERM.
- **Data-loss / correctness (invariant):** I2, I11.
- **Recovery today:** Manual adoption.
- **Existing mitigation:** Gate paused, stop flag.
- **Proposed mitigation (design level):** Grace 120 s, durable buy intent.
- **Safe validation:** Read-only diff bot_tx_attempts vs bot_trades.
- **Sources:** EX-04, PA-09-05, PA-09-06

##### FM-BX-05 · Wallet-ledger inconsistency (EX-05)
*P2 · plausible · Confirmed [Verified] · blast 2 · detectability 0.5 · score 4.0 (rank 83)*
- **Preconditions and mechanism:** In-memory ledger; committed-pending never cleared; two writers if a second replica.
- **Symptoms:** Under-buys until restart.
- **Detection today / missing telemetry:** wallet_ledger_resync_drift_lamports.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** I3.
- **Recovery today:** Restart/resync.
- **Existing mitigation:** 60 s resync.
- **Proposed mitigation (design level):** Clear committed-pending on resync.
- **Safe validation:** Read drift metrics.
- **Sources:** EX-05

##### FM-BX-06 · Failed swap (EX-06)
*P3 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.9 · score 0.3 (rank 102)*
- **Preconditions and mechanism:** Revert / not fillable.
- **Symptoms:** Failure event.
- **Detection today / missing telemetry:** bot_trade_failures_total.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** None.
- **Recovery today:** Automatic.
- **Existing mitigation:** Classifier.
- **Proposed mitigation (design level):** Keep.
- **Safe validation:** None.
- **Sources:** EX-06

##### FM-BX-07 · Timeout / ambiguous outcome (EX-07)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 9.0 (rank 34)*
- **Preconditions and mechanism:** No confirmation in 30 s: 'buy_unconfirmed_may_land', zero-basis position; exhausted resign classified did-not-land and refunded though tx may land (PA-09-15).
- **Symptoms:** Position token amount unknown; refund of a landed buy.
- **Detection today / missing telemetry:** Event + log.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** I7, I3.
- **Recovery today:** Sell reads chain.
- **Existing mitigation:** Zero-basis row best effort.
- **Proposed mitigation (design level):** Intent record + reconciler.
- **Safe validation:** None.
- **Sources:** EX-07, PA-09-15

##### FM-BX-08 · Persist-after-land failure (EX-08)
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.5 · score 18.0 (rank 5)*
- **Preconditions and mechanism:** PG pool timeout or outage after the swap landed; record_buy/record_sell are three auto-commits, no transaction; no reconciler; paper at 17:48Z, live 0 in 24 h, 7-day live count Unknown.
- **Symptoms:** PersistTradeFailed; RAM-only position.
- **Detection today / missing telemetry:** Loki rule and counter (paper and live mixed).
- **Blast radius:** Every bot (pool-wide).
- **Data-loss / correctness (invariant):** I2, I12.
- **Recovery today:** Manual rebuild.
- **Existing mitigation:** Retry x3.
- **Proposed mitigation (design level):** Transactional persist, retry queue, separate paper pool, live-only alert.
- **Safe validation:** Induce pool exhaustion in staging.
- **Sources:** EX-08, PA-09-01, PA-09-02, PA-09-04

##### FM-BX-09 · Insufficient fee funds on buy (EX-09)
*P3 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.8 · score 0.6 (rank 100)*
- **Preconditions and mechanism:** Wallet below buy + floor.
- **Symptoms:** Buy refused, breaker 60 s.
- **Detection today / missing telemetry:** botd_dormant_bots{reason}.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** None.
- **Recovery today:** Fund wallet.
- **Existing mitigation:** Breaker, exit floor.
- **Proposed mitigation (design level):** Keep.
- **Safe validation:** None.
- **Sources:** EX-09

##### FM-BX-10 · Insufficient fee funds on sell: 330-failure loop (EX-10)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.5 · score 4.5 (rank 78)*
- **Preconditions and mechanism:** 0 SOL with an open position; no sell-side latch; 1,493 sell insufficient-balance failures in 7 d.
- **Symptoms:** Position stuck; log/DB noise.
- **Detection today / missing telemetry:** ERROR logs; bot_trade_failures_total.
- **Blast radius:** Per bot.
- **Data-loss / correctness (invariant):** I8.
- **Recovery today:** Top-up.
- **Existing mitigation:** Buy-side breaker only.
- **Proposed mitigation (design level):** Sell-side latch; fee top-up from non-bot payer.
- **Safe validation:** Staging bot with 0 SOL.
- **Sources:** EX-10, PA-09-11

##### FM-BX-11 · RPC/provider outage during execution (EX-11)
*P1 · plausible · Inferred [Inferred] · blast 3 · detectability 0.5 · score 9.0 (rank 37)*
- **Preconditions and mechanism:** Helius credit exhaustion or 429 storm.
- **Symptoms:** Quotes/status reads fail.
- **Detection today / missing telemetry:** RPC alerts.
- **Blast radius:** All bots.
- **Data-loss / correctness (invariant):** I1, I7 (see FM-BX-02).
- **Recovery today:** Provider recovery.
- **Existing mitigation:** Rate limiter.
- **Proposed mitigation (design level):** Separate budget for confirm reads.
- **Safe validation:** Chaos with stub RPC.
- **Sources:** EX-11

##### FM-BX-12 · Privy signer outage (EX-12)
*P1 · rare · Inferred [Inferred] · blast 3 · detectability 0.6 · score 3.6 (rank 84)*
- **Preconditions and mechanism:** Sign 5xx/timeout.
- **Symptoms:** No trades; exits blocked.
- **Detection today / missing telemetry:** bot_signer_unhealthy_*.
- **Blast radius:** All live bots.
- **Data-loss / correctness (invariant):** I8.
- **Recovery today:** Provider recovery.
- **Existing mitigation:** 10 s timeout, release on bare sign error.
- **Proposed mitigation (design level):** Circuit breaker with alert.
- **Safe validation:** Staging stub signer.
- **Sources:** EX-12

##### FM-BX-13 · Pool starvation by paper load (EX-13)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.6 · score 10.8 (rank 23)*
- **Preconditions and mechanism:** 577 bot tasks (567 paper) x 3-4 statements per fill burst on one 20-conn pool.
- **Symptoms:** PoolTimedOut, lagging frames.
- **Detection today / missing telemetry:** Pool gauge, logs.
- **Blast radius:** All bots and api reads.
- **Data-loss / correctness (invariant):** I2, I9 (shared pool).
- **Recovery today:** Self-heals.
- **Existing mitigation:** Pool 20, retry x3.
- **Proposed mitigation (design level):** Isolate pools, shed paper first.
- **Safe validation:** Read pg_stat_activity.
- **Sources:** EX-13, PA-09-02

##### FM-BX-14 · Command lag after outage (EX-14)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.3 · score 4.2 (rank 81)*
- **Preconditions and mechanism:** Crash-loop backlog; spawn/stop applied 199 s late.
- **Symptoms:** Stale stop/spawn re-applied.
- **Detection today / missing telemetry:** botd_control_consume_lag_seconds (no alert).
- **Blast radius:** Per command.
- **Data-loss / correctness (invariant):** I6.
- **Recovery today:** Reconcile.
- **Existing mitigation:** Age gate manual only.
- **Proposed mitigation (design level):** Bound for all.
- **Safe validation:** Staging.
- **Sources:** EX-14

##### FM-BX-15 · Second replica double-runs every bot (EX-15)
*P0 · rare · Confirmed [Verified] · blast 3 · detectability 0.1 · score 10.8 (rank 22)*
- **Preconditions and mechanism:** REPLICA_COUNT unset, ledger in_memory, heartbeat check only warns; manifest replicas:1 + Recreate is the only guard.
- **Symptoms:** Double spend, double points.
- **Detection today / missing telemetry:** None (silent).
- **Blast radius:** All users.
- **Data-loss / correctness (invariant):** I4, I1.
- **Recovery today:** Scale down.
- **Existing mitigation:** Manifest.
- **Proposed mitigation (design level):** Lease + epoch.
- **Safe validation:** Staging harness.
- **Sources:** EX-15, PA-09-07

##### FM-BX-16 · Manual trade persist loss (EX-16)
*P1 · plausible · Confirmed [Verified] · blast 1 · detectability 0.1 · score 5.4 (rank 68)*
- **Preconditions and mechanism:** trades insert fails after the swap; WARN only; PersistTradeFailed regex does not match.
- **Symptoms:** Portfolio/revenue gap.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Per user.
- **Data-loss / correctness (invariant):** I2.
- **Recovery today:** Manual.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Counter + alert, retry.
- **Safe validation:** Induce in staging.
- **Sources:** EX-16, PA-09-08

##### FM-BX-17 · User-facing facts lost (EX-17)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.5 · score 3.0 (rank 90)*
- **Preconditions and mechanism:** BOTS_FACTS_STREAM off; st-api down at publish.
- **Symptoms:** Missing bell rows, points, PostHog.
- **Detection today / missing telemetry:** bot_trade_facts_* rules.
- **Blast radius:** Per fact.
- **Data-loss / correctness (invariant):** I10.
- **Recovery today:** None.
- **Existing mitigation:** Pub/sub.
- **Proposed mitigation (design level):** Enable bots:facts.
- **Safe validation:** Follow flag runbook.
- **Sources:** EX-17, PA-09-14

##### FM-BX-18 · Probe/manifest skew -> botd crash loop (EX-18)
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.7 · score 8.1 (rank 41)*
- **Preconditions and mechanism:** Recreate kills old pod first; rehydrate of 567 bots precedes binding :8083; each free-balance query 7-8 s in the deploy; 5-min startup probe killed it twice (10-29 11:56-12:12Z); main manifest probes /startupz which the running image lacks.
- **Symptoms:** 0 ready replicas 16 min.
- **Detection today / missing telemetry:** CriticalDeploymentZeroReplicas.
- **Blast radius:** All bots.
- **Data-loss / correctness (invariant):** I11, I4.
- **Recovery today:** Patch probe.
- **Existing mitigation:** failureThreshold 120 (hand-patched), #4106/#4107 on main.
- **Proposed mitigation (design level):** Ship image + manifest together, forbid manual apply.
- **Safe validation:** Dry-run diff only.
- **Sources:** EX-18, PA-09-12, memory: botd-startup-probe-crashloop

##### FM-BX-19 · Paper persist failure inflates paper balance after resync
*P3 · plausible · Hypothetical [Hypothesis] · blast 1 · detectability 0.2 · score 1.6 (rank 99)*
- **Preconditions and mechanism:** A paper persist failure leaves the DB-derived paper balance stale after resync, suppressing points.
- **Symptoms:** Wrong paper balance; possible dormancy wake.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Paper users.
- **Data-loss / correctness (invariant):** I9.
- **Recovery today:** Resync.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Trace formula.
- **Safe validation:** Read-only trace.
- **Sources:** PA-09-17

##### FM-BX-20 · Cross-chain transaction state mismatch
*P1 · rare · Hypothetical [Hypothesis] · blast 2 · detectability 0.1 · score 5.4 (rank 70)*
- **Preconditions and mechanism:** No EVM signer, tx builder, nonce manager, router integration; Privy EVM support unverified; bot idempotency keyed on slot; no chain column in any PG table; EVM has nonces and replacement txs.
- **Symptoms:** Same intent on two chains, nonce gaps, replaced txs read as dropped.
- **Detection today / missing telemetry:** None.
- **Blast radius:** EVM users.
- **Data-loss / correctness (invariant):** I1, I3, D7.
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Per-chain executor, nonce manager, intent table with chain.
- **Safe validation:** ft-1 harness.
- **Sources:** PA-11-04, PA-11-07

#### 7. Security and operations

##### FM-SO-01 · Abusive request pattern at the edge (candles flood) and over-tight mitigation
*P0 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.4 · score 21.6 (rank 1)*
- **Preconditions and mechanism:** 10-27 bot flood on /terminal/{mint}/candles with fixed to= caused the indexerd OOM loop; the emergency 40/10 s per-IP rule then blocked 252 real IPs (~300k blocks) for ~19 h because one terminal sends ~2,000 /candles/min; edge rules are not in the repo (PA-10-19).
- **Symptoms:** Blank charts for real users; OOM loop.
- **Detection today / missing telemetry:** None for the false-positive block (no canary or alert: CF-015). Missing: request-rate/shed alerts, edge-config in code.
- **Blast radius:** All users (edge); indexer.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Rule deleted 07:19Z 10-28; #4049 semaphores.
- **Existing mitigation:** Semaphores 24 global / 4 per mint, 503 after 500 ms; fingerprint rule; 'never re-add tight per-IP /candles limits'.
- **Proposed mitigation (design level):** Per-client fairness at the origin, edge-config as code, canary behind the edge.
- **Safe validation:** Replay the 10-27 request mix against staging; read-only: Cloudflare GraphQL by IP and minute (GET only).
- **Sources:** memory: indexerd-oom-flood-2026-10-27, security-audit 17 CF-014/CF-015, PA-10-19

##### FM-SO-02 · Expensive API endpoints without per-user limits
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.4 · score 7.2 (rank 57)*
- **Preconditions and mechanism:** Per-user rate limiting on only 54 call sites in 24 files; /portfolio/* (0 of 8) and /bots/* (1 of 41) have none and are the top cost routes; limiter fails open on Redis error; /wallets/{addr}/scan 4.1 s mean with RPC walk; /tokens/{mint}/exec-context is 47 % of volume, unauthenticated.
- **Symptoms:** Pool and CPU saturation from a few clients.
- **Detection today / missing telemetry:** Latency/error alerts. Missing: per-route budgets.
- **Blast radius:** All API users.
- **Data-loss / correctness (invariant):** D3.
- **Recovery today:** Self-heals.
- **Existing mitigation:** Group semaphores, upstream caps.
- **Proposed mitigation (design level):** Admission control per route class and user.
- **Safe validation:** Staging k6 against the three costly routes.
- **Sources:** PA-10-05, PA-10-12, PA-10-13, PA-10-09

##### FM-SO-03 · Secret leakage through a shared 89-key Secret and env inlining
*P0 · plausible · Confirmed [Verified] · blast 3 · detectability 0.2 · score 19.2 (rank 4)*
- **Preconditions and mechanism:** One Secret envFrom-ed by 7 Deployments including ws-server, st-ai and alt-fleetd; includes treasury seed, keystore master key, Privy secret (names only inspected); staging holds production secret equal values (security audit); agent permission rules and transcripts hold live credentials.
- **Symptoms:** A compromise of any one pod yields custody keys.
- **Detection today / missing telemetry:** None.
- **Blast radius:** All funds.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** Rotation (owner-run, unknown state).
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Split secrets per workload; custody keys only in signing workloads; rotate.
- **Safe validation:** Owner-run hash comparison per security audit 15 §7.
- **Sources:** PA-01-03, security-audit 01 §8 items 1,3,4, 17 AGT-001/002

##### FM-SO-04 · Over-privileged identities (CI cluster-admin, operator agents)
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.1 · score 16.2 (rank 10)*
- **Preconditions and mechanism:** CI uses a cluster-admin kubeconfig; guarded services can silently skip a roll; agents pre-approved for cluster-admin kubectl; SOPS SP and old admin cert not demoted/rotated.
- **Symptoms:** Supply-chain or credential compromise leads to full cluster control.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Everything.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Least-privilege CI, protected branches, rotate.
- **Safe validation:** Owner-run RBAC review.
- **Sources:** PA-01-13, security-audit 01 §8 items 3, 17 AGT-001/002/004

##### FM-SO-05 · Publicly exposed admin surfaces without source ranges
*P1 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.2 · score 14.4 (rank 14)*
- **Preconditions and mechanism:** Grafana, GlitchTip, Chatwoot web, st-support-public are LoadBalancers without loadBalancerSourceRanges; HTTP-only behind Cloudflare Flexible SSL.
- **Symptoms:** Brute-force or exploitation of admin UIs; cleartext origin traffic.
- **Detection today / missing telemetry:** None.
- **Blast radius:** Observability and support data.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** None.
- **Existing mitigation:** Passwords/OAuth on each.
- **Proposed mitigation (design level):** Source ranges or private access.
- **Safe validation:** Read-only: curl from outside is not needed; kubectl get svc.
- **Sources:** PA-01-05, security-audit 01 §8 item 5

##### FM-SO-06 · No network isolation (no NetworkPolicies, staging beside prod)
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.1 · score 16.2 (rank 11)*
- **Preconditions and mechanism:** Zero NetworkPolicies and Ingress objects; staging, prod and obs share a flat network, control plane and Prometheus; Redis/CH/PG-pooler reachable from any pod.
- **Symptoms:** Lateral movement from any pod; staging mistakes reaching prod stores (e.g. ft-1 tee pointing at prod pod IP F-013).
- **Detection today / missing telemetry:** None.
- **Blast radius:** Platform.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** None.
- **Existing mitigation:** Auth on some services.
- **Proposed mitigation (design level):** Default-deny policies.
- **Safe validation:** Lab cluster policy test.
- **Sources:** PA-01-04, F-013, F-014

##### FM-SO-07 · Malicious or malformed API/WS input
*P2 · plausible · Inferred [Inferred] · blast 2 · detectability 0.3 · score 5.6 (rank 66)*
- **Preconditions and mechanism:** No explicit inbound size on ws; no handler timeout; ~60 sub-router routes not enumerated; MCP live scope enabled with approvals off; OAuth refresh_reuse 2,182 vs 391 refreshes.
- **Symptoms:** Resource exhaustion or abuse.
- **Detection today / missing telemetry:** Partial.
- **Blast radius:** API/WS.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** None.
- **Existing mitigation:** Validation per route.
- **Proposed mitigation (design level):** Fuzzing, size limits.
- **Safe validation:** Staging fuzz.
- **Sources:** PA-08-09, PA-10-03, PA-10-16, PA-10-17

##### FM-SO-08 · Deployment-induced downtime across services
*P1 · observed in last 30 d · Confirmed [Verified] · blast 3 · detectability 0.6 · score 10.8 (rank 27)*
- **Preconditions and mechanism:** Indexerd freeze 5.6 s median / 269 s worst and a gap; botd Recreate; CH manifest on main would strand CH if applied (48 Gi vs 24 Gi); 103-commit drift on guarded services; manifest/image skew for botd.
- **Symptoms:** Price dark, signals gap, bots 0 replicas, CH unschedulable.
- **Detection today / missing telemetry:** Rollout alerts.
- **Blast radius:** All.
- **Data-loss / correctness (invariant):** I11.
- **Recovery today:** Patch/rollback.
- **Existing mitigation:** Rolling handover; startup probe window.
- **Proposed mitigation (design level):** Deploy gating, drift gate including data/, canary roll.
- **Safe validation:** Staging rehearsal.
- **Sources:** PA-03-11, PA-09-12, PA-01-01, PA-01-02

##### FM-SO-09 · Alert gaps and misleading alerts
*P1 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.3 · score 6.3 (rank 58)*
- **Preconditions and mechanism:** PersistTradeFailed text false for paper; manual persist failure has no alert; holder-walk syntax error not alerted; AiClaimsFailingClosed fires on any trip; RealtimeRoomFramesUndeliverable mislabel; SettledDays alert no pager; pg_stat_activity blind; Tempo OOM loop 43 d and Phoenix endpoint has no pod; 79 alerts firing, 11 critical.
- **Symptoms:** Alert fatigue, real failures silent.
- **Detection today / missing telemetry:** -
- **Blast radius:** Operators.
- **Data-loss / correctness (invariant):** -
- **Recovery today:** None.
- **Existing mitigation:** Alert tiers.
- **Proposed mitigation (design level):** Alert hygiene sprint; severity-routed paging; missing alerts per this matrix.
- **Safe validation:** promtool tests on rules.
- **Sources:** PA-09-01, PA-09-08, PA-07-11, PA-10-15, PA-08-05, PA-01-06, PA-07-23

##### FM-SO-10 · Ineffective recovery procedures (classifier-blocked patches, manual recipes)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 63)*
- **Preconditions and mechanism:** 10-29 botd fix needed the owner to run the patch (agent classifier blocked); CH full-disk recipe is a race against the writer; Redis fix required STS apply with OnDelete; no RTO/RPO or DR runbook.
- **Symptoms:** Slow recovery.
- **Detection today / missing telemetry:** -
- **Blast radius:** Operators.
- **Data-loss / correctness (invariant):** -
- **Recovery today:** Slow.
- **Existing mitigation:** Memory runbooks.
- **Proposed mitigation (design level):** Runbooks per row of this matrix; drills.
- **Safe validation:** Game-day on lab cluster.
- **Sources:** memory: botd-startup-probe-crashloop, ch-full-disk-deadlock-and-old-parts-lever, security-audit VND-004

##### FM-SO-11 · Observability stack failure (Tempo, GlitchTip PG 92 %)
*P2 · observed in last 30 d · Confirmed [Verified] · blast 1 · detectability 0.4 · score 3.6 (rank 88)*
- **Preconditions and mechanism:** Tempo CrashLoop 4129 restarts/43 d (OTLP exports go nowhere); glitchtip-pg 29.0/30 GB (Delete reclaim) will stop error tracking when full; query/part logs 7 d retention; MCP ch role blind to 23 % of bytes.
- **Symptoms:** Blind during incidents.
- **Detection today / missing telemetry:** infra_storage.
- **Blast radius:** Operators.
- **Data-loss / correctness (invariant):** -
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Fix and retain.
- **Safe validation:** Read-only.
- **Sources:** PA-01-06, PA-01-08, PA-07-03, PA-07-25

##### FM-SO-12 · Vendor and business-continuity cliff (Azure credit, single region/vendor)
*P1 · plausible · Confirmed [Verified] · blast 3 · detectability 0.4 · score 10.8 (rank 29)*
- **Preconditions and mechanism:** Startup credit ends ~Dec with no confirmed paid fallback; one region, one cluster, one vendor; reservation blocked.
- **Symptoms:** Whole-platform outage or forced migration.
- **Detection today / missing telemetry:** -
- **Blast radius:** All.
- **Data-loss / correctness (invariant):** D6.
- **Recovery today:** None.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** DR plan, cost plan.
- **Safe validation:** Tabletop.
- **Sources:** security-audit 17 VND-001/VND-004/VND-008, memory: azure-startup-credits-balance

##### FM-SO-13 · Health endpoint takes a PG connection; readiness flaps under pool saturation
*P2 · observed in last 30 d · Confirmed [Verified] · blast 2 · detectability 0.5 · score 6.0 (rank 64)*
- **Preconditions and mechanism:** /health (356k/7 d) acquires a PG connection and a Redis PING; returns 503 under saturation (402 times); mcpd readiness and external monitors depend on it.
- **Symptoms:** Pods marked unready exactly when load is highest.
- **Detection today / missing telemetry:** 5xx alerts.
- **Blast radius:** API tier.
- **Data-loss / correctness (invariant):** -
- **Recovery today:** Self-heals.
- **Existing mitigation:** None.
- **Proposed mitigation (design level):** Liveness without dependencies.
- **Safe validation:** Read-only.
- **Sources:** PA-10-14

##### FM-SO-14 · Supabase Data API / anon exposure unknown
*P1 · plausible · Hypothetical [Hypothesis] · blast 3 · detectability 0.1 · score 16.2 (rank 12)*
- **Preconditions and mechanism:** Security audit lists Data API state and anon key exposure as Unknown/P0 item to close.
- **Symptoms:** Direct table reads.
- **Detection today / missing telemetry:** None.
- **Blast radius:** User data.
- **Data-loss / correctness (invariant):** D4.
- **Recovery today:** -
- **Existing mitigation:** -
- **Proposed mitigation (design level):** Close and verify.
- **Safe validation:** Owner-run check.
- **Sources:** security-audit 01 §8 item 7, memory: supabase-rls-anon-exposure

### 4. Cascade map

Solid arrows are chains confirmed by an incident or by verified code on both ends; dashed arrows are inferred (one end verified, the link not traced or never exercised). Node text is the failure ID.

```mermaid
flowchart LR
WT[FM-PS-13 wbf-import and wt_walker writes]
CHF[FM-PS-01 CH disk full]
DL[CH deadlock: no merge, no DROP]
WQ[FM-PS-03 writer queue fill]
DROP[Rows dropped with frontier note]
GAP[FM-IN-05 gap and open breaks]
HEAL[Healers write only to CH]
CRED[FM-IN-09 Helius credits exhausted]
RF[FM-RM-01 Redis full]
IDEM[FM-RM-02 swap:idem fails open]
DS[Double swap, FM-BX-02 class]
USEQ[FM-RM-06 useq script aborts]
FACTS[FM-BX-17 facts and bell lost]
TOMB[FM-RM-04 tombstone write refused]
SNAP[Snapshot flush fails, HDEL skipped]
MIR[Registry mirror grows, cannot shrink]
CRASH[Indexer crash loop - staging 09-29, 10-11]
FLOOD[FM-SO-01 candle flood]
RT[FM-IX-02 read tasks pile up]
OOM[FM-IX-01 indexerd OOM]
FRZ[FM-IX-11 handover freeze and gap slots]
CU[Restart catch-up replay]
SAT[FM-IX-06 lane saturation, HOL]
LAG[Ingest lag p99 minutes]
STALE[FM-BX-03 stale signals]
PRICE[FM-IX-12 no SOL price, no writer]
API5[st-api 5xx, canary stale]
RECOMP[FM-PS-14 position-card recompute]
POOL[FM-PS-09 PG pool empty]
AUTH[FM-PS-09 auth read fails]
MONEY[Swap prepare and orders fail]
PERS[FM-BX-08 persist-after-land fails]
RAMPOS[RAM-only live position, no reconciler]
PGR[FM-PS-10 PG restart cold cache]
BOTD[FM-BX-18 botd rehydrate over probe window]
LOOP[botd 0 replicas 16 min]
EDGE[CF emergency per-IP rule]
BLOCK[Real users blocked 19 h]
KNOB[CH_* knob flip]
BLAG[FM-IX-13 broadcast lag]
RES[Global resync to all browsers]
RUNB[FM-RM-03 Redis restart without AOF]
BCMD[botcmd, tombstones, locks lost]
  WT --> CHF
  CHF --> DL
  CHF -.-> WQ
  WQ -.-> DROP
  DROP -.-> GAP
  GAP -.-> HEAL
  HEAL -.-> DL
  CRED -.-> HEAL
  CRED -.-> DS
  RF --> IDEM
  IDEM -.-> DS
  RF --> USEQ
  USEQ --> FACTS
  RF --> TOMB
  MIR --> RF
  RF --> SNAP
  SNAP --> MIR
  SNAP --> CRASH
  FLOOD --> RT
  RT --> OOM
  OOM --> FRZ
  FRZ --> CU
  CU --> SAT
  SAT --> LAG
  LAG -.-> STALE
  KNOB --> PRICE
  PRICE --> API5
  RECOMP --> POOL
  POOL --> AUTH
  AUTH --> MONEY
  POOL -.-> PERS
  PERS -.-> RAMPOS
  PGR -.-> POOL
  PGR --> BOTD
  BOTD --> LOOP
  FLOOD --> EDGE
  EDGE --> BLOCK
  SAT -.-> BLAG
  BLAG --> RES
  RES -.-> POOL
  RUNB -.-> BCMD
  RUNB -.-> MIR
  OOM -.-> PRICE
```

Legend: solid `-->` = confirmed (incident or verified code at both ends); dashed `-.->` = inferred or never exercised in prod. Not drawn: every node that depends on Redis also depends on FM-RM-09 (no auth).

**Reading the cascades that matter most.**

1. **Redis full → money guards off (FM-RM-01 → FM-RM-02/06/04; solid to the guards, dashed to the double swap).** One cause (the 2.8 GB registry mirror under `noeviction`) switches off three unrelated defences at once: `swap:idem` claims succeed on error, the per-user fact script aborts, and the session tombstone cannot be written. The loop closes on itself: a failed snapshot flush skips the HDEL that would shrink the mirror (staging 09-29 and 10-11 crash-loop). The step 'a retried manual swap lands twice' is Inferred: it needs a client retry inside the window, and no counter would record it (PA-12-01).
2. **ClickHouse disk full → drops → gaps → healers write into the same full store (FM-PS-01 → FM-PS-03 → FM-IN-05).** *Correction to the brief's example:* the chain 'writer stall → indexer queue → HOL → gRPC stall' is **not** supported. The writer queue is 100,000 entries with a durable WAL, and overflow is drop-plus-frontier-note (PA-03-16, PA-04-09); lane queues are fed by the receive task, not by the writer. What the traced code does support is: disk full → Code 243 on insert (staging 09-11 verified, prod never exercised) → queue fills → overflow drops (counted) → gap recorded → healers re-insert into the same full store, and every cleanup path (DROP, TTL merge) is blocked by the 1 MiB reserve. HOL/gRPC stall arises independently from restart catch-up (cascade 3). Healers also need RPC credits (cascade 2b: FM-IN-09 dashed).
3. **Restart → catch-up → lane saturation → stale signals (FM-IX-01 → FM-IX-11 → FM-IX-06 → FM-BX-03; solid to ingest lag, dashed to bot decisions).** The 10-27/28 saturation (59 k events, p99 lag 117–296 s) coincided with at least seven restarts; the trigger was replay load, not a hot token. A candle flood (FM-SO-01) fed an OOM loop via unbounded read tasks (FM-IX-02), and the edge mitigation then blocked real users. Each restart costs a 140–227 s standby boot, a freeze (median 5.6 s, worst 269 s) and a catch-up burst. Bot entries made on lagged frames are not rejected (I5, PA-09-09).
4. **Pool collapse → auth → money routes (FM-PS-14 → FM-PS-09 → require_auth → swap prepare; solid).** One recompute statement plus the tuner scan empties an 18-connection pool; auth makes two uncached reads before any handler, so the money routes fail at the gate; botd shares the same Postgres and its persist fails (paper observed, live inferred). A Postgres restart (FM-PS-10) and the global resync from broadcast lag (FM-IX-13) are inferred amplifiers.
5. **Deploy skew → botd loop (FM-BX-18; solid).** Slow Postgres at deploy minute → free-balance queries 7–8 s → rehydrate beyond the 5-min startup probe → SIGKILL → Recreate with 0 replicas (10-29 11:56–12:12Z). The live probe is hand-patched and main's manifest probes `/startupz` that the running image lacks (PA-09-12); the next apply re-opens the loop.

### 5. Cross-chain: does a second chain widen the blast radius under today's shared design?

'Widens' means: if a second chain (Robinhood Chain, EVM) were added to the current shared design (shared indexerd process, shared ClickHouse sort keys, shared Redis namespace, shared Postgres pool, shared Helius budget), the failure would affect more users, services or chains than it does today. 'Partly' = depends on the isolation option chosen in documents 15–17. 'No' = the failure is Solana-specific logic or single-service hygiene that a second chain neither enlarges nor reduces. The reason column is the row's cross-chain field in the CSV.

| ID | Widens? | Why |
|---|---|---|
| FM-BX-01 | No | command-bus duplicate; per-click claim logic is chain-agnostic. |
| FM-BX-02 | Partly | Solana-specific mechanism; EVM has a different (nonce/replacement) ambiguity that needs its own oracle. |
| FM-BX-03 | No | per-bot decision logic. |
| FM-BX-04 | Partly | any new executor inherits RAM state unless designed otherwise. |
| FM-BX-05 | Partly | a ledger per chain, but the in-memory design is the same. |
| FM-BX-06 | No | handled. |
| FM-BX-07 | Partly | EVM ambiguity classes differ (pending, replaced). |
| FM-BX-08 | Yes | the same Postgres pool and persist code would serve EVM bots. |
| FM-BX-09 | No | gas token differs but breaker logic is per bot. |
| FM-BX-10 | No | per-bot. |
| FM-BX-11 | Partly | a second provider path for EVM execution; shared RPC budget if the key is shared. |
| FM-BX-12 | Partly | EVM signing through Privy is unverified (PA-11-07); an outage hits both chains if shared. |
| FM-BX-13 | Yes | more bots on the same 20-connection pool. |
| FM-BX-14 | No | command lag per bot. |
| FM-BX-15 | Yes | a second replica double-runs bots on every chain. |
| FM-BX-16 | No | manual trade path per chain. |
| FM-BX-17 | No | fact delivery per user. |
| FM-BX-18 | No | deploy skew independent of chains. |
| FM-BX-19 | No | paper accounting. |
| FM-BX-20 | Yes | new row; exists only once an EVM execution lane exists (no EVM signer, nonce manager or chain column today). |
| FM-IN-01 | Partly | needs a resume anchor per adapter; EVM has no from_slot analogue, so the exposure is new, but it sits in the EVM adapter, not in Solana's. |
| FM-IN-02 | Partly | each adapter has its own stall mode; shared only if both feeds share one receive/watchdog path. |
| FM-IN-03 | Partly | per-chain filter churn; EVM log filters are static per contract set, so it grows only with wallet-tracked filters shared in one process. |
| FM-IN-04 | Yes | duplicate semantics must be defined per chain, and reorg re-delivery adds a new duplicate source on EVM into the same sort keys. |
| FM-IN-05 | Partly | omission accounting is per adapter; breaks tables and gap queues are shared today, so open-break volume would add. |
| FM-IN-06 | Partly | EVM ordering is (block, tx index, log index) with no slot; ordering key must be redefined per chain, lane-0 style pinning would reappear for router txs. |
| FM-IN-07 | No | malformed classes are per decoder; a second chain adds a decoder, not a larger blast for the existing one (unless it panics in-process, see FM-IX-08). |
| FM-IN-08 | Partly | EVM venues also upgrade; per-chain blast, but alerting and ratio checks do not exist for either. |
| FM-IN-09 | Yes | a shared Helius key couples chains; an EVM provider adds its own CU limits (PA-11-12) and healers for both would compete. |
| FM-IN-10 | Yes | a single provider per chain with no failover on EVM in ft-1 (PA-11-12) doubles the single-vendor exposure. |
| FM-IN-11 | No | failover gap is per adapter; EVM resume is block-number based and separate. |
| FM-IN-12 | No | Solana-specific (processed commitment); the EVM analogue is FM-IN-13. |
| FM-IN-13 | Yes | new row, exists only once an EVM lane is added; shared sort keys without tx_hash/chain would corrupt both. |
| FM-IN-14 | No | confirmed-slot gate is Solana-specific; the EVM finality gate is unbuilt (PA-11-15). |
| FM-IX-01 | Yes | a second chain's cards share the same heap (15.2 KB per card) and the same pod unless sharded. |
| FM-IX-02 | Partly | widens only if read paths of both chains run in one read runtime. |
| FM-IX-03 | Partly | new key space adds to the same maps unless budgeted per chain. |
| FM-IX-04 | Partly | EVM router/aggregator events would also pin to a lane-0 equivalent; separate process avoids it. |
| FM-IX-05 | Partly | sweeps scale with registry size across chains if the registry is shared. |
| FM-IX-06 | Yes | head-of-line blocking couples chains unless each has its own receive path and queues. |
| FM-IX-07 | Partly | EVM launchpads can burst; per-chain budgets are absent, so a burst competes for the same card budget. |
| FM-IX-08 | Yes | a poison event from either decoder kills the shared process. |
| FM-IX-09 | Yes | derived stores need chain-scoped identities (PA-11-03); inconsistency would cross chains for equal addresses. |
| FM-IX-10 | Partly | duplicate semantics repeat per chain; handover resume is per adapter. |
| FM-IX-11 | Partly | sharded indexers multiply handovers; a single shared one freezes both chains. |
| FM-IX-12 | Yes | any DDL-identity change in the shared writer blocks all chains. |
| FM-IX-13 | Yes | one shared broadcast buffer (16,384) and global resync serve all chains' events. |
| FM-IX-14 | No | a Solana holder-walk logic bug; the pattern (unalerted background-lane failure) recurs but the instance does not widen. |
| FM-IX-15 | Yes | shared ClickHouse concurrency and RPC budgets. |
| FM-PS-01 | Yes | shared disk and no per-tenant/per-chain quota; EVM data (holder snapshots cost 300x trade bytes on the EVM lane, PA-11-16) is a further tenant. |
| FM-PS-02 | Yes | all chains in one unreplicated instance; loss takes both. |
| FM-PS-03 | Yes | one writer path. |
| FM-PS-04 | Yes | a second chain's inserts add parts to the same MV fan-out. |
| FM-PS-05 | Yes | shared user and slot cap. |
| FM-PS-06 | Yes | shared memory budget. |
| FM-PS-07 | Partly | any chain written into the same ReplacingMergeTree keys needs the same defence; only Solana's days are affected today. |
| FM-PS-08 | Yes | rollups sort by mint without chain (PA-11-03), so drift and merges would cross chains for equal addresses. |
| FM-PS-09 | Partly | a second chain adds bots and APIs to the same pooler only if services are shared. |
| FM-PS-10 | Partly | shared Postgres, but the restart effect is the same size either way. |
| FM-PS-11 | No | pooling hygiene; independent of chain count. |
| FM-PS-12 | No | table hygiene; grows with bot volume, not chain count. |
| FM-PS-13 | No | tenant jobs are a governance gap, not chain related. |
| FM-PS-14 | No | a workload bug in one read path; chain-aware rows would multiply read size only if chain data is added to that table. |
| FM-PS-15 | Partly | shared API tier; more routes per chain would add permits and cost. |
| FM-PS-16 | No | credential bug. |
| FM-PS-17 | No | transport bug on one table. |
| FM-RM-01 | Yes | a second chain's mirror/registry keys go to the same instance with no chain id. |
| FM-RM-02 | Yes | the idempotency key has no chain namespace; a second chain's swaps share the guard. |
| FM-RM-03 | Yes | one Redis restart loses both chains' coordination and mirrors. |
| FM-RM-04 | Partly | session state is chain-agnostic, so exposure is the same; no extra blast. |
| FM-RM-05 | Partly | additional event classes per chain would lack counters unless designed in. |
| FM-RM-06 | Partly | more users means more lost facts; mechanism unchanged. |
| FM-RM-07 | Partly | more room traffic raises backlog pressure on the same subscribers. |
| FM-RM-08 | Yes | registry flush and hot-key rewrite grow with a shared mirror. |
| FM-RM-09 | Yes | a shared unauthenticated Redis exposes both chains' bot commands. |
| FM-RM-10 | Partly | more bots mean more lag; separate streams per chain would isolate. |
| FM-RM-12 | Yes | new row; latent collision (price:updates drops EVM addresses; EVM addresses alias across EVM chains). |
| FM-RM-13 | Partly | room snapshots per chain share the unreliable watermark design. |
| FM-SO-01 | Yes | a second chain's token pages are new unauthenticated cost surface on the same origin. |
| FM-SO-02 | Partly | more routes and data per chain on the same pool. |
| FM-SO-03 | Yes | EVM signing keys would join the shared Secret unless split. |
| FM-SO-04 | Partly | the number of signing identities grows; CI and agent privileges do not. |
| FM-SO-05 | No | independent of chains. |
| FM-SO-06 | Partly | more workloads in the same flat network. |
| FM-SO-07 | Partly | new inputs (EVM addresses, ABI data) add parsing surface. |
| FM-SO-08 | Partly | per-chain deploy units reduce coupling; a shared binary widens it. |
| FM-SO-09 | Yes | alerts have no chain label; a second chain's failures would be indistinguishable from Solana's. |
| FM-SO-10 | No | process gap. |
| FM-SO-11 | No | observability stack hygiene. |
| FM-SO-12 | No | vendor concentration, not chain. |
| FM-SO-13 | No | health endpoint design. |
| FM-SO-14 | No | user data exposure independent of chains. |
| FM-WS-01 | Partly | more users and rooms enlarge the storm; shape unknown. |
| FM-WS-02 | No | client/transport behaviour, independent of chain. |
| FM-WS-03 | No | per-session mechanism. |
| FM-WS-04 | Partly | new frame classes per chain would inherit the gap unless counters are added. |
| FM-WS-05 | Yes | every ws pod receives the whole room:events firehose, so a second chain's events add to every pod's ingress. |
| FM-WS-06 | No | auth path unchanged by chain count. |
| FM-WS-07 | No | connection-flood exposure does not depend on chains. |
| FM-WS-08 | Partly | room cap and warm set are shared; more tokens compete for 2,000 rooms. |
| FM-WS-09 | No | browser-side. |
| FM-WS-10 | No | deploy coupling to the indexer, not to chains. |

Totals: Yes 32, Partly 37, No 33 of 102. [Inferred]

What drives the 'Yes' answers (these are the shared planes a second chain would load; they, rather than raw volume, set the isolation decision; doc 11 §B7 measured Robinhood at about 7 % of Solana's trade-row rate, stale from 09-14):

- **One indexer process, one receive path, one lane 0, one memory heap** (FM-IX-01/04/06): a second chain's cards, pinned multi-event txs and replay bursts share fate with Solana unless it gets its own process or shard.
- **One ClickHouse instance and one disk, no backup** (FM-PS-01/02/04/05): a second chain adds tenants to the unreplicated store, and most `pulse.*` sort keys have no chain axis (PA-11-03), so equal EVM addresses on two EVM chains merge.
- **One Redis, no chain id, no auth** (FM-RM-01/09/12): every key and channel is bare; `price:updates` parsing drops EVM addresses; the 85 %-full instance is the shared bus.
- **One Postgres pool of 20 server connections, no `chain` column** (FM-PS-09, FM-BX-20, PA-11-04): bot idempotency is keyed on `slot`.
- **One Helius budget and no second vendor** (FM-IN-09/10): an EVM provider adds its own unknown CU limits (PA-11-12); healers for both chains would compete if the budget were shared.
- **Rows that are new, not widened:** FM-IN-13 (reorg/finality) and FM-BX-20 (cross-chain state mismatch) exist only once an EVM lane exists; FM-RM-12 is a latent collision, zero today.

### 6. Failure modes named in the brief that could not be assessed

| Brief item | Why not assessed | Evidence that would settle it (safe) |
|---|---|---|
| Reconnect storms at production scale (WS) | Prod has ~26 `/ws` and 4 `/pulse` sessions; no storm shape exists to measure (PA-08 §1.8) | Staging load test with N simulated sessions against a staging ws-server and indexer-tee; read-only: connect/min series around a deploy at higher traffic |
| Poison events that crash processing | No incident recorded; no quarantine path found; not exercised | Staging build with a panicking-fixture tx replayed through the tee; grep 30 d of Loki for repeated last-slot crashes |
| Hot-token burst and mass token creation | No hot-token or launch-burst event in the 7-day window; no per-mint rate metric (PA-03 §9) | Per-mint counter in a staging build; 5-min Loki/ClickHouse GROUP BY mint,slot-bucket sample during the next burst; synthetic 10x fixture on tee |
| Lock contention (measured) | Only overlap of slow handler calls with sweeps was measured; no lock profile | tokio-console or pprof on a staging indexerd under tee load |
| Disk I/O saturation on ClickHouse and Redis nodes; NIC saturation | No node-level IOPS/throughput series collected in waves 1–2 | Azure Monitor disk/NIC metrics for chpoole4 and dataarm8 (read-only), `iostat` in the pod on staging |
| Chain reorgs and finality on the target chain | Robinhood block time and reorg history undocumented; ft-1 is stale at 2026-09-14 (PA-11-10/11) | Parent-hash discontinuity histogram from a provider for 7 days; sequencer feed capture |
| Cross-chain transaction state mismatches (execution) | No EVM executor, nonce manager or signer exists on main (PA-11-07) | Design review of the EVM executor once built; ft-1 harness |
| Insufficient funds for fees on an EVM chain (ETH gas) | No EVM bot wallets or fee policy exist | Fee model in doc 11 Part C answers |
| DDoS and edge posture | Cloudflare rules, rate limits and WAF events are not in the repo; the zone token was not used (PA-10-19) | GET-only Cloudflare GraphQL/rulesets by the owner token |
| Publicly exposed databases (Supabase Data API, anon key) | Unknown per security audit; cannot be proved from inside the cluster | Owner-run checks in security-audit `15 §7` |
| Secret leakage in transcripts, images and the frontend bundle | Only key names reviewed; rotation state unknown | Owner-run hash comparison and rotation evidence |
| Postgres long transactions and lock waits under application roles | `pg_stat_activity` and `pg_stat_statements` are blind for the `postgres` role (PA-07-23) | Read access as the application role in a read-only transaction, or Supabase logs |
| Live-bot persist failures over 7 days (FM-BX-08) and frequency of status-read NotFound (FM-BX-02) | Loki query timed out; no cause counter exists | Chunked Loki queries by hour; a counter for NotFound causes in a staging build |
| Slot-status gate release rules when the feed stalls (FM-IN-14) | `confirmed_gate.rs` release/timeout behaviour not traced in wave 1 | Source read at `d0dc05d9a` plus a staging block test |
| Provider failover timing and gap | Failover never fired in prod (`stream_provider_failovers_total` empty) | Staging fault-proxy drill |
| Browser-side duplicate rendering and CPU | No client profiling data; telemetry `trimReport` drops anomalies first | Real-user monitoring sample with long-task attribution |
| Whether alerts reach a human (pager path end to end) | 79 alerts firing, 11 critical; no test of routing in this audit | `alerts_get` history and a synthetic page test by the owner |
| Postgres PITR / ClickHouse recovery point | Unknown per security audit (VND-004) | Owner-run restore drill on the lab cluster |

## Findings table

New findings from synthesising documents 01–11. (The failure rows above are catalogued in the CSV and are not repeated here.)

| ID | Severity | Status | One line | Evidence |
|---|---|---|---|---|
| PA-12-01 | P1 | Open | Redis-full is a single common cause of at least four independent guard failures (swap:idem fail-open, useq script abort, tombstone write refused, botcmd XADD refused); none of the guards is fail-closed and none has a counter for 'failed open' | FM-RM-01/02/04/06; PA-06-02/04/07/17 |
| PA-12-02 | P1 | Open | Detectability is lowest where consequences are highest: 9 of the top 20 rows have detectability <= 0.3 (money-path and security rows); the platform has 79 firing alerts but none for them | ranking table; PA-09-08, PA-06-02, PA-06-13 |
| PA-12-03 | P1 | Open | Four capacity cliffs fall inside one fortnight: Redis full in about 1.7 days, ClickHouse disk in about 3 days, Helius credits in about 7.9 days, Azure startup credit around December; each has a manual recovery that assumes the others are healthy | PA-06-01, PA-07-02, PA-05-19, security-audit VND-001 |
| PA-12-04 | P2 | Open | Recovery paths are coupled: ClickHouse and gap recovery depend on RPC credits that are 83 % consumed by background lanes, and the same RPC decides whether a buy landed (EX-02); a credit event during a ClickHouse recovery removes both the healer and the status oracle | FM-IN-09, FM-BX-02, FM-PS-01; PA-02-05 |
| PA-12-05 | P2 | Open | 'Validate in staging' is unsafe as a default: staging shares the AKS control plane, network, Prometheus, the prod tee and (per the security audit) secret values with prod; every drill in this matrix that injects faults should run on the lab cluster | PA-01-04, F-013, F-014; security-audit 01 §8 |
| PA-12-06 | P2 | Open | The confirmed-slot gate holds rows in the ClickHouse writer until a slots-only feed confirms; the held-rows bound and release timeout when the slot-status stream stalls were not traced, and slot-status has no fallback | FM-IN-14; PA-02-02, PA-02-03 |
| PA-12-07 | P3 | Open | No poison-event quarantine in the ingest path; a lane panic re-raises through the supervisor and the replay band re-reads the same tx after restart | FM-IX-08; laser.rs:5120-5140 via doc 03 |

## Measurements not available (and the safe way to collect each)

| Measurement | Needed for | Safe collection |
|---|---|---|
| Per-boundary duplicate rate on the live lane | FM-IN-04, FM-IX-10 | Counter in a staging build; read-only J9 sample on three recent days |
| Frequency of status-read NotFound by cause on the buy path | FM-BX-02 | Counter in staging; Loki chunked query for 'resign' logs by hour |
| Live `PersistTradeFailed` count over 7 days | FM-BX-08 | Chunked Loki queries (the single 7-day query timed out) |
| Slots uncovered in live consumers per reconnect | FM-IN-01 | Join `resume_subscribes` with `restart_gap` rows and card-level gap markers |
| Pool idle==0 duration per pod | FM-PS-09 | Prom `min_over_time` of the pool gauge at 1-minute steps |
| Redis headroom days and fail-open claim counter | FM-RM-01/02 | Exporter slope; counter in staging build |
| Per-database ClickHouse bytes and growth for all databases | FM-PS-01 | In-pod `clickhouse-client` SELECT on `system.parts` (MCP role is blind to 23 %) |
| Node-level disk and NIC throughput | section 6 | Azure Monitor read-only |
| Time from alert to human acknowledgement | FM-SO-09 | `alerts_get` history |

## Unresolved questions

- Which detectability numbers are too generous? Each is an estimate; the owner of each alert should confirm or lower it (ranking is sensitive to them: lowering FM-IX-01's from 0.8 to 0.5 moves it into the top 10).
- Is the ClickHouse writer queue ever backpressured into the receive path in any configuration, or is overflow always drop-plus-frontier? (This document assumes the latter per PA-03-16.)
- Has `swap_idempotency::claim` ever failed open in prod (needs a counter that does not exist), and is the idempotency key mandatory from the frontend for every manual swap?
- What restarted Postgres at 2026-10-29 14:54:14Z?
- Which of the top-20 security rows (FM-RM-09, FM-SO-03/04/06/14) are already being closed under the security-audit P0 programme, and in what order relative to the data-plane rows here?
- Product answers needed from Anand for the cross-chain rows are the 15 questions in document 11 Part C; none are repeated here.

## Reproducible commands/queries (read-only, with window and expected shape of output)

All numbers in this document come from waves 1; no new queries were run. To re-derive the inputs a reviewer most needs:

```
# ranking: open the CSV, sort by score desc (score = severity weight x likelihood weight x blast x (1 - detectability))
# (use a CSV-aware tool, fields contain commas; the score column is `score`, the rank column is `rank`)
# Redis full headroom (expected ~0.5-0.6 GB left, slope ~0.34 GB/day): exporter series redis_memory_used_bytes / redis_memory_max_bytes
# ClickHouse local disk (expected ~445 GB free at 18:13Z 10-29, ~150 GB/day): kubelet_volume_stats_available_bytes{persistentvolumeclaim="clickhouse-data-clickhouse-0"}
# Pool idle==0: min_over_time(<pool idle gauge>[1m]) by pod, 17:00Z-18:10Z 10-29 (expected zero at 17:51Z for botd)
# Settled-day duplicate keys (expected 13): st_indexer_integrity_duplicate_days
# Lane saturation (expected 5k-73k per 6 h since 10-27): increase(st_indexer_ingest_queue_saturated_total[6h])
```

