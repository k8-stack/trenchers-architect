# Decisions, blockers and open questions

Running log. Newest at the bottom of each section.

## Decisions

- D-01 (10-31) Scope follows Anand's brief: whole pipeline, not the flicker alone.
  Fix root causes with regression tests; no debounces/timers/caps as fixes.
- D-02 (10-31) Audit before change: five parallel read-only audits (01a, 01b, 04,
  05, 06) plus a Prometheus baseline before any code was written.
- D-03 (10-31) Wave 1 is frontend-only and split in three PRs by subsystem (resets,
  marks, tape) on three worktrees so they can be reviewed and reverted
  independently. Backend changes (finals contract, usd leg on reload, marks
  identity, relay continuity) follow once Wave 1 evidence is in, except the
  correctness item CR-20 which starts in parallel (PR-D).
- D-04 (10-31) The blind reload (`visible_reload`) and the unbatched older-bucket
  path are treated as defects regardless of whether the per-bucket "differs"
  verdicts are true late fills or a basis artefact (CR-30): both violate the code's
  own stated contracts (fe#7163 "never blind", TRE-7524 "owed to the batch").
- D-05 (10-31) Floor memo: a proven "nothing older than T0" is monotone within a
  candle generation; closed-bucket replacement must not bump the generation.

## Blockers (what could not be done and why)

- B-01 Production terminal needs a login; headless Chromium lands on the marketing
  page. No browser-side reproduction or soak from this machine. Evidence must come
  from Anand's tab (console hooks) or from a logged-in e2e harness that does not
  exist yet (no playwright config in the FE repo).
- B-02 The ws-server refuses guest sockets, so a direct room-frame capture (to
  compare room USD legs with stored `candles_usd_1s`, CR-30) needs an
  authenticated client. Proposed instead: a server-side counter
  `st_indexer_room_bar_final_changed_total` (PR-D) and the in-page
  `__chartFirstPaint()` counters.
- B-03 No local `pnpm build` / `tsc` (RAM) and no local cargo: type errors surface
  only in PR CI.
- B-04 `architect/` is committed, never pushed (program rule); PR bodies must carry
  the evidence a reviewer needs.

## Open questions (evidence that closes each)

- Q-01 `swaps` vs `visibleReloads` on Anand's tab (CR-10 vs proven swap).
- Q-02 `__chartFirstPaint()` `replaced` vs `confirmed`, USD/MarketCap vs SOL/Price
  (CR-30 basis artefact vs true late fills).
- Q-03 Why the tape froze (CR-32): DevTools checklist in 06 §9.A on a frozen tab.
- Q-04 Does `supply` flip during a session (CR-34)? PR-A's reset-by-caller counter
  plus a `setSymbol` counter will show it.
- Q-05 `stale_close` cause (CR-35): correlate with long tasks and visibility.
- Q-06 Hide All tombstones (CR-33): PR-B writes the test.
