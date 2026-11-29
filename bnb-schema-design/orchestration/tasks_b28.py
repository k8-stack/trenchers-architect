import os
p=os.path.join(os.path.dirname(os.path.abspath(__file__)),"build_briefs.py");t=open(p).read()
if 'id="B28"' not in t:
    new='''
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
'''
    t=t.replace(chr(10)*2+'def bullets(', new+chr(10)*2+'def bullets(',1); open(p,'w').write(t); print("added B28")
