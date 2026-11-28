import os
p=os.path.join(os.path.dirname(os.path.abspath(__file__)),"build_briefs.py");t=open(p).read()
if 'id="B31"' not in t:
    new='''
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
'''
    t=t.replace(chr(10)*2+'def bullets(', new+chr(10)*2+'def bullets(',1); open(p,'w').write(t); print("added B31")
