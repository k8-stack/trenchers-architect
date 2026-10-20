# 13 point lookups: code references (read-only research, 2026-10-20)

Code read at the deployed sha `a9494336b` (all prod deployments, st-indexerd since 2026-10-20 09:28Z).
On 2026-10-19 prod st-indexerd ran `97913ebbf` (rs 6cdbcd67cf, 10-19 10:15Z to 10-20 06:04Z). Every
lookup below runs in **st-indexerd** (query_log `address` 10.224.0.100 = st-indexerd pod). Paths are
under `crates/st-indexer/src/` unless stated.

## Why a sort-key point read costs 5-96 K rows

No FINAL in three of the four shapes (only the cold-card `token_card` point read uses `FINAL`). The cost is
one granule per active part: every table is `PARTITION BY tuple()`, so a point read opens every part and
reads one mark from each.

| table | engine / key | index_granularity | active parts (now) | 10-19 avg parts/marks per read | rows/read |
|---|---|---|---|---|---|
| pulse.creates | RMT, ORDER BY mint | 8192 | 13 | 9.2 / 9.2 | 38-59 K |
| pulse.graduations | RMT, ORDER BY mint | 8192 | 8 | 4.1 / 4.1 | 26 K |
| pulse.token_card | RMT(ver), ORDER BY (chain, mint) | 1024 | 5 | 10.1 / 10.1 (point), 10.3 / 51.8 (IN list) | 8 K / 50 K |
| pulse.mint_price_summary | AggregatingMT, ORDER BY mint | 8192 | 9 | - | 50 K |

So the rows/call is about parts × granularity. Bytes are small per call (2-3 MB). The total comes from the number of calls.

## 1. search_mint_in (70,980 calls, 0.44 TB on 10-19)

Every read in `search_ch.rs` carries this shape. The module client default sets it (`ch_client`, search_ch.rs:807) and each statement sets it again.

### Entry points and callers
| caller | file:line | trigger |
|---|---|---|
| `handle_token` GET `/pulse/token/{mint}` | http_server.rs:6286 → `cold_card_for_mint` at 6314 | any mint **not in the registry** (warm mints served from RAM) |
| `handle_token_pools` GET `/pulse/token/{mint}/pools` | http_server.rs:6453 → 6531 | cold mint only (`card.is_none()`) |
| `handle_terminal_open` GET `/terminal/{mint}/open` | http_server.rs:5521 → 5564 | cold mint only (`!registry.contains`) |
| `handle_search` GET `/search` | http_server.rs:9491 → `search_cold_tokens` 9541 | text / mint search |
| `handle_snapshot ?pool=` → `pools::cold_durable_decimals` | http_server.rs:8248, terminal/pools.rs:759 → `search_ch::durable_mint_decimals` (search_ch.rs:2214) | evicted concentrated-pool mint. Per-mint cache, re-read every `COLD_FILL_EVERY` = 120 s (pools.rs), even though "a mint's width never changes" |

`cold_card_for_mint` (search_ch.rs:2185) → `cold_card_from_token_card` (2638, `TERMINAL_TOKEN_CARD_READ` default ON) sends **5 statements per cold card**:
1. `SELECT ... FROM pulse.token_card FINAL WHERE chain='solana' AND mint=? LIMIT 1` (`build_token_card_point_sql`, 2380)
2. `SELECT toUnixTimestamp(max(last_ts)) FROM pulse.mint_price_summary WHERE mint=?` (`build_card_last_activity_sql`, 2409)
3. `fetch_search_metrics` (1336): the 30-day `pulse.trades` (or rollup) money read. This is the expensive one: 191-750 K rows, 137 + 119 GB on 10-19. It also makes the `mint_price_summary ... IN (...) GROUP BY mint` batch read (`fetch_last_activity`, 1268).
4. `fill_holder_metrics` (2023): `pulse.holder_snapshots` argMaxIf.

### Caches
* **Negative:** `UnknownMintCache` (search_ch.rs:91-240), TTL `SEARCH_COLD_UNKNOWN_MINT_TTL_SECS`, default **10 s**, clamped to 60 s. It holds only `Ok(None)` and never an error.
* **Positive: none.** Every poll of a cold mint re-runs all 5 statements.
* `pools.rs` cold-fill map (1024 mints, 120 s refresh) applies only to the decimals path.

