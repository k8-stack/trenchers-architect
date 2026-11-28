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
M = "migrations/clickhouse-bnb/"
DOCS = "/home/anand/TrenchersAI/architect/bnb-schema-design/"

T = []


def task(**k):
    T.append(k)


# ---------------------------------------------------------------- wave 1
task(
    id="B01", phase=5, repo="st", title="Bring evm-fold into feat/bnb-v3 and make chain identity configurable",
    deps=[], gates=[],
    crates="st-indexerd-evm st-api st-evm-core st-common",
    goal="feat/bnb-v3 contains the Robinhood v3 fold (foldv3, read_v3, scripts/hood, tools/hood-archive) and the "
         "fold can run for chain 56 against database `bnb` without any Robinhood value leaking in.",
    why="Decision D2: BNB replaces evm-indexer with evm-fold. Today foldv3 defaults its database to `robinhood` "
        "(foldv3/config.rs:475) and the live publisher hardcodes chain `robinhood`. BNB must never share a "
        "database, checkpoint, event identity or config with Robinhood (PROMPT.md section 0).",
    read=["DECISIONS.md D2 D3", "references/TRANSFERABILITY_MATRIX.md last section (chain-generic vs Robinhood-specific code)",
          "audits/INDEXER_CORRECTNESS_AUDIT.md", "/home/anand/TrenchersAI/architect/robinhood-schema-design/04f-clickhouse-physical-schema.md"],
    files=["whole repo merge of origin/feat/hood-v3 (conflicts: crates/st-api/src/hood/{adapters,mod,route}.rs, "
           "crates/st-indexerd-evm/src/verified_quotes.rs, docs/architecture/st-api.md)",
           F + "config.rs", F + "live.rs", F + "publish.rs", "any foldv3 file holding a Robinhood constant",
           M + "0001_init.sql (new; copy of migrations/clickhouse-robinhood/ final schema rendered for db `bnb`)",
           "k8s/testing/bnb/ (new)"],
    do=[
        "Regular merge (no rebase) of origin/feat/hood-v3 into your branch. Resolve the 5 conflicts keeping BOTH "
        "the BNB additions (v2 lane, BSC trading routes, chain 56) and the hood-v3 changes. Explain each resolution in the PR body.",
        "Add a `ChainProfile` (chain id, chain name used in Redis/API keys, database name, raw database name, "
        "native/wrapped token, block-time hint, safe depth) selected by `ST_EVM_FOLD_CHAIN` (robinhood|bnb). "
        "No default to `robinhood` when the chain is bnb; refuse to start if db name and chain disagree "
        "(e.g. chain bnb with db robinhood).",
        "Replace every hardcoded Robinhood value in foldv3 and read_v3 (database name, chain string, chain id 4663, "
        "venue/launchpad addresses, quote assets, router list) with lookups through the profile. Venue and "
        "quote sets live in a per-chain module; for bnb leave them EMPTY lists with a TODO pointing at task B03 "
        "(decoders come later, from the census).",
        "Create `migrations/clickhouse-bnb/0001_init.sql`: the robinhood v3 schema (all migrations folded into one "
        "init), database names `bnb` / `bnb_raw`. Keys and partitions unchanged for now; task B04 redesigns them from the census.",
        "k8s/testing/bnb/: copies of k8s/testing/evm manifests for a `bnb` lane, using ST_EVM_FOLD_CHAIN=bnb, "
        "ST_EVM_FOLD_DB=bnb, liveness on /livez, ST_EVM_RPC_MAX_RPS set. Do not apply them.",
    ],
    tests=["Unit: profile for bnb has chain id 56, db bnb; for robinhood unchanged (existing tests still pass).",
           "Unit: chain bnb + db robinhood refuses to start.",
           "Unit: a grep-style test over foldv3 sources fails if the literal \"robinhood\" appears outside the profile module and tests."],
    done=["PR into feat/bnb-v3 open", "All Robinhood fold tests unchanged in meaning",
          "No Robinhood constant reachable when ST_EVM_FOLD_CHAIN=bnb (evidence: the grep test)", "task CI green"],
    out=["BNB decoders, quote assets, router list (B03)", "Schema redesign (B04)", "Deleting the old evm-indexer"],
)

task(
    id="B02", phase=5, repo="st", title="Real ClickHouse CI gate for feat/bnb-v3",
    deps=["B01"], gates=[],
    crates="st-indexerd-evm",
    goal="A GitHub workflow `bnb-fold-clickhouse.yml` runs the fold's real ClickHouse tests against a ClickHouse "
         "service container, on every PR into feat/bnb-v3 and every push to it, and fails when they fail.",
    why="IDX-12: the real-ClickHouse writer tests are #[ignore]d and need a tunnel; the only ClickHouse job covers "
        "migrations and never runs for feat/bnb-v3. Lesson L14: a compile-only green is not a pass. run.py waits "
        "for a run of this exact workflow on the integration commit.",
    read=["audits/INDEXER_CORRECTNESS_AUDIT.md IDX-12", "docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md (on feat/hood-v3)",
          ".github/workflows/hood-fold-clickhouse.yml"],
    files=[".github/workflows/bnb-fold-clickhouse.yml (new)", "crates/st-indexerd-evm/tests/ (harness wiring only)"],
    do=["Copy hood-fold-clickhouse.yml to bnb-fold-clickhouse.yml; triggers: pull_request and push on feat/bnb-v3; "
        "apply migrations/clickhouse-bnb/ to the service; run the fold integration tests with ST_EVM_FOLD_CHAIN=bnb.",
        "Runs on the same runner labels the hood workflow uses.",
        "Make sure a test failure fails the job (no continue-on-error, no `|| true`)."],
    tests=["Push a throwaway commit on your branch with one deliberately failing assert, confirm the job goes red "
           "(record the run URL), then revert it."],
    done=["Workflow file merged", "Evidence: one red run (deliberate) and one green run URL in the status file"],
    out=["New tests beyond wiring"],
)
# ---------------------------------------------------------------- wave 2 (parallel, independent of the census)
CENSUS = "benchmarks/CHAIN_CENSUS.md (may still be in progress; if absent, verify on chain yourself with a small public-RPC sample, <=5 req/s, no bulk download: decision D4)"

task(
    id="B03", phase=5, repo="st", title="BNB venues and decoders: PancakeSwap v2/v3, four.meme, Flap, per-chain venue sets",
    deps=["B02"], gates=[],
    crates="st-indexerd-evm",
    goal="With ST_EVM_FOLD_CHAIN=bnb the fold decodes trades, pool creation and launches for the BNB venues that carry "
         "the volume: PancakeSwap v2 pairs, PancakeSwap v3 pools, four.meme curves, Flap curves (and OpenFour if live). "
         "Venue sets are per chain; Robinhood decoding is unchanged.",
    why="IDX-04: origin/BNB missed PancakeSwap v3/Infinity and every non-launchpad token. B01 left BNB venue sets empty "
        "(B01-01): decoder modules still hold Robinhood addresses, only gated off. REF-05: the PancakeSwap v3 Swap event has "
        "extra protocol-fee fields so its topic0 differs from Uniswap v3; a copy would decode nothing.",
    read=["audits/INDEXER_CORRECTNESS_AUDIT.md decoder inventory (addresses and topics the old BNB code used)", CENSUS,
          "references/TRANSFERABILITY_MATRIX.md", "open-items/OPEN_ITEMS.md B01-01, B01-02, REF-05",
          "old BNB decoders on origin/BNB: crates/st-indexerd-evm/src/ (four.meme, flap, v2_lane.rs) for event layouts"],
    files=[F + "select.rs", F + "fold.rs", F + "profile.rs (venue fields only)", F + "chains/ (new: bnb_venues.rs)",
           F + "publish.rs (channel prefix only)", "crates/st-indexerd-evm/tests/fixtures/bnb_*.json (new)"],
    do=["Give each chain its own venue set (factories, launchpad contracts, event topics) in the profile; move the Robinhood "
        "addresses into the robinhood set without changing behaviour.",
        "PancakeSwap v2: factory PairCreated + pair Swap/Sync/Mint/Burn (same layout as Uniswap v2). Verify the factory "
        "address and topics against the chain (eth_getLogs on a 100-block range) and record the evidence.",
        "PancakeSwap v3: factory PoolCreated + pool Swap with the protocol-fee fields; compute topic0 from the exact event "
        "signature and verify it on chain.",
        "four.meme and Flap (and OpenFour): port launch, buy, sell and graduation decoding from the old BNB lane to fold "
        "events; graduation links the token to its PancakeSwap pair so the chart continues after graduation (SCH-04/QRY-05).",
        "Every BNB trade row sets the *_known flags truthfully; nothing unknown is stored as 0.",
        "B01-02: the BNB live publisher uses its own Redis prefix `bnbv3:` so it cannot collide with the old lane's `bsc:`.",
        "Record real fixtures (a few blocks each) with tests/fixtures/record.py from a public BSC RPC."],
    tests=["Decoder unit tests on the recorded fixtures for each venue (swap direction, amounts, trader, pool id).",
           "Topic0 test: computed signatures equal the topics seen on chain in the fixtures.",
           "Robinhood decoder tests unchanged and passing.",
           "fold_clickhouse_bnb.rs: fold one recorded fixture into bnb_t_* and check trades count equals decoded count."],
    done=["PR into feat/bnb-v3", "Each venue has a fixture-backed test", "Robinhood tests unchanged", "task CI green"],
    out=["Quote assets, USD prices, router list (B03Q)", "Uniswap v4 / Pancake Infinity unless the census shows they carry >5% of swaps (follow_up)"],
)

task(
    id="B03Q", phase=5, repo="st", title="BNB quote assets, USD pricing and router list",
    deps=["B02"], gates=[],
    crates="st-indexerd-evm",
    goal="BNB trades get a USD value through verified quote assets (WBNB, USDT, USDC, BUSD, FDUSD, and others the "
         "census shows), a per-minute USD book and one hop through a quote token's own USD price; unpriced stays unknown. "
         "A versioned BNB router list makes the one trader rule work.",
    why="IDX-05: old BNB stored value_usd_e6 0 with no source on every row, and WBNB never had a USD rate. IDX-06: three "
        "trader rules and no router list. Lessons L8, L9 and review FIX7/FIX8 (robinhood-schema-design/review/).",
    read=["audits/INDEXER_CORRECTNESS_AUDIT.md IDX-05 IDX-06", CENSUS,
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX7-unpriced-curve-trades.md",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX8-relay-contracts.md"],
    files=[F + "quotes.rs", F + "profile.rs (quote and router fields only)", F + "chains/bnb_quotes.rs (new)",
           F + "chains/bnb_routers.rs (new)", M + "0002_bnb_quote_seed.sql (new)"],
    do=["Seed the BNB quote assets with verified addresses AND decimals read on chain (BSC USDT and USDC have 18 decimals; "
        "verify, do not assume).",
        "USD anchors: stablecoins at peg, WBNB priced from the deepest WBNB/stable PancakeSwap pool per minute.",
        "One hop: a trade quoted in a non-anchor quote token takes that token's own per-minute USD.",
        "Router list: PancakeSwap routers (v2, v3 SwapRouter, smart router, universal router), four.meme/Flap helper "
        "contracts, and the top aggregators (1inch, 0x, OKX, KyberSwap...) verified on chain; versioned constant.",
        "Trader rule: named beneficiary unless it is a known router, then tx sender. Same rule for every venue."],
    tests=["Unit: decimals and addresses of each seed row equal the on-chain values recorded in a fixture.",
           "Unit: a WBNB-quoted trade gets USD from the WBNB book; a token with no book stays unknown (not 0).",
           "Unit: a router beneficiary resolves to tx.from."],
    done=["PR into feat/bnb-v3", "No unknown price stored as 0 (test)", "task CI green"],
    out=["Venue decoders (B03)"],
)

