# Progress: first 10 issues to fix

The ten user-facing issues to solve first, in order. Ranked by: what a user or bot sees or loses, then how many are
affected (measured on prod 2026-10-03), then effort. Full list: `issue.md`. Evidence: `../FINDINGS.md`.

Already in flight, not counted here: **TRE-5771 / F-176** (1s candles one second early), PR st#3037 open → dev (Anand).

Status keys: `[ ]` todo · `[~]` in progress (add PR) · `[x]` done (add deploy time + after-deploy number).

| # | Status | Issue | Finding | What the user sees today | Breadth (prod, 2026-10-03) | Done when |
|--|--|--|--|--|--|--|
| 1 | [ ] | [TRE-5830](https://linear.app/trenchersai/issue/TRE-5830) | F-226 | Boards and token header show hundreds of "5m buys/sells" on tokens that stopped trading 5-15 min ago | 16 of 225 board cards over-stated > 10% at one instant | Served 5m counts match `pulse.trades` over the last 300 s on a 225-card board read |
| 2 | [ ] | [TRE-5824](https://linear.app/trenchersai/issue/TRE-5824) | F-196 | False crash wick (7-98% below real price) on chart, tape and card on pool-sized PumpSwap fills | ~185 fills / 6 h on ~184 mints | Same-pool query finds 0 rows with `virtual_sol_reserves = 0` between V-carrying neighbours |
| 3 | [ ] | [TRE-5815](https://linear.app/trenchersai/issue/TRE-5815) | F-192 | Manual swap fails with "Something went wrong" (103 times for one user in a day) | 115 failures / 14 d, recurring | 0 `trade_audit` rows with `privy_wallet_mapping` NotFound for 7 days |
| 4 | [ ] | [TRE-5798](https://linear.app/trenchersai/issue/TRE-5798) | F-210 | Holder top-10% shows a bundler at 79-99% who dumped seconds after graduation; bot filters read it | 1,129 traded mints | No served snapshot older than 24 h on a traded mint (T68) |
| 5 | [ ] | [TRE-5810](https://linear.app/trenchersai/issue/TRE-5810) | F-216 | Bundle sells missing from the tape; only the first 2 fills of a PumpSwap transaction are stored | max `event_index` = 2 over 1 M sigs | A 4-fill bundle stores 4 rows; `max(event_index)` > 2 appears |
| 6 | [ ] | [TRE-5812](https://linear.app/trenchersai/issue/TRE-5812) | F-217 | ~3% of real PumpSwap fills on known pools vanish (no quarantine row either) | 5.9 M fills/day leave Registry→Stored uncounted | 3-block chain diff: 0 known-pool non-dust fills absent; T70 reasons account for the gap |
| 7 | [ ] | [TRE-5790](https://linear.app/trenchersai/issue/TRE-5790) | F-208 | Token shows "unknown" name, no logo, no dev, wrong age/platform after its card is re-adopted | 4,050 traded tokens unknown; 4,339 graduates without creator | Latest-nameless-once-named = 0; graduates without creator while `creates` has one = 0 |
| 8 | [ ] | [TRE-5834](https://linear.app/trenchersai/issue/TRE-5834) | F-202 | Deleting a bot erases its trades and fee rows; lifetime PnL changes; notifications 404 | ~6.14 SOL fees orphaned, 9 users | Delete tombstones; `fee_ledger.bot_id` not CASCADE; 0 new orphan notifications |
| 9 | [ ] | [TRE-5818](https://linear.app/trenchersai/issue/TRE-5818) | F-220 | A user can never claim rakeback again (claim stuck `pending` 10 days) | 1 user now, structural | 0 claims `pending` with no signature older than 10 min; claim 610 released |
| 10 | [ ] | [TRE-5813](https://linear.app/trenchersai/issue/TRE-5813) | F-191 | Live bot shows "running" for weeks but never buys; user never told it is unfunded | 2 bots, ~250 failed buys/day each | Bot flips to unfunded/dormant after N insufficient-balance buys; 0 running bots with 7-day buy-failure streaks |

## Notes

- **#1-#4 are independent code paths** and can be worked in parallel.
- **#5 and #6 are one change:** store the `pulse.trades` row before the card commit and add reason labels on every
  NOT_APPLIED exit (T70). Measure first, then fix.
- **Next up after these 10:** TRE-5821 (F-221 rakeback float/rent), TRE-5809 (F-189 resync storm), TRE-5795 (F-209
  wrong creators, one-shot repair), TRE-5803 (F-213 traded mints without a card), TRE-5835 (F-203, one-line sign fix).
- **Hand steps (not code, minutes each), do in parallel:** F-177 apply the Redis manifest in a planned window;
  F-178 confirm Helius cap vs overage; F-194 set `ST_AI_CH_RO_PASSWORD` on prod st-api.

## Log

| Date | Issue | Change |
|--|--|--|
| 2026-10-03 | all | List created from the sweep triage; nothing started |
| 2026-10-03 | TRE-5824 / F-196 | Phase 1 baseline 13:20Z, 2 h, `pulse.trades` venue `pump.fun`, `pool != ''`, `ohlc_main = 1`, window `PARTITION BY mint, pool ORDER BY slot, tx_index, event_index`, `v = 0 AND prev_v > 0 AND next_v > 0`: **41 rows** (sells 18 / 18 mints, `post/next_pre` p10 0.808 p50 0.832 min 0.041; buys 23 / 23 mints, p50 0.927); sweep was 62. Code unchanged at dev `446f5376b` (`pump_swap.rs:280`, `:454-476`). Example: `6cCaLh6L…` 11:27Z sell 223.0 SOL of 296.8: `candles_1m` low 3.852e-7 = unvetted post; real next pre 4.764e-7 (-19% false wick). Size-aware check on 2 live rows: executed/CP-with-V = 1.0024 (sell), 1.0000 (buy); spot band gave 0.29 / 2.80 (rejected). Waiting for "go" |
| 2026-10-03 | TRE-5830 | Phase 1 re-measure 13:20:16Z on `9708c2e71`: 15 of 221 board cards over-state 5m > 10% (sweep: 16 of 225); 12 of 15 equal CH over their frozen window exactly. Waiting for "go" |
