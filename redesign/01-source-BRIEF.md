# Phase 1 Brief — Source (hand this to a fresh session)

**Written:** 2026-09-23
**For:** a new Claude session that will research Phase 1 and **explain it to Anand as it goes**.
**Output file:** `architect/redesign/01-source.md` (you write this; it does not exist yet).

---

## 0. Read these first, in this order

1. `architect/redesign/HANDOFF.md`: why this program exists, the 24 defects, the mistakes
   the last session made. **Section 6 (mistakes) is mandatory reading.**
2. `architect/redesign/00-plan.md`: the plan. Section 2 defines "understood" and the evidence
   standard; section 6 lists the ground rules. Both bind you.
3. Then come back here.

---

## 1. Your job in one paragraph

Work out **how chain data reaches us at all**, from Helius to the moment a raw transaction
is handed to a decoder. Do it from **code and live production only**, never from docs or
memory. **Teach Anand as you go**: he follows along step by step and should come away able
to explain the source layer himself. At the end, write `01-source.md`. **No code changes, no
fixes, no PRs.** If you find a new defect, record it and leave it alone.

---

## 2. How to work with Anand (important)

This phase is **sequential and followable**, not a finished report dropped at the end.

- Go in small steps. After each sub-topic in section 4, **stop and explain what you found**
  in plain language: what the component is, why it exists, and what surprised you. Then ask
  whether to continue or dig deeper.
- Explain like a senior engineer walking a colleague through the system: concrete, with the
  actual file, the actual config value, the actual production number. Use a small ASCII
  diagram when it helps.
- Separate clearly what you **CONFIRMED** (read in code *and* seen live), what you
  **INFERRED** (read in code, not observed), and what is **UNKNOWN**.
- If something is ambiguous, say so. "I could not determine X" beats a confident guess.
- Do not use parallel agents for the research itself: Anand wants to follow it. You may use
  an agent for a pure file-location sweep if it saves real time, but you read the code yourself.

---

## 3. Environment traps: read before touching anything

- **The local `main` checkout at `/home/anand/TrenchersAI/solana-terminal` is ~2,757 commits
  behind and has uncommitted changes. Do NOT read code from it.** Production runs
  `origin/main` at **`58625438f`**. Make a read-only worktree and read from there:
  ```
  cd /home/anand/TrenchersAI/solana-terminal
  git fetch origin
  git worktree add /tmp/claude-phase1-src 58625438f   # or your scratchpad dir
  ```
  Before citing any `file:line`, confirm that `58625438f` is still what prod runs by reading
  the image tag off the live indexer pod.
- **kubectl:** production is `--context franktrench-production-admin -n trenchers`. Staging
  is the same context with `-n staging`. ft-1 is `--context trenchers-testing`.
  **Read-only.** Use `get`, `describe`, `logs`, and `exec` for reading only. Never `apply`,
  `edit`, `delete`, or restart anything.
- **Ops MCP** (`mcp__trenchers-ops-ro__*`) gives read-only Prometheus (`prom_query`), Loki
  (`logs_query`), ClickHouse (`ch_query`), and Postgres. Prefer the `-ro` server.
  - `prom_discover` ignores its pattern argument. Enumerate with
    `count by (__name__) ({__name__=~"<regex>"})`.
  - Always filter `namespace="trenchers"`. A bare `sum()` silently includes staging.
  - `increase()` across a pod restart lies. Confirm with an instant query.
  - Do not run more than about 3 `ch_query` calls concurrently (known proxy flake).
- **An absent Prometheus series usually means the event never happened**, not that no code
  path exists (series are created on first increment). Grep for the call site before calling
  any metric dead. This exact mistake cost the last session a day.
- **Never run cargo locally.** You should not need to build anything in this phase.
- Before writing any file, read it first if it exists. The last session overwrote a
  5,741-line doc by assuming.

---

## 4. Scope: what Phase 1 must answer

Work through these roughly in order. Each is a checkpoint where you pause and explain.

### 4.1 The live topology, read from production first
- Which pods ingest chain data in prod right now (indexer, tee, anything else)? What image,
  replicas, and node?
- Dump the **live env** of the indexer and the tee (`kubectl get deploy -o yaml`, the
  configmaps, and the env referencing secrets; **never print secret values**). Every
  source-related variable goes in a table: name, code default, live prod value.
- Draw the actual path: Helius → ? → indexer. Is there a tee in between? Does staging or
  ft-1 consume the prod tee? (Memory says ft-1 hard-codes a prod pod IP. Verify it.)

### 4.2 Helius LaserStream
- Which streams and subscriptions do we open? What filters (programs, accounts, commitment
  level)? How many connections?