task(
    id="B05A", phase=5, repo="st", title="Fold core correctness tests for BNB: crash mid-window, retry, window-size change, reorg, restart hash",
    deps=["B02"], gates=[],
    crates="st-indexerd-evm",
    goal="The real ClickHouse CI job proves, with ST_EVM_FOLD_CHAIN=bnb and bnb_t_* databases, that the fold core never "
         "duplicates or loses rows under a crash mid-commit, a retry, a window-size change (R3-1), a reorg and a restart.",
    why="B02-01: the BNB gate only checks schema and one row; the Robinhood kill/retry/reorg tests use Robinhood fixtures "
        "and do not run for bnb. Lessons L4-L6, L14, L17.",
    read=["open-items/OPEN_ITEMS.md B02-01 REF-01", "crates/st-indexerd-evm/tests/fold_clickhouse.rs (the Robinhood tests to mirror, "
          "including the R3-1 test near line 1715)", "docs/architecture/robinhood-v3/12-clickhouse-ci-gate.md"],
    files=["crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs", "crates/st-indexerd-evm/tests/fixtures/bnb_core_*.json (new, synthetic)",
           ".github/workflows/bnb-fold-clickhouse.yml (raise MIN_CLICKHOUSE_TESTS only)"],
    do=["Write synthetic BNB fixtures (blocks, ERC20 Transfers, a generic v2-style Swap) that need no venue decoder from B03; "
        "if a test needs a decoded trade, use the Robinhood-independent v2 decoder path or a test-only venue set.",
        "Port each core test from fold_clickhouse.rs: kill after N inserts then restart; same window retried; window size "
        "changed between attempts (R3-1); reorg of depth 1 and depth safe_depth with hash-ring repair; restart checks the "
        "first header against the checkpoint hash.",
        "Each test asserts exact row counts and 0 duplicate (block, log_index) keys in every affected table, and that "
        "aggregate tables carry exactly the trade count.",
        "Raise MIN_CLICKHOUSE_TESTS in bnb-fold-clickhouse.yml to the new number."],
    tests=["The tests above. Show one deliberate break (e.g. drop the insert token) turning the job red, then revert (record run URLs)."],
    done=["PR into feat/bnb-v3", "CI job green with the new tests, red-run evidence recorded"],
    out=["Venue-specific tests (B03)"],
)
B05A_CHK = True

task(
    id="B06", phase=7, repo="st", title="evm-api chain profile: read_v3 serves bnb from database bnb",
    deps=["B02"], gates=[],
    crates="st-indexerd-evm st-api",
    goal="evm-api and read_v3 select chain and database through the same ChainProfile as the fold "
         "(ST_EVM_FOLD_CHAIN / profile), refuse a mismatch, and serve every v3 route for bnb.",
    why="B01-06: evm-api has no chain profile; read_v3 takes its database from ST_EVM_API_DB_V3 and the caller. "
        "API-05: the ws relay defaults to robinhood only.",
    read=["audits/API_AND_FRONTEND_AUDIT.md", "open-items/OPEN_ITEMS.md B01-06 API-05",
          "docs/architecture/robinhood-v3/10-api-reader.md"],
    files=["crates/st-indexerd-evm/src/bin/evm_api.rs", "crates/st-indexerd-evm/src/read_v3.rs (config plumbing only)",
           "crates/st-indexerd-evm/src/http_server.rs", "ws relay config for chain selection",
           "k8s/testing/bnb/ (evm-api manifest, not applied)"],
    do=["Use profile::for_chain for db, raw db and chain name in evm-api; ST_EVM_API_DB_V3 may override only with a matching chain.",
        "The ws relay subscribes to the chain's own Redis prefix (B03 sets bnbv3: for bnb).",
        "Add an evm-api Deployment for bnb to k8s/testing/bnb/ (not applied), liveness on /livez."],
    tests=["Unit: chain bnb resolves db bnb; chain bnb with db robinhood refuses.",
           "Harness (fold_clickhouse_bnb.rs or a new api test): evm-api read of an empty bnb_t_* db returns empty lists, not errors or zeros."],
    done=["PR into feat/bnb-v3", "task CI green"],
    out=["New statements or schema changes (B04)", "Trading path (B10)"],
)

