"""Adds tasks B25 and B26 to build_briefs.py (run once)."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
p = os.path.join(HERE, "build_briefs.py")
t = open(p).read()
if 'id="B25"' in t:
    print("already present")
    raise SystemExit(0)

new = '''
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
'''
t = t.replace('\n\ndef bullets(', new + '\n\ndef bullets(', 1)
open(p, "w").write(t)
print("added B25 B26")
