import os
p=os.path.join(os.path.dirname(os.path.abspath(__file__)),"build_briefs.py");t=open(p).read()
if 'id="B30"' not in t:
    new='''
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
'''
    t=t.replace(chr(10)*2+'def bullets(', new+chr(10)*2+'def bullets(',1); open(p,'w').write(t); print("added B30")
