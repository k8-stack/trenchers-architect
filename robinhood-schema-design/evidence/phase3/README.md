# Phase 3 evidence

Production was read on 2026-11-23 with `clickhouse-client --readonly 1` and read-only `kubectl get`. Nothing was changed. Code was read at commit `7541a10fc9` through git objects only.

## Validation and measurements (production)

| File | What it holds |
|---|---|
| `sample_mints.tsv`, `mint_distribution_30d.tsv` | Seven tokens by rank of 30-day trades, and the distribution of trades per token |
| `explain_estimate_mints.tsv` | The FIRST, flawed comparison: `count()` queries, answered from the index. Kept as the record of the error |
| `explain_estimate_mints_v2.tsv` | The corrected comparison of slot-sorted and token-sorted trades, with a query that must read rows |
| `validate_real_read.tsv` | One real run of that comparison: rows and bytes actually read |
| `explain_estimate_other_tables.tsv` | The per-token read floor on six other token-keyed tables |
| `explain_pulse_statements.tsv`, `explain_wt_statements.tsv` | `EXPLAIN indexes = 1` on the heaviest real statement of 31 families |
| `explain_run.py` | The script that ran them (it strips the statements' own SETTINGS, which a read-only session cannot carry) |
| `repeat_by_entity_1122.tsv` | Bytes spent on a second or later read of the same wallet or token within one day |
| `exact_repeat_1122.tsv` | Bytes spent on byte-identical statements repeated within one day |
| `raw_tx_wallet_by_wallet_1122.tsv`, `raw_tx_wallet_by_day.tsv`, `raw_tx_readers_7d.tsv` | The raw-archive query: per wallet, per day, and every reader of the table |
| `wt_parts_detail.tsv`, `wallet_size_distribution.tsv` | Parts of the wallet tracker tables; rows per wallet |
| `merge_cost_6d.tsv` | Inserted and merged bytes per table, 6 days |
| `mv_cost_1122.tsv` | Time spent in each materialized view on inserts into `trades`, one day |
| `trader_distribution_1122.tsv` | Trades per trader, one day |
| `duplicate_fact_consistency_sample.txt` | Whether duplicated facts agree, on a 471-token sample |
| `prod_env_flags.tsv` | Plain environment values of the five running deployments. Values that come from secrets are not included, and names that look like credentials are redacted |
| `deployed_images.txt`, `deploy_history.txt`, `wt_commit_deploy_map.txt` | What is deployed, when each build went live, and which deploy first carried each wallet tracker change |
| `lab_search.txt`, `lab_tables_staging.tsv` | The search for a lab ClickHouse and lab tables |

## Code research

| File | What it holds | Written by |
|---|---|---|
| `wallet-tracker-logic-and-correctness.md` | Why each wallet tracker read exists, what is advanced per trade, corrections and idempotency, what changed 11-14 to 11-23 | helper agent |
| `data-ownership-code-trace.md` | For 13 facts: source, every store, writer, readers, disagreements, why each copy exists | helper agent |
| `boards-lab-flags-code-trace.md` | Board and ranking routes to the bottom; lab and backtesting; 143 read-path flags | helper agent |
| `trades_resort_runbook_excerpt.md` | The measured sections of the team's runbook for the token-ordered trades rehearsal, copied from the code repo | copied |
| `family_root_causes.py`, `family_root_cause_fragment.md` | The per-family root cause table used in the report. The judgement columns are the analyst's | analyst |

## What was independently verified

Claims from the helper agents that the reports rely on were re-read in the source or re-measured:

- The raw-archive query text and its page size (`store/ch_queries.rs:1153`, `history/rederive.rs:87`)
- The summary head read before a write, and the existence check in front of it (`store/card_ch.rs:1112-1132`, `:365-372`)
- The version probe and its use before a fold (`store/ch_queries.rs:479`, `api/pnl.rs:1168`)
- The count pair and the count-then-capped-read of a seed (`store/ch_queries.rs:366-392`, `events/task.rs:1395-1420`)
- The per-trade path skipping non-stream rows (`events/task.rs:564-566`)
- The raw body being the serialized normalized transaction (`writer.rs:505-519`)
- A late key dropping the in-memory state (`events/hot.rs:1360-1370`)
- The all-time-high seed at the end of a counter rebuild (`trade_backfill.rs:5055`)
- The chart existence probe (`terminal/candles.rs:1965`)
- The cold card's six parallel reads (`search_ch.rs:3702`)
- The pools activity scan (`terminal/pools.rs:2395`)
- The `/pulse/new` handler reading the in-memory registry (`http_server.rs:523-566`)
- The creator placeholder counts (`creator_repair.rs:19-31`) and the reason `mint_price_summary` was added (migration 0038 header)
- The token-ordered trades migration and its flag (`migrations/clickhouse/0092_trades_mint_ordered.sql`, `CH_TRADES_MINT_ORDERED=0` on the running pod)

Everything else from the helper agents is marked CODE in the reports and was not re-read.
