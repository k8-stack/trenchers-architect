# Evidence index · Issue 13 (per-token point lookups)

Issue file: `../../13-point-lookups.md`. All reads were read-only: production ClickHouse `clickhouse-0` with `--readonly 1` and code via `git show` / `gh api` at the deployed sha.

Helpers: `chq.sh <file> < sql` (ClickHouse, readonly), `pq.sh <file> '<promql>' [time]` (Prometheus on localhost:19171).

| File | What it shows |
|---|---|
| `01-candidates-1019.txt` | the remaining small read families on 10-19: calls, GB, rows per call, zero share, tokens, calls per token; the untagged reads |
| `02-trend.txt` | TB and calls per day 10-13 → 10-19 for the four lookups |
| `03-repeat-gaps-1019.txt` | per token: calls, re-ask gap quantiles, tokens that were always empty and their calls |
| `30-code-references.md` | **code map**: every caller, cadence, caches (positive and negative), writers in process, why a point read costs 5-96 K rows, the `search_mint_in` jump (written by a sub-agent; checked against `03-…`) |
| `04-shapes-1027.txt` | 10-27 baseline per shape, search_mint_in hash split, lockstep mints, hourly cost |
| `05-writers-u2.txt` | U2: INSERT and DDL sources into creates/graduations/token_card per day 10-21..10-28 |
| `06-u1-u2-settled-1028.md` | U1 and U2 answers with pod-IP mapping and FE cadence |
| `07-post-deploy-1030.txt` | 10-30 deploy facts (pod, image, flags) and the first 20 min after start (boot warm-up, not the verdict) |
| `08-24h-checks-1031.txt` | I13-M01..M05 verdict 10-31: M02 + M04 PASS, M01 + M03 FAIL, M05 partial; why the bytes did not fall (first asks, 30 min walk vs 30 min TTL, cost per probe) |
