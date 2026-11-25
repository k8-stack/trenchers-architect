# Independent review of the merged Robinhood work on `feat/hood-v3`

Date: 2026-11-24. Reviewed commit: `ba3a4ce14db4f90f6b1fdcc395d408da57d0e295` (detached checkout, read only).
Base: `86252d654c` (`origin/feat/hood-fold`). Nothing was compiled, run, edited, committed or deployed by this review.
All paths are relative to the repository root at the pinned commit unless they start with `/`.
"VERIFIED" means the lines were read and the path traced. "SUSPECTED" means the code path was read but the trigger was not confirmed; the row says what would confirm it.

## 1. The answer in short

**Not ready for real ClickHouse integration testing as it stands.** It is close. The harness exists and is real, the migrations apply twice on ClickHouse 25.3, and the kill, hand-over and halt tests pass on a real server. But the one workflow that runs against ClickHouse is red on the reviewed commit, it was never gating a merge, and the test it fails on exposes a real defect that writes wrong registry rows for every recorded Flap launch.

Must fix before integration testing on a database whose contents will be kept:

| # | Finding | Why it blocks |
|---|---|---|
| 1 | F01: a Flap token is registered as a `uniswap-v2` pool token, and its launch is dropped | Wrong `tokens` row for a whole launchpad. The row is permanent. Proven by CI on the reviewed commit |
| 2 | F02: the ClickHouse workflow is red on all 4 runs and gates nothing | "Green" today means "Task CI green", and Task CI skips the ClickHouse tests |
| 3 | F03: a pool folded from the archive (replay or backfill) is named by the hook only | Every historic Pools Instant pool becomes `uniswap`, every Long.xyz pool `doppler`, for good. The trading path (T10) then refuses or misnames them |
| 4 | F04, F05: the enrichment worker writes a permanent "unknown" row after transient node failures or an empty answer from a lagging node | Permanent loss of decimals, name and symbol for tokens. Must be fixed before the worker is scaled above 0 |

Should fix before the results of an integration run are trusted: F06 (retry is not row-identical for dollar rates), F07 (the kill test cannot see physical duplicates), F08 (most of the rows test has never passed), F10 and F11 (no trading-path statement and no enrichment statement has ever run on a server).

A limited run on a throwaway database is reasonable once items 1 and 2 are done. A history load that is meant to be kept needs item 3 decided first.

## 2. Branch and build state

| Fact | Value | How checked |
|---|---|---|
| `feat/hood-v3` tip on GitHub | `ba3a4ce14d`, equal to the reviewed commit | `git ls-remote origin feat/hood-v3` |
| Last green Task CI | Run 45452473579 on `ci/hood-integ` commit `23c7f9dd` | `gh run list`, `gh run view` |
| What that commit is | A throwaway merge. First parent `ba3a4ce14d` (the reviewed commit), second parent `dad488f6` (CI-only) | `gh api .../commits/23c7f9dd` |
| What Task CI ran | `fmt + clippy` job and `tests` job, both green. Default workspace tests (the log counts 26,521), the registered ignored tests, doctests. It includes `st-indexerd-evm` (with `read_v3`) and `st-api` | run log |
| What Task CI did NOT run | The five ClickHouse tests of `crates/st-indexerd-evm/tests/fold_clickhouse.rs`. They show as `SKIP` in the log | run log lines for `st-indexerd-evm::fold_clickhouse` |
| `hood-fold-clickhouse` workflow (ClickHouse 25.3 service) | 4 completed runs, all failed: 45444926209, 45445070629, 45452214613, 45452449058. The last one is the push of the reviewed commit | `gh run list --workflow hood-fold-clickhouse.yml` |
| Result of that run on the reviewed commit | 8 tests ran, 7 passed, 1 failed. Passed: the kill test, the hand-over test, the halt test, migrations apply twice, three plain tests. Failed: `the_recorded_windows_fold_into_every_kind_of_row` at `fold_clickhouse.rs:758` (`tokens ... launchpad = 'flap' >= 2`) | `gh run view 45452449058 --log` |
| Pull request checks | #4929 to #4939 had no code check at all (only CodeRabbit and Proof). #4940 and #4941 show `fold against clickhouse 25.3` as failed. Every pull request was merged without a green code check of its own | `gh pr checks` (read by the T02 slice of this review) |
| Master script state | `integ.json` records `green_sha` from Task CI only | `orchestration/integ.json` |

A green Task CI proves that the branch compiles, passes clippy and passes its unit tests. It does not prove any behaviour against ClickHouse. The only run that does is red.

Not covered by any green run: the rows test body after line 758, every SQL statement of the trading path (T10), every SQL statement of the enrichment worker (T05b), every statement of the read API (T09a), receipts-on fetching, the on-chain rate path against ClickHouse (the mock node reverts every `eth_call`).

## 3. Findings

Counts: 1 critical, 4 high, 12 medium, 20 low.

