#!/usr/bin/env python3
"""Single source of the task plan. Writes plan.json and one brief per task.

Run:  python3 build_briefs.py
Edit a task here, re-run, and the brief and plan.json are regenerated.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
F = "crates/st-indexerd-evm/src/foldv3/"
RS = "crates/st-indexerd-evm/src/"
M = "migrations/clickhouse-robinhood/"
DOCS = "/home/anand/TrenchersAI/architect/robinhood-schema-design/"

T = []


def task(**k):
    T.append(k)


# ---------------------------------------------------------------- phase 1
task(
    id="T01", phase=1, repo="st", title="Indexer correctness fixes",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix the defects in the new indexer (evm-fold) that affect what it stores and how it recovers.",
    why="Every later task reads what the indexer writes. The audit found that a retry can double rows in "
        "one table and lose launch events, that the sequential replay cannot hand over to live, and that "
        "the pod cannot boot on the full registry.",
    read=["ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md section 5 (defects D1 to D13)",
          "ROBINHOOD_IMPLEMENTATION_ROADMAP.md Phase 1",
          "evidence/phase6/evm-fold-code-audit.md sections 4, 5, 6",
          "ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md section 10"],
    files=[F + "fold.rs", F + "run.rs", F + "replay.rs", F + "fetch.rs", F + "rows.rs", F + "ch.rs",
           F + "health.rs", F + "commit.rs", M + "0002_dedup_and_raw_flags.sql (new)",
           "k8s/testing/evm/evm-lane.yaml", "scripts/hood/load_archive_folder.sh",
           "scripts/hood/replay_archive.sh", "docs/architecture/robinhood-v3/07-archive-replay.md",
           DOCS + "evidence/phase4/schema/build_schema.py"],
    do=[
        "D1. New migration: `ALTER TABLE ... MODIFY SETTING non_replicated_deduplication_window = 10000` on "
        "`ingest_log`, `tokens`, `pools`, `token_state`, `quote_prices_1m`, `reorg_log`. Add the setting to "
        "those tables in `build_schema.py` so new tables cannot miss it.",
        "D2. A launch or pool-created event must be emitted again on a retry. Today the decoder returns "
        "early when the registry already holds the token (fold.rs near lines 1263 and 1664). Emit the event "
        "when the stored launch (or init) block and log index equal this event's position. The insert token "
        "on `token_events` drops it if it was already written.",
        "D3. The sequential replay writes its checkpoint with an all-zero block hash (replay.rs near 436), "
        "and the live loop then halts on a false reorganisation. Make the final replay checkpoint carry the "
        "real hash of the last block (read it from the archive `blocks` dataset as `backfill_finish.sh` "
        "does), and make the live loop treat an all-zero held hash as 'no hash held' rather than a mismatch.",
        "D6. Stop writing made-up receipt fields. Add `receipt_known UInt8` to `raw_transactions` in the new "
        "migration. With receipts off write `gas_used` 0, `status` 0, created contract zero and "
        "`receipt_known = 0`. With receipts on, real values and 1. Rows loaded from the archive get 1.",
        "D7. Implement the restart guard of the design: after a restart read the `ingest_log` rows of the "
        "one window in doubt to learn which tables were written. Use it to decide whether the window's "
        "balance deltas are already stored. Remove the `SELECT count() FROM balances WHERE last_block >= ...` "
        "scan in run.rs.",
        "D8. On a window error: keep throwing the in-memory fold away, but back off (2 s doubling to 60 s) "
        "and after 10 consecutive failures of the same window stop writing and report unhealthy with a "
        "clear log line. Do not loop forever.",
        "D9. Stream the registry read at boot. `Ch::query_rows` builds every row as a JSON value before "
        "use. Add a streaming row reader and use it in `load_boot` for `tokens` and `pools`.",
        "D5. A halt must survive Kubernetes. Split health into liveness (process is alive: always 200) and "
        "readiness (not halted and lag under the limit). Point the Deployment's liveness probe at liveness. "
        "A halt must also not write a second `reorg_log` row for the same block after a restart.",
        "D13. The `ingest` checkpoint must never expire: remove the TTL from `checkpoints` in the new "
        "migration (`ALTER TABLE ... REMOVE TTL`) and in `build_schema.py`.",
        "D10 note. `blocks.log_count` must mean one thing. In `load_archive_folder.sh` stop writing the "
        "archived-log count into `log_count`; write 0 there and document that loaded history has no total.",
    ],
    tests=[
        "Unit test: a window with a launch folded twice from a registry that already holds the token "
        "produces the launch event both times.",
        "Unit test: `check_chain` with a zero held hash does not report a mismatch.",
        "Unit test: receipts-off rows carry `receipt_known = 0` and status 0.",
        "Unit test: the back-off sequence and the failure limit.",
        "Unit test: the streaming reader yields the same rows as the old reader on a fixture.",
        "Column-list test: every `COLUMNS` string in rows.rs matches the DDL after the migration.",
    ],
    done=[
        "The migration applies cleanly after 0001 (checked by reading it against 0001; CI harness if present).",
        "All six tables named in D1 carry the setting in the migration and in build_schema.py.",
        "A retried window re-emits launch and pool-created events (unit test).",
        "The live loop starts from a replay checkpoint without halting (unit test of the hand-over logic).",
        "No code path writes status 1 for a transaction whose receipt was not fetched.",
        "`balances` is no longer scanned at boot.",
        "Task CI is green for st-indexerd-evm.",
    ],
    out=["Reorganisation repair (task T07a).", "Metrics (T02).", "All-logs capture (T03)."],
)

# ---------------------------------------------------------------- phase 2
task(
    id="T02", phase=2, repo="st", title="Integration test harness, metrics, version constants",
    deps=["T01"], gates=[],
    crates="st-indexerd-evm",
    goal="Give the indexer a test harness that runs against a real ClickHouse in CI, a metrics endpoint, "
         "and compiled version constants.",
    why="There are 116 unit tests and none for the run loop, the commit path, a partial failure, the halt "
        "or the hand-over. There are no metrics at all.",
    read=["ROBINHOOD_IMPLEMENTATION_ROADMAP.md Phase 2",
          "evidence/phase6/evm-fold-code-audit.md sections 10 and 11",
          "ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md section 14 (tests 6)"],
    files=["crates/st-indexerd-evm/tests/ (new)", "crates/st-indexerd-evm/tests/fixtures/ (new)",
           F + "metrics.rs (new)", F + "health.rs", F + "select.rs", F + "fold.rs", F + "rows.rs",
           F + "commit.rs", M + "0003_versions.sql (new)", ".github/workflows/ (one new workflow, or a job "
           "in the task CI template, that starts ClickHouse 25.3 as a service container)",
           "k8s/testing/evm/evm-lane.yaml"],
    do=[
        "An integration harness: start ClickHouse as a CI service container, apply every file in "
        "`migrations/clickhouse-robinhood/`, run `Fold::process_window` and `commit_window` against it "
        "with recorded windows. Look at how other crates in this repo run ClickHouse in CI before "
        "inventing a new way (`.github/workflows/pulse-evm-clickhouse.yml`, `scripts/ci-pulse-evm-acceptance.sh`).",
        "Fixtures recorded from the public RPC `https://rpc.mainnet.chain.robinhood.com` (send a generic "
        "User-Agent; it answers 403 without one): windows that contain a Pons launch, a Pons buy and sell, "
        "a graduation, a Flap trade with its tax event, a v2, a v3 and a v4 swap, an ERC-20 transfer. "
        "Store them as JSON files. Keep them small.",
        "The kill test: for a fixture window, fail the commit after each insert in turn, reboot the fold "
        "from the database, retry, and assert every table (including `token_events` and `ingest_log`) "
        "equals a clean single write.",
        "Hand-over test: a database whose checkpoint was written by replay mode, then live mode starts.",
        "Halt test: a parent-hash mismatch writes exactly one `reorg_log` row across a restart.",
        "Prometheus endpoint on the health port: checkpoint block, head block, lag in blocks and seconds, "
        "time per stage (rpc, fold, ClickHouse), rows per table, HTTP 429 count, orphans by kind, decode "
        "errors, undecoded selected logs by emitter and topic (bounded label set), consecutive window "
        "failures. Use the metrics crate other services in this repo already use.",
        "Three compiled constants: `SELECTION_VERSION`, `DECODER_VERSION`, `ROUTER_LIST_VERSION`. Add three "
        "columns to `ingest_log` in a new migration and write them for every window.",
    ],
    tests=["The harness itself. The three tests named above."],
    done=[
        "The kill test passes at every insert boundary, in CI.",
        "The hand-over and halt tests pass in CI.",
        "`/metrics` serves every series listed.",
        "`ingest_log` rows carry the three versions.",
        "Task CI green.",
    ],
    out=["Alert rules for a specific cluster (list the suggested rules in your status file instead).",
         "The recount sampler (T12a)."],
)

# ---------------------------------------------------------------- phase 3 and 4
task(
    id="T03", phase=3, repo="st", title="Raw capture version 2",
    deps=["T01"], gates=["D2_archive_everything_or_selection", "D3_rpc_provider_and_plan"],
    crates="st-indexerd-evm",
    goal="Keep complete raw data in the raw tables: every log, full calldata, real receipts, full headers.",
    why="A decoder added later cannot replay what was never kept. The indexer already fetches all logs and "
        "full transactions, then drops most of it.",
    read=["ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md sections 3, 4 and 9",
          "ROBINHOOD_IMPLEMENTATION_ROADMAP.md Phase 3",
          "orchestration/decisions.json (D2, D3)",
          "evidence/phase6/evm-fold-code-audit.md sections 1 and 2"],
    files=[F + "fold.rs", F + "select.rs", F + "fetch.rs", F + "rows.rs", F + "config.rs",
           M + "0004_raw_v2.sql (new)", "crates/st-evm-core/src/launchpads.rs",
           DOCS + "evidence/phase4/schema/build_schema.py"],
    do=[
        "Follow decision D2. If it says everything: write every log of the window to `raw_logs`. The "
        "selection rule then decides only which logs are decoded. Put this behind a setting "
        "`ST_EVM_FOLD_RAW_ALL_LOGS` that defaults to off, because nothing drops raw partitions until the "
        "export job (T04) exists.",
        "Add `input String` (full calldata, ZSTD) to `raw_transactions` and fill it.",
        "Add to `blocks`: `gas_limit`, `total_log_count`. Fill `l1_block_number` (already fetched).",
        "Receipts: on by default when `ST_EVM_FOLD_RECEIPTS` is unset AND the provider in D3 serves "
        "`eth_getBlockReceipts`; keep the off path working with `receipt_known = 0`.",
        "Compare each log's `blockHash` with the fetched header's hash; a mismatch fails the window.",
        "Make the decode selection a versioned list and reconcile it with the archive's selection "
        "(`evidence/phase4/archive/meta.json`: 49 contracts, 29 topics). Report every address or topic "
        "that is in one list and not the other.",
    ],
    tests=["Fixture window: rows in `raw_logs` equal the node's log count with the setting on.",
           "`input` round-trips byte for byte.",
           "A replay from the raw rows of a fixture window reproduces the decoded rows exactly."],
    done=["With the setting on, per block `count(raw_logs) = blocks.total_log_count` (harness test).",
          "The reconciliation list is in the status file.",
          "Task CI green."],
    out=["Export to Blob (T04)."],
)

task(
    id="T04", phase=4, repo="st", title="Archive export job and version 2 reader",
    deps=["T03", "T02"],
    gates=["D1_blob_before_or_after_commit", "D4_archive_account_and_owner", "FLAG_archive_protected"],
    crates="st-indexerd-evm",
    goal="Export each finished, finalized 1,000,000-block folder of raw data to Blob as Parquet once a day, verify it, "
         "record them, and only then allow the raw partition to be dropped.",
    why="Nothing reaches Blob today and raw rows in ClickHouse grow for ever.",
    read=["ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md sections 5 to 8 and 12",
          "evidence/phase6/raw-archive-provenance-and-infra.md sections 6 and 7",
          "orchestration/decisions.json (D1, D4)"],
    files=[F + "export.rs (new)", RS + "bin/evm_fold.rs", F + "rows.rs", F + "backfill.rs", F + "config.rs",
           "scripts/hood/_common.sh", "k8s/testing/evm/evm-fold-export.yaml (new)",
           "docs/architecture/robinhood-v3/09-archive-export.md (new)"],
    do=[
        "If D1 says 'before commit', STOP and report blocked: that is a different design (design section "
        "5, option B) and needs a Blob latency measurement first.",
        "DECISION D1 OVERRIDES THE DESIGN DOCUMENT ON THE UNIT: the export unit is one whole 1,000,000-block "
        "folder, exported once a day when the folder is complete and finalized, as several Parquet files per "
        "dataset (about 100,000 blocks each). There are NO 10,000-block segments; where the design says "
        "'segment', read 'folder' and 'file within the folder'. The record JSON is per folder plus a file list.",
        "A new mode `ST_EVM_FOLD_MODE=export`. Loop: pick the oldest segment whose last block is at or "
        "below the chain's `finalized` block and that has no segment record; check the hot tail holds every "
        "block once and the hash chain is continuous; write three Parquet files through ClickHouse "
        "(`INSERT INTO FUNCTION azureBlobStorage(...)`); read each back and compare row count and a hash "
        "with the source; write the segment record JSON; insert `archive_exports`; when a folder is "
        "complete write its manifest; drop raw partitions older than the retention (default 4 folders).",
        "Layout, names, the segment record fields and the create-if-absent rule are in the design, "
        "sections 6 and 7. Follow them exactly.",
        "The write token comes from an environment variable set from a Kubernetes secret. Never log it. "
        "Send it to ClickHouse the way `scripts/hood/_common.sh` does (not in a logged query).",
        "A version 2 reader in `backfill.rs` beside the version 1 reader, chosen by block range.",
        "Metric: newest finalized block minus newest exported block.",
        "You may not write to any real storage account from this session. Write the code and the tests "
        "that can run without Blob. List the three live tests (design tests 2, 3, 4) in `follow_ups`.",
    ],
    tests=["Unit tests: segment selection, the contiguity and hash-chain check, record JSON, the "
           "drop rule (never before a verified record).",
           "Harness test with a local file target in place of Blob, if ClickHouse allows `file()` there."],
    done=["The export mode exists and its logic is unit-tested.",
          "A partition can be dropped only after all its segments have verified records (test).",
          "The runbook document exists.", "Task CI green."],
    out=["Changing any storage account. Running an export against real Blob."],
)

# ---------------------------------------------------------------- phase 5
task(
    id="T05a", phase=5, repo="st", title="Quote assets seed",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fill `quote_assets` and make one list the single source of quote decimals, class and priority.",
    why="Nothing writes `quote_assets`. The indexer hard-codes decimals in quotes.rs.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md sections 2 (row 14) and 7",
          "evidence/phase6/old-schema-dependency-and-query-audit.md section 4.2"],
    files=[RS + "verified_quotes.rs", F + "quotes.rs", F + "rows.rs", RS + "bin/evm_fold.rs",
           M + "0005_quote_assets_seed.sql (new, generated)"],
    do=[
        "Extend the compiled verified list so each asset carries symbol, name, decimals, asset class, "
        "quote priority and usd method. quotes.rs reads decimals and priority from it; delete the "
        "hard-coded values.",
        "Generate the seed migration from that list (a small script or a test that asserts the SQL file "
        "equals the list), so the two cannot drift.",
        "A unit test that the seed file and the compiled list agree row for row.",
    ],
    tests=["The agreement test.", "Existing quotes.rs tests still pass."],
    done=["`quote_assets` seed has one row per verified asset.", "No hard-coded decimals remain in quotes.rs.",
          "Task CI green."],
    out=["Fetching anything from the chain."],
)

task(
    id="T05b", phase=5, repo="st", title="Token metadata enrichment worker and image upload",
    deps=["T05a"], gates=[],
    crates="st-indexerd-evm st-common",
    goal="A worker that fills `token_meta` (decimals, name, symbol, supply, media, curve virtual reserves) "
         "and uploads token images.",
    why="Nothing writes `token_meta`. Without decimals no amount can be displayed; without names the board "
        "and search are empty.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 2 (rows 13 and 20)",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 4.2 and 4.4 (donor code)",
          "04c-data-ownership-and-lifecycle.md section 4", "04k-product-decisions.md decision 8 review"],
    files=[F + "enrich.rs (new)", RS + "bin/evm_fold.rs (new mode `enrich`)", F + "rows.rs",
           "donors: " + RS + "indexer.rs lines 2862-3015, " + RS + "http_rpc.rs, " + RS + "image_mirror.rs, "
           "crates/st-common/src/image_push.rs", "k8s/testing/evm/evm-lane.yaml"],
    do=[
        "A mode `ST_EVM_FOLD_MODE=enrich`, separate process from the fold. It never writes any table but "
        "`token_meta`.",
        "Pick tokens with no complete `token_meta` row, most recently active first (join `token_board`, "
        "then `tokens`). Call the contract for decimals, name, symbol, total supply. For Pons tokens also "
        "the media fields and the curve's virtual quote reserve and initial token reserve. Port the old "
        "resolvers; do not rewrite their ABI handling.",
        "A token whose call reverts or returns garbage ends in a terminal state (`decimals_known = 0`, "
        "`complete = 1`) and is not retried for ever. Sanitise names as the old code does.",
        "Images: rows with an `image_uri` and an empty `image_key` are uploaded through the existing "
        "`image_push` path, then the row is written again with the key. Keep the key format "
        "`<lowercase 0x token>.webp`.",
        "Its own RPC budget (calls per second, setting) and back-off, separate from the fold's.",
        "Metrics: backlog, resolved per minute, failures by kind.",
    ],
    tests=["Unit tests with recorded `eth_call` answers: a normal token, a token with no `decimals()`, a "
           "token with a 10 KB name, a Pons token with media.",
           "Re-running on a resolved token writes nothing."],
    done=["The mode exists; a resolved token is not fetched again; a failing token reaches a terminal state.",
          "Only `token_meta` is written.", "Task CI green."],
    out=["Running it against 2.2 million tokens (needs the RPC plan)."],
)

# ---------------------------------------------------------------- phase 6
task(
    id="T06a", phase=6, repo="st", title="Pool naming, one trader rule, graduation market, v4 price",
    deps=[], gates=[],
    crates="st-indexerd-evm st-evm-core",
    goal="Port pool naming from the creating transaction, apply one trader rule with a versioned router "
         "list to every venue, set the graduation market, and take the v4 price from the post-swap price.",
    why="The trading path routes on venue slugs the new indexer cannot produce from the hook alone. A router "
        "can be recorded as the trader on Pons and pools.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 4",
          "evidence/phase6/old-schema-dependency-and-query-audit.md rows M31 and N2, section 5.3",
          "evidence/phase6/evm-fold-code-audit.md sections 3 and 14", "04d-logical-data-model.md 4.1 to 4.3"],
    files=[F + "fold.rs (1614-1756 pool naming; 57-67, 355-365, 1338 routers; 578, 1739 main market; 1798 "
           "v4 price)", F + "state.rs (117)", "donor: " + RS + "pool_lane.rs 470-509",
           "crates/st-evm-core/src/launchpads.rs"],
    do=[
        "Pool naming: use `launchpads::classify_v4_launch` with the creating transaction's log emitters and "
        "its `to` address. With all logs of the window in memory you have them; do not add an RPC call. "
        "Slugs must equal what the old pool lane wrote (`pons-v2`, `pools-instant`, `doppler`, `long-xyz`, ...).",
        "Trader rule for every venue: the venue's named beneficiary unless it is in the router list, then "
        "the transaction sender. Apply it to Pons (recipient) and to v2, v3, v4 (where the only candidate "
        "is the sender). Give the list a version constant.",
        "Set `graduation_market` and its kind on graduation. Make a graduated Pons token's v4 pool its main "
        "market. Liquidity for it stays unknown (`liquidity_known = 0`).",
        "v4 `price_raw` from the swap's post-swap `sqrtPriceX96`, as v3 already does.",
    ],
    tests=["Fixtures: a `pools-instant` launch, a Doppler launch, a Long.xyz launch if you can record them; "
           "a Pons buy through the launch forwarder (trader must be the sender).",
           "Existing fold tests updated, not deleted."],
    done=["A pool created in a token's own launch transaction gets the same slug the old lane gave it (fixture).",
          "No venue records a known router as trader (tests).", "`graduation_market` is set on graduation.",
          "Task CI green."],
    out=["Cohorts (T06b).", "Liquidity rules (T06d)."],
)

task(
    id="T06b", phase=6, repo="st", title="Cohort detectors",
    deps=["T06a"], gates=[],
    crates="st-indexerd-evm",
    goal="Detect sniper, bundler and insider wallets for every launchpad and write them as membership rows.",
    why="`cohort_members` has no writer; the three `_known` flags are always 0. The cohort strip would "
        "regress on Pons tokens.",
    read=["04k-product-decisions.md decision 1", "04f-clickhouse-physical-schema.md `cohort_members`",
          "evidence/phase6/old-schema-dependency-and-query-audit.md row M37"],
    files=[F + "cohorts.rs (new)", F + "fold.rs", F + "state.rs (499-504)", F + "rows.rs",
           "donor: " + RS + "indexer.rs 160-206"],
    do=[
        "Port the three detectors. Store the RESULT plus `detector` name and `detector_version`. The rules "
        "themselves are code, not schema.",
        "Members are `trades.trader`. Set `sniper_known`, `bundler_known`, `insider_known` per token; "
        "where a cohort cannot be judged (no creator named) leave it 0 and write no members.",
        "Keep the counts and current holdings per cohort in `token_state` up to date when a member's "
        "balance changes.",
        "Blocks are 0.1 s here. Do not silently keep Solana thresholds: state each threshold as a named "
        "constant with a comment, and list them in your status file for product review.",
    ],
    tests=["Unit tests per detector on hand-built windows.", "State counts follow a member's sell."],
    done=["`cohort_members` rows are written for a Pons fixture.", "`_known` flags are 1 only where judged.",
          "Task CI green."],
    out=["Changing API or frontend."],
)

task(
    id="T06c", phase=6, repo="st", title="Launch decoders for the remaining launchpads",
    deps=["T06a"], gates=["D7_launchpad_decoder_order"],
    crates="st-indexerd-evm st-evm-core",
    goal="Add launch decoders, in the order product named, so those tokens get a creator and progress.",
    why="Only Pons V2 and Flap have launch decoders. Other launchpads' tokens have no creator.",
    read=["orchestration/decisions.json (D7)", "evidence/phase6/evm-fold-code-audit.md section 3.8",
          "crates/st-evm-core/src/abi/ (existing ABI modules)"],
    files=[F + "fold.rs (decode_log dispatch)", F + "select.rs", "crates/st-evm-core/src/abi/"],
    do=["One decoder per launchpad in D7's order. Each writes the `tokens` row and the launch event with "
        "the creator the event names. Verify each layout against real logs from the public RPC before "
        "trusting an ABI module.",
        "Add the launchpad's topics to the decode selection and bump `SELECTION_VERSION`."],
    tests=["A recorded real launch per launchpad as a fixture."],
    done=["Each decoder reproduces its fixture.", "Task CI green."],
    out=[],
)

task(
    id="T06d", phase=6, repo="st", title="Liquidity for v2, then v3 and v4",
    deps=["T06a"], gates=[],
    crates="st-indexerd-evm",
    goal="Validate the written v2 reserve rule against the chain, and write and validate a rule for v3 and v4.",
    why="Liquidity is known only for Pons curves. The owner's rule: a pool type is not supported until its "
        "reserve calculation is validated, and unknown is never shown as zero.",
    read=["04k-product-decisions.md decision 8 and its review", "evidence/phase4/liquidity-check/",
          "04j-design-decisions-and-open-questions.md (R-V4LIQ, T12, T13)"],
    files=[F + "fold.rs", F + "state.rs", DOCS + "evidence/phase4/liquidity-check/check.py"],
    do=["v2: compare stored reserves with the pair contract's `getReserves` at several blocks for at least "
        "5 real pairs, through the public RPC. Only then may `liquidity_known` be 1 for v2.",
        "v3 and v4: decode liquidity-change events of the pool manager and v3 pools. Do NOT apply v2 "
        "accounting. Propose a rule for 'liquidity' of a concentrated-liquidity pool, implement it behind "
        "`liquidity_known = 0`, and validate it against the chain for at least 5 pools each. If it does "
        "not validate, leave it unknown and report."],
    tests=["Fixtures with mint, burn and swap sequences.", "The validation script output saved as evidence."],
    done=["For each market kind set to known: reserves equal the contract's within the stated tolerance for "
          "every sampled pool (evidence file path in status).", "Task CI green."],
    out=[],
)

task(
    id="T06e", phase=6, repo="none", title="Find where the 53,729 unplaced curve trades belong",
    deps=["T01"], gates=["FLAG_test_clickhouse_available"],
    crates="", cluster=True,
    goal="Explain the curve trades the full load could not place.",
    why="0.16% of curve events are missing from `trades` for an unknown reason.",
    read=["05-ft1-test-results.md section 14", "evidence/phase6/evm-fold-code-audit.md section 3.4"],
    files=[DOCS + "evidence/phase6/unplaced-curve-trades.md (new report)"],
    do=["Read-only queries on the test ClickHouse or the archive: which curve contracts emit them, when "
        "those curves were created, by which factory, and why their launch is not in the registry.",
        "Write the report. Propose the decoder or registry fix. Do not implement it."],
    tests=[],
    done=["The report names the contracts and the cause, with counts that sum to the total."],
    out=["Any write. Starting the cluster."],
)

# ---------------------------------------------------------------- phase 7
task(
    id="T07a", phase=7, repo="st", title="Writer lease, reorganisation repair, scoped corrections",
    deps=["T02"], gates=[],
    crates="st-indexerd-evm",
    goal="One writer per database, automatic repair of a reorganisation, and a scoped delete-and-rewrite "
         "procedure for decoder fixes.",
    why="Today a reorganisation halts the indexer until a person repairs it. A decoder fix needs a full rebuild.",
    read=["ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md sections 10 and 11",
          "04c-data-ownership-and-lifecycle.md sections 6 and 7",
          "evidence/phase6/evm-fold-code-audit.md section 5", "04g-query-design-and-mapping.md section 5"],
    files=[F + "lease.rs (new)", F + "correct.rs (new)", F + "run.rs", F + "fetch.rs", F + "buildstate.rs",
           F + "backfill.rs", RS + "bin/evm_fold.rs", M + "0006_correction_log.sql (new)",
           "k8s/testing/evm/ (a Role for Lease objects)"],
    do=[
        "A lease per database, required before any mode writes. Use a Kubernetes Lease if the repo already "
        "has a client for it; otherwise a `writer_lease` lane in `checkpoints` with a heartbeat and a "
        "documented takeover rule. A mode that cannot get it refuses to start.",
        "Hold the hashes of every block above `finalized` (loaded from `blocks` at boot). On a mismatch "
        "walk back to the true fork block.",
        "Twice a minute compare stored hashes at `safe` and `finalized` with the chain. A mismatch at or "
        "below `finalized` halts and reports unhealthy.",
        "The scoped correction (design section 10.3): delete the scope's rows from `trades` and "
        "`token_events`; delete affected bar buckets and trader totals; re-decode with a run id in the "
        "insert tokens; refill aggregates by INSERT SELECT; rebuild `token_state` for the affected tokens "
        "(generalise buildstate from an address range to a token list); opposite deltas for `balances`; "
        "write a correction-log row.",
        "Reorganisation repair = that procedure from the fork block, with the fork epoch raised by one, "
        "and the real depth and rows removed in `reorg_log`. Halt only if the repair fails.",
        "A CLI mode for a correction of a block range and optional venue, and a dry-run mode that decodes "
        "one block or transaction and prints the rows.",
    ],
    tests=["Harness: fork a fixture chain at depth 1 and 20; after repair every table equals a clean load "
           "of the new chain.", "Harness: correct one venue over a range; equal to a clean load.",
           "Two writers: the second refuses."],
    done=["The three harness tests pass in CI.", "`reorg_log` holds the real depth.", "Task CI green."],
    out=["Depth 5,000 at full size (needs the test cluster; list it in follow_ups)."],
)

task(
    id="T07b", phase=7, repo="st", title="Second-database rebuild and switch; backfill guards",
    deps=["T07a", "T04"], gates=[],
    crates="st-indexerd-evm",
    goal="A scripted full rebuild into a second database and a switch, and guards that stop a backfill "
         "from overlapping live.",
    why="A decoder change that touches most of history must not put the live database at risk.",
    read=["ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md section 12"],
    files=["scripts/hood/rebuild_switch.sh (new)", F + "backfill.rs", "scripts/hood/backfill_parallel.sh",
           "docs/architecture/robinhood-v3/10-rebuild-and-switch.md (new)"],
    do=["The runbook and script of design section 12.2. The backfill refuses a range that overlaps the "
        "live checkpoint and a database with a live lease. It reads version 1 and version 2 segments."],
    tests=["Unit tests for the guards."],
    done=["Guards tested.", "Runbook written.", "Task CI green."],
    out=["Running a rebuild."],
)

# ---------------------------------------------------------------- phase 8
task(
    id="T08", phase=8, repo="st", title="Schema and statement additions",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Close the gaps between what the API needs and what the 32 statements return.",
    why="The API port cannot start on incomplete statements.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 5",
          "evidence/phase6/old-schema-dependency-and-query-audit.md section 4.3",
          "04g-query-design-and-mapping.md", "orchestration/decisions.json (D6)"],
    files=[DOCS + "evidence/phase4/queries/queries.py", DOCS + "evidence/phase4/queries/build_04g.py",
           DOCS + "evidence/phase4/schema/build_schema.py", DOCS + "evidence/phase4/validation/",
           M + "0007_launch_time.sql (new)", F + "state.rs", F + "rows.rs"],
    do=[
        "`launch_time` in `token_state` (flows to `token_board`) and in `tokens_by_creator`. Default 0 "
        "means unknown until the next state write; include a one-statement back-fill from `tokens`.",
        "New statement: newest buy and newest sell fee percent of a token.",
        "H2: quote-unit volumes for all six windows; print all six variants.",
        "S1: tie-break by launch position; add the batched read of launch fields and graduation.",
        "M1: bucket size as a parameter.",
        "HO1: exclude the token's curve, the pool manager, hooks and the token's pool contracts.",
        "Add the indexer's own reads to queries.py (registry scans, hash ring, newest rates).",
        "D6: if it says lifetime traders are wanted, propose a design in your status file; do not add a column.",
        "Regenerate 04f and 04g with the existing generators. Run the existing type checks that need no "
        "server; list the ones that need a server in follow_ups.",
    ],
    tests=["Every changed statement passes the type check that can run offline."],
    done=["Each gap in matrix section 5 has a statement or a recorded decision.",
          "The generated documents are regenerated.", "Task CI green for the Rust change."],
    out=["Benchmarks (need the test cluster)."],
)

# ---------------------------------------------------------------- phase 9
task(
    id="T09a", phase=9, repo="st", title="API foundation: new reader, database setting, board, token row, header",
    deps=["T05b", "T08"], gates=[],
    crates="st-indexerd-evm",
    goal="A reader for the new schema and the first routes on it, each behind a per-route switch.",
    why="No reader uses the new schema.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md sections 3, 7, 8",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 2.2, 3.1 to 3.3, 7.2",
          "04g-query-design-and-mapping.md", "04d-logical-data-model.md"],
    files=[RS + "read_v3.rs (new)", RS + "http_server.rs", RS + "bin/evm_api.rs", F + "ch.rs (reuse)"],
    do=[
        "`read_v3.rs`: one place that reads the new schema (`hex()` for fixed bytes, `toString()` for "
        "256-bit values), and one place that converts raw to display with decimals from `token_meta` and "
        "`quote_assets`. A missing decimals value renders the field as null, never zero.",
        "Settings: `ST_EVM_API_DB_V3` (database name) and `ST_EVM_API_V3_ROUTES` (comma list of routes "
        "served from the new schema). Default: none, so behaviour is unchanged until switched.",
        "Routes: `/pulse`, `/tokens/{t}`, `/overview` including the six windows. Statements B1, B2, T1, "
        "T2, H2, QR1. Keep every JSON field name. Follow the field mapping in the audit, sections 3.1 to 3.3.",
        "Caches: token identity for life; metadata and rates short.",
    ],
    tests=["Contract tests: the JSON shape of each route equals the old shape (field names and types).",
           "Unit tests for raw-to-display conversion including missing decimals."],
    done=["The three routes answer from the new database when switched, and from the old when not.",
          "Shapes equal (tests).", "Task CI green."],
    out=["Removing old code (T12c)."],
)

task(
    id="T09b", phase=9, repo="st", title="API: tape, candles, marks, status",
    deps=["T09a"], gates=[],
    crates="st-indexerd-evm",
    goal="Move the tape, the chart and the chart marks to the new schema.",
    why="Same as T09a.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 3",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 2.2, 2.3, 2.5, 3.4, 3.8 to 3.10"],
    files=[RS + "read_v3.rs", RS + "http_server.rs", RS + "candles.rs", RS + "tape.rs"],
    do=["Routes: tape (TP1, TP2, TP3, CM1), candles (C1, C2, C3, and C2U behind a new `unit=usd` "
        "parameter), marks (M1 regrouped by kind), status (T1 + K1, new verdict).",
        "Same per-route switch as T09a."],
    tests=["Contract tests per route."],
    done=["Each route answers from the new database when switched.", "Task CI green."],
    out=[],
)

task(
    id="T09c", phase=9, repo="st", title="API: holders, top traders, dev tokens, search, open bundle, early buyers",
    deps=["T09a"], gates=[],
    crates="st-indexerd-evm",
    goal="Move the remaining routes and add the early-buyers route.",
    why="Same as T09a.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 3",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 2.4, 2.5, 3.5 to 3.7, 3.11"],
    files=[RS + "read_v3.rs", RS + "http_server.rs"],
    do=["Routes: holders (HO1, HO2, CM1, T2), top traders (TT1), dev tokens (D1, D2), search (S1, S2), "
        "the open bundle, funding (T1), wallet balances; new route early buyers (EB1, HO2, EB2, CM1).",
        "Remove from the API process: the wanted-set publisher, the in-memory rate refresher, the "
        "view-marker read. Only when every route is switchable."],
    tests=["Contract tests per route."],
    done=["Every route answers from the new database when switched.", "Task CI green."],
    out=[],
)

# ---------------------------------------------------------------- phase 10
task(
    id="T10", phase=10, repo="st", title="Trading path: four statements on the new schema",
    deps=["T06a"], gates=[],
    crates="st-api",
    goal="Make the trading path read tokens, graduation and pools from the new schema, behind a switch.",
    why="It reads the old database by name. Moving it changes live routing, so it must be switchable and tested.",
    read=["ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 4",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 1.4 and 5.3"],
    files=["crates/st-api/src/hood/adapters.rs (36-67, 318-330, 353-379)", "crates/st-api/src/hood/route.rs",
           "crates/st-api/src/hood/trade.rs", "crates/st-config/src/lib.rs"],
    do=["A setting selects old or new statements. Default old.",
        "New statements: T1, P3, P2, P1 with byte parameters; zero address means no curve; zero quote "
        "stays native ETH; refuse when the state row's `as_of_block` is older than a set number of blocks.",
        "A table-driven test over every row of the route table with both `graduated` values. State in the "
        "status file exactly which tokens route differently on the new schema."],
    tests=["The route table test.", "Parsing tests for the new responses."],
    done=["Both paths compile and are tested.", "The behaviour differences are listed.", "Task CI green."],
    out=["Turning the switch on anywhere."],
)

# ---------------------------------------------------------------- phase 11
task(
    id="T11a", phase=11, repo="st", title="Live push from the chain head, built from study S01",
    deps=["T05b", "S01"], gates=["D8_frame_latency_after_commit_ok"],
    crates="st-indexerd-evm",
    goal="Push live frames in the same step as the socket read, with no wait of our own, exactly as study S01 "
         "recommends and as the owner decided.",
    why="The new indexer publishes nothing. The owner requires no added delay at all, the way the Solana registry "
        "works. An earlier brief for this task was wrong in 21 places (S01 section 7); this one defers to S01.",
    read=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/S01-realtime-architecture-solana-and-robinhood.md "
          "(THE SPECIFICATION. Build section 6. Sections 2 and 3 show how Solana and the old indexer do it. Section 7 "
          "lists what not to repeat)",
          "orchestration/decisions.json: D8 (the block starting LIVE PATH DECISIONS: L1 to L4, REQUIREMENTS, COMPLETION RULE) and D3",
          "ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md section 16",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 3.13 and 5.1 (frame shapes, channel)"],
    files=[F + "live.rs (new)", F + "publish.rs (new)", F + "ws.rs", F + "run.rs", F + "config.rs", F + "metrics.rs",
           "modules to reuse or port: S01 section 6.3", "k8s/testing/evm/evm-lane.yaml",
           "docs/architecture/robinhood-v3/11-live-path.md (new: design as built, frame contract changes, how to measure)"],
    do=[
        "Build the design of S01 section 6. Where S01 and anything else disagree, S01 wins, except for the owner "
        "decisions below, which win over S01.",
        "L1. Subscribe to LOGS (and new heads) on the WebSocket in `ST_EVM_FOLD_WSS_URL`. Frames come from these "
        "logs. Stored rows never do.",
        "L2. The owner chose S01 option B, not A. A trade frame is published AT ONCE. If the trader under the "
        "schema's rule is in the log (Pons recipient, or a Flap trader word that is not a known router), send it. "
        "Otherwise send the frame with the trader marked pending (an explicit field; choose the smallest contract "
        "change and document it), fetch the transaction in a spawned task, and publish a trader-update frame keyed "
        "by (block, log index) when it returns. Never put a router address in the trader field. The fetch is the "
        "only round trip allowed near the live path and it must never block or delay any frame.",
        "L3. Card update limit 0. No intentional delay, batching, settle sleep or timer for trades, prices, bars, "
        "stats or cards. A queue may only hold what is waiting on the network.",
        "L4. Holder and cohort figures are published after the ClickHouse commit, from the commit loop's result. "
        "No holder ledger in the live task.",
        "Never wait for ClickHouse: the live task has no dependency on the writer (compile-time separation). It "
        "never changes the fold's state.",
        "Order: frames for one token keep chain order (block, log index). Monotonic `seq`, restart-visible `epoch`.",
        "Reconcile after every committed window (S01 6.6): published but not committed is taken back; committed but "
        "not published is published then. A log flagged removed, a hash mismatch, a socket reconnect and a gap in "
        "received blocks are each handled and each counted. A reconnect must not lose or double a trade.",
        "Token decimals, name, symbol and image for frames: read `token_meta` into memory (S01 4.3, 6.4). A token "
        "with no decimals sends raw amounts with a flag, never a wrong scaled number.",
        "Metrics, all exported: socket message to publish (histogram); frames by kind; pending traders outstanding "
        "and time to resolve; frames taken back; frames published late at reconcile; socket reconnects; gaps.",
        "Write the design-as-built note, including every change to the frame contract so the frontend task can "
        "follow it, and an exact procedure to measure end-to-end latency, reliability and recovery on the test "
        "cluster.",
        "COMPLETION RULE. Your code being merged does not make this feature complete. In your status file set "
        "`not_done` to: 'end-to-end latency, long-run reliability and recovery are not measured; they need a run "
        "on the test cluster (task T11m)'. Do not state any latency you did not measure."],
    tests=["A socket log produces a trade frame with no commit having happened (fake socket, fake Redis).",
           "A pool swap produces an immediate frame with trader pending, then a trader update; a router is never the trader.",
           "Same log twice (reconnect): one frame. Removed log: taken back. Missed log: published at reconcile.",
           "Frames for one token leave in chain order under concurrent arrival.",
           "The live task cannot reach the ClickHouse writer.",
           "No sleep or interval timer exists on the publish path (a test or a grep-based check, explained)."],
    done=["Every item of S01 section 6 is built or listed in `not_done` with the reason.",
          "L1 to L4 and every REQUIREMENT are met, each with a test or a stated reason.",
          "The frame contract changes are documented.",
          "Nothing claims the feature complete or states an unmeasured latency."],
    out=["Frontend changes (task T11c).", "Running anything on a cluster (task T11m)."],
)

task(
    id="T11c", phase=11, repo="fe", title="Frontend: trader pending on live trades, trader update frame",
    deps=["T11a"], gates=[], crates="",
    goal="Show a live trade at once when its trader is pending, and fill the trader in when the update frame arrives.",
    why="Owner decision L2: a missing trader must never block trade visibility, and a router must never be shown.",
    read=["the note `docs/architecture/robinhood-v3/11-live-path.md` on `origin/feat/hood-v3` of solana-terminal "
          "(read with `git -C /home/anand/TrenchersAI/solana-terminal show origin/feat/hood-v3:docs/architecture/robinhood-v3/11-live-path.md`)",
          "orchestration/decisions.json (D8, L2)"],
    files=["src/lib/hood-pulse.ts", "src/lib/terminal-source-hood.ts", "the tape component"],
    do=["Accept a trade frame whose trader is pending: show the row immediately with a neutral placeholder, never an address.",
        "Apply the trader-update frame to the matching row by (block, log index).",
        "A row whose trader never resolves stays visibly unknown.",
        "Do not delay rendering for any reason."],
    tests=["Unit tests: pending then update; update before the row is known; no update ever."],
    done=["PR open into the frontend integration branch."],
    out=[],
)

task(
    id="T11m", phase=11, repo="none", title="Measure the live path on the test cluster: latency, reliability, recovery",
    deps=["T11a"], gates=["APPROVE_live_latency_test_on_test_cluster"], crates="", cluster=True,
    goal="Measured end-to-end latency, long-run reliability and recovery of the live path. Until this exists the "
         "live path is not complete.",
    why="Owner: do not claim completion until the implementation has been tested and its actual end-to-end "
        "latency, reliability and recovery behaviour have been measured.",
    read=["docs/architecture/robinhood-v3/11-live-path.md on origin/feat/hood-v3 (the measuring procedure)",
          "orchestration/decisions.json (D8 and the approval text)"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/T11m-live-path-measurements.md (new)"],
    do=["This needs the new indexer running on the test cluster with Redis and the WebSocket server. You may NOT "
        "deploy. If the approval text does not say the services are already running for you, write the exact "
        "runbook and stop with state `blocked`.",
        "Measure: socket message to Redis publish; publish to a WebSocket client; total from the block's arrival "
        "to the client (state what clock is used; chain timestamps are whole seconds); the QuickNode log stream's "
        "completeness against the committed rows over at least 6 hours (missed, duplicated, out of order); "
        "pending-trader resolve time; behaviour on a forced socket reconnect, an indexer restart, and a replaced "
        "block if one occurs.",
        "Report p50, p95, p99 and the worst case, with counts. No estimates presented as measurements."],
    tests=[], done=["The report holds measured figures for latency, reliability and recovery, with their conditions."],
    out=["Changing code."],
)

task(
    id="T11b", phase=11, repo="fe", title="Frontend: dollar chart, early buyers, unknown states",
    deps=["T09c"], gates=[],
    crates="",
    goal="Use what the new API offers and show unknown values honestly.",
    why="The dollar chart toggle is disabled for this chain; there is no early-buyers tab.",
    read=["04k-product-decisions.md decisions 7 and 8",
          "evidence/phase6/old-schema-dependency-and-query-audit.md section 3 (fe: paths)"],
    files=["src/lib/hood-api.ts", "src/lib/hood-row-adapter.ts", "src/lib/terminal-source.tsx",
           "src/components/terminal/terminal-chart-toolbar.tsx"],
    do=["Enable the dollar and market-cap chart toggles for this chain (`unit=usd`).",
        "An Early Buyers tab on the token page.",
        "Render null cohort and liquidity values as 'unknown', never 0.",
        "Fix the `venue` against `launchpad` field read for polled rows.",
        "Type-check with `pnpm build` only if it runs in CI; do not run heavy builds locally."],
    tests=["Unit tests for the adapter with null fields."],
    done=["PR open into the frontend integration branch with CI green."],
    out=[],
)

# ---------------------------------------------------------------- phase 12
task(
    id="T12a", phase=12, repo="st", title="Reconciliation suite and recount sampler",
    deps=["T09c", "T07a", "T04", "T10", "T11a"], gates=[],
    crates="st-indexerd-evm",
    goal="One script and one low-rate job that check every acceptance criterion of the migration.",
    why="Acceptance must be measured, not asserted.",
    read=["ROBINHOOD_IMPLEMENTATION_ROADMAP.md section 12.1", "CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md section 12"],
    files=["scripts/hood/accept.sh and accept.sql (new)", F + "audit.rs (new, statements K4 and K5)",
           RS + "bin/evm_fold.rs"],
    do=["One SQL check per row of roadmap section 12.1, each printing pass or fail with counts.",
        "The sampler mode: recount a few tokens a minute from `trades` and compare with `token_state`; "
        "a mismatch is a metric and a log line."],
    tests=["Harness: the sampler flags a corrupted state row."],
    done=["Every acceptance row has a check.", "Task CI green."],
    out=["Running it on the test cluster."],
)

task(
    id="T12b", phase=12, repo="none", title="Peak load test on the test cluster",
    deps=["T12a"], gates=["FLAG_test_clickhouse_available", "APPROVE_load_test"],
    crates="",
    goal="Replay the September peak through the live path for days, with reads running, and record the results.",
    why="Live ingestion has been observed for hours only, in a quiet period, with no reads.",
    read=["ROBINHOOD_IMPLEMENTATION_ROADMAP.md section 12.2"],
    files=[DOCS + "07-load-test-results.md (new)"],
    do=["This task needs an operator. Write the exact runbook and stop with state `blocked` unless the "
        "approval text in decisions.json says you may deploy to the test cluster."],
    tests=[], done=["Results document written with measured figures."], out=["Production."],
)

task(
    id="T12c", phase=12, repo="st", title="Retire the old lane",
    deps=["T12b"], gates=["APPROVE_retirement"],
    crates="st-indexerd-evm st-indexer",
    goal="Remove the old indexer, the old read code, the old migrations and their pins, in one change.",
    why="Last step. Not reversible.",
    read=["ROBINHOOD_IMPLEMENTATION_ROADMAP.md section 12.4",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 5.6, 6.3"],
    files=["see roadmap section 12.4"],
    do=["Exactly the list in roadmap section 12.4, including the pins in "
        "`crates/st-indexer/src/persistence/clickhouse.rs` and the CI workflow."],
    tests=["The workspace still builds and tests pass."], done=["Task CI green for the whole workspace."],
    out=["Dropping any database."],
)


# ---------------------------------------------------------------- remediation after review 1
REVIEW1 = "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2026-11-24-merged-tasks.md"
CHK = """After you open the pull request, the workflow `hood-fold-clickhouse` (check name `fold against clickhouse 25.3`) runs on it against a real ClickHouse. This task is an exception to 'do not wait for CI': poll `gh pr checks <url>` (sleep 60 between polls) until that check finishes, read its log with `gh run view <id> --log-failed` if it fails, fix, push, and repeat. Do not weaken, skip or delete a failing test."""

task(
    id="R01", phase=13, repo="st", title="F01: Flap launch registered as a plain v2 pool token",
    deps=[], gates=[], crates="st-indexerd-evm",
    goal="A launchpad launch must win over a first-pool registration made earlier in the same transaction.",
    why="Review finding F01 (critical). A Flap creation transaction emits the v2 factory's PairCreated before "
        "the Portal's TokenCreated and TokenQuoteSet. The fold registers the token as a first-pool `uniswap-v2` "
        "token, then skips the Flap launch because the token is already known. The row is wrong for good.",
    read=[REVIEW1 + " (F01, F17, section 4)", "crates/st-indexerd-evm/tests/fixtures/flap_tax.json (logs 0xe, 0xf, 0x13)",
          "crates/st-indexerd-evm/tests/fold_clickhouse.rs line 758"],
    files=[F + "fold.rs (2407-2437 on_v2_pair_created, 2220-2259 Flap launch, 1903-1904 known_token, 320-323 and "
           "2260-2265 main market)", "crates/st-indexerd-evm/tests/fold_clickhouse.rs"],
    do=["First reproduce by reading: trace the three logs of the fixture through decode_log and state the root "
        "cause in your status file with file and line.",
        "Smallest correct fix. Preferred: when a launchpad launch event arrives for a token that was registered as "
        "a first-pool token EARLIER IN THE SAME TRANSACTION, the launch replaces that registration (tokens row, "
        "launch event, state, main market). Alternative: defer first-pool registration to the end of the "
        "transaction. Choose one, say why. The pool row itself must still be written.",
        "Check the same ordering for Pons V2 and for v3 and v4 pool creation inside a launch transaction. Report "
        "what you find even if no change is needed.",
        "F17: make the boot rule for a Flap token's main market equal the running rule, so state does not depend "
        "on restarts.",
        "Regression tests using the ACTUAL event order from the fixture: a unit test in fold.rs, and the existing "
        "harness assertion at fold_clickhouse.rs:758 must pass unchanged.",
        "A retry must stay idempotent: a window folded twice gives the same tokens row and one launch event.",
        CHK],
    tests=["Unit test from flap_tax.json order: launchpad = flap, launch_kind = curve launch, a launch event exists.",
           "Unit test: restart before graduation gives the same main market as no restart."],
    done=["The fixture's Flap tokens are registered with launchpad `flap` and a launch event (unit test).",
          "`the_recorded_windows_fold_into_every_kind_of_row` passes line 758 in the ClickHouse workflow on your PR. "
          "If it then fails on a LATER line, report exactly which, fix it if it is in your scope, else list it.",
          "No existing test was weakened or deleted."],
    out=["Historic pool naming (F03).", "Any other finding."],
)

task(
    id="R02", phase=13, repo="st", title="F04/F05: metadata worker terminal-state handling",
    deps=[], gates=[], crates="st-indexerd-evm",
    goal="A temporary RPC error, a lagging node or an incomplete answer must never mark a token's metadata "
         "permanently unknown.",
    why="Review findings F04, F05 (high), F12 (medium). Today the last failed try is stored as "
        "`decimals_known = 0, complete = 1`, identical to 'the contract has no decimals', and is never selected again.",
    read=[REVIEW1 + " (F04, F05, F11, F12, F29, F30)"],
    files=[F + "enrich.rs (305-316, 775-803, 1115-1134, 1184-1270, 1326-1348)",
           RS + "http_rpc.rs (796-804)", M + "a new numbered migration if you add a column", F + "rows.rs"],
    do=["Classify every outcome of every call explicitly: ANSWERED (a usable value), ABSENT (the contract "
        "provably does not implement it: a revert, or an empty answer when code exists at the address and the "
        "node head is at or past the launch block), RETRYABLE (transport error, 5xx, timeout, rate limit, node "
        "internal or state error, empty answer from a node that may be behind, missing historic state).",
        "Only ANSWERED and ABSENT may produce a terminal row. RETRYABLE never does.",
        "Bounded retry: store an attempt count and a next-try time (new columns in a new migration, or a separate "
        "small table; say which and why). Back off (for example 1 min doubling to 24 h). After a stated maximum "
        "the row is marked `gave_up`, which is a distinct, queryable state that a later pass or an operator can "
        "select again. It is not the same as ABSENT.",
        "Before trusting an empty `0x` answer: require the node head at or past the token's launch block and a "
        "non-empty `eth_getCode`.",
        "F12: do not make curve-reserve calls while the fold checkpoint is far behind the node head (a replay); defer.",
        "F29: refuse a decimals word or reserve word with non-zero upper bytes (treat as ABSENT with a counter).",
        "Metrics for each state.",
        "Do not rewrite the worker. Smallest change that makes the states explicit."],
    tests=["Mock node returns 5xx then answers: the token ends ANSWERED, never unknown.",
           "Mock node returns `0x` while its head is below the launch block: deferred, not terminal.",
           "Contract with code that reverts on decimals(): terminal ABSENT.",
           "Retry bound reached: state `gave_up`, selectable again.",
           "Existing enrich tests still pass."],
    done=["No code path writes a terminal row after a RETRYABLE outcome (tests).",
          "`gave_up` rows are distinguishable from ABSENT in the table.",
          "The ClickHouse workflow on your PR is not made worse by your change (compare with the base)."],
    out=["Scan cost of the worker's queries (F11): note it in follow_ups."],
)

task(
    id="R03", phase=13, repo="st", title="F07/F08: make the ClickHouse tests prove what they claim",
    deps=["R01"], gates=[], crates="st-indexerd-evm",
    goal="The retry and recovery tests must detect physical duplicate rows, and the rows test must run to its end.",
    why="Review findings F07, F08 (medium), F26. The kill test reads replacing and aggregating tables with FINAL, "
        "so a physically duplicated row is invisible and the de-duplication window of migration 0002 is unproven. "
        "The rows test has never run past line 758.",
    read=[REVIEW1 + " (F07, F08, F24, F26, section 7)"],
    files=["crates/st-indexerd-evm/tests/fold_clickhouse.rs (355-414, 449-460, 758-826)", F + "ch.rs (85-106, 234)"],
    do=["For every table the fold writes, add a PHYSICAL comparison between a clean single write and a "
        "killed-then-retried write: raw `count()` with NO `FINAL` (and `count()` from `system.parts` rows is not "
        "enough: count rows). Tables: the six of defect D1 (`ingest_log`, `tokens`, `pools`, `token_state`, "
        "`quote_prices_1m`, `reorg_log`), `cohort_members`, `trades`, `token_events`, `balances`, the raw tables, "
        "and the three view targets.",
        "Prove the mechanism, not the outcome: add a test that sends the same INSERT twice with the same token and "
        "asserts the physical row count did not change, per table; and a control that a DIFFERENT token does add rows.",
        "If a table fails the physical check, that is a real defect. Do not hide it. If the fix is a missing "
        "de-duplication setting, add it in a new migration and in build_schema.py (F19 `cohort_members`). "
        "Anything larger: leave the test failing-but-marked with a clear name and report it.",
        "Compare peg rows exactly, not as a subset; if that exposes F24, report it (fix only if small).",
        "Add an 'after send' fault mode (the server stored the insert, the client saw an error) and a double-kill case.",
        "Run the rows test to its end. Every assertion after line 758 must be read green in the workflow, or its "
        "failure reported with the cause.",
        CHK],
    tests=["The tests above are the deliverable."],
    done=["A deliberately duplicated row in any written table makes the kill test fail (show this once by a "
          "temporary local experiment described in your status file, or by a dedicated negative test).",
          "The same-token double insert test passes for every written table in the ClickHouse workflow.",
          "The rows test reaches its last assertion in the workflow run; URL in the status file."],
    out=["Rewriting the fold."],
)

task(
    id="R04", phase=13, repo="st", title="F02: the real ClickHouse job must gate; why did all runs fail",
    deps=[], gates=[], crates="",
    goal="Explain every failed run of the ClickHouse workflow, make the workflow reliable, and make it impossible "
         "to read the branch as green without it.",
    why="Review finding F02 (high). The only job that tests against a real ClickHouse failed on all 4 runs and "
        "gated no merge.",
    read=[REVIEW1 + " (F02, section 2)", ".github/workflows/hood-fold-clickhouse.yml",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/run.py (function integ_build)"],
    files=[".github/workflows/hood-fold-clickhouse.yml", "docs/architecture/robinhood-v3/ (a short CI note)"],
    do=["Investigate runs 45444926209, 45445070629, 45452214613, 45452449058 and any later ones with "
        "`gh run view <id> --log`. For EACH run classify: workflow or configuration failure (service container, "
        "cache, timeout, setup), or real code or test failure. Table in your status file and in the note.",
        "Make the workflow trustworthy: it must run on every push to `feat/hood-v3` and on every pull request "
        "into it; it must fail (not skip, not pass) when the tests cannot run or when zero tests ran; print the "
        "count of tests run and assert it is at least the expected number; a sensible timeout.",
        "The master script already treats this workflow as part of green from now on (a branch is green only when "
        "Task CI AND this workflow succeeded on the same commit). Read `integ_build` and report any hole you see. "
        "Do not edit run.py.",
        "Do NOT change repository settings or branch protection. Write the exact `gh api` call that would make the "
        "check required on `feat/hood-v3` into the note, for the owner to run.",
        "Do not touch the tests' content (R01 and R03 own that)."],
    tests=["A run with the test filter deliberately matching nothing fails (describe how you verified, on your PR)."],
    done=["Every past run is classified with evidence.",
          "The workflow fails when no ClickHouse test ran.",
          "The note with the required-check command exists."],
    out=["Fixing the failing test itself (R01)."],
)

task(
    id="R05", phase=13, repo="none", title="F03: investigate historic pool naming (report only)",
    deps=[], gates=[], crates="",
    goal="Establish exactly what is missing to name historic pools correctly, whether it can be recovered, and "
         "what must be archived from now on. No repair.",
    why="Review finding F03 (high). Pools folded from the archive are named by the hook only: historic Pools "
        "Instant pools become `uniswap`, Long.xyz pools `doppler`. The owner has decided that archival will "
        "preserve all logs, full calldata and the transaction and block metadata needed for decoding. New "
        "archival coverage does not repair history; historic recovery is a separate workstream.",
    read=[REVIEW1 + " (F03)", "/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase6/raw-archive-provenance-and-infra.md",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_RAW_ARCHIVE_AND_REPLAY_DESIGN.md",
          "code (read only) at /home/anand/TrenchersAI/st-wt-hood-integ or via `git -C /home/anand/TrenchersAI/solana-terminal show origin/feat/hood-v3:<path>`: "
          "crates/st-evm-core/src/launchpads.rs (classify_v4_launch), crates/st-indexerd-evm/src/foldv3/fold.rs 270-298, 2107-2125"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/F03-historic-pool-naming.md (new report)"],
    do=["List exactly which inputs `classify_v4_launch` uses, and for each: is it in the version 1 archive "
        "(transactions have `to`? logs outside the selection? calldata?). Verify against the archive schema in the "
        "evidence file, not from memory.",
        "Quantify with read-only public RPC calls (`https://rpc.mainnet.chain.robinhood.com`, send a generic "
        "User-Agent, stay under 10 calls a second, at most a few thousand calls): sample pool-creation "
        "transactions per launchpad and show what the hook-only rule gives against the full rule.",
        "Recovery options for history, each with what it needs, its cost in calls or data, and its risk: "
        "(a) fetch only the creating transaction and receipt of every v4 pool by RPC (about 1.17 million pools: "
        "state the call count); (b) a naming pass from data already in the archive, if any combination suffices; "
        "(c) re-download history with wider content; (d) derive from the old `pulse_evm` database where it overlaps.",
        "State what the going-forward archive must contain so this never recurs.",
        "Recommend one recovery approach. Do NOT implement it, do not write any code, do not touch any cluster."],
    tests=[],
    done=["The report answers: what is missing, can it be recovered and how, what to archive from now on, and a "
          "recommended recovery approach with its cost.", "Every number is measured (say how) or labelled an estimate."],
    out=["Any repair. Any code change."],
)

task(
    id="RV2", phase=13, repo="none", title="Fresh independent test report after the fixes",
    deps=["R01", "R02", "R03", "R04"], gates=[], crates="",
    goal="An independent verdict on whether `feat/hood-v3` now passes the mandatory real-ClickHouse checks and is "
         "ready for full integration testing.",
    why="The owner requires a fresh independent report after the fixes. You did not write any of this code.",
    read=[REVIEW1, "orchestration/briefs/R01.md to R04.md and orchestration/status/R0*.json (claims to verify, not evidence)"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2-after-fixes.md (new)"],
    do=["You are a REVIEWER. The shared rules about opening a pull request do not apply to you. You are READ ONLY "
        "on code: no edits, no commits, no pushes, no PR comments. The only files you write are your report and "
        "your status file.",
        "Make your own detached checkout: `git -C /home/anand/TrenchersAI/solana-terminal fetch origin feat/hood-v3` "
        "then `git -C /home/anand/TrenchersAI/solana-terminal worktree add --detach /home/anand/TrenchersAI/st-wt-hood-review2 origin/feat/hood-v3` "
        "(if it exists, `git -C <it> checkout --detach origin/feat/hood-v3`). Record the commit.",
        "Wait for the workflow `hood-fold-clickhouse` on that exact commit to complete "
        "(`gh run list --repo TrenchersAI/solana-terminal --workflow hood-fold-clickhouse.yml --commit <sha>`; "
        "poll with sleep 60, up to 40 minutes). Read its full log. Report: tests run, passed, failed, skipped, by name. "
        "Also the Task CI result on `ci/hood-integ` for the same commit.",
        "For F01, F02, F04, F05, F07, F08: read the fix yourself and say fixed, partly fixed or not fixed, with file "
        "and line. Check that no test was weakened, skipped or deleted (diff the test files against commit ba3a4ce14d).",
        "Re-check every other critical, high and medium finding of review 1: still open, fixed in passing, or changed.",
        "Review what merged after review 1 that it did not cover (T09a, T09b, T09c, T07a if merged) at the level of: "
        "does any of it break the ClickHouse checks or contradict a fix.",
        "Verdict: ready or not ready for full integration testing, with the exact remaining blockers."],
    tests=[],
    done=["The report states the commit, the ClickHouse workflow result on that commit with test names, the status "
          "of each blocker, and a clear verdict.",
          "Status file `ci` field holds the ClickHouse workflow conclusion on that commit."],
    out=["Fixing anything."],
)

task(
    id="Q01", phase=13, repo="none", title="Run every new-schema statement on the real test ClickHouse",
    deps=[], gates=["FLAG_test_clickhouse_available"], crates="", cluster=True,
    goal="Prove that the SQL the new API, the trading path and the workers will run actually runs on a real "
         "server with the full chain loaded, and measure it.",
    why="Review findings F10 and F11: no trading-path, enrichment or read-API statement has ever run on a server. "
        "The owner wants to know the reads work.",
    read=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2026-11-24-merged-tasks.md (F10, F11)",
          "orchestration/decisions.json (PLAN_test_database)",
          "05-ft1-test-results.md sections 15 and 16 (the earlier benchmark and how keys were chosen)",
          "evidence/phase4/queries/queries.py and evidence/phase4/ft1-tests/bench_reads.py"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/Q01-statements-on-real-clickhouse.md (new report)",
           "/home/anand/TrenchersAI/architect/robinhood-schema-design/evidence/phase6/q01/ (raw outputs)"],
    do=["CLUSTER ACCESS, narrow exception to the shared rules. `KUBECONFIG` is already set for you. You may run ONLY "
        "`kubectl -n ft-1 exec clickhouse-evm-0 -- clickhouse-client ...` (the TESTING cluster). No other kubectl "
        "verb, no other namespace, no scaling, no deploy, no az. Never the production context.",
        "The server is small (4 vCPU, shared). Every query you run carries `max_execution_time = 60` and "
        "`max_memory_usage = 3000000000`. One query at a time. Run `EXPLAIN ESTIMATE` first for anything that could "
        "scan a whole large table. Never `OPTIMIZE`.",
        "NEVER touch database `pulse_evm` except to SELECT from it. Never DROP, TRUNCATE or DELETE anything in any "
        "database. The only writes allowed: applying the migrations below to database `robinhood`.",
        "Step 1. Read the migrations on the integration branch without a checkout: "
        "`git -C /home/anand/TrenchersAI/solana-terminal fetch origin feat/hood-v3` then "
        "`git -C /home/anand/TrenchersAI/solana-terminal show origin/feat/hood-v3:migrations/clickhouse-robinhood/<file>`. "
        "Record the commit. List which of 0002 and later are not yet applied on the server (compare "
        "`system.columns` and table settings). Apply the missing ones in order to `robinhood`. If one is a heavy "
        "back-fill, run `EXPLAIN ESTIMATE` and report before running it; skip it if it would read more than "
        "5 billion rows and say so. Record every statement and its result.",
        "Step 2. Collect every statement the new code runs: the current `queries.py`; the SQL in "
        "`crates/st-indexerd-evm/src/read_v3.rs`; `crates/st-api/src/hood/robinhood_directory.rs`; the enrichment "
        "worker's SELECTs in `foldv3/enrich.rs`; the fold's boot reads. Read them with `git show origin/feat/hood-v3:<path>`.",
        "Step 3. Run each exactly as written, with real parameters, for four tokens chosen by trade count: median, "
        "99th percentile, 99.9th percentile, busiest (as in 05 section 15). Record per run: ok or the error text, "
        "rows read, bytes read, parts and marks selected, time (from `system.query_log` after `SYSTEM FLUSH LOGS`), "
        "rows returned. Warm and cold where it matters.",
        "Step 4. Sanity of results, not just success: for 20 sampled tokens check that header state agrees with a "
        "recount from `trades`; that the tape's newest rows are in chain order; that bars sum to trade counts.",
        "Step 5. Comparison with the old lane, read only: find the block range `pulse_evm.trades` covers; on the "
        "overlap with `robinhood.trades` report key parity (token, block, log index) and list the kinds of "
        "difference. The existing `robinhood` data is known stale in some fields (Flap tokens, trader on routed "
        "trades, v4 price, cohorts, liquidity): label those as expected, do not report them as new bugs.",
        "Write the report: a table of every statement with pass or fail and its cost; every failure with the exact "
        "error and the file and line of the statement; anything slow (over 100 ms warm) or that reads a whole "
        "large table."],
    tests=[],
    done=["Every statement was run on the server, or is listed as not run with the reason.",
          "Every failure has the exact error, the source file and line, and a proposed fix.",
          "No database other than `robinhood` was written to. Nothing was dropped."],
    out=["Fixing code. Rebuilding the database. Starting any service."],
)

task(
    id="S01", phase=13, repo="none", title="Study: real-time data in the Solana indexer and the existing Robinhood indexer",
    deps=[], gates=[], crates="",
    goal="Describe exactly how the Solana indexer and the existing Robinhood indexer (branch `robinhood`) deliver "
         "real-time data, and say how the new Robinhood indexer (`evm-fold`) must do it so that it adds no latency.",
    why="Owner, 2026-11-25: 'we don't want any delay, not even any ms. Check how the Solana indexer does this: we have "
        "a token registry inside the Solana indexer that stores and creates the card and sends real-time data. This is "
        "how the Robinhood indexer was written. There is no meaning in adding unnecessary latency.' The new indexer "
        "publishes nothing today, and its first publisher brief pushed after the database commit, which is wrong.",
    read=["orchestration/decisions.json (D8)", "04c-data-ownership-and-lifecycle.md sections 5.1, 5.4",
          "evidence/phase4/robinhood-indexer-code-audit.md",
          "evidence/phase6/old-schema-dependency-and-query-audit.md sections 3.13, 5.1",
          "evidence/phase3/data-ownership-code-trace.md and evidence/phase3/boards-lab-flags-code-trace.md (earlier traces of the Solana registry: verify, do not trust)"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/S01-realtime-architecture-solana-and-robinhood.md (new report)"],
    do=["READ ONLY. No code change, no branch, no pull request. Never checkout, pull or edit `/home/anand/TrenchersAI/solana-terminal`. "
        "Read with `git -C /home/anand/TrenchersAI/solana-terminal fetch origin main robinhood feat/hood-v3`, then "
        "`git -C ... show origin/<ref>:<path>` and `git -C ... grep -n <pattern> origin/<ref> -- <paths>`. "
        "Solana = `origin/main`. Existing Robinhood indexer = `origin/robinhood`. New indexer = `origin/feat/hood-v3`.",
        "PART 1, Solana (`crates/st-indexer` and what it calls). Trace one trade from the stream frame to the "
        "browser: where frames arrive and at which commitment (processed or confirmed), where the token registry "
        "lives, what a registry card holds, how a card is created and updated per trade, where the WebSocket frame "
        "is built and published (Redis channel or direct), what waits for what, and where ClickHouse is written "
        "relative to the publish. Is anything published BEFORE the durable write? What happens on a dropped slot or "
        "a fork? How is a card rebuilt after a restart? Every claim with file and line.",
        "PART 2, existing Robinhood indexer (`crates/st-indexerd-evm` on `origin/robinhood`, outside `foldv3`): the "
        "same trace. The registry (`registry.rs`), the socket task and its fast path, `vitals.rs`, `board_cards.rs`, "
        "`publisher.rs`, `tape.rs`. What is published at the head and what after the walk at depth 8? Where does a "
        "frame get decimals, rates and cohort flags? Which delays are written in the code (constants, comments)? "
        "What are its known flaws?",
        "PART 3, the new indexer (`foldv3` on `origin/feat/hood-v3`): what exists (the registry in fold.rs, state, "
        "the head socket in ws.rs and headsig.rs), what is published (nothing?), and what its in-memory registry "
        "already holds that a card needs.",
        "PART 4, comparison table of Solana, old Robinhood and new Robinhood for: source of live events, commitment "
        "or depth at publish, where the card lives, who builds frames, what the publish waits for, added delay "
        "(code constants, labelled as constants not measurements), behaviour when a block is replaced, restart.",
        "PART 5, recommendation for `evm-fold`: the smallest design that matches how Solana and the old Robinhood "
        "indexer deliver real-time data and adds no waiting of its own, while the durable write stays the only "
        "source of stored rows. Say precisely which existing modules to reuse or port, where the card lives, what "
        "triggers a publish, how a frame is corrected when a head block is replaced, and what must NOT be done. "
        "List every place where the current brief `orchestration/briefs/T11a.md` is wrong or incomplete.",
        "No invented latency numbers."],
    tests=[],
    done=["The report traces a trade end to end in both existing systems with file and line.",
          "The comparison table and a concrete recommendation for evm-fold exist.",
          "Every difference from the current T11a brief is listed."],
    out=["Any code change."],
)

task(
    id="TR1", phase=13, repo="none", title="Triage every open item; update the roadmap; nothing may be lost",
    deps=[], gates=[], crates="",
    goal="Review every open item reported by any agent or review, categorise each one, remove duplicates without "
         "losing references, and bring the roadmap up to date with every task and decision.",
    why="Owner, 2026-11-25: 'no task, bug, decision or follow-up should get lost between agents or development "
        "phases.' About 290 items sit in separate status files and two review reports. Nobody has triaged them.",
    read=["/home/anand/TrenchersAI/architect/robinhood-schema-design/PROGRESS.md (the collected open items; regenerated every 2 minutes, so read the source files too)",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/status/*.json and *.old (every agent's not_done, follow_ups, found)",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/*.md (review 1 with its 37 findings, the pool-naming report, any report that exists when you start: Q01, S01, RV2, T06e)",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/decisions.json", "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/plan.json and briefs/",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_IMPLEMENTATION_ROADMAP.md, ROBINHOOD_END_TO_END_ARCHITECTURE_AUDIT.md (defects D1 to D13), "
          "ROBINHOOD_SCHEMA_MIGRATION_MATRIX.md section 5, CLICKHOUSE_SCHEMA_ENGINEERING_PLAYBOOK.md section 20"],
    files=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/TRIAGE-open-items.md (new)", "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/triage.json (new, machine readable)",
           "/home/anand/TrenchersAI/architect/robinhood-schema-design/ROBINHOOD_IMPLEMENTATION_ROADMAP.md (update)", "/home/anand/TrenchersAI/architect/robinhood-schema-design/README.md (index only)"],
    do=["DO NOT MODIFY APPLICATION CODE. No branch, no commit, no pull request, no cluster. You write only the four "
        "files listed. Read code only to check whether an item is already fixed: "
        "`git -C /home/anand/TrenchersAI/solana-terminal fetch origin feat/hood-v3` then `git -C ... show origin/feat/hood-v3:<path>` "
        "and `git -C ... grep -n <pattern> origin/feat/hood-v3 -- <path>`. Record the commit you checked against.",
        "Collect EVERY open item from: each status file (current and .old) fields not_done, follow_ups, found, "
        "blocked_on; every finding of every review report; the audit's D1 to D13 and its gap lists; the migration "
        "matrix section 5; the roadmap's 'missing work' and risks; the playbook's section 20.1. Count them and "
        "state the count per source. Nothing may be dropped silently: the totals must reconcile at the end "
        "(items in = items in the four categories + duplicates merged).",
        "Merge duplicates into one entry that keeps ALL source references (task id, file, finding id).",
        "Put each merged entry in exactly one category: "
        "1 ALREADY FIXED (cite the commit or pull request and the file and line that prove it; if you cannot prove "
        "it, it is not fixed); 2 REQUIRES A NEW TASK (give a title, the files, what done means, what it depends on, "
        "and a severity: blocker for integration testing, before production, or later); 3 REQUIRES THE OWNER'S "
        "DECISION (state the question in one sentence, the options, and your recommendation); 4 ACCEPTED AS IS "
        "(with the reason, and what would change that).",
        "Group the 'requires a new task' entries into a small number of sensible tasks (not one task per item), "
        "each sized for one agent session, with dependencies on existing task ids.",
        "Write `orchestration/triage.json`: {\"checked_commit\": ..., \"counts\": {...}, \"items\": [{\"id\": \"TI-001\", "
        "\"category\": 1|2|3|4, \"title\": ..., \"severity\": ..., \"refs\": [...], \"evidence_or_reason\": ..., "
        "\"proposed_task\": \"N-xx\" or \"\"}], \"proposed_tasks\": [{\"id\": \"N-01\", \"title\": ..., \"repo\": \"st|fe|none\", "
        "\"deps\": [...], \"gates\": [...], \"files\": [...], \"do\": [...], \"done\": [...], \"severity\": ...}], "
        "\"decisions_needed\": [{\"id\": \"DN-01\", \"question\": ..., \"options\": [...], \"recommendation\": ..., \"blocks\": [...]}]}.",
        "Write `review/TRIAGE-open-items.md` for a person: the counts, the four tables, the proposed tasks in order, "
        "the decisions needed, and the reconciliation of totals. Plain short sentences, tables, no em-dashes.",
        "Update `ROBINHOOD_IMPLEMENTATION_ROADMAP.md`: do not delete its history. Add a dated section 'State and "
        "changes since 2026-11-24' with: every task that exists now (the original 23, FIX1, R01 to R05, RV2, Q01, "
        "S01, TR1) and its state from `orchestration/state.json`; every decision made (D1, D2, D3, D8, the test "
        "database plan) and every decision still open; the corrections to the original plan (thirteen phases not "
        "twelve; live push from the head; daily export of 1,000,000-block folders; public RPC in testing; the "
        "ClickHouse job as part of green); your proposed new tasks; future dependencies in order up to production. "
        "Mark anything in the older text that is now wrong with a short dated note beside it.",
        "Say what you could not verify."],
    tests=[],
    done=["Every collected item is in exactly one category or merged into one; the totals reconcile and are shown.",
          "Every 'already fixed' entry cites proof.", "triage.json is valid JSON in the stated shape.",
          "The roadmap has the dated section with every task, decision and future dependency.",
          "No application code, branch or cluster was touched."],
    out=["Fixing anything. Creating the new tasks' briefs (the master does that from triage.json)."],
)

# ---------------------------------------------------------------- all remaining review findings, four parallel tasks
REVIEW2 = "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/REVIEW-2-after-fixes.md"
XREAD = [REVIEW1 + " (the finding rows named below: file, line, failure scenario, required fix)",
         REVIEW2 + " (sections 5 and 7: what is still open and what is new)",
         "/home/anand/TrenchersAI/architect/robinhood-schema-design/GOAL.md"]
XRULE = ("Fix each finding with the smallest correct change and a test that fails without it. Line numbers in the "
         "reviews are from older commits: find the code by content. Stay inside your file group; another agent is "
         "fixing the other groups at the same time, so do not touch their files unless a finding forces it, and say "
         "so. A finding you cannot fix small goes to `not_done` with the reason. Do not weaken or delete a test.")

task(
    id="X01", phase=13, repo="st", title="Review findings in the fold core: F14, F15, F16, F18, F06, F23, F25, F22",
    deps=[], gates=[], crates="st-indexerd-evm",
    goal="Close the open review findings that live in the fold's decode, state, pricing and window code.",
    why="The owner wants every fixable finding fixed before the database is rebuilt, because these change what is written.",
    read=XREAD,
    files=[F + "fold.rs", F + "cohorts.rs", F + "quotes.rs", F + "window.rs", F + "run.rs (only the error loop and the rate seed)"],
    do=[XRULE,
        "F14: add each token's registered v2 pair and v3 pool addresses (and the v4 PoolManager already there) to the "
        "never-a-holder, never-an-insider list. Raise the cohort detector version.",
        "F16: classify the relay contract named in the finding from real transactions on the public RPC "
        "(`https://rpc.mainnet.chain.robinhood.com`, generic User-Agent); add it to the router list if it is one; raise "
        "`ROUTER_LIST_VERSION`. Add a counter for 'recipient is the transaction `to` and is not the sender'.",
        "F18: raise `DECODER_VERSION` (the Flap fix and these fixes change output) and add a guard test that ties it to "
        "a hash or snapshot of decoder output for the fixtures, so it cannot be forgotten again.",
        "F15: put the window END in the insert token (or record the planned window before the first insert).",
        "F06, F23, F25: seed each rate series only from rows strictly before the first block of the window being "
        "folded, bound the boot read by time, and seed `swap_closed` as well as `last_closed`.",
        "F22: on repeated connection errors to ClickHouse keep retrying slowly instead of stopping for good; keep the "
        "stop for non-connection errors.",
        CHK],
    tests=["One test per finding, as its row in review 1 asks."],
    done=["Each finding above is fixed with a test, or listed in `not_done` with the reason.",
          "The ClickHouse workflow passes on your pull request."],
    out=["Historic pool naming (F03). The live task (T11a owns live.rs, publish.rs, ws.rs)."],
)

task(
    id="X02", phase=13, repo="st", title="Review findings in schema, migrations and the test harness: F09, F19 leftovers, F20, F21, F26, F27, F28, F30 (table setting), F37",
    deps=[], gates=[], crates="st-indexerd-evm",
    goal="Close the open review findings in the migrations, the row tests, the harness and the metrics.",
    why="Same as X01.",
    read=XREAD,
    files=[M + "(a new numbered migration; never edit an applied one)", F + "rows.rs (tests)", F + "ch.rs (fault hook)",
           F + "metrics.rs", "crates/st-indexerd-evm/tests/fold_clickhouse.rs", "k8s/testing/evm/evm-lane.yaml",
           DOCS + "evidence/phase4/schema/build_schema.py"],
    do=[XRULE,
        "F09: remove the 14-day TTL from `ingest_log` (new migration and the generator).",
        "F30 (table part): give `token_meta` its de-duplication window; extend harness test 1 so EVERY table any "
        "code writes is checked, by reading the list from the code, not by hand.",
        "F20: the column-list test reads every file of the migrations directory and checks names, order and types.",
        "F21: guard the launch-time back-fill of migration 0007 so it runs once (a marker or a condition), in a new "
        "migration or in `migrate.sh`; do not edit 0007.",
        "F26: compile the fault hook only for tests (a cargo feature or cfg), so it is not in the production binary; "
        "the harness must still be able to use it.",
        "F27, F28: add `cohort_members` to the rows metric; add fetch-error series; serve fold metrics in replay and "
        "backfill modes; add the scrape annotations to the enrich pod.",
        "F37: a large-insert test in the harness (a window with many thousands of rows) that checks the insert token "
        "still drops a retry.",
        CHK],
    tests=["As listed."],
    done=["Each finding above is fixed with a test, or listed in `not_done` with the reason.",
          "The ClickHouse workflow passes on your pull request."],
    out=["The fold's decode logic (X01). The enrichment worker's logic (X03)."],
)

task(
    id="X03", phase=13, repo="st", title="Review findings in the enrichment worker and quote assets: F05 gap, F11, F30 (worker points), F31, F32",
    deps=[], gates=[], crates="st-indexerd-evm",
    goal="Close the open review findings in the metadata worker and the quote-asset list.",
    why="Same as X01.",
    read=XREAD,
    files=[F + "enrich.rs", RS + "http_rpc.rs", RS + "verified_quotes.rs", F + "quotes.rs (only the usd_method reading)",
           "crates/st-indexerd-evm/tests/fold_clickhouse.rs (enrichment tests only)"],
    do=[XRULE,
        "F05 remaining gap: an empty answer is trusted only if the SAME response path proves the node has the block "
        "(ask head and code in one batch request, or pin the call to a block number at or after the launch).",
        "F11: run every `ChStore` statement in the harness (`pending_curves`, `pending_images`, `curve_state` and the "
        "rest). Replace the repeated full scans: select keys first, then rows by key; no `NOT IN (SELECT ...)` over "
        "the whole table on every pass; lengthen the idle pass.",
        "F30 worker points: require complete fee data before storing a virtual reserve as known; a deferral limit for "
        "a token with no state row; an undecodable socials answer is retryable, not a permanent empty list; state "
        "'one replica' as an invariant and refuse to start a second worker.",
        "F31: honour `usd_method` from the verified list when pricing, or remove the column from the seed and the "
        "list; choose the smaller change and say which.",
        "F32: a later seed can remove an asset; a test that every address in the list parses and that WETH and USDG "
        "come from the list, not from a second set of constants.",
        CHK],
    tests=["As listed."],
    done=["Each finding above is fixed with a test, or listed in `not_done` with the reason.",
          "The ClickHouse workflow passes on your pull request."],
    out=["The fold's decode logic (X01). Migrations other than one you need (coordinate by using the next free number at merge time)."],
)

task(
    id="X04", phase=13, repo="st", title="Review findings in the trading path: F10, F13",
    deps=[], gates=[], crates="st-api st-indexerd-evm",
    goal="Prove the trading path's new-schema statements on a real server and close the stale-state hole.",
    why="Same as X01. No trading-path statement had run on a server when review 2 was written.",
    read=XREAD + ["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/Q01-statements-on-real-clickhouse.md "
                  "if it exists when you start (results of running these statements on the full database)"],
    files=["crates/st-api/src/hood/robinhood_directory.rs", "crates/st-api/src/hood/route.rs",
           "crates/st-indexerd-evm/tests/fold_clickhouse.rs (one new test that runs the five statements as written)"],
    do=[XRULE,
        "F10: run the five statements exactly as written, in the ClickHouse harness, on rows the fold wrote from the "
        "fixtures. Keep the SQL in one place both crates can read so the test cannot drift from the code. Add a "
        "mock-HTTP test of the four directory methods: joined reads, a missing state row, a failed head read, no "
        "checkpoint.",
        "F13: a token's state may be trusted only if a state row exists for it. A token with a `tokens` row and no "
        "state row is refused (fail closed), not read as 'not graduated'. Document the ordering rule: the state build "
        "of a backfill completes before the switch is turned on.",
        CHK],
    tests=["As listed."],
    done=["The five statements pass against ClickHouse in the workflow on your pull request.",
          "A token with no state row is refused (test)."],
    out=["Turning the switch on."],
)

# ---------------------------------------------------------------- output


def bullets(xs):
    return "\n".join(f"- {x}" for x in xs) if xs else "- None."


def numbered(xs):
    return "\n".join(f"{i}. {x}" for i, x in enumerate(xs, 1)) if xs else "None."


def brief(t):
    return f"""# {t['id']}: {t['title']}