task(
    id="B10", phase=7, repo="st", title="BNB trading path on the v3 schema: no pool caps, no evicted pairs, unknown not zero",
    deps=["B02"], gates=[],
    crates="st-evm-exec st-api",
    goal="The BSC trading path (st-evm-exec and the st-api trade routes added on origin/BNB) resolves a token's tradable "
         "pool from the v3 schema (database bnb) with no newest-5,000 cap and no stale evicted v2 pairs.",
    why="API-06/API-08: the trading path offers evicted v2 pairs and refuses graduates beyond the newest 5,000. REF-07: "
        "Robinhood's path refused tokens with more than 8 v4 pools (48.7% of trades); no pool-count caps on BNB.",
    read=["audits/API_AND_FRONTEND_AUDIT.md trading-path section", "open-items/OPEN_ITEMS.md API-06 API-08 REF-07",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/briefs/T10.md"],
    files=["crates/st-evm-exec/src/", "crates/st-api/src/hood/ (BSC trade routes only)", "crates/st-api/src/ (BSC token directory)"],
    do=["Replace the in-memory newest-5,000 graduate directory with a point lookup on bnb.pools/tokens (by token, sorted key).",
        "A pool that no longer exists or has no liquidity known is reported as unknown/untradable, never as tradable with 0.",
        "Keep the Robinhood path behaviour unchanged."],
    tests=["Unit: token beyond the old 5,000 cap resolves.", "Unit: evicted pair not offered.", "Robinhood trade tests unchanged."],
    done=["PR into feat/bnb-v3", "task CI green"],
    out=["Schema changes (B04)"],
)

# ---------------------------------------------------------------- wave 3 (from the census)
task(
    id="B03X", phase=5, repo="st", title="Remaining BNB venues: PancakeSwap Infinity CL/Bin, Uniswap v3, Uniswap v4; four.meme TokenSale2 and V1 manager",
    deps=["B03"], gates=[],
    crates="st-indexerd-evm",
    goal="With B03 plus this task the fold decodes at least 95% of BNB swap events (MEASURED on recorded fixtures against "
         "the census family shares).",
    why="CEN-03: decoded venues covered 12-17% of trades. Census shares: Pancake v3 40%, v2 31%, Infinity CL 13%, "
        "Uniswap v3 8%, Uniswap v4 5%, Flap 2%, four.meme 0.4%. B03 covers v2, Pancake v3, four.meme, Flap. CEN-04: "
        "Infinity CL/Bin topics differ from Uniswap's. CEN-07: four.meme sells 5x rarer than buys; the old code skips "
        "TokenSale2 and the V1 manager.",
    read=["benchmarks/CHAIN_CENSUS.md sections 3-5 and CEN-03 CEN-04 CEN-07 CEN-12", "the B03 PR on feat/bnb-v3 (venue set layout)"],
    files=[F + "chains/bnb_venues.rs", F + "select.rs", F + "fold.rs", "crates/st-indexerd-evm/tests/fixtures/bnb_*.json (new)"],
    do=["Pancake Infinity CL (and Bin): pool manager Initialize + Swap, verify topics and addresses on chain.",
        "Uniswap v3 on BSC (factory PoolCreated + Swap) and Uniswap v4 on BSC (PoolManager Initialize + Swap); reuse the "
        "existing Uniswap v3/v4 decoders with BNB addresses.",
        "four.meme: decode TokenSale2 and the V1 manager; then recount buys vs sells on a recorded day-sample fixture and "
        "report the ratio (resolves CEN-07).",
        "Coverage check: on the recorded fixtures, decoded swap events / all swap-topic events >= 95%; record the number."],
    tests=["Fixture-backed decoder test per new venue.", "Coverage test asserting the measured share.", "Robinhood tests unchanged."],
    done=["PR into feat/bnb-v3", "Coverage >= 95% recorded with method", "task CI green"],
    out=["Order-book, oracle and perp events (not trades)"],
)

task(
    id="B05B", phase=5, repo="st", title="Core correctness tests must cover decoded trades; record a deliberate red run",
    deps=["B05A", "B03"], gates=[],
    crates="st-indexerd-evm",
    goal="The B05A crash/retry/window-change/reorg/restart tests fold real decoded BNB trades (PancakeSwap v2 and four.meme), "
         "assert exact trade, candle and trader-stat counts, and the CI job is proven to go red when protection is removed.",
    why="B05A-01: the 9 ClickHouse tests pass (run 45636029488) but the synthetic pair has no PairCreated, so no trade is "
        "decoded and the duplicate-trade risk (IDX-03, R3-1) is untested for BNB. No deliberate red run was recorded.",
    read=["open-items/OPEN_ITEMS.md B05A-01 B02-01", "status/B03.json follow_ups", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs"],
    files=["crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs", "crates/st-indexerd-evm/tests/fixtures/bnb_core_*.json"],
    do=["Add a synthetic PancakeSwap v2 PairCreated (BNB factory from B03) and a four.meme launch to the core fixtures so trades decode.",
        "In every core test assert: trades == decoded count, 0 duplicate (block, log_index), candles and trader stats sum to the trade count.",
        "This task MAY wait for CI: push a commit that removes the insert dedup token in the trades insert, poll "
        "`gh pr checks <url>` (sleep 60) until bnb-fold-clickhouse finishes, record the red run URL, revert, record the green run URL."],
    tests=["The strengthened tests above."],
    done=["PR into feat/bnb-v3", "Red run URL and green run URL in the status file", "ci green"],
    out=["New venues (B03X)"],
)

task(
    id="B04", phase=4, repo="st", title="Implement the BNB physical schema and read statements from design/SCHEMA_CHANGES_FOR_B04.md",
    deps=["B03"], gates=[],
    crates="st-indexerd-evm st-api",
    goal="migrations/clickhouse-bnb/ and read_v3 match design/PHYSICAL_SCHEMA_DESIGN.md and QUERY_DESIGN.md exactly: "
         "quarter partitions, 5-block windows, dedup window 20000, commit depth 4, hash ring 64, blocks.block_ms, "
         "selected-logs raw tail, token_search, hot-set registry, the 25 tables and 7 views.",
    why="Lesson L1: schema from measured reads. The design was derived from the census and its DDL ran twice on ClickHouse "
        "25.3.8 in bnb_scratch. Nothing is applied to bnb yet, so the init may be rewritten (B01-05).",
    read=["design/SCHEMA_CHANGES_FOR_B04.md (the work list; follow it item by item)", "design/PHYSICAL_SCHEMA_DESIGN.md",
          "design/QUERY_DESIGN.md", "DECISIONS.md D-S1..D-S39, D6", "open-items/OPEN_ITEMS.md DES-* B01-05 B06-01 DES-19"],
    files=[M + "0001_init.sql (rewrite as final CREATE statements; nothing applied yet)", M + "0002_bnb_quote_seed.sql (keep)",
           F + "profile.rs (BNB window, depth, ring, dedup constants only)", F + "rows.rs (new columns e.g. block_ms)",
           F + "fetch.rs (block_ms from header milliTimestamp)", "crates/st-indexerd-evm/src/read_v3.rs (BNB statements, NATIVE_SYMBOL and custodians from profile)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (schema assertions only)"],
    do=["Apply every item of SCHEMA_CHANGES_FOR_B04.md. Where the doc and the code disagree, follow the code's types and say so.",
        "Keep Robinhood's migrations and behaviour untouched; BNB constants only via the profile.",
        "Fix B06-01 and DES-19: native symbol and custodian list come from the profile.",
        "Every read statement in QUERY_DESIGN.md exists in read_v3 for bnb with the exact SQL (or a documented reason)."],
    tests=["Column-list test: every rows.rs COLUMNS string matches the new DDL.",
           "Harness: the full migration set applies to bnb_t_* and the table/view count equals the design (25 tables, 7 views).",
           "Harness: each read statement runs on an empty and a small synthetic bnb_t_* db without error; unknown values come back as NULL/unknown, not 0."],
    done=["PR into feat/bnb-v3", "Design-vs-DDL diff is empty or every difference is explained in the PR", "ci green"],
    out=["Loading history (D4 parked)", "Per-token top-N snapshot table (OD-3 later)"],
)

task(
    id="B04B", phase=5, repo="st", title="Fold side of the BNB schema: hot-set registry, raw-tail selection, launch position, Infinity holder exclusion, R3-1 at window 5",
    deps=["B04"], gates=[],
    crates="st-indexerd-evm",
    goal="Finish the fold-side items B04 left: the registry loads only the hot set, the raw tail keeps only the selected "
         "logs, launch position is written, pool managers are never holders, and the R3-1 guard is proven at window size 5.",
    why="status/B04.json not_done and found; OPEN_ITEMS B04-01 B04-03 B04-04 B04-06 B04-07. Without the hot set the "
        "registry loads every BNB token (REF-08); without the selection rules the raw tail stores ~111M logs/day instead of ~53M.",
    read=["design/SCHEMA_CHANGES_FOR_B04.md sections 3 and 4", "design/PHYSICAL_SCHEMA_DESIGN.md raw tail and registry sections",
          "status/B04.json", "open-items/OPEN_ITEMS.md B04-*"],
    files=[F + "fold.rs (load_boot hot set, excluded_addrs)", F + "select.rs", F + "fetch.rs", F + "commit.rs",
           F + "enrich.rs (launch_block, launch_log_index)", F + "chains/bnb_venues.rs (excluded managers only)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (new tests appended at the end only)"],
    do=["Hot-set boot reads K7 K8 K11 K12 and the K9 7-day bound exactly as SCHEMA_CHANGES section 3; a cold token is loaded on demand.",
        "Raw-tail rules: raw_transactions only for transactions with a kept non-Transfer log, input only for launch and pool creation; bump SELECTION_VERSION.",
        "Enrichment writes token_meta.launch_block and launch_log_index.",
        "Add the Pancake Infinity CL and Bin managers (and every vault/manager in the BNB venue set) to excluded_addrs.",
        "Tests: R3-1 half-written window refolded with another end at window 5; a retried window leaves every view's sums unchanged; a manager address never appears in token_state.holders."],
    tests=["As listed in the last step, against ClickHouse in fold_clickhouse_bnb.rs; raise MIN_CLICKHOUSE_TESTS accordingly."],
    done=["PR into feat/bnb-v3", "ci green"],
    out=["st-api routes (B04C)"],
)

task(
    id="B04C", phase=7, repo="st", title="API side of the BNB schema: P2 on pools_by_token, F1 fee route",
    deps=["B04"], gates=[],
    crates="st-api st-indexerd-evm",
    goal="The st-api trading adapters read a token's pools from pools_by_token (P2) and the header fee comes from F1.",
    why="status/B04.json not_done; OPEN_ITEMS B04-02, B04-05, API-09 (adapters scan v2_pairs and pools per quote under a 3 s timeout).",
    read=["design/QUERY_DESIGN.md P2 and F1", "status/B04.json", "status/B10.json found"],
    files=["crates/st-api/src/hood/adapters.rs", "crates/st-indexerd-evm/src/read_v3.rs (route wiring for F1 only)",
           "crates/st-indexerd-evm/src/http_server.rs (F1 route only)"],
    do=["POOLS_OF_TOKEN_SQL for bnb uses pools_by_token with the design's key; Robinhood unchanged.",
        "Wire fee_pct_sql into the token header response for bnb; null stays null (unknown), never 0."],
    tests=["Unit: P2 SQL text for bnb; harness test running P2 and F1 on a small bnb_t_* db."],
    done=["PR into feat/bnb-v3", "ci green"],
    out=["Fold changes (B04B)"],
)

task(
    id="F01", phase=7, repo="fe", title="Frontend: BNB chain on the v3 pages, unknown shown as unknown",
    deps=[], gates=[],
    crates="",
    goal="The Robinhood v3 frontend pages (board, token page, tape, chart, holders, top traders, trade panel) work for chain "
         "bnb through a chain setting, against the evm-api for bnb, and never show an unknown value as 0.",
    why="API-01: no BNB frontend; every FE call is hardwired to robinhood (hood-mint.ts:95, hood-env.ts:21, "
        "hood-trade-api.ts:477-568). API-03: adapters turn null into 0 in top traders, holders and tape "
        "(hood-terminal-adapter.ts:933-1048). Lesson L7.",
    read=["audits/API_AND_FRONTEND_AUDIT.md (API-01..13)", "design/REQUIREMENTS.md (product rules, unknown states)",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/orchestration/briefs/T11b.md"],
    files=["the hood FE modules named in API-01 and API-03 (chain-parameterise, do not fork)", "a chain config module (new)"],
    do=["Introduce a chain setting (robinhood | bnb) that picks the API base path, chain name, native symbol (BNB), "
        "explorer links and trade routes; Robinhood behaviour unchanged by default.",
        "BNB uses the evm-api v3 routes for chain bsc (B06) and the BSC trade routes (B10).",
        "Fix every null-to-0 conversion in the adapters: render 'unknown' / '-' / pending instead.",
        "Do not add new pages or features."],
    tests=["Unit tests for the chain config and for each adapter: null in, unknown out.", "Existing FE tests pass (`pnpm build` is the type check)."],
    done=["PR into bnb-v3-fe", "pnpm build green in CI"],
    out=["New product features", "Deploying the FE"],
)

task(
    id="D01", phase=12, repo="st", title="BNB v3 docs and runbooks",
    deps=[], gates=[],
    crates="",
    goal="docs/architecture/bnb-v3/ explains the BNB lane end to end and holds the runbooks another engineer needs: "
         "first run on ft-1, restart, reorg halt, RPC limit, rebuild from raw, backfill hand-over (parked D4), rollback.",
    why="Success criterion 8 of PROMPT.md: documentation another engineer can follow without this conversation.",
    read=["design/ (all)", "DECISIONS.md", "docs/architecture/robinhood-v3/ on feat/bnb-v3 (07, 08, 11, 12, 13 as models)",
          "k8s/testing/bnb/ on feat/bnb-v3"],
    files=["docs/architecture/bnb-v3/ (new files only)"],
    do=["Write 00-overview.md (lane, databases, profile, venues, what differs from Robinhood and why).",
        "Write runbooks: 01-first-run-ft1.md, 02-restart-and-reorg.md, 03-rpc-limits.md, 04-rebuild-from-raw.md "
        "(note REF-04: unproven), 05-backfill-handover.md (PARKED D4), 06-rollback.md.",
        "Every command must exist in the repo; every env var must exist in profile.rs/config.rs (cite file:line)."],
    tests=["None (docs). Cite file:line for every env var and script."],
    done=["PR into feat/bnb-v3"],
    out=["Code changes"],
)

task(
    id="B11P", phase=8, repo="st", title="BNB test-cluster manifests ready for the first run: live channel, relay, image, probes",
    deps=[], gates=[],
    crates="",
    goal="k8s/testing/bnb/ can be applied as-is for a first run on ft-1: fold, evm-api and ws relay agree on the "
         "bnbv3: Redis prefix, the image tag is a parameter, probes and RPC limits are right, nothing names a Robinhood database.",
    why="D01-01: manifests say bsc:pulse:events and WS_CHAINS=bsc while the code publishes bnbv3:pulse:events "
        "(profile.rs:178, publish.rs:60): live push would reach nobody. B06-03, B01-02. D01-02 stale venue comment.",
    read=["open-items/OPEN_ITEMS.md D01-01 D01-02 B06-03 B01-02", "docs/architecture/bnb-v3/01-first-run-ft1.md",
          "k8s/testing/evm/ (Robinhood lane, model)", "crates/st-indexerd-evm/src/foldv3/profile.rs", "the ws relay's chain/prefix config"],
    files=["k8s/testing/bnb/*", "docs/architecture/bnb-v3/01-first-run-ft1.md (only if a command changes)",
           "the ws relay config code ONLY if it cannot take a prefix by env (then a minimal env knob + unit test)"],
    do=["Make the relay subscribe to bnbv3:pulse:events for bnb (env or the smallest code knob).",
        "Fix stale comments; image tag via a single placeholder; liveness /livez, readiness /healthz; ST_EVM_RPC_MAX_RPS set "
        "for the public BSC RPC (5) with a comment; ST_EVM_FOLD_RAW_ALL_LOGS per design (REF-03).",
        "Add a check script k8s/testing/bnb/check.sh that greps the rendered manifests for 'robinhood', 'pulse_evm' and 'bsc:pulse' and fails if found.",
        "Do NOT apply anything to any cluster."],
    tests=["check.sh passes; if code changed, a unit test for the relay prefix."],
    done=["PR into feat/bnb-v3"],
    out=["Applying to the cluster (main agent does that)"],
)

task(
    id="B12", phase=5, repo="st", title="Log source from eth_getBlockReceipts (BNB default): free BSC RPCs refuse unfiltered eth_getLogs",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="With ST_EVM_FOLD_LOG_SOURCE=receipts (the BNB default) the fold fetches each window with eth_getBlockByNumber "
         "plus eth_getBlockReceipts only, takes every log from the receipts, and produces exactly the same WindowData as "
         "the eth_getLogs path. Robinhood keeps eth_getLogs.",
    why="DECISIONS.md D8 / RPC-01: MEASURED today, unfiltered eth_getLogs on 5 blocks is refused by bsc-dataseed "
        "(-32005 limit exceeded) and bsc-rpc.publicnode.com (-32701 address required). fetch_window (fetch.rs:388-404) "
        "always calls eth_getLogs, so the BNB fold cannot run on a free RPC. eth_getBlockReceipts works.",
    read=["DECISIONS.md D8", "crates/st-indexerd-evm/src/foldv3/fetch.rs (fetch_window, fetch_receipts, merge_receipts, attach_logs)",
          "crates/st-indexerd-evm/src/foldv3/config.rs (ST_EVM_FOLD_RECEIPTS)", "crates/st-indexerd-evm/src/foldv3/profile.rs",
          "the replay/backfill and live paths that call fetch_window or fetch_logs"],
    files=[F + "fetch.rs", F + "config.rs", F + "profile.rs (default log source only)", "crates/st-indexerd-evm/src/http_rpc.rs (only if batching needs it)",
           "crates/st-indexerd-evm/tests/fixtures/bnb_receipts_*.json (new)", "k8s/testing/bnb/bnb-fold.yaml (env only)",
           "docs/architecture/bnb-v3/03-rpc-limits.md"],
    do=["Add LogSource { GetLogs, Receipts } with env ST_EVM_FOLD_LOG_SOURCE; default from the chain profile (bnb: Receipts, robinhood: GetLogs).",
        "Receipts path: blocks batch + receipts batch only; build the log list from receipts in (tx index, log index) order with "
        "removed=false, the same fields attach_logs expects; receipts data (gas_used, status) becomes known (receipt_known=1).",
        "Count calls against ST_EVM_RPC_MAX_RPS exactly like the other path; at 5 blocks per window that is 10 calls per 2.25 s.",
        "Every other caller of fetch_logs (live head, correction, reorg repair) uses the same source.",
        "Record a fixture of 5 real BSC blocks: block bodies, receipts, and (from an address-filtered getLogs on publicnode, "
        "one address at a time) the logs of two busy contracts, to prove the receipts path yields the same logs for them."],
    tests=["Unit: on the fixture the receipts path yields logs in canonical order with correct block/tx/log indices.",
           "Unit: for the two filtered addresses, receipts-path logs equal eth_getLogs logs field by field.",
           "Unit: profile bnb defaults to Receipts, robinhood to GetLogs; env overrides.",
           "fold_clickhouse_bnb.rs: a fold of the fixture through the receipts path stores the same trades as the logs path test expects."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Paid RPC providers"],
)

task(
    id="RV1A", phase=9, repo="st", title="REVIEW-1 fold fixes: graduation quote, Infinity kinds, one trader rule, four.meme quote, emitter cache",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-1 findings RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19 with the smallest correct change and a test that FAILS without each fix.",
    why="Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.",
    read=["review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)", "design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them", "DECISIONS.md D9"],
    files=['crates/st-indexerd-evm/src/foldv3/fold.rs', 'crates/st-indexerd-evm/src/foldv3/quotes.rs', 'crates/st-indexerd-evm/src/foldv3/chains/bnb_venues.rs', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append only)', 'crates/st-indexerd-evm/tests/fixtures/bnb_*.json'],
    do=["For each of RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.",
        "Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.",
        "RV1-01: native BNB and WBNB are the same quote for a token's primary market (price, ATH, volume, candles, trader stats continue after graduation); extend the four.meme lifecycle test to assert the post-graduation swap updates token_state and candles.",
        "RV1-07: one trader rule for every venue (DATA_MODEL:78, D-S5): named beneficiary (v2 to, v3 recipient, launchpad buyer) unless a known router, then tx.from.",
        "RV1-08: a missing four.meme quote fails the window (transient) or stores the token as pending, never a silent skip."],
    tests=["One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs)."],
    done=["PR into feat/bnb-v3", "Every finding id listed in acceptance as fixed or disproved with evidence", "ci green"],
    out=["Findings not in RV1-01 RV1-06 RV1-07 RV1-08 RV1-10 RV1-14 RV1-15 RV1-19"],
)

task(
    id="RV1B", phase=9, repo="st", title="REVIEW-1 read-side fixes: one custodian list, no legacy pulse_evm reader for bnb, unpriced USD stays unknown",
    deps=[], gates=[],
    crates="st-indexerd-evm st-api",
    goal="Fix REVIEW-1 findings RV1-02 RV1-09 RV1-16 with the smallest correct change and a test that FAILS without each fix.",
    why="Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.",
    read=["review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)", "design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them", "DECISIONS.md D9"],
    files=['crates/st-indexerd-evm/src/read_v3.rs', 'crates/st-indexerd-evm/src/bin/evm_api.rs', 'crates/st-indexerd-evm/src/foldv3/profile.rs (custodian list only)', 'migrations/clickhouse-bnb/0003_*.sql (new, only if RV1-16 needs DDL; nothing is applied yet so 0001 may also be edited, say which)', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append only)'],
    do=["For each of RV1-02 RV1-09 RV1-16: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.",
        "Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.",
        "RV1-02: HO1 and the fold use ONE excluded-address list from the profile (all 7+ custodians: four.meme managers, Flap portal, Infinity Vault/managers, v4 PoolManager); test with every one."],
    tests=["One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs)."],
    done=["PR into feat/bnb-v3", "Every finding id listed in acceptance as fixed or disproved with evidence", "ci green"],
    out=["Findings not in RV1-02 RV1-09 RV1-16"],
)

task(
    id="RV1C", phase=9, repo="st", title="REVIEW-1 chain-safety fixes: no Robinhood defaults on bnb (Flap portal, Blob archive), eth_chainId check, recursive literal test",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-1 findings RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18 with the smallest correct change and a test that FAILS without each fix.",
    why="Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.",
    read=["review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)", "design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them", "DECISIONS.md D9"],
    files=['crates/st-indexerd-evm/src/foldv3/buildstate.rs', 'crates/st-indexerd-evm/src/foldv3/backfill.rs', 'crates/st-indexerd-evm/src/foldv3/run.rs (startup chain check, messages)', 'crates/st-indexerd-evm/src/bin/evm_fold.rs', 'crates/st-indexerd-evm/src/foldv3/profile.rs (literal test, comments only)', 'scripts/hood/backfill_state_inputs.sh'],
    do=["For each of RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.",
        "Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.",
        "RV1-04: backfill archive account/container/prefix come from the profile; bnb has NONE configured (D4 parked) and refuses to start a Blob backfill without explicit env.",
        "RV1-05: at startup call eth_chainId and refuse when it differs from the profile chain id; never fall back to the shared ST_EVM_HTTP_URL for bnb.",
        "RV1-13: the no-Robinhood-literal test walks foldv3 recursively and also checks Robinhood addresses and 4663, not just names."],
    tests=["One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs)."],
    done=["PR into feat/bnb-v3", "Every finding id listed in acceptance as fixed or disproved with evidence", "ci green"],
    out=["Findings not in RV1-03 RV1-04 RV1-05 RV1-13 RV1-17 RV1-18"],
)

task(
    id="RV1D", phase=9, repo="st", title="REVIEW-1 CI fixes: unit tests gated on feat/bnb-v3, honest test floors",
    deps=[], gates=[],
    crates="",
    goal="Fix REVIEW-1 findings RV1-12 with the smallest correct change and a test that FAILS without each fix.",
    why="Independent review 1 of feat/bnb-v3 at d3b8f02b9d (lesson L17). Each finding has a failure scenario in the review.",
    read=["review/REVIEW-1.md (each RV1 row: evidence file:line, failure scenario, fix)", "design/DATA_MODEL.md and PHYSICAL_SCHEMA_DESIGN.md where a finding cites them", "DECISIONS.md D9"],
    files=['.github/workflows/ci.yml (branches filter only)', '.github/workflows/bnb-fold-clickhouse.yml (floors)'],
    do=["For each of RV1-12: re-read the cited code first; if the finding is wrong, say so with evidence in the status file and leave it.",
        "Otherwise fix it, add a test that fails without the fix, and name the finding id in the test name or comment.",
        "Add feat/bnb-v3 to the PR branch filters of ci.yml so the crate unit tests gate BNB PRs; set MIN_TESTS / MIN_CLICKHOUSE_TESTS to the actual counts on feat/bnb-v3 tip (count them from the source) so a deleted test fails the job."],
    tests=["One failing-before test per fixed finding (unit or fold_clickhouse_bnb.rs)."],
    done=["PR into feat/bnb-v3", "Every finding id listed in acceptance as fixed or disproved with evidence", "ci green"],
    out=["Findings not in RV1-12"],
)

task(
    id="B13", phase=5, repo="st", title="On-demand discovery of BNB pools and tokens (live-only lane), pre-discovery state not tracked",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="On the live BNB lane started at the head with an empty registry, swaps of pools created before the start are "
         "decoded after one RPC resolution per pool, so trades per window match the census order of magnitude, and every "
         "value that needs history from before discovery reads as not tracked (never 0).",
    why="DECISIONS.md D10 and AL-01; RUN-01: the first ft-1 run stored 5 trades in 220 blocks (expected ~146 per 5-block "
        "window) because swaps of unregistered pools are ignored (fold.rs on_v3_swap ~3553-3575; v2/Infinity/v4 handlers "
        "the same) and the registry backfill is parked (D4). RV1-10 limited RPC resolution to anchor pools to protect the budget.",
    read=["DECISIONS.md D8 D10", "open-items/ACCEPTED_LIMITATIONS.md AL-01", "tests/FIRST_RUN_FT1.md",
          "crates/st-indexerd-evm/src/foldv3/fold.rs (on_v2_swap, on_v3_swap, Infinity and v4 handlers, on_v3_swap_unregistered, registry)",
          "crates/st-indexerd-evm/src/foldv3/chains/bnb_venues.rs (factories, pool managers)", "design/DATA_MODEL.md", "review/REVIEW-1.md RV1-10"],
    files=[F + "fold.rs", F + "discover.rs (new)", F + "chains/bnb_venues.rs (lookup helpers only)", F + "config.rs (discovery env)",
           F + "profile.rs (discovery defaults)", F + "rows.rs (discovered_at_block)", M + "0003_discovery.sql (new: discovered_at_block on tokens, pools, token_state; nothing else)",
           "crates/st-indexerd-evm/src/read_v3.rs (not-tracked rule for holder/balance/cohort/lifetime reads only)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; raise MIN_TESTS floors per COMMON 12a)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Discovery for v2 (factory(), token0, token1), v3 and forks (factory(), token0, token1, fee), Infinity CL/Bin and v4 "
        "(Initialize is the only source of a pool id: an unknown PoolId resolves through the PoolManager/Vault getter if one "
        "exists; if not, record it as unresolvable and count it in a metric, do not guess).",
        "Accept a pool only when its factory/manager is in the BNB venue set; cache negatives (non-venue emitters) so each "
        "costs at most one resolution; bound both caches.",
        "Tokens: on first sight resolve decimals by eth_call (unknown decimals -> decimals_known=0, never 18 by default) and "
        "queue metadata for the enrich worker.",
        "RPC budget: discovery uses its own client and ST_EVM_FOLD_DISCOVERY_RPS (default 3) on ST_EVM_FOLD_DISCOVERY_URL "
        "(default the fold URL); it must never delay window commits: a swap whose pool is still resolving waits in a per-window "
        "retry list, and the window commits only after its pools are resolved or marked unresolvable (no silent drop).",
        "Write discovered_at_block on tokens/pools/token_state; read_v3 holder, balance, cohort and lifetime totals return "
        "NULL/not tracked for a token whose discovered_at_block > its launch (or launch unknown).",
        "Metrics: pools_discovered, tokens_discovered, discovery_negative, discovery_unresolvable, discovery_rpc_calls."],
    tests=["Unit: an unknown v2 pair of the PancakeSwap factory resolves and its swap becomes a trade; a non-venue emitter "
           "is cached negative after one call.",
           "Unit: unknown decimals stay decimals_known=0.",
           "ClickHouse: a fixture window whose swaps come from pools created earlier yields the expected trades with a mock node "
           "answering the eth_calls; holders of that token read as not tracked.",
           "Robinhood behaviour unchanged (discovery off for robinhood)."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green", "Floors raised per COMMON 12a"],
    out=["Historic backfill (D4 parked)", "Seeding from Blob pass 1"],
)

task(
    id="B14", phase=5, repo="st", title="Classify the unknown BNB relay contracts and extend the BNB router list",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="No relay or aggregator contract is ever recorded as a BNB trader: every contract named as a curve-trade "
         "beneficiary on the first ft-1 run is classified (router/relay, or a real trading contract) with on-chain evidence.",
    why="RUN-02: the first ft-1 run logs ~9 warnings per 5 minutes 'a curve trade names the transaction's to as its "
        "beneficiary and that contract is not on the router list'. Lesson L8; Robinhood review FIX8.",
    read=["/home/anand/TrenchersAI/architect/robinhood-schema-design/review/FIX8-relay-contracts.md",
          "crates/st-indexerd-evm/src/foldv3/chains/bnb_routers.rs", "tests/FIRST_RUN_FT1.md"],
    files=[F + "chains/bnb_routers.rs", "crates/st-indexerd-evm/tests/fixtures/bnb_relays_*.json (new)", "docs/architecture/bnb-v3/00-overview.md (router section)"],
    do=["Get the contract addresses from the warnings: they are in the fold log on ft-1, but you may not touch the cluster. "
        "Instead find them yourself: sample recent four.meme and Flap buy/sell transactions on a public BSC RPC (<=5 req/s) "
        "whose tx.to is a contract other than the launchpad, and collect the distinct tx.to values with counts.",
        "Classify each with evidence (eth_getCode size, verified source name if retrievable, call pattern: does it forward to "
        "the launchpad and send tokens to tx.from?). Relays go on the list with a comment; real trading bots do not.",
        "Bump the router list version."],
    tests=["Unit: each new relay address resolves the trader to tx.from.", "Unit: the list version changed."],
    done=["PR into feat/bnb-v3", "A table of classified addresses with evidence in the PR body"],
    out=["Fold logic changes"],
)

task(
    id="RV1E", phase=9, repo="st", title="REVIEW-1 leftovers: API eth_chainId check (RV1-05), four.meme cost basis (RV1-15), unpriced USD in BNB candles (RV1-16)",
    deps=[], gates=[],
    crates="st-indexerd-evm st-api",
    goal="Close the last three REVIEW-1 findings with failing-before tests.",
    why="review/REVIEW-1.md; RV1C left the API-side chain check (files out of its scope); RV1A did not take RV1-15; RV1B "
        "confirmed RV1-16 but did not fix it because the candle SQL is shared with Robinhood.",
    read=["review/REVIEW-1.md RV1-05 RV1-15 RV1-16", "status/RV1B.json not_done", "status/RV1C.json not_done", "orchestration/COMMON.md rule 12a"],
    files=["crates/st-indexerd-evm/src/bin/evm_api.rs", "crates/st-indexerd-evm/src/http_server.rs (startup check only)",
           F + "chains/bnb_venues.rs (four.meme gross/fee only)", M + "0004_bnb_candles_priced.sql (new, bnb-only column if needed)",
           "crates/st-indexerd-evm/src/read_v3.rs (bnb candle reads only)", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["RV1-05: evm-api calls eth_chainId at startup when it has an RPC URL and refuses a mismatch with the profile.",
        "RV1-15: make four.meme buy and sell gross/fee consistent with gross = net + fee + tax for both sides (CLAUDE.md raw-integer rule).",
        "RV1-16: BNB candles carry a priced-trade count (or equivalent) so a candle whose trades are all unpriced reads USD as unknown, not 0; Robinhood SQL unchanged.",
        "Raise the test floors per COMMON 12a."],
    tests=["One failing-before test per finding."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Other findings"],
)

task(
    id="B13N", phase=7, repo="st", title="Not-tracked rule for wallet lifetime totals (HO2) and top traders (TT1) of discovered tokens",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="For a token whose discovered_at_block is after its launch (or launch unknown), HO2 wallet totals and TT1 top-trader "
         "lifetime figures read as not tracked (null), never as partial numbers presented as lifetime.",
    why="B13-02: B13 nulled token-level totals, holders, balances and cohorts but not HO2/TT1; AL-01 requires every "
        "pre-discovery value to read as not tracked.",
    read=["open-items/ACCEPTED_LIMITATIONS.md AL-01", "status/B13.json not_done", "crates/st-indexerd-evm/src/read_v3.rs (pre_discovery_untracked, HO2, TT1)"],
    files=["crates/st-indexerd-evm/src/read_v3.rs", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Apply pre_discovery_untracked to HO2 and TT1 lifetime columns; keep window-bounded figures (since discovery) available and labelled as such if the response shape allows, else null.",
        "Raise floors per COMMON 12a."],
    tests=["ClickHouse: a discovered token returns null lifetime totals in HO2 and TT1; a launched-under-watch token returns numbers."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Fold changes"],
)

task(
    id="B15", phase=5, repo="st", title="Discovery without stalling windows: batch a window's lookups and resolve ahead",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="A cold BNB start with an empty pool cache keeps up with the chain: a window's unknown emitters are resolved in one "
         "batched round (not one awaited lookup per swap), and the next windows' unknown emitters are resolved while the current "
         "one commits (the fold already fetches ahead: fetch_ahead=4).",
    why="RUN-03: MEASURED on ft-1, inline per-swap discovery let lag climb to ~830 blocks before the cache warmed "
        "(tests/FIRST_RUN_FT1.md). B13-03 predicted it.",
    read=["tests/FIRST_RUN_FT1.md (discovery rows)", "open-items/OPEN_ITEMS.md RUN-03 B13-03",
          "crates/st-indexerd-evm/src/foldv3/discover.rs", "crates/st-indexerd-evm/src/foldv3/fold.rs (where discovery is awaited)",
          "crates/st-indexerd-evm/src/foldv3/run.rs (fetch-ahead pipeline)", "crates/st-indexerd-evm/src/http_rpc.rs (batch_calls)"],
    files=[F + "discover.rs", F + "fold.rs (call site only)", F + "run.rs (pre-resolve hook only)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors per COMMON 12a)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Before folding a window, collect every emitter of a swap-family topic that is not in the registry or a cache; resolve them all with "
        "batch_calls (one HTTP batch per call kind) under the discovery rate cap.",
        "Pre-resolve: when a fetched-ahead window arrives, start resolving its unknown emitters immediately.",
        "Keep every B13 rule: venue check, negative cache, unresolvable marking, no silent drop, window commits only after its pools are settled.",
        "Metric: evm_fold_discovery_batch_size histogram."],
    tests=["Unit: 50 unknown emitters in one window cost one batch round per call kind, not 50 sequential awaits (count calls on a mock).",
           "ClickHouse: same trades stored as the B13 test."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Changing what is discovered"],
)

task(
    id="B16", phase=7, repo="st", title="API answers for discovered BNB tokens: no partial balances, real last price, consistent highs",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="For a token registered by discovery, every API field is either correct from the trades we hold or reads as not "
         "tracked (null); nothing is 0 or a partial number presented as complete.",
    why="tests/FIRST_RUN_FT1.md C10 on ft-1, token 0x9b8e987e6fec8cf1380c4dca7071e2c7853aeea1: (RUN-04) the holders route "
        "returns balance_raw for each holder although balances are only known since discovery (AL-01); (RUN-05) overview "
        "last_price_quote is 0.0 while the token has trades quoted in USDT since discovery; (RUN-06) high_market_cap_usd is "
        "set while high_price_usd is null.",
    read=["tests/FIRST_RUN_FT1.md data checks", "open-items/ACCEPTED_LIMITATIONS.md AL-01", "open-items/OPEN_ITEMS.md RUN-04 RUN-05 RUN-06",
          "crates/st-indexerd-evm/src/read_v3.rs (overview, holders, pre_discovery_untracked)", "crates/st-indexerd-evm/src/foldv3/state.rs (last price, ath)"],
    files=["crates/st-indexerd-evm/src/read_v3.rs", F + "state.rs (only if the stored last price is the cause)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors per COMMON 12a)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Find why last_price_quote is 0.0 (stored state, or the read): fix the cause so a token with trades has its last price; a token with none reads null.",
        "Holders list for a discovered token: balance_raw and pct are null (not tracked) unless the token launched under watch; keep rank order only if it is meaningful, else return the list with a not-tracked flag.",
        "high_market_cap_usd and high_price_usd come from the same source; both known or both null.",
        "Raise floors per COMMON 12a."],
    tests=["ClickHouse: a discovered token with post-discovery USDT trades returns its last price (not 0, not null), null holder balances, and consistent highs.",
           "ClickHouse: a token launched under watch still returns real balances."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Fold discovery changes"],
)

task(
    id="B17", phase=7, repo="st", title="True supply for discovered BNB tokens (market cap never from a partial ledger)",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Market cap, ATH market cap and holder shares of a discovered token use the token's real total supply "
         "(totalSupply() read on chain), or read as unknown when it is not known; never a supply summed from transfers since discovery.",
    why="RUN-07 (found by B16): supply_of() prefers token_state.supply_raw when non-zero; for a token registered by discovery "
        "that ledger supply covers only transfers since discovery (AL-01), so market caps can be wrong.",
    read=["open-items/OPEN_ITEMS.md RUN-07 RUN-09", "status/B16.json", "crates/st-indexerd-evm/src/read_v3.rs (supply_of)",
          "crates/st-indexerd-evm/src/foldv3/enrich.rs (already reads decimals by eth_call)", "crates/st-indexerd-evm/src/foldv3/state.rs"],
    files=[F + "enrich.rs", "crates/st-indexerd-evm/src/read_v3.rs (supply_of only)", M + "0005_token_supply.sql (new, only if a column is needed)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors per COMMON 12a)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["The enrich worker reads totalSupply() for discovered tokens (and refreshes it on a schedule, since supply can change) and stores it with a known flag.",
        "supply_of() for a discovered token uses that value; with none known, market cap reads null.",
        "Tokens launched under watch keep the ledger supply."],
    tests=["ClickHouse: discovered token with a partial ledger and a known totalSupply -> market cap from totalSupply; with none -> null."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Price of non-primary-quote trades in the fold (RUN-09)"],
)

task(
    id="B18", phase=7, repo="st", title="Overview of discovered tokens: decimals, supply, USD price and ATH consistent; every traded token enriched",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="For any BNB token, the overview's decimals, supply, last_price_usd, market_cap_usd, high_price_usd and "
         "high_market_cap_usd are mutually consistent and correct from stored data, or all unknown together; and every "
         "traded token gets a token_meta row.",
    why="MEASURED on ft-1 (tests/FIRST_RUN_FT1.md 'C10 again'), BTCB 0x7130d2a12b9bcbfae4f2634d864a1ee1ce3ead9c: decimals and "
        "supply read null although token_meta has decimals 18, decimals_known 1, supply_known 1; last_price_usd is null while "
        "market_cap_usd is 3.94e9; high_price_usd is 63,572, far below BTC's price. RUN-11. Also RUN-12: 1,171 token_meta rows "
        "for 1,948 traded tokens.",
    read=["tests/FIRST_RUN_FT1.md (last two sections)", "open-items/OPEN_ITEMS.md RUN-08 RUN-09 RUN-11 RUN-12",
          "crates/st-indexerd-evm/src/read_v3.rs (overview, supply_of, LP1, high price)", F + "enrich.rs (queueing)",
          F + "discover.rs (token registration)", F + "state.rs (ath)"],
    files=["crates/st-indexerd-evm/src/read_v3.rs", F + "enrich.rs (queueing only)", F + "discover.rs (queueing only)",
           F + "state.rs (only if the ATH cause is in the fold)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors per COMMON 12a)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Overview reads decimals and supply from token_meta (known flags respected) for every token.",
        "last_price_usd = last_price_quote x the quote's USD at that trade when both are known; market cap uses the same price; "
        "if either is unknown, both read null.",
        "Find why high_price_usd is far below the real price for BTCB (wrong decimals basis, wrong quote, or a partial-history ATH "
        "for a discovered token); a discovered token's ATH is since discovery and must say so or read null (AL-01).",
        "Every token that appears in trades is queued for enrichment; find the path that skips some (RUN-12).",
        "Raise floors per COMMON 12a."],
    tests=["ClickHouse: discovered token with meta -> decimals/supply returned; USD price and market cap consistent; ATH not below last price.",
           "ClickHouse: every traded token in the fixture has a token_meta row after an enrich pass."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green"],
    out=["Fold price model changes beyond the ATH cause"],
)

task(
    id="G2", phase=9, repo="st", title="Triage G2: cohort constants per D6 (sniper 5 blocks on BNB)",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items OD-2 REF-06 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/cohorts.rs', 'crates/st-indexerd-evm/src/foldv3/profile.rs (cohort constants only)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Cohort windows come from the chain profile; BNB sniper window 5 blocks, bundler rule unchanged with detector_version 1 (D6)."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside OD-2 REF-06"],
)

task(
    id="G4", phase=9, repo="st", title="Triage G4: missing BNB quote assets and the 2% depeg guard",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items B03Q-01 NEW-1 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/quotes.rs', 'crates/st-indexerd-evm/src/foldv3/chains/bnb_quotes.rs', 'migrations/clickhouse-bnb/0006_quote_assets_more.sql (new)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Add BTCB, ETH (Binance-Peg), CAKE and any other top quote of the census with on-chain decimals; implement the D-S11 depeg guard (a peg quote more than 2% off its book price is not used as USD)."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside B03Q-01 NEW-1"],
)

task(
    id="G8", phase=9, repo="st", title="Triage G8: deploy config for the ws relay and the funding route",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items API-05 B06-03 API-07 QRY-14 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['k8s/testing/bnb/*.yaml', 'crates/st-indexerd-evm/src/read_v3.rs (funding route only, if code change is needed)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Set WS_CHAINS to include bnbv3 for the ws-server in the BNB testing manifests (or add a bnb ws-server manifest); replace or gate alchemy_getAssetTransfers for BSC with something the free RPC serves, or mark the route unavailable (unknown, not 0). Run k8s/testing/bnb/check.sh."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside API-05 B06-03 API-07 QRY-14"],
)

task(
    id="G9", phase=9, repo="st", title="Triage G9: gas never defaults to 0 in the BNB trading store",
    deps=[], gates=[],
    crates="st-evm-exec",
    goal="Close the STILL OPEN triage items API-11 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-evm-exec/src/store.rs'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside API-11"],
)

task(
    id="G1", phase=9, repo="st", title="Triage G1: board eligibility (D6), giant-token gate and cache, ATH source consistency",
    deps=['B18'], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items OD-1 OD-3 DES-10 RUN-08 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/read_v3.rs', 'crates/st-indexerd-evm/src/http_server.rs', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Board new stage: launchpad launch, or >=3 trades and >=2 distinct traders in 24 h (D6 OD-1). Giant tokens: 60 s cache on HO1/TT1 and a size gate that returns not available (null), never 0 (OD-3, DES-10)."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside OD-1 OD-3 DES-10 RUN-08"],
)

task(
    id="G5", phase=9, repo="st", title="Triage G5: four.meme price basis, last price per quote, taxed tokens, unclassified Bin emitter",
    deps=['B18'], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items RV1E-01 RUN-09 DES-07 B03X-03 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/chains/bnb_venues.rs', 'crates/st-indexerd-evm/src/foldv3/state.rs', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside RV1E-01 RUN-09 DES-07 B03X-03"],
)

task(
    id="G6", phase=9, repo="st", title="Triage G6: ClickHouse dispatch tests for Pancake v3, Uniswap, Flap; remaining bnb_sql statements",
    deps=['G5'], gates=[],
    crates="st-indexerd-evm st-evm-exec",
    goal="Close the STILL OPEN triage items B03X-02 B10-01 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)', 'crates/st-evm-exec/tests/ (new bnb_sql harness)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Tests only; if a test exposes a bug, fix it minimally and say so."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside B03X-02 B10-01"],
)

task(
    id="G3", phase=9, repo="st", title="Triage G3: liquidity for v3/v4/Infinity/Flap and the giant-token ledger rule",
    deps=['G1', 'G5'], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items API-06 QRY-13 DES-17 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/fold.rs', 'crates/st-indexerd-evm/src/read_v3.rs (liquidity kinds only, ~1627-1630)', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside API-06 QRY-13 DES-17"],
)

task(
    id="G11", phase=9, repo="st", title="Triage G11: keep BNB-only fields out of the Robinhood decoder fingerprint in code",
    deps=['G3'], gates=[],
    crates="st-indexerd-evm",
    goal="Close the STILL OPEN triage items FIX5-01 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/rows.rs (fingerprint only)', 'crates/st-indexerd-evm/tests/fold_clickhouse.rs (revert the strip only)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "The fingerprint excludes BNB_TAIL fields in code; restore the test to its original form; pinned hash unchanged."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside FIX5-01"],
)

task(
    id="G10", phase=9, repo="fe", title="Triage G10: frontend BNB gaps and a CI build of bnb-v3-fe",
    deps=[], gates=[],
    crates="",
    goal="Close the STILL OPEN triage items API-01 API-03 DES-25 F01-01 F01-02 with the smallest correct change and a failing-before test each.",
    why="Triage of 2026-11-26 found these still apply to feat/bnb-v3 at bb00d92b67 (green).",
    read=["open-items/TRIAGE-2026-11-26.md (your group section and the rows it names: verdict, evidence file:line, next step)", "DECISIONS.md (D6 for cohorts and board, D-S decisions it cites)", "orchestration/COMMON.md rule 12a"],
    files=['the files named in the triage rows (FE repo)', '.github/workflows (FE CI branch filter only, to build bnb-v3-fe)'],
    do=["For each item: re-read the cited code; if the triage is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a test that fails without the fix.",
        "Make the FE CI build run for PRs into bnb-v3-fe; fix the remaining null-to-0 adapters; record the pnpm build run URL."],
    tests=["One failing-before test per fixed item."],
    done=["PR into the integration branch", "Every item id in acceptance as fixed or disproved with evidence"],
    out=["Items outside API-01 API-03 DES-25 F01-01 F01-02"],
)

task(
    id="B19", phase=8, repo="st", title="BNB live push: find and remove the 2-7 s delay; frames carry real millisecond block time",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="On BNB a trade frame reaches Redis within about one block (target p50 under 1 s from the header's millisecond "
         "timestamp), and every frame carries the real block_ms.",
    why="MEASURED on ft-1 (tests/FIRST_RUN_FT1.md 'Live push'): latency min 2.58 s, p50 4.34 s, p99 6.58 s from block time "
        "to Redis receive (LIVE-01). Frames carry block_time_ms as whole seconds (LIVE-02). Lesson L13 and Robinhood S01: decode "
        "the socket log and publish at once from in-memory state, no commit wait.",
    read=["tests/FIRST_RUN_FT1.md live push section", "tests/live_latency_sub.py",
          "/home/anand/TrenchersAI/architect/robinhood-schema-design/review/S01-realtime-architecture-solana-and-robinhood.md",
          "docs/architecture/robinhood-v3/11-live-path.md", F + "live.rs", F + "ws.rs", F + "publish.rs", F + "run.rs (live wiring)"],
    files=[F + "live.rs", F + "ws.rs", F + "publish.rs", F + "profile.rs (BNB live constants only)",
           "crates/st-indexerd-evm/tests/ (live path tests)", "docs/architecture/bnb-v3/00-overview.md (live section)"],
    do=["Instrument first: add per-stage timestamps (socket receive of the log, decode, publish) as metrics/histograms so the delay "
        "can be split into node delivery vs fold time; state in the status file which stage the code says holds the delay "
        "(e.g. waiting for a header, a confirmation depth, a batch timer, receipts, or the Robinhood 15 s silence/0.1 s-block constants).",
        "Remove any wait that is not needed on BNB (publish from the socket log; the commit and reconcile stay as they are).",
        "Frames carry block_ms from the header milliTimestamp when known (the fold already stores blocks.block_ms).",
        "Keep Robinhood behaviour unchanged."],
    tests=["Unit: a socket log produces a frame without waiting for the window commit or any timer (mock clock).",
           "Unit: frame block_time_ms equals the header milliTimestamp when present."],
    done=["PR into feat/bnb-v3", "Status file names the delay's cause with code references", "ci green"],
    out=["Changing Redis or the relay"],
)

task(
    id="B20", phase=7, repo="st", title="Board route fails on ft-1 (FINAL on a MergeTree) and every read statement runs on a real bnb schema in CI",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="/{chain}/board answers on ft-1, and the ClickHouse CI job executes EVERY BNB read statement of read_v3 (board, pulse, "
         "search, overview, holders, top-traders, candles, trades, marks, early-buyers, dev-tokens, funding, open, status) against "
         "the real migrations, so a statement that cannot run on the schema can never merge again.",
    why="MEASURED on ft-1 after the 11:36 roll: GET /bsc/board?limit=3 returns ClickHouse error 181 'Storage MergeTree doesn't "
        "support FINAL' (RUN-13), after G1 (#5113) changed the board. The CI test that runs read statements did not cover it.",
    read=["tests/FIRST_RUN_FT1.md 'API re-check'", "open-items/OPEN_ITEMS.md RUN-13", "crates/st-indexerd-evm/src/read_v3.rs (board statements)",
          "migrations/clickhouse-bnb/0001_init.sql (engines of token_board and friends)",
          "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (every_bnb_read_statement_runs_and_unknown_reads_as_null)"],
    files=["crates/st-indexerd-evm/src/read_v3.rs (board statements only)", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Fix the board statement: no FINAL on a non-Replacing engine; if dedup is needed, use the table's real version column (argMax) or the right engine semantics.",
        "Extend the 'every read statement runs' test to call every route handler's statements for chain bsc, including board stages "
        "and the giant-token gate; fail on any ClickHouse error.",
        "Raise floors per COMMON 12a."],
    tests=["The extended statement test fails on the current board SQL and passes after the fix."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR before merge"],
    out=["Changing board eligibility rules"],
)

task(
    id="B21", phase=11, repo="st", title="Fold hangs before its first window on restart (regression since b702b0d429); stall detector misses it",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="A BNB fold restarted on a database whose last window was in doubt settles that window and keeps committing, "
         "on the current code; and any window loop that makes no progress for N seconds reports stalled (readiness 503, metric, log).",
    why="MEASURED on ft-1 2026-11-26 (tests/FIRST_RUN_FT1.md 'Phase 11 test 1', log tests/hang_after_kill_2026-11-26.log): on image "
        "21356ce98a the fold resumes at next_window=135798610 with hashes_held=1 and then does nothing for 22+ minutes: no 'window in "
        "doubt' line, no commit; the head socket is fine; health says halted:false stalled:false (FAIL-01, FAIL-02). It repeats on a plain "
        "restart. Image b702b0d429 on the SAME database settles the window in doubt within 4 s and commits it (102 trades). So the cause "
        "is in commits between b702b0d429 and 21356ce98a (B18, G1, G2, G3, G4, G5, G8, G9, G11, B19, G6, B20, FIX7).",
    read=["tests/FIRST_RUN_FT1.md 'Phase 11 test 1'", "tests/hang_after_kill_2026-11-26.log",
          "git log --oneline b702b0d429..origin/feat/bnb-v3 -- crates/st-indexerd-evm/src/foldv3/",
          F + "run.rs (start-up order after 'live publisher connected': settle_window_in_doubt, fetch-ahead, discovery prefetch)",
          F + "live.rs and publish.rs (B19)", F + "discover.rs", F + "health.rs"],
    files=[F + "run.rs", F + "live.rs", F + "discover.rs", F + "health.rs", "the file that holds the regression",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Find the regression by reading git log -p b702b0d429..origin/feat/bnb-v3 for foldv3: the new code reaches 'live publisher connected' "
        "and never logs the window-in-doubt line, so look for an await that can block forever between those two points (a lock held across "
        "an await, a channel nobody sends on, a live-path task that must start before the window loop, a discovery prefetch waiting on itself).",
        "Fix the root cause. Name it, with file:line and the commit that introduced it, in the status file.",
        "Stall detector: if no window commits for max(60 s, 20 windows) while the head moves, health reports stalled:true, readiness 503, "
        "a WARN line every minute, and a metric evm_fold_stalled.",
        "Test: a ClickHouse test that writes a half window (the window in doubt), restarts the fold with live on (mock socket) and asserts the "
        "window commits within a deadline; and a unit test for the stall detector."],
    tests=["As above; the restart test must fail on the current code."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Root cause and introducing commit named"],
    out=["Unrelated refactors"],
)

task(
    id="B22", phase=11, repo="st", title="RPC failures: retry at start-up, prove the mid-run stall alarm, separate budget for live lookups",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="An unreachable RPC never crash-loops the fold; a mid-run RPC outage shows stalled:true and readyz 503 within the stall "
         "window and recovers with no gap or duplicate when the node returns; live trader lookups can never take the fold's budget.",
    why="MEASURED on ft-1 2026-11-26 (tests/FIRST_RUN_FT1.md 'Phase 11 test 2'): with the RPC unreachable the fold exits on the "
        "start-up eth_chainId check and crash-loops (47 restarts in 3.7 h) (FAIL-03); the mid-run stall path was never exercised "
        "(FAIL-04). B21 found live trader lookups (eth_getTransactionByHash per v2 swap) share the fold client and budget (B21-01).",
    read=["tests/FIRST_RUN_FT1.md Phase 11 tests 1 and 2", "open-items/OPEN_ITEMS.md FAIL-03 FAIL-04 B21-01", "status/B21.json",
          F + "run.rs (start-up chain check)", F + "health.rs (stall watch)", "crates/st-indexerd-evm/src/http_rpc.rs", F + "publish.rs (RpcTraderLookup)",
          F + "config.rs", "k8s/testing/bnb/bnb-fold.yaml"],
    files=[F + "run.rs (start-up check only)", F + "publish.rs (lookup client only)", F + "config.rs (new env)", F + "profile.rs (defaults only)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)",
           "k8s/testing/bnb/bnb-fold.yaml (new env only)", "docs/architecture/bnb-v3/03-rpc-limits.md"],
    do=["Start-up: if the node cannot be reached, retry eth_chainId with backoff (1 s doubling to 60 s), log WARN each try, report "
        "not ready; a node that ANSWERS with the wrong chain id still refuses to start (keep RV1-05).",
        "Live trader lookups get their own HttpRpc client with ST_EVM_FOLD_LIVE_RPC_URL (default publicnode) and ST_EVM_FOLD_LIVE_RPS "
        "(default 4); they never use the fold client.",
        "ClickHouse harness test: start the fold against a mock node, commit some windows, make the mock stop answering, assert "
        "stalled:true and readyz 503 within the stall window, make it answer again, assert commits resume with contiguous blocks and "
        "no duplicate trades."],
    tests=["As above; plus a unit test that a wrong chain id still refuses."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["ClickHouse or Redis failure handling (later)"],
)

task(
    id="RV2A", phase=9, repo="st", title="REVIEW-2 fold fixes: no lost trades on a transient discovery error, error classes, giant set persisted, discovered launch fields, receipts match",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-2 findings RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14 with the smallest correct change and a test that FAILS without each fix.",
    why="Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).",
    read=["review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)", "open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/fold.rs', 'crates/st-indexerd-evm/src/foldv3/discover.rs', 'crates/st-indexerd-evm/src/foldv3/fetch.rs', 'crates/st-indexerd-evm/src/http_rpc.rs (error classification only)', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each of RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14: re-read the cited code; if the finding is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a failing-before test that names the finding id.",
        "RV2-01: a transient node error during discovery fails the window (it is retried), like four_quote; only a definite answer marks a pool unresolvable or negative.",
        "RV2-08 fold part: a discovered token never stores the discovery block/time as its launch; launch fields are unknown (null/flag) for it."],
    tests=["One failing-before test per fixed finding."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Every finding id in acceptance as fixed or disproved"],
    out=["Findings not in RV2-01 RV2-02 RV2-04 RV2-08(fold part) RV2-11 RV2-14"],
)

task(
    id="RV2B", phase=9, repo="st", title="REVIEW-2 read fixes: giant holders bounded, funding gate only for BSC, discovered tokens labelled consistently, early buyers",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-2 findings RV2-05 RV2-06 RV2-08(read part) RV2-10 with the smallest correct change and a test that FAILS without each fix.",
    why="Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).",
    read=["review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)", "open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/read_v3.rs', 'crates/st-indexerd-evm/src/http_server.rs', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each of RV2-05 RV2-06 RV2-08(read part) RV2-10: re-read the cited code; if the finding is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a failing-before test that names the finding id.",
        "RV2-06: funding is unsupported only for chain bsc (Base and Robinhood keep their behaviour).",
        "RV2-08 read part: pulse, token row and HO1 use the same not-tracked cohort reason; any since-discovery high is labelled as such or null."],
    tests=["One failing-before test per fixed finding."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Every finding id in acceptance as fixed or disproved"],
    out=["Findings not in RV2-05 RV2-06 RV2-08(read part) RV2-10"],
)

task(
    id="RV2C", phase=9, repo="st", title="REVIEW-2 runtime fixes: stall watch works without a head socket, live snipe flag, enrich refresh bounded, lookup queue bounded",
    deps=['B22'], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-2 findings RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05 with the smallest correct change and a test that FAILS without each fix.",
    why="Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).",
    read=["review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)", "open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)", "orchestration/COMMON.md rule 12a"],
    files=['crates/st-indexerd-evm/src/foldv3/run.rs (stall watch wiring only)', 'crates/st-indexerd-evm/src/foldv3/health.rs', 'crates/st-indexerd-evm/src/foldv3/live.rs', 'crates/st-indexerd-evm/src/foldv3/enrich.rs (refresh query only)', 'crates/st-indexerd-evm/src/foldv3/publish.rs (lookup queue only)', 'crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)', '.github/workflows/bnb-fold-clickhouse.yml (floors only)'],
    do=["For each of RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05: re-read the cited code; if the finding is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a failing-before test that names the finding id.",
        "RV2-03: the stall watch takes the head from the fetch path (eth_blockNumber) when no head socket is configured, so a hung loop is seen in the shipped manifest.",
        "FAIL-05 (tests/FIRST_RUN_FT1.md test 3): when Redis is unreachable the fold keeps committing but must log a WARN at least once a minute and expose evm_fold_publish_errors_total and evm_fold_redis_up."],
    tests=["One failing-before test per fixed finding."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Every finding id in acceptance as fixed or disproved"],
    out=["Findings not in RV2-03 RV2-09 RV2-12 RV2-13 RV2-15 FAIL-05"],
)

task(
    id="RV2D", phase=9, repo="st", title="REVIEW-2 CI: run the Robinhood fold ClickHouse tests on feat/bnb-v3; answer whether the depeg guard is fed",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Fix REVIEW-2 findings RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?) with the smallest correct change and a test that FAILS without each fix.",
    why="Second independent review of feat/bnb-v3 at 120202a2a8 (lesson L17).",
    read=["review/REVIEW-2.md (each RV2 row: evidence file:line, failure scenario, fix)", "open-items/ACCEPTED_LIMITATIONS.md (AL-01..03 are accepted, not defects)", "orchestration/COMMON.md rule 12a"],
    files=['.github/workflows/hood-fold-clickhouse.yml (triggers only)', 'crates/st-indexerd-evm/src/foldv3/quotes.rs (only if the guard is unfed)', 'crates/st-indexerd-evm/src/foldv3/chains/bnb_quotes.rs (only if needed)'],
    do=["For each of RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?): re-read the cited code; if the finding is wrong, say so with evidence and leave it.",
        "Otherwise fix it with a failing-before test that names the finding id.",
        "RV2-07: add feat/bnb-v3 to the hood-fold-clickhouse pull_request and push triggers so shared fold code is gated for Robinhood too; if a Robinhood test then fails, fix the cause (never weaken it).",
        "Depeg: show with code references whether any stable other than the anchor gets a measured book price on BNB; if none does, feed it from its deepest stable/WBNB pool and add a test."],
    tests=["One failing-before test per fixed finding."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Every finding id in acceptance as fixed or disproved"],
    out=["Findings not in RV2-07 and the review's open question (is the D-S11 depeg guard fed for USDC/FDUSD/USD1/BUSD?)"],
)

task(
    id="B23", phase=7, repo="st", title="All-time high, last price and chart highs from real markets only (no thin or off-market pool prints)",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="A token's ATH, last price and candle high/low come only from its primary market or from pools whose liquidity is known "
         "and above a floor; a trade in a thin or off-market pool is still stored as a trade but never sets those figures.",
    why="MEASURED on ft-1 2026-11-26 (tests/FIRST_RUN_FT1.md 'Final image'): BTCB high_price_usd is $468,331, 7.7x its price, set by "
        "one trade in a v3-fork BTCB/WBNB pool 0xfda4ef2829c5ad5e8434afdbe478841d289b14a5 at 846 BNB/BTCB (real ~110) in block "
        "135861114; the next highs are BUSD (deprecated) pancake-v3 pool 0x369482c78bad380a036cab827fe677c1903d1523 prints at "
        "$93,745 vs a ~$60,500 price (RUN-15).",
    read=["tests/FIRST_RUN_FT1.md final image section", "open-items/OPEN_ITEMS.md RUN-15 RUN-08 RUN-09", "design/DATA_MODEL.md (price and ATH rules)",
          F + "state.rs (last price, ATH)", F + "fold.rs (emit_trade primary flag, liquidity_known)", "migrations/clickhouse-bnb/0001_init.sql (candles views)",
          "crates/st-indexerd-evm/src/read_v3.rs (high and price reads)"],
    files=[F + "state.rs", F + "fold.rs (price-eligibility flag only)", F + "rows.rs (new column only if needed)",
           "migrations/clickhouse-bnb/0007_price_eligible.sql (new, only if a column or view change is needed; 0001-0006 are applied)",
           "crates/st-indexerd-evm/src/read_v3.rs (high and price reads only)", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Define price-eligible trades: the token's primary market, or a pool with liquidity_known and quote-side liquidity above a "
        "profile floor (BNB default: USD 10,000 equivalent); state the rule in the design doc.",
        "ATH, last price and the token header price use only price-eligible trades; candles' high/low/open/close use only price-eligible "
        "trades (volume still counts every trade).",
        "Unknown liquidity is not eligible (unknown is not zero, and not 'large' either).",
        "Repair note: the fold must recompute ATH from eligible trades on its next state write for tokens already affected, or the doc must "
        "give the SQL to rebuild them; do not rewrite history silently."],
    tests=["ClickHouse: a token with a deep pool and a thin pool print 7x above: ATH, last price and candle high come from the deep pool; "
           "volume includes both trades.",
           "Unit: unknown liquidity is not price-eligible."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["Changing which trades are stored"],
)

task(
    id="B24", phase=8, repo="st", title="Live push tail latency regressed (p90 3.2 s): find what delays 19% of trade frames inside the fold",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="On BNB live trade frames are published within about one block of the socket log again: p90 under 1.5 s, p99 under 2.5 s "
         "(block milliTimestamp to Redis), with evm_live_frames_late_total under 2% of trade frames.",
    why="MEASURED on ft-1 2026-11-26 22:28-22:40 (tests/FIRST_RUN_FT1.md 're-tests'): p90 3.20 s, p99 5.16 s, against p90 0.78 s / p99 "
        "1.40 s after B19 that morning (LIVE-03). Socket delivery averages 0.23 s (evm_live_block_to_socket_seconds), so the delay is in "
        "the fold: evm_live_frames_late_total is 1,506 of 7,912 trade frames (19%). 0 duplicates, 0 dropped. Changes since B19 that touch "
        "the live path: B22 (#5146, live lookups on their own client at ST_EVM_FOLD_LIVE_RPS=4), RV2C (#5151, lookup queue cap 256, Redis "
        "probing), RV2A (#5150, discovery outcomes), B20/B21.",
    read=["tests/FIRST_RUN_FT1.md 'Live push after B19' and 're-tests'", "tests/live_dup_sub.py", "open-items/OPEN_ITEMS.md LIVE-03",
          "git log -p d007874932..origin/feat/bnb-v3 -- crates/st-indexerd-evm/src/foldv3/live.rs crates/st-indexerd-evm/src/foldv3/publish.rs crates/st-indexerd-evm/src/foldv3/discover.rs",
          F + "live.rs", F + "publish.rs", F + "discover.rs", F + "metrics.rs (evm_live_frames_late_total definition)"],
    files=[F + "live.rs", F + "publish.rs", F + "discover.rs (live call site only)", F + "metrics.rs", F + "profile.rs (live defaults only)",
           "k8s/testing/bnb/bnb-fold.yaml (live env only)", "crates/st-indexerd-evm/tests/ (live path tests)"],
    do=["Read what counts as late (metrics.rs) and find which await on the live path holds a trade frame: a trader lookup (a terminal_trade "
        "must go out at once with trader pending, never wait for the lookup), a pool or token discovery, a shared lock, or the Redis probe.",
        "Name the cause with file:line and the commit that introduced it. Fix it so no trade frame waits on RPC.",
        "Add a per-stage histogram (socket receive -> decode -> publish) so the next regression is visible without a laptop clock."],
    tests=["Unit: with the lookup client and discovery blocked (mock that never answers), a socket log still yields a terminal_trade frame within a deadline."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR", "Cause and commit named"],
    out=["Fold commit path"],
)

task(
    id="B25", phase=8, repo="st", title="Live path decodes every BNB venue: Flap, four.meme, PancakeSwap Infinity CL/Bin, Uniswap v4",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Every BNB trade venue the fold decodes is also decoded on the live path from the socket log, so trade frames for curve and "
         "pool-manager venues go out at once; evm_live_frames_late_total under 2% of trade frames on ft-1.",
    why="MEASURED on ft-1 2026-11-26 23:25 (tests/FIRST_RUN_FT1.md 'Final image e0cf8f2495'): 20.7% of trade frames are late (p90 4.0 s). "
        "A 60 s capture (tests/live_late_sample.tsv) splits them cleanly: tokens that are always late trade on flap (667 trades), "
        "pancake-infinity-cl (320) and uniswap v4 (40); tokens that are always on time trade on pancake-v3, pancake-v2 and uniswap-v3. "
        "B19 made the live path decode only v2/v3-style swaps from the socket, so the other venues go out only at reconcile (LIVE-03).",
    read=["tests/FIRST_RUN_FT1.md 'Final image e0cf8f2495'", "tests/live_late_sample.tsv", "orchestration/status/B19.json",
          "orchestration/status/B24.json", F + "live.rs (socket decode)",
          F + "chains/bnb_venues.rs (the fold's decoders for Flap, four.meme, Infinity CL/Bin, v4)", F + "fold.rs"],
    files=[F + "live.rs", F + "chains/bnb_venues.rs (shared decode helpers only)", "crates/st-indexerd-evm/tests/ (live path tests)"],
    do=["Reuse the fold's decoders (do not write a second decoder) so the live path emits the same trade as the fold for Flap and "
        "four.meme curve events and for Infinity CL/Bin and Uniswap v4 Swap events (PoolId -> registered pool).",
        "Trader rules and pending-trader flow as for v2/v3 (frame goes out at once, trader_update later).",
        "Unknown pool on the live path: send nothing and let reconcile send it (no RPC on the live path)."],
    tests=["Unit: one recorded log per venue (Flap buy, four.meme buy, Infinity CL swap, v4 swap) yields a terminal_trade frame on "
           "the live path equal to the fold's trade (price, amounts, side, token)."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["Fold decoders"],
)

task(
    id="B26", phase=7, repo="st", title="Recompute stored ATH and price highs under the B23 eligibility rule",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="Highs already stored before B23 (token_state ATH, overview high_price_usd and high market cap) are recomputed from "
         "price-eligible trades only, so a thin-pool print can no longer show as a token's ATH.",
    why="MEASURED on ft-1 after B23 (#5160): BTCB high_price_usd is still $468,331 (7.7x price) from a v3-fork pool print in block "
        "135861114 (RUN-15). B23 makes new trades eligible or not but did not recompute the stored highs.",
    read=["tests/FIRST_RUN_FT1.md 'Final image e0cf8f2495'", "orchestration/status/B23.json", F + "state.rs (ATH)",
          "crates/st-indexerd-evm/src/read_v3.rs (high reads)", "migrations/clickhouse-bnb/0007_price_eligible.sql"],
    files=[F + "state.rs", F + "run.rs (one-off repair hook only, if used)", "crates/st-indexerd-evm/src/read_v3.rs (high reads only)",
           "docs/architecture/bnb-v3/04-rebuild-from-raw.md (repair procedure)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Prefer the read side: the API's high_price_usd and high market cap come from price-eligible trades (or eligible candles), "
        "not from a stored max that may predate the rule.",
        "If state keeps an ATH, add a repair: tokens whose stored ATH has no eligible trade at or above it are recomputed from "
        "eligible trades (bounded, logged with counts). Document the procedure; never rewrite rows silently.",
        "Trades stored before migration 0007 have price_eligible at its default: decide and document how they are treated "
        "(eligible only if their pool now qualifies), with a test."],
    tests=["ClickHouse: a token whose stored ATH came from a thin pool reports the eligible-pool high after the fix."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["Changing the eligibility rule"],
)

task(
    id="B27", phase=7, repo="st", title="When no trade qualifies for the high, the high is unknown (never the stored thin-pool print)",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="high_price_usd, high_price_quote and the high market caps read null (unknown) when no price-eligible trade qualifies; "
         "they never fall back to a stored ATH that may come from a thin pool.",
    why="MEASURED on ft-1 2026-11-27 00:08 (tests/FIRST_RUN_FT1.md 'Final image c8c8e00022'): after B26 (#5162) BTCB still shows "
        "high_price_usd $468,331 and high_market_cap_usd $30.6e9, because B26 keeps the stored token_state ATH when no trade qualifies "
        "(RUN-15). A wrong number is worse than unknown (lesson L7).",
    read=["tests/FIRST_RUN_FT1.md 'Final image c8c8e00022'", "orchestration/status/B26.json", "crates/st-indexerd-evm/src/read_v3.rs (EH1, overview highs)"],
    files=["crates/st-indexerd-evm/src/read_v3.rs (high reads only)", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Remove the stored-ATH fallback for BNB: with no qualifying trade the highs are null; with qualifying trades they come from them.",
        "Check why BTCB has no qualifying trade (is its WBNB/USDT PancakeSwap pool tracked as liquidity market with known liquidity?) and "
        "say so in the status file with the query you would run; if the qualifying rule is wrong (e.g. the deepest pool is never the tracked "
        "liquidity market for a discovered token), fix the rule so a deep pool qualifies."],
    tests=["ClickHouse: token with only thin-pool trades -> highs null; token with a deep pool -> highs from it."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["Fold changes"],
)

task(
    id="B28", phase=5, repo="st", title="liquidity_known for v3 / Infinity pools of discovered tokens; renumber BNB Postgres migrations",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="A discovered token's liquidity market with a read liquidity value is liquidity_known=1, so deep pools (BTCB/WBNB) make its trades "
         "price-eligible and its highs real; and the CI safety job no longer fails on duplicate migration versions.",
    why="MEASURED on ft-1 2026-11-27 00:26 (tests/FIRST_RUN_FT1.md 'Why BTCB has no qualifying market'): BTCB liquidity_market is the "
        "pancake-v3 BTCB/WBNB pool with liquidity_quote_raw 207,231e18 WBNB but liquidity_known = 0, so no trade qualifies and highs read "
        "null after B27 (RUN-16). B27 also found ci.yml's safety job failing on feat/bnb-v3: Postgres migrations 20261122210001..20261123200001 "
        "sort below origin/dev's newest 20261125200001 (CI-02).",
    read=["tests/FIRST_RUN_FT1.md 'Why BTCB has no qualifying market'", "orchestration/status/B27.json", "open-items/OPEN_ITEMS.md RUN-16 CI-02",
          F + "fold.rs and state.rs (where liquidity_quote_raw and liquidity_known are set for v2/v3/Infinity/v4; G3 #5115)",
          "migrations/ (Postgres) and the ci.yml safety job's duplicate-version check"],
    files=[F + "fold.rs (liquidity known flag only)", F + "state.rs (liquidity only)", "migrations/2026112*_*.sql (rename only, BNB-added files)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Find why liquidity_known stays 0 when liquidity_quote_raw is read for a v3 pool of a discovered token, and set it from the same "
        "source that fills the value (a value read from chain state is known; a value never read stays unknown).",
        "Rename the BNB-added Postgres migrations (git mv) to versions above origin/dev's newest so the duplicate-version check passes; "
        "change no SQL inside them.",
        "Raise floors per COMMON 12a."],
    tests=["ClickHouse: discovered token with a v3 liquidity market read from chain -> liquidity_known 1 and its trades price-eligible.",
           "The ci.yml safety job passes on the PR (record the run URL)."],
    done=["PR into feat/bnb-v3", "bnb-fold-clickhouse green on the PR"],
    out=["Changing the eligibility rule"],
)

task(
    id="B29", phase=6, repo="st", title="Decode the BNB history from bnb_raw into bnb, fast: port Base R12/R14/R15 and make the parallel backfill read bnb_raw",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="feat/bnb-v3 can rebuild the bnb database from bnb_raw (the 2.57B-log sparse multi-pass history now in clickhouse-bnb) "
         "with many workers in parallel, and a small trial range proves it decodes the same rows as the live fold would.",
    why="DECISIONS D14/D15 and tests/FIRST_RUN_FT1.md 'BNB raw history load': bnb_raw holds logs 2,566,718,542, transactions "
        "700,380,150, blocks 91,680,468 (deduplicated, pass column kept), in the Base handoff format (binary topics, sparse blocks, "
        "lean vs rich transactions). Base already built the sequential replay from this format on feat/base-v3: R12 1f8ffb2040 "
        "(replay from base_raw, fetch.rs +336), R14 acdad906ea (no per-key ClickHouse reads on an empty database; whole registry at boot), "
        "R15 1be6130548 (empty-database check ignores the replay's own lease). Base measured its pre-R14 replay at about 40 s per "
        "10,000-block window (about 70 h), bound by per-key lookups. Robinhood decoded its history in about 2 h with the parallel "
        "backfill by folder (registry, prices, trades by workers, balances by SQL, state last; docs/architecture/robinhood-v3/08-parallel-backfill.md, "
        "FIX15: backfill reads raw from ClickHouse).",
    read=["DECISIONS.md D14 D15", "tests/FIRST_RUN_FT1.md 'BNB raw history load'", "evidence/raw-load/bnb_raw_ddl.sql (the raw schema)",
          "git show 1f8ffb2040 acdad906ea 1be6130548 (on origin/feat/base-v3)", "docs/architecture/robinhood-v3/08-parallel-backfill.md",
          "scripts/hood/ (parallel backfill, balances by SQL, finish/hand-over)", F + "backfill.rs", F + "replay.rs", F + "fetch.rs",
          "the handoff doc rules restated in tests/FIRST_RUN_FT1.md: pass1 ends 135,473,316; pools 135,688,773; swapids 135,698,869; poolswaps* and transfers* 135,728,196"],
    files=[F + "fetch.rs", F + "replay.rs", F + "backfill.rs", F + "fold.rs (only what R14 needs)", F + "config.rs", F + "profile.rs (raw db defaults)",
           "scripts/bnb/ (new: decode runner)", "k8s/testing/bnb/bnb-decode-job.yaml (new, not applied)",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)",
           "docs/architecture/bnb-v3/05-backfill-handover.md"],
    do=["Cherry-pick or port R12, R14 and R15 so they work for any chain profile: the raw database comes from the profile/HOOD_RAW_DB "
        "(bnb: bnb_raw), and nothing Base-specific (L1 fee, base_raw name) leaks into BNB.",
        "Make the parallel backfill read the bnb_raw format (sparse blocks; logs keyed by (block_number, log_index); transactions with "
        "rich 0/1, take the rich row: argMax(..., rich) or FINAL), so trades and prices can be folded by many workers over disjoint block "
        "ranges, with registry first, balances by SQL and state last, exactly as Robinhood's design. Every write keeps its insert dedup "
        "token so a worker can be retried safely.",
        "Write scripts/bnb/history_decode.sh and a Job manifest that run N workers over block ranges against clickhouse-bnb "
        "(clickhouse-bnb.bnb.svc), database bnb, raw bnb_raw. The worker count is a parameter.",
        "Respect the seams: the token list comes from pass1, which ends at 135,473,316; document the hand-over block to the live lane.",
        "Add a ClickHouse test: a small sparse multi-pass fixture in the bnb_raw format decodes to the same trades as the live path."],
    tests=["ClickHouse: fixture in bnb_raw format -> exact trades, tokens, pools; a retried worker range adds no duplicate.",
           "Unit: raw db from the bnb profile; Base and Robinhood unchanged."],
    done=["PR into feat/bnb-v3 with every check green (bnb-fold-clickhouse, hood-fold-clickhouse, Check CI)",
          "Status file gives the exact commands to run a trial range and the full decode"],
    out=["Running the decode on the cluster (the main agent does that)"],
)

task(
    id="B30", phase=6, repo="st", title="History decode: price WBNB from Chainlink BNB/USD (AnswerUpdated in bnb_raw); add the state-input step to the BNB decode runner",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="A history decode from bnb_raw gives WBNB-quoted trades a USD value from the Chainlink BNB/USD feed, with the same one-hop and "
         "unknown-is-not-zero rules as live, and scripts/bnb/history_decode.sh builds the phase C state inputs itself.",
    why="MEASURED on the trial decode 2026-11-27 (blocks 39M-41M on clickhouse-bnb): all 24,691 trades are WBNB-quoted and unpriced "
        "(usd_source none); quote_prices_1m holds only the USDT peg. The 9 WBNB/stable anchor pools the live fold uses have 0 logs in "
        "bnb_raw (they were not downloaded). bnb_raw does hold Chainlink BNB/USD AnswerUpdated (topic0 0559884f...fc5f) from aggregator "
        "0x137924d7c36816e0dcaf016eb617cc2c92c05782 (720,022 logs, blocks 39.0M-42.6M) and 0xa6e8fee84f9bd528ad71917c9ddbb1fd3214f280 "
        "(3,624,206 logs, 41.1M-135.9M) (DEC-02). The trial also showed the runner skips the phase C inputs bf_flap_progress and bf_v2_sync; "
        "the main agent built them by hand with evidence/raw-load/bnb_state_inputs.sql (in the design folder).",
    read=["open-items/OPEN_ITEMS.md DEC-01 DEC-02", "evidence/raw-load/bnb_state_inputs.sql (design folder)", F + "quotes.rs (RateBook, anchors, depeg)",
          F + "backfill.rs (prices mode)", "scripts/bnb/history_decode.sh", "the Base or Robinhood use of a Chainlink feed, if any"],
    files=[F + "quotes.rs", F + "backfill.rs (prices mode only)", F + "chains/bnb_quotes.rs (feed addresses)", "scripts/bnb/history_decode.sh",
           "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)", ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["Decode Chainlink AnswerUpdated(int256 current, uint256 roundId, uint256 updatedAt): current is topic1, the feed answer with the "
        "aggregator's decimals (8 for BNB/USD: verify on chain with decimals() of the proxy or aggregator and pin it in a test). Feed the "
        "WBNB (and native) USD per minute into quote_prices_1m with source 'chainlink' when no anchor pool observation exists; anchors still win "
        "when present.",
        "Both aggregators listed in the BNB profile with the block range each one is valid for; the overlap 41.1M-42.6M takes the newer one.",
        "A minute with no feed update carries the last answer forward only within a bound (e.g. 1 hour); beyond it USD is unknown, never 0.",
        "history_decode.sh: add a step between B2 and C that creates and fills bf_flap_progress and bf_v2_sync from the raw database with "
        "insert tokens (port evidence/raw-load/bnb_state_inputs.sql), skipped when its marker says done."],
    tests=["ClickHouse: a fixture with AnswerUpdated logs prices a WBNB-quoted trade at the feed answer; a trade 3 h after the last update is unpriced.",
           "Unit: answer decimals pinned."],
    done=["PR into feat/bnb-v3 with every check green"],
    out=["Live path (anchors already price live)"],
)

task(
    id="B31", phase=6, repo="st", title="History registry without per-token RPC: pre-fetch every four.meme quote with Multicall3 into a table",
    deps=[], gates=[],
    crates="st-indexerd-evm",
    goal="The history registry (backfill mode registry over bnb_raw) makes no per-token RPC call: four.meme quote assets for all "
         "launch tokens come from a pre-filled table, fetched in large Multicall3 batches, so the whole-range registry runs in minutes.",
    why="MEASURED on clickhouse-bnb 2026-11-27 16:40-16:57 (DEC-03): the registry's fold time per folder grew to 135 s, 92 s, then "
        "688 s (folder 44M, 24,390 tokens) with the node at 1% CPU: each four.meme launch makes one eth_call for its quote (RV1-08, "
        "fold.rs four_quote) at BNB_DECODE_RPS 8. About 2.3M four.meme tokens means about 80 h. four.meme events carry no quote asset, "
        "so it must be read on chain, but _tokenInfos is static and can be read at latest in bulk.",
    read=["open-items/OPEN_ITEMS.md DEC-03", F + "fold.rs (four_quote and its callers)", F + "backfill.rs (registry mode)",
          F + "chains/bnb_venues.rs (four.meme managers, _tokenInfos layout)", "crates/st-indexerd-evm/src/http_rpc.rs (batch_calls)",
          "scripts/bnb/history_decode.sh"],
    files=[F + "fold.rs (four_quote source only)", F + "backfill.rs", F + "fourquote.rs (new)", "migrations/clickhouse-bnb/0008_fourmeme_quote.sql (new)",
           "scripts/bnb/history_decode.sh (new step A0 before A1)", "crates/st-indexerd-evm/tests/fold_clickhouse_bnb.rs (append; floors)",
           ".github/workflows/bnb-fold-clickhouse.yml (floors only)"],
    do=["New table bnb.fourmeme_quote (token, quote, quote_known UInt8, manager, read_at_block) ReplacingMergeTree.",
        "New backfill step A0 (mode fourquote): list every four.meme launch token from the raw database (the manager create events), "
        "skip those already in the table, and read _tokenInfos through Multicall3 aggregate3 (0xcA11bde05977b3631167028862bE2a173976CA11 "
        "on BSC; verify it is deployed) with 200-500 calls per eth_call, at the rate cap, several requests in flight. A call that reverts "
        "marks quote_known 0 (unknown, never guessed). Insert with tokens so a rerun is safe.",
        "Registry (and replay) read the quote from bnb.fourmeme_quote first; only a token missing there falls back to the single eth_call.",
        "history_decode.sh runs A0 before A1, with its own marker."],
    tests=["Unit: Multicall3 request encoding and response decoding for _tokenInfos (recorded fixture).",
           "ClickHouse: registry over a fixture with the table filled makes 0 RPC calls (mock node counts calls)."],
    done=["PR into feat/bnb-v3 with every check green", "Status file states the measured tokens per second of A0 on a public BSC node sample"],
    out=["Live path (one launch at a time is fine live)"],
)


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

All document paths are under `/home/anand/TrenchersAI/architect/bnb-schema-design/`.

## Files

{bullets(t['files'])}

Line numbers come from the phase 1 audits at commit `444597b2b8` (origin/BNB). Find the code by its content if they moved.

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
