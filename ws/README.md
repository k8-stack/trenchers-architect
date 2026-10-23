# architect/ws — the WebSocket / live-terminal program

**Started:** 2026-10-02. **Owner:** Anand. **Goal:** *an open terminal never silently stops* — chart, tape, stats keep moving on any trading mint, and when they stop we know before the user does.

This folder is the single record for the WS program. **Nothing WS-related goes into `architect/redesign/` from here on** (that program is the chain→pixel understanding track; it keeps its own findings F-NNN and stays untouched).

| File | What it is |
|---|---|
| `00-phases.md` | The phases, what each delivers, its gate, and who does it |
| `METRICS.md` | **Every metric** on the WS path: existing (inventoried per hop) and new (name, labels, where recorded, why, how to read, status, results) |
| `FINDINGS.md` | WS defects ledger, IDs `WS-NNN`; carries the verified status of the 09-21 audit's F1..F38 and the redesign's F-112 |
| `LOG.md` | Chronological record of every action: reads, decisions, PRs, deploys, numbers |
| `live-terminal-reliability-plan.md` | The plan (moved from redesign/ 2026-10-02) |
| `w1-g1-design.md` | G1 mechanism, the 2,000 cap, the G1 plan (moved from redesign/) |
| `phase1/` | Phase 1 (observability): `SPEC.md` (the brief every agent got), one `<agent>-report.md` per agent |

Reference docs that stay where they are (linked, not copied, so they cannot drift): `architect/websocket-reliability-audit-2026-09-21.md` (52 failure modes), `architect/realtime-target-architecture-2026-09-18.md`, `architect/prod-ws-observability.md`, `docs/architecture/st-ws.md`, `st-ws-server.md`, `st-indexerd.md` ("Room lifecycle and the ingest gate"), `st-common.md` (§9 ws metrics, `metrics_realtime.rs`), `st-rt-canary.md`.

## Rules (same as the program that found the 172 defects, because they worked)
1. **Verify, never recall.** Code (`origin/dev`) and production are the only sources; every claim carries `file:line` or the query and its result.
2. **Observe before changing.** Phase 1 is measurement only; a fix lands only after its number exists and has been read.
3. **A metric is not done until it is read in production** and the reading is written in `METRICS.md` next to the reason it was added.
4. **Absent is not zero.** Every series present at boot; closed label sets; no per-mint/session labels.
5. **Unknowns stay visible** — `FINDINGS.md` "Open unknowns"; never fill a gap with a plausible guess.
6. **Ledgers in the same turn** — `METRICS.md`, `FINDINGS.md`, `LOG.md` updated when the thing happens, never later.