- Where is the subscribe request built (`file:line`)? List every program id in the filter
  and **map each one to a venue name**. Any venue we decode but do not subscribe to, or
  subscribe to but do not decode, is a finding.
- What does a raw message contain? Capture one real one if there is a safe way (the
  `laserstream_verify` binary, logs, or a debug endpoint). Otherwise describe it from the proto.

### 4.3 The tee
- `crates/st-indexer/src/bin/tee_source.rs`, `tee_sink.rs`, `proto/tee.proto`. What does it
  do, who connects to it, and what happens to its consumers on a prod indexer rollout?

### 4.4 Ordering, duplicates, guarantees
- What ordering do we actually get from Helius, and what does our code *assume*?
- Are duplicates possible (reconnect overlap, the tee plus direct)? Where are they
  deduplicated, if anywhere?
- Commitment level: processed, confirmed, or finalized? What happens to a trade whose slot
  is later skipped or forked?

### 4.5 Resume and reconnect
- `ST_RESUME_FROM_SLOT` and friends: what they do and their live values. Memory says prod
  pins `ST_RESUME_FROM_SLOT=0` as a kill switch after an outage. Verify it and explain
  **what we lose on every restart** because of it.
- The reconnect loop: backoff, how it detects a dead stream, and how long a silent stream can
  sit before we notice.
- Measure the blackout per indexer deploy from live metrics or logs, and compare it with the
  60–90s estimate in memory.

### 4.6 Gap detection and healing
- `pulse.ingest_breaks`, `slot_expected`, the watermark: where each is written (`file:line`),
  what it means, and what reads it.
- Query prod: how many breaks in the last 7 days, how long, and did anything heal them?
- Is there any backfill path (RPC, `getSignaturesForAddress`, etc.)? Is it on, and does it work?

### 4.7 Any other source
- RPC usage inside the ingest path (decimals, metadata, balances), the SOL price feeder,
  anything else that injects chain-derived data outside LaserStream.
- `crates/st-indexer/src/coverage.rs` and `chainmeta.rs`: what they are.

### 4.8 Trace one real record
- Pick one real trade from the last hour in `pulse` (ClickHouse). Follow it with actual
  values: slot, signature, block time, when we received it, when it was written. Report the
  latency from chain to ingest if it is measurable.

---

## 5. Starting pointers (unverified: confirm each one before relying on it)

Files on `origin/main` that mention LaserStream, resume, ingest breaks, or slot_expected:

- `crates/st-indexer/src/bin/st-indexerd.rs`: the indexer daemon (large file)
- `crates/st-indexer/src/bin/tee_source.rs`, `tee_sink.rs`, `proto/tee.proto`
- `crates/st-indexer/src/bin/laserstream_verify.rs`
- `crates/st-indexer/src/coverage.rs`, `chainmeta.rs`, `consistency_jobs.rs`, `daemon_metrics.rs`
- `crates/st-config/src/lib.rs`: env/config definitions
- `docs/architecture/st-indexerd.md`: **a doc, so it may be wrong.** Use it as a map only
  and check every claim against code.
- Memory notes worth checking against reality (not trusting): Helius LaserStream is the
  default, prod runs "LaserStream-max", ft-1's tee endpoint is a hard-coded prod pod IP,
  there is a staging indexer ingest toggle (direct Helius vs prod tee), and
  `ST_RESUME_FROM_SLOT=0` is pinned.

---

## 6. What `01-source.md` must contain

Follow the "understood" standard in `00-plan.md` section 2:

1. **Topology**: the real diagram with pods, connections, and ports, as read from prod.
2. **Config table**: every buffer, cap, TTL, interval, and flag, with code default
   (`file:line`) and live prod value.
3. **Subscription map**: program id → venue → subscribed? → decoded?
4. **One real record traced** with actual values.
5. **Guarantees**: ordering, duplicates, commitment, forks. What we get versus what the
   code assumes.
6. **Failure modes**: for each, how it fails and **what that looks like from outside**.
   "It looks fine" is a finding.
7. **Defects found**: recorded, not fixed, each labelled CONFIRMED, INFERRED, or UNKNOWN.
8. **Open unknowns**: what you could not determine and why.
9. **WHAT THIS DESIGN ASSUMES**: the invariants the source layer relies on that could
   silently stop being true (program upgrades, a new venue, Helius behaviour changes, volume
   growth). **This is the most important section.** Phase 10 is built from it.

Every code claim cites `file:line` at `58625438f`. Every production claim includes the query
and its result.

---

## 7. Done means

- `01-source.md` is written, and every section in 6 is present.
- Anand has had each sub-topic in section 4 explained and can ask questions about it.
- Nothing in the codebase or cluster was changed.
- Then stop. **Do not start Phase 2.** Anand decides when.
