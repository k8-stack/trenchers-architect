# 09-holders / 30 - code references for the holder read shapes

Read-only research, 2026-10-17. I read the code with `git show`/`git grep` only.

**Code version.** The running image for both st-indexerd and st-api is
`f16360f8241f54a4e5dc3efc0a25f49877776bf9` (kubectl, 2026-10-17; "Merge pull request #3584 from dev",
14:19 +0530). This is 131 commits past `ebd949373`, so it replaced the image that was running on
10-16. In the files below, the only changes since `ebd949373` are in other areas. Every
file:line below refers to `f16360f82`. The baseline is `af9b3b44b` (2026-10-05).

Shape constants: `crates/st-common/src/ch_shapes.rs:223` HOLDER_BOOK_META_LOOKUP, `:258`
HOLDER_STATE_OWNERS, `:336` HOLDER_META, `:438` TERMINAL_HOLDER_FLOWS, `:441` TERMINAL_HOLDER_FANOUT.
Every shape below runs in st-indexerd. None runs in st-api.

Live table facts (system.parts, 2026-10-17):
- `pulse.transfers`: 2,678 active parts, 908 daily partitions, 481 M rows.
- `holder_state`: 16 parts, 1 partition, 272 M rows.
- `holder_book_meta`: 8 parts, 3.1 M rows.
- `holder_snapshots`: 10 parts, 1.7 M rows.

---

## F1 `terminal_holder_flows` and F2 `terminal_holder_fanout`

**SQL**
- F1: `crates/st-indexer/src/terminal/holder_flows.rs:229` `build_holder_flows_sql`. It filters on
  `WHERE mint = ? AND (to_owner IN page OR from_owner IN page)`, dedups with `LIMIT 1 BY signature,
  event_index`, then does an ARRAY JOIN of legs, a GROUP BY, and `LIMIT 257 BY`.
- F2: `:346` `build_fanout_sql`. It filters on `WHERE mint = ? AND kind='transfer' AND from_owner IN
  (main senders) AND (slot BETWEEN lo AND hi OR ...)`, with at most 128 merged ranges
  (`FANOUT_MAX_RANGES`). The ranges are the receipts' own 300-slot bucket plus the nearest
  neighbouring bucket (`fanout_ranges` `:389`).
- Both are executed in `read_flows` `:871`.
- Guard: `holder_flows_guard` `:363`, interactive lane, 5 s (`HOLDER_FLOWS_MAX_SECS`). It is passed
  as URL options, not as SETTINGS.

**Table and time bound.**
- `pulse.transfers` is `ReplacingMergeTree(block_time) PARTITION BY toYYYYMMDD(block_time) ORDER BY
  (mint, slot, signature, event_index)` (migration `0004:101-119`). Its TTL was later changed to
  move rows to cold after 60 days, with no delete (`0040:52`).
- F1 has **no time bound at all.** This is by design: see the module doc at `:63-65`. It rejects
  the card age as a floor because the CODEC adoption class can make the card age later than the
  real birth.
- F2 is bounded by slot only. Slot is the second key column. The partitions are by block_time,
  and F2 has no block_time predicate.
- **Why 9 M rows per call even for mints with no transfers (INFERRED):** each part where the mint
  falls between two marks costs about one granule. 2,678 parts at 8,192 rows each is about 22 M
  rows at most. Neither read prunes partitions, so the measured 9 M rows per call and the 54 % /
  95 % zero-row calls are mostly the cost of opening every part.
- **A bound that is already available:** `ch_bounds::creates_floor(client, mint)` combined with the
  rollup floor `mint_daily::earliest_floor_with_deadline`. The full trader aggregate already uses
  both (`terminal/traders.rs:1174` `trader_agg_floor`, `:596`
  `build_trader_agg_sql_floored(bound.predicate())`). The lower of the two floors defends against
  the replaced-create risk.
- For F2, `block_time BETWEEN` can be derived from F1's output. F1 already returns `first_ts`
  (`min(block_time)`) for each leg. A small `slot_to_time` margin would add partition pruning.

**Trigger.** User HTTP only, on two routes:
- `GET /terminal/{mint}/holders` (`http_server.rs:6462`, call at `:6646`)
- `GET /terminal/{mint}/top-traders` (`:6810`, call at `:6886`)

These are routed at `:9066-9067` and run inside a `tokio::join!` with the SOL-balance and funder
lookups. The workload map (3H) says the frontend asks for top traders on every terminal open and
refreshes it about every 20 s on live trades, so this read is not tied to the Holders tab only.

**Dedup.**
- A 20 s per-mint cache of the wallets read so far (`FLOWS_CACHE_TTL` `:120`, at most 512 mints and
  2,000 wallets).
- A single read in flight per mint (`flows_locks`).
- A failure cooldown (`note_outcome` `:791`) that sheds the mint and serves stale data.