Roadmap phase {t['phase']}. Repo: {t['repo']}. Depends on: {', '.join(t['deps']) or 'nothing'}.
Decisions this task needs: {', '.join(t['gates']) or 'none'}.

## Goal

{t['goal']}

## Why

{t['why']}

## Read first

{bullets(t['read'])}

All document paths are under `/home/anand/TrenchersAI/architect/robinhood-schema-design/`.

## Files

{bullets(t['files'])}

Line numbers come from the audit at commit `86252d654c`. Find the code by its content if they moved.

## What to do

{numbered(t['do'])}

## Tests to add

{bullets(t['tests'])}

## Acceptance criteria

{bullets(t['done'])}

Copy each criterion into the `acceptance` list of your status file with `met` and your evidence.

## Out of scope

{bullets(t['out'])}

## CI

Crates for the task CI: `{t['crates'] or 'none (no Rust change expected)'}`.
"""


def main():
    plan = []
    for t in T:
        with open(os.path.join(HERE, "briefs", f"{t['id']}.md"), "w") as f:
            f.write(brief(t))
        plan.append(dict({k: t[k] for k in ("id", "phase", "repo", "title", "deps", "gates", "crates")},
                         cluster=t.get("cluster", False)))
    with open(os.path.join(HERE, "plan.json"), "w") as f:
        json.dump({"tasks": plan}, f, indent=1)
    ids = {t["id"] for t in T}
    for t in T:
        for d in t["deps"]:
            assert d in ids, (t["id"], d)
    print(f"{len(T)} briefs and plan.json written")


if __name__ == "__main__":
    main()
