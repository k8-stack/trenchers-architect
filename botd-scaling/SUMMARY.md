# st-botd horizontal scaling audit: end-to-end summary

Date 2026-10-26. Evidence at origin/main e761296ac (prod). Audit only. Linear: TRE-8103.

## 1. What st-botd is today (01, 03, 03c, 03d)
st-botd is one Rust process per region (prod: one pod, `replicas: 1`, `Recreate`, 40 s grace, PID 1, no preStop/PDB/HPA).
It runs a BotEngine that holds one tokio task per Active bot (~5.5 millicores each). Side loops in the same process:
reconcile every 10 s (DB desired set vs local tasks), dormancy sweep 30 s, funding watcher 10 s, wallet-balance
consumer, heartbeat row, fleet stats 5 s, status key every 2 s, events publisher. st-api is the control producer:
it writes bot rows in Postgres and XADDs Spawn/Stop/Restart/Close/Open/Hold/Archive commands to Redis stream
botcmd:{region}; botd consumes them in group "botd". Status flows back through one Redis key botd:status:{region}.

Five kinds of state: the FSM state in Postgres (Draft/Funded/Active/Paused/Archived), run_state (running/sleeping),
ownership (NONE anywhere), spendable SOL (per-user ledger in RAM; Redis backend exists but is not enabled in prod;
per-bot-wallet and paper ledgers are always RAM), and trades/positions/fees in Postgres.

Money path: signal -> admission -> reserve SOL in the RAM ledger -> build swap -> sign (Privy signMessage or
in-process custodial key) -> submit to landing rails -> confirm (30 s window) -> read fill -> record_buy
(trade row, position upsert, fee row, three separate writes) -> confirm reservation. Sells first take a durable
claim row (bot_sell_claims), then the same path; sell recovery re-broadcasts the same bytes and waits up to 120 s
for finalized-height proof before declaring "not landed". Buys have no claim row and no proof requirement.

What keeps a single replica safe: only the manifest. The two boot guards key off REPLICA_COUNT, which defaults
to 1 and is set nowhere; the heartbeat cross-check only logs.

## 2. Confirmed money defects at ONE replica (02, 02b, 04 S1-S16)
S1 CRITICAL: after blockhash expiry the buy path asks "did it land?"; HTTP error, 429, parse error or processed-only
are all mapped to NotFound, and the executor re-signs with a NEW signature up to 3 times. If the first landed, the
user buys twice; only the second is tracked.
S2 CRITICAL: when every landing rail fails, including a 10 s transport timeout after the bytes were sent, the error
has no "may still land", so the classifier refunds the buy reservation or releases the sell claim. The tx can land
anyway; the bot then buys or sells again.
S3 HIGH: record_buy/record_sell are three non-transactional writes; a crash between them leaves a trade with no
position (never repaired) or a fill with no fee row.
S4/S5 HIGH: trade_id lives only in RAM; the attempt row is fire-and-forget before submit. A landed buy whose
persist fails is RAM-only, not rehydrated after restart; nothing adopts orphan tokens.
S6 HIGH: SIGTERM drain gives tasks 30 s, the confirm window is 30 s with no shutdown check, k8s grace is 40 s.
A buy submitted just before a deploy can land after its task was aborted, unrecorded.
Lesser: S7 committed-pending reservations never clear until restart (under-buys); S8 sell persist failure keeps the
claim 600 s then re-sells; S9 realised fee INSERT has no unique key under pool retry; S10/S11 custodial and
per-bot-wallet withdraw are allowed while the bot is Active (own-wallet withdraw checks only Delegated); S12 write-off
deletes a position the task still holds; S13 a dropped Restart pair leaves stale config forever; S14 funding watcher
flips Draft->Funded without CAS; S15 task never re-reads wallet state (sweeping); S16 st-api seq is wall-clock per pod.

## 3. What breaks at TWO replicas (03, 04 M1-M16, 05)
M1 root cause: reconcile desires every runnable bot in the region and spawn_bot checks only local maps. Within
10 s both replicas run every bot. No log or metric notices.
M2/M3: each replica has its own RAM ledger, so one wallet is spent twice; the Redis ledger would not help
per-bot-wallet or paper bots (hard-coded InMemory).
M4: both boot guards pass; kubectl scale to 2 is silent.
M5-M7: consumer name is "{region}-1" on every pod, so each command lands on a random replica; XAUTOCLAIM min-idle 0
steals peers' pending entries; the seq fence is per process; manual Close/Open on a non-owner is dropped and ACKed.
M8: one status key, last-writer-wins; UI flaps; a dead replica is hidden.
M9 CRITICAL: archive fence is acknowledged by a replica that does not run the bot, so the coordinator sells, waits
300 blocks and sweeps the wallet while the real owner keeps buying.
M10-M14: dormancy wake races, paper double-run (double points), per-task rebuy guards, Stop stops one copy only,
rolling updates overlap engines with no handover.
Architectural (would survive naive fixes): the grounding model assumes one engine per user wallet (R23 not built);
region is the only partition key; no financial write carries an epoch; control plane is not owner-addressed;
points dedupe per fact.

## 4. Recommendation: Option E hybrid (06)
A fenced lease in Postgres (bots.owner_instance, owner_epoch, lease_until; conditional UPDATE claim, renew every
10 s, release on stop/drain) with the epoch stamped on every durable financial write and archive ack, so a zombie
cannot write. A durable bot_buy_intents row committed BEFORE signing (doubles as cross-process rebuy guard and
restart adoption source). Placement by user_id via rendezvous hash over live heartbeats, so all of a user's custodial
bots live in one process and the RAM ledger stays correct without R23; workers filter by placement. Control
consumer = pod name with forward-to-owner; per-instance status keys merged in st-api. Rejected: Redis locks as
ownership, a separate execution coordinator, HPA, enabling the Redis ledger instead of ownership.

## 5. Roadmap (07) and tests (08)
P0 evidence (metrics per NotFound cause and rail error class, orphan report, decrypt SOPS values).
P1 single-replica hardening (proven absence before re-sign, per-rail outcome class, awaited attempt row,
transactional persist + fee unique key, drain waits for in-flight, grace 120 s).
P2 replica awareness (instance_id = POD_NAME, enforcing heartbeat guard, per-instance status, per-pod consumer).
P3 fenced lease + buy intent + owner routing, 7 days shadow then enforce at 1 replica.
P4 user_id placement + worker sharding; REPLICA_COUNT guard retired only here; 7-day staging soak at 2 with chaos.
P5 prod replicas 2 then 3, RollingUpdate maxSurge 1 / maxUnavailable 0, PDB, no HPA.
Tests: invariants I-OWN, I-WALLET, I-INTENT, I-UNKNOWN, I-ATOMIC, I-ROUTE, I-DRAIN; a two-engine harness
(testcontainers Postgres + Redis, mock RPC/rails) that does not exist today; T1-T18 mapped to phases.

## 6. Verdict (09)
NOT SAFE to run more than one replica. SAFE only when P1-P4 are complete with their soaks and tests green.
Insufficient evidence: prod SOPS values, Loki frequency of S1/S2, bots-per-user distribution, tx_cost_resolver at N,
Privy behavior for sweeping wallets.
