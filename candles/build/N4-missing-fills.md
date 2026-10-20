# N4: the "missing" user fills are not missing (2026-10-20)

**Answer:** neither fill is a lost trade. Both are J5 false positives (MEASURED + CODE). No data recovery is needed. The fix belongs in J5 (`crates/st-api/src/consistency_parity.rs`), not in ingest.

This was a read-only pass. Prod ClickHouse ran `--readonly 1` with EXPLAIN ESTIMATE first. Platform Postgres was queried with SELECT only. No RPC was used.

## The two fills

| | `2YG4AKTj...B4H8bB3` | `4m9jghNJ...Ph8GrFj` |
| --- | --- | --- |
| J5 break | 10-20 06:19 and 09:43, `open` | 10-18 09:17, `open` |
| Postgres `trades` (MEASURED) | sell 540.73 PUMP (`pumpCmXq...9Dfn`) for 0.0224 SOL, venue `pumpswap`, pool `539m4mVW...HAgR`, created 2026-10-19 20:42:38Z | sell 54.5 USDT (`Es9vMFrz...nwNYB`) for 0.5105 SOL, venue `meteora_damm_v1`, pool `9CopBY6i...Ufay`, created 2026-10-17 11:06:31Z |
| In `pulse.trades`? (MEASURED) | **Yes.** Slot 458969708, block_time 20:42:37, `pumpswap_sell`, same pool and same trader leg; `ohlc_side_pool = 1`, `ohlc_main = 0` | **No, by design.** No USDT row on 10-17 at all, under any venue |
| Why J5 called it missing | The probe filters `ohlc_side_pool = 0` (`probe_sql`, CODE). The row exists, but on a side pool, so the probe never sees it. | USDT is a quote asset (`QUOTE_MINTS_FOR_T28`). Every venue decoder, `meteora_damm_v1` included, refuses a fill whose base is a quote asset (F3, `QUOTE_BASE_REFUSAL_VENUES`, counted in `st_indexer_quote_base_fill_refused_total{reason="base_is_quote"}`). J5's `classify_fill` has no rule for a quote-asset `token_mint`, so it checks the fill. |
| Cause | **Confirmed:** J5 probe scope | **Confirmed:** J5 scope. The indexer behaves as designed. |

Not needed, so not run: the stream-loss window, gap-healer coverage, `txs_undecodable` and `programs_undecoded` lookups, and logs. In both cases the answer came from the stored row (or the documented refusal), not from an ingest gap.

## Fix (CODE, J5 only; one PR)

1. **`probe_sql`.** Drop `ohlc_side_pool = 0`. The question is whether the indexer stored the fill, and a side-pool row is stored. The `mint IN`, `signature IN` and `block_time` bounds keep the probe pruned.
2. **`classify_fill`.** Add a verdict for a fill whose `token_mint` is a quote asset, `SkipQuoteBase`, using `st_common::metrics::is_trade_quote_mint`. Count it next to dust, venue and unpriceable in the break detail and the `st_api_pg_pulse_parity_skipped` metric. Such fills never reach `pulse.trades`, by F3.
3. **Tests.** A side-pool row counts as landed. A USDT/SOL fill is skipped, not checked.

## Follow-ups (need a go)

- The three `pg_pulse_parity` rows in `pulse.ingest_breaks` stay `open`. Closing them is a prod write, so it waits for your go, or for the fixed J5 to supersede them.
- `UserFillMissingFromPulse` may have fired on these (UNKNOWN; I didn't check alert history in this pass).
- Process note: the PUMP lookup's EXPLAIN ESTIMATE showed 20.8 M rows, just over the 20 M rule. It read through the mint bloom filter and finished in seconds.

## Effect on the candle work

- None. N4 is not a candle-correctness defect.
- The user's PUMP fill is in `pulse.trades`. It is absent from candles only because it traded on a side pool, which candles exclude by design.