### What drove the 10-19 jump (measured)
* The per-hash split: token_card point 14,156 calls, last_activity 14,156, last_activity batch 14,136, holder 14,032, metrics 11,729 + 2,371. **Every call is the full 5-statement cold card.** The decimals-only path is about 0, because its statement count equals last_activity's.
* Hourly count of the token_card point read: 2-170 per hour until 10-19 18:00Z, then **19:00Z 2,922, 22:00Z 4,654, 10-20 00:00Z 5,113**, then back to about 100-300 per hour after the st-indexerd restarts at 10-20 06:04Z and 09:28Z. No deploy at 19:00Z (the pod had been up since 10:15Z), so the jump came from traffic, not from a code change.
* Only about 8-12 mints were read per hour. On 10-19, 8 mints have **identical** counts (1,457 each) and identical first and last times (12:26:46 to 23:59:57). The gap between reads of one mint was about 6 s (p50). That is lockstep polling of one fixed mint set.
* Prometheus `st_indexer_terminal_http_requests_total{route="token"}`: 739/h at 10-19 12:00Z, then **6,718/h at 23:00Z** (6,045 of them on pod 6cdbcd67cf), then 1,305/h at 10-20 11:00Z. `st_indexer_cold_card_reads_total{arm="token_card",outcome="served"}` was 4,669/h at 23:00Z, with absent 4 and neg_cached 6.
* That pattern fits the FE **navbar watchlist ticker**: `trenchers_fe/src/hooks/use-watchlist.ts` uses `POLL_MS = 10_000` and `POLL_MAX = 60`, and one react-query fans `fetchPulseTokenView` out to every starred mint with `Promise.allSettled`. The token page itself polls `/pulse/token` every 30 s (`use-token-view.ts:232`). One or two open tabs with about 10 starred mints that the registry had evicted would produce it: each 10 s poll becomes 10 × 5 ClickHouse statements, and nothing caches the positive answer. This is an inference from the lockstep shape; the HTTP caller has no identity (RC28). It is the same pattern as the workload map's "unidentified caller" sweep (workload-map.md:489).
* The TRE-7029 commits (4949cbc1f..bc1c233c5, 10-18 and 10-19, in `terminal/pools.rs`) added the `?pool=` decimals read. It is real but not the cause: its own statement count is about 0.

### Immutable or changing
The identity, decimals and supply facts in the token_card row change only when the in-process writer writes them. Price, liquidity and volume change with every trade, so a positive cache needs a short TTL. Better: answer from a durable-card cache and drop the per-poll money reads for a cold mint (its last trade is old by definition).

## 2. creates_lookup (137,339 calls, 0.36 TB)

| hash (10-19 calls) | SQL | function | callers / trigger |
|---|---|---|---|
| 15986… (98,844, 81 % empty) | `SELECT toInt64(toUnixTimestamp(block_time)), slot FROM pulse.creates WHERE mint=? AND slot>0 AND venue NOT IN (<pool inits>) LIMIT 1` | `genesis_sql` cohort_backfill.rs:4119, `genesis_lookup` ~4202 (shape at 4224) | `anchor_migration_time` fallback cohort_backfill.rs:5612 (sweep over migration-provisional cards, `ANCHOR_RETRY` = 600 s, line 155); `anchor_true_age` 5338; `curve_age_anchor.rs:1236` (curve-age lane) |
| 12179… (37,240, 30 % empty) | `SELECT slot, creator FROM pulse.creates WHERE mint=? AND slot>0 LIMIT 1` | `create_anchor_sql` ~2436 | `anchored_create_slot_from_ch` 2452 ← `hot_transfers.rs:1275` (`Lane::create_slot`, on each new walk in `visit` 1313, 30 s TICK); `read_create_anchor` 2466 ← cohort rebuild 2513, 5829, 5897 |
| 14087… (1,255) | `SELECT min(slot), min(block_time) FROM pulse.creates WHERE mint=?` | `ch_bounds::creates_floor` ch_bounds.rs:~828/838 | `resolve_floor` (ch_bounds.rs:793) ← trade_backfill.rs:3987/4028/4098/4579, search_ch.rs:1305; `terminal/traders.rs:1200` |
| (0 on 10-19) | `mint_age_days_sql` | traders.rs:509/528 | trader-agg full refresh |

**Caches:** `genesis_lookup` has a NEGATIVE memo (`genesis_miss_memo`, moka, `CH_MISS_TTL` = **1,800 s**, line 4154). The per-mint gap p50 of 1,861 s matches it. Positive: `genesis_cache` (8,192 entries) is banked only by `anchor_true_age` (5338) and the Enhanced-Tx path. `anchor_migration_time`'s fallback (5612) and `curve_age_anchor` do **not** bank a found genesis. `anchored_create_slot_from_ch`, `read_create_anchor` and `creates_floor` have **no cache at all**. Measured on 10-19: 8,747 mints never got a create row and still took 86,427 calls. They are re-asked about every 30 min, all day.

**Immutable:** yes once found. A create's slot and block_time never change. "No row" can flip only when a create is written later (gap heal, the creator_repair re-insert, a backfill), and live creates are written by this same process.