**Consumer.** These rows fill the user-facing row columns `sender_kind`, `sender_fanout`,
`acquired_via`, `exit_state`, `unexplained_tokens`, `received_value_usd`, plus the wire field
`flows_enriched` (`apply_flows` `:643`). No bot reads them.

**Flags.** None. The read always runs when ClickHouse is configured.

**Metrics.** There is no metric specific to the flows read. Only the shared
`tape_holders_ch_reads` counter goes up when `queried`. The shed path logs a WARN "holder-flows read
SHED". Outcomes come from `ch_*{shape=...}` and query_log.

**Changes since af9b3b44b:** `ace148c15` (holder-walk durable holders read).

---

## O1 / O2 `holder_state_owners` and M2 batch `holder_book_meta_lookup`: the "durable trust" pass

**SQL** (`crates/st-indexer/src/holder_state_reader.rs`)
- M2 meta: `build_meta_sql` `:846`, `... ORDER BY mint, ver DESC LIMIT 1 BY mint`, called from
  `load_meta` `:994`.
- O1 epoch groups: `build_epoch_groups_sql` `:867`.
- O2 creator balance by `(mint, owner) IN`: `build_creator_balance_sql` `:883`.
- The shape comes from the label: `shape_for` `:719-724` maps `holder_book_meta` to the lookup shape
  and every other label to `holder_state_owners`.
- All three run under one shared 5 s deadline (`HOLDER_DURABLE_BUDGET_SECS`), on the background
  lane, behind a `ReadBreaker`.
- Orchestrated by `load_trusted` `:1213`.

**Tables.** `holder_state` is ReplacingMergeTree(ver) ORDER BY (mint, owner). `holder_book_meta` is
ORDER BY (mint) (migration `0034:98,127`). Neither is partitioned by time, so **a time bound does
not apply**. The key already bounds each read, and the cost comes from the number of calls and the
size of the `IN` lists.

**Trigger.**
- The reconciler sweep, every 30 s (`holder_reconciler.rs:63`, `HOLDER_SWEEP_SECS`). That is 2,880
  sweeps a day, which matches O1 at 2,828 calls and M2 at 2,854.
- The pass is set up at `:424-445` and runs at `:864`.
- The mints asked are (a) the mints due a dev% RPC this sweep and (b) a rotating sample of 32
  visible mints (`HOLDER_DURABLE_SAMPLE`, `:446-452`, `:800-830`).
- O2 runs only for mints with a trusted verdict.
- The pass is gated on `HOLDER_DURABLE_TRUST` being shadow or on, and on `HOLDER_SOURCE=stream`.

**Consumer.**
- In `shadow` mode, `serves()` is false (`:672`). The only output is the
  `cmp_agree/close/diverged` counters and the verdict counters.
- dev% is applied to a card only when `durable_mode.serves()` (reconciler `:937`).
- No other consumer exists. In particular, the gPA audit is never skipped (`:962-986`).

**Status: CONFIRMED still shadow.**
- The prod deploy env sets `HOLDER_DURABLE_TRUST=shadow`.
- `st_indexer_lane_enabled{lane="holder_durable_observe"}=1` and `{lane="holder_durable_trust"}=0`.
- `st_indexer_holder_durable_dev_filled_total` rose by 0 over 7 days.

**Correction to the workload map:** the pass is no longer all-reject. Over 7 days
`st_indexer_holder_durable_verdicts_total` shows:

| reason | count |
|---|---:|
| `trusted` | 401.6 K |
| `not_complete` | 201 K |
| `epoch_mismatch` | 30 K |
| `partial_book` | 5.4 K |
| `no_meta` | 4 K |
| `read_failed` | 1.8 K |

`..._count_divergence_total` shows agree 13.8 K, within_10pct 197 K, diverged 196 K. Trusted books
exist, but about half of them disagree with the live count by more than 10 %, and none is served.
The REMOVE verdict still holds. `HOLDER_DURABLE_TRUST=off` stops all three reads, because
`observes()` is false and so no client is made.

The O2 hash count (many hashes, 100-180 calls each) fits a `(mint, creator)` pair list that changes
every sweep.

**Changes since af9b3b44b:** `ace148c15`, `0219aa00a`, `f1374415a` (the holder-walk durable read,
`read_durable_top`). The reconciler has no commits.

---

## M1 single-mint `holder_book_meta_lookup`

There are two callers of `load_meta(ch, &[mint])`. Both get this shape through `shape_for`.

**1. Boot hydration** (`holder_hydrate.rs:635`).
- Called from the holder-stream bootstrap worker (`holder_stream.rs:4904-4935`).
- It runs only for the first book this process applies for a mint (`first_book`) and only when
  `armed_slot != 0`.
