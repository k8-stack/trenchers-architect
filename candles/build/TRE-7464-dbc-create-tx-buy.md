# TRE-7464 lead: DBC create-tx buy missing from pulse.trades

Date: 2026-10-25. PR: st#3953 (draft, to `dev`). Branch `fix/tre-7464-dbc-create-tx-buy`.

## Answer

The create arm does not drop the swap. The parser decodes it. MEASURED: the buy in `2uPJM91N…` sits in `pulse.trades_unpriced` as `exotic_quote`, because the pool is quoted in FUSE and the quote book had no live FUSE price at the trade. That drop is by design. What was wrong is the order: the daemon quarantined first and seeded the quote from our own card second, so the seed priced only the NEXT trade. In a create tx the dropped trade is the card's first fill.

st#3953 seeds first and parses the tx once more when the seed lands. It fixes the part of the class where our own card held a fresh quote price (3 of 21 measured). It does NOT fix the cited FUSE tx: no price for FUSE existed at or before 04:07:27Z under the current rules. That needs Anand's call (see Follow-ups).

## Cause

| Step | Fact | Label |
|---|---|---|
| Tx | slot 461,115,808, 04:07:27Z: `InitializeVirtualPoolWithSplToken` then `Swap`. Creator buys 1,973,461.472933697 MARVIN (`CVpLV973…`, 9 dec) for 50,000 FUSE (`FUSE3in8…`, 9 dec) | MEASURED (public RPC) |
| Parse | Create emitted; swap decoded and turned into an `ExoticQuoteDrop` because `classify_quote_with_trust` returns `None` for `Shared::Unpriced` (`crates/st-indexer-parsers/src/parsers/meteora_dbc.rs:163-185`) | CODE |
| Design | "A miss ... the trade drops exactly as it does today, the mint is queued, and the NEXT trade on that pool prices" (`crates/st-indexer-pricing/src/quote_prices.rs:41-43`) | CODE |
| Quarantine, then seed | `quarantine_exotic_quotes` writes the row, then `seed_quote_from_own_card` (`crates/st-indexer/src/bin/st-indexerd.rs:790-883` on dev 642488d84) | CODE |
| CH | `trades_unpriced`: `exotic_quote`, FUSE, buy, token 1,973,461,472,933,697 raw, quote 50,000,000,000,000 raw, event_index 2001. `pulse.trades`: 0 rows for the mint on 10-25. `creates` and `token_card` hold the token (`meteora_dbc`) | MEASURED |
| Book | FUSE `quote_price_log`: last row 03:17:12 valid until 03:22:12; next 04:10:52 withdrawn, 04:13:14 priced (observed 04:10:52) | MEASURED |
| Quote market | FUSE's own DAMM v2 fills: 4 at 03:15, 2 at 03:25, then none until 04:10 | MEASURED |
| Card seed | FUSE's card price was about 40 min old, past the seed's 300 s bound (`quote_seed::max_seed_age`), so even seed-first would refuse it | INFERRED |

Ruled out: create arm swallowing the tx, dedup, registry ordering. The row has the right key (2001) and both raw legs. MEASURED.

## Impact (class size)

DBC family = `meteora_dbc`, `bags`, `jupiter_studio` in `pulse.creates`.

| Window | Creates | Create sig with a priced trade | of those, exotic-quote priced | Create-tx buy quarantined `exotic_quote` | Recovered since |
|---|---|---|---|---|---|
| 10-22 | 2,571 | 681 | 63 | 2 | 0 |
| 10-23 | 2,676 | 828 | 70 | 9 | 0 |
| 10-24 | 2,314 | 466 | not run | 7 | 0 |
| 10-25 00:00-08:00 | n/a | n/a | n/a | 3 | 0 |

All MEASURED. Total 21 rows over 3.3 days, about 6/day. Quotes: FUSE 6, HaxicKQj 3, AgHbUUTG 3, CmQJNJ18 3, 5q5pEZZw 2, 7AoBuYcG 2, ACXV8haG 1, 9voQQTTd 1.

SOL / USDC / USD1 create-tx buys: not affected. 0 of 64 sampled 10-24 creates with no trade row held a swap at all (public RPC). MEASURED (sample; upper bound about 4.7% at 95%).

Book state at each of the 20 rows with a log history (MEASURED):

| Book at the trade | Rows | Next price |
|---|---|---|
| Last row expired (outside / gate) | 10 | 0.4 s to 3 days later |
| Last row withdrawn | 8 | 3 s to 26 min later |
| No row ever before | 2 | 6 to 56 min later |

In 3 rows (AgHbUUTG 10-22 13:21:12, HaxicKQj 10-23 09:58:20, AgHbUUTG 10-23 14:52:16) the next row was published under 0.7 s after block time from an observation 12 to 81 s BEFORE the trade: that is the after-miss card seed. Seed-first prices those. INFERRED.