## 3. token_card_lookup (156,664 calls, 0.35 TB)

* SQL: `latest_token_cards_sql`, persistence/clickhouse.rs:~17040. `SELECT <35 cols> FROM pulse.token_card WHERE chain='solana' AND mint IN (...) ORDER BY ver DESC LIMIT 1 BY mint`, no FINAL. `fetch_latest_token_cards` is at 17075; the shape is set at 17088 and 17105.
* Caller: **the write path**. `token_card_sticky::process_batch` (token_card_sticky.rs:656) reads the latest durable row of every mint in each batch (≤128 mints / 50 ms) before forwarding the images to the writer. Trigger: every `TokenCardWriter` image (creates, enrichments, evictions, graduations). The 10-19 hashes: 129,617 single-mint reads (8 K rows, 60 % empty) and 27,047 multi-mint batches (50 K rows).
* 55 % empty: the first image of a brand-new mint has no durable row yet (`NO_DURABLE_ROW`). Per-mint gap p50 is 14 s, so most reads re-read a row this same process wrote seconds earlier.
* **Cache:** the `recent` HashMap (`RECENT_CAP` 16,384, cleared whole when full) holds the last merged image per mint. It is used only as a merge base (`newest(...)`, line 691) and **does not skip the fetch**. No negative memo.
* **Changing**, but every live write passes through this stage in this process, so a write-through cache keyed on the image it forwards would be exact for the live writer. The exceptions are out-of-process writers (the PR-30b DAS backfill, repair scripts) and restarts, which the boot hydrate covers (`stream_token_cards`, clickhouse.rs ~16992).

## 4. graduations_lookup (124,991 calls, 0.17 TB)

| hash (calls) | SQL | function | callers |
|---|---|---|---|
| 18301… (92,613) | `SELECT toInt64(toUnixTimestamp(min(block_time))) FROM pulse.graduations WHERE mint=?` | `graduation_time_sql` / `graduation_from_ch` cohort_backfill.rs:~5500/5503 (shape 5519) | `anchor_migration_time` 5580 (provisional-migration sweep, `ANCHOR_RETRY` 600 s, called from 6663/6830/7019); `curve_age_anchor.rs:1391` |
| 13957… (32,378) | `SELECT min(slot) FROM pulse.graduations WHERE mint=?` | `graduation_slot_from_ch` ~5471 (shape 5482) | `hot_transfers.rs:1289` (new walk), cohort bundle scan 2550, `transfers_backfill.rs:1347` (`open_job`) |

* The "0 % empty" figure is a query_log artifact: `min()` over an empty set still returns one row. Checked against the table: only **9,289 of the 25,679** mints asked on 10-19 have a graduations row, so about 64 % of the answers are a real "no row".
* **Caches:** `graduation_from_ch` has the same 1,800 s negative memo (`graduation_miss_memo`, 4189). A found row is used once (`anchor_migration` refuses a card that is already anchored). `graduation_slot_from_ch` has **no cache**.
* **Immutable:** yes. The earliest graduation never changes. "No row" flips only when a migrate is witnessed. The indexer's own instruction pass writes `pulse.graduations` (WAL tables list ch_wal.rs:249), and a reconciler backstop can also write it.

## Write hooks available in process
`pulse.creates` and `pulse.graduations` are written by st-indexerd's own ingest (the writer and `ch_wal.rs` tables at 247/249, `creates_routing.rs:144`). `pulse.token_card` is written by `TokenCardWriter` → the sticky stage → the ClickHouse writer. All of them are in the same process as the readers. A per-mint "known create / known graduation / latest card image" map, filled at boot (the known-mints and token_card hydrates already stream these tables) and updated on write, could answer all four shapes exactly. A negative answer would stay exact only if out-of-process writers (backfills, creator_repair, reconcilers) invalidate it or bypass it.

## Metrics
`st_indexer_ch_query_duration_seconds_{count,sum,bucket}{shape=...}`, `st_indexer_ch_query_rows_returned_*`, `st_indexer_ch_query_failures_total`;
`st_indexer_cold_card_reads_total{arm,outcome=served|absent|neg_cached|error}`; `st_indexer_terminal_http_requests_total{route=token|pools|open|search|snapshot...}`, `st_indexer_terminal_http_seconds_*`;
`st_indexer_search_metrics_route_total`; `st_indexer_token_card_sticky_total{outcome}`, `st_indexer_token_card_writes_total`; `st_indexer_graduations_total`; `st_indexer_tokens_batch_mints_cold_{read,cached}_total` (POST /pulse/tokens, separate shape `tokens_batch_cold`).
At 10-19 23:00Z (1 h): search_mint_in 23,400, token_card_lookup 9,750, creates_lookup 6,495, graduations_lookup 6,466.
