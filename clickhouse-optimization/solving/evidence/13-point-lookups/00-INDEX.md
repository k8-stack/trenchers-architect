# Evidence index · Issue 13 (per-token point lookups)

Issue file: `../../13-point-lookups.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1` and code via `git show` / `gh api` at the deployed sha.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-candidates-1019.txt` | the remaining small read families on 10-19: calls, GB, rows per call, zero share, tokens, calls per token; the untagged reads |
| `02-trend.txt` | TB and calls per day 10-13 → 10-19 for the four lookups |
| `03-repeat-gaps-1019.txt` | per token: calls, re-ask gap quantiles, tokens that were always empty and their calls |
| `30-code-references.md` | **code map**: every caller, cadence, caches (positive and negative), writers in process, why a point read costs 5-96 K rows, the `search_mint_in` jump (written by a sub-agent; checked against `03-…`) |
