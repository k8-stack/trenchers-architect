# ADR-015: Multi-chain lives on one trunk behind the registry

**Status:** Accepted, rev 2 (2026-09-14). New.

## Context
- **Branch divergence:** `origin/robinhood` and `origin/main` diverged at `232a2f0c2` (2026-09-09), with 342 commits unique to main and 309 unique to robinhood (B preface).
- **Robinhood lacks prod fixes and pins:** the resume `HeadUnknown` fallback, `ST_RESUME_FROM_SLOT=0`, and the gap-heal and persistence fixes. Deploying it as prod would re-arm the 2026-09-09 outage.
- **Migration numbers collide:** `0051`–`0055` mean different files in the two trees.
- **The FE is split the same way:** hood code exists only on `origin/ft-1`, 401 commits behind `dev` (C preface).
- **Documentation gap:** rev 1 of this package itself mistook the branch for prod.

## Decision
1. No long-lived per-chain branches. Chain support merges to `dev` → `main` behind the registry and runtime flags. Chains ship dark (registry `enabled=false`) until parity gates pass.
2. **Robinhood reconciliation is migration Stage 0:**
   - rebase or merge onto `main`;
   - renumber `pulse_evm` migrations into a separate migration directory with a chain-family prefix, so numbering cannot collide;
   - keep the prod pins;
   - add CI that fails when the same migration version exists with different content (memory: migration-version-collisions).
3. The architecture package pins SHAs per tree in every revision.

## Alternatives considered
- **Keep a chain branch until "done":** divergence grows daily (106 commits in 2 days).
- **Fork crates per chain:** that is the problem ADR-006 removes.

## Why
A platform cannot be multi-chain if each chain lives in a different codebase.

## Consequences
- A painful one-time merge.
- Feature flags for dark chains.
- A migration layout change.

## Revisit when
Never for chains; experimental spikes may still use short-lived branches (< 1 week).
