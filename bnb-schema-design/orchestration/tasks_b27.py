import os
p=os.path.join(os.path.dirname(os.path.abspath(__file__)),"build_briefs.py");t=open(p).read()
if 'id="B27"' not in t:
    new='''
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
'''
    t=t.replace(chr(10)*2+'def bullets(', new+chr(10)*2+'def bullets(',1); open(p,'w').write(t); print("added B27")
