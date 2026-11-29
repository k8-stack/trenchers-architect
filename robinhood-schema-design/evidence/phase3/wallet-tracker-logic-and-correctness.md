# Wallet tracker: why it reads what it reads, and what its correctness rules are (Phase 3)

Read-only code research. Subsystem: `st-wallet-tracker` and the ClickHouse database `wallet_tracker`.
Written 2026-11-23. No production access. No ClickHouse query, no kubectl, no cargo.
Code read through git objects only at commit `7541a10fc9` (merge of PR #4849, 2026-11-23 15:11 IST).

## 0. How to read this file

Path aliases.

| Alias | Path at 7541a10fc9 |
|---|---|
| `SV/` | `crates/st-wallet-tracker/src/service/` |
| `CORE/` | `crates/st-wallet-tracker/src/core/` |
| `SCH/` | `crates/st-wallet-tracker/schema/clickhouse/` |
| `DOC` | `docs/architecture/st-wallet-tracker.md` (8,856 lines) |
| `K8S/` | `k8s/frankfurt/apps/` |

Bare file names below are shortened: `task.rs`, `hot.rs`, `ckpt.rs`, `card.rs` are `SV/events/`; `card_ch.rs`, `card_store.rs`, `ch.rs`, `ch_queries.rs`, `rows.rs` are `SV/store/`; `pnl.rs`, `paged_fold.rs`, `card_read.rs`, `coverage.rs`, `monitor.rs`, `portfolio.rs` are `SV/api/`; `rederive.rs`, `walk.rs`, `rederive_sweep.rs`, `batch.rs` are `SV/history/`; `walker.rs`, `rebuild.rs`, `writer.rs`, `ckpt_lineage.rs`, `fold_cache.rs`, `config.rs`, `epoch.rs`, `card_seed.rs` are `SV/`; `wallet_ckpt.rs`, `card_tally.rs`, `report.rs` are `CORE/fold/`; `model.rs` is `CORE/`; `tx.rs` is `CORE/svm/`.

Rules used.

- Every claim has a file and line at 7541a10fc9. Short quotes are verbatim.
- INFERRED marks anything the code does not say outright.
- OBSERVATION marks "this could be answered from X, which the code already stores". It is not a recommendation.
- The previous inventory (`evidence/phase2/code-query-inventory-wallet-tracker.md`) was used as a map. Every line I rely on was re-opened.
- Commit times from git are IST (+0530). The measurement window 2026-11-17..11-22 in `02-query-workload-analysis.md` is a ClickHouse date. Git does not say when a commit reached production. Where I say "in window" I mean "merged before the window ended, and the metric moved". Section G explains.

### 0.1 Where the code and the doc disagree

| # | Doc says | Code says | Which to trust |
|---|---|---|---|
| 1 | `DOC:1319` "`PARSER_VERSION` is 7" | `CORE/model.rs:224` `pub const PARSER_VERSION: u16 = 13` | code. The prose was not updated after 7 |
| 2 | `DOC:2249` raw_tx "~1,000" bytes a row | `DOC:1346` says bodies are "3.5 to 10.8 KB a row on average on the eight deepest staging wallets"; phase 2 `parts.tsv` gives 4.58 KB uncompressed on prod | measured values |
| 3 | `DOC:3587` "the walker's re-derive above 196,607 rows also still read whole" | the re-derive reads one bounded page range at a time (`SV/history/rederive.rs:1-60`, `:611-635`, `DOC:1401` "Chunked rederive (TRE-7615)") | code. The sentence in 8.9 is stale |
| 4 | `DOC:5140` (8.9.8 "Why a read still folds", item 1): a wallet the hot state cannot vouch for is invalidated | since S3 (`f1e5ade57e`, 11-23) `HotApply::Unavailable` wakes a checkpoint catch-up first (`SV/events/task.rs:690-717`) | code. 8.9.8 describes the gap as it stood before S3 to S5 |
| 5 | `K8S/st-wallet-tracker-api.yaml:141` comment "WT_PNL_METHOD (wac; phase 4 pins fifo...)" | the variable is not set; the default is WAC (`SV/config.rs:788-791`) | code |
| 6 | `SV/events/config.rs:10` and `:42` default `WT_UI_HOT_POSITIONS` 200,000 | manifest sets 50,000 (`K8S/st-wallet-tracker.yaml:245`) | manifest wins in prod |

## 1. The answer in short

1. **Wallets that "have a stored summary" are not the main readers of `card_head_exists` and `card_heads`.** The commit that added `card_head_exists` says 96.8 % of the 2.1 M head reads a day (2026-11-17) were for "checkpoint wallets that have no card" (`SV/store/card_ch.rs:365-371`, `DOC:5726-5735`, commit `e1651d291e`). These are wallets too big to seed in RAM. Every confirmed trade of one runs a catch-up that reads the head first (`SV/events/ckpt.rs:500-520`).
2. **Every card write reads the head first, by design, because ClickHouse has no compare-and-set.** The read is the guard (`SV/store/card_ch.rs:1-24` module doc, `:1445-1447`, `SV/store/card_store.rs:796-808`). No head cache exists in `card_ch.rs` (a grep for "cache" finds nothing). INFERRED: the writer re-reads because the walker and the API can replace the head between two trades.
3. **The writer's per-trade state is in RAM only, and only for wallets it was able to seed.** The hot state holds positions, at most 50,000 positions in prod (`K8S/st-wallet-tracker.yaml:245`), seeded by reading the whole wallet up to 196,607 rows (`SV/events/config.rs:49`). After a restart, an eviction (1 h back-off, `SV/events/hot.rs:74`) or a dropped batch, a wallet is read whole again (`SV/events/task.rs:1385-1450`).
4. **The count before each read is a memory guard, not a freshness check.** It exists so that a whale never lands whole in a 2 to 4 GiB pod (`SV/events/task.rs:1376-1384`; `DOC:3433` and `DOC:3503` record two OOM events of the API at 3 to 4 GiB of rows, TRE-8334). The count decides one thing: read now, read in pages, refuse, or back off.
5. **`version_probe` is a change detector, and for the re-derive it is not even used.** The re-derive guard says "Its size is not used: the run reads one bounded page range at a time" (`SV/walker.rs:1603-1605`) and since TRE-10463 it lets the run go on when the probe times out (`SV/walker.rs:1606-1620`).
6. **Per-trade advance exists and is the target design, but it has hard exits.** The step refuses and asks for a rebuild on: a late tx, a repeated signature, an LP leg, an intent hand-off fill or rival, a paired-pool swap valued from a trusted trade, more than 512 touched episode rows, more than 256 hand-offs, an aggregate that cannot take a sum back out, a lost open basis, a stale row version (`CORE/fold/wallet_ckpt.rs:219-262`, `:552-690`). A rate that is not settled makes it wait up to 600 s (`SV/events/config.rs:53`).
7. **Out-of-order and backfilled history cannot be applied to a stored state. It makes the state invalid.** Hot state: a key at or below the applied key that is not one of the last 64 drops the state and re-reads the wallet (`SV/events/hot.rs:1360-1370`, `SV/events/task.rs:744-764`). Checkpoint: `Late` is a rebuild (`CORE/fold/wallet_ckpt.rs:563-565`).
8. **The walker's writes never reach the hot state.** The events task applies only `Source::Stream` rows (`SV/events/task.rs:564-566`). A heal, backfill or re-derive moves the ledger under a card. Detection is the 5-minute I6 check, the 15-minute prefix check, the head guard of the next advance, and the walker's own rebuild after a job ends. INFERRED for the exact order.
9. **`raw_tx.body` is a reduced, normalized transaction (`SvmTx`) as JSON, not the RPC payload.** One row per (wallet, transaction), so a transaction that touches two tracked wallets is stored twice (`SV/writer.rs:505-519`). The only reader is the re-derive (`SV/store/ch.rs:1341`, `SV/history/rederive.rs:299`). No TTL. No doc text about moving it.
10. **PARSER_VERSION is 13 (bumped 2026-11-09). Each bump makes every wallet's `raw_tx` readable again** by the sweep (2 jobs in flight, 6 h retry window). The rate is about 1,000 rows a page, 29,784 to 33,632 pages a day (phase 2), so one pass of 934 M rows is about a month. INFERRED from phase 2 numbers.
11. **The 11-18 `card_head_exists` change explains the 20x drop of `card_heads`.** It is confirmed by the call counts in `02-query-workload-analysis.md:210-215` (0 calls on 11-17, 1.06 M on 11-18).
12. **Most of the changes on 2026-11-23 add reads before they remove any.** S2 adds delta reads to every hot advance, S3 adds catch-ups for unvouched wallets, S4 makes every rebuild write a lineage, and the pending floor adds `wallet_card_pending` reads to every card read (section G).

## 2. A. Why a wallet with a stored summary is still read so often

### 2.1 The five loops that issue the reads

| Loop | Process | Trigger | Code |
|---|---|---|---|
| L1 per-trade card write | writer | every confirmed stream tx of a tracked wallet | `SV/events/task.rs:564-590` calls `confirmed_tx`, then `apply_hot` at `:641` |
| L2 checkpoint catch-up | writer | every tx of a wallet in checkpoint mode; also a 30 s tick; also a 15 min prefix check | `SV/events/task.rs:649-654` `ckpt_wake`; `SV/events/ckpt.rs:56` `CKPT_TICK_MS`; `:84` `PREFIX_CHECK_EVERY_MS` |
| L3 hot-state seed and I6 check | writer | first tx after boot, eviction, drop; and one wallet every 5 min | `SV/events/task.rs:76` `CHECK_EVERY_MS`; `:975-981` |
| L4 rebuild and re-derive | walker | a walk or heal job ends `done`; a re-derive sweep tick; a durable rebuild request | `SV/rebuild.rs:1-30`, `SV/walker.rs:1590-1625`, `SV/history/rederive_sweep.rs:1-60` |
| L5 API fold | api | a `/pnl` read the stored card cannot answer | `SV/api/pnl.rs:2158` `pnl_from_card`, then `:1159` `fold_until` |

What one confirmed trade does (`SV/events/task.rs:641-717`):

```rust
if self.ckpt_io.is_some() && self.hot.ckpt_mode(&tx.wallet) {
    self.ckpt_wake(&tx.wallet, Some(tx), now_ms);          // L2: catch-up from stored lineage
    return None;
}
...
match self.hot.apply(tx, legs, now_ms) {
    HotApply::Applied(positions) => { self.card_advanced(tx, legs, prev); ... }   // L1: one AdvanceDelta write
    HotApply::NeedsSeed  => { self.card_invalidated(...); self.spawn_seed(...) }  // L3: read whole wallet
    HotApply::Dropped    => { self.card_dropped(...) }                             // invalidate, then seed
    HotApply::Queued     => { self.card_invalidated(...) }
    HotApply::Unavailable => { let deferred = self.ckpt_unvouched(tx, now_ms); self.card_unvouched(...) }
```

Every arm except `Duplicate` ends in a card write (`AdvanceDelta`, `Invalidate` or `Pending`) or a catch-up. Every card write begins with `ChCardStore::stored` and so with `card_head_exists` (section 2.2).

### 2.2 `card_head_exists` and `card_heads`

| Item | Detail |
|---|---|
| Statement | `SV/store/card_ch.rs:372-380` and `:349-363` |
| Issued by | `ChCardStore::newest_head` (`card_ch.rs:1112-1131`): `if !self.tables.card_head_exists(chain, method, wallet).await? { return Ok(None); }` then `card_heads(...)` |
| Callers of `newest_head` | `stored()` at `card_ch.rs:1175`, used by `write_full` guard `:1246`, `write_advance` `:1445`, `read_ckpt_rows` path `:1642`, `stamp` `:2090`, `invalidate_if_head` `:2258`, `ckpt_invalidated` `:2273`, `:2302`, `:2323`, pending `:2531` |
| Trigger | each confirmed tx of a tracked wallet (L1, L2); each invalidation; each 30 s catch-up retry; each prefix check; walker `stamp` for rebuild sweeps |
| Reconstructs state from history? | No. It reads the stored card head itself. |
| Why the stored state is "not used" | It is the stored state. What is repeated is the guard read. The code comment at `card_ch.rs:1-24` says: "ClickHouse has no compare-and-set. The guards decide in this process (one persister shard owns a wallet, `card_store::shard_of`), and the table's version decides between processes". The guard `advances` needs the head's applied key and tx count to equal what the hot state held before this tx (`card_store.rs:796-808`). |
| What would have to be true for it not to run | The writer would have to know the head it wrote last and know that no other process wrote since. The code has no such cache and no ownership marker. INFERRED. |
| Mix of callers | Per `DOC:5726-5735`, 96.8 % of the head reads on 2026-11-17 found no card. After 11-18 the cheap probe answers those. A wallet with a card still pays both reads. |
| Merging | `coalesce` merges consecutive plain advances of one card into one write (`card_store.rs:1921-1938`). The doc says the persister "does not coalesce checkpoint advances" (`DOC:4464`). So the 11-23 S2 change turns the hot advance into a non-coalesced write. |

Why wallets without a card exist at all (this is the center of the premise): a checkpoint wallet gets a card only when the walker's whale lineage or a paged fold wrote one. A paged fold refuses or parks a big wallet when it has no memory room (`SV/api/paged_fold.rs:490-520`, `DOC:3466-3470` "it refused about 92 big wallets (10k-30k positions) every hour on 2026-11-22"). With no card there is no lineage, so every tx's catch-up ends `NoLineage` (`SV/events/ckpt.rs:420`), invalidates, and asks the walker for a rebuild (`ckpt.rs:1379-1402`). The 11-19 commit `0df5846a1c` records 648,047 no-lineage runs that day, each one a `card_head_exists` call.

Observation (from code, not production): one wallet at 161,935 `card_head_exists` calls on 11-22 (phase 2 table) is consistent with a busy wallet in checkpoint mode: every tx makes at least two head reads (catch-up head, then the advance or invalidation).

### 2.3 `card_positions` and `card_position_vers`

| Item | `card_positions` (S29) | `card_position_vers` (S30) |
|---|---|---|
| Statement | `card_ch.rs:398-423` (two-stage text since `31f56ece62`, 11-23) | `card_ch.rs:447-458` |
| Caller | the API card read `read_head` (`SV/api/card_read.rs`, `pnl.rs:1942-1990`), `/monitor`, `/portfolio` | same, plus every write guard: `slot_top` (`card_ch.rs:1186`), advance rows, stamp, read_ckpt |
| Trigger | a `/pnl` or `/positions/{asset}` request for a wallet with a card | a card read, and each advance or invalidation (to find a torn newer row) |
| From stored history? | No. Both read stored positions. `report` is the stored per-position JSON (about 3.4 KB, `card_ch.rs:387-390`). | No. It reads only `ver` columns (no FINAL) to prove no torn write. |
| Why not use stored state | They are the stored state. The read rule serves a card "only when no row of its slot is newer than it" (`card_ch.rs:15-35`), so position versions must be read after the positions. | same |
| What would make it unnecessary | A reader that trusts one head row. The code deliberately does not: a torn or racing write is detected by reading versions (`card_ch.rs:25-41`). |

OBSERVATION: the old one-statement text read the wallet's granule in every part (p50 13 parts, 125 MB per call, `card_ch.rs:387-395`). The 11-23 text reads `report` only for listed keys. That is a cost fix, not a logic change.

### 2.4 `fold_page_tx_rows` and `fold_page_leg_rows` (the count pair)

| Item | Detail |
|---|---|
| Statements | `SV/store/ch_queries.rs:366-392`. `count()` over a wallet and a height range, no FINAL, `LIMIT 1` |
| Issued by | `wallet_page_size` (`SV/store/ch.rs:1701-1716`), which runs the tx count then the leg count. `wallet_tx_count` (`ch.rs:1719-1727`) runs only the tx one. |
| Callers | hot seed and I6 check `SV/events/task.rs:1397`; catch-up tail `SV/events/ckpt.rs:520`; lineage rebuild `SV/ckpt_lineage.rs:672,699,757`; first card `SV/walker.rs:311`; paged fold per page `SV/api/paged_fold.rs:472`; re-derive per page `SV/history/rederive.rs:611-621` via `SV/history/walk.rs:1495-1504`; prefix check (tx only) `ckpt.rs:1597` |
| Trigger | immediately before any read that could be large |
| What it decides | the budget decisions of section D |
| From stored history? | It re-counts rows that the ledger holds. The card head holds `ledger_txs` (always) and `ledger_rows` and `ledger_legs` (only for a fold card; a hot advance writes `ledger: None`, `card_ch.rs:1538`). |
| Why not use the stored count | The count is of a height range or of the tail above the head, which a head-time total does not give. For a seed it is the total for the wallet now, and the wallet can grow after a card was written. The code also says why a count and not a wallet average: "one tx can hold most of a wallet's legs and a wallet average would let that page load before it is refused" (`DOC:3448`). |
| Rows read per call | Each call reads one granule per part (about 60 K and 48 K rows, phase 2). That floor is a storage effect, not an application choice. |

### 2.5 `version_probe`

| Item | Detail |
|---|---|
| Statement | `ch_queries.rs:479-491`: `count()`, `max(recorded_at)`, `sum(leg_count)` over `wallet_tx` by wallet, no FINAL |
| Meaning | "a change detector, not a count of truth" (`ch_queries.rs:488-489` `index_use`). Any insert, late backfill included, moves it (`DOC:3588-3592`). |
| Callers | API fold `pnl.rs:1168`; warm-up round `pnl.rs:1355`; coverage floor `api/coverage.rs:742`; `api/portfolio.rs:710`; `api/monitor.rs` background; shadow checks `shadow/mod.rs:234`; whale/small lineage `ckpt_lineage.rs:690`; re-derive guard `walker.rs:1606` |
| Which of these run in prod | In prod the API probe runs only when the card cannot answer. The walker user owns the measured volume (phase 2). The walker callers are warm-up after a walk or heal (`pnl.rs:1355`), lineage rebuild (`ckpt_lineage.rs:690`) and the re-derive guard (`walker.rs:1606`). INFERRED ranking: warm-up and lineage rebuild first, because the re-derive guard runs once per job (62 jobs a day per `4d10453033`). |
| From stored history? | Yes in effect: it scans every row of the wallet to learn whether the wallet moved. |
| Why not a stored value | The fold cache key is the probe result (`pnl.rs:1186`, `fold_cache.get(&identity, ledger, rate_version)`). It is a cache validity check for an in-memory fold that lives in one API pod. The stored card does not use it. A card read serves a head without comparing it to the ledger: "the read path serves a stored head without comparing it to the ledger (`api/card_read.rs` `stored_is_older` compares it only to this process's summary)" (`SV/events/ckpt.rs:78-81`). |
| For the re-derive | not needed. `SV/walker.rs:1603-1605`: "The version probe: a store that cannot answer it would fail the run's first read too... Its size is not used". OBSERVATION: the probe's only job there is a liveness check. |
| What was already stored that answers "has anything changed" | `wallet_card.ledger_max_recorded_at_ms`, `ledger_rows`, `ledger_legs` for a fold card (`SCH/0006_wallet_card.sql`; `card_ch.rs:96-110`); `wallet_card_pending` floor; the checkpoint wallet row `aggregates.txs` and `applied_through` (`wallet_ckpt.rs:76-100`). A hot advance clears `ledger` (`card_ch.rs:1538`), so those are present only on whole cards. |

### 2.6 `fold_page_bounds`

| Item | Detail |
|---|---|
| Statement | `ch_queries.rs:353-365`: `groupArray(height)` sorted, then every `page_txs`-th height. Reads one key column of the whole wallet, no FINAL. |
| Caller | `PagedJob::pages` `api/paged_fold.rs:448`; `wallet_page_bounds` `ch.rs:1682` |
| Trigger | a paged fold: the wallet weighs more than the fold row budget (`pnl.rs:1010-1016`, `:1203`) |
| What it decides | the cut heights of the pages (default 20,000 txs, `config.rs:226`). It is computed once per fold. |
| From stored history? | Yes: it re-derives the height distribution of the wallet every fold. |
| Why not stored | No cut heights are stored. The paged fold has no checkpoint resume at all: it folds every page from genesis and may cut to a card rollup in memory (`DOC:3448-3580`; `DOC:3580` "Resuming from saved fold state would remove it"). |

### 2.7 `fold_wallet_tx_page` and `fold_legs_page`

| Item | Detail |
|---|---|
| Statements | `ch_queries.rs:396-433`: FINAL, wallet, `height >= from AND height < to`. About 44 of 52 and 25 of 35 columns |
| Callers | (1) paged fold pages `paged_fold.rs:534`; (2) re-derive `stored_identities_in` `history/walk.rs:1512-1522` (`wallet_rows_between_for_rewrite`); (3) lineage tail rows `ckpt_lineage.rs:682` (`rows_after`, from the head height to the end); (4) small-lane lineage reads the whole ledger as its tail |
| Trigger | rebuild after a walk or heal; sweep rebuild; cold API fold of a whale; each re-derive page |
| From stored history? | Yes. They read the full ledger rows. |
| Why the stored card is not used | For a rebuild the point is to rewrite the card whole. The code does not step from the previous lineage in the walker's whale path: it runs "a paged fold with no compaction ([`PagedJob::run_ckpt`]) cut to rows from its settled folder" (`ckpt_lineage.rs:5-12`). The small lane (since S4, 11-23) "steps every stored row from an empty wallet row" (`ckpt_lineage.rs:1-4,50-58`). So both start from genesis. |
| What would make it not run | A walk job whose rows land above the stored head could step the tail only. The code supports that for the writer catch-up (`events/ckpt.rs:500-640`) but not for the walker's rebuild. |

### 2.8 `fold_wallet_tx_capped` and `fold_legs_capped`

| Item | Detail |
|---|---|
| Statements | `ch_queries.rs:290-325`, `LIMIT cap` where cap is `WT_HOT_SEED_ROWS` plus one |
| Caller | `build_seed` `events/task.rs:1385-1430`, through `wallet_rows_capped` |
| Trigger | seed (first tx after boot, eviction, drop, queue overflow) and I6 check (every 5 min, one wallet) |
| What it does | reads the wallet's whole ledger, up to the cap |
| From stored history? | Yes. It rebuilds the hot state from rows. |
| Why the stored card is not used to seed | The hot state needs full `Position` values with episode rows and FIFO lots. The card's `pos_state.report` is a report, not the working state. The checkpoint rows (`pos_ckpt`) are the working state, but until S2 (11-23, `9648b36bcd`) a hot write ended the lineage: "a plain advance stores `ckpt` empty and a whole hot card carries none" (`DOC:5141-5143`). INFERRED: after S2 and S1's cut, seeding from `pos_ckpt` is possible but the code still seeds from the ledger (`build_seed` at `task.rs:1385` is unchanged). |
| Churn | `hot.rs:67-76`: "1,847 seed reads per 15 min for 19 hot wallets, half of the ClickHouse query CPU" on 2026-11-11, so an evicted wallet now backs off 1 h (`EVICT_RETRY_MS`). |
| What would have to be true | The wallet must stay in the 50,000-position book, and the writer must not restart. Also no dropped batch (`task.rs:928-960`), no switch flip, no out-of-order tx. |

### 2.9 `fold_wallet_tx` and `fold_legs`

| Item | Detail |
|---|---|
| Statements | `ch_queries.rs:262-320`, whole wallet, FINAL, cap 2,000,000 rows |
| Caller | `FoldFlight::fly` `pnl.rs:1010-1075`, `wallet_rows` |
| Trigger | the API serves `/pnl` and the card path answered `Fold` (reasons in `card_read.rs:75-137`): no head, stale, older than this pod's fold, rate refold, aggregates unknown, buckets unknown, sale groups unknown, tz off grid, not in card |
| From stored history? | Yes. |
| Why the stored card is not used | The card cannot answer when a part it needs is "unknown". Examples: a hot advance without write-time USD stores `aggregates = None` (`card_ch.rs:1522-1531`), a whale lineage has no 15-minute buckets (`ckpt_lineage.rs:46-48`), a hot seed claims no buckets (`DOC:4487-4513`). |
| In prod | the API pods fold only on a card miss. They cannot write the resulting card: "every api pod counts `wt_card_writes_total{kind="full_fold",outcome="refused"}`... the pod reads ClickHouse as wt_api with no writer password" (commit `51b0812f34`). So until 11-23 07:02 IST a cold wallet's API fold was never stored. After it, the API asks the walker for a rebuild (`SV/read_ask.rs`). |

### 2.10 `raw_tx_wallet`

See section E.

### 2.11 Summary table for A

| Query | Rebuilds state from stored history? | Stored state that exists | Why it is not used (code) |
|---|---|---|---|
| card_head_exists | no, it is the guard read | the head itself | no head cache; no CAS; guard needs freshest head |
| card_heads | no, same | same | same; reads 43 columns incl. `aggregates`, `ckpt` |
| fold_page_tx_rows / leg_rows | counts history | head `ledger_txs` (always), `ledger_rows` (whole cards only) | needs the count of a height range and of the tail above head; memory guard |
| version_probe | scans history for a change flag | head `ledger_*` (whole cards), checkpoint `aggregates.txs` | it validates an in-memory fold cache; not used for the re-derive |
| fold_page_bounds | scans heights | none | paged fold has no resume |
| fold_wallet_tx_page / fold_legs_page | yes, full rows | lineage rows (`pos_ckpt`) for wallets with one | walker rebuild writes the lineage whole; re-derive must re-read to compare and tombstone |
| fold_*_capped | yes, full rows | hot state RAM (lost on restart); `pos_ckpt` since S2 | seed reads rows; not changed on 11-23 |
| fold_wallet_tx / fold_legs | yes, full rows | the card (when servable) | card has unknown parts, no buckets for whales, API cannot store its fold |
| card_positions | no | reads stored rows | read rule needs versions |
| card_position_vers | no | reads stored rows | read rule needs versions |
| raw_tx_wallet | yes, archive of inputs | ledger rows (already derived) | re-derive needs the inputs, not the outputs |

## 3. B. What is advanced per trade and what is not

### 3.1 The stores of wallet-level state

| Store | Table.column | Written by | Advanced per trade? |
|---|---|---|---|
| Head | `wallet_card` (key chain, wallet, method) | writer (hot advance, invalidate, pending), walker (whole cards, lineage), API (cannot insert) | writer: yes while the wallet is hot or catching up. walker: whole rewrite. |
| Positions | `pos_state.report` (JSON `PositionReport`, 3.4 KB) | same | yes, touched positions only |
| Checkpoint wallet row | `wallet_card.ckpt` (JSON `WalletCkpt`) | walker lineage; hot writes since S2 | yes since S2/S3 for the wallets that have a lineage |
| Checkpoint asset rows | `pos_ckpt` (JSON `AssetCkpt`, ZSTD) | same | yes, touched rows |
| Buckets | `wallet_bucket` (15-minute rows, running totals) | walker (fold card, small lane), hot advance, catch-up (since S5) | yes while the head claims buckets; whale cards have none |
| Aggregates | `wallet_card.aggregates` (JSON `CardAggregates`) | same | yes, only when the write is priced |
| Hot working state | RAM of the writer (`HotWallet`) | writer | yes, per trade |
| Pending floor | `wallet_card_pending` (new 11-23) | writer | per unvouched trade |
| Ledger | `wallet_tx`, `legs`, `raw_tx` | writer (stream), walker | append and replace |

### 3.2 Per value

| Wallet value | Stored where | Advanced per trade or recomputed | Can it be advanced from previous state + the new tx alone? | Needs earlier history when | Evidence |
|---|---|---|---|---|---|
| Native balance (tradeable native, wSOL, stables, funding) | `wallet_card.aggregates` JSON `balances`; head columns `native_balance_known/raw` only on whole cards | per trade in `CardTally` (`WalletSums.balances`); a hot advance writes `native_balance_raw: None` | yes. A tx that observes no balance keeps the earlier one. | the aggregates are dropped when a tx is unpriced; reads then fold | `CORE/fold/card_tally.rs:33-57`, `card_ch.rs:1522-1540` |
| Transaction counts (`txs`, `txns`) | `aggregates.txs`, `aggregates.txns`; head `ledger_txs` | per trade | yes | a late tx changes the count below the head: prefix check compares `ledger_txs` to a ledger count | `report.rs:536,552`; `events/ckpt.rs:1581-1626` |
| Per-asset holdings and positions | `pos_state.report`, `pos_ckpt.ckpt` | per trade, touched assets only | yes if the position row exists | a position row older than the wallet row (`RowNewerThanWallet`), a stale row layout, an LP leg, over 512 episode rows | `wallet_ckpt.rs:219-262`, `card_tally.rs:145-170` |
| Realized PnL (native and USD) | in position reports and `aggregates.closed`; buckets | per trade | yes under WAC and FIFO (parity tests); the refusals above apply | an unvalued intent hand-off pairs with a later fill; a quoted pair is valued from `pulse.trades` | `DOC:5130-5136`; `wallet_ckpt.rs:621-634` |
| Unrealized PnL | not stored. Computed at read from held position rows and marks (Redis, then fallbacks) | at read | n/a | "Mark-dependent figures (the held positions' values) are never stored" | `report.rs:515-521`; `pnl.rs:2020-2040` |
| Win, loss, breakeven counts | `aggregates.wins/losses/breakeven/unscored`; bucket `wins`, `losses` | per trade | yes | an episode count needs the episode rows of the touched position | `report.rs:530-536` |
| 15-minute buckets (calendar, windows, win rate by day) | `wallet_bucket` | per trade, running totals on stored rows | yes, only while the head claims buckets | a whale (paged cut) lineage has none; a hot seed claims none; a bucket revisited with block times that go back "Not proven" | `DOC:4486`, `:4493-4510`; `ckpt_lineage.rs:46-50` |
| Cost basis, WAC | inside `Position<Wac>` rows | per trade | yes, integer floor division is exact | LP pool park: "its pool park is wallet history no row keeps" -> rebuild | `wallet_ckpt.rs:25-29` |
| Cost basis, FIFO | inside `Position<Fifo>` (lot queue) | per trade | yes if the touched positions fit a step | lot queue plus episodes over 512 rows -> refused; a FIFO card only exists when the method is set | `card_tally.rs:145-170`; `hot.rs:230-250` |
| Last active | `wallet_card.last_tx_ms` (max block time) | per trade | yes (`max`) | n/a | `card_ch.rs:1533` |
| Created mints | `wallet_tx.created_mints` array on ledger rows | not advanced. Read per request by `wallet_created_mints` over the whole wallet FINAL | would be a per-wallet distinct set | a re-parse changes `created_mints` on old rows | `ch_queries.rs:509-530`, `DOC:1846` |
| Fees, rent, unattributed, confidence reasons, rate source counts | `aggregates` | per trade | yes, `CardAggregates::advance` | "cannot take a sum back out" -> `AggregatesCannotMove` rebuild | `wallet_ckpt.rs:257-259`, `report.rs:694` |
| Coverage verdict | `wallet_card_coverage` | per coverage read | no, it is a read result | gap rows change it | `SCH/0006` |
| Per-transaction row (what the fold reads) | `wallet_tx`, `legs` | append per tx | n/a | n/a | `SCH/0001` |

### 3.3 Specific hazards

**FIFO lots.** The hot state and the checkpoint carry the lot queue inside the position. A step copies the touched positions and refuses past 512 episode rows plus lots (`card_tally.rs:145` `MAX_STEP_EPISODE_ROWS: usize = 512`, `:155-170` `step_fits`: "A refused tx leaves the tally dropped and the wallet's reads fold"). So FIFO per-trade state is exact but not bounded; the code bounds it by refusing.

**Which method is advanced.** The hot state holds one method, `WT_PNL_METHOD`, default WAC (`config.rs:788-791`, `hot.rs:1-30`). The card is keyed by method. INFERRED: only the WAC card is hot-advanced in prod. FIFO is a second fold over the same rows (`DOC:2590`), supported by `ckpt_step` and proven in tests, but nothing in the writer advances a FIFO head. A request for FIFO misses the card and folds.

**Out-of-order arrival.** `HotBook::apply` (`hot.rs:1325-1380`): a key at or below `applied_through` that is one of the last 64 (`RECENT_KEYS`) is `Duplicate`; any other is `Dropped` and the state is discarded. `card_dropped` invalidates the card and starts a whole seed (`task.rs:744-764`). The checkpoint step answers `Late` for a key below the applied key that is not a recent signature (`wallet_ckpt.rs:563-565`), which is a rebuild.

**Backfilled history below the head.** Not applied. It is detected. Writer side: the prefix check counts `wallet_tx` rows at or below the head key and compares with the head's tx count: "A different count means a tx landed inside the prefix after the head was written (or one was retracted), so the head is no longer a fold of its prefix" (`events/ckpt.rs:1566-1580`). A first mismatch only makes the wallet suspect; the second invalidates and asks for a rebuild. The walker side: the lineage requires that "the ledger's tx count at or below the new key must equal the txs the rows applied; a mismatch is a rebuild too" (`ckpt_lineage.rs:19-23`).

**A re-parsed transaction changing an old row.** Not applied either. A re-derive writes new rows at a higher `ver` and tombstones dropped identities (`DOC:1274-1316`). The stored head does not know. After a parser bump the checkpoint rows are refused as `StaleRow` ("A row of another layout, parser version or fold config", `wallet_ckpt.rs:221-222`). The fold checkpoint contract is stricter: a changed prefix revision `(rows, max ver, sum of ver)` refuses a resume (`DOC:4289-4296`). So a parser bump forces a whole rebuild for every wallet. The walker triggers it by the rebuild lane after a re-derive ends `done` (`rebuild.rs:1-20`).

**A retracted (forked) transaction.** Before write: "Never write an unconfirmed row" (`DOC:556`). Rows are written only when the slot is confirmed. After write: "the stream path never updates or tombstones rows for forks (no confirmed block has reverted, r3 4)... only the admin rederive path then tombstones that slot's rows" (`DOC:618-621`). So a stored row is not retracted in normal operation. The prefix check would detect a removed row by a count mismatch.

**Price-rate changes.** USD values depend on SOL/USD minute rates. The hot state pins the rate it used for each unsettled minute (`hot.rs:107-125`, `MAX_RATE_PINS` 512) so the 5-minute I6 check compares like with like. A write is `usd_final` only when every priced tx got a settled rate (`hot.rs:257-266`; `card_ch.rs:1518-1531`). Otherwise the head says USD unknown and "every read re-folds it". The checkpoint step waits on an unsettled rate up to `WT_CKPT_RATE_WAIT_SECS` = 600 s and then asks for a rebuild (`events/config.rs:53`, `ckpt.rs:1356-1368`). The fold checkpoint stores a `RateRev` digest of every SOL/USD read, so a corrected minute refuses a resume (`DOC:4296-4308`). Conclusion: the native side advances from state plus tx. The USD side advances only if the rate is final at write time.

**Intent hand-offs (gasless sells).** A hand-off is valued at a later fill up to 120 s later, and a rival hand-off unpairs it. The step refuses (`IntentHandoff`, `IntentBeforeNewest`) rather than guess (`wallet_ckpt.rs:621-626`, `DOC:4309-4318`). A prefix cut in the paged fold ends only where no hand-off is open (`DOC:3448`).

**Paired-pool swaps valued from a trusted trade.** `quoted::quoted_pair` -> `value_quoted_swap` reads `pulse.trades` rows (`wallet_ckpt.rs:627-634`). A late trusted-trade row changes an old valuation without a ledger row changing. The checkpoint refuses as `QuotedPair`.

**Rows the hot state does not see.** `task.rs:564-566`: `if tx.prov.source != Source::Stream ... { continue; }`. A heal, backfill or re-derive moves the ledger and the hot state is unaware.

### 3.4 What per-trade state needs beyond the previous state and the tx

| Need | Why |
|---|---|
| The head key and tx count equal to what the writer last wrote | guard `advances` (`card_store.rs:796-808`) |
| Touched asset rows, at most 256 | `CKPT_ASSETS_MAX` (`ch_queries.rs:1330`), `TooManyAssets` (`ckpt.rs:547`) |
| A settled SOL/USD rate for the tx minute | USD at write; otherwise wait or fold |
| The paired trade for a quoted swap | `load_quoted_trades` reads `pulse.trades` (`ckpt.rs:586`) |
| The last 64 signatures | repeated-signature guard; beyond `SIGNATURE_WINDOW` 512 slots the ledger's one row per signature decides (`DOC:4329-4333`) |
| Open hand-offs of the last 120 s | intent pairing |

## 4. C. Corrections, duplicates, reprocessing, idempotency

### 4.1 Versioning of each table

| Table | Engine and version | Version content | Source |
|---|---|---|---|
| `wallet_tx` | `ReplacingMergeTree(ver, is_deleted)`, key `(chain, wallet, height, signature)` | `ver = (parser_version << 48) \| seq48`; seq48 = `max(last + 1, (unix_ms - 2026-01-01) << 8)` | `SCH/0001`; `CORE/model.rs:566-640` |
| `legs` | `ReplacingMergeTree(ver, is_deleted)`, key `(.., signature, asset)` | same | same |
| `raw_tx` | `ReplacingMergeTree(norm_version)`, key `(chain, wallet, height, signature)`, no `is_deleted` | `norm_version` 1 (SvmTx shape); 0 is a provider item that `normalize_json` refused | `SCH/0001`; `SV/history/rederive.rs:98-102` |
| `wallet_card` | `ReplacingMergeTree(ver)`, key `(chain, wallet, method)` | `ver UInt256` from `ver_hi` and `ver_lo` | `SCH/0006` |
| `pos_state` | `ReplacingMergeTree(ver)`, key `(chain, wallet, method, slot, asset)` | same | `SCH/0006` |
| `pos_ckpt` | `ReplacingMergeTree`, key `(chain, wallet, method, slot, asset)` | the head's version | `SCH/0011` |
| `wallet_bucket` | same family | head version | `SCH/0007` |
| `wallet_card_pending` | `ReplacingMergeTree(ver)`, key `(chain, wallet, method)` | `ver` packs (generation, height, tx index, txs) in a UInt128 | `DOC:5718`, `SCH/0012` |

Key facts:

- "A newer parser always wins, a deletion included; within one parser the later write wins whatever the role (writer, walker, admin)... The writer epoch stays out of `ver`" (`DOC:1270-1275`).
- A deliberate replacement (tombstone, re-derive) writes `max(stored ver read with FINAL + 1, clock next)` (`model.rs:632-646` `next_replacement`).
- The card `ver`: `ver_hi = fold_version (16 bits) | height (40) | tx_index (32) | ledger_txs (40)`; `ver_lo = writer (1: fold 1, hot 0) | ledger_max_recorded_at_ms (43) | ledger_rows (40) | bump (44)` (`card_ch.rs:130-160`). A write is `max(rank(new revision, its ledger), head it replaced + 1)`; a stale row steps 2 (`:175-181`).
- Why two UInt128 halves: "212 bits, more than a UInt128, so the store writes two halves and the server computes `ver UInt256 DEFAULT ver_hi * 2^128 + ver_lo` (the client never sends a UInt256)" (`card_ch.rs:130-136`).
- `write_id` is a process-unique id per write and doubles as `base` of a whole card. It makes "two distinct writes with equal rows never share an `insert_deduplication_token`, while a resend of one block still does" (`card_ch.rs:213-229`).
- `slot` (0 or 1) alternates per whole card. A whole card writes all positions into the other slot under a new base, then the head last. An advance writes into the head's slot and base (`card_ch.rs:1-41`).
- A lineage fence is a `pos_state` row `~fence:<base>` at the top version (`FENCE_VER = (u128::MAX, u128::MAX)`, `card_ch.rs:185-205`). It makes an invalidation hold in every insert order.

### 4.2 Why "no compare-and-set"

`card_ch.rs:24`: "ClickHouse has no compare-and-set. The guards decide in this process (one persister shard owns a wallet, `card_store::shard_of`), and the table's version decides between processes (an API replica and the writer, or two API replicas)." Same text in `SCH/0006:6-10` and `DOC:5737-5740`. The writer epoch row has the same limit: "ClickHouse has no compare-and-swap, so two pods can claim one epoch: the higher nonce wins" (`SV/epoch.rs:1-10`).

Consequence: a write is "read head FINAL, run guards in process, insert". Two processes that both pass the guard on the same old head converge on the higher `ver` (`DOC:5760-5766`). One process owns one wallet's writes through the shard (`CARD_SHARDS` 4, `card_store.rs:70-72`).

### 4.3 Scenarios

| Scenario | What the code does | Where |
|---|---|---|
| Same tx delivered twice (stream replay or resend) | Ledger: rows replace by identity and each insert carries `insert_deduplication_token` (SHA-256 of the rows), window 1,000 blocks. Hot state: `recent` (last 64 keys) answers `Duplicate`. Events: `RecentPairs` (65,536 pairs) drops a repeated confirmed frame. Catch-up: a signature seen answers `AlreadyApplied`. A repeated signature at a later key is `RepeatedSignature`, a rebuild. | `SCH/0001:12-20`; `hot.rs:1360-1368`; `task.rs:114-140,585-589`; `wallet_ckpt.rs:563-570` |
| Sig seen at two heights | quarantine plus page; 48 h LRU guard in the writer (`Guard::Fresh / Same / Conflict`) | `DOC:1258-1262`; `writer.rs:419-429,761` |
| Late tx (below head) | hot: drop and re-seed; checkpoint: `Late`, invalidate with a floor and a durable rebuild request; head also caught by prefix count | `hot.rs:1360-1380`; `ckpt.rs:638-660`; `ckpt.rs:1566-1626` |
| Slot abandoned after rows written | Not expected. Rows are written only after the slot is confirmed. A confirmed slot that later fails to root pages `WtConfirmedOrphan` and only an admin re-derive tombstones. Before confirmation, a DEAD slot retracts pending frames; nothing was written. | `DOC:520-640` (5.7), `DOC:618-621` |
| Slot unresolved | After 750 slots past the finalized watermark the frames are dropped and a `finality_unresolved` gap row is written before any cursor passes | `DOC:631-640` |
| Parser version bump | sweep queues a `rederive` job per stale wallet; rows rewritten at higher `ver`; dropped identities tombstoned; rebuild lane then rewrites the card | `rederive_sweep.rs:1-60`; `rederive.rs:1-60`; `rebuild.rs:1-20` |
| Gap healed | heal job writes rows with `source = heal` through the walker. Hot state never sees them. The job ends `done`, the rebuild lane folds the wallet and writes a whole card. | `walker.rs`, `rebuild.rs:60-90` |
| Dropped batch in the writer | the batch's wallets get their cards invalidated, and checkpoint wallets get a durable rebuild request | `task.rs:928-960` |
| Two writers racing | writer epoch fence: claim `max + 1` and random nonce, confirm after `WT_EPOCH_CHECK_SECS` (10 s), re-check every 10 s; the higher `(epoch, nonce)` wins and the loser stops. The epoch is stamped in `writer_epoch` and not in `ver`. | `SV/epoch.rs:1-40` |
| Walker and writer both write a card | the version decides; `accepts`, `folded_from_an_older_ledger`, `advances` guards | `card_store.rs:607-680,796-808` |
| Two walker pods rebuild one wallet | each writes a whole card into one slot at one version; the read refuses that head for good until a durable rebuild is served by one pod | `card_seed.rs:50-60` (TRE-9463) |

### 4.4 What the read-before-write protects, and what breaks if skipped

The invariant the code names is: "a row is always one ledger prefix, never a mix" (`card_store.rs:15-18`). `advances` patches only a head that stands exactly where the hot state stood before the tx. Skipping the read would permit:

1. An advance on a head the walker had replaced by a rebuild of a different ledger prefix (txs count differs). The advance would add one tx to a card that already holds it, or skip one that a heal added.
2. An advance on a head that an invalidation had fenced. Read rule 1 only holds because the writer reads the head and refuses (`card_ch.rs:15-40`).
3. A pending floor overwritten by a lower one. The pending store keeps the max by version (`card_store.rs:716-780`).
4. A write after a torn write (positions landed, head did not). `slot_top` reads position versions to step over it (`card_ch.rs:1186`).

The read is also what turns a missed advance into a stale mark: `advance_is_behind` (`card_store.rs:815-836`) decides whether the head is now behind and must be invalidated.

## 5. D. Count-before-read and probe-before-fold

### 5.1 Why count first

| Reader | Count it issues | Decision it feeds | Code |
|---|---|---|---|
| Hot seed | `wallet_page_size(0, MAX)` | over `WT_HOT_SEED_ROWS` -> `TooBig`, ledger never read; else read capped | `task.rs:1376-1430` |
| Checkpoint catch-up | `wallet_page_size(head height, MAX)` | tail over `WT_CKPT_TAIL_ROWS` (4,096) -> refuse as `TailOver`; else read the tail | `ckpt.rs:515-540` |
| Paged fold | per page | `room_for_page`: fits, cut to card, or `NoRoom` | `paged_fold.rs:466-520` |
| Lineage rebuild | tail size | `room_for_page` else `TAIL_NO_ROOM` | `ckpt_lineage.rs:660-690` |
| First card | `wallet_page_size(0, MAX)` | over 5,000 txs -> "no first card, the ledger is not cold" | `walker.rs:292-320` |
| Re-derive page | range size | over the page row ceiling -> `PageTooLarge`, nothing loaded | `rederive.rs:611-632` |
| Prefix check | tx count `[0, head height]` | compare to head's tx count | `ckpt.rs:1597` |

The history is in the doc: the whole-wallet read was OOM-killing pods. Quote (`DOC:3433`): "production weighed 3,036,415 and 4,130,722 units (about 3 and 4 GiB) on a 2 GiB pod and the pod was OOM killed, taking every other wallet with it." And `DOC:3503`: "On 2026-11-12 23:46:54 UTC both `st-wallet-tracker-api` pods (2048 MiB) were OOM killed in the same second... about 630,000 txs". The wallet-tracker memory notes in `K8S/st-wallet-tracker.yaml:236-245` record the writer OOM at 98,000 positions on 11-11 and the 50,000 setting.

The count pair is "no `FINAL`, so rows not merged yet can only make the count high" (`ch_queries.rs:362-365`): the safe direction for a memory check.

### 5.2 Could the decision use data already in hand

| Decision | Data in hand | OBSERVATION |
|---|---|---|
| Seed or too big | head `ledger_txs` / `ledger_rows` / `ledger_legs` (fold cards only), checkpoint wallet row `aggregates.txs`, hot state `applied_txs` (RAM), checkpoint-mode marks `CKPT_MARK` in the book (`hot.rs:80,1242-1244`) | A wallet already marked `CKPT_MARK` never counts again ("it costs one map lookup, no row count", `hot.rs:1236-1241`). A wallet with a head knows its tx count at the head key. It does not know rows above the head. |
| Tail over limit | head key and `aggregates.txs`; the tail itself is by definition above the head | the tail count needs a ledger read or a signal from the writer. The writer itself inserted those rows, in the same process (`written` channel carries them: `task.rs:564`). INFERRED: the events task knows the number of stream rows since the last advance. |
| Page fits | first page of the read | the code checks again after the read ("rows that landed after the count are caught here", `paged_fold.rs:540-546`) |
| Fold cache valid | the probe | the head's `ledger_*` fields exist for fold cards |
| Prefix intact | head tx count | needs the ledger count to compare. OBSERVATION: nothing stored on the ledger side keeps a per-wallet count. |

What the code stores that answers "has anything changed since version X": `wallet_card.ledger_max_recorded_at_ms`, `ledger_rows`, `ledger_legs` (whole cards only); `wallet_card.height/tx_index/signature` and `ledger_txs` (all heads); `wallet_card_pending`; `wallet_derivation` and `coverage_span` rows in Postgres (the re-derive marker and spans); `watermarks` for lane cursors.

What the code stores that answers "how many rows does this wallet have": `aggregates.txs` (UInt32 count of folded txs), head `ledger_txs` (UInt64), `ledger_rows`, `ledger_legs`. A hot advance copies `ledger_txs` forward but sets `ledger: None`.

### 5.3 Why probe before fold

`DOC:3588-3592`: "The API keeps an LRU of folds keyed by (chain, wallet, method, fold_version), bounded by `WT_FOLD_CACHE_MB`, behind a cheap version probe... any insert, late backfill rows included, forces a refold, so late rows need no repair job. The probe runs before the rows are read, so a row landing in between costs one extra refold, never a stale entry." So the probe's job is cache validity and fold weight (`fold_weight(ledger.rows, ledger.legs)` at `pnl.rs:1203,1370`). The "cheap" in the comment is relative: it scans the wallet's key columns, no FINAL. The doc said it answered in 15 ms for 224,835 rows on staging (`ch_queries.rs:469-472`). On prod, 2.9 M rows per call (phase 2).

## 6. E. `raw_tx` and its body

### 6.1 Writers and readers

| Role | What | File:line |
|---|---|---|
| Writer, stream | `raw_record` builds a row from the promoted item for every wallet that holds a ledger row; pushed when `WT_RAW_ARCHIVE` is on (default on) | `SV/writer.rs:505-519`, `:761-765` |
| Writer, walk and heal | `raw_record` in the walk's batch; archives the normalized `SvmTx`, or the provider item when `normalize_json` refused it (norm_version 0) | `SV/history/walk.rs:1402-1413`, `:2983-3030`, `SV/history/batch.rs:515` |
| Insert | `INSERT_RAW_TX` | `ch_queries.rs:1486`, `ch.rs:1568` |
| Reader (only one in production) | `raw_txs` -> `raw_tx_wallet` page of 1,000, FINAL, ordered by height and signature | `ch.rs:1341-1370`; `rederive.rs:278-300`; `ch_queries.rs:1153-1166` |
| No other reader | `git grep .raw_txs(` outside tests finds only `rederive.rs:299` | |
| Retention | none. "no TTL on truth tables" (`DOC:1578`). `slot_log` (30 d) and `copy_outbox` (14 d) are the only TTLs. | `SCH/0001`; `DOC:1732,1791` |
| Moving elsewhere | The doc discusses moving the whole tracker database to its own server at 600 GiB (`DOC:2279-2291`, "move-out"), not moving `raw_tx` separately. I found no text about object storage or a cold tier for `raw_tx`. | |

### 6.2 What the body is

- Struct: `SvmTx` (`CORE/svm/tx.rs:17-44`), serde JSON. "Its serde JSON is the `raw_tx.body` archive format... a change to this shape bumps `NORM_VERSION`" (`tx.rs:1-6`); `NORM_VERSION = 1`.
- Fields: `slot, tx_index, signature, block_time_ms, failed, err, num_signatures, num_required_signatures, keys[], pre_lamports[], post_lamports[], pre_tokens[], post_tokens[], fee, events[] (decoded System, token, ATA and ComputeBudget instructions), calls[] (every other program call: position, program, accounts)`. `data_b58` is kept only for inner pump.fun and PumpSwap event-CPI calls and Meteora DLMM removals (`tx.rs:168-181`).
- It is a reduced form of the RPC transaction, not the full payload. It holds the whole account key list and all lamport and token balances for all accounts, not only the tracked wallet's.
- Stream bodies have no time. The stamped time lives in the `raw_tx.block_time` column (`DOC:1338-1345`; commit `d1944e4963`). `block_time_src` is not stored (`DOC:1344` "Known limit").
- Size: `DOC:1346`: "3.5 to 10.8 KB a row on average on the eight deepest staging wallets (largest 19,860 bytes)". Phase 2 `parts.tsv`: 4,278,672,563,485 raw bytes over 934,310,238 rows, 4.58 KB per row uncompressed. The column codec is `ZSTD(6)` (`SCH/0001:79-84`). The 1,000-byte planning figure at `DOC:2249` was not what was measured.

### 6.3 Which fields the re-derive uses

`read_body` (`rederive.rs:797`) returns an `ArchivedBody::Tx(SvmTx)` or an `Item(Value)`. The page is then `prune -> decompose` with the current `PARSER_VERSION` (`rederive.rs:1-25`). `decompose` takes the whole `SvmTx`. I confirmed by grep that `pre_lamports`, `post_lamports`, `pre_tokens`, `post_tokens`, `num_required_signatures`, `num_signatures`, `block_time_ms`, `tx_index` and `data_b58` are read in `prune.rs`, `decompose.rs`, `create.rs` or `fees.rs`. I did not confirm each of `keys`, `fee`, `events`, `calls`, `err`, `failed` by line. INFERRED: all fields of `SvmTx` can matter to some rule, because a parser change may start to read a field it ignored. A consumer that "does not need the complete payload" is not shown by the code. The columns the re-derive reads besides the body are `height`, `signature`, `tx_index`, `block_time`, `source`, `norm_version` (`ch_queries.rs:1153`).

Other consumers of the body: none besides the re-derive. The copy wire and the finality code do not read `raw_tx` (`git grep` found only the re-derive reader).

### 6.4 Why keyed per (wallet, transaction)

`SCH/0001:79-84`: "Input archive, wallet-keyed so a per-wallet re-derivation is one range read." The sort key is `(chain, wallet, height, signature)`. The writer builds one `raw_tx` row per (wallet, tx) pair it promotes (`writer.rs:505-519`, loop over `PromotedItem` with `item.wallet()`). So a tx touching two tracked wallets is stored twice with the same body. The doc's year-one size table counts "137k tracked trades/day + routes" at ~1,000 B (`DOC:2249`).

### 6.5 What triggers a re-derive

PARSER_VERSION history (`git log -G'pub const PARSER_VERSION'`, values read per commit):

| Version | Commit | Date (IST) | Subject |
|---|---|---|---|
| 1 | `7514fd4186` | 2026-10-10 | wallet-tracker: wave w0 round 1 |
| 2 | `bfa13a8412` | 2026-10-11 | parity fixes, PARSER_VERSION 2 and FOLD_VERSION 2 |
| 3 | `d8f2b11d3b` | 2026-10-14 | classify a sell with a route's dust third leg as a trade |
| 4 | `1ea4adb6e7` | 2026-10-20 | book Jupiter Ultra fee legs as fees |
| 5 | `7efe717469` | 2026-10-20 | a stable or wSOL transfer leg names its counterparty |
| 6 | `5823ce22e1` | 2026-10-20 | count the tokens a wallet created from its own walk |
| 7 | `ec77305633` | 2026-10-21 | bump so stored legs re-derive with the paired-route and fills rules |
| 8 | `8b3756d5ad` | 2026-10-22 | unknown-cost proceeds leave realized |
| 9 | `de6b1e14aa` | 2026-10-23 | an NFT sale or transfer is no token trade |
| 10 | `aab7bb296f` | 2026-10-25 | book the DLMM SOL-only deposit and withdraw as LP legs |
| 11 | `1a7580a090` | 2026-10-26 | DLMM LP legs carry the pool and the withdrawn share |
| 12 | `68fbf10bd5` | 2026-10-27 | every DLMM LP leg names the pair |
| 13 | `c0887ba612` | 2026-11-09 | pre-fix Transfers rows get their From |

`FOLD_VERSION` is 16 (`CORE/fold/mod.rs:166`). It needs no data repair: "no stored row derives from it" (`rederive_sweep.rs:55-57`). But `FOLD_VERSION` is inside the card `ver_hi`, so a bump makes every old card replaceable and every checkpoint row `StaleRow`.

Rule (`DOC:1389-1425`, `rederive_sweep.rs:1-60`): a wallet is stale while a non-`legacy` coverage span has an older `parser_version` and its `wallet_derivation` row records no clean full-range re-derive at the current version. Two entry points. (1) A user scan (prewarm) of a stale, covered wallet queues one full-range re-derive at the prewarm's priority. (2) The walker sweep (`WT_REDERIVE_SWEEP`, default on): at most `WT_REDERIVE_SWEEP_INFLIGHT` = 2 active jobs at priority 1, a 30 s tick (`SWEEP_TICK`) and a 600 s idle tick, the first pass 60 s after boot, most recently visited wallets first (`wallet_visit`), retry window `WT_REDERIVE_SWEEP_RETRY_HOURS` = 6 (`rederive_sweep.rs:82-91`).

### 6.6 How it pages, where the checkpoint is, why a page costs what it costs

- Page: `REDERIVE_PAGE_ROWS` = 1,000 archived rows (`rederive.rs:87`). Continues from the last `(height, signature)`.
- Per page the code issues: `raw_page` (S25) -> `page_identities`: size count pair (S06, S07) and `stored_identities_in` (S08, S09 via `wallet_rows_between_for_rewrite`) -> `rederive_page` (one insert batch, plus S21, S22 tombstone reads) (`rederive.rs:478-530`, `:611-632`).
- Checkpoint: every 20 full pages (`REDERIVE_CHECKPOINT_PAGES`, `rederive.rs:93`) in Postgres `wallet_derivation.resume_version/resume_height/resume_at` (`pg_queries.rs:466-500`). The next run of the same parser starts at that height. It does not help a run that ends `unarchived` before TRE-10618.
- Cost: `raw_tx_wallet` has `max_block_size = 128`, `max_execution_time = 60` (`ch_queries.rs:1160-1163`) so memory stays bounded. Every part holds some of the wallet's range, so a page reads at least one granule (1,024 rows) of `body` per part: phase 2 measured 57,174 rows and 275 MB per call for 998 returned. INFERRED from phase 2 plus the 59-part layout. The doc also says the time is mostly wait: the walker runs at ClickHouse priority 20 (`DOC:1346-1360`).
- Stuck loops fixed during the window: TRE-10463 (let big wallets run, 11-20), TRE-10618 (record `unarchived`, 11-21). Commit `4d10453033` says the unrecorded loop drove `raw_tx_wallet` "from ~1.2 TB/day to ~17 TB/day (17 wallets; 24 h: 62 rederive jobs, 40 ended unarchived, 1 derived)". Phase 2 shows 19.1 TB on 11-22, one day after that commit was written. Whether it was deployed by then is not in git. INFERRED: either it was not yet in prod, or the five wallets still running are genuine first passes. I cannot tell which.

## 7. F. Hot state, checkpoint mode and the limits

| Limit | Value (prod) | Bounds what | Why | Above the limit |
|---|---|---|---|---|
| `WT_UI_HOT_POSITIONS` | 50,000 (manifest `K8S/st-wallet-tracker.yaml:245`; code default 200,000 `events/config.rs:42`) | positions held in the writer's RAM across all hot wallets | writer pod 3 GiB; measured 17 to 23 KiB per position on a 530 MiB base; OOM at 98,000 on 11-11 (`K8S/st-wallet-tracker.yaml:236-245`) | LRU eviction; an evicted wallet backs off 1 h (`EVICT_RETRY_MS`, `hot.rs:74`); a wallet whose own positions exceed the whole budget backs off 1 h (`TOO_BIG_RETRY_MS`, `hot.rs:66`, `:1366-1372`). During back-off `HotApply::Unavailable`. |
| `WT_HOT_SEED_ROWS` | 196,607 rows (txs plus legs) (`events/config.rs:49`; manifest comment `K8S/st-wallet-tracker.yaml:257`) | the ledger read of one seed | "the pod's fold row budget shared by its workers"; two seeds at once (`SEED_CONCURRENCY` 2, `task.rs:80`) | `SeedBuilt::TooBig` -> `seed_too_big`: with learning on and fewer than 1,024 such wallets, the wallet is marked `CKPT_MARK` for good; else 1 h back-off (`hot.rs:1482-1496`) |
| `CKPT_WALLETS_MAX` | 1,024 (`hot.rs:84`) | wallets in checkpoint mode in the writer's book | the book keeps a few keys per wallet | the 1,025th too-big wallet gets the plain 1 h back-off (the behaviour before TRE-9339) |
| `WT_CKPT_BOOK_MAX` | 8,192 (`ckpt.rs:146`) | wallets in `CkptBook` (all woken wallets, since S3) | S3 made non-whale wallets enter the book | LRU eviction of idle non-whale wallets; an evicted card is invalidated; a full book falls back to invalidation (`f1e5ade57e`) |
| `WT_CKPT_TAIL_ROWS` | 4,096 (`events/config.rs:52`) | rows above the head one catch-up reads | "a few hundred trades of a busy wallet, far under one seed's budget" | `TailOver` refusal -> invalidate plus a rebuild request (`ckpt.rs:527`) |
| `CKPT_ASSETS_MAX` | 256 (`ch_queries.rs:1330`) | asset rows a catch-up touches | | `TooManyAssets` refusal (`ckpt.rs:547`) |
| `CKPT_LATE_MAX` | 8 (`ckpt.rs:52`) | late candidate txs per wallet between runs | | overflow: invalidate; non-whale without a durable request since S5 (`ckpt.rs:1328-1342`) |
| `MAX_STEP_EPISODE_ROWS` | 512 (`card_tally.rs:145`) | touched positions' episode rows plus FIFO lots a step copies | no copy per tx for long queues | `TooManyEpisodeRows` rebuild |
| `FOLD_ROW_BUDGET` | 1,000,000 units of 1 KiB (`fold_cache.rs:86`); the pod value is sized from the cgroup limit, 50 % share (`:114`) | rows of folds in flight at once | one tx row weighs 861 B and a leg 453 B, two copies, plus 144 B of state per leg (`fold_cache.rs:88-110,150-155`) | a wallet over the budget takes all of it; with `WT_FOLD_PAGE_TXS` > 0 it folds in pages; a whale refolds at most every `WT_FOLD_WHALE_REFOLD_SECS` (300 s) and answers `fold_stale` between |
| `WT_FOLD_PAGE_TXS` | 20,000 txs a page (`config.rs:226`) | one page of a paged fold | memory | page cut by height; one tx can hold most legs, so each page is counted first |
| Fold refusal | 10 min (`FOLD_REFUSED_RETRY`, `fold_cache.rs:247`) | repeat of a refused fold | | 503 `fold_pending`; walker refusals back off 30 s doubling to 1 h and park for a day after 3 over-share refusals (`ab65ad6146`, `951bb76ebd`) |
| Prefix checks | 8 per 30 s tick, each wallet every 15 min, rebuild pause 6 h (`ckpt.rs:84-113`) | the verification of stored heads | | busy height (over 4,096 rows at the head height) three times in a row invalidates (`PREFIX_BUSY_MAX`) |
| First card | 5,000 txs (`walker.rs:292`) | cold first card | | no first card; comes from the API fold or a rebuild |
| Writer pending seeds | `MAX_SEEDING` 256; `MAX_QUEUED_TXS` 1,024 (`hot.rs:58-61`) | seeds in flight; txs queued during a seed | | `Unavailable`; seed discarded and retried |
| Card queue | `CARD_QUEUE` 4,096, 4 shards (`card_store.rs:68-72`) | pending card writes | a full queue never blocks the pipeline | the write is dropped, the card invalidated, retried every 5 s (`LOST_RETRY`) |

### 7.1 The biggest wallets, end to end

1. A confirmed stream tx arrives. `apply_hot` sees `ckpt_mode(wallet)` and wakes a catch-up (`task.rs:649-654`). One catch-up runs per wallet at a time; a wake during a run is coalesced into one more run (`ckpt.rs:1-30`).
2. The catch-up reads the head's wallet row, counts the tail above the head height, reads the tail (capped at 4,096), reads the touched asset rows, steps each tx and writes one `advance_ckpt` (`ckpt.rs:500-640`).
3. If the wallet has no lineage, the run ends `NoLineage`. The card is invalidated with a floor, and a durable rebuild request goes to the walker (`ckpt.rs:1379-1402`).
4. The walker's whale lineage is a paged fold with no compaction that cuts the lineage rows from the settled folder (`ckpt_lineage.rs:5-12`). It reads the whole history, 20,000 txs a page, per rebuild. If the pod has no room it ends `NoRoom`, backs off 1 h (`CKPT_BACKOFF`), and a repeat refusal parks for a day.
5. A whale's card has no 15-minute buckets, so `/pnl` with a calendar answers `BucketsUnknown` and folds (`pnl.rs:1936`, `ckpt_lineage.rs:46-50`). Such a fold is a paged fold, and "a whale does not refold on every new tx": within 300 s it answers its last fold marked stale (`DOC:3578-3580`; `pnl.rs:1196-1215`).
6. Every 15 min the prefix check counts `[0, head height]` of the wallet's txs (`ckpt.rs:1597`). 8 wallets per 30 s tick.
7. The re-derive sweep reads the whole `raw_tx` of the wallet page by page (section E).

### 7.2 Where full-history reads remain even with all the machinery

| Path | Reads |
|---|---|
| Seed after boot, eviction, drop, queue overflow | whole wallet up to 196,607 rows |
| I6 check, 1 wallet per 5 min | whole wallet up to 196,607 rows |
| Walker rebuild after every `done` job | whole ledger (small lane) or paged whole history (whale) |
| API fold when the card cannot answer | whole wallet or paged |
| Prefix check | count over `[0, head]` |
| Version probe | count over the whole wallet |
| Re-derive | the whole `raw_tx` archive of the wallet, once per parser version |
| `wallet_created_mints` | every row of a wallet (FINAL, `ch_queries.rs:509-530`) |
| Late tx on a hot wallet | drop and whole re-seed |

## 8. G. What changed between 2026-11-14 and 2026-11-23

The crate and its three manifests changed in 157 commits (`git log --since=2026-11-14 --until=2026-11-24 7541a10fc9`). Most are provider-move work (TRE-9999), tests and review fixes. The ones below change a ClickHouse read or write path or the volume of one. Times are IST commit time.

Key facts on dating.

- Git does not say when a commit reached production. Dev and main promotion is separate (`DOC` branch flow). PR #4823 (`fix/wt-big-wallet-card`, which holds the 11-23 00:51 commits) merged to dev at `39d425115b`, 11-23 11:38 IST. The deployed commit named in phase 2 is the PR #4849 merge, 11-23 15:11 IST.
- A change is called "visible" when a metric in `02-query-workload-analysis.md:210-215` moved on the date. Otherwise the deploy date is unknown.

| # | Commit | Date and time | What changed on the ClickHouse path | Expected effect on volume | Window 11-17..11-22 |
|---|---|---|---|---|---|
| 1 | `d1944e4963` | 11-15 09:26 | re-derive keeps the stream's block time (`read_body` uses the raw row's `block_time`) | no query change. Rows re-derived before it were stored with time 0 and stayed "withheld" | before |
| 2 | `1e33a30b5a` | 11-15 09:56 | a sweep re-derive whose size probe timed out keeps its tried marker | removes a 30 s retry loop: two wallets timed out `version_probe` 1,392 times in 6 h | before |
| 3 | `39c8c1692b` | 11-16 00:48 | one permit-wait budget per small read | none in volume | before |
| 4 | `e1651d291e` | 11-18 17:12 | `card_head_exists` before `card_heads` (TRE-10211) | `card_heads` 2.17 M -> 1.23 M -> 0.105 M a day; `card_head_exists` 0 -> 1.06 M -> 2.06 M. Confirmed by the table in `02-query-workload-analysis.md:210-215` | in window, visible |
| 5 | `f0f2d3dec2` | 11-18 19:55 | re-derive page uses `wallet_rows_between_for_rewrite`: a torn set shown alike by two reads in a row is returned | 19 wallets stuck on an old parser can now finish. A torn page costs a second read. INFERRED up | in window, not visible alone |
| 6 | `0df5846a1c`, `d5f18b1e9e` | 11-19 23:30, 11-20 03:18 | "ask for a lost checkpoint lineage once per process" (`NoLineageChecked`, TRE-10211) | removes about 648,047 `card_head_exists` calls a day (11-19 count in the commit message). Phase 2: 2.06 M (11-19) -> 1.49 M (11-20) -> 1.10 M (11-21). Consistent | in window, visible |
| 7 | `5081ccc4c6` | 11-20 01:22 | a re-derive goes on when its `version_probe` hits the ClickHouse cap (TRE-10463) | 17 whale wallets that never rebuilt now run. `raw_tx_wallet` 1.29 TB (11-19) -> 6.4 -> 16.3 -> 19.1 TB (11-22). Matches the commit's own account | in window, visible |
| 8 | `3902688ecf`, `9b039af824`, `4a87551f11` | 11-20 to 11-21 | heal attempt pacing, anchor to the last attempt, clip overlapping gaps (Postgres and heal logic, TRE-10465) | fewer heal jobs ending `done`, so fewer rebuild submits. INFERRED | in window |
| 9 | `4d10453033` | 11-21 12:11 | record a re-derive that found unarchived rows (TRE-10618) | stops a loop that read `raw_tx` from genesis for 17 wallets. Expected `raw_tx_wallet` down. 11-22 still shows 19.1 TB, so either not deployed by then or other runs | in window, not visible in 11-22 data |
| 10 | `67cf5e3d93` | 11-22 11:38 | rebuild lane keeps one wait per wallet (coalesce) | about 36,000 dropped submits a day become coalesced; new wallets get a stored card; fewer duplicate folds | in window (deploy not known) |
| 11 | `d952308a57` | 11-22 11:46 | an undated leg's rate lookup is final | cards stop being withheld and retried: fewer repeat rebuilds, more stored cards | in window (deploy not known) |
| 12 | `31f56ece62` | 11-23 00:51 | `card_positions` two-stage text; stored-card budget 300 ms -> 1 s | `card_positions` new hash; smaller reads (131 MB -> keyed `report`) | after |
| 13 | `ab65ad6146`, `951bb76ebd`, `665ed1f167` (PR #4823) | 11-23 00:52, 07:04, 07:12 | the last page's finish is measured, not refused on a worst case; a refusal at the 1 h cap parks a day only after 3 over-share refusals | about 92 big wallets an hour that were refused after bounds and counts now finish: more completed paged folds, more card writes, fewer repeated refusals | after |
| 14 | `51b0812f34` | 11-23 07:02 | a cold API read with no card asks the walker for a durable rebuild (`read_ask`) | fewer cold API folds; more walker rebuilds | after |
| 15 | `ba41828802` (S1) | 11-23 07:12 | pure: cut a lineage from the hot state | none | after |
| 16 | `f1e5ade57e` (S3) | 11-23 07:53 | `Unavailable` wallets run a checkpoint catch-up instead of invalidating | more catch-up runs: each reads head (exists + heads), page count, tail, asset rows. Fewer API folds of those wallets | after |
| 17 | `9648b36bcd` (S2) | 11-23 07:55 | hot seed writes lineage; every hot advance is an `AdvanceDelta` that also writes `pos_ckpt` and reads its guard rows | per hot advance: extra `pos_ckpt`/torn-position reads and extra writes; no coalescing. INFERRED: `card_position_vers`/`ckpt_torn_positions` volume rises | after |
| 18 | `6fe37cb83a` (S4), `f16d0744d6` (S5) | 11-23 07:57, 08:18 | every walker rebuild writes a lineage (small lane steps the whole ledger); the catch-up carries bucket parts | whole-ledger reads per rebuild as before, plus `pos_ckpt` writes for every rebuilt wallet | after |
| 19 | `ea4161d290`, `f606698906`, `fb0a892039` (pending floor) | 11-23 13:02 to 14:33 | new `wallet_card_pending` table (`SCH/0012`); an unvouched deferred tx writes a floor; every card read reads it | new small reads per card read (`card_pending` S33) and per unvouched tx | after |
| 20 | W3 lane `d55f30799c` | 11-17 23:29 | new writer lane for token-balance inflows | `WT_LANE_W3` is off in prod (`K8S/st-wallet-tracker.yaml:209` comment) | no effect |
| 21 | TRE-9999 provider moves (about 60 commits, 11-16 to 11-20) | | gTFA on `HISTORY_RPC_URL`, Jupiter prices, block heal | change where history comes from, not the ClickHouse read shapes | none |

The "card_heads fell 20 times" statement in `02-query-workload-analysis.md:218` is row 4. The "more changes shipped on 2026-11-23" are rows 12 to 19.

## 9. H. Open design notes in code and docs

| Location | Quote | Meaning |
|---|---|---|
| `DOC:5126-5130` (8.9.8) | "Goal: every card and PnL field in ONE row per wallet (the `wallet_card` head, read FINAL by its key (chain, wallet, method)), moved on EACH trade by the fold's own step, so no read folds. PnL depends on trade order (cost basis per position), so the step runs on stored per-position state, never on a sum." | the target design. The owner ask is dated 2026-11-22 |
| `DOC:5156-5164` | the target flow: `trade --> hot state vouches? yes: hot advance AND its ckpt delta (head + touched AssetCkpt rows, one write); no: catch-up from the stored lineage (8.9.5, today's whale path)`; `late / out of order / refused / no lineage --> invalidate with a floor + durable rebuild request (8.9.7); the walker writes card + lineage whole. Never a guessed number.`; `read --> head FINAL by key: one row, no fold` | what S1 to S5 build |
| `DOC:5171-5172` | "Cost per trade on the S3 path: three key-scoped, bounded reads (head; tail at most `WT_CKPT_TAIL_ROWS`; touched assets at most `CKPT_ASSETS_MAX` = 256) and one insert set." | the team states the per-trade read cost it accepts |
| `DOC:5140-5148` | the four gaps: only too-big wallets in checkpoint mode; walker writes lineage only past `WT_HOT_SEED_ROWS` and every hot write ends one; "A lineage card has no 15-minute buckets"; "`CkptBook` keeps one entry per woken wallet with no bound" | gaps 1 to 4 were closed by S3, S4, S5 on 11-23 per `DOC:4487-4495` |
| `DOC:4486`, `:4513` | "Remaining: a whale (paged cut) lineage still has no buckets." "Not proven: a whale (paged cut) lineage has no buckets, so its calendar keeps the fold path; the parity runs on the in-memory tables, not a live ClickHouse." | open item |
| `DOC:3578-3580` | "A whale does not refold on every new tx... This is the price of a fold from the first tx: it costs the whole budget. Resuming from saved fold state would remove it." | the known cost of fold-from-genesis for whales |
| `DOC:4353` | "Not wired yet: no writer stores or reads a checkpoint in this change; the read path still folds from scratch (8.9)." | historical note for 8.9.1 |
| `DOC:4339-4345` | prefix revision `(rows, max ver, sum of ver)` and `RateRev` | the checkpoint is valid only for an unchanged prefix and unchanged rates |
| `events/hot.rs:67-76` | "Without it the book thrashes when the active wallets hold more positions than the budget... 1,847 seed reads per 15 min for 19 hot wallets, half of the ClickHouse query CPU" | known cost recorded |
| `K8S/st-wallet-tracker.yaml:236-245` | "Raise it only together with the memory limit, and only from a measured MiB per position." | the 50,000 limit |
| `SV/rebuild.rs:79-90` | "about 38,000 heal jobs a day ended `done`, mostly for the same few wallets with open gaps, and each one queued the wallet again" | rebuild loop that was coalesced on 11-22 |
| `SV/store/card_ch.rs:365-371` | "Most single-card reads are of wallets that have no card (a checkpoint wallet's catch-up and its invalidations, ~2.1 M a day)" | origin of `card_head_exists` |
| `card_ch.rs` module doc, last paragraph | fences "grow with invalidations, not with time (a TTL on fences of dead bases is a follow-up)" (`DOC:5824` "fences of bases older than the head's is a follow-up") | a TODO that would be DDL in `0006_wallet_card.sql` |
| `DOC:1405-1414` (re-derive) | "the next `PARSER_VERSION` still selects the wallet again; only a paid re-walk can add the missing bodies" | unarchived rows stay unarchived |
| `DOC:2279-2291` | move-out triggers: database 600 GiB; tracker share of query CPU above 30 % for 7 days; walker governor starved over half of 7 days | the only "move elsewhere" text, for the whole database |
| `SV/events/ckpt.rs:73-81` | the card read path "serves a stored head without comparing it to the ledger", so a card behind the ledger "must not stay readable as complete for long" | why invalidation is eager |
| `K8S/st-wallet-tracker-walker.yaml:48-50` | "Card rebuilds and folds are CPU and memory bound inside one pod (cpu limit 1)" | capacity note |

## 10. What this means for "which repeated reads could become incremental" (observations only)

These are observations from the code, not design advice.

1. The per-trade advance of positions, balances, counts, fees, buckets and aggregates exists and is parity-tested against the whole fold for WAC and FIFO (`DOC:5130-5136`; `core/tests/ckpt_props.rs`, `service/events/ckpt_tests.rs`). It is not exact for: LP legs, intent hand-off fills or rivals, quoted-pair swaps, late txs, repeated signatures, rows from other parsers, unsettled USD rates, and any step whose touched positions exceed 512 episode rows or 256 assets.
2. State advanced from the previous state alone is blind to ledger rows the writer did not see. All walker-written rows (backfill, heal, re-derive) are in that class. The code's answer is detection (prefix count, head guard, I6 check) and a whole rebuild, never a patch.
3. Every refusal ends in a whole rebuild from genesis (paged fold, or small lane from an empty wallet row). There is no "rebuild from the previous lineage plus the changed range" path in the walker. INFERRED from `ckpt_lineage.rs:1-60`.
4. The counts exist to bound memory. The memory bound only matters on paths that read rows. A path that steps from stored rows reads a tail bounded by `WT_CKPT_TAIL_ROWS`.
5. The reads that do not build state at all (`card_head_exists`, `card_heads`, `card_position_vers`, `card_pending`, `card_positions`) are the guard protocol of a store with no compare-and-set. Their volume follows the number of card writes and card reads, not the size of any wallet.
6. `raw_tx` is read only to re-derive. The re-derive needs the body and four small columns. Any other column (`recorded_at`, `source`) is read but unused by the decomposition. INFERRED.

## 11. Not determined

1. Whether `4d10453033` (11-21) and the other 11-22 commits were in production before the measurement ended. Git does not say.
2. How many of the 8,877 distinct `card_head_exists` wallets have a card, and how many are in checkpoint mode. Needs a ClickHouse query.
3. The split of `version_probe` calls among warm-up, lineage rebuild and re-derive guard. Needs `log_comment` plus caller, not available from SQL text alone.
4. Whether any API caller asks for FIFO. I read the tracker only; the st-api caller is outside this scope.
5. The exact size of the first card, `aggregates` and `ckpt` JSON per wallet (the phase 2 inventory says about 2.3 KB per head row on average, 6.6 MB per `card_heads` call at 0.2 rows returned).
6. Whether a heal written by the walker invalidates the writer's hot card at once. I found no direct path; the checks listed in finding 8 are what the code has. INFERRED.
