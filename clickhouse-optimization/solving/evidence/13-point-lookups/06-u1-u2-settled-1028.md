# U1 and U2 settled (2026-10-28, read-only)

Sources: `04-shapes-1027.txt` (ClickHouse query_log, 10-27, one day per read), `05-writers-u2.txt` (INSERT and DDL sources per day 10-21 to 10-28), Prometheus `kube_pod_info` / `st_indexer_terminal_http_requests_total`, Loki st-indexerd request logs, code at solana-terminal origin/dev `88a74736f`, trenchers_fe origin/dev.

## Baseline 10-27 (MEASURED, `04-shapes-1027.txt`)
| shape | calls | GB | K rows/call | zero share | mints |
|---|---:|---:|---:|---:|---:|
| search_mint_in | 12,104 | 512.2 | 606.7 | 0.14 | 244 |
| creates_lookup | 124,330 | 495.5 | 73.2 | 0.57 | 36,281 |
| graduations_lookup | 120,839 | 231.6 | 36.1 | (min() form) | 37,273 |
| token_card_lookup | 218,507 | 188.4 | 9.2 | 0.41 | 79,039 |
| total | 475,780 | 1,427.7 | | | |

search_mint_in calls fell 6x vs 10-19 but bytes per call rose ~6x: the 30-day money read (hash 104010, 1,485 calls, 297 GB, 2.4 M rows/call) and the `mint_price_summary`-anchored read (hash 231802, 908 calls, 128 GB) are 83 % of it.

## U1: who polls the cold tokens (SETTLED, INFERRED-strong)
- 10-27 22:00Z-23:59Z: **7 mints, 150 cold-card reads each, identical first/last second, gap p50 exactly 10 s**. 8,500 statements / 139 GB in the 23:00Z hour alone.
- FE `src/hooks/use-watchlist.ts` (trenchers_fe origin/dev): `POLL_MS = 10_000`, `POLL_MAX = 60`, one react-query fans `fetchPulseTokenView` (GET `/pulse/token/{mint}`) over every starred mint with `Promise.allSettled`. 10 s lockstep across a fixed mint set is that hook's signature; no other FE caller polls at 10 s (`use-token-view.ts` 30 s, copied-token chip one mint).
- 10-19's 6 s p50 = two tabs with offset 10 s timers (same set).
- Second pattern, not the watchlist: `GM8Eys…ETCH` 391 reads, gap p50 89 s, 05:00-12:00Z (one token page left open; 30 s view poll + cold-card misses).
- The indexer logs path only (Loki `terminal request method=GET path=… status elapsed_ms`); no user identity, no user-agent. Naming the user would need a production Postgres read of `watchlist` by those mints, which was denied in this session; it is not needed for the design.
- Batch endpoint `POST /pulse/tokens` already has a 300 s cold cache (`token_batch.rs:140 COLD_CACHE_TTL`); the watchlist does not use it.
- **Consequence for phase 3:** the lockstep watchlist explains ~139-180 GB/day on bad days; the rest of search_mint_in (~330 GB on 10-27) is one-off cold opens whose single 30-day money read costs 2.4 M rows. A 10 s positive cache + single-flight removes the lockstep part only.

## U2: out-of-process writers (SETTLED, MEASURED)
- 8 days of query_log INSERTs into `pulse.creates`, `pulse.graduations`, `pulse.token_card`: **every source address maps to an st-indexerd pod** (`kube_pod_info`, 27 pod/IP pairs). No other service, no script, no ops user inserted. Only DDL is the indexer's own boot `CREATE … IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`; last mutation 10-18 (`DROP COLUMN` on token_card).
- In-process writers that are NOT the live ingest path: `creator_repair` re-insert of creates (through the writer channel), `token_card_backfill` (through `TokenCardWriter`), reconciler graduation backstop. They go through the same writer, so a commit hook sees them.
- Code-only out-of-process writer: bin `cashback_backfill` (`INSERT INTO pulse.creates`, bin/cashback_backfill.rs:277). Not run in the 8 days.
- **Rollout overlap is the real out-of-process case.** Pods overlap during deploys (e.g. 10-23 06:13-06:24Z .11 and .100 both writing creates; 10-27 12:02-13:02Z five short-lived pods). A row the old pod writes after the new pod cached a negative is invisible to the new pod.
- **Consequence for phase 1:** positives are safe (immutable rows, filled from commits and boot hydrate). Negatives must be (a) cleared on the in-process commit hook and (b) TTL-bounded for the overlap and `cashback_backfill` cases. Keep the existing 30-min miss TTL as the upper bound.
