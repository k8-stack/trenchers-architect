# Review 4: everything merged since review 3 (task W1, N-18)

Branch `feat/hood-v3` at `dbec77a00d` (2026-11-28). Read only. No code was changed, nothing was compiled, no CI was run.

Scope: FIX13, FIX14, FIX15, FIX16, FIX17, Z01, Z01b, Z02b, Z03, Z04, Z05, Z06, Z07, Z08, Z10, Z12, FIX32, FIX33, PR 5211, the dev merge SYNC1 (PR 5212), FIX35, FIX36. Read from the merge commits (`git log --merges --first-parent`), code and SQL, not the PR texts. Line numbers are at `dbec77a00d`.

Measurements were made read-only on the testing ClickHouse (`ft-1`, `clickhouse-evm-0`, databases `robinhood` and `robinhood_raw`) on 2026-11-28 about 15:40 UTC, each query under 2 GB. Two calls were made to the public RPC. Nothing was written anywhere; no scratch database was created.

## Findings, ranked

### R4-1 (high): the live range in `robinhood_raw` cannot be rebuilt, because the folder list comes only from the Blob manifests

Where: `foldv3/backfill.rs:181-232` (`Blob::from_env` always fetches every `HOOD_ARCHIVES` manifest), `:568-590` (`range`, `check_range`: `until` may not pass the last manifest's end), `scripts/hood/_common.sh` `load_folders`, `scripts/hood/gapfill_prepare.sh:39-40`, `scripts/hood/backfill_finish.sh:21-22`, doc `08-parallel-backfill.md` section 5 ("the folder list still comes from the manifests").

FIX16 copies every live raw row into `robinhood_raw` so that "a rebuild with HOOD_RAW_SOURCE=clickhouse reads it" (doc 14). But FIX15 changed only where a folder's ROWS are read. The list of folders, and so the highest block a backfill may fold, still comes from the Blob manifests, and those end at block 123,143,118 (exclusive). No manifest names the live range, and decision D11 says no Blob export.

Measured: `robinhood_raw.blocks` holds 125,118,780 rows, blocks 0 to 125,118,779, no hole and no double (count = max + 1). So 1,975,662 blocks (123,143,118 on), 15.9 million transactions and 34.7 million logs are in the raw database and outside every manifest. The range grows by about 0.66 million blocks a day (measured from the block times).

Failure scenario: the rebuild planned after this wave.
1. `gapfill_prepare.sh` refuses: "the archive ends at 123143118, the checkpoint is 125...: download up to at least C + 1 first".
2. A plain `backfill_parallel.sh` can fold only up to 123,143,117. `ST_EVM_FOLD_UNTIL` above that is refused by `check_range`.
3. The live fold then has to fetch about 2 million blocks again from the RPC (17 to 21 blocks a second measured on the public RPC, so more than a day), and that refold triggers R4-2.

Proposed fix (small): with `HOOD_RAW_SOURCE=clickhouse`, extend the merged folder list past the last manifest from the raw database itself: one synthetic folder per 1,000,000 blocks from the last manifest end to `max(number) + 1` of `<HOOD_RAW_DB>.blocks`, after checking `count() = max - from + 1` for that range. Do it in one place for Rust (`merge_folders` caller) and one for the scripts (`load_folders`), so markers and tokens stay equal. Then `gapfill_prepare.sh` and `backfill_finish.sh` work unchanged (the hash of block C is in `robinhood_raw.blocks`: the views copy it). Add a unit test with a list that ends past the manifests.

### R4-2 (high): folding again a range that `robinhood_raw` already holds stores its raw rows twice, and the next rebuild then doubles its trades

Where: `migrations/clickhouse-robinhood/0012_raw_live_to_archive.sql:116-167` (the three views), `:95-102` (de-duplication window 10,000), `foldv3/backfill.rs:370-396` (`logs_sql`: two plain `LEFT JOIN`s, no one-row-per-key guard), `scripts/hood/backfill_state_inputs.sh` and `backfill_balances.sh` (same source, no guard).

The views copy every insert into `robinhood.blocks`, `raw_transactions`, `raw_logs`. The only protection against a second copy is the insert token, and a table remembers the last 10,000 tokens. Measured: the live fold has committed 98,906 windows since the hand-over, so the tokens of all but the newest 10,000 windows are gone.

Failure scenario: any path that makes the live fold write old blocks again.
1. `robinhood` is dropped and rebuilt up to the manifest end (see R4-1), or the checkpoint is set back by hand, or the hot raw tables are reloaded with `load_archive_folder.sh` (doc 14 section 3 warns about this one only).
2. Live folds 123,143,118 on again. The windows and tokens are the same as the first time, but `robinhood_raw` no longer remembers them. Every block, transaction and log of the range is stored a second time in `robinhood_raw`.
3. The next rebuild reads `robinhood_raw`. A doubled log is decoded twice (two `trades` rows with the same key, doubled candles, trader stats and state counts). A doubled transaction or block row doubles every log joined to it. `balances` is doubled the same way by `backfill_balances.sh`. Nothing refuses.

Only the reorganisation repair removes the archive copies before it folds again (`correct.rs:686-692`). Measured today: there is no double. Per 250,000 blocks from 123,000,000 to the head, `robinhood_raw.logs` and `.transactions` hold exactly the row counts of `robinhood.raw_logs` and `raw_transactions`, and one 500,000-block range has `count() = uniqExact(key)` in all four tables.

Proposed fix: (a) make the reader safe: `LIMIT 1 BY block_number, log_index` (logs), `LIMIT 1 BY block_number, transaction_index` (transactions), `LIMIT 1 BY number` (blocks) in the three subqueries of `logs_sql`, and the same in the two SQL scripts, as `export_folder.sh` and `raw_live_to_archive.sh` already do; (b) make the writer refuse: at boot, when the first window to fold is at or below `max(number)` of `<db>_raw.blocks`, bail with a message that says to delete that range from `<db>_raw` first (or do the delete, as the repair does). Add the duplicate check of `reconcile.sql` (`raw_contiguous`) to the rebuild run list.

### R4-3 (medium): backfill steps are keyed on the folder or window START only, so a folder whose end moved is skipped or dropped without a word

Where: `foldv3/backfill.rs:682` (`tokens`, `pools`, `token_events`: `<table>:<salt>:<folder start>`), `:772` (`quote_prices_1m`), `:857` and `:868` (`trades`, `ingest_log`: `<table>:<salt>:<window start>`), `scripts/hood/backfill_state_inputs.sh:50-51` (marker on the folder start, any end), `foldv3/buildstate.rs:1196-1213` (phase C lane `bf_state:<k>/<n>`).

This is review 1's F15 again, in the backfill. FIX4 put the window end into the live tokens; the backfill tokens still name the start only. Only `backfill_balances.sh` compares the stored end and refuses.

Failure scenario: the last folder (or the range end `HOOD_BF_UNTIL`) grows between two runs in the same database, for example after the fix of R4-1 gives the live range a folder whose end is "the newest block".
- A1, B1: the resume marker is below the new end, so the folder (A1) or the last window (B1) is read again with more blocks, and inserted under the SAME token. If that token is still among the last 10,000, ClickHouse drops the insert: the new blocks' tokens, pools, events and trades are lost while `ingest_log` and the lane say done.
- State inputs: "already built, skipping", so the new blocks' `Sync`, Flap progress, pool swaps and creator transfers never reach phase C.
- Phase C: a second run with the same shard count is skipped whole by its lane. This also means the Z03 cohorts cannot be added to the present database by running phase C again: the 16 lanes `bf_state:0/16` to `15/16` are there (measured, 256 ranges each).

Proposed fix: put the end into every backfill token (`<table>:<salt>:<start>-<end>`), store the end in the three markers and refuse a different one, as B2 does. For phase C add the decoder or detector version to the lane name.

### R4-4 (medium): the `bf_*` side tables keep no insert tokens, so a repeated folder is stored twice, and phase C then applies a liquidity change twice

Where: `scripts/hood/backfill_state_inputs.sh:59-80` (five `CREATE TABLE ... ENGINE = MergeTree` with no `SETTINGS`), `:67` to `:117` (five `insert_deduplication_token`), `foldv3/state.rs:510-554` (`apply_pool_liquidity`), `foldv3/buildstate.rs:596-613`.

A plain MergeTree honours an insert token only when `non_replicated_deduplication_window` is set. Measured on the server: the default is 0 (`system.merge_tree_settings`). The script's tokens therefore do nothing. Doc 13 section 5 lists them as the reason a repeat is a no-op.

Failure scenario: the multi-statement run of one folder fails after some inserts (a Blob timeout on the fourth of five), the marker is not written, the operator runs it again. `bf_flap_progress`, `bf_v2_sync` and `bf_creator_transfers` take the doubles without harm (the readers take the newest or the first). `bf_cl_last_swap` is a ReplacingMergeTree and is fine. `bf_cl_liquidity` is not: phase C applies every row after the last swap, and `apply_pool_liquidity` has no "already applied" check inside a build (`as_of_block` is 0 until `finish`). A doubled `Mint` adds the liquidity twice; a doubled `Burn` can take more than is tracked and reset the market to "not tracked". Z03 added this table.

Proposed fix: `SETTINGS non_replicated_deduplication_window = 10000` on the five tables, and `LIMIT 1 BY c.pool_id, c.kind, c.block_number, c.log_index` in `cl_change_sql`.

### R4-5 (medium): a replay window and a correction window carry no transaction `to`, so Z01 and Z01b give other answers there than live

Where: `foldv3/replay.rs:245-251` (reads `from_addr` only), `:283` (`txs: Vec::new()`), `foldv3/fold.rs:288-317` (`init_txs_of` takes `to` from `w.blocks[..].txs`), `:1658-1663` (the launch decoder's `tx_to`), `foldv3/launches.rs:75-81`.

Z01 gave the parallel backfill's registry pass the `to` of each transaction. The sequential replay (`replay.rs`) and the correction's `decode_window` were not changed. `raw_transactions.to_addr` is stored, it is just not read.

Effects in a replay: a v4 pool whose launcher is found only through `tx.to` is named by the hook rule (`unknown` or `uniswap`); a Doppler or Klik launch gets no creator (the `tx.from` rule needs `to`), so insiders are never judged for it. Replay writes `pools` and `tokens` through `commit_window` with the same `ver` as the live row, so on a database that live wrote, which of the two rows wins is not defined. The correction writes only trades, events, balances and state, so it is not affected today.

Proposed fix: read `to_addr` in the replay's transaction query and add the `to`-only rows exactly as `backfill::window_of(.., with_to = true)` does. One test: the fixture of `the_backfill_registry_pass_names_a_pool_like_live` through `replay::read_window`.

### R4-6 (medium, operations): the manifest sets the fold's node to the public RPC at 5 calls a second, and a value in the manifest beats the Secret

Where: `k8s/testing/evm/evm-lane.yaml:280-281` (`envFrom` the Secret), `:286` (`ST_EVM_FOLD_HTTP_URL` literal), `:301-302` (`ST_EVM_RPC_MAX_RPS=5`, batch 10).

The task brief says the lane is live on a paid RPC. The manifest in git says the public one, as an explicit `env` entry, and an explicit entry overrides the same key from `envFrom`. PR 5211 moved `ST_EVM_FOLD_LIVE` out of the manifest for exactly this reason. If the paid node was set on the cluster by hand, the next apply of this manifest silently puts the fold back on the public RPC at 5 calls a second (about 20 blocks a minute measured in RESULTS.md, the chain makes several a second). Not verified: this session may not read the Deployment. Measured instead: the fold is at the head now (checkpoint 125,121,019 at 15:41:48 UTC, head 125,121,022).

Proposed fix: take `ST_EVM_FOLD_HTTP_URL`, `ST_EVM_RPC_MAX_RPS` and `ST_EVM_FOLD_RPC_BATCH` from `evm-fold-secrets` the same way as the live switch, or make the manifest say what runs.

### R4-7 (low): a reorganisation inside the first short window after a hand-over repairs from the aligned window start, below the hand-over block

Where: `foldv3/correct.rs:499-516` (`window_start_of` falls back to the aligned start when `ingest_log` has no `blocks` row for the window), `:686-692` (FIX16: deletes `<db>_raw` from `w` on), `:564-596` (balance undo from `raw_logs`).

The first live window after a backfill starts at `C + 1`, not on a window boundary. If the fork is found while that window is still not logged, `w` is the aligned start, which lies in the backfilled range. The repair then deletes the backfill's trades and events from `w` on and, since FIX16, also the history rows of `robinhood_raw` from `w` on. The refold writes them back from the RPC, but the backfill's `balances` deltas of `w..C` are not undone (the undo reads `robinhood.raw_logs`, which has no history), so they end up counted twice. The window is 20 blocks, so the exposure is a few seconds after each hand-over. Proposed fix: in `window_start_of`, never answer a block at or below the `ingest` checkpoint's hand-over block: take `max(aligned, first live block)`, the first live block being `min(window_start)` of the `blocks` rows in `ingest_log`, or the checkpoint + 1 when there is none.

### R4-8 (low): Z07 turns two failures into a 200; a client that does not read the new fields shows a wrong thing

Where: `http_server.rs:1989-2010` (`FundingOut::from_trail`), `read_v3.rs:2750-2770` (`display_raw`, `unit = "raw"`), `:4236-4277`.

- `/terminal/{t}/candles` now answers bars in raw units (`unit: "raw"`, `unscaled_reason`) when a decimals value is missing, also for `unit=usd`. The price is off by `10^(quote decimals - token decimals)`. A client that ignores `unit` plots it as a price. Checked on the frontend branch `origin/hood-v3-fe` at `e18d22b99`: it does not know `raw` or `unscaled_reason`, but `pulse-candles.ts:693` and `:3650` reject an answer whose `unit` is not the one asked, so today the user still sees no chart, as with the old 503. The raw bars reach nobody until the frontend reads them.
- `/terminal/{t}/funding` answers 200 with `trail_known: false`. The frontend does not read `trail_known`; it reads `first_funder`, which is `null`, and shows unknown (`hood-terminal-adapter.ts:1052`). So unknown is not shown as "nobody". Any cache in front of the API now caches an unknown trail as a good answer; the old 502 was not cached.

Proposed fix: none in the API. Frontend: read `trail_known` and `unit = "raw"`; never label a raw axis.

### R4-9 (low): `/board` on the new schema is the pulse set in another order, not the most recently traded tokens

Where: `read_v3.rs:3551-3562` (`board`: B1 then `board_order`), `http_server.rs:804-830`.

The old `/board` was `ORDER BY last_block DESC LIMIT n` over all tokens. The new one reads B1 (the three pulse stages, at most `3 * BOARD_PER_STAGE` rows) and sorts those by last trade block. A token that traded a second ago and is in no stage's top list is missing. Documented in doc 10, so this is a product note, not a defect.

### R4-10 (low): phase C judges insiders from every transfer the creator ever sent; live only from the registering window on

Where: `foldv3/buildstate.rs:618-625` (`creator_transfers_sql`, no lower block bound), `foldv3/fold.rs:3232-3266` (`creator_transfers_of`: the window's logs only).

Live sees a creator's transfers from the first block of the window that registers the token. Phase C sees all of them, also those of blocks before the launch block. For a launch whose token moved in an earlier window than its registering event, phase C names insiders that live would not. The test `the_state_built_from_the_tables_equals_the_sequential_state` cannot see it (its transfers are in the launch window). Phase C's answer is the more complete one; say so in doc 08, or bound the read by `block_number >= launch_block - <window size>`.

### R4-11 (low): a token-list build now scans `raw_logs` three more times per 500 tokens

Where: `foldv3/buildstate.rs:638-687` (`cl_swaps_from_raw_logs`, `cl_changes_from_raw_logs`: filters on `topic0`, no block lower bound), `:596-613` (the join reads the swap scan twice).

A reorganisation repair rebuilds the state of every affected token whose old state row a merge already dropped. Each chunk of 500 tokens reads every v3 and v4 swap and every liquidity change of the hot tail (`raw_logs` holds 34.7 million rows after 3 days). Reorganisations are rare here; the cost is time, not correctness. A token whose last swap is older than the hot tail comes back "not tracked", never zero.

### R4-12 (low): Z06 details

Where: `foldv3/enrich.rs:1963-1985` (`ask_ahead`), `:1992-2032` (`read_ahead`).

- An inner call made by Multicall3 has the Multicall3 contract as `msg.sender`. A token whose view answers differently to a contract caller gives another answer than the single call. No such token is known; the decoders are the same.
- A batched read that fails is counted as an RPC failure (`note_failed`). A node that refuses large `eth_call`s makes the failure counters rise on every pass while the worker works normally one by one. No Z08 rule reads that counter today (the enrich rules are metrics absent, store errors and backlog), so nothing fires; keep it that way or count batched failures apart.
- The batch is read for every candidate before the loop, also for tokens the loop then defers. Cost only.

### R4-13 (low): Z02b leaves the graduation market of the second factory's tokens unknown, and widens every caller of `parse_pons_log`

Where: `venues/pons.rs:48-58`, `:234-243`.

Stated in `pons-factories.md`: the second factory's hook differs, so a graduated token of it has `graduated = 1` and no market. Correct as "unknown". Note that `parse_pons_log` is one function for the old lane, the live path and the fold, so all of them accept the second factory now. The old lane is retired on testing. The trading path on the new schema (not switched on) would see these tokens as `pons-v2` curve tokens; nobody has proven the Pons buy and sell route against a curve of the second factory.

## What the rebuild will change (measured on `robinhood` today, read-only)

| Change | Count today | After a rebuild with this code |
|---|---:|---|
| Tokens with a state row | 2,232,646 | same |
| Tokens whose sniper and bundler cohorts are judged (`sniper_known = 1`) | 9,637 (only tokens live registered) | every token that is not a tokenized stock (52 stocks), by Z03 |
| Tokens whose insiders are judged (`insider_known = 1`) | 1,922 | every token with a creator: the 740,887 Pons tokens, and the Doppler, Klik, Letscash, Long.xyz and Clanker tokens whose launch names one (Z01b) |
| Tokens with a creator among the five v4 launchpads (doppler 213,001, letscash 9,193, klik 7,251, long-xyz 252, clanker 156) | 0 | not measured: needs the launch logs counted per rule |
| Tokens with a v3 or v4 main market in the state | 16,547, of which 6,416 tracked (in-range liquidity above 0) | every first-pool v3 or v4 token and graduated Pons token with at least one swap after its market began (not counted) |
| Tokens with no market in the state | 1,452,208 | lower by the row above |
| Unplaced curve trades (Z02b, from `pons-factories.md`, not re-measured) | about 53,756 | about 51,768 (1,988 placed, 329 launches registered as curve launches) |
| `ingest_log` rows for `cohort_members` (Z05) | 0 (the running image is older) | one per live window |
| Blocks only in `robinhood_raw`, outside every manifest (R4-1) | 1,975,662 at 15:40 UTC | must be covered, or live refetches them |

## Verified correct

- FIX13, R3-1: `half_written_window` (`run.rs:541-554`) is called only by the live fold (`writes_raw = true`, `:1605`), reads `blocks` of the 100,000 blocks after the window start, and refuses when blocks are stored under another end. Replay passes `false` (`replay.rs:475`), which is right: replay reads `blocks`.
- FIX13, R3-2: the in-doubt balance token names the full window end (`correct.rs:211-213`, `:585`), the clip is for the read only.
- FIX14: `merge_folders` (`backfill.rs:64-123`) and `folder_list` (`_common.sh`) refuse a gap, an overlap, a folder outside its archive and folders that stop before the archive end. `windows_in` aligns inside an unaligned folder and covers each block once (tested).
- FIX15: `HOOD_RAW_DB` accepts letters, digits and underscore only, in Rust and in the scripts; the subquery bounds every read by the folder's block range.
- FIX16: the views map every column as doc 14 says; receipt fields are NULL when `receipt_known = 0` (unknown, not zero); `to` and the contract address are NULL for the zero address. The repair deletes the archive copies before the live raw tables (`correct.rs:686-695`), so a repair that stops is repeated. Measured: archive and live row counts are equal for the whole live range (see R4-2).
- FIX16 secrets: `raw_live_to_archive.sh` and `chq` send SQL on stdin, `log_queries = 0`, output through `redact`.
- Z01: the registry filter takes the launcher list from `V4_LAUNCHERS`, the two Pools contracts and `SHARED_HOOK_FRONTENDS` (`backfill.rs:276-292`), all in `ARCHIVE_V1_EMITTERS`; the window carries one `to` per transaction and nothing else of it; the window is a replay window, so these rows are never written. The live rule and the backfill rule see the same emitters for every address `classify_v4_launch` tests.
- Z01b: the five launch emitters are in the live selection and in the archive selection (`launchpads.rs:900-936`) and in the registry filter, so live and backfill decode the same logs. A launch before its pool waits in `pending_launches` and is applied only by a pool of the same transaction; a launch after its pool applies at once; both only when the pool event is the token's registering event. The creator is taken from `tx.from` only when `tx.to` is the launchpad contract; otherwise zero, and insiders are then not judged. A window folded again writes the same `tokens` and `pools` rows.
- Z02b: launch and graduation topics are selected from any address in live and in the registry filter, so the allow-list is a decode rule and applies the same in live, backfill and replay. Other emitters are still refused (tested with two real refused factories).
- Z03 cohorts: phase C calls the live functions (`judged_at_registration`, `detect`, `mark_judged`, `write_figures`) with the live exclusions (`excluded_addrs` plus the routers); a member row has the same key and `ver` as the live row. A tokenized stock gets no flags. A token-list build (repair, correction) carries the stored flags and members and writes no member rows.
- Z03 liquidity: the SQL decoders match the live byte offsets for v3 `Swap`, `Mint`, `Burn` and v4 `Swap`, `ModifyLiquidity` (checked word by word against `fold.rs:2776-2823`, `:3049-3089`); the main market is picked as live picks it (graduation pool for a Pons token, first pool for a pool-only token or a stock, none for a Flap token before graduation); a market with no swap after it began stays "not tracked"; `liquidity_known` follows `CL_LIQUIDITY_CLAIMED` (0), so nothing unknown is shown as a number.
- Z05 and FIX33: `ingest_log` has one `cohort_members` row per window; a retried window reads only members of blocks below its start (`fold.rs:1142-1148`), so it emits the same rows as a clean write. No reader of `ingest_log` counts rows per window (`run.rs:579`, `correct.rs:503`, `:567` filter by table name).
- Z06: `encode_aggregate3` and `decode_aggregate3` follow the ABI (offsets relative to the array body, five words per call, exact result count or nothing). Only answers with bytes are used; a revert, an empty answer, a failed batch and a short answer all fall back to the single call with its proof rule, so "no code yet" is never stored as "no value". Multicall3 has code at `0xcA11...CA11` on chain 4663 (`eth_getCode`, public RPC, 2026-11-28).
- Z07: `/board` has its own switch and its own coalescer; a failed read is a 502, never an empty board. Raw bars carry `null` volumes (unknown, not zero) and keep the dollar volume. `funding` keeps 404 for an unknown deployer.
- FIX32: `board_order` is a stable descending sort.
- Z04: `reconcile.sh` runs every query with `--readonly=1` and a memory cap; the CronJob is `suspend: true`, its Role allows `get` and `exec` on the one pod `clickhouse-evm-0` only.
- Z08: the rule file is under `k8s/testing/evm/`, nothing applies it, no rule has a `pager` label. The one file under `k8s/frankfurt/` is a promtool unit test (`monitoring/tests/`), which the drift check excludes from apply and the alert gate refuses if its alert names are defined nowhere.
- Z12 and PR 5211: `evm-indexer` is not in the testing manifest; `migrate.sh` applies the `pulse_evm` files only with `EVM_LEGACY_LANE=1`; `pulse_evm` is not dropped. `ST_EVM_FOLD_LIVE` is not in the manifest and comes from the Secret; FIX36 pins that in a test.
- SYNC1: in the EVM lane the dev merge changed only the numbers of four old-lane `pulse_evm` migrations (0193, 0194, 0196, 0197 to 0200 to 0203) in comments, tests and the legacy block of `migrate.sh`; the four files exist under the new names and no old name is left in code. Nothing under `foldv3/`, `migrations/clickhouse-robinhood/` or `scripts/hood/` was touched by the merge. `st-ws-server` still relays `robinhood:pulse:events` (`redis_bridge.rs:694`, default `WS_CHAINS=robinhood`).
- Secrets: no token, key, SAS or RPC URL with a key in the reviewed diff (searched for `sig=`, key patterns, provider URL paths). Credentials are read through `secretKeyRef` or `envFrom`.
- Production: the hood tasks changed no production manifest, secret or deploy workflow. Between review 3 and the dev merge the only files outside the lane are `.github/workflows/ci.yml` (6 lines), `hood-fold-clickhouse.yml` (4 lines) and the promtool test above. Every other change under `k8s/frankfurt`, `k8s/staging` and `.github` in the range came in with the dev merge.
- Data today: `robinhood.blocks` 123,143,118 to head with no hole and no double; live `trades` 2,195,934 rows, all keys unique; the fold is 3 blocks behind the head.

## Not reviewed

`tools/hood-archive/hood_archive.py` and its test; `export_folder.sh`, `export_daily.sh`, `load_archive_folder.sh`, `compare_backfill.*`; `foldv3/metrics.rs`, the dashboard JSON and the alert expressions one by one; `tests/fold_clickhouse.rs` (Z10 and the rest) line by line; `foldv3/live.rs`, `publish.rs`, `ws.rs` (not in the list of this review); the frontend beyond three greps; the deployed environment of the three pods (R4-6). FIX7, FIX8, FIX9, FIX10 and FIX12 merged after review 3 and are not in this task's list; of them only the FIX9 statements in `fold.rs`, `enrich.rs` and `read_v3.rs` were read, and nothing wrong was seen. No finding was reproduced by running code: R4-1 to R4-5 are from reading, with the stated measurements.

## Found outside the scope

- `backfill_balances.sh` publishes a folder with one `INSERT ... SELECT` of many blocks under one token. If it dies in the middle and is run again, the stage table is rebuilt and may cut its blocks differently; blocks are then dropped by number, not by content. Older than this review's range.
- The `robinhood` database was built by an image older than Z01b, Z02b, Z03 and Z05 (no `cohort_members` rows in `ingest_log`, no creators on the five v4 launchpads). The rebuild is what brings these in; nothing in the present data shows them.

Fixes tracker: this review changed no code, so nothing was logged.

## Appendix: what task W8 did with R4-7 to R4-13 (2026-11-28)

Code and docs are on branch `hood/W8` (pull request into `feat/hood-v3`). Nothing was compiled or run on the build machine; the unit tests and the harness test run in the integration build. The testing cluster was not read in W8 (the session had no cluster access), so W8 measured no count.

| Finding | Decision | What was done, or why nothing |
|---|---|---|
| R4-7 | fixed | `correct::window_start_of` never answers a block below the first live block. Order: the newest logged window in `[aligned, fork block]`; else the start a repair of this epoch already wrote to `correction_log`; else `max(aligned, first live block)`, the first live block being the lowest `blocks` row of `ingest_log`, or the checkpoint + 1 when there is none. A fork below the first live block is now refused with an error (before: repaired from inside the backfilled range). The second rule is an addition to the proposed fix: a repair that stopped after it deleted `ingest_log` would otherwise read "checkpoint + 1", which is then the newest block, not the hand-over. Tests: `a_repair_never_starts_below_the_first_live_block`, `an_aggregate_over_no_row_is_none_not_zero`. Doc 11 section 3. No harness test of a fork right after a hand-over (follow-up). |
| R4-8 | not changed in the API, tests added | The 200 answers stay. Checked on `hood-v3-fe` at `e18d22b99`: the chart client refuses a `unit` it did not ask for, the funding client reads `first_funded_ms` and `first_funder` (null on an unknown trail). Neither shows a wrong thing today. Tests pin the API side: `should_name_raw_bars_with_a_unit_no_client_asks_for`, `should_keep_every_funding_key_with_null_firsts_on_an_unknown_trail`. Frontend follow-up (not done here): read `unit = "raw"` and `unscaled_reason` (draw the shape, no currency on the axis) and `trail_known` (say "unknown, try again" apart from "nobody"). The API sends no `Cache-Control` on any route; a `no-store` on the two degraded answers was left out as hardening the goal does not need. Doc 10. |
| R4-9 | fixed | `/board` reads B1r (`read_v3::recent_board_sql`): `token_board FINAL WHERE last_trade_block > 0 ORDER BY last_trade_block DESC, token LIMIT 500`, the launchpad filter in SQL before the cap. It is no longer the pulse set. Tests: `should_read_the_board_as_the_most_recently_traded_tokens_of_every_stage` and a block in the harness test `the_read_api_serves_the_tape_the_chart_the_marks_and_the_status`. Doc 10. The read time on the testing database is not measured. |
| R4-10 | not changed, documented | Phase C reads every transfer the creator ever sent, live only from the registering window on. Phase C's answer is the complete one, and live cannot be given the earlier logs without a new read on the live path. Cutting phase C down to live's view would store a less true answer in history so that two wrong-by-the-same-amount answers agree. Doc 08 now states the difference and that a token registered live and later rebuilt can gain insiders. How many tokens differ is not measured. |
| R4-11 | not changed | Cost only, on a path that runs only in a reorganisation repair, and only for tokens whose earlier state row a merge already dropped. A wrong value is not possible (an older last swap reads "not tracked", never zero). A block lower bound would have to be the block of each pool's last swap, which is what the scan is looking for. If repairs turn out slow on the live database, the cheap change is to push the scope's pool list into the two `raw_logs` subqueries (an `address IN` for v3, `topic1 IN` for v4); measure first. |
| R4-12 | not changed | Three notes, no defect. (1) The Multicall3 caller: no token is known whose views answer a contract caller differently, and an empty or reverted batched answer already goes to the single call. (2) A failed batched read counts as an RPC failure: no alert rule reads that counter. Whoever adds a rule on enrich RPC failures must first count batched failures apart, or a node that refuses large `eth_call`s will fire it while the worker works one by one. (3) The batch is read for candidates the loop then defers: cost only. |
| R4-13 | not changed | The second Pons factory's graduated tokens keep `graduated = 1` and no market, which is "unknown", as `pons-factories.md` says. `parse_pons_log` accepting the second factory in the old lane is harmless: the old lane is retired on testing. The open point is the trading path: nobody has proven the Pons buy and sell route against a curve of the second factory. That path is not switched on; it must be proven before it is (follow-up, not in this goal). |
