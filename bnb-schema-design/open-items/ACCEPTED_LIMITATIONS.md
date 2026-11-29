# Accepted limitations
- Purpose: Limitations Anand accepted
- Summary: None
- Status: NOT STARTED
- Owner session: main (2026-11-25)
- Last updated: 2026-11-25
- Sources: PROMPT.md
- Open questions: none yet
- Next actions: none


| ID | Limitation | Why accepted | Until |
|---|---|---|---|
| AL-01 | Live-only BNB lane: tokens/pools found by on-demand discovery have holders, balances, cohorts and lifetime totals only from discovery onward; earlier values read as "not tracked" (never 0) | Backfill parked (D4); without discovery the lane decodes ~3% of trades (D10) | The other engineer's backfill is loaded |
| AL-02 | A rarely used relay contract (1 to 4 trades seen) may be recorded as the trader until it is classified; the fold logs a WARN for every such trade | Classification needs per-contract evidence; the 9 relays carrying the volume are listed (router list v2, #5088); 6 single-hit contracts from ft-1 were unclassified on 2026-11-26 | Next router classification pass (re-run B14 method on the WARN addresses weekly) |
| AL-03 | A BNB fold started with an empty registry needs about 38 minutes to reach the head (MEASURED ft-1 2026-11-26: lag peak 1,674 blocks, 3,894 pools / 14,778 discovery calls) | Bound by the free RPC budget for discovery; only on a start without a backfilled registry; the registry persists across restarts (a warm restart resumed with no gap) | Backfill loaded, or a paid/extra RPC endpoint for discovery |