What the user sees: the token's first trade (often the dev buy) missing from the tape, the first candle, first price, ATH and dev-holding stats. Later trades on the same pools price (302 trades across the 21 mints in 10-22..25). MEASURED.

## Fix (st#3953)

| File | Change |
|---|---|
| `crates/st-indexer/src/bin/st-indexerd.rs` | `reparse_dbc_after_quote_seed`: for each distinct quote of an `ExoticDropKind::Unpriced` drop, call `quote_seed::seed_from_own_card` once. If it lands and `get_with_provenance` now prices the quote, re-parse the tx and use the second result for the create pass, holder pass, trade loop and quarantine. Max two parses. No seed: first parse kept, quarantine as before |
| `.../fixtures/meteora_dbc_exotic_quote_create_buy_2uPJ.json` | Real tx bytes, `getTransaction` from api.mainnet-beta.solana.com |
| `.../parsers/meteora_dbc.rs` tests | Cold book: create + 1 `trade` drop, both raw legs, key 2001 (RPC JSON and proto paths). Priced book: one trade, curve reserves and post price stated (card and candles), raw FUSE leg kept, SOL/USD = the parse's own rate |
| `st-indexerd.rs` tests `dbc_create_tx_quote_seed` | Real tx through `parse_dbc_tx_with_quotes` + the helper: seed lands, the buy becomes a trade with key 2001; seed refused, no second parse, row still quarantined |
| `docs/architecture/st-indexerd.md` | New section, incl. what it does not fix |

USD rule: the price is the one the next trade would have used (same seed, same TTL and scale rules), and the SOL/USD rate is the tx's own. Nothing is extrapolated. CODE.

## CI / Greptile status

| Item | State |
|---|---|
| Local pre-push Greptile | First run 4/5 (P1 "new success tests fail", no detail). Re-run on the merge base: 5/5, no findings. Push hook: 5/5 clean |
| PR | st#3953, draft, base `dev` |
| CI | 10-25: python, "bugfix ships with a test", runbook citations PASS; lint, test-build, safety, shards still running at hand-back. Greptile gate check fails because the PR is a draft (expected). Not merged, not deployed |
| Hosted Greptile | skips drafts; runs when marked ready |

## Follow-ups

1. Anand's decision: the cited FUSE row and most of the class (quote market silent at the trade) have no price at or before the trade under current rules. Options: (a) accept a price observed up to N s after the fill (12 of 20 rows priced within 15 s of the trade); (b) use a quiet pool's standing price (its last swap price when it has not traded since). Both relax rules written down in `quote_prices.rs` and `unpriced_reprice.rs`.
2. `quarantine_replay` is default ON in prod and re-walks quarantined mints at the CURRENT book price (`unpriced_reprice.rs` module docs). That conflicts with "USD stays the trade-time price". None of the 21 rows has been re-walked yet. Worth a look.
3. LaunchLab and the AMM arms quarantine-then-seed the same way. Same seed-first pattern would apply; not done here (DBC only).
4. Post-ship check row: `clickhouse-optimization/solving/solved-todo-later.md`, section "TRE-7464 DBC create-tx buy".

Sizing query (one day, partitions pinned):

```sql
WITH c AS (SELECT signature, slot FROM pulse.creates
  WHERE block_time >= '2026-10-24 00:00:00' AND block_time < '2026-10-25 00:00:00'
    AND venue IN ('meteora_dbc','bags','jupiter_studio'))
SELECT uniqExact(signature) FROM pulse.trades_unpriced
WHERE toYYYYMMDD(block_time) = 20261024 AND reason = 'exotic_quote'
  AND slot IN (SELECT slot FROM c) AND signature IN (SELECT signature FROM c);
```

## CI fix 2026-10-25 (head b64564865)

- CI on 2d8c3ca88: test-shard failed in the two new success tests (event_index 1 vs 2001), plus a clippy `doc_lazy_continuation` error.
- Cause: the tests compared the parser's band-free `event_index` (1) with the stored key. The daemon adds `DBC_EVENT_INDEX_BASE` (2000) when it writes the row (`st-indexerd.rs:2509`, `:17616`), and the parser stamps `BASE + i` on quarantined drops (`meteora_dbc.rs:901`). So both paths store key 2001 and there is no double-write. The test was wrong, not the code. CODE (checked by the parent session).
- Fixed in b64564865: the tests assert `DBC_EVENT_INDEX_BASE + t.event_index == 2001`, and the doc comment is reworded.
- Four other failures on 2d8c3ca88 (registry_dex_paid, wallet-tracker linked_basis, identity_ch x2) are outside this PR's files. To be checked against dev on the new head.

- 2026-10-25: #3953 was merged at 09:27Z at head 2d8c3ca88, without b64564865. Follow-up st#3966 to dev carries that commit (tests + doc lint). Until it merges, every dev PR inherits those 2 test failures and the lint error.