| Id | Sev | Task | File:line | What is wrong | Failure scenario | Required fix | Status |
|---|---|---|---|---|---|---|---|
| F01 | critical | fold (present at base, exposed by T02; hits T06a, T06b, T10) | `crates/st-indexerd-evm/src/foldv3/fold.rs:2407-2437`, `:2220-2259`, `:1903-1904`; `crates/st-indexerd-evm/tests/fixtures/flap_tax.json` logs `0xe`, `0xf`, `0x13`; `crates/st-indexerd-evm/tests/fold_clickhouse.rs:758` | A Flap creation transaction emits the v2 factory's `PairCreated` (log `0xe`) before the Portal's `TokenCreated` (`0xf`) and `TokenQuoteSet` (`0x13`). `on_v2_pair_created` calls `add_pool`, which registers the unknown token as a first-pool token: `launchpad = 'uniswap-v2'`, `asset_kind = pool token`, `launch_kind = first pool`, no creator, main market = the unfunded pair. The Flap launch then meets `known_token == Some(false)` and returns. No `launch` event is written. | Every Flap token whose creation pre-creates its pair gets a wrong `tokens` row. Both recorded Flap creations do. The row is never corrected: a known token is skipped for ever. `tokens.launchpad` is what T10 routes on and what the board filters on. CI on the reviewed commit shows fewer than 2 `flap` tokens after folding the fixtures. | Let a launchpad launch in the same transaction replace a first-pool registration, or defer first-pool registration to the end of the transaction. Add a unit test from `flap_tax.json`. Check Pons and other launchpads for the same order. | VERIFIED (code, fixture order, CI assertion). That nothing else also contributes to the failed assertion was not executed. |
| F02 | high | T02 / process | `.github/workflows/hood-fold-clickhouse.yml:122-135`; `orchestration/integ.json` | The only workflow that runs the ClickHouse tests is red on every run, including the reviewed commit. #4940 was merged before its own first run finished. The master script tracks Task CI only. | The integration branch is reported green while the real-ClickHouse job is red. Later tasks build on it. | Make this workflow a merge condition and part of `green_sha`. Fix F01, then read the whole run green. | VERIFIED |
| F03 | high | T06a (hits T10) | `crates/st-indexerd-evm/src/foldv3/fold.rs:270-298`, `:2107-2125`, `:2240`; test `:5085-5108`; `crates/st-api/src/hood/route.rs:145-148,168` | A replay or backfill window holds only selected logs and no transaction `to`, so `classify_v4_launch` gets no launcher evidence. The fold's own test pins the result: Pools Instant becomes `uniswap`, Long.xyz becomes `doppler`. `tokens.launchpad` copies the pool's slug. | All history comes in through replay or backfill. After the load every historic Pools Instant token is refused by the trading path on the new schema, and every historic Long.xyz token is recorded and routed as `doppler`. A pool already in the registry is never renamed. Live and replay give different rows for the same block, which breaks the "replay is the same code as live" rule. | Decide before any kept history load: archive all logs and `to` (T03) and name from them, or run a naming pass after the load. Add a data comparison of `launchpad` and `venue` between the old and new schema. | VERIFIED (code and test). The old lane's values for the same pools were not compared on data. |
| F04 | high | T05b | `crates/st-indexerd-evm/src/foldv3/enrich.rs:305-316`, `:1326-1348`, `:775-803` | On the last try any failed request other than a 429 is stored as unknown and the row is written `decimals_known = 0, complete = 1`. The only guard is that `eth_blockNumber` answers. That row is identical to "the contract has no decimals", and no query selects it again. | The node fails `eth_call` (5xx, timeout, internal error) for a few minutes while `eth_blockNumber` works. Every token tried in that span loses decimals, name and symbol for good. | Never write a terminal row on a transport or node error. Or store a distinct "gave up" marker and select those rows again later. | VERIFIED (code path) |
| F05 | high | T05b | `crates/st-indexerd-evm/src/http_rpc.rs:796-804`; `crates/st-indexerd-evm/src/foldv3/enrich.rs:288`, `:1115-1134` | An empty `0x` answer is "absent", which is terminal. Calls go to `latest`, not to a block at or after the launch. | The worker takes the newest tokens first. A node behind the fold (load-balanced, or a separate `ST_EVM_ENRICH_HTTP_URL`) has no code at the address yet and answers `0x`. The new launch is stored unknown and complete for ever. | Before trusting an empty answer, require the node head to be at or past the launch block, or a non-empty `eth_getCode`. Otherwise defer. | VERIFIED (code path). SUSPECTED (occurrence: needs a lagging node). |
| F06 | medium | fold (T01 retry design, FIX1 area) | `crates/st-indexerd-evm/src/foldv3/fold.rs:911-926`, `:1383-1394`; `crates/st-indexerd-evm/src/foldv3/quotes.rs:174-181`, `:266-318` | A rebooted fold seeds each rate series from the newest `onchain` row in `quote_prices_1m`, with no bound to "before the window being retried". The open minute of the rate book lives only in memory. | A window fails after `quote_prices_1m` was stored and before `trades`. The retry seeds `last_closed` with a minute closed inside that same window, so an early trade of the window is stamped with a later minute's rate. Its `usd_per_quote_raw`, and the state's `volume_usd` and `ath_price_usd_raw`, differ from a clean write. Any reboot also loses the swaps of the open minute, so that minute's row has another median or is missing. The claim "a retry produces exactly the same rows" does not hold for dollar fields. | Seed from rows strictly before the first block of the window to fold, and rebuild the open minute from stored swaps, or persist it. Add a kill-test fixture with a real WETH/USDG pool. | VERIFIED (by reading). Not executed: the harness mock makes every `eth_call` revert, so this path never runs against ClickHouse. |
| F07 | medium | T02 | `crates/st-indexerd-evm/tests/fold_clickhouse.rs:355-414`, `:449-460` | Replacing, Aggregating and Summing tables are fingerprinted with `FINAL`. Peg rows are left out and compared only as a subset. `ingest_log.rows` for `quote_prices_1m` is zeroed. | A physically duplicated row in `tokens`, `pools`, `token_state`, `quote_prices_1m`, `cohort_members` or a view target is invisible. So the kill test does not prove that the de-duplication window of migration 0002 works on those tables. A retried window that loses peg rows passes. | Add a raw `count()` comparison without `FINAL` for the six tables of defect D1. Fix the peg restart behaviour, then compare exactly. | VERIFIED |
| F08 | medium | T02 | `crates/st-indexerd-evm/tests/fold_clickhouse.rs:758-826` | The rows test stops at line 758. Every assertion after it has never passed in CI: pool kinds, event kinds, one trade per market kind, Pons buy and sell, Flap tax, `ingest_log` count and versions, final checkpoint. | A defect in any of those is hidden behind the first failure. | Fix F01 and read the whole test green before relying on it. | VERIFIED |
| F09 | medium | T02, T01 | `migrations/clickhouse-robinhood/0001_init.sql:511`; `migrations/clickhouse-robinhood/0003_versions.sql:20-23`; `crates/st-indexerd-evm/src/foldv3/run.rs:307-312` | `ingest_log` keeps its 14-day TTL. Migration 0003 says a correction run reads the version columns to find the windows to write again. | After 14 days the stamps are gone and old windows cannot be told apart by decoder version. | Remove or lengthen the TTL, or keep the versions somewhere durable. | VERIFIED (no migration changes that TTL) |
| F10 | medium | T10 | `crates/st-api/src/hood/robinhood_directory.rs:44-73`, `:313-334` | None of the five new statements has ever run on a ClickHouse server. Tests parse hand-written JSON. There is no test of `RobinhoodTokenDirectory` itself (the joined reads, a missing state row, a failed head read, no checkpoint). | A type, alias or wiring problem shows up only when the switch is turned on, on the live trading path. It fails closed (trading refused). | Run T1, P3, K1, P2 and P1 exactly as written in the T02 harness, on rows the fold wrote. Add a mock-HTTP test of the four trait methods. | VERIFIED untested. Statement correctness on a server SUSPECTED fine: names and types match migrations 0001 to 0008 by reading. |
| F11 | medium | T05b | `crates/st-indexerd-evm/src/foldv3/enrich.rs:746-752`, `:779-803`, `:827-834`, `:897-907` | No `ChStore` statement has run against ClickHouse. Each pass uses `NOT IN (SELECT token FROM token_meta)` and two `token_meta FINAL` reads of every column, and a `GROUP BY token` over `tokens` when the board is drained. An idle pass runs every 15 s. | At 2.2 million tokens these are repeated full scans on the server the fold writes to. | Add an integration test in the harness and measure. Select keys first, then rows by key. | VERIFIED (SQL). SUSPECTED (cost). |
| F12 | medium | T05b | `crates/st-indexerd-evm/src/foldv3/enrich.rs:1184`, `:1203-1217`, `:1260-1270`; `crates/st-indexerd-evm/src/foldv3/commit.rs:113-121` | The curve step checks only the checkpoint's age. A replay writes the same `ingest` lane with a fresh time, so the reserve call is made at a historic block. | The worker runs during a replay against a node without archive state. The node answers a state error; after the tries run out the row is `complete = 1` with reserves unknown, for every Pons token touched. | Also require the checkpoint block to be near the node head. Never make a node-state error terminal. | VERIFIED (code path). SUSPECTED (the node is not an archive node). |
| F13 | medium | T10 | `crates/st-api/src/hood/robinhood_directory.rs:278-293`, `:313-334` | The brief's staleness rule was replaced by "valid to the later of the row's block and the fold checkpoint". The reason is sound (a quiet token keeps an old `as_of_block`). But the checkpoint proves where the fold is, not that the token's state row is complete. | Live starts before the state build of a backfill covers a token. The checkpoint is at the head, the check passes, and `graduated` reads 0 for a token that graduated in history. It is then routed to its dead curve. | Write down the ordering rule (state build complete before the switch is on). Add an operator check that every `tokens` row has a state row and that `graduated` agrees with `token_events` on a sample. | SUSPECTED. Needs the real backfill-then-live order confirmed. |
| F14 | medium | T06b (and T08 holders) | `crates/st-indexerd-evm/src/foldv3/fold.rs:759-770`, `:3055-3066`; `crates/st-indexerd-evm/src/foldv3/cohorts.rs:91-93` | The "never a holder, never an insider" list holds the zero address, the curve, the Flap Portal, the PoolManager and hooks. It does not hold the token's v2 pair or v3 pool contracts. | A creator who adds liquidity to a v2 pair or v3 pool sends tokens to the pool contract. The pool becomes an "insider", and `insider_raw` then carries the pool's whole balance. `holders` and `top10_raw` also count pool contracts, while holders statement HO1 leaves them out, so the two disagree. | Add the token's registered v2 pair and v3 pool addresses to the excluded list. Raise the detector version. | VERIFIED (by reading). No test covers it. |
| F15 | medium | T01 | `crates/st-indexerd-evm/src/foldv3/window.rs:27-29`; `crates/st-indexerd-evm/src/foldv3/run.rs:271-285` | The insert token names the window start only. The guard against a changed window size reads `ingest_log`, which is written after all ten tables. | A window is written in part (say `tokens` to `trades`), the process stops, and it restarts with another `ST_EVM_FOLD_WINDOW`, replay window or replay `until`. No `ingest_log` row exists, the guard passes, and the server silently drops the inserts of the larger window for the tables already written. The checkpoint still advances. Rows of the extra blocks are lost. | Put the window end in the insert token, or record the planned window before the first insert. | VERIFIED (logic). Needs a config change that coincides with a partial write. |
| F16 | medium | T06a | `crates/st-indexerd-evm/src/foldv3/fold.rs:104-111`, `:1805`; `crates/st-evm-core/tests/fixtures/manifest.json:292-303,429` | The trader rule is only as good as the three-entry router list. A recorded Pons buy has payer and recipient `0x387a453d…8755`, which is the transaction's `to`, while the sender is another address. That contract is not on the list. | The contract is recorded as the trader of every buy it relays. It can then be named a sniper or bundler, and real buyers are not attributed. | Classify that address and add it if it is a router. Add a counter for "recipient is the transaction `to` and not the sender" so unknown routers are seen. | VERIFIED in the fixture manifest. Whether it is a router on chain is SUSPECTED (the agent reported it too). |
| F17 | medium | T06a / T01 | `crates/st-indexerd-evm/src/foldv3/fold.rs:320-323` against `:2260-2265` and `:2055` | At boot a Flap token gets its first pool as main market. In a running fold a Flap token gets a main market only at graduation. | The same token has a different main market before and after a restart, so a `Sync` of its pair before graduation updates its liquidity only in a fold that was restarted. State then depends on restarts, not only on the chain. Today F01 hides this; fixing F01 makes it reachable. | Make the boot rule equal the running rule: main market from the state's graduation market only. | VERIFIED (code asymmetry). Effect on stored rows SUSPECTED. |
| F18 | low | T02 | `crates/st-indexerd-evm/src/foldv3/fold.rs:94` | `DECODER_VERSION` is 1 after the decoder changes of T06a, T06b and T06d. No test ties it to behaviour. | A decoder change ships under the same number; windows cannot be told apart. | Raise it before the first real write. Add a guard test. | VERIFIED |
| F19 | low | T06b | `crates/st-indexerd-evm/src/foldv3/commit.rs:103`; `migrations/clickhouse-robinhood/0001_init.sql:548-561` | `cohort_members` is inserted with a token but has no de-duplication window in any migration. `build_schema.py` still says "no writer exists yet; the task that adds the writer adds the setting". | None for correctness: the engine is replacing and the rows are idempotent. The stated obligation was not met and the generator text is stale. | Add the setting in a new migration and update the generator. | VERIFIED |
| F20 | low | T01 | `crates/st-indexerd-evm/src/foldv3/rows.rs:833-842`, `:886-893` | The column-list test names five migration files by hand. | A new migration that adds a column (0004, 0006, 0009) is not read by the test unless someone edits it. The test also checks names and order only, not types. | Read every file of the directory. | VERIFIED |
| F21 | low | T08 | `migrations/clickhouse-robinhood/0007_launch_time.sql:86-125` | `migrate.sh` applies every file on every run. The back-fill scans `token_state FINAL` and `tokens FINAL` each time. Its column list stops before the columns of 0008, and a re-inserted row has the same version as the row it copies. | Cost on every deploy at full size. A row that qualifies is rewritten with the 0008 columns at their defaults. Only rows written by a binary older than T08 qualify, so no current data is lost. | Guard the back-fill so it runs once, or move it out of the migration file. | VERIFIED |
| F22 | low | T01 | `crates/st-indexerd-evm/src/foldv3/run.rs:343-347`, `:495-511` | After 10 failures of one window (about 5 minutes of back-off) the fold stops writing until a person restarts the pod. Liveness stays 200 on purpose. This is what the brief asked for. | A ClickHouse outage longer than about 5 minutes stops indexing for good, silently unless an alert on `/readyz` or `evm_fold_stalled` exists. No alert rule is in the repo. | Add the alert before any long run. Consider a slow retry instead of a full stop for connection errors. | VERIFIED |
| F23 | low | T01 | `crates/st-indexerd-evm/src/foldv3/fold.rs:913-918` | The boot read of the newest rate has no time bound: it groups the whole `quote_prices_1m` table at every boot and every reboot after a failed window. | Boot time grows with the table. | Bound it by minute. | VERIFIED |
| F24 | low | T02 | `crates/st-indexerd-evm/src/foldv3/fold.rs:1383-1394` | A newly booted fold writes only the newest closed peg minute. | After a pause that ends in a restart, the minutes of the pause get no peg row. No trade is priced differently (the peg is a constant). `ingest_log.rows` for that table differs on a retry. | Start from the newest stored peg minute. | VERIFIED |
| F25 | low | FIX1 area | `crates/st-indexerd-evm/src/foldv3/quotes.rs:174-181`, `:258-263` | A seed sets `last_closed` only, not `swap_closed`. | After a restart `eth_usd()` is empty until a swap closes a minute, so WETH-quoted quote assets are unpriced for that span although the trade rate exists. | Seed both. | VERIFIED |
| F26 | low | T02 | `crates/st-indexerd-evm/src/foldv3/ch.rs:85-106`, `:234` | The fault hook is compiled into the production binary. It is not reachable by environment or HTTP. It refuses before sending. | No production risk found. But "the server stored it and the client saw an error", and a second failure during the retry, are not tested. | Add an after-send mode and a double-kill case. | VERIFIED |
| F27 | low | T02 | `crates/st-indexerd-evm/src/foldv3/metrics.rs:227-239`; `crates/st-indexerd-evm/src/foldv3/run.rs:871` | `evm_fold_rows_total` counts rows sent, retries included, and has no `cohort_members`. Fetch errors other than 429 have no series. Replay, backfill and enrich serve no fold metrics. | Dashboards over-count after retries. A replay is blind. | Document or extend. | VERIFIED |
| F28 | low | T05b | `k8s/testing/evm/evm-lane.yaml:487-488` | The enrich pod has no `prometheus.io/*` annotations; the fold pod has them. | `/metrics` on 8793 is served but not scraped. | Add the annotations. | VERIFIED |
| F29 | low | T05b | `crates/st-indexerd-evm/src/http_rpc.rs:803`, `:763-766` | Decimals is the low byte of the answer; reserves are the low 16 bytes of each word. The upper bytes are not checked. | A garbage `decimals()` above 255, or a reserve above `u128`, is stored as known with a truncated value. This is the old code's behaviour, kept as the brief asked. | Refuse a word with non-zero upper bytes. | VERIFIED |
| F30 | low | T05b | `crates/st-indexerd-evm/src/foldv3/enrich.rs:865-882`, `:1160-1167`, `:1197-1199`, `:1099-1106`, `:888-894` | Five small points. Launch reserves use fold totals without checking `fee_known_trades = trades`. An undecodable socials answer becomes an empty list for good. A Pons token with no state row is deferred every 60 s for ever. Rewrites are whole rows from a read snapshot with a wall-clock version, so two worker processes can drop each other's field. The insert token on `token_meta` does nothing (no window). | Wrong virtual reserve stored as known (needs a trade with unknown fee). Lost links. A backlog that never drains. A re-upload of an image. | Require complete fees. Add a deferral limit. State "one replica" as an invariant. | VERIFIED (code). First point SUSPECTED. |
| F31 | low | T05a | `crates/st-indexerd-evm/src/foldv3/fold.rs:2563-2592`; `crates/st-indexerd-evm/src/foldv3/quotes.rs:266-318` | `usd_method` of the verified list is never read. Pricing depends on class and on whether a pool exists. | An asset seeded `usd_method = 'none'` that gets a pool is priced `onchain`; the table and the trades disagree. | Honour `usd_method`, or drop the column. | VERIFIED (code). SUSPECTED (needs such a pool). |
| F32 | low | T05a | `migrations/clickhouse-robinhood/0005_quote_assets_seed.sql:73`; `crates/st-indexerd-evm/src/foldv3/quotes.rs:33-35`, `:78-85` | The seed guard is all or nothing per list version, so a later list cannot remove an asset. An address that fails to parse is dropped silently, and WETH and USDG come from a second set of constants. | A removed asset stays visible. A typo makes an asset silently unverified. | A delete step in the next seed. A test that all rows parse and that the two constants are in the list. | VERIFIED |
| F33 | low | T10 | `crates/st-api/src/hood/robinhood_directory.rs:57-64`, `:313-334`; `crates/st-api/src/hood/trade.rs:395-411`; `crates/st-api/src/hood/adapters.rs:344` | Four small points. P2 reads `pools_by_token` while the registered-pool check reads `pools`. Each listing costs three ClickHouse reads and one `eth_blockNumber`, twice for a Flap swap, with no cache. Stale state, a missing row and an outage all map to `chain_unavailable`. The old path's error text changed. | Extra latency per quote. An operator cannot tell "indexer behind" from "RPC down". A log alert on the old text stops matching (none found in the repo). | A short head and checkpoint cache. A typed refusal or a metric. | VERIFIED |
| F34 | low | T10 | `crates/st-api/src/hood/robinhood_directory.rs:14-23` | The new tables have no delete marker. | A token or pool the old indexer tombstoned is listed again when the switch is flipped. The agent declared this. | Decide a delist mechanism before cutover. | VERIFIED (design gap) |
| F35 | low | T08, T06d | `docs/architecture/robinhood-v3/04f-clickhouse-physical-schema.md`; `docs/architecture/robinhood-v3/robinhood_v1.sql` | The repo copies do not carry the schema changes of migrations 0002, 0003, 0007 and 0008 in full. Two agents said so in their status files. | A reader of the repo doc gets the wrong schema. | Regenerate the repo copies from the generator in one commit. | SUSPECTED (taken from the agents' own notes; the files were not diffed by this review) |
| F36 | low | all schema tasks | `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/schema/build_schema.py:700` | The generator is a shared file outside git, edited by parallel agents. At review time it was modified after the reviewed commit and holds a `correction_log` table that no merged migration creates. | "The generator and the migrations agree" cannot be checked for a given commit. | Version the generator with the branch, or check agreement in CI. | VERIFIED |
| F37 | low | T01 | `crates/st-indexerd-evm/src/foldv3/ch.rs:230-267` | One INSERT carries one token. Whether a single insert that the server splits into several blocks (above about one million rows) is de-duplicated correctly on retry was not tested. | A very large replay window's `balances` insert. | Add one harness case with an insert above the block size. | SUSPECTED (would be confirmed by that test on 25.3) |

Checked and found correct (no finding):

- The commit order, the insert tokens, and `deduplicate_blocks_in_dependent_materialized_views = 1` (`commit.rs:76-130`, `ch.rs:230-267`).
- A retried window writes its launch and pool-created events again (`fold.rs:1657-1675`, `:2156-2276`).
- A zero held hash is "no hash", and the checkpoint read takes the newest row of the highest `seq` (`run.rs:91-125`).
- `replay_archive.sh` writes the archive's real hash at the end of the archive.
- Receipts off: `status 0`, `receipt_known 0` (`fetch.rs:112-123`).
- The boot registry read is streamed (`ch.rs:137-147`, `fold.rs:866-892`).
- `/livez` is always 200 and `/readyz` turns 503 on a halt or a stall (`health.rs:49-78`); the Deployment's liveness probe reads `/livez`.
- A halt writes one `reorg_log` row across a restart (`run.rs:437-459`, and the halt test in CI).
- The window in doubt is settled from `ingest_log` and no longer scans `balances` (`run.rs:301-340`).
- FIX1's change is correct and minimal.

## 4. Task by task

### T05a (#4929) quote assets seed

Fine, with two low findings (F31, F32).

| Criterion | Verdict | Evidence |
|---|---|---|
| Seed has one row per verified asset | Met | 58 tuples against 58 list rows. Two tests can fail: byte for byte and row by row (`verified_quotes.rs:467-504`) |
| No hard-coded decimals in `quotes.rs` | Met | `quote_map` copies from the list (`quotes.rs:28-45`) |
| Task CI green | Met | Task CI on the reviewed commit ran `st-indexerd-evm` |

The agent's claims are accurate. Its own caveat stands: the seed has never been applied to a real server outside the CI harness. The harness applies every migration twice and passes, so the file applies. `quote_assets` is a replacing table; nothing in `foldv3` writes it at run time.

### T01 (#4930) indexer correctness fixes

| Item | Verdict | Evidence |
|---|---|---|
| D1 de-duplication window on six tables | Met in the migration | `0002_dedup_and_raw_flags.sql:17-33`. Not proven on a server for the replacing tables (F07) |
| D2 launch and pool-created events re-emitted | Met | `fold.rs:1657-1685`, `:2156-2276`; unit tests; the kill test passes in CI |
| D3 replay checkpoint hash, zero hash | Met | `replay.rs:462-473`, `run.rs:91-106`; hand-over test passes in CI |
| D6 receipt fields | Met | `fetch.rs:112-123`, `:173-177`; `load_archive_folder.sh` writes 1 |
| D7 restart guard from `ingest_log` | Met, with F15 | `run.rs:301-340` |
| D8 back-off and stop | Met as specified, see F22 | `run.rs:343-395`, `:495-511` |
| D9 streamed registry read | Met | `ch.rs:137-147`, `fold.rs:866-892` |
| D5 liveness, readiness, one `reorg_log` row | Met | `health.rs`, `evm-lane.yaml:443-455`, `run.rs:437-459`; halt test passes in CI |
| D13 checkpoints TTL removed | Met | `0002:65-70`. But `ingest_log` keeps its TTL (F09) |
| D10 `log_count` | Met | `load_archive_folder.sh:25` |

| Acceptance criterion | Verdict |
|---|---|
| Migration applies cleanly after 0001 | Met. The agent only read it; CI later applied all files twice on 25.3 |
| Six tables carry the setting in the migration and in the generator | Met for the migration. Generator: not verifiable for this commit (F36) |
| Retried window re-emits events | Met |
| Live starts from a replay checkpoint without halting | Met (CI hand-over test) |
| No status 1 without a receipt | Met |
| `balances` not scanned at boot | Met |
| Task CI green | Met |

Where the claims fall short: "a retry produces exactly the same rows" is not true for dollar rates (F06). The replay loop was not given the back-off and stop of the live loop: it reboots at once and exits after 3 failures (`replay.rs:446-486`). That is acceptable for a Job, but it is not what D8 describes.

### T06a (#4932) pool naming, trader rule, graduation market, v4 price

| Criterion | Verdict | Evidence |
|---|---|---|
| A pool created in the token's launch transaction gets the old lane's slug | Met for live windows only | `fold.rs:2107-2125`, fixture test. Not met for replay and backfill (F03). The agent listed this under `not_done` |
| No venue records a known router as trader | Met for the three listed routers | `fold.rs:586-592`, tests. An unlisted relay contract is still recorded as trader (F16) |
| `graduation_market` set on graduation | Met | Pons `fold.rs:1747-1766`, Flap `:2030-2058`. Pons depends on the fold having seen the pool's `Initialize`; else zero, written as "none" |
| v4 price from the post-swap price | Met | `fold.rs:2336-2341` |
| Task CI green | Met |

The agent's claim "live windows are correct" was not checked against data. The Flap side of this task is undermined by F01: the Flap token it sets a graduation market for is registered as `uniswap-v2`.

### T08 (#4933) schema and statement additions

The Rust and migration part is small and correct: `launch_time` is on the state row from the registry (`fold.rs:772-781`, `state.rs:657`, `:701`, `:708`), in the creator copy, and both views are restated (`0007`). The file applies twice in CI.

| Criterion | Verdict | Evidence |
|---|---|---|
| Each gap of matrix section 5 has a statement or decision | Not verifiable by this review | The statements live in the design folder (`queries.py`). They were not read in depth |
| Generated documents regenerated | Partly | The repo copy of 04f was edited by hand for this task's rows only (F35) |
| Changed statements pass the offline type check | Weak | The agent wrote a new offline checker because the existing ones need a server. No changed statement has run on a server. The agent says so |
| Task CI green for the Rust change | Met |

Low finding F21 on the back-fill.

### FIX1 (#4934)

Fine. The fix (a minute closed early by a lookup is promoted by the next swap of a later minute, `quotes.rs:197-250`) is correct and minimal. The strengthened test was legitimate: it compared `None` with `None` before. Its own `found` note is F25.

### T10 (#4935) trading path on the new schema

| Criterion | Verdict | Evidence |
|---|---|---|
| A setting selects old or new, default old | Met | `robinhood_directory.rs:95`; an unknown value or a missing limit keeps trading off (`hood/mod.rs:448-454`) |
| Byte parameters, zero address means no curve, zero quote stays native ETH | Met | Parameters are bound over HTTP as bare hex; `:216-217` |
| Refuse when the state row is too old | Changed, disclosed | Replaced by the checkpoint rule (F13) |
| Route table test over every row with both `graduated` values | Met | Table-driven, asserts can fail. Limits: buy side only, hand-built slugs, not fold output |
| Both paths compile and are tested | Compiles (Task CI). Tested only in part | Parsers and helpers yes. The directory object and the SQL no (F10) |
| Behaviour differences listed | Partly | The four listed are right. The replay-slug difference (F03) is under `found`, and it misses that Long.xyz becomes `doppler` and still routes |
| Task CI green | Met |

The old path's SQL and parse order are unchanged. Two stale claims in the status file: "`checkpoints` has a 30 day TTL" (removed by 0002), and "`fold.rs` writes launchpad `uniswap-v4` in one path" (that is a test fixture, not a production path).

The largest risk for T10 is not in T10: it routes on `tokens.launchpad`, and F01 and F03 make that column wrong for Flap tokens and for historic Pools Instant and Long.xyz tokens.

### T06b (#4936) cohort detectors

| Criterion | Verdict | Evidence |
|---|---|---|
| `cohort_members` rows written for a Pons fixture | Met by a unit test on a hand-built window | Not a recorded fixture. No assertion against ClickHouse reaches it (F08) |
| `_known` flags are 1 only where judged | Met | `fold.rs:3017-3027`, `cohorts.rs:205-225` |
| Counts follow a member's sell | Met | `cohorts.rs:371-382`, test |
| Thresholds named and listed | Met | `cohorts.rs:44-58` |
| Task CI green | Met |

Findings: F14 (pool contracts as insiders and holders), F19. The agent's own note is right and matters: the parallel backfill writes all three `_known` flags as 0, so the cohort strip is unknown for all history until a detector pass exists.

### T06d (#4938) liquidity

| Criterion | Verdict | Evidence |
|---|---|---|
| v2 set to known only after validation | Not verifiable by this review | The evidence file is in the repo (`docs/architecture/robinhood-v3/evidence-liquidity-check/pool_check_v2.txt`). It was not re-run. The rule itself (the last `Sync` is the pair's reserves) is correct by the contract's definition |
| v3 and v4 implemented behind `liquidity_known = 0` | Met | `state.rs:49`, `:474-578`. The in-range rule matches the contracts: the tick changes only on a swap |
| Fixtures with mint, burn and swap | Partly | The v2 fixture has no mint (the agent says so). No sample crosses a graduation |
| Task CI green | Met |

Note for readers of the data: for v3 and v4 the two reserve columns hold non-zero virtual reserves while `liquidity_known` is 0. Every reader must test the flag. The read API test `should_show_two_sided_liquidity_only_when_it_is_known` suggests it does.

The agent's `found` notes are real and open: a pool-only token's main market is its first pool for good; `on_v2_sync` looks the main market up before reading the state (F17 is the same family).

### T05b (#4939) enrichment worker

| Criterion | Verdict | Evidence |
|---|---|---|
| The mode exists | Met | `config.rs:128`, `run.rs:594` |
| A resolved token is not fetched again | Met in worker logic, with a test | |
| A failing token reaches a terminal state | Met, and too eagerly | F04, F05, F12: transient failures and an empty answer also become terminal |
| Only `token_meta` is written | Met | The single write is `ChStore::write` (`enrich.rs:884-895`). The test for it only searches its own file for SQL verbs |
| Own RPC budget and back-off | Met | `enrich.rs:345-387` |
| Metrics | Met, not scraped | F28 |
| Task CI green | Met |

Checked and fine: unknown decimals are stored as `decimals = 0, decimals_known = 0`; supply is the full 32-byte word; a 429 never becomes terminal; a crash between upload and row rewrite causes a re-upload under the same key; the key is `<lowercase 0x token>.webp`; the manifest keeps credentials in secret references and has replicas 0.

### T02 (#4940) harness, metrics, versions

| Criterion | Verdict | Evidence |
|---|---|---|
| Kill test passes at every insert boundary, in CI | Met, with F07 and F26 | `... ok` in run 45452449058. Boundaries are found by raising the allowance until nothing is refused, so a new insert in `commit_window` is covered. The retry boots from the database |
| Hand-over and halt tests pass in CI | Met | Both `ok`. Both drive the real `run::run`. The raw window is loaded by a Rust helper, not by `load_archive_folder.sh` |
| `/metrics` serves every series listed | Met | 16 series; read from a running fold in the hand-over test |
| `ingest_log` rows carry the three versions | Met | `rows.rs:513-541`, `0003`, `run.rs:192-206` |
| Task CI green | Partly | Task CI is green and skips the ClickHouse tests. The task's own workflow is red (F02) |

The harness is real: it cannot go green on zero tests (per-test greps and an exact "8 passed" check), it applies every migration file twice, and it renames the database so nothing touches a real `robinhood` database. The status file was honest that nothing had run. It was wrong by omission: nobody read the first workflow run.

## 5. Cross-task integration problems

| # | Tasks | Problem |
|---|---|---|
| 1 | fold, T06a, T06b, T10 | F01. T10 routes on `tokens.launchpad`; the fold writes `uniswap-v2` for Flap tokens. The route-table test cannot see it because it feeds hand-written slugs |
| 2 | T06a, T10, replay | F03. Live and replay name the same pool differently |
| 3 | T02, every later task | F02. The integration signal later tasks rely on excludes the ClickHouse tests |
| 4 | T01, FIX1, T02 | F06. The retry design assumes a pure function of the window; the rate book is not one after a reboot, and the harness mock hides it |
| 5 | T06b, T08 | F14. The fold's holder exclusion and statement HO1 disagree on pool contracts |
| 6 | T05b, replay | F12. The worker and a replay share the `ingest` lane's freshness signal |
| 7 | T06b, backfill | Phase C of the backfill writes all cohort flags as 0. Stated by the agent; no task owns the detector pass over history |
| 8 | T10, T01 | T10's doc and status still describe a 30-day TTL on `checkpoints` |
| 9 | T02, T06b | `cohort_members` is not in `TABLE_ORDER`, not in `ingest_log`, and not in the rows metric (`commit.rs:99-104`) |

No conflict-resolution damage was found in the merged files that were read: the column lists, the schema check at boot (`run.rs:155-241`) and the migrations agree.

## 6. Migrations and schema consistency

| Check | Result |
|---|---|
| Files | `0001_init`, `0002_dedup_and_raw_flags`, `0003_versions`, `0005_quote_assets_seed`, `0007_launch_time`, `0008_pool_liquidity`. No number is used twice. 0004 and 0006 are unused (held for unmerged tasks) |
| ALTER on a missing table or column | None found. Every altered table is created in 0001. 0007 and 0008 add to the copy target before the source, then restate the view |
| Applies in order, twice, on ClickHouse 25.3 | Yes: `the_migrations_apply_twice_and_the_fold_accepts_the_schema ... ok` on the reviewed commit |
| Rust `COLUMNS` against the tables after all migrations | Match by name and order for all 14 fold row types (`rows.rs:898-922`, passes in Task CI) and for `token_meta` (`rows.rs:682`). Types are proven only for the tables the fixtures write |
| Boot schema check | Requires the columns of 0002, 0003, 0007 and 0008 (`run.rs:178-239`). It does not check the de-duplication settings |
| De-duplication window present | 0001: `blocks`, raw tables, `trades`, `token_events`, `balances`, candles, `token_trader_stats`, `checkpoints`. 0002: `ingest_log`, `tokens`, `pools`, `token_state`, `quote_prices_1m`, `reorg_log`. Missing: `tokens_by_creator`, `pools_by_token`, `token_board`, `token_meta`, `quote_assets`, `cohort_members`, `archive_exports`. All are replacing tables, so a doubled insert is one row to a reader with `FINAL` |
| TTLs | `checkpoints`: removed by 0002. `ingest_log`: 14 days, still there (F09). `token_board`: 7 days after last activity. `blocks.hash`: column TTL 90 days |
| Generator against migrations | Not verifiable for this commit (F36). The generator at review time is newer than the branch and holds a table (`correction_log`) with no merged migration |
| Repo doc copies | Stale in part (F35) |

## 7. Missing or weak tests

Missing:

- A Flap launch that follows a same-transaction `PairCreated` (F01).
- A duplicate check without `FINAL` after the kill test (F07).
- A kill test with a real WETH/USDG pool, so the rate path runs on retry (F06).
- A second failure during the retry; a failure inside the restart guard's own insert; an insert the server stored while the client saw an error (F26).
- A stall test against ClickHouse: 10 failures, then `/readyz` 503.
- A window fetched with receipts on. The harness always passes `false`.
- A changed window size after a partial write (F15).
- Any run of the trading path's five statements (F10), the enrichment worker's statements (F11) or the read API's statements on a server.
- A mock-HTTP test of `RobinhoodTokenDirectory`.
- A cross-crate test that every slug the fold can write is one the route table knows.
- Enrichment: an empty answer for a token with no code yet; the curve step with a fresh but old checkpoint; HTTP 5xx to the give-up path; two writers; a restart with a parked curve and a pending image.
- Cohorts: a creator transfer to a v2 pair or v3 pool (F14).
- Hand-over through the real loader script.

Weak:

- `the_store_writes_token_meta_and_nothing_else` (`enrich.rs:2584`) searches its own source for SQL verbs. A second `ch.insert` of another row type would pass.
- `should_bind_parameters_as_bare_hex` (T10) tests `format!`, not the code path.
- `should_not_alias_...` (T10) is a string lint in place of running the SQL.
- The route-table test is real but uses hand-built slugs, one pool, buys only.
- The kill fixtures are single-block windows hours apart; only the two `contiguous.json` windows are adjacent.
- The column-list test names its migration files by hand and checks no types (F20).
- T06b's "Pons fixture" is a hand-built window.

## 8. Regressions in existing functionality

None found in code that runs today.

- Trading path: the default is the old schema, and the old path's SQL and parse order are unchanged. One error text changed (F33).
- Read API (T09a): off unless `ST_EVM_API_DB_V3` is set; no manifest sets it.
- Enrichment worker: replicas 0.
- Old indexer lanes (`pulse_evm`): not changed by these tasks, as far as the diff stat shows. Their code was not read.
- Behaviour that changed on purpose in the new fold: status 0 with `receipt_known = 0` when receipts are off; a stop after 10 failed windows; liveness no longer follows progress.

F01 is not a regression of these tasks: the same code path exists at the base commit. It is a defect that this work was the first to expose.

## 9. What was not reviewed, and why

| Not reviewed | Why |
|---|---|
| The statements in `/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase4/queries/queries.py` and the generated 04g (most of T08) | Time. They are outside the repository and none has run on a server. T08's verdict above covers only its Rust and migration part |
| Each pull request's own diff | The final code at the reviewed commit was read instead, because later merges resolved conflicts. Intermediate states were not checked |
| `crates/st-indexerd-evm/src/read_v3.rs` bodies (lines 592 to 1470) and most of `http_server.rs` (T09a) | Outside the requested scope; see the section below |
| Most of `crates/st-api/src/hood/trade.rs`, `store.rs` and `hood/tests.rs` | Read only where the directory result is used |
| `image_mirror::mirror_one` and `st_common::image_push` internals; `rpc::classify_rpc_error` | Signatures and the key function only |
| `backfill.rs`, `buildstate.rs`, `headsig.rs`, `ws.rs`, `select.rs` in full | Small diffs; read only where the reviewed paths call them |
| The launchpad tables in `crates/st-evm-core/src/launchpads.rs` against the chain | No chain access was used |
| The liquidity validation outputs | Present as files; not re-run |
| The generator output against 0001, byte for byte | The generator may write files when run, and it is newer than the branch (F36) |
| Linear and the fixes tracker | This review changed no code and made no fix, so nothing was logged |

Three slices of this review (T05a and T05b; T10 and T09a; T02, FIX1 and the build state) were read in parallel sessions of the same reviewer and their results are merged here. F01 and F03 were re-traced against the code, the fixture and the CI log afterwards. The other findings from those slices were spot-checked at the cited lines (F04, F05, F13) and otherwise taken as reported.

## T09a (#4941), outside the requested scope, light read

- Off by default. `V3Config::parse` returns nothing without `ST_EVM_API_DB_V3`. A route list without a database, or an unknown route name, is a start-up error. The per-route switch is at `crates/st-indexerd-evm/src/http_server.rs:791`, `:1052`, `:1919`.
- A failed read on the new schema returns the error. It does not fall back to the old schema. That is the right choice.
- The columns used by the board, meta, identity, state, windows, rates and quote-asset statements exist after all migrations, including `launch_time` and the 0008 columns.
- SQL is built with `format!`, but only from parsed bytes re-encoded as hex and slugs filtered to `[a-z0-9-]`.
- One low finding: `RATES_SQL` (`crates/st-indexerd-evm/src/read_v3.rs:566-571`) uses `argMax(usd_per_unit, minute)` on a replacing table without `FINAL`, and `ver` equals the minute. Two unmerged rows for the newest minute with different values (F06 can produce them) give an arbitrary rate. SUSPECTED.
- Rates older than 15 minutes are dropped, so dollar values become unknown when the fold lags. That is unknown, not zero, which is correct; it deserves a metric.
- Tests are unit and parse tests plus an unreachable-server test. No statement has run against ClickHouse. Task CI on the reviewed commit did run the `read_v3` unit tests.