- Flag: `HOLDER_HYDRATE`, which defaults to ON (`holder_hydrate.rs:296-306`; unset in the prod
  deploy env).
- Consumer: when the result is `Hydrated`, the book replaces the gPAv2 walk. Every other outcome
  leads to the walk.

**2. Holders tab durable top** (`http_server.rs:6698` `durable_book_top` calls
`holder_state_reader::read_durable_top` `:1076`, whose meta read is at `:1099`).
- User route `/terminal/{mint}/holders`.
- Runs only when RAM is not holder-complete.
- The client is built with HOLDER_BOOK_READ, but `fetch()` re-tags the meta read as
  `holder_book_meta_lookup`.

**Status: CONFIRMED hydration never succeeds.** `st_indexer_holder_hydrations_total{outcome}` over
7 days:

| outcome | count |
|---|---:|
| `not_complete` | 458 K |
| `no_meta` | 325 K |
| `no_arming` | 767 |
| `read_failed` | 692 |
| `hydrated` | **0** |

- That is about 112 K attempts a day, which matches M1's 114,943 calls. The 62 K distinct mints and
  42 % zero rows fit `no_meta`.
- Lane gauge: `st_indexer_lane_enabled{lane="holder_hydrate"}=1`.
- `st_indexer_holder_book_downgrades_total` and `st_indexer_holder_durable_dev_filled_total` rose by
  about 1.69 M combined over 7 days. dev_filled alone is 0, so downgrades are about 1.69 M, roughly
  240 K a day. That fits the inferred self-downgrade, but this is still unproven. Follow-up: correlate
  each mint's downgrade `ver` with its hydration read.
- No commits since baseline in `holder_hydrate.rs` or the hydration call site.

No time bound applies (the table is keyed by mint). There is no positive or negative cache between
attempts. Each first bootstrap in each process asks again.

---

## M3a `holder_meta` sticky-supply lookup

**SQL.** `holder_meta_sticky.rs:254` `durable_resolved_sql`: `SELECT mint,
toString(argMax(supply_raw, ver)) ... WHERE mint IN (...) AND supply_resolved=1 AND supply_raw>0
GROUP BY mint`. Executed at `:280`, with a 10 s timeout, on the background lane.

**Trigger.** The resolver task started from `holder_stream.rs:3559`. It runs on every
`holder_book_meta` write that carries a Fallback supply for a mint the memo has no answer for.
Most of these writes are completeness downgrades. It reads batches of up to 1,000 rows from a queue
of 16,384.

**Dedup.** A memo of up to 200 K mints. Misses are memoized too (`record_lookup(m, None)`, `:301`).
The memo is cleared, not trimmed, when full, and is lost on restart.

**Consumer.** It rewrites the outgoing meta row's supply fields, which protects
`holder_book_meta.supply_raw`. It is a write-side guard, and the only readers it protects are the
two durable lanes above. Nothing user-facing reads it directly.

**Flag.** None. It is suppressed only by `output_mode` shadow (`ShadowSite::HolderMeta`).

**Metric.** `unverified_fallback_rows` / `note_unverified`.

**Changes since af9b3b44b:** `7538e858e`, `247a84bda` (confirmation-gate flags).

---

## M3b `holder_meta` snapshot newest-row read

**SQL.** `holder_snapshot_read.rs:279` `NEWEST_ROW_SQL`, `WHERE mint = ? ORDER BY ts DESC LIMIT 1`
on `holder_snapshots` (ORDER BY (mint, ts), no TTL). Executed by
`cohort_backfill.rs:234` `hydrate_holder_snapshot`.

**Trigger.**
- (a) The cohort-backfill adoption worker (`:6526`), once per adopted mint.
- (b) The 30 s cohort sweep (`:6692`), for every visible card where `top10_pct.is_none()`.
- There is no negative memo, so a mint with no row is asked again on every sweep. That explains the
  75 % zero rows and the repeat calls.

**Consumer.** User-facing. The result fills the card's `holder_count`, `top10_pct` and `dev_pct`
before the RPC reconciler runs.

**Metric.** `st_indexer_holder_snapshot_hydrates_total{outcome}`, last 24 h:

| outcome | count |
|---|---:|
| `no_row` | 20.7 K |
| `filled_count` | 3.6 K |
| `filled_top10_only` | 1.3 K |
| `query_error` | 156 |
| `nothing_usable` | 45 |

**Time bound.** Not needed. The read is a key point lookup with `LIMIT 1`.

The fix is to memoize `no_row` per mint, with a TTL.

**Changes since af9b3b44b:** `7a71394d4` (holder_snapshot_read.rs, POST /pulse/tokens).

---

## Not checked
- The flag values inside `trenchers-secrets` (envFrom). Reading them was refused. The deploy-level
  env is shown above, and the lane gauges confirm the effective modes.
