# Q01 raw outputs

Report: `review/Q01-statements-on-real-clickhouse.md`. Code under test: `origin/feat/hood-v3` at
`03a2bf5cefdcd3acd98dd983913e630c28680782`. Server: testing cluster, namespace `ft-1`, pod
`clickhouse-evm-0`. Run on 2026-11-24, 19:11 to 20:20 UTC.

| File | What it is |
|---|---|
| `migrations/apply_log.jsonl` | Every migration statement applied to `robinhood`: text, estimate, query id, result |
| `picks_raw.txt`, `cases.json` | The four test tokens and the real parameters read for them |
| `results/<part>_statements.jsonl` | The exact text of every statement sent (`api`, `trading`, `enrich`, `fold`, `design`) |
| `results/<part>.jsonl` | One line per run: query id, exit code, error text, first row of the answer |
| `results/<part>_querylog.jsonl` | The `system.query_log` row of each run |
| `results/summary.tsv`, `results/runs.tsv` | One line per statement and token; one line per run |
| `results/cold.tsv` | First touch of four other tokens |
| `results/board_after_ttl_merge.tsv` | The board statements again, after the server's TTL merge |
| `results/proposed_fix_states*.tsv` | Rewrites of the slow state read that were measured |
| `results/transport_errors.log` | Runs repeated because `kubectl` lost the connection (not server errors) |
| `sanity/sample.tsv`, `sanity/checks.tsv` | The 20 sampled tokens and every check on them |
| `oldlane/` | The comparison with `pulse_evm.trades` (read only) |
| `not_run_statement_sites.tsv` | The 40 statement sites that were not run, with file and line |
| `report_tables.md` | The statement tables of the report, generated from `summary.tsv` |
| `tools/` | The scripts. `statements.py` cuts each SQL text out of the Rust source; nothing is retyped |

To run again: `tools/extract_src.py`, `tools/prepare_cases.py`, then
`tools/run_statements.py <part>` for each part, `tools/collect.py`, `tools/sanity.py`,
`tools/compare_old_lane.py`, `tools/cold_pass.py`, `tools/build_report_tables.py`.
Every query goes through `tools/ch.py`, which sets `max_execution_time = 60` and
`max_memory_usage = 3000000000`.
